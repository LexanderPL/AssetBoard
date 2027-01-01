from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    Uuid,
    false,
    text,
    true,
)
from sqlalchemy.orm import Mapped, mapped_column, validates

from assetboard.db.base import (
    AppendOnly,
    Base,
    IdMixin,
    TimestampMixin,
    WorkspaceOwned,
    WorkspaceScopedMixin,
)
from assetboard.db.types import UtcDateTime
from assetboard.domain.identity import normalize_email


class User(IdMixin, TimestampMixin, Base):
    __tablename__ = "users"
    __table_args__ = (
        UniqueConstraint("email", name="uq_users_email_normalized"),
        CheckConstraint("email = lower(email)", name="email_lowercase"),
        CheckConstraint(
            "birth_year IS NULL OR birth_year BETWEEN 1900 AND 2199",
            name="birth_year_valid",
        ),
        CheckConstraint("life_expectancy BETWEEN 50 AND 120", name="life_expectancy_valid"),
        # Only the public demo account may carry the flag (F9.11b).
        Index(
            "uq_users_is_demo",
            "is_demo",
            unique=True,
            sqlite_where=text("is_demo = 1"),
            postgresql_where=text("is_demo"),
        ),
    )

    email: Mapped[str] = mapped_column(String(320), nullable=False)
    display_name: Mapped[str] = mapped_column(String(120), nullable=False)
    password_hash: Mapped[str | None] = mapped_column(String(512), nullable=True)
    # The language the user chose in the profile; NULL follows the browser (F1.5).
    locale: Mapped[str | None] = mapped_column(String(8), nullable=True, default=None)
    theme: Mapped[str] = mapped_column(String(16), nullable=False, default="system")
    # The tax pages' "not tax advice" warning was closed by this account (F3.3).
    tax_warning_dismissed: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    is_instance_admin: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # Set for an account created by an administrator with a temporary password (F1.5): its
    # password sessions can only change the password until it does.
    must_change_password: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    # The profile setting that tints larger rows on the Transactions page (on by default).
    highlight_large_amounts: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=true()
    )
    # F9.12: the personal sidebar order and visibility; NULL means never customised.
    sidebar_items: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON, nullable=True)
    # F6.11: age-based risk targets (and later the FIRE planner) use these optional fields.
    birth_year: Mapped[int | None] = mapped_column(Integer(), nullable=True)
    life_expectancy: Mapped[int] = mapped_column(
        Integer(), nullable=False, default=90, server_default="90"
    )
    last_login_at: Mapped[datetime | None] = mapped_column(UtcDateTime(), nullable=True)
    # The public demo account (F9.11b): never an instance administrator, no password.
    is_demo: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )

    notification_verified_id: Mapped[UUID | None] = mapped_column(Uuid(), nullable=True)
    notification_verified_address: Mapped[str | None] = mapped_column(String(320), nullable=True)
    notification_challenge_id: Mapped[UUID | None] = mapped_column(Uuid(), nullable=True)
    notification_challenge_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    notification_challenge_address: Mapped[str | None] = mapped_column(String(320), nullable=True)
    notification_challenge_expires: Mapped[datetime | None] = mapped_column(
        UtcDateTime(), nullable=True
    )

    @validates("email")
    def _normalize_email(self, _key: str, value: str) -> str:
        address = normalize_email(value)
        if self.email is not None and address != self.email:
            self.notification_verified_id = None
            self.notification_verified_address = None
            self.notification_challenge_id = None
            self.notification_challenge_hash = None
            self.notification_challenge_address = None
            self.notification_challenge_expires = None
        return address


class ExternalIdentity(IdMixin, TimestampMixin, Base):
    """An identity at an OIDC provider, linked to a user (F1.3, ADR-0014).

    ``provider`` is the issuer URL, so subjects of different issuers never collide.
    ``email_at_link`` records the provider's email when the identity was linked; the user's own
    email does not follow later changes at the provider.
    """

    __tablename__ = "external_identities"
    __table_args__ = (
        UniqueConstraint("provider", "subject", name="uq_external_identities_provider_subject"),
    )

    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    provider: Mapped[str] = mapped_column(String(512), nullable=False)
    subject: Mapped[str] = mapped_column(String(255), nullable=False)
    email_at_link: Mapped[str | None] = mapped_column(String(320), nullable=True)


