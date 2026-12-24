"""Workspace archive export (F4.1)."""

from __future__ import annotations

import contextlib
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from importlib.metadata import version
from typing import Any, cast
from uuid import UUID

from sqlalchemy.orm import Session, sessionmaker

from assetboard import branding
from assetboard.config import Settings
from assetboard.db.engine import run_immediate
from assetboard.db.models.investments import AssetClass
from assetboard.db.models.ledger import Category
from assetboard.db.models.networth import NetWorthCategory
from assetboard.db.repositories import (
    AssetClassRepository,
    AuditEventRepository,
    AuditFilter,
    BondTermsRepository,
    BudgetLineRepository,
    CategoryRepository,
    CurrentWorkspaceRepository,
    FireEventRepository,
    FireLoanSettingRepository,
    FireScenarioRepository,
    FxRateRepository,
    IncomeSourceRepository,
    IncomeSourceTaxRuleRepository,
    InstallmentPlanRepository,
    InstrumentAllocationRepository,
    InstrumentRepository,
    InvestmentTransactionRepository,
    ItemValuationRepository,
    LoanBalanceCheckpointRepository,
    LoanCostComponentRepository,
    LoanOverpaymentRepository,
    LoanPaymentRepository,
    LoanRateChangeRepository,
    LoanRepository,
    LoanScenarioRepository,
    LoanTransferRepository,
    MonthStateRepository,
    NetWorthCategoryRepository,
    NetWorthItemRepository,
    NetWorthSnapshotRepository,
    PricePointRepository,
    PriceSourceConfigRepository,
    ReferenceRateRepository,
    ReferenceRateValueRepository,
    RiskTargetPolicyRepository,
    ScheduledItemRepository,
    ScheduledOccurrenceRepository,
    TaxRuleRepository,
    TaxRuleVersionRepository,
    TransactionRepository,
    WorkDayRepository,
    WorkLogRepository,
)
from assetboard.domain.archive import (
    ArchiveRows,
    AssetClassRow,
    BondTermsRow,
    BudgetLineRow,
    CategoryRow,
    FireEventRow,
    FireLoanSettingRow,
    FirePlanRow,
    FxRateRow,
    IncomeSourceRow,
    IncomeSourceTaxRuleRow,
    InstallmentPlanRow,
    InstrumentAllocationRow,
    InstrumentRow,
    InvestmentTransactionRow,
    ItemValuationRow,
    LoanBalanceCheckpointRow,
    LoanCostComponentRow,
    LoanOverpaymentRow,
    LoanPaymentRow,
    LoanRateChangeRow,
    LoanRow,
    LoanScenarioRow,
    LoanTransferRow,
    MonthRow,
    NetWorthCategoryRow,
    NetWorthItemRow,
    NetWorthSnapshotRow,
    PricePointRow,
    PriceSourceConfigRow,
    ReferenceRateRow,
    ReferenceRateValueRow,
    RiskTargetPolicyRow,
    ScheduledItemRow,
    ScheduledOccurrenceRow,
    TaxRuleRow,
    TaxRuleVersionRow,
    TransactionRow,
    WorkDayRow,
    WorkLogRow,
    decimal_text,
    lineage_id,
    timestamp_text,
    write_archive,
)
from assetboard.domain.categories import SEED, clean_name
from assetboard.domain.instruments import ASSET_CLASS_SEEDS, SeedAssetClass
from assetboard.domain.ledger_csv import plain_amount, plain_signed_amount
from assetboard.domain.networth import ASSET_SEEDS as NETWORTH_ASSET_SEEDS
from assetboard.domain.networth import LIABILITY_SEED as NETWORTH_LIABILITY_SEED
from assetboard.i18n import gettext
from assetboard.i18n.locale import SUPPORTED_LOCALES
from assetboard.services.archive_secrets import (
    collect_archive_secrets,
    encrypt_archive_secrets,
    validate_passphrase,
)
from assetboard.services.categories import ACTIVE_USAGE_SOURCES, usage_by_category
from assetboard.services.context import Context, Role, require_role, require_role_now
from assetboard.services.fire_linked import linked_inputs_in_session

ARCHIVE_INCLUDED_MODELS = frozenset(
    {
        "Category",
        "BudgetLine",
        "Transaction",
        "MonthState",
        "ScheduledItem",
        "ScheduledOccurrence",
        "IncomeSource",
        "IncomeSourceTaxRule",
        "WorkLog",
        "WorkDay",
        "TaxRule",
        "TaxRuleVersion",
        "NetWorthCategory",
        "NetWorthItem",
        "ItemValuation",
        "NetWorthSnapshot",
        "AssetClass",
        "RiskTargetPolicy",
        "Instrument",
        "InstrumentAllocation",
        "InvestmentTransaction",
        "BondTerms",
        "PricePoint",
        "FxRate",
        "PriceSourceConfig",
        "ReferenceRate",
        "ReferenceRateValue",
        "Loan",
        "LoanRateChange",
        "LoanTransfer",
        "LoanCostComponent",
        "LoanOverpayment",
        "LoanPayment",
        "LoanBalanceCheckpoint",
        "LoanScenario",
        "InstallmentPlan",
        "FireScenario",
        "FireEvent",
        "FireLoanSetting",
    }
)
ARCHIVE_SECRET_MODELS = {
    "NotificationChannel": (
        "Apprise URLs are secrets; exported only when the owner includes the encrypted "
        "secrets member"
    ),
}
ARCHIVE_EXCLUDED_MODELS = {
    "ApiToken": "API credentials belong to instance membership, not portable data",
    "ApiTransactionKey": "API retry state belongs to a specific credential and instance",
    "Membership": "workspace membership is instance access control",
    "Invitation": "invitations are not financial workspace data",
    "AuditEvent": "audit history is intentionally not portable",
    "ImportBatch": "temporary import state and user reports are not portable",
    "ImportCategoryMapping": (
        "remembered import choices are workspace import preferences, not ledger data"
    ),
    "DashboardPreference": (
        "the Home widget layout is a per-user interface preference, not financial data"
    ),
    "NotificationLog": "notification delivery history is not portable",
    "ProviderError": "provider error logs are operational and not portable",
}


# A restore target must hold no workspace data. The untouched suggested set is the one
# exception: it is deleted by the restore itself. Later milestones add their tables here, as
# ``services.workspaces.BASE_CURRENCY_LOCKS`` does for amounts.
def _expected_suggested_categories(locale: str) -> set[tuple[str, str, str, str, int]]:
    positions: dict[str, int] = {}
    expected: set[tuple[str, str, str, str, int]] = set()
    for seed in SEED:
        name = clean_name(gettext(seed.name, locale))
        kind = seed.kind.value
        position = positions.get(kind, 0)
        positions[kind] = position + 1
        expected.add((name, kind, seed.treatment.value, seed.color, position))
    return expected


def suggested_categories_to_remove(
    session: Session, ctx: Context, *, ignore_deleted_transactions: bool = False
) -> list[Category]:
    """The untouched suggested categories a restore may delete before writing its own.

    "Untouched" means the exact suggested set (in a supported locale), unedited and unreferenced
    by active rows, with the automatic seed audit event proving it came from workspace creation.
    ``ignore_deleted_transactions`` is used by restore, which treats a tombstone as empty state.
    Anything else makes the workspace non-empty.
    """
    categories = CategoryRepository(session, ctx).ordered()
    if len(categories) != len(SEED):
        return []
    if any(category.archived_at is not None for category in categories):
        return []
    if any(category.updated_at != category.created_at for category in categories):
        return []
    seed_events = AuditEventRepository(session, ctx).page(
        AuditFilter(actions={"category.seeded"}), limit=100
    )
    automatic = [event for event in seed_events if event.data.get("automatic") is True]
    if not automatic:
        return []
    seeded_at = automatic[0].ts
    # A later manual "Add suggested categories" makes the set a user action, not the untouched
    # automatic seed, even if its rows happen to look the same.
    if any(
        event.ts > seeded_at for event in seed_events if event.data.get("automatic") is not True
    ):
        return []
    # Seeding creates the rows and then the audit event in one transaction; a real clock may
    # tick between the two, so allow a small window instead of exact equality.
    if any(
        not (seeded_at <= category.created_at <= seeded_at + timedelta(seconds=5))
        for category in categories
    ):
        return []
    usage = usage_by_category(
        session,
        ctx,
        sources=ACTIVE_USAGE_SOURCES if ignore_deleted_transactions else None,
    )
    if any(usage.get(category.id) is not None for category in categories):
        return []
    actual = {
        (category.name, category.kind, category.treatment, category.color, category.sort_order)
        for category in categories
    }
    if not any(actual == _expected_suggested_categories(locale) for locale in SUPPORTED_LOCALES):
        return []
    return categories


