"""The audit log page (F1.5 part C): two scopes, keyset pages, allowlisted data.

* **Workspace scope** (owner of the current workspace): that workspace's events, read through
  ``AuditEventRepository`` (``workspace_id`` = the current workspace). Actors and affected
  members by display name only ("Former member" when the account no longer resolves).
* **Instance scope** (instance administrator): events with ``workspace_id IS NULL`` only, read
  through ``InstanceAuditReader``: sign-ins, sign-in failures, linking, account administration.
  An instance administrator never sees a workspace's events here. IP prefixes and the affected
  user (display name and email, when ``entity_id`` is a user) appear only in this scope.

``data`` is shown only through ``DATA_KEYS`` (per action); an unknown action shows its time and a
generic label. Nothing else from a row reaches the page: no subjects, tokens or provider emails
are ever stored in audit data, and none could be shown.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Literal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from assetboard.db.models.identity import AuditEvent, User
from assetboard.db.repositories import (
    AuditCursor,
    AuditEventRepository,
    AuditFilter,
    InstanceAuditReader,
)
from assetboard.domain.instruments import TYPE_LABELS as INSTRUMENT_TYPE_LABELS
from assetboard.domain.instruments import VALUATION_SOURCE_LABELS as SOURCE_LABELS
from assetboard.services.admin_users import AUDIT_DATA_KEYS, require_instance_admin
from assetboard.services.context import Context, Role, require_role

Scope = Literal["workspace", "instance"]
PAGE_SIZE = 50
MAX_PAGE_SIZE = 100


def _(message: str) -> str:
    """Marks a message for extraction; the web layer translates it."""
    return message


# Per-action allowlists of ``data`` keys. Anything not listed is never rendered.
DATA_KEYS: dict[str, tuple[str, ...]] = {
    # Instance scope
    "cli.create_admin": (),
    "cli.reset_password": ("sessions_revoked",),
    "cli.reset_mfa": ("sessions_revoked",),
    "auth.login_success": ("method", "created", "linked"),
    "auth.login_failure": ("reason",),
    "auth.logout": ("scope", "revoked_count"),
    "auth.register": ("via",),
    "auth.password_change": ("other_sessions_revoked",),
    "auth.password_reset_requested": (),
    "auth.password_reset": ("sessions_revoked",),
    "auth.totp_enabled": (),
    "auth.totp_disabled": (),
    "auth.totp_recovery_codes_regenerated": (),
    "auth.password_confirm_failure": ("purpose",),
    "auth.oidc_failure": ("reason", "via"),
    "auth.proxy_failure": ("reason",),
    "auth.oidc_linked": ("via", "confirmed", "other_sessions_revoked"),
    "auth.proxy_linked": ("via", "confirmed"),
    "auth.oidc_unlinked": ("via", "confirmed", "other_sessions_revoked"),
    "auth.proxy_unlinked": ("via", "confirmed"),
    "auth.instance_admin_granted": ("source",),
    "auth.instance_admin_revoked": ("source",),
    "installment_plan.created": ("plan_id", "name"),
    "installment_plan.updated": ("plan_id", "name"),
    "installment_plan.payment_posted": ("plan_id", "posted_on"),
    "installment_plan.payment_reverted": ("plan_id", "posted_on"),
    "installment_plan.archived": ("plan_id",),
    "installment_plan.restored": ("plan_id",),
    "demo.reset": ("reason", "status", "version"),
    "demo.deleted": (),
    "backup.created": ("origin",),
    "backup.downloaded": (),
    **AUDIT_DATA_KEYS,
    "scheduled.created": (),
    "scheduled.updated": (),
    "scheduled.pause": (),
    "scheduled.resume": (),
    "scheduled.archive": (),
    "scheduled.delete": (),
    # Workspace scope
    "setup.create_admin": (),
    "workspace.settings_updated": ("fields",),
    "workspace.created": (),
    # Instance scope: the workspace and its own log are gone (ADR-0020).
    "workspace.delete": ("name",),
    "instance.settings_updated": (
        "allow_workspace_creation",
        "allow_registration",
        "check_for_updates",
        "backup_daily_retention",
        "backup_weekly_retention",
        "backup_monthly_retention",
    ),
    "workspace.exported": (
        "categories",
        "budget_lines",
        "transactions",
        "months",
        "networth_categories",
        "networth_items",
        "item_valuations",
        "networth_snapshots",
    ),
    "workspace.restored": (
        "batch_id",
        "purged_transactions",
        "purged_month_states",
        "categories",
        "transactions",
        "budget_lines",
        "months",
        "networth_categories",
        "networth_items",
        "item_valuations",
        "networth_snapshots",
        "linked_items_unlinked",
        "settings_fields",
        "suggested_categories_removed",
        "suggested_networth_categories_removed",
    ),
    "import.applied": (
        "source",
        "mode",
        "transactions_created",
        "duplicates",
        "conflicts",
        "rows_skipped",
    ),
    "import.rolled_back": (
        "source",
        "mode",
        "transactions_deleted",
        "transactions_edited",
        "budget_lines",
        "budget_lines_kept",
        "categories_deleted",
        "categories_archived",
        "networth_categories_deleted",
        "networth_items_deleted",
        "item_valuations_deleted",
        "networth_snapshots_deleted",
        "months_deleted",
        "settings_restored",
    ),
    "member.role_changed": ("from", "to"),
    "member.removed": ("role",),
    "invitation.created": ("role", "email_locked", "expires_in_days"),
    "invitation.revoked": ("reason",),
    "invitation.accepted": ("role",),
    "invitation.email_mismatch": (),
    "category.created": ("name", "kind", "treatment"),
    "category.updated": (
        "name",
        "fields",
        "previous_treatment",
        "treatment",
        "affected_transactions",
        "closed_months_affected",
    ),
    "category.archived": ("name", "in_use"),
    "category.restored": ("name",),
    "category.deleted": ("name", "kind"),
    "category.seeded": ("count", "automatic"),
    "tax_rule.created": ("name", "kind", "base"),
    "tax_rule.updated": ("kind", "base"),
    "tax_rule.archived": (),
    "tax_rule.version_added": ("effective_from", "mode"),
    "tax_rule.version_updated": ("effective_from", "previous_effective_from", "mode"),
    "networth_category.created": ("name", "side"),
    "networth_category.updated": ("name", "fields"),
    "networth_category.archived": ("name", "in_use"),
    "networth_category.restored": ("name",),
    "networth_category.deleted": ("name", "side"),
    "networth_category.seeded": ("count", "automatic", "side", "names"),
    "networth_item.created": (
        "name",
        "side",
        "category",
        "currency",
        "amount",
        "as_of",
        "link_type",
    ),
    "networth_item.updated": ("name", "fields"),
    "networth_item.archived": ("name", "side"),
    "networth_item.restored": ("name", "side"),
    "networth_item.valuation_added": ("as_of", "amount", "currency"),
    "networth_item.valuation_updated": (
        "as_of",
        "amount",
        "currency",
        "previous_as_of",
        "previous_amount",
        "fields",
    ),
    "networth_item.bulk_created": ("side", "count"),
    "networth_item.linked": ("link_type", "target"),
    "networth_item.unlinked": ("value_recorded",),
    "networth_snapshot.created": ("as_of",),
    "networth_snapshot.taken": ("as_of", "replaced"),
    "networth_snapshot.backfilled": ("from", "to", "count"),
    "asset_class.created": ("name", "investable", "risk_tier"),
    "asset_class.updated": ("name", "fields"),
    "asset_class.archived": ("name",),
    "asset_class.restored": ("name",),
    "asset_class.seeded": ("count", "automatic"),
    "asset_class.risk_tiers_suggested": ("count", "classes"),
    "instrument.created": ("name", "type", "currency", "risk_tier_override"),
    "instrument.updated": ("name", "fields"),
    "instrument.archived": ("name",),
    "instrument.restored": ("name",),
    "instrument_allocation.updated": ("count",),
    "bond_terms.saved": ("instrument_id", "fields"),
    "risk_policy.saved": (
        "mode",
        "safe_bp",
        "growth_bp",
        "speculative_bp",
        "tolerance_bp",
    ),
    "fire_plan.created": (),
    "fire_plan.updated": (),
    "fire_plan.deleted": ("events_deleted",),
    "fire_plan.migrated": (
        "legacy_name",
        "deleted_scenarios",
        "zeroed_fields",
        "archived_event_count",
    ),
    "investment_transaction.created": (
        "instrument",
        "transaction_type",
        "date",
        "quantity",
        "price",
        "fee",
        "currency",
        "fx",
    ),
    "investment_transaction.updated": (
        "instrument",
        "transaction_type",
        "date",
        "quantity",
        "price",
        "fee",
        "currency",
        "fx",
    ),
    "investment_transaction.deleted": (
        "instrument",
        "transaction_type",
        "date",
        "quantity",
        "price",
        "fee",
        "currency",
        "fx",
    ),
    "investment_transaction.restored": (
        "instrument",
        "transaction_type",
        "date",
        "quantity",
        "price",
        "fee",
        "currency",
        "fx",
    ),
    "month.closed": ("month",),
    "month.reopened": ("month",),
    # Never the description: audit rows are append-only, free text there could not be erased.
    "transaction.created": ("date", "direction", "category", "amount", "currency"),
    "transaction.updated": (
        "fields",
        "date",
        "previous_date",
        "category",
        "amount",
        "previous_amount",
        "currency",
    ),
    "transaction.deleted": ("date", "direction", "category", "amount", "currency"),
    "transaction.restored": ("date", "direction", "category", "amount", "currency"),
    "transaction.recategorized": ("category", "direction", "count", "from_categories", "months"),
    "budget_line.created": ("month", "category", "amount", "currency"),
    "budget_line.updated": ("month", "category", "amount", "previous_amount", "currency"),
    "budget_line.deleted": ("month", "category", "amount", "currency"),
    "budget_line.copied": ("month", "source_month", "count", "skipped", "automatic"),
}

ACTION_LABELS: dict[str, str] = {
    "scheduled.created": _("Recurring item created"),
    "scheduled.updated": _("Recurring item updated"),
    "scheduled.pause": _("Recurring item paused"),
    "scheduled.resume": _("Recurring item resumed"),
    "scheduled.archive": _("Recurring item archived"),
    "scheduled.delete": _("Recurring item deleted"),
    "setup.create_admin": _("First administrator created at setup"),
    "cli.create_admin": _("Administrator created on the command line"),
    "cli.reset_password": _("Password reset on the command line"),
    "cli.reset_mfa": _("Two-factor authentication reset on the command line"),
    "auth.login_success": _("Signed in"),
    "auth.login_failure": _("Sign-in failed"),
    "auth.logout": _("Signed out"),
    "auth.register": _("Account registered"),
    "auth.password_change": _("Password changed"),
    "auth.password_reset_requested": _("Password reset link sent"),
    "auth.password_reset": _("Password reset by email"),
    "auth.totp_enabled": _("Two-factor authentication enabled"),
    "auth.totp_disabled": _("Two-factor authentication disabled"),
    "auth.totp_recovery_codes_regenerated": _("Two-factor recovery codes regenerated"),
    "auth.password_confirm_failure": _("Password confirmation failed"),
    "auth.oidc_failure": _("Identity provider sign-in refused"),
    "auth.proxy_failure": _("Proxy sign-in refused"),
    "auth.oidc_linked": _("Identity provider linked"),
    "auth.proxy_linked": _("Proxy sign-in linked"),
    "auth.oidc_unlinked": _("Identity provider unlinked"),
    "auth.proxy_unlinked": _("Proxy sign-in unlinked"),
    "auth.instance_admin_granted": _("Administrator role granted"),
    "auth.instance_admin_revoked": _("Administrator role removed"),
    "installment_plan.created": _("Installment plan created"),
    "installment_plan.updated": _("Installment plan updated"),
    "installment_plan.payment_posted": _("Installment plan payment posted"),
    "installment_plan.payment_reverted": _("Installment plan payment reverted"),
    "installment_plan.archived": _("Installment plan archived"),
    "installment_plan.restored": _("Installment plan restored"),
    "demo.reset": _("Demo workspace reset"),
    "demo.deleted": _("Demo data deleted"),
    "backup.created": _("Backup created by an administrator"),
    "backup.downloaded": _("Backup downloaded by an administrator"),
    "admin.user_created": _("Account created by an administrator"),
    "admin.user_activated": _("Account activated"),
    "admin.user_deactivated": _("Account deactivated"),
    "admin.admin_granted": _("Administrator role granted"),
    "admin.admin_revoked": _("Administrator role removed"),
    "admin.totp_reset": _("Two-factor authentication reset by an administrator"),
    "admin.password_reset": _("Password reset by an administrator"),
    "admin.user_deleted": _("Account deleted"),
    "workspace.settings_updated": _("Workspace settings changed"),
    "workspace.created": _("Workspace created"),
    "workspace.delete": _("Workspace deleted"),
    "workspace.exported": _("Workspace archive exported"),
    "workspace.restored": _("Workspace restored from an archive"),
    "import.applied": _("Import applied"),
    "import.rolled_back": _("Import rolled back"),
    "instance.settings_updated": _("Instance settings changed"),
    "member.role_changed": _("Member role changed"),
    "member.removed": _("Member removed"),
    "invitation.created": _("Invitation created"),
    "invitation.revoked": _("Invitation revoked"),
    "invitation.accepted": _("Invitation accepted"),
    "invitation.email_mismatch": _("Invitation used with another email address"),
    "category.created": _("Category added"),
    "category.updated": _("Category changed"),
    "category.archived": _("Category archived"),
    "category.restored": _("Category restored"),
    "category.deleted": _("Category deleted"),
    "category.seeded": _("Suggested categories added"),
    "tax_rule.created": _("Tax rule created"),
    "tax_rule.updated": _("Tax rule changed"),
    "tax_rule.archived": _("Tax rule archived"),
    "tax_rule.version_added": _("Tax rate change added"),
    "tax_rule.version_updated": _("Tax rate change updated"),
    "networth_category.created": _("Net-worth category added"),
    "networth_category.updated": _("Net-worth category changed"),
    "networth_category.archived": _("Net-worth category archived"),
    "networth_category.restored": _("Net-worth category restored"),
    "networth_category.deleted": _("Net-worth category deleted"),
    "networth_category.seeded": _("Suggested net-worth categories added"),
    "networth_item.created": _("Net-worth item added"),
    "networth_item.updated": _("Net-worth item changed"),
    "networth_item.archived": _("Net-worth item archived"),
    "networth_item.restored": _("Net-worth item restored"),
    "networth_item.valuation_added": _("Net-worth value added"),
    "networth_item.valuation_updated": _("Net-worth value corrected"),
    "networth_item.bulk_created": _("Net-worth items added in bulk"),
    "networth_item.linked": _("Net-worth item linked to a source"),
    "networth_item.unlinked": _("Net-worth item unlinked"),
    "networth_snapshot.created": _("Net-worth snapshot taken automatically"),
    "networth_snapshot.taken": _("Net-worth snapshot taken"),
    "networth_snapshot.backfilled": _("Net-worth history rebuilt from stored values"),
    "asset_class.created": _("Asset class added"),
    "asset_class.updated": _("Asset class changed"),
    "asset_class.archived": _("Asset class archived"),
    "asset_class.restored": _("Asset class restored"),
    "asset_class.seeded": _("Suggested asset classes added"),
    "asset_class.risk_tiers_suggested": _("Suggested risk tiers applied"),
    "instrument.created": _("Instrument added"),
    "instrument.updated": _("Instrument changed"),
    "instrument.archived": _("Instrument archived"),
    "instrument.restored": _("Instrument restored"),
    "instrument_allocation.updated": _("Instrument allocation changed"),
    "bond_terms.saved": _("Bond terms saved"),
    "risk_policy.saved": _("Risk targets saved"),
    "fire_plan.created": _("FIRE plan created"),
    "fire_plan.updated": _("FIRE plan changed"),
    "fire_plan.deleted": _("FIRE plan deleted"),
    "fire_plan.migrated": _("Old FIRE scenario converted to the one-plan format"),
    "investment_transaction.created": _("Investment transaction added"),
    "investment_transaction.updated": _("Investment transaction changed"),
    "investment_transaction.deleted": _("Investment transaction deleted"),
    "investment_transaction.restored": _("Investment transaction restored"),
    "month.closed": _("Month closed"),
    "month.reopened": _("Month reopened"),
    "transaction.created": _("Transaction added"),
    "transaction.updated": _("Transaction changed"),
    "transaction.deleted": _("Transaction deleted"),
    "transaction.restored": _("Deleted transaction restored"),
    "transaction.recategorized": _("Category of several transactions changed"),
    "budget_line.created": _("Planned value added"),
    "budget_line.updated": _("Planned value changed"),
    "budget_line.deleted": _("Planned value removed"),
    "budget_line.copied": _("Plan copied from the previous month"),
}
UNKNOWN_ACTION = _("Other event")
# A failure while linking from the profile is not a refused sign-in.
LINK_FAILURE = _("Linking an identity provider failed")

KEY_LABELS: dict[str, str] = {
    "events_deleted": _("Adjustments deleted"),
    "legacy_name": _("Old scenario"),
    "deleted_scenarios": _("Old scenarios deleted"),
    "zeroed_fields": _("Inputs set to zero"),
    "archived_event_count": _("Archived adjustments"),
    "method": _("Method"),
    "created": _("New account"),
    "linked": _("Just linked"),
    "reason": _("Reason"),
    "scope": _("Scope"),
    "revoked_count": _("Sessions ended"),
    "sessions_revoked": _("Sessions ended"),
    "memberships_removed": _("Workspace memberships removed"),
    "other_sessions_revoked": _("Other sessions ended"),
    "status": _("Status"),
    "version": _("Dataset version"),
    "via": _("Through"),
    "purpose": _("For"),
    "confirmed": _("Confirmed with"),
    "source": _("Source"),
    "origin": _("Origin"),
    "mode": _("Mode"),
    "temporary_password": _("Temporary password"),
    "fields": _("Fields"),
    "instrument_id": _("Instrument"),
    "from": _("From"),
    "to": _("To"),
    "role": _("Role"),
    "email_locked": _("Email address fixed"),
    "expires_in_days": _("Valid for days"),
    "categories": _("Categories"),
    "plan_id": _("Plan"),
    "posted_on": _("Posted on"),
    "purged_transactions": _("Deleted entries cleared"),
    "purged_month_states": _("Open months cleared"),
    "budget_lines": _("Planned values"),
    "transactions_created": _("Transactions created"),
    "transactions_deleted": _("Transactions deleted"),
    "transactions_edited": _("Edited transactions"),
    "budget_lines_kept": _("Planned values kept"),
    "categories_deleted": _("Categories deleted"),
    "categories_archived": _("Categories archived"),
    "duplicates": _("Duplicates skipped"),
    "conflicts": _("Conflicts skipped"),
    "rows_skipped": _("Rows skipped"),
    "transactions": _("Transactions"),
    "name": _("Name"),
    "loan": _("Loan"),
    "year": _("Year"),
    "kind": _("Kind"),
    "type": _("Type"),
    "investable": _("Investable"),
    "instrument": _("Instrument"),
    "transaction_type": _("Transaction type"),
    "quantity": _("Quantity"),
    "price": _("Unit price"),
    "fee": _("Fee"),
    "fx": _("FX rate"),
    "base": _("Base"),
    "effective_from": _("Effective from"),
    "previous_effective_from": _("Previously effective from"),
    "treatment": _("Treatment"),
    "previous_treatment": _("Previous treatment"),
    "affected_transactions": _("Transactions affected"),
    "in_use": _("In use"),
    "count": _("Number"),
    "names": _("Names"),
    "replaced": _("Replaced an earlier snapshot"),
    "link_type": _("Link type"),
    "target": _("Linked to"),
    "value_recorded": _("Value kept"),
    "allow_workspace_creation": _("Every signed-in user can create workspaces"),
    "allow_registration": _("Open registration"),
    "check_for_updates": _("Check for updates"),
    "backup_daily_retention": _("Daily backups"),
    "backup_weekly_retention": _("Weekly backups"),
    "backup_monthly_retention": _("Monthly backups"),
    "month": _("Month"),
    "side": _("Side"),
    "as_of": _("As of"),
    "closed_months_affected": _("Closed months affected"),
    "date": _("Date"),
    "previous_date": _("Previous date"),
    "previous_as_of": _("Previously as of"),
    "direction": _("Direction"),
    "category": _("Category"),
    "amount": _("Amount"),
    "previous_amount": _("Previous amount"),
    "currency": _("Currency"),
    "from_categories": _("Previous categories"),
    "months": _("Months"),
    "source_month": _("Copied from"),
    "skipped": _("Not copied"),
    "automatic": _("Automatic"),
    "batch_id": _("Import batch"),
    "settings_fields": _("Settings changed"),
    "settings_restored": _("Settings restored"),
    "suggested_categories_removed": _("Suggested categories removed"),
    "suggested_networth_categories_removed": _("Suggested net-worth categories removed"),
    "months_deleted": _("Month states deleted"),
    "networth_categories": _("Net-worth categories"),
    "networth_items": _("Net-worth items"),
    "item_valuations": _("Item valuations"),
    "networth_snapshots": _("Net-worth snapshots"),
    "linked_items_unlinked": _("Linked items restored as manual"),
    "networth_categories_deleted": _("Net-worth categories deleted"),
    "networth_items_deleted": _("Net-worth items deleted"),
    "item_valuations_deleted": _("Item valuations deleted"),
    "networth_snapshots_deleted": _("Net-worth snapshots deleted"),
    "risk_tier": _("risk tier"),
    "risk_tier_override": _("risk tier override"),
    "safe_bp": _("safe target"),
    "growth_bp": _("growth target"),
    "speculative_bp": _("speculative target"),
    "tolerance_bp": _("tolerance"),
    "classes": _("classes"),
}

# Codes stored as values, with their texts, per kind of key: the same code can mean different
# things ("owner" as a role, or as who revoked an invitation). A code without a text in its
# table is shown as the code.
ROLE_LABELS: dict[str, str] = {
    "owner": _("owner"),
    "editor": _("editor"),
    "viewer": _("viewer"),
}
REASON_LABELS: dict[str, str] = {
    "not_instance_admin": _("not an instance administrator"),
    "second_factor": _("second factor not verified"),
    "no_account": _("no account for this sign-in"),
    "account_exists": _("an account with this email address already exists"),
    "email_unverified": _("email address not verified"),
    "domain_not_allowed": _("email domain not allowed"),
    "inactive": _("account deactivated"),
    "invitation_invalid": _("invitation no longer valid"),
    "email_mismatch": _("email address does not match the invitation"),
    "throttled": _("too many attempts"),
    "id_token_invalid": _("the provider's ID token was not valid"),
    "unknown_key": _("the provider signed with an unknown key"),
    "jwks_failed": _("the provider's keys could not be read"),
    "nonce_mismatch": _("the sign-in did not match its request"),
    "userinfo_failed": _("the provider's user information could not be read"),
    "userinfo_sub_mismatch": _("the provider's user information did not match"),
    "pending_link_too_large": _("the sign-in data was too large"),
    "headers_duplicate": _("the proxy sent an identity header twice"),
    "headers_invalid": _("the proxy sent an invalid identity header"),
    "failed_email_attempts": _("too many attempts with another email address"),
    "owner": _("by an owner"),
    "startup": _("at startup"),
    "scheduled": _("on the daily schedule"),
    "manual": _("by an administrator"),
}
STATUS_LABELS: dict[str, str] = {
    "ok": _("succeeded"),
    "failed": _("failed"),
}
METHOD_LABELS: dict[str, str] = {
    "password": _("password"),
    "oidc": _("identity provider"),
    "proxy": _("proxy"),
    "demo": _("the demo"),
    "profile": _("the profile"),
    "invitation": _("an invitation"),
    "email": _("a confirmed email address"),
    "oidc_invitation": _("an invitation, through the identity provider"),
    "proxy_invitation": _("an invitation, through the proxy"),
    "fresh_session": _("a recent sign-in"),
    "other_devices": _("other devices"),
    "oidc_group": _("the identity provider's group"),
    "risk_tier": _("risk tier"),
    "risk_tier_override": _("risk tier override"),
    "mode": _("mode"),
    "safe_bp": _("safe target"),
    "growth_bp": _("growth target"),
    "speculative_bp": _("speculative target"),
    "tolerance_bp": _("tolerance"),
    "classes": _("classes"),
}
PURPOSE_LABELS: dict[str, str] = {
    "oidc_link": _("linking an identity provider"),
    "proxy_link": _("linking a proxy sign-in"),
    "profile_link_oidc": _("linking an identity provider"),
    "profile_link_proxy": _("linking a proxy sign-in"),
    "profile_unlink": _("removing a sign-in method"),
    "logout_others": _("signing out other devices"),
    "admin_activate": _("activating an account"),
    "admin_deactivate": _("deactivating an account"),
    "admin_promote": _("granting the administrator role"),
    "admin_demote": _("removing the administrator role"),
    "admin_delete": _("deleting an account"),
    "admin_create_user": _("creating an account"),
    "admin_settings": _("changing instance settings"),
    "backup_create": _("creating a backup"),
    "backup_download": _("downloading a backup"),
    "demo_reset": _("resetting the demo workspace"),
    "demo_delete": _("deleting the demo workspace"),
}
ORIGIN_LABELS: dict[str, str] = {
    "manual": _("manual"),
}
FIELD_LABELS: dict[str, str] = {
    "name": _("name"),
    "base_currency": _("currency"),
    "country_code": _("country"),
    "timezone": _("time zone"),
    "locale": _("language"),
    "kind": _("kind"),
    "treatment": _("treatment"),
    "color": _("colour"),
    "date": _("date"),
    "amount": _("amount"),
    "description": _("description"),
    "category": _("category"),
    "currency": _("currency"),
    "notes": _("notes"),
    "acquired_on": _("acquired on"),
    "include_in_net_worth": _("include in net worth"),
    "investable": _("investable"),
    "type": _("type"),
    "symbol": _("symbol"),
    "quote_currency": _("quote currency"),
    "unit_label": _("unit"),
    "valuation_source": _("valuation source"),
    "investment_cost_basis": _("investment cost basis"),
    "accent": _("workspace accent"),
    "risk_tier": _("risk tier"),
    "risk_tier_override": _("risk tier override"),
    "mode": _("mode"),
    "safe_bp": _("safe target"),
    "growth_bp": _("growth target"),
    "speculative_bp": _("speculative target"),
    "tolerance_bp": _("tolerance"),
    "classes": _("classes"),
    "transaction_type": _("transaction type"),
    "quantity": _("quantity"),
    "price": _("unit price"),
    "fee": _("fee"),
    "fx": _("FX rate"),
}
KIND_LABELS: dict[str, str] = {
    "expense": _("expense"),
    "income": _("income"),
}
SIDE_LABELS: dict[str, str] = {
    "asset": _("asset"),
    "liability": _("liability"),
}
TREATMENT_LABELS: dict[str, str] = {
    "regular": _("regular"),
    "savings": _("savings"),
    "transfer": _("transfer"),
}
TYPE_LABELS_BY_CODE: dict[str, str] = {
    instrument_type.value: text for instrument_type, text in INSTRUMENT_TYPE_LABELS.items()
}
SOURCE_LABELS_BY_CODE: dict[str, str] = {
    source.value: text for source, text in SOURCE_LABELS.items()
}
TRANSACTION_TYPE_LABELS: dict[str, str] = {
    "buy": _("buy"),
    "sell": _("sell"),
    "dividend": _("dividend"),
    "fee": _("fee"),
    "split": _("split"),
}
VALUE_TABLES: dict[str, dict[str, str]] = {
    "role": ROLE_LABELS,
    "type": TYPE_LABELS_BY_CODE,
    "valuation_source": SOURCE_LABELS_BY_CODE,
    "transaction_type": TRANSACTION_TYPE_LABELS,
    "from": ROLE_LABELS,
    "to": ROLE_LABELS,
    "reason": REASON_LABELS,
    "method": METHOD_LABELS,
    "via": METHOD_LABELS,
    "confirmed": METHOD_LABELS,
    "source": METHOD_LABELS,
    "origin": ORIGIN_LABELS,
    "scope": METHOD_LABELS,
    "purpose": PURPOSE_LABELS,
    "fields": FIELD_LABELS,
    "kind": KIND_LABELS,
    "direction": KIND_LABELS,
    "side": SIDE_LABELS,
    "treatment": TREATMENT_LABELS,
    "previous_treatment": TREATMENT_LABELS,
    "status": STATUS_LABELS,
}


def value_label(key: str, code: str) -> str | None:
    """The message id for a code under ``key`` (None: show the code itself)."""
    return VALUE_TABLES.get(key, {}).get(code)


# Filters: action groups per scope (explicit action lists, so a group never grows by prefix).
GROUPS: dict[Scope, dict[str, tuple[str, ...]]] = {
    "workspace": {
        # Setup records its event in the workspace it creates.
        "members": ("setup.create_admin", "member.role_changed", "member.removed"),
        "invitations": (
            "invitation.created",
            "invitation.revoked",
            "invitation.accepted",
            "invitation.email_mismatch",
        ),
        "settings": ("workspace.created", "workspace.settings_updated"),
        "import_export": (
            "workspace.exported",
            "workspace.restored",
            "import.applied",
            "import.rolled_back",
        ),
        "categories": (
            "category.created",
            "category.updated",
            "category.archived",
            "category.restored",
            "category.deleted",
            "category.seeded",
        ),
        "taxes": (
            "tax_rule.created",
            "tax_rule.updated",
            "tax_rule.archived",
            "tax_rule.version_added",
            "tax_rule.version_updated",
        ),
        "investments": (
            "asset_class.created",
            "asset_class.updated",
            "asset_class.archived",
            "asset_class.restored",
            "asset_class.seeded",
            "asset_class.risk_tiers_suggested",
            "risk_policy.saved",
            "instrument.created",
            "instrument.updated",
            "instrument.archived",
            "instrument.restored",
            "instrument_allocation.updated",
            "bond_terms.saved",
            "investment_transaction.created",
            "investment_transaction.updated",
            "investment_transaction.deleted",
            "investment_transaction.restored",
        ),
        "net_worth": (
            "networth_category.created",
            "networth_category.updated",
            "networth_category.archived",
            "networth_category.restored",
            "networth_category.deleted",
            "networth_category.seeded",
            "networth_item.created",
            "networth_item.updated",
            "networth_item.archived",
            "networth_item.restored",
            "networth_item.valuation_added",
            "networth_item.valuation_updated",
            "networth_item.bulk_created",
            "networth_item.linked",
            "networth_item.unlinked",
            "networth_snapshot.created",
            "networth_snapshot.taken",
            "networth_snapshot.backfilled",
        ),
        "months": ("month.closed", "month.reopened"),
        "fire": (
            "fire_plan.created",
            "fire_plan.updated",
            "fire_plan.deleted",
            "fire_plan.migrated",
        ),
        "transactions": (
            "transaction.created",
            "transaction.updated",
            "transaction.deleted",
            "transaction.restored",
            "transaction.recategorized",
        ),
        "planned_values": (
            "budget_line.created",
            "budget_line.updated",
            "budget_line.deleted",
            "budget_line.copied",
        ),
    },
    "instance": {
        "sign_in": ("auth.login_success", "auth.logout", "auth.register"),
        "failures": (
            "auth.login_failure",
            "auth.oidc_failure",
            "auth.proxy_failure",
            "auth.password_confirm_failure",
        ),
        "links": (
            "auth.oidc_linked",
            "auth.proxy_linked",
            "auth.oidc_unlinked",
            "auth.proxy_unlinked",
        ),
        "accounts": (
            "cli.create_admin",
            "cli.reset_password",
            "cli.reset_mfa",
            "auth.password_change",
            "auth.password_reset_requested",
            "auth.password_reset",
            "auth.instance_admin_granted",
            "auth.instance_admin_revoked",
            *AUDIT_DATA_KEYS,
        ),
        "instance_settings": ("instance.settings_updated", "demo.reset", "demo.deleted"),
        "workspaces": ("workspace.delete",),
        "demo": ("demo.reset", "demo.deleted"),
        "backups": ("backup.created", "backup.downloaded"),
    },
}
GROUP_LABELS: dict[str, str] = {
    "members": _("Members"),
    "invitations": _("Invitations"),
    "settings": _("Workspace settings"),
    "import_export": _("Import and export"),
    "categories": _("Categories"),
    "plan_id": _("Plan"),
    "posted_on": _("Posted on"),
    "taxes": _("Taxes"),
    "investments": _("Investments"),
    "net_worth": _("Net worth"),
    "fire": _("FIRE planner"),
    "months": _("Closing months"),
    "transactions": _("Transactions"),
    "planned_values": _("Planned values"),
    "sign_in": _("Sign-ins"),
    "failures": _("Failures"),
    "links": _("Linked sign-in methods"),
    "accounts": _("Account administration"),
    "instance_settings": _("Instance settings"),
    "workspaces": _("Deleted workspaces"),
    "demo": _("Demo mode"),
    "backups": _("Backups"),
}


class BadAuditRequest(ValueError):
    """A malformed cursor, date or filter value (the page answers 400)."""


_CURSOR = re.compile(r"(\d{1,20})\.([0-9a-f]{32})")


def encode_cursor(event: AuditEvent) -> str:
    micros = int(event.ts.timestamp() * 1_000_000)
    return f"{micros}.{event.id.hex}"


def decode_cursor(value: str) -> AuditCursor:
    match = _CURSOR.fullmatch(value)
    if match is None:
        raise BadAuditRequest("cursor")
    try:
        ts = datetime.fromtimestamp(int(match.group(1)) / 1_000_000, tz=UTC)
    except (OverflowError, OSError, ValueError) as exc:
        raise BadAuditRequest("cursor") from exc
    return AuditCursor(ts=ts, id=UUID(hex=match.group(2)))


def parse_day(value: str) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise BadAuditRequest("date") from exc


def parse_account(value: str) -> UUID | None:
    if not value:
        return None
    try:
        return UUID(value)
    except ValueError as exc:
        raise BadAuditRequest("account") from exc


@dataclass(frozen=True, slots=True)
class AuditQuery:
    scope: Scope
    group: str | None = None
    since: date | None = None  # first day included (UTC)
    until: date | None = None  # last day included (UTC)
    account: UUID | None = None  # instance scope: the affected account
    cursor: AuditCursor | None = None
    limit: int = PAGE_SIZE


@dataclass(frozen=True, slots=True)
class AuditRow:
    ts: datetime
    action: str
    label: str  # untranslated message id
    actor_name: str | None
    actor_email: str | None  # instance scope only
    actor_kind: str  # "user", "cli", "system"
    target_name: str | None  # the affected account (workspace scope: a member)
    target_email: str | None  # instance scope only
    target_missing: bool  # an affected user that no longer resolves
    instance: bool  # instance scope: a missing target reads "Deleted user"
    ip_prefix: str | None  # instance scope only
    details: tuple[tuple[str, str | int | bool], ...]  # (key, value), allowlisted


@dataclass(frozen=True, slots=True)
class AuditPage:
    rows: tuple[AuditRow, ...]
    next_cursor: str | None


def _label(event: AuditEvent) -> str:
    if event.action == "auth.oidc_failure" and event.data.get("via") == "profile":
        return LINK_FAILURE
    return ACTION_LABELS.get(event.action, UNKNOWN_ACTION)


def _details(event: AuditEvent) -> tuple[tuple[str, str | int | bool], ...]:
    keys = DATA_KEYS.get(event.action, ())
    out: list[tuple[str, str | int | bool]] = []
    for key in keys:
        value = event.data.get(key)
        if isinstance(value, (str, int, bool)) and not isinstance(value, float):
            out.append((key, value))
    return tuple(out)


def _filter(query: AuditQuery) -> AuditFilter:
    actions: tuple[str, ...] | None = None
    if query.group is not None:
        groups = GROUPS[query.scope]
        if query.group not in groups:
            raise BadAuditRequest("group")
        actions = groups[query.group]
    since = datetime.combine(query.since, time(), tzinfo=UTC) if query.since else None
    # The day after the last day; date.max has none, so it leaves the range open-ended.
    until = (
        datetime.combine(query.until + timedelta(days=1), time(), tzinfo=UTC)
        if query.until is not None and query.until < date.max
        else None
    )
    return AuditFilter(actions=actions, since=since, until=until, before=query.cursor)


def _users(session: Session, ids: set[UUID]) -> dict[UUID, User]:
    if not ids:
        return {}
    return {user.id: user for user in session.scalars(select(User).where(User.id.in_(ids)))}


def _as_uuid(value: str | None) -> UUID | None:
    if not value:
        return None
    try:
        return UUID(value)
    except ValueError:
        return None


def _affected_user(event: AuditEvent, *, instance: bool) -> UUID | None:
    """The account an event is about, if any.

    Instance events are about ``entity_id`` when it is a user. Workspace member events point at
    the membership row (gone after a removal); the member is ``data["user_id"]``.
    """
    if not instance:
        member = event.data.get("user_id")
        if isinstance(member, str):
            return _as_uuid(member)
    return _as_uuid(event.entity_id) if event.entity_type == "user" else None


def _page(session: Session, query: AuditQuery, events: list[AuditEvent], limit: int) -> AuditPage:
    more = len(events) > limit
    events = events[:limit]
    instance = query.scope == "instance"
    actor_ids = {event.actor_user_id for event in events if event.actor_user_id}
    target_ids = {
        uid for event in events if (uid := _affected_user(event, instance=instance)) is not None
    }
    people = _users(session, actor_ids | target_ids)
    rows: list[AuditRow] = []
    for event in events:
        actor = people.get(event.actor_user_id) if event.actor_user_id else None
        target_id = _affected_user(event, instance=instance)
        target = people.get(target_id) if target_id is not None else None
        rows.append(
            AuditRow(
                ts=event.ts,
                action=event.action,
                label=_label(event),
                actor_name=actor.display_name if actor else None,
                actor_email=actor.email if actor and instance else None,
                actor_kind=event.actor_type,
                target_name=target.display_name if target else None,
                target_email=target.email if target and instance else None,
                target_missing=target_id is not None and target is None,
                instance=instance,
                ip_prefix=event.ip_prefix if instance else None,
                details=_details(event),
            )
        )
    next_cursor = encode_cursor(events[-1]) if more and events else None
    return AuditPage(tuple(rows), next_cursor)


def workspace_page(factory: sessionmaker[Session], ctx: Context, query: AuditQuery) -> AuditPage:
    """The current workspace's events, for its owner."""
    require_role(ctx, Role.OWNER)
    limit = max(1, min(query.limit, MAX_PAGE_SIZE))
    with factory() as session:
        events = AuditEventRepository(session, ctx).page(_filter(query), limit=limit + 1)
        return _page(session, query, events, limit)


def instance_page(
    factory: sessionmaker[Session], *, actor_id: UUID, query: AuditQuery
) -> AuditPage:
    """Instance-level events (``workspace_id IS NULL``), for an instance administrator."""
    limit = max(1, min(query.limit, MAX_PAGE_SIZE))
    with factory() as session:
        require_instance_admin(session, actor_id)
        entity_id = str(query.account) if query.account is not None else None
        events = InstanceAuditReader(session).page(
            _filter(query), limit=limit + 1, entity_id=entity_id
        )
        return _page(session, query, events, limit)