class Workspace(IdMixin, TimestampMixin, Base):
    __tablename__ = "workspaces"
    __table_args__ = (
        CheckConstraint(
            "investment_cost_basis IN ('average', 'fifo')",
            name="investment_cost_basis_valid",
        ),
        CheckConstraint(
            "accent IN ('default', 'indigo', 'teal', 'berry', "
            "'coral', 'amber', 'leaf', 'sky', 'slate', 'orange')",
            name="accent_valid",
        ),
        # Only the public demo workspace may carry the flag (F9.11b).
        Index(
            "uq_workspaces_is_demo",
            "is_demo",
            unique=True,
            sqlite_where=text("is_demo = 1"),
            postgresql_where=text("is_demo"),
        ),
    )

    name: Mapped[str] = mapped_column(String(120), nullable=False)
    require_two_factor: Mapped[bool] = mapped_column(
        Boolean(), nullable=False, default=False, server_default=false()
    )
    base_currency: Mapped[str] = mapped_column(String(3), nullable=False, default="EUR")
    locale: Mapped[str] = mapped_column(String(8), nullable=False, default="en")
    timezone: Mapped[str] = mapped_column(String(64), nullable=False, default="UTC")
    country_code: Mapped[str | None] = mapped_column(String(2), nullable=True)
    accent: Mapped[str] = mapped_column(
        String(8), nullable=False, default="default", server_default="default"
    )
    # F2.3: copy the previous month's plan when a month is first opened (off by default).
    auto_copy_plan: Mapped[bool] = mapped_column(
        Boolean(), nullable=False, default=False, server_default=false()
    )
    # ADR-0022: the Taxes menu item and the tax parts of income (off for new workspaces).
    taxes_enabled: Mapped[bool] = mapped_column(
        Boolean(), nullable=False, default=False, server_default=false()
    )
    # Days ahead shown by Upcoming payments and the Home page (1-365, validated by the service);
    # NULL: the instance setting ``upcoming_days`` applies.
    upcoming_days: Mapped[int | None] = mapped_column(Integer(), nullable=True)
    # F6.2: average or FIFO cost basis for investment holdings; changes recompute on read.
    investment_cost_basis: Mapped[str] = mapped_column(
        String(8), nullable=False, default="average", server_default="average"
    )
    # F6.8: keep one linked net-worth item per active asset class with a value (off for
    # workspaces created before this setting; new workspaces turn it on explicitly).
    auto_link_portfolio: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    # The public demo workspace (F9.11b); never listed to real users.
    is_demo: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )


class Membership(IdMixin, TimestampMixin, WorkspaceScopedMixin, Base):
    __tablename__ = "memberships"
    __table_args__ = (
        UniqueConstraint("workspace_id", "user_id", name="uq_memberships_workspace_user"),
        CheckConstraint("role IN ('owner', 'editor', 'viewer')", name="role_valid"),
        Index("ix_memberships_user_workspace", "user_id", "workspace_id"),
        Index("uq_memberships_workspace_id_id", "workspace_id", "id", unique=True),
    )

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), nullable=False)
    role: Mapped[str] = mapped_column(String(16), nullable=False)