def _expected_suggested_networth_categories(
    locale: str,
) -> list[set[tuple[str, str, str, int]]]:
    """Every shipped suggested set, so an old untouched seed still counts as empty."""
    candidates: list[set[tuple[str, str, str, int]]] = []
    for asset_seed in NETWORTH_ASSET_SEEDS:
        positions: dict[str, int] = {}
        expected: set[tuple[str, str, str, int]] = set()
        for seed in (*asset_seed, *NETWORTH_LIABILITY_SEED):
            name = clean_name(gettext(seed.name, locale))
            side = seed.side.value
            position = positions.get(side, 0)
            positions[side] = position + 1
            expected.add((name, side, seed.color, position))
        candidates.append(expected)
    return candidates


def suggested_networth_categories_to_remove(
    session: Session, ctx: Context
) -> list[NetWorthCategory]:
    """The untouched suggested net-worth categories a restore may delete.

    Mirrors the ledger rule: exact suggested set in a supported locale, unedited, unused, with
    the automatic ``networth_category.seeded`` event; a later manual seed makes it user data.
    """
    categories = NetWorthCategoryRepository(session, ctx).ordered()
    candidate_sizes = {len(asset) + len(NETWORTH_LIABILITY_SEED) for asset in NETWORTH_ASSET_SEEDS}
    if len(categories) not in candidate_sizes:
        return []
    if any(category.archived_at is not None for category in categories):
        return []
    if any(category.updated_at != category.created_at for category in categories):
        return []
    if (
        NetWorthItemRepository(session, ctx).any_exists()
        or ItemValuationRepository(session, ctx).any_exists()
        or NetWorthSnapshotRepository(session, ctx).any_exists()
    ):
        return []
    seed_events = AuditEventRepository(session, ctx).page(
        AuditFilter(actions={"networth_category.seeded"}), limit=100
    )
    automatic = [event for event in seed_events if event.data.get("automatic") is True]
    if not automatic:
        return []
    seeded_at = automatic[0].ts
    if any(
        event.ts > seeded_at for event in seed_events if event.data.get("automatic") is not True
    ):
        return []
    if any(
        not (seeded_at <= category.created_at <= seeded_at + timedelta(seconds=5))
        for category in categories
    ):
        return []
    actual = {
        (category.name, category.side, category.color, category.sort_order)
        for category in categories
    }
    if not any(
        actual == expected
        for locale in SUPPORTED_LOCALES
        for expected in _expected_suggested_networth_categories(locale)
    ):
        return []
    return list(categories)


def _expected_suggested_asset_classes(
    locale: str, seeds: tuple[SeedAssetClass, ...]
) -> list[set[tuple[str, bool, str, int, str | None]]]:
    """The shipped suggested set, with and without the F6.11 tiers.

    A workspace seeded before F6.11 has the same rows but empty risk tiers, because F6.11
    deliberately did not migrate existing data. Both forms are untouched suggested data.
    """
    candidates: list[set[tuple[str, bool, str, int, str | None]]] = []
    for risk_tiers in (False, True):
        expected: set[tuple[str, bool, str, int, str | None]] = set()
        for position, seed in enumerate(seeds):
            name = clean_name(gettext(seed.name, locale))
            tier = seed.risk_tier.value if risk_tiers and seed.risk_tier is not None else None
            expected.add((name, seed.investable, seed.color, position, tier))
        candidates.append(expected)
    return candidates


def suggested_asset_classes_to_remove(session: Session, ctx: Context) -> list[AssetClass]:
    """The untouched suggested asset classes a restore may delete before writing its own."""
    classes = AssetClassRepository(session, ctx).ordered()
    if not classes:
        return []
    candidate_sizes = {len(seeds) for seeds in ASSET_CLASS_SEEDS}
    if len(classes) not in candidate_sizes:
        return []
    if any(row.archived_at is not None for row in classes):
        return []
    if any(row.updated_at != row.created_at for row in classes):
        return []
    if (
        InstrumentRepository(session, ctx).any_exists()
        or InstrumentAllocationRepository(session, ctx).any_exists()
        or InvestmentTransactionRepository(session, ctx).any_exists()
        or BondTermsRepository(session, ctx).any_exists()
        or PricePointRepository(session, ctx).any_exists()
        or FxRateRepository(session, ctx).any_exists()
        or PriceSourceConfigRepository(session, ctx).any_exists()
    ):
        return []
    seed_events = AuditEventRepository(session, ctx).page(
        AuditFilter(actions={"asset_class.seeded"}), limit=100
    )
    automatic = [event for event in seed_events if event.data.get("automatic") is True]
    if not automatic:
        return []
    seeded_at = automatic[0].ts
    if any(
        event.ts > seeded_at for event in seed_events if event.data.get("automatic") is not True
    ):
        return []
    if any(
        not (seeded_at <= row.created_at <= seeded_at + timedelta(seconds=5)) for row in classes
    ):
        return []
    actual = {
        (
            row.name,
            row.investable,
            row.color,
            row.sort_order,
            row.risk_tier,
        )
        for row in classes
    }
    if not any(
        actual == expected
        for locale in SUPPORTED_LOCALES
        for seeds in ASSET_CLASS_SEEDS
        for expected in _expected_suggested_asset_classes(locale, seeds)
    ):
        return []
    return list(classes)


def _has_unexpected_asset_classes(session: Session, ctx: Context) -> bool:
    classes = AssetClassRepository(session, ctx).list()
    if not classes:
        return False
    return not suggested_asset_classes_to_remove(session, ctx)


def _has_unexpected_categories(session: Session, ctx: Context) -> bool:
    categories = CategoryRepository(session, ctx).list()
    if not categories:
        return False
    return not suggested_categories_to_remove(session, ctx)


def _has_unexpected_active_categories(session: Session, ctx: Context) -> bool:
    categories = CategoryRepository(session, ctx).list()
    if not categories:
        return False
    return not suggested_categories_to_remove(session, ctx, ignore_deleted_transactions=True)


def _has_unexpected_networth_categories(session: Session, ctx: Context) -> bool:
    categories = NetWorthCategoryRepository(session, ctx).list()
    if not categories:
        return False
    return not suggested_networth_categories_to_remove(session, ctx)


def _has_networth_items(session: Session, ctx: Context) -> bool:
    return NetWorthItemRepository(session, ctx).any_exists()


def _has_item_valuations(session: Session, ctx: Context) -> bool:
    return ItemValuationRepository(session, ctx).any_exists()


def _has_networth_snapshots(session: Session, ctx: Context) -> bool:
    return NetWorthSnapshotRepository(session, ctx).any_exists()


def _has_instruments(session: Session, ctx: Context) -> bool:
    return InstrumentRepository(session, ctx).any_exists()


def _has_instrument_allocations(session: Session, ctx: Context) -> bool:
    return InstrumentAllocationRepository(session, ctx).any_exists()


def _has_investment_transactions(session: Session, ctx: Context) -> bool:
    return InvestmentTransactionRepository(session, ctx).any_exists()


def _has_bond_terms(session: Session, ctx: Context) -> bool:
    return BondTermsRepository(session, ctx).any_exists()


def _has_price_points(session: Session, ctx: Context) -> bool:
    return PricePointRepository(session, ctx).any_exists()


def _has_fx_rates(session: Session, ctx: Context) -> bool:
    return FxRateRepository(session, ctx).any_exists()


def _has_price_source_configs(session: Session, ctx: Context) -> bool:
    return PriceSourceConfigRepository(session, ctx).any_exists()


def _has_transactions(session: Session, ctx: Context) -> bool:
    return TransactionRepository(session, ctx).any_exists()


def _has_active_transactions(session: Session, ctx: Context) -> bool:
    return TransactionRepository(session, ctx).any_active_exists()


def _has_budget_lines(session: Session, ctx: Context) -> bool:
    return BudgetLineRepository(session, ctx).any_exists()


def _has_month_states(session: Session, ctx: Context) -> bool:
    return MonthStateRepository(session, ctx).any_exists()


def _has_closed_month_states(session: Session, ctx: Context) -> bool:
    # A row survives reopening; only a currently closed month is data a restore must not erase.
    return bool(MonthStateRepository(session, ctx).closed_months())


def _has_scheduled_items(session: Session, ctx: Context) -> bool:
    return ScheduledItemRepository(session, ctx).any_exists()


def _has_scheduled_occurrences(session: Session, ctx: Context) -> bool:
    return ScheduledOccurrenceRepository(session, ctx).any_exists()


def _has_income_sources(session: Session, ctx: Context) -> bool:
    return IncomeSourceRepository(session, ctx).any_exists()


def _has_income_source_tax_rules(session: Session, ctx: Context) -> bool:
    return IncomeSourceTaxRuleRepository(session, ctx).any_exists()


def _has_work_logs(session: Session, ctx: Context) -> bool:
    return WorkLogRepository(session, ctx).any_exists()


def _has_work_days(session: Session, ctx: Context) -> bool:
    return WorkDayRepository(session, ctx).any_exists()


def _has_tax_rules(session: Session, ctx: Context) -> bool:
    return TaxRuleRepository(session, ctx).any_exists()


def _has_tax_rule_versions(session: Session, ctx: Context) -> bool:
    return TaxRuleVersionRepository(session, ctx).any_exists()


def _has_loans(session: Session, ctx: Context) -> bool:
    return LoanRepository(session, ctx).any_exists()


def _has_loan_rate_changes(session: Session, ctx: Context) -> bool:
    return LoanRateChangeRepository(session, ctx).any_exists()


def _has_loan_transfers(session: Session, ctx: Context) -> bool:
    return LoanTransferRepository(session, ctx).any_exists()


def _has_loan_cost_components(session: Session, ctx: Context) -> bool:
    return LoanCostComponentRepository(session, ctx).any_exists()


def _has_loan_overpayments(session: Session, ctx: Context) -> bool:
    return LoanOverpaymentRepository(session, ctx).any_exists()


def _has_loan_balance_checkpoints(session: Session, ctx: Context) -> bool:
    return LoanBalanceCheckpointRepository(session, ctx).any_exists()


def _has_loan_scenarios(session: Session, ctx: Context) -> bool:
    return LoanScenarioRepository(session, ctx).any_exists()


def _has_loan_payments(session: Session, ctx: Context) -> bool:
    return LoanPaymentRepository(session, ctx).any_exists()


def _has_installment_plans(session: Session, ctx: Context) -> bool:
    return InstallmentPlanRepository(session, ctx).any_exists()


def _has_fire_scenarios(session: Session, ctx: Context) -> bool:
    return FireScenarioRepository(session, ctx).any_exists()


def _has_fire_events(session: Session, ctx: Context) -> bool:
    return FireEventRepository(session, ctx).any_exists()


def _has_fire_loan_settings(session: Session, ctx: Context) -> bool:
    return FireLoanSettingRepository(session, ctx).any_exists()


def _has_reference_rates(session: Session, ctx: Context) -> bool:
    return ReferenceRateRepository(session, ctx).any_exists()


def _has_reference_rate_values(session: Session, ctx: Context) -> bool:
    return ReferenceRateValueRepository(session, ctx).any_exists()


EMPTINESS_CHECKS = (
    _has_unexpected_categories,
    _has_transactions,
    _has_budget_lines,
    _has_month_states,
    _has_scheduled_items,
    _has_scheduled_occurrences,
    _has_income_sources,
    _has_income_source_tax_rules,
    _has_work_logs,
    _has_work_days,
    _has_tax_rules,
    _has_tax_rule_versions,
    _has_unexpected_networth_categories,
    _has_networth_items,
    _has_item_valuations,
    _has_networth_snapshots,
    _has_unexpected_asset_classes,
    _has_instruments,
    _has_instrument_allocations,
    _has_investment_transactions,
    _has_bond_terms,
    _has_price_points,
    _has_fx_rates,
    _has_price_source_configs,
    _has_reference_rates,
    _has_reference_rate_values,
    _has_loans,
    _has_loan_rate_changes,
    _has_loan_transfers,
    _has_loan_cost_components,
    _has_loan_overpayments,
    _has_loan_balance_checkpoints,
    _has_loan_scenarios,
    _has_loan_payments,
    _has_installment_plans,
    _has_fire_scenarios,
    _has_fire_events,
    _has_fire_loan_settings,
)


_RESTORE_VARIANTS = {
    _has_transactions: _has_active_transactions,
    _has_month_states: _has_closed_month_states,
    _has_unexpected_categories: _has_unexpected_active_categories,
}
# Restore treats soft-deleted transactions and open month states as empty-state rows: it
# clears them before writing the archive. Every other caller (demo builder, CLI) keeps the
# strict checks, because it does not clear those rows.
RESTORE_EMPTINESS_CHECKS = tuple(_RESTORE_VARIANTS.get(check, check) for check in EMPTINESS_CHECKS)


def workspace_is_empty(session: Session, ctx: Context, *, restore: bool = False) -> bool:
    """Whether the workspace has no data (strict), or no data a restore must preserve."""
    checks = RESTORE_EMPTINESS_CHECKS if restore else EMPTINESS_CHECKS
    return not any(check(session, ctx) for check in checks)


def restore_available(factory: sessionmaker[Session], ctx: Context) -> bool:
    """Whether the data page should offer restore mode (owners only, empty workspace)."""
    if ctx.role is not Role.OWNER:
        return False
    with factory() as session:
        return workspace_is_empty(session, ctx, restore=True)


def _breakdown_for_export(breakdown: object, category_lineage: Mapping[UUID, UUID]) -> str:
    """Snapshot breakdown JSON with category ids replaced by their exported lineage ids.

    Unknown ids (a removed category, a later format) stay as they are. Compact and sorted so
    two exports of the same data are byte-identical.
    """
    data: dict[str, object] = {}
    if isinstance(breakdown, Mapping):
        source = cast("Mapping[object, object]", breakdown)
        data = {str(key): value for key, value in source.items()}
    categories = data.get("categories")
    if isinstance(categories, list):
        converted: list[object] = []
        for entry in cast("list[object]", categories):
            if not isinstance(entry, Mapping):
                converted.append(entry)
                continue
            row = dict(cast("Mapping[str, object]", entry))
            raw_id = row.get("category_id")
            if isinstance(raw_id, str):
                with contextlib.suppress(ValueError):
                    row["category_id"] = str(category_lineage.get(UUID(raw_id), UUID(raw_id)))
            converted.append(row)
        data["categories"] = converted
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


@dataclass(frozen=True, slots=True)
class WorkspaceArchive:
    content: bytes
    filename: str