class Invitation(IdMixin, TimestampMixin, WorkspaceScopedMixin, Base):
    """An invitation link. Only the SHA-256 of its token is stored; it can be used once."""

    __tablename__ = "invitations"
    __table_args__ = (
        UniqueConstraint("token_hash", name="uq_invitations_token_hash"),
        CheckConstraint("length(token_hash) = 64", name="token_hash_sha256_length"),
        CheckConstraint("role IN ('owner', 'editor', 'viewer')", name="role_valid"),
        CheckConstraint("email IS NULL OR email = lower(email)", name="email_lowercase"),
        CheckConstraint("role != 'owner' OR email IS NOT NULL", name="owner_requires_email"),
        CheckConstraint("failed_email_attempts >= 0", name="failed_email_attempts_valid"),
        Index("ix_invitations_workspace_created", "workspace_id", "created_at"),
    )

    token_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    # The email lock. Required for every new invitation (pre-release A, checked in
    # services.workspaces); NULL only on invitations created before, which stay usable by any
    # account until they expire.
    email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(UtcDateTime(), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(UtcDateTime(), nullable=True)
    used_by_user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    revoked_at: Mapped[datetime | None] = mapped_column(UtcDateTime(), nullable=True)
    failed_email_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_by_user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


class UserSession(Base):
    __tablename__ = "user_sessions"
    __table_args__ = (
        Index("ix_user_sessions_user_expires", "user_id", "expires_at"),
        Index("ix_user_sessions_expires_at", "expires_at"),
        CheckConstraint("length(id_hash) = 64", name="id_hash_sha256_length"),
        CheckConstraint(
            "auth_method IN ('password', 'oidc', 'proxy', 'demo')", name="auth_method_valid"
        ),
    )

    id_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(UtcDateTime(), nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(UtcDateTime(), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(UtcDateTime(), nullable=False)
    user_agent: Mapped[str | None] = mapped_column(String(200), nullable=True)
    ip_prefix: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # How the session was started ("password", "oidc" or "proxy", F1.4); RP-initiated logout
    # applies to "oidc" sessions only.
    auth_method: Mapped[str] = mapped_column(
        String(16), nullable=False, default="password", server_default="password"
    )
    second_factor_verified: Mapped[bool] = mapped_column(
        Boolean(), nullable=False, default=False, server_default=false()
    )
    # The workspace chosen with the switcher; NULL means "the oldest membership" (F1.2).
    current_workspace_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )


class AuditEvent(AppendOnly, WorkspaceOwned, Base):
    """Append-only (enforced at flush).

    ``workspace_id`` is NULL for instance-level (auth and admin) events.
    """

    __tablename__ = "audit_events"
    __table_args__ = (
        Index("ix_audit_events_workspace_ts", "workspace_id", "ts"),
        Index("ix_audit_events_actor_ts", "actor_user_id", "ts"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    workspace_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("workspaces.id"),
        nullable=True,
        index=True,
        active_history=True,
    )
    actor_user_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    actor_type: Mapped[str] = mapped_column(String(16), nullable=False)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    data: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    ts: Mapped[datetime] = mapped_column(UtcDateTime(), nullable=False)
    ip_prefix: Mapped[str | None] = mapped_column(String(64), nullable=True)
    user_agent: Mapped[str | None] = mapped_column(String(200), nullable=True)


class AuthThrottle(Base):
    __tablename__ = "auth_throttles"
    __table_args__ = (
        UniqueConstraint("key_type", "key_hash", name="uq_auth_throttles_type_hash"),
        Index("ix_auth_throttles_updated_at", "updated_at"),
        CheckConstraint("length(key_hash) = 64", name="key_hash_sha256_length"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    key_type: Mapped[str] = mapped_column(String(16), nullable=False)
    key_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    failure_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    window_started_at: Mapped[datetime] = mapped_column(UtcDateTime(), nullable=False)
    blocked_until: Mapped[datetime | None] = mapped_column(UtcDateTime(), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime(), nullable=False)


class LoginTicket(Base):
    """Short-lived password-verified, second-factor-pending sign-in."""

    __tablename__ = "login_tickets"
    __table_args__ = (
        CheckConstraint("length(token_hash) = 64", name="token_hash_sha256_length"),
        Index("ix_login_tickets_expires_at", "expires_at"),
    )

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    # HMAC of the user's password hash when the ticket was issued (never the hash itself).
    password_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    replacement_password_hash: Mapped[str | None] = mapped_column(String(512), nullable=True)
    next_path: Mapped[str] = mapped_column(String(512), nullable=False, default="/")
    ip_key: Mapped[str] = mapped_column(String(64), nullable=False)
    ip_window_started_at: Mapped[datetime] = mapped_column(UtcDateTime(), nullable=False)
    ip_block_set: Mapped[datetime | None] = mapped_column(UtcDateTime(), nullable=True)
    # Wrong codes entered against this ticket; it is deleted at ``MAX_LOGIN_TICKET_ATTEMPTS``.
    code_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    require_instance_admin: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime(), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(UtcDateTime(), nullable=False)


class SetupState(Base):
    """Singleton row serializing first-run setup across concurrent requests."""

    __tablename__ = "setup_state"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    completed_at: Mapped[datetime | None] = mapped_column(UtcDateTime(), nullable=True)


class InstanceSettings(Base):
    """Instance-wide settings an administrator changes in the UI (pre-release A).

    A single row (``id = 1``), created by migration 0013; a missing row reads as the defaults.
    """

    __tablename__ = "instance_settings"
    __table_args__ = (
        CheckConstraint("id = 1", name="singleton"),
        CheckConstraint(
            "backup_daily_retention BETWEEN 0 AND 365", name="backup_daily_retention_valid"
        ),
        CheckConstraint(
            "backup_weekly_retention BETWEEN 0 AND 365", name="backup_weekly_retention_valid"
        ),
        CheckConstraint(
            "backup_monthly_retention BETWEEN 0 AND 365", name="backup_monthly_retention_valid"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # Any signed-in user may create a workspace (instance administrators always may).
    allow_workspace_creation: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=true()
    )
    email_notifications_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    notification_transport_available: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    # Open self-registration with a verified email (pre-release B, ADR-0017); effective only
    # with SMTP configured and without OIDC_ONLY.
    allow_registration: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    # Opt-in daily update check against GitHub releases (ADR-0023), with its last result: the
    # latest release tag seen and when the check last succeeded.
    check_for_updates: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    # Grandfather-father-son retention for scheduled database backups (F9.4).
    backup_daily_retention: Mapped[int] = mapped_column(
        Integer, nullable=False, default=7, server_default="7"
    )
    backup_weekly_retention: Mapped[int] = mapped_column(
        Integer, nullable=False, default=4, server_default="4"
    )
    backup_monthly_retention: Mapped[int] = mapped_column(
        Integer, nullable=False, default=6, server_default="6"
    )
    latest_release_tag: Mapped[str | None] = mapped_column(String(32), nullable=True)
    update_checked_at: Mapped[datetime | None] = mapped_column(UtcDateTime(), nullable=True)
    # Public demo mode (F9.11b): the last successful dataset rebuild, the failing exception
    # class after a failed one, and the builder version that produced the rows.
    demo_last_reset_at: Mapped[datetime | None] = mapped_column(UtcDateTime(), nullable=True)
    demo_last_reset_error: Mapped[str | None] = mapped_column(String(200), nullable=True)
    demo_dataset_version: Mapped[int | None] = mapped_column(Integer(), nullable=True)
    updated_at: Mapped[datetime | None] = mapped_column(UtcDateTime(), nullable=True)
    updated_by_user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


class EmailToken(Base):
    """A link sent by email (pre-release B, ADR-0017): registration or password reset.

    Only the SHA-256 of the 256-bit token is stored. A row is deleted when it is used, when a
    newer one replaces it (at most three live per address or user) and, for ``reset``, whenever
    the user's password changes or the account is deactivated.
    """

    __tablename__ = "email_tokens"
    __table_args__ = (
        UniqueConstraint("token_hash", name="uq_email_tokens_token_hash"),
        CheckConstraint("length(token_hash) = 64", name="token_hash_sha256_length"),
        CheckConstraint("purpose IN ('register', 'reset')", name="purpose_valid"),
        CheckConstraint("email = lower(email)", name="email_lowercase"),
        CheckConstraint("(purpose = 'reset') = (user_id IS NOT NULL)", name="reset_has_user"),
        Index("ix_email_tokens_purpose_email", "purpose", "email"),
        Index("ix_email_tokens_expires_at", "expires_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    purpose: Mapped[str] = mapped_column(String(16), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    email: Mapped[str] = mapped_column(String(320), nullable=False)
    user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True
    )
    locale: Mapped[str | None] = mapped_column(String(8), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime(), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(UtcDateTime(), nullable=False)