def export_workspace(
    factory: sessionmaker[Session],
    ctx: Context,
    *,
    include_secrets: bool = False,
    passphrase: str | None = None,
    settings: Settings | None = None,
) -> WorkspaceArchive:
    """Export the complete ledger and record a content-free audit event.

    ``include_secrets`` is owner-only and requires a passphrase; the encrypted member is built
    after the database transaction commits so its key derivation does not hold the write lock.
    """
    if include_secrets:
        require_role(ctx, Role.OWNER)
        if settings is None:
            raise ValueError("instance settings are required for secrets")
        passphrase = validate_passphrase(passphrase)
    else:
        passphrase = None
    if include_secrets:
        assert settings is not None
    require_role(ctx, Role.EDITOR)

    def export(session: Session) -> tuple[ArchiveRows, datetime, str, dict[str, object] | None]:
        require_role_now(session, ctx, Role.OWNER if include_secrets else Role.EDITOR)
        workspace_repository = CurrentWorkspaceRepository(session, ctx)
        # Ledger writers take this workspace lock too, keeping the files mutually consistent.
        workspace_repository.lock(exclusive=True)
        workspace = workspace_repository.get()
        categories = CategoryRepository(session, ctx).ordered()
        categories_by_id = {category.id: category for category in categories}
        export_categories = sorted(
            categories,
            key=lambda row: (
                row.kind,
                row.archived_at is not None,
                row.sort_order,
                row.name_key,
                lineage_id(row.id, row.import_key),  # the exported id, stable across restores
            ),
        )
        category_rank = {
            category.id: position for position, category in enumerate(export_categories)
        }

        category_rows = tuple(
            CategoryRow(
                id=str(lineage_id(category.id, category.import_key)),
                kind=category.kind,
                name=category.name,
                treatment=category.treatment,
                color=category.color,
                sort_order=category.sort_order,
                archived_at=timestamp_text(category.archived_at),
            )
            for category in export_categories
        )
        budget_lines = sorted(
            BudgetLineRepository(session, ctx).list(),
            key=lambda line: (line.month, category_rank[line.category_id]),
        )
        budget_rows = tuple(
            BudgetLineRow(
                month=line.month.strftime("%Y-%m"),
                kind=categories_by_id[line.category_id].kind,
                category=categories_by_id[line.category_id].name,
                planned=plain_amount(line.planned_minor, line.currency),
                currency=line.currency,
                category_id=str(
                    lineage_id(
                        categories_by_id[line.category_id].id,
                        categories_by_id[line.category_id].import_key,
                    )
                ),
            )
            for line in budget_lines
        )
        transactions = sorted(
            TransactionRepository(session, ctx).list(),
            key=lambda row: (row.date, row.created_at, row.id),
        )
        transaction_lineage = {row.id: lineage_id(row.id, row.import_key) for row in transactions}
        month_rows = tuple(
            MonthRow(
                month=row.month.strftime("%Y-%m"),
                closed_at=timestamp_text(row.closed_at),
                plan_started_at=timestamp_text(row.plan_started_at),
            )
            for row in sorted(MonthStateRepository(session, ctx).list(), key=lambda row: row.month)
        )
        networth_categories = NetWorthCategoryRepository(session, ctx).ordered()
        networth_category_rank = {
            category.id: position for position, category in enumerate(networth_categories)
        }
        networth_category_lineage = {
            category.id: lineage_id(category.id, category.import_key)
            for category in networth_categories
        }
        networth_category_rows = tuple(
            NetWorthCategoryRow(
                id=str(networth_category_lineage[category.id]),
                side=category.side,
                name=category.name,
                color=category.color,
                sort_order=category.sort_order,
                archived_at=timestamp_text(category.archived_at),
            )
            for category in networth_categories
        )
        networth_items = sorted(
            NetWorthItemRepository(session, ctx).ordered(),
            key=lambda row: (
                row.side,
                networth_category_rank[row.category_id],
                row.name,
                str(lineage_id(row.id, row.import_key)),
            ),
        )
        asset_classes = sorted(
            AssetClassRepository(session, ctx).ordered(),
            key=lambda row: (
                row.archived_at is not None,
                row.sort_order,
                row.name_key,
                lineage_id(row.id, row.import_key),
            ),
        )
        asset_class_rank = {row.id: index for index, row in enumerate(asset_classes)}
        asset_class_lineage = {row.id: lineage_id(row.id, row.import_key) for row in asset_classes}
        instruments = InstrumentRepository(session, ctx).ordered()
        instrument_rank = {row.id: index for index, row in enumerate(instruments)}
        instrument_lineage = {row.id: lineage_id(row.id, row.import_key) for row in instruments}
        reference_rates = ReferenceRateRepository(session, ctx).ordered()
        reference_rate_rank = {row.id: index for index, row in enumerate(reference_rates)}
        reference_rates_by_id = {row.id: row for row in reference_rates}
        loans = sorted(
            LoanRepository(session, ctx).ordered(),
            key=lambda row: (
                row.name,
                row.kind,
                row.archived_at is not None,
                str(row.id),
            ),
        )
        loan_rank = {row.id: index for index, row in enumerate(loans)}
        loans_by_id = {row.id: row for row in loans}
        loan_lineage = {row.id: row.id for row in loans}
        category_lineage = {
            category.id: lineage_id(category.id, category.import_key) for category in categories
        }

        tax_rules = sorted(
            TaxRuleRepository(session, ctx).ordered(),
            key=lambda row: (row.name, row.archived_at is not None, str(row.id)),
        )
        tax_rule_rank = {row.id: index for index, row in enumerate(tax_rules)}
        tax_rules_by_id = {row.id: row for row in tax_rules}
        tax_rule_rows = tuple(
            TaxRuleRow(
                id=str(row.id),
                name=row.name,
                kind=row.kind,
                base=row.base,
                payment_day=row.payment_day,
                payment_timing=row.payment_timing,
                payment_category_id=(
                    str(category_lineage[row.payment_category_id])
                    if row.payment_category_id is not None
                    and row.payment_category_id in category_lineage
                    else None
                ),
                payment_category=(
                    categories_by_id[row.payment_category_id].name
                    if row.payment_category_id is not None
                    and row.payment_category_id in categories_by_id
                    else ""
                ),
                notes=row.notes,
                archived_at=timestamp_text(row.archived_at),
            )
            for row in tax_rules
        )
        tax_versions = sorted(
            TaxRuleVersionRepository(session, ctx).all_for_rules(),
            key=lambda row: (
                tax_rule_rank.get(row.tax_rule_id, len(tax_rules)),
                row.effective_from,
                str(row.id),
            ),
        )
        tax_rule_version_rows = tuple(
            TaxRuleVersionRow(
                id=str(row.id),
                tax_rule_id=str(row.tax_rule_id),
                tax_rule=tax_rules_by_id[row.tax_rule_id].name,
                effective_from=row.effective_from.isoformat(),
                mode=row.mode,
                rate_bp=row.rate_bp,
                fixed_amount=(
                    plain_amount(row.fixed_minor, workspace.base_currency)
                    if row.fixed_minor is not None
                    else ""
                ),
            )
            for row in tax_versions
        )
        income_sources = sorted(
            IncomeSourceRepository(session, ctx).ordered(),
            key=lambda row: (row.name, row.archived_at is not None, str(row.id)),
        )
        income_source_rank = {row.id: index for index, row in enumerate(income_sources)}
        income_sources_by_id = {row.id: row for row in income_sources}
        income_source_rows = tuple(
            IncomeSourceRow(
                id=str(row.id),
                name=row.name,
                kind=row.kind,
                category_id=str(category_lineage[row.category_id]),
                category=categories_by_id[row.category_id].name,
                currency=row.currency,
                fixed_amount=(
                    plain_amount(row.fixed_minor, row.currency)
                    if row.fixed_minor is not None
                    else ""
                ),
                rate=(
                    plain_amount(row.rate_minor, row.currency) if row.rate_minor is not None else ""
                ),
                unit_label=row.unit_label,
                default_units_per_click=(
                    decimal_text(row.default_units_per_click)
                    if row.default_units_per_click is not None
                    else ""
                ),
                pay_day=row.pay_day,
                pay_lag_months=row.pay_lag_months,
                expected_mode=row.expected_mode,
                expected_units=(
                    decimal_text(row.expected_units) if row.expected_units is not None else ""
                ),
                average_months=row.average_months,
                active_from=row.active_from.isoformat(),
                active_to=row.active_to.isoformat() if row.active_to else None,
                archived_at=timestamp_text(row.archived_at),
            )
            for row in income_sources
        )
        attachments = sorted(
            (
                attachment
                for source in income_sources
                for attachment in IncomeSourceTaxRuleRepository(session, ctx).for_source(source.id)
            ),
            key=lambda row: (
                income_source_rank[row.income_source_id],
                row.sort_order,
                str(row.id),
            ),
        )
        income_source_tax_rule_rows = tuple(
            IncomeSourceTaxRuleRow(
                id=str(row.id),
                income_source_id=str(row.income_source_id),
                income_source=income_sources_by_id[row.income_source_id].name,
                tax_rule_id=str(row.tax_rule_id),
                tax_rule=tax_rules_by_id[row.tax_rule_id].name,
                sort_order=row.sort_order,
                generate_payment="true" if row.generate_payment else "false",
                payment_category_id=(
                    str(category_lineage[row.payment_category_id])
                    if row.payment_category_id is not None
                    and row.payment_category_id in category_lineage
                    else None
                ),
                payment_category=(
                    categories_by_id[row.payment_category_id].name
                    if row.payment_category_id is not None
                    and row.payment_category_id in categories_by_id
                    else ""
                ),
                due_day=row.due_day,
                due_month_offset=row.due_month_offset,
            )
            for row in attachments
        )
        work_logs = sorted(
            (
                log
                for source in income_sources
                for log in WorkLogRepository(session, ctx).for_source(source.id)
            ),
            key=lambda row: (income_source_rank[row.income_source_id], row.work_month, str(row.id)),
        )
        work_log_rows = tuple(
            WorkLogRow(
                id=str(row.id),
                income_source_id=str(row.income_source_id),
                income_source=income_sources_by_id[row.income_source_id].name,
                work_month=row.work_month.strftime("%Y-%m"),
                units=decimal_text(row.units),
                derived_from_days="true" if row.derived_from_days else "false",
            )
            for row in work_logs
        )
        work_days = sorted(
            (
                day
                for source in income_sources
                for day in WorkDayRepository(session, ctx).for_month(
                    source.id, date(1900, 1, 1), date(2199, 12, 31)
                )
            ),
            key=lambda row: (income_source_rank[row.income_source_id], row.work_date, str(row.id)),
        )
        work_day_rows = tuple(
            WorkDayRow(
                id=str(row.id),
                income_source_id=str(row.income_source_id),
                income_source=income_sources_by_id[row.income_source_id].name,
                work_date=row.work_date.isoformat(),
                units=decimal_text(row.units),
            )
            for row in work_days
        )
        scheduled_items = sorted(
            ScheduledItemRepository(session, ctx).ordered(),
            key=lambda row: (row.name, row.archived_at is not None, str(row.id)),
        )
        scheduled_items_by_id = {row.id: row for row in scheduled_items}
        scheduled_item_rows = tuple(
            ScheduledItemRow(
                id=str(row.id),
                name=row.name,
                direction=row.direction,
                category_id=str(category_lineage[row.category_id]),
                category=categories_by_id[row.category_id].name,
                loan_id=(
                    str(loan_lineage[row.loan_id])
                    if row.loan_id is not None and row.loan_id in loan_lineage
                    else None
                ),
                loan=(
                    loans_by_id[row.loan_id].name
                    if row.loan_id is not None and row.loan_id in loans_by_id
                    else ""
                ),
                amount_mode=row.amount_mode,
                amount=plain_amount(row.amount_minor, row.currency),
                currency=row.currency,
                start_date=row.start_date.isoformat(),
                end_date=row.end_date.isoformat() if row.end_date else None,
                max_count=row.max_count,
                freq=row.freq,
                interval=row.interval,
                weekdays=json.dumps(sorted(set(row.weekdays)), separators=(",", ":")),
                month_day=row.month_day,
                month=row.month,
                weekend_policy=row.weekend_policy,
                notes=row.notes,
                auto_post="true" if row.auto_post else "false",
                is_tax="true" if row.is_tax else "false",
                reminder_lead_days=row.reminder_lead_days,
                paused_at=timestamp_text(row.paused_at),
                archived_at=timestamp_text(row.archived_at),
            )
            for row in scheduled_items
        )
        occurrences = sorted(
            [
                occurrence
                for item in scheduled_items
                for occurrence in ScheduledOccurrenceRepository(session, ctx).for_item(item.id)
            ]
            + [
                occurrence
                for source in income_sources
                for occurrence in ScheduledOccurrenceRepository(session, ctx).for_income_source(
                    source.id
                )
            ],
            key=lambda row: (
                row.parent_occurrence_id is not None,
                row.due_date,
                row.created_at,
                str(row.id),
            ),
        )
        # A tax occurrence hangs off an income occurrence, so it is collected through its parent.
        parent_ids = {row.id for row in occurrences}
        children = [
            occurrence
            for parent_id in parent_ids
            for occurrence in ScheduledOccurrenceRepository(session, ctx).children(parent_id)
        ]
        occurrences = sorted(
            {row.id: row for row in (*occurrences, *children)}.values(),
            key=lambda row: (
                row.parent_occurrence_id is not None,
                row.due_date,
                row.created_at,
                str(row.id),
            ),
        )
        occurrence_rows = tuple(
            ScheduledOccurrenceRow(
                id=str(row.id),
                scheduled_item_id=(
                    str(row.scheduled_item_id) if row.scheduled_item_id is not None else None
                ),
                scheduled_item=(
                    scheduled_items_by_id[row.scheduled_item_id].name
                    if row.scheduled_item_id is not None
                    and row.scheduled_item_id in scheduled_items_by_id
                    else ""
                ),
                income_source_id=(
                    str(row.income_source_id) if row.income_source_id is not None else None
                ),
                income_source=(
                    income_sources_by_id[row.income_source_id].name
                    if row.income_source_id is not None
                    and row.income_source_id in income_sources_by_id
                    else ""
                ),
                work_month=row.work_month.strftime("%Y-%m") if row.work_month else None,
                parent_occurrence_id=(
                    str(row.parent_occurrence_id) if row.parent_occurrence_id is not None else None
                ),
                income_source_tax_rule_id=(
                    str(row.income_source_tax_rule_id)
                    if row.income_source_tax_rule_id is not None
                    else None
                ),
                direction=row.direction,
                category_id=str(category_lineage[row.category_id]),
                category=categories_by_id[row.category_id].name,
                nominal_date=row.nominal_date.isoformat(),
                due_date=row.due_date.isoformat(),
                expected=plain_amount(row.expected_minor, row.currency),
                currency=row.currency,
                amount_state=row.amount_state,
                status=row.status,
                generated_by=row.generated_by,
                transaction_id=(
                    str(transaction_lineage[row.transaction_id])
                    if row.transaction_id is not None and row.transaction_id in transaction_lineage
                    else None
                ),
                previous_transaction_id=(
                    str(transaction_lineage[row.previous_transaction_id])
                    if row.previous_transaction_id is not None
                    and row.previous_transaction_id in transaction_lineage
                    else None
                ),
                rescheduled_at=timestamp_text(row.rescheduled_at),
                amount_overridden="true" if row.amount_overridden else "false",
                label=row.label,
            )
            for row in occurrences
        )
        occurrence_by_transaction: dict[UUID, str] = {}
        for row in occurrence_rows:
            if row.transaction_id:
                occurrence_by_transaction.setdefault(UUID(row.transaction_id), row.id)
        transaction_rows = tuple(
            TransactionRow(
                date=row.date.isoformat(),
                direction=row.direction,
                amount=plain_amount(row.amount_minor, row.currency),
                currency=row.currency,
                category=categories_by_id[row.category_id].name,
                description=row.description,
                category_id=str(category_lineage[row.category_id]),
                id=str(lineage_id(row.id, row.import_key)),
                deleted_at=timestamp_text(row.deleted_at),
                source=row.source,
                scheduled_occurrence_id=occurrence_by_transaction.get(
                    lineage_id(row.id, row.import_key)
                ),
            )
            for row in transactions
        )
        networth_items_by_id = {item.id: item for item in networth_items}
        networth_item_rank = {item.id: position for position, item in enumerate(networth_items)}
        networth_item_rows = tuple(
            NetWorthItemRow(
                id=str(lineage_id(item.id, item.import_key)),
                side=item.side,
                category=networth_categories[networth_category_rank[item.category_id]].name,
                category_id=str(networth_category_lineage[item.category_id]),
                name=item.name,
                currency=item.currency,
                notes=item.notes,
                acquired_on=item.acquired_on.isoformat() if item.acquired_on else None,
                valuation_mode=item.valuation_mode,
                link_type=item.link_type,
                link_id=(
                    str(asset_class_lineage[item.link_id])
                    if item.link_id is not None
                    and item.link_type == "portfolio_asset_class"
                    and item.link_id in asset_class_lineage
                    else (
                        str(instrument_lineage[item.link_id])
                        if item.link_id is not None
                        and item.link_type == "portfolio_holding"
                        and item.link_id in instrument_lineage
                        else (
                            str(loan_lineage[item.link_id])
                            if item.link_id is not None
                            and item.link_type == "loan_balance"
                            and item.link_id in loan_lineage
                            else (str(item.link_id) if item.link_id else None)
                        )
                    )
                ),
                include_in_net_worth="true" if item.include_in_net_worth else "false",
                investable="true" if item.investable else "false",
                archived_at=timestamp_text(item.archived_at),
                estimate_between="true" if item.estimate_between else "false",
            )
            for item in networth_items
        )
        valuations = sorted(
            ItemValuationRepository(session, ctx).for_items(list(networth_items_by_id)),
            key=lambda row: (
                networth_item_rank[row.item_id],
                row.as_of,
                row.created_at,
                str(row.id),
            ),
        )
        item_valuation_rows = tuple(
            ItemValuationRow(
                id=str(lineage_id(row.id, row.import_key)),
                item_id=str(
                    lineage_id(
                        networth_items_by_id[row.item_id].id,
                        networth_items_by_id[row.item_id].import_key,
                    )
                ),
                item=networth_items_by_id[row.item_id].name,
                as_of=row.as_of.isoformat(),
                value=plain_amount(row.value_minor, row.currency),
                currency=row.currency,
                note=row.note,
                created_at=timestamp_text(row.created_at),
            )
            for row in valuations
        )
        snapshots = sorted(
            NetWorthSnapshotRepository(session, ctx).for_range(None),
            key=lambda row: (row.as_of, row.source, row.created_at, str(row.id)),
        )
        networth_snapshot_rows = tuple(
            NetWorthSnapshotRow(
                id=str(lineage_id(row.id, row.import_key)),
                as_of=row.as_of.isoformat(),
                assets=plain_amount(row.assets_minor, row.currency),
                liabilities=plain_amount(row.liabilities_minor, row.currency),
                currency=row.currency,
                breakdown=_breakdown_for_export(row.breakdown, networth_category_lineage),
                source=row.source,
            )
            for row in snapshots
        )
        reference_rate_rows = tuple(
            ReferenceRateRow(id=str(row.id), name=row.name, notes=row.notes)
            for row in reference_rates
        )
        reference_values = sorted(
            (
                value
                for rate in reference_rates
                for value in ReferenceRateValueRepository(session, ctx).for_rate(rate.id)
            ),
            key=lambda row: (
                reference_rate_rank[row.reference_rate_id],
                row.effective_from,
                str(row.id),
            ),
        )
        reference_rate_value_rows = tuple(
            ReferenceRateValueRow(
                id=str(row.id),
                reference_rate_id=str(row.reference_rate_id),
                reference_rate=reference_rates_by_id[row.reference_rate_id].name,
                effective_from=row.effective_from.isoformat(),
                value_bp=row.value_bp,
            )
            for row in reference_values
        )

        def loan_amount(minor: int | None, currency: str) -> str:
            return plain_amount(minor, currency) if minor is not None else ""

        loan_rows = tuple(
            LoanRow(
                id=str(loan_lineage[row.id]),
                name=row.name,
                kind=row.kind,
                currency=row.currency,
                principal_original=loan_amount(row.principal_original_minor, row.currency),
                origination_date=(
                    row.origination_date.isoformat() if row.origination_date else None
                ),
                first_payment_date=row.first_payment_date.isoformat(),
                term_months=row.term_months,
                payment_day=row.payment_day,
                rate_mode=row.rate_mode,
                day_count=row.day_count,
                actual_365_payment_mode=row.actual_365_payment_mode,
                drawdown_mode=row.drawdown_mode,
                interest_only_months=row.interest_only_months,
                margin_bp=row.margin_bp,
                reference_rate_id=(str(row.reference_rate_id) if row.reference_rate_id else None),
                reference_rate=(
                    reference_rates_by_id[row.reference_rate_id].name
                    if row.reference_rate_id is not None
                    and row.reference_rate_id in reference_rates_by_id
                    else ""
                ),
                property_item_id=(
                    str(
                        lineage_id(
                            networth_items_by_id[row.property_item_id].id,
                            networth_items_by_id[row.property_item_id].import_key,
                        )
                    )
                    if row.property_item_id is not None
                    and row.property_item_id in networth_items_by_id
                    else None
                ),
                property_item=(
                    networth_items_by_id[row.property_item_id].name
                    if row.property_item_id is not None
                    and row.property_item_id in networth_items_by_id
                    else ""
                ),
                auto_record_payments="true" if row.auto_record_payments else "false",
                installment_override=loan_amount(row.installment_override_minor, row.currency),
                overpayment_mode=row.overpayment_mode,
                overpayment_amount=loan_amount(row.overpayment_amount_minor, row.currency),
                overpayment_strategy=row.overpayment_strategy,
                archived_at=timestamp_text(row.archived_at),
            )
            for row in loans
        )
        rate_changes = sorted(
            (
                change
                for loan in loans
                for change in LoanRateChangeRepository(session, ctx).for_loan(loan.id)
            ),
            key=lambda row: (
                loan_rank[row.loan_id],
                row.effective_from,
                str(row.id),
            ),
        )
        loan_rate_change_rows = tuple(
            LoanRateChangeRow(
                id=str(row.id),
                loan_id=str(loan_lineage[row.loan_id]),
                loan=loans_by_id[row.loan_id].name,
                effective_from=row.effective_from.isoformat(),
                rate_bp=row.rate_bp,
                mode=row.mode,
                reference_rate_id=(str(row.reference_rate_id) if row.reference_rate_id else None),
                reference_rate=(
                    reference_rates_by_id[row.reference_rate_id].name
                    if row.reference_rate_id is not None
                    and row.reference_rate_id in reference_rates_by_id
                    else ""
                ),
                margin_bp=row.margin_bp,
            )
            for row in rate_changes
        )
        transfers = sorted(
            (
                transfer
                for loan in loans
                for transfer in LoanTransferRepository(session, ctx).for_loan(loan.id)
            ),
            key=lambda row: (loan_rank[row.loan_id], row.date, str(row.id)),
        )
        loan_transfer_rows = tuple(
            LoanTransferRow(
                id=str(row.id),
                loan_id=str(loan_lineage[row.loan_id]),
                loan=loans_by_id[row.loan_id].name,
                date=row.date.isoformat(),
                amount=plain_amount(row.amount_minor, loans_by_id[row.loan_id].currency),
                note=row.note,
            )
            for row in transfers
        )

        cost_components = sorted(
            (
                component
                for loan in loans
                for component in LoanCostComponentRepository(session, ctx).for_loan(loan.id)
            ),
            key=lambda row: (
                loan_rank[row.loan_id],
                row.effective_from,
                row.name,
                str(row.id),
            ),
        )
        loan_cost_component_rows = tuple(
            LoanCostComponentRow(
                id=str(row.id),
                loan_id=str(loan_lineage[row.loan_id]),
                loan=loans_by_id[row.loan_id].name,
                name=row.name,
                mode=row.mode,
                rate_bp=row.rate_bp,
                fixed_amount=loan_amount(row.fixed_minor, loans_by_id[row.loan_id].currency),
                basis=row.basis,
                effective_from=row.effective_from.isoformat(),
                effective_to=row.effective_to.isoformat() if row.effective_to else None,
            )
            for row in cost_components
        )
        planned_overpayments = sorted(
            (
                overpayment
                for loan in loans
                for overpayment in LoanOverpaymentRepository(session, ctx).for_loan(loan.id)
            ),
            key=lambda row: (loan_rank[row.loan_id], row.date, str(row.id)),
        )
        loan_overpayment_rows = tuple(
            LoanOverpaymentRow(
                id=str(row.id),
                loan_id=str(loan_lineage[row.loan_id]),
                loan=loans_by_id[row.loan_id].name,
                date=row.date.isoformat(),
                amount=loan_amount(row.amount_minor, loans_by_id[row.loan_id].currency),
                note=row.note,
            )
            for row in planned_overpayments
        )
        payments = sorted(
            (
                payment
                for loan in loans
                for payment in LoanPaymentRepository(session, ctx).for_loan(loan.id)
            ),
            key=lambda row: (
                loan_rank[row.loan_id],
                row.date,
                row.created_at,
                str(row.id),
            ),
        )
        loan_payment_rows = tuple(
            LoanPaymentRow(
                id=str(row.id),
                loan_id=str(loan_lineage[row.loan_id]),
                loan=loans_by_id[row.loan_id].name,
                date=row.date.isoformat(),
                kind=row.kind,
                total=loan_amount(row.total_minor, loans_by_id[row.loan_id].currency),
                principal=loan_amount(row.principal_minor, loans_by_id[row.loan_id].currency),
                interest=loan_amount(row.interest_minor, loans_by_id[row.loan_id].currency),
                costs=loan_amount(row.costs_minor, loans_by_id[row.loan_id].currency),
                overpayment=loan_amount(row.overpayment_minor, loans_by_id[row.loan_id].currency),
                note=row.note,
                source=row.source,
                transaction_id=(
                    str(transaction_lineage.get(row.transaction_id, row.transaction_id))
                    if row.transaction_id is not None
                    else None
                ),
                planned_overpayment_id=(
                    str(row.planned_overpayment_id)
                    if row.planned_overpayment_id is not None
                    else None
                ),
            )
            for row in payments
        )
        checkpoints = sorted(
            (
                checkpoint
                for loan in loans
                for checkpoint in LoanBalanceCheckpointRepository(session, ctx).for_loan(loan.id)
            ),
            key=lambda row: (loan_rank[row.loan_id], row.as_of, str(row.id)),
        )
        loan_balance_checkpoint_rows = tuple(
            LoanBalanceCheckpointRow(
                id=str(row.id),
                loan_id=str(loan_lineage[row.loan_id]),
                loan=loans_by_id[row.loan_id].name,
                as_of=row.as_of.isoformat(),
                remaining_principal=loan_amount(
                    row.remaining_principal_minor, loans_by_id[row.loan_id].currency
                ),
                note=row.note,
            )
            for row in checkpoints
        )
        scenarios = sorted(
            (
                scenario
                for loan in loans
                for scenario in LoanScenarioRepository(session, ctx).for_loan(loan.id)
            ),
            key=lambda row: (loan_rank[row.loan_id], row.name, str(row.id)),
        )
        loan_scenario_rows = tuple(
            LoanScenarioRow(
                id=str(row.id),
                loan_id=str(loan_lineage[row.loan_id]),
                loan=loans_by_id[row.loan_id].name,
                name=row.name,
                overpayment_mode=row.overpayment_mode or "",
                overpayment_amount=loan_amount(
                    row.overpayment_amount_minor, loans_by_id[row.loan_id].currency
                ),
                overpayment_strategy=row.overpayment_strategy or "",
                rate_shift_bp=row.rate_shift_bp,
                rate_shift_from=(row.rate_shift_from.isoformat() if row.rate_shift_from else None),
                one_off_date=row.one_off_date.isoformat() if row.one_off_date else None,
                one_off_amount=loan_amount(
                    row.one_off_amount_minor, loans_by_id[row.loan_id].currency
                ),
            )
            for row in scenarios
        )
        plans = sorted(
            InstallmentPlanRepository(session, ctx).ordered(),
            key=lambda row: (loan_rank.get(row.loan_id, len(loans)), str(row.id)),
        )
        installment_plan_rows = tuple(
            InstallmentPlanRow(
                id=str(row.id),
                loan_id=str(loan_lineage[row.loan_id]),
                loan=loans_by_id[row.loan_id].name,
                category_id=str(
                    lineage_id(
                        categories_by_id[row.category_id].id,
                        categories_by_id[row.category_id].import_key,
                    )
                ),
                category=categories_by_id[row.category_id].name,
                installment=loan_amount(row.installment_minor, loans_by_id[row.loan_id].currency),
                remaining_count=row.remaining_count,
                end_date=row.end_date.isoformat(),
                closed_at=timestamp_text(row.closed_at),
            )
            for row in plans
        )
        fire_repository = FireScenarioRepository(session, ctx)
        live_plan = fire_repository.live()

        def legacy_key(row: Any) -> tuple[int, str, str]:
            try:
                loaded = json.loads(row.legacy or "{}")
                payload = cast("dict[str, Any]", loaded) if isinstance(loaded, dict) else {}
            except ValueError:
                payload = {}
            if payload.get("archived_at"):
                rank = 2
            elif payload.get("is_default"):
                rank = 0
            else:
                rank = 1
            return (
                rank,
                str(payload.get("name_key") or ""),
                str(lineage_id(row.id, row.import_key)),
            )

        legacy_plans = sorted(fire_repository.legacy(), key=legacy_key)
        export_plan = live_plan
        legacy_skipped = 0
        if export_plan is None and legacy_plans:
            export_plan = legacy_plans[0]
            legacy_skipped = len(legacy_plans) - 1
        fire_plan_row: FirePlanRow | None = None
        fire_event_rows: tuple[FireEventRow, ...] = ()
        fire_loan_setting_rows: tuple[FireLoanSettingRow, ...] = ()
        fire_zeroed_fields: set[str] = set()
        if export_plan is not None:
            if export_plan.is_live:
                income_minor = export_plan.income_minor or 0
                expenses_minor = export_plan.expenses_minor or 0
                portfolio_minor = export_plan.portfolio_minor or 0
                needs_review = "true" if export_plan.needs_review else "false"
            else:
                try:
                    loaded = json.loads(export_plan.legacy or "{}")
                    payload = cast("dict[str, Any]", loaded) if isinstance(loaded, dict) else {}
                except ValueError:
                    payload = {}
                modes = (
                    str(payload.get("income_mode") or "manual"),
                    str(payload.get("expenses_mode") or "manual"),
                    str(payload.get("portfolio_mode") or "manual"),
                )
                linked = None
                if any(mode != "manual" for mode in modes):
                    raw_exclusions = cast("list[object]", payload.get("expense_exclusion_ids", []))
                    exclusion_ids = tuple(UUID(str(item)) for item in raw_exclusions)
                    linked = linked_inputs_in_session(
                        session,
                        ctx,
                        currency=export_plan.currency,
                        start_year=ctx.clock.today(ctx.workspace.timezone).year,
                        income_mode=modes[0],
                        expenses_mode=modes[1],
                        portfolio_mode=modes[2],
                        expense_exclusion_ids=exclusion_ids,
                    )

                def legacy_amount(mode: str, manual: Any, field: str, direction: str) -> int:
                    if mode == "manual":
                        if type(manual) is int:
                            return manual
                        fire_zeroed_fields.add(field)
                        return 0
                    if linked is None or any(block.field == field for block in linked.blocks):
                        fire_zeroed_fields.add(field)
                        return 0
                    if direction == "portfolio":
                        total = linked.portfolio.total if linked.portfolio is not None else None
                    else:
                        series = linked.income if direction == "income" else linked.expenses
                        total = series.annual_total if series is not None else None
                    if total is None:
                        fire_zeroed_fields.add(field)
                        return 0
                    return total.amount_minor

                income_minor = legacy_amount(
                    modes[0], payload.get("income_manual_minor"), "income_manual", "income"
                )
                expenses_minor = legacy_amount(
                    modes[1], payload.get("expenses_manual_minor"), "expenses_manual", "expenses"
                )
                portfolio_minor = legacy_amount(
                    modes[2],
                    payload.get("portfolio_manual_minor"),
                    "portfolio_manual",
                    "portfolio",
                )
                needs_review = "true"
            fire_plan_row = FirePlanRow(
                id=str(lineage_id(export_plan.id, export_plan.import_key)),
                currency=export_plan.currency,
                birth_year=export_plan.birth_year,
                inflation_bp=export_plan.inflation_bp,
                real_return_bp=export_plan.real_return_bp,
                income_growth_bp=export_plan.income_growth_bp,
                stop_working_age=export_plan.stop_working_age,
                horizon_age=export_plan.horizon_age,
                rule=export_plan.rule,
                swr_bp=export_plan.swr_bp,
                income=plain_amount(income_minor, export_plan.currency),
                expenses=plain_amount(expenses_minor, export_plan.currency),
                portfolio=plain_amount(portfolio_minor, export_plan.currency),
                needs_review=needs_review,
            )
            fire_event_rows = tuple(
                FireEventRow(
                    id=str(lineage_id(row.id, row.import_key)),
                    year=row.year,
                    kind=row.kind,
                    amount=plain_signed_amount(row.amount_minor, export_plan.currency),
                    label=row.label,
                )
                for row in FireEventRepository(session, ctx).for_plan(export_plan.id)
            )
            if export_plan.is_live:
                fire_loan_setting_rows = tuple(
                    FireLoanSettingRow(
                        id=str(setting.id),
                        loan_id=str(loan_lineage.get(setting.loan_id, setting.loan_id)),
                        loan=loans_by_id[setting.loan_id].name,
                        included="false",
                    )
                    for setting in FireLoanSettingRepository(session, ctx).for_plan(export_plan.id)
                    if not setting.included and setting.loan_id in loans_by_id
                )
        asset_class_rows = tuple(
            AssetClassRow(
                id=str(asset_class_lineage[row.id]),
                name=row.name,
                investable="true" if row.investable else "false",
                color=row.color,
                sort_order=row.sort_order,
                risk_tier=row.risk_tier or "",
                archived_at=timestamp_text(row.archived_at),
            )
            for row in asset_classes
        )
        instrument_rows = tuple(
            InstrumentRow(
                id=str(instrument_lineage[row.id]),
                name=row.name,
                symbol=row.symbol or "",
                type=row.type,
                quote_currency=row.quote_currency,
                unit_label=row.unit_label,
                valuation_source=row.valuation_source,
                provider_key=row.provider_key or "",
                provider_symbol=row.provider_symbol or "",
                provider_backfilled_at=timestamp_text(row.provider_backfilled_at),
                risk_tier_override=row.risk_tier_override or "",
                archived_at=timestamp_text(row.archived_at),
            )
            for row in instruments
        )
        allocations = sorted(
            InstrumentAllocationRepository(session, ctx).list(),
            key=lambda row: (
                instrument_rank[row.instrument_id],
                -row.weight_bp,
                asset_class_rank[row.asset_class_id],
                str(lineage_id(row.id, row.import_key)),
            ),
        )
        allocation_rows = tuple(
            InstrumentAllocationRow(
                id=str(lineage_id(row.id, row.import_key)),
                instrument_id=str(instrument_lineage[row.instrument_id]),
                instrument=instruments[instrument_rank[row.instrument_id]].name,
                asset_class_id=str(asset_class_lineage[row.asset_class_id]),
                asset_class=asset_classes[asset_class_rank[row.asset_class_id]].name,
                weight_bp=row.weight_bp,
            )
            for row in allocations
        )
        investment_transactions = sorted(
            InvestmentTransactionRepository(session, ctx).list(),
            key=lambda row: (
                instrument_rank[row.instrument_id],
                row.date is not None,
                row.date or date.min,
                row.created_at,
                str(lineage_id(row.id, row.import_key)),
            ),
        )
        investment_transaction_rows = tuple(
            InvestmentTransactionRow(
                id=str(lineage_id(row.id, row.import_key)),
                instrument_id=str(instrument_lineage[row.instrument_id]),
                instrument=instruments[instrument_rank[row.instrument_id]].name,
                date=row.date.isoformat() if row.date is not None else None,
                type=row.type,
                quantity=decimal_text(row.quantity),
                unit_price=decimal_text(row.unit_price),
                quote_currency=row.quote_currency,
                fee=plain_amount(row.fee_minor, row.quote_currency),
                fx_to_base=(
                    ""
                    if row.type == "split" or row.fx_to_base is None
                    else decimal_text(row.fx_to_base)
                ),
                note=row.note,
                settlement_currency=row.settlement_currency or "",
                settlement_unit_price=(
                    decimal_text(row.settlement_unit_price)
                    if row.settlement_unit_price is not None
                    else ""
                ),
                settlement_fee=(
                    plain_amount(row.settlement_fee_minor, row.settlement_currency)
                    if row.settlement_currency is not None and row.settlement_fee_minor is not None
                    else ""
                ),
                deleted_at=timestamp_text(row.deleted_at),
                income_transaction_id=(
                    str(
                        transaction_lineage.get(
                            row.income_transaction_id, row.income_transaction_id
                        )
                    )
                    if row.income_transaction_id is not None
                    else None
                ),
            )
            for row in investment_transactions
        )
        bond_terms = sorted(
            BondTermsRepository(session, ctx).list(),
            key=lambda row: (
                instrument_rank[row.instrument_id],
                str(lineage_id(row.id, row.import_key)),
            ),
        )
        bond_term_rows = tuple(
            BondTermsRow(
                id=str(lineage_id(row.id, row.import_key)),
                instrument_id=str(instrument_lineage[row.instrument_id]),
                instrument=instruments[instrument_rank[row.instrument_id]].name,
                series_code=row.series_code or "",
                face_value=plain_amount(
                    row.face_value_minor,
                    instruments[instrument_rank[row.instrument_id]].quote_currency,
                ),
                maturity_date=row.maturity_date.isoformat(),
                interest_mode=row.interest_mode,
                rate_schedule=json.dumps(
                    row.rate_schedule,
                    ensure_ascii=False,
                    separators=(",", ":"),
                    sort_keys=True,
                ),
                tax_rate_bp=row.tax_rate_bp,
                early_redemption_fee_mode=row.early_redemption_fee_mode or "",
                early_redemption_fee_rate_bp=row.early_redemption_fee_rate_bp,
                early_redemption_fee=(
                    plain_amount(
                        row.early_redemption_fee_minor,
                        instruments[instrument_rank[row.instrument_id]].quote_currency,
                    )
                    if row.early_redemption_fee_minor is not None
                    else ""
                ),
            )
            for row in bond_terms
        )
        price_points = sorted(
            PricePointRepository(session, ctx).list(),
            key=lambda row: (
                instrument_rank[row.instrument_id],
                row.date,
                row.source,
                row.created_at,
                str(lineage_id(row.id, row.import_key)),
            ),
        )
        price_point_rows = tuple(
            PricePointRow(
                id=str(lineage_id(row.id, row.import_key)),
                instrument_id=str(instrument_lineage[row.instrument_id]),
                instrument=instruments[instrument_rank[row.instrument_id]].name,
                date=row.date.isoformat(),
                price=decimal_text(row.price),
                source=row.source,
                provider_key=row.provider_key or "",
            )
            for row in price_points
        )
        fx_rates = sorted(
            FxRateRepository(session, ctx).list(),
            key=lambda row: (
                row.base_currency,
                row.quote_currency,
                row.date,
                row.source,
                row.created_at,
                str(lineage_id(row.id, row.import_key)),
            ),
        )
        fx_rate_rows = tuple(
            FxRateRow(
                id=str(lineage_id(row.id, row.import_key)),
                base_currency=row.base_currency,
                quote_currency=row.quote_currency,
                date=row.date.isoformat(),
                rate=decimal_text(row.rate),
                source=row.source,
            )
            for row in fx_rates
        )
        provider_configs = sorted(
            PriceSourceConfigRepository(session, ctx).list(),
            key=lambda row: row.provider_key,
        )
        provider_config_rows = tuple(
            PriceSourceConfigRow(
                id=str(lineage_id(row.id, row.import_key)),
                provider_key=row.provider_key,
                enabled="true" if row.enabled else "false",
                daily_call_budget=row.daily_call_budget,
                fx_backfilled=row.fx_backfilled or "",
            )
            for row in provider_configs
        )
        policy = RiskTargetPolicyRepository(session, ctx).for_workspace()
        workspace_values: dict[str, object] = {
            "name": workspace.name,
            "base_currency": workspace.base_currency,
            "country_code": workspace.country_code,
            "timezone": workspace.timezone,
            "locale": workspace.locale,
            "auto_copy_plan": workspace.auto_copy_plan,
            "taxes_enabled": workspace.taxes_enabled,
            "upcoming_days": workspace.upcoming_days,
            "investment_cost_basis": workspace.investment_cost_basis,
        }
        if policy is not None:
            workspace_values["risk_target_policy"] = {
                "mode": policy.mode,
                "safe_bp": policy.safe_bp,
                "growth_bp": policy.growth_bp,
                "speculative_bp": policy.speculative_bp,
                "tolerance_bp": policy.tolerance_bp,
            }
        exported_at = ctx.clock.now().astimezone(UTC)
        secrets_payload = None
        if include_secrets:
            assert settings is not None
            secrets_payload = collect_archive_secrets(session, ctx, settings)
        rows = ArchiveRows(
            workspace=workspace_values,
            categories=category_rows,
            budget_lines=budget_rows,
            transactions=transaction_rows,
            months=month_rows,
            scheduled_items=scheduled_item_rows,
            scheduled_occurrences=occurrence_rows,
            income_sources=income_source_rows,
            tax_rules=tax_rule_rows,
            tax_rule_versions=tax_rule_version_rows,
            income_source_tax_rules=income_source_tax_rule_rows,
            work_logs=work_log_rows,
            work_days=work_day_rows,
            networth_categories=networth_category_rows,
            networth_items=networth_item_rows,
            item_valuations=item_valuation_rows,
            networth_snapshots=networth_snapshot_rows,
            asset_classes=asset_class_rows,
            instruments=instrument_rows,
            instrument_allocations=allocation_rows,
            investment_transactions=investment_transaction_rows,
            bond_terms=bond_term_rows,
            price_points=price_point_rows,
            fx_rates=fx_rate_rows,
            price_source_configs=provider_config_rows,
            risk_target_policy=(
                RiskTargetPolicyRow(
                    policy.mode,
                    policy.safe_bp,
                    policy.growth_bp,
                    policy.speculative_bp,
                    policy.tolerance_bp,
                )
                if policy is not None
                else None
            ),
            reference_rates=reference_rate_rows,
            reference_rate_values=reference_rate_value_rows,
            loans=loan_rows,
            loan_rate_changes=loan_rate_change_rows,
            loan_transfers=loan_transfer_rows,
            loan_cost_components=loan_cost_component_rows,
            loan_overpayments=loan_overpayment_rows,
            loan_payments=loan_payment_rows,
            loan_balance_checkpoints=loan_balance_checkpoint_rows,
            loan_scenarios=loan_scenario_rows,
            installment_plans=installment_plan_rows,
            fire_plan=fire_plan_row,
            fire_events=fire_event_rows,
            fire_loan_settings=fire_loan_setting_rows,
        )
        counts = {
            "categories": len(category_rows),
            "budget_lines": len(budget_rows),
            "transactions": len(transaction_rows),
            "months": len(month_rows),
            "scheduled_items": len(scheduled_item_rows),
            "scheduled_occurrences": len(occurrence_rows),
            "income_sources": len(income_source_rows),
            "tax_rules": len(tax_rule_rows),
            "tax_rule_versions": len(tax_rule_version_rows),
            "income_source_tax_rules": len(income_source_tax_rule_rows),
            "work_logs": len(work_log_rows),
            "work_days": len(work_day_rows),
            "networth_categories": len(networth_category_rows),
            "networth_items": len(networth_item_rows),
            "item_valuations": len(item_valuation_rows),
            "networth_snapshots": len(networth_snapshot_rows),
            "asset_classes": len(asset_class_rows),
            "instruments": len(instrument_rows),
            "instrument_allocations": len(allocation_rows),
            "investment_transactions": len(investment_transaction_rows),
            "bond_terms": len(bond_term_rows),
            "price_points": len(price_point_rows),
            "fx_rates": len(fx_rate_rows),
            "price_source_configs": len(provider_config_rows),
            "reference_rates": len(reference_rate_rows),
            "reference_rate_values": len(reference_rate_value_rows),
            "loans": len(loan_rows),
            "loan_rate_changes": len(loan_rate_change_rows),
            "loan_transfers": len(loan_transfer_rows),
            "loan_cost_components": len(loan_cost_component_rows),
            "loan_overpayments": len(loan_overpayment_rows),
            "loan_payments": len(loan_payment_rows),
            "loan_balance_checkpoints": len(loan_balance_checkpoint_rows),
            "loan_scenarios": len(loan_scenario_rows),
            "installment_plans": len(installment_plan_rows),
            "fire_plan": 1 if fire_plan_row is not None else 0,
            "fire_events": len(fire_event_rows),
            "fire_loan_settings": len(fire_loan_setting_rows),
            "fire_legacy_scenarios_skipped": legacy_skipped,
            # A linked legacy input whose value cannot be resolved is exported as 0 and its
            # field is named here, so it is never a silent zero (see docs/archive-format.md).
            "fire_plan_zeroed_fields": ", ".join(sorted(fire_zeroed_fields)),
            "secrets_included": 1 if secrets_payload is not None else 0,
            "notification_channels_in_secrets": (
                len(cast("list[object]", secrets_payload["notification_channels"]))
                if secrets_payload is not None
                else 0
            ),
            "provider_settings_in_secrets": (
                len(cast("list[object]", secrets_payload["provider_settings"]))
                if secrets_payload is not None
                else 0
            ),
            "secrets_skipped": (
                int(cast("int", secrets_payload["skipped"])) if secrets_payload is not None else 0
            ),
        }
        AuditEventRepository(session, ctx).record(
            actor_user_id=ctx.user.id,
            action="workspace.exported",
            entity_type="workspace",
            entity_id=str(ctx.workspace.id),
            ts=exported_at,
            data=counts,
        )
        slug = re.sub(r"[^a-z0-9]+", "-", workspace.name.lower()).strip("-") or "workspace"
        return rows, exported_at, slug, secrets_payload

    rows, exported_at, slug, secrets_payload = run_immediate(factory, export)
    secrets_bytes = (
        encrypt_archive_secrets(passphrase, secrets_payload, now=exported_at)
        if secrets_payload is not None and passphrase is not None
        else None
    )
    # Compress after commit: the rows are a consistent snapshot, and on SQLite the immediate
    # transaction blocks every writer of the instance while it is open.
    archive = write_archive(
        rows,
        app_name=branding.APP_NAME,
        app_version=version("assetboard"),
        exported_at=exported_at,
        base_currency=str(rows.workspace["base_currency"]),
        secrets=secrets_bytes,
    )
    filename = f"{branding.CLI_NAME}-{slug}-{exported_at.strftime('%Y%m%d-%H%M%S')}Z.zip"
    return WorkspaceArchive(content=archive, filename=filename)
