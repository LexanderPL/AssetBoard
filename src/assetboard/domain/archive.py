"""Pure workspace archive format (F4.1): deterministic CSV/ZIP encoding and validation."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import stat
import zipfile
import zlib
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from typing import cast
from uuid import UUID, uuid4

from assetboard.domain.archive_secrets import (
    SECRETS_FILE,
    SecretsEnvelope,
    parse_secrets_envelope,
)
from assetboard.domain.bonds import (
    MAX_ANNUAL_RATE_BP,
    MAX_SERIES_CODE_LENGTH,
    BondRatePeriod,
    InterestMode,
    validate_rate_schedule,
)
from assetboard.domain.categories import Kind, Treatment, name_key
from assetboard.domain.fire import (
    MAX_HORIZON_AGE,
    MAX_STOP_WORKING_AGE,
    MAX_YEAR,
    MIN_YEAR,
    RATE_HARD_MAX_BP,
    RATE_HARD_MIN_BP,
    SWR_HARD_MAX_BP,
    SWR_HARD_MIN_BP,
    EventKind,
    ExpensesMode,
    IncomeMode,
    PortfolioMode,
    Rule,
    clean_event_label,
    clean_scenario_name,
    event_years,
)
from assetboard.domain.holdings import MAX_NOTE_LENGTH, InvestmentTransactionType
from assetboard.domain.income import (
    MAX_WORK_DAY_UNITS,
    ExpectedUnitsMode,
    IncomeKind,
)
from assetboard.domain.instruments import (
    MAX_ASSET_CLASS_NAME_LENGTH,
    MAX_INSTRUMENT_NAME_LENGTH,
    MAX_SYMBOL_LENGTH,
    MAX_UNIT_LABEL_LENGTH,
    InstrumentType,
    RiskTier,
    ValuationSource,
)
from assetboard.domain.loans import (
    MAX_LOAN_NAME_LENGTH,
    MAX_TERM_MONTHS,
    Actual365PaymentMode,
    DayCount,
    LoanKind,
    LoanPaymentKind,
    LoanPaymentSource,
    OverpaymentMode,
    OverpaymentStrategy,
    RateMode,
)
from assetboard.domain.money import minor_unit_for
from assetboard.domain.networth import MAX_ITEM_NAME_LENGTH, MAX_NOTES_LENGTH, Side
from assetboard.domain.notifications import MAX_LEAD_DAYS
from assetboard.domain.percent_or_fixed import MAX_RATE_BP
from assetboard.domain.recurrence import Frequency, MonthDay, WeekendPolicy
from assetboard.domain.taxes import PaymentTiming, TaxBase, TaxKind
from assetboard.domain.transactions import MAX_AMOUNT_MINOR

FORMAT = "workspace-archive"
FORMAT_VERSION = "2.7"
# Bounds of the optional ``upcoming_days`` key (1.1); mirror ``config.MIN/MAX_UPCOMING_DAYS``.
MIN_UPCOMING_DAYS = 1
MAX_UPCOMING_DAYS = 365
CSV_COLUMNS = {
    "categories.csv": ("id", "kind", "name", "treatment", "color", "sort_order", "archived_at"),
    "budget_lines.csv": ("month", "kind", "category", "planned", "currency", "category_id"),
    "transactions.csv": (
        "date",
        "direction",
        "amount",
        "currency",
        "category",
        "description",
        "category_id",
        "id",
        "source",
        "scheduled_occurrence_id",
        "deleted_at",
    ),
    "months.csv": ("month", "closed_at", "plan_started_at"),
    "scheduled_items.csv": (
        "id",
        "name",
        "direction",
        "category_id",
        "category",
        "loan_id",
        "loan",
        "amount_mode",
        "amount",
        "currency",
        "start_date",
        "end_date",
        "max_count",
        "freq",
        "interval",
        "weekdays",
        "month_day",
        "month",
        "weekend_policy",
        "notes",
        "auto_post",
        "is_tax",
        "reminder_lead_days",
        "paused_at",
        "archived_at",
    ),
    "scheduled_occurrences.csv": (
        "id",
        "scheduled_item_id",
        "scheduled_item",
        "income_source_id",
        "income_source",
        "work_month",
        "parent_occurrence_id",
        "income_source_tax_rule_id",
        "direction",
        "category_id",
        "category",
        "nominal_date",
        "due_date",
        "expected",
        "currency",
        "amount_state",
        "status",
        "generated_by",
        "transaction_id",
        "previous_transaction_id",
        "rescheduled_at",
        "amount_overridden",
        "label",
    ),
    "income_sources.csv": (
        "id",
        "name",
        "kind",
        "category_id",
        "category",
        "currency",
        "fixed_amount",
        "rate",
        "unit_label",
        "default_units_per_click",
        "pay_day",
        "pay_lag_months",
        "expected_mode",
        "expected_units",
        "average_months",
        "active_from",
        "active_to",
        "archived_at",
    ),
    "tax_rules.csv": (
        "id",
        "name",
        "kind",
        "base",
        "payment_day",
        "payment_timing",
        "payment_category_id",
        "payment_category",
        "notes",
        "archived_at",
    ),
    "tax_rule_versions.csv": (
        "id",
        "tax_rule_id",
        "tax_rule",
        "effective_from",
        "mode",
        "rate_bp",
        "fixed_amount",
    ),
    "income_source_tax_rules.csv": (
        "id",
        "income_source_id",
        "income_source",
        "tax_rule_id",
        "tax_rule",
        "sort_order",
        "generate_payment",
        "payment_category_id",
        "payment_category",
        "due_day",
        "due_month_offset",
    ),
    "work_logs.csv": (
        "id",
        "income_source_id",
        "income_source",
        "work_month",
        "units",
        "derived_from_days",
    ),
    "work_days.csv": (
        "id",
        "income_source_id",
        "income_source",
        "work_date",
        "units",
    ),
    "networth_categories.csv": ("id", "side", "name", "color", "sort_order", "archived_at"),
    "networth_items.csv": (
        "id",
        "side",
        "category",
        "category_id",
        "name",
        "currency",
        "notes",
        "acquired_on",
        "valuation_mode",
        "link_type",
        "link_id",
        "include_in_net_worth",
        "investable",
        "estimate_between",
        "archived_at",
    ),
    "item_valuations.csv": (
        "id",
        "item_id",
        "item",
        "as_of",
        "value",
        "currency",
        "note",
        "created_at",
    ),
    "networth_snapshots.csv": (
        "id",
        "as_of",
        "assets",
        "liabilities",
        "currency",
        "breakdown",
        "source",
    ),
    "asset_classes.csv": (
        "id",
        "name",
        "investable",
        "color",
        "sort_order",
        "risk_tier",
        "archived_at",
    ),
    "instruments.csv": (
        "id",
        "name",
        "symbol",
        "type",
        "quote_currency",
        "unit_label",
        "valuation_source",
        "provider_key",
        "provider_symbol",
        "provider_backfilled_at",
        "risk_tier_override",
        "archived_at",
    ),
    "instrument_allocations.csv": (
        "id",
        "instrument_id",
        "instrument",
        "asset_class_id",
        "asset_class",
        "weight_bp",
    ),
    "investment_transactions.csv": (
        "id",
        "instrument_id",
        "instrument",
        "date",
        "type",
        "quantity",
        "unit_price",
        "quote_currency",
        "fee",
        "fx_to_base",
        "note",
        "settlement_currency",
        "settlement_unit_price",
        "settlement_fee",
        "deleted_at",
        "income_transaction_id",
    ),
    "bond_terms.csv": (
        "id",
        "instrument_id",
        "instrument",
        "series_code",
        "face_value",
        "maturity_date",
        "interest_mode",
        "rate_schedule",
        "tax_rate_bp",
        "early_redemption_fee_mode",
        "early_redemption_fee_rate_bp",
        "early_redemption_fee",
    ),
    "price_points.csv": (
        "id",
        "instrument_id",
        "instrument",
        "date",
        "price",
        "source",
        "provider_key",
    ),
    "fx_rates.csv": (
        "id",
        "base_currency",
        "quote_currency",
        "date",
        "rate",
        "source",
    ),
    "price_source_configs.csv": (
        "id",
        "provider_key",
        "enabled",
        "daily_call_budget",
        "fx_backfilled",
    ),
    "reference_rates.csv": ("id", "name", "notes"),
    "reference_rate_values.csv": (
        "id",
        "reference_rate_id",
        "reference_rate",
        "effective_from",
        "value_bp",
    ),
    "loans.csv": (
        "id",
        "name",
        "kind",
        "currency",
        "principal_original",
        "origination_date",
        "first_payment_date",
        "term_months",
        "payment_day",
        "rate_mode",
        "day_count",
        "actual_365_payment_mode",
        "drawdown_mode",
        "interest_only_months",
        "margin_bp",
        "reference_rate_id",
        "reference_rate",
        "property_item_id",
        "property_item",
        "auto_record_payments",
        "installment_override",
        "overpayment_mode",
        "overpayment_amount",
        "overpayment_strategy",
        "archived_at",
    ),
    "loan_rate_changes.csv": (
        "id",
        "loan_id",
        "loan",
        "effective_from",
        "rate_bp",
        "mode",
        "reference_rate_id",
        "reference_rate",
        "margin_bp",
    ),
    "loan_transfers.csv": ("id", "loan_id", "loan", "date", "amount", "note"),
    "loan_cost_components.csv": (
        "id",
        "loan_id",
        "loan",
        "name",
        "mode",
        "rate_bp",
        "fixed_amount",
        "basis",
        "effective_from",
        "effective_to",
    ),
    "loan_overpayments.csv": ("id", "loan_id", "loan", "date", "amount", "note"),
    "loan_payments.csv": (
        "id",
        "loan_id",
        "loan",
        "date",
        "kind",
        "total",
        "principal",
        "interest",
        "costs",
        "overpayment",
        "note",
        "source",
        "transaction_id",
        "planned_overpayment_id",
    ),
    "loan_balance_checkpoints.csv": (
        "id",
        "loan_id",
        "loan",
        "as_of",
        "remaining_principal",
        "note",
    ),
    "loan_scenarios.csv": (
        "id",
        "loan_id",
        "loan",
        "name",
        "overpayment_mode",
        "overpayment_amount",
        "overpayment_strategy",
        "rate_shift_bp",
        "rate_shift_from",
        "one_off_date",
        "one_off_amount",
    ),
    "installment_plans.csv": (
        "id",
        "loan_id",
        "loan",
        "category_id",
        "category",
        "installment",
        "remaining_count",
        "end_date",
        "closed_at",
    ),
    "fire_plan.csv": (
        "id",
        "currency",
        "birth_year",
        "inflation_bp",
        "real_return_bp",
        "income_growth_bp",
        "stop_working_age",
        "horizon_age",
        "rule",
        "swr_bp",
        "income",
        "expenses",
        "portfolio",
        "needs_review",
    ),
    "fire_events.csv": ("id", "year", "kind", "amount", "label"),
    "fire_loan_settings.csv": ("id", "loan_id", "loan", "included"),
}

# Format 1.x FIRE files are read-only compatibility input for the 2.0 upgrade.
LEGACY_FIRE_CSV_FILES = (
    "fire_scenarios.csv",
    "fire_contributions.csv",
    "fire_events.csv",
    "fire_expense_exclusions.csv",
)
LEGACY_CSV_COLUMNS = {
    "fire_scenarios.csv": (
        "id",
        "name",
        "currency",
        "birth_year",
        "start_year",
        "inflation_bp",
        "real_return_bp",
        "income_growth_bp",
        "stop_working_age",
        "horizon_age",
        "rule",
        "swr_bp",
        "income_mode",
        "income_manual",
        "income_fallback",
        "expenses_mode",
        "expenses_manual",
        "expenses_fallback",
        "portfolio_mode",
        "portfolio_manual",
        "portfolio_fallback",
        "is_default",
        "archived_at",
    ),
    "fire_contributions.csv": ("id", "scenario_id", "scenario", "year", "net_amount"),
    "fire_events.csv": (
        "id",
        "scenario_id",
        "scenario",
        "year",
        "kind",
        "amount",
        "label",
        "source_loan_id",
    ),
    "fire_expense_exclusions.csv": (
        "id",
        "scenario_id",
        "scenario",
        "category_id",
        "category",
    ),
}
BASE_CSV_FILES = ("categories.csv", "budget_lines.csv", "transactions.csv", "months.csv")
NETWORTH_CSV_FILES = (
    "networth_categories.csv",
    "networth_items.csv",
    "item_valuations.csv",
    "networth_snapshots.csv",
)
INVESTMENT_CSV_FILES = (
    "asset_classes.csv",
    "instruments.csv",
    "instrument_allocations.csv",
    "investment_transactions.csv",
    "bond_terms.csv",
    "price_points.csv",
    "fx_rates.csv",
    "price_source_configs.csv",
)
LOAN_CSV_FILES = (
    "reference_rates.csv",
    "reference_rate_values.csv",
    "loans.csv",
    "loan_rate_changes.csv",
    "loan_cost_components.csv",
    "loan_overpayments.csv",
    "loan_payments.csv",
    "loan_balance_checkpoints.csv",
    "loan_scenarios.csv",
    "installment_plans.csv",
)
FIRE_CSV_FILES = ("fire_plan.csv", "fire_events.csv", "fire_loan_settings.csv")
FIRE_2_1_ONLY_FILES = ("fire_loan_settings.csv",)
LOAN_TRANSFER_CSV_FILES = ("loan_transfers.csv",)
M3_CSV_FILES = (
    "scheduled_items.csv",
    "scheduled_occurrences.csv",
    "income_sources.csv",
    "tax_rules.csv",
    "tax_rule_versions.csv",
    "income_source_tax_rules.csv",
    "work_logs.csv",
    "work_days.csv",
)
FILE_ORDER = ("workspace.json", *CSV_COLUMNS)
REQUIRED_FILES = ("manifest.json", *FILE_ORDER)
KNOWN_FILES = frozenset(REQUIRED_FILES) | frozenset(LEGACY_FIRE_CSV_FILES) | {SECRETS_FILE}
LINK_TYPES = frozenset({"portfolio_asset_class", "portfolio_holding", "loan_balance"})
SNAPSHOT_SOURCES = frozenset({"auto", "manual", "backfill"})

# Reader limits for untrusted archives (F4.2 "ZIP safety"); the reader stops at each of them.
MAX_MEMBERS = 64
MAX_MEMBER_BYTES = 100 * 1024 * 1024
MAX_TOTAL_BYTES = 200 * 1024 * 1024
MAX_COMPRESSION_RATIO = 200
RATIO_EXEMPT_BYTES = 1024 * 1024
MAX_DATA_ROWS = 1_000_000
MAX_COLUMNS = 64
MAX_ERRORS = 1000
MAX_DECIMAL_MAJOR = Decimal(MAX_AMOUNT_MINOR)


def required_files(version: str) -> tuple[str, ...]:
    """Archive members required by a compatible ``MAJOR.MINOR`` version."""
    major, minor = (int(part) for part in version.split(".", 1))
    if major == 2:
        excluded: set[str] = set(M3_CSV_FILES) if minor < 3 else set()
        if minor < 1:
            excluded.update(FIRE_2_1_ONLY_FILES)
        return tuple(name for name in REQUIRED_FILES if name not in excluded)
    if major != 1:
        return REQUIRED_FILES
    csv_files = BASE_CSV_FILES + (NETWORTH_CSV_FILES if minor >= 2 else ())
    if minor >= 4:
        csv_files += INVESTMENT_CSV_FILES
    if minor >= 5:
        csv_files += LOAN_CSV_FILES
    if minor >= 7:
        csv_files += LOAN_TRANSFER_CSV_FILES
    if minor >= 8:
        csv_files += LEGACY_FIRE_CSV_FILES
    return ("manifest.json", "workspace.json", *csv_files)


@dataclass(frozen=True, slots=True)
class CategoryRow:
    id: str
    kind: str
    name: str
    treatment: str
    color: str
    sort_order: int
    archived_at: str | None


@dataclass(frozen=True, slots=True)
class BudgetLineRow:
    month: str
    kind: str
    category: str
    planned: str
    currency: str
    category_id: str


@dataclass(frozen=True, slots=True)
class TransactionRow:
    date: str
    direction: str
    amount: str
    currency: str
    category: str
    description: str
    category_id: str
    id: str
    deleted_at: str | None
    source: str = ""
    scheduled_occurrence_id: str | None = None


@dataclass(frozen=True, slots=True)
class MonthRow:
    month: str
    closed_at: str | None
    plan_started_at: str | None


@dataclass(frozen=True, slots=True)
class NetWorthCategoryRow:
    id: str
    side: str
    name: str
    color: str
    sort_order: int
    archived_at: str | None


@dataclass(frozen=True, slots=True)
class NetWorthItemRow:
    id: str
    side: str
    category: str
    category_id: str
    name: str
    currency: str
    notes: str
    acquired_on: str | None
    valuation_mode: str
    link_type: str | None
    link_id: str | None
    include_in_net_worth: str
    investable: str
    archived_at: str | None
    estimate_between: str = ""


@dataclass(frozen=True, slots=True)
class ItemValuationRow:
    id: str
    item_id: str
    item: str
    as_of: str
    value: str
    currency: str
    note: str
    created_at: str | None


@dataclass(frozen=True, slots=True)
class NetWorthSnapshotRow:
    id: str
    as_of: str
    assets: str
    liabilities: str
    currency: str
    breakdown: str
    source: str


@dataclass(frozen=True, slots=True)
class AssetClassRow:
    id: str
    name: str
    investable: str
    color: str
    sort_order: int
    risk_tier: str
    archived_at: str | None


@dataclass(frozen=True, slots=True)
class InstrumentRow:
    id: str
    name: str
    symbol: str
    type: str
    quote_currency: str
    unit_label: str
    valuation_source: str
    provider_key: str
    provider_symbol: str
    provider_backfilled_at: str | None
    risk_tier_override: str
    archived_at: str | None


@dataclass(frozen=True, slots=True)
class InstrumentAllocationRow:
    id: str
    instrument_id: str
    instrument: str
    asset_class_id: str
    asset_class: str
    weight_bp: int


@dataclass(frozen=True, slots=True)
class InvestmentTransactionRow:
    id: str
    instrument_id: str
    instrument: str
    date: str | None
    type: str
    quantity: str
    unit_price: str
    quote_currency: str
    fee: str
    fx_to_base: str
    note: str
    settlement_currency: str
    settlement_unit_price: str
    settlement_fee: str
    deleted_at: str | None
    income_transaction_id: str | None = None


@dataclass(frozen=True, slots=True)
class BondTermsRow:
    id: str
    instrument_id: str
    instrument: str
    series_code: str
    face_value: str
    maturity_date: str
    interest_mode: str
    rate_schedule: str
    tax_rate_bp: int
    early_redemption_fee_mode: str
    early_redemption_fee_rate_bp: int | None
    early_redemption_fee: str


@dataclass(frozen=True, slots=True)
class PricePointRow:
    id: str
    instrument_id: str
    instrument: str
    date: str
    price: str
    source: str
    provider_key: str


@dataclass(frozen=True, slots=True)
class FxRateRow:
    id: str
    base_currency: str
    quote_currency: str
    date: str
    rate: str
    source: str


@dataclass(frozen=True, slots=True)
class PriceSourceConfigRow:
    id: str
    provider_key: str
    enabled: str
    daily_call_budget: int
    fx_backfilled: str


@dataclass(frozen=True, slots=True)
class RiskTargetPolicyRow:
    mode: str
    safe_bp: int
    growth_bp: int
    speculative_bp: int
    tolerance_bp: int


@dataclass(frozen=True, slots=True)
class ReferenceRateRow:
    id: str
    name: str
    notes: str


@dataclass(frozen=True, slots=True)
class ReferenceRateValueRow:
    id: str
    reference_rate_id: str
    reference_rate: str
    effective_from: str
    value_bp: int


@dataclass(frozen=True, slots=True)
class LoanRow:
    id: str
    name: str
    kind: str
    currency: str
    principal_original: str
    origination_date: str | None
    first_payment_date: str
    term_months: int
    payment_day: int
    rate_mode: str
    day_count: str
    drawdown_mode: str
    interest_only_months: int
    margin_bp: int | None
    reference_rate_id: str | None
    reference_rate: str
    property_item_id: str | None
    property_item: str
    auto_record_payments: str
    installment_override: str
    overpayment_mode: str
    overpayment_amount: str
    overpayment_strategy: str
    archived_at: str | None
    actual_365_payment_mode: str = Actual365PaymentMode.LEGACY.value


@dataclass(frozen=True, slots=True)
class LoanRateChangeRow:
    id: str
    loan_id: str
    loan: str
    effective_from: str
    rate_bp: int | None
    mode: str = "fixed"
    reference_rate_id: str | None = None
    reference_rate: str | None = None
    margin_bp: int | None = None


@dataclass(frozen=True, slots=True)
class LoanTransferRow:
    id: str
    loan_id: str
    loan: str
    date: str
    amount: str
    note: str


@dataclass(frozen=True, slots=True)
class LoanCostComponentRow:
    id: str
    loan_id: str
    loan: str
    name: str
    mode: str
    rate_bp: int | None
    fixed_amount: str
    basis: str
    effective_from: str
    effective_to: str | None


@dataclass(frozen=True, slots=True)
class LoanOverpaymentRow:
    id: str
    loan_id: str
    loan: str
    date: str
    amount: str
    note: str


@dataclass(frozen=True, slots=True)
class LoanPaymentRow:
    id: str
    loan_id: str
    loan: str
    date: str
    kind: str
    total: str
    principal: str
    interest: str
    costs: str
    overpayment: str
    note: str
    source: str
    transaction_id: str | None
    planned_overpayment_id: str | None = None


@dataclass(frozen=True, slots=True)
class LoanBalanceCheckpointRow:
    id: str
    loan_id: str
    loan: str
    as_of: str
    remaining_principal: str
    note: str


@dataclass(frozen=True, slots=True)
class LoanScenarioRow:
    id: str
    loan_id: str
    loan: str
    name: str
    overpayment_mode: str
    overpayment_amount: str
    overpayment_strategy: str
    rate_shift_bp: int | None
    rate_shift_from: str | None
    one_off_date: str | None
    one_off_amount: str


@dataclass(frozen=True, slots=True)
class InstallmentPlanRow:
    id: str
    loan_id: str
    loan: str
    category_id: str
    category: str
    installment: str
    remaining_count: int
    end_date: str
    closed_at: str | None


@dataclass(frozen=True, slots=True)
class FirePlanRow:
    """The single plan row of format 2.0; amounts are plain decimal text."""

    id: str
    currency: str
    birth_year: int
    inflation_bp: int
    real_return_bp: int
    income_growth_bp: int
    stop_working_age: int
    horizon_age: int
    rule: str
    swr_bp: int | None
    income: str
    expenses: str
    portfolio: str
    needs_review: str


@dataclass(frozen=True, slots=True)
class FireEventRow:
    id: str
    year: int
    kind: str
    amount: str
    label: str


@dataclass(frozen=True, slots=True)
class FireLoanSettingRow:
    """One ignored-loan choice; absence means the loan is included."""

    id: str
    loan_id: str
    loan: str
    included: str


@dataclass(frozen=True, slots=True)
class ScheduledItemRow:
    id: str
    name: str
    direction: str
    category_id: str
    category: str
    loan_id: str | None
    loan: str
    amount_mode: str
    amount: str
    currency: str
    start_date: str
    end_date: str | None
    max_count: int | None
    freq: str
    interval: int
    weekdays: str
    month_day: str
    month: int
    weekend_policy: str
    notes: str
    auto_post: str
    is_tax: str
    reminder_lead_days: int | None
    paused_at: str | None
    archived_at: str | None


@dataclass(frozen=True, slots=True)
class ScheduledOccurrenceRow:
    id: str
    scheduled_item_id: str | None
    scheduled_item: str
    income_source_id: str | None
    income_source: str
    work_month: str | None
    parent_occurrence_id: str | None
    income_source_tax_rule_id: str | None
    direction: str
    category_id: str
    category: str
    nominal_date: str
    due_date: str
    expected: str
    currency: str
    amount_state: str
    status: str
    generated_by: str
    transaction_id: str | None
    previous_transaction_id: str | None
    rescheduled_at: str | None
    amount_overridden: str
    label: str


@dataclass(frozen=True, slots=True)
class IncomeSourceRow:
    id: str
    name: str
    kind: str
    category_id: str
    category: str
    currency: str
    fixed_amount: str
    rate: str
    unit_label: str
    default_units_per_click: str
    pay_day: int
    pay_lag_months: int
    expected_mode: str
    expected_units: str
    average_months: int
    active_from: str
    active_to: str | None
    archived_at: str | None


@dataclass(frozen=True, slots=True)
class TaxRuleRow:
    id: str
    name: str
    kind: str
    base: str
    payment_day: int
    payment_timing: str
    payment_category_id: str | None
    payment_category: str
    notes: str
    archived_at: str | None


@dataclass(frozen=True, slots=True)
class TaxRuleVersionRow:
    id: str
    tax_rule_id: str
    tax_rule: str
    effective_from: str
    mode: str
    rate_bp: int | None
    fixed_amount: str


@dataclass(frozen=True, slots=True)
class IncomeSourceTaxRuleRow:
    id: str
    income_source_id: str
    income_source: str
    tax_rule_id: str
    tax_rule: str
    sort_order: int
    generate_payment: str
    payment_category_id: str | None
    payment_category: str
    due_day: int | None
    due_month_offset: int | None


@dataclass(frozen=True, slots=True)
class WorkLogRow:
    id: str
    income_source_id: str
    income_source: str
    work_month: str
    units: str
    derived_from_days: str


@dataclass(frozen=True, slots=True)
class WorkDayRow:
    id: str
    income_source_id: str
    income_source: str
    work_date: str
    units: str


@dataclass(frozen=True, slots=True)
class ArchiveRows:
    workspace: dict[str, object]
    categories: tuple[CategoryRow, ...]
    budget_lines: tuple[BudgetLineRow, ...]
    transactions: tuple[TransactionRow, ...]
    months: tuple[MonthRow, ...]
    scheduled_items: tuple[ScheduledItemRow, ...] = ()
    scheduled_occurrences: tuple[ScheduledOccurrenceRow, ...] = ()
    income_sources: tuple[IncomeSourceRow, ...] = ()
    tax_rules: tuple[TaxRuleRow, ...] = ()
    tax_rule_versions: tuple[TaxRuleVersionRow, ...] = ()
    income_source_tax_rules: tuple[IncomeSourceTaxRuleRow, ...] = ()
    work_logs: tuple[WorkLogRow, ...] = ()
    work_days: tuple[WorkDayRow, ...] = ()
    networth_categories: tuple[NetWorthCategoryRow, ...] = ()
    networth_items: tuple[NetWorthItemRow, ...] = ()
    item_valuations: tuple[ItemValuationRow, ...] = ()
    networth_snapshots: tuple[NetWorthSnapshotRow, ...] = ()
    asset_classes: tuple[AssetClassRow, ...] = ()
    instruments: tuple[InstrumentRow, ...] = ()
    instrument_allocations: tuple[InstrumentAllocationRow, ...] = ()
    investment_transactions: tuple[InvestmentTransactionRow, ...] = ()
    bond_terms: tuple[BondTermsRow, ...] = ()
    price_points: tuple[PricePointRow, ...] = ()
    fx_rates: tuple[FxRateRow, ...] = ()
    price_source_configs: tuple[PriceSourceConfigRow, ...] = ()
    risk_target_policy: RiskTargetPolicyRow | None = None
    reference_rates: tuple[ReferenceRateRow, ...] = ()
    reference_rate_values: tuple[ReferenceRateValueRow, ...] = ()
    loans: tuple[LoanRow, ...] = ()
    loan_rate_changes: tuple[LoanRateChangeRow, ...] = ()
    loan_transfers: tuple[LoanTransferRow, ...] = ()
    loan_cost_components: tuple[LoanCostComponentRow, ...] = ()
    loan_overpayments: tuple[LoanOverpaymentRow, ...] = ()
    loan_payments: tuple[LoanPaymentRow, ...] = ()
    loan_balance_checkpoints: tuple[LoanBalanceCheckpointRow, ...] = ()
    loan_scenarios: tuple[LoanScenarioRow, ...] = ()
    installment_plans: tuple[InstallmentPlanRow, ...] = ()
    fire_plan: FirePlanRow | None = None
    fire_events: tuple[FireEventRow, ...] = ()
    fire_loan_settings: tuple[FireLoanSettingRow, ...] = ()


@dataclass(frozen=True, slots=True)
class ArchiveError:
    file: str
    message: str
    line: int | None = None
    column: str | None = None


@dataclass(frozen=True, slots=True)
class ParsedArchive:
    manifest: dict[str, object]
    files: dict[str, bytes]
    rows: ArchiveRows
    warnings: tuple[ArchiveError, ...] = ()
    secrets: SecretsEnvelope | None = None


def csv_bytes(filename: str, rows: tuple[object, ...]) -> bytes:
    """Serialize typed rows using the canonical header and RFC 4180 CRLF endings."""
    columns = CSV_COLUMNS[filename]
    output = io.StringIO(newline="")
    writer = csv.DictWriter(
        output, fieldnames=columns, lineterminator="\r\n", extrasaction="ignore"
    )
    writer.writeheader()
    for row in rows:
        writer.writerow(
            {key: "" if getattr(row, key) is None else getattr(row, key) for key in columns}
        )
    return output.getvalue().encode("utf-8")


def _json_bytes(value: object) -> bytes:
    return (
        json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True) + "\n"
    ).encode("utf-8")


def _csv_data_rows(data: bytes) -> int:
    return max(
        0,
        sum(1 for _ in csv.reader(io.StringIO(data.decode("utf-8-sig"), newline=""), strict=True))
        - 1,
    )


def _string_keyed_object(value: object) -> dict[str, object] | None:
    if not isinstance(value, dict):
        return None
    result: dict[str, object] = {}
    for key, item in cast(dict[object, object], value).items():
        if not isinstance(key, str):
            return None
        result[key] = item
    return result


def build_files(rows: ArchiveRows) -> dict[str, bytes]:
    """Return every data file of the current format, in canonical order."""
    return {
        "workspace.json": _json_bytes(rows.workspace),
        "categories.csv": csv_bytes("categories.csv", rows.categories),
        "budget_lines.csv": csv_bytes("budget_lines.csv", rows.budget_lines),
        "transactions.csv": csv_bytes("transactions.csv", rows.transactions),
        "months.csv": csv_bytes("months.csv", rows.months),
        "scheduled_items.csv": csv_bytes("scheduled_items.csv", rows.scheduled_items),
        "scheduled_occurrences.csv": csv_bytes(
            "scheduled_occurrences.csv", rows.scheduled_occurrences
        ),
        "income_sources.csv": csv_bytes("income_sources.csv", rows.income_sources),
        "tax_rules.csv": csv_bytes("tax_rules.csv", rows.tax_rules),
        "tax_rule_versions.csv": csv_bytes("tax_rule_versions.csv", rows.tax_rule_versions),
        "income_source_tax_rules.csv": csv_bytes(
            "income_source_tax_rules.csv", rows.income_source_tax_rules
        ),
        "work_logs.csv": csv_bytes("work_logs.csv", rows.work_logs),
        "work_days.csv": csv_bytes("work_days.csv", rows.work_days),
        "networth_categories.csv": csv_bytes("networth_categories.csv", rows.networth_categories),
        "networth_items.csv": csv_bytes("networth_items.csv", rows.networth_items),
        "item_valuations.csv": csv_bytes("item_valuations.csv", rows.item_valuations),
        "networth_snapshots.csv": csv_bytes("networth_snapshots.csv", rows.networth_snapshots),
        "asset_classes.csv": csv_bytes("asset_classes.csv", rows.asset_classes),
        "instruments.csv": csv_bytes("instruments.csv", rows.instruments),
        "instrument_allocations.csv": csv_bytes(
            "instrument_allocations.csv", rows.instrument_allocations
        ),
        "investment_transactions.csv": csv_bytes(
            "investment_transactions.csv", rows.investment_transactions
        ),
        "bond_terms.csv": csv_bytes("bond_terms.csv", rows.bond_terms),
        "price_points.csv": csv_bytes("price_points.csv", rows.price_points),
        "fx_rates.csv": csv_bytes("fx_rates.csv", rows.fx_rates),
        "price_source_configs.csv": csv_bytes(
            "price_source_configs.csv", rows.price_source_configs
        ),
        "reference_rates.csv": csv_bytes("reference_rates.csv", rows.reference_rates),
        "reference_rate_values.csv": csv_bytes(
            "reference_rate_values.csv", rows.reference_rate_values
        ),
        "loans.csv": csv_bytes("loans.csv", rows.loans),
        "loan_rate_changes.csv": csv_bytes("loan_rate_changes.csv", rows.loan_rate_changes),
        "loan_transfers.csv": csv_bytes("loan_transfers.csv", rows.loan_transfers),
        "loan_cost_components.csv": csv_bytes(
            "loan_cost_components.csv", rows.loan_cost_components
        ),
        "loan_overpayments.csv": csv_bytes("loan_overpayments.csv", rows.loan_overpayments),
        "loan_payments.csv": csv_bytes("loan_payments.csv", rows.loan_payments),
        "loan_balance_checkpoints.csv": csv_bytes(
            "loan_balance_checkpoints.csv", rows.loan_balance_checkpoints
        ),
        "loan_scenarios.csv": csv_bytes("loan_scenarios.csv", rows.loan_scenarios),
        "installment_plans.csv": csv_bytes("installment_plans.csv", rows.installment_plans),
        "fire_plan.csv": csv_bytes(
            "fire_plan.csv", (rows.fire_plan,) if rows.fire_plan is not None else ()
        ),
        "fire_events.csv": csv_bytes("fire_events.csv", rows.fire_events),
        "fire_loan_settings.csv": csv_bytes("fire_loan_settings.csv", rows.fire_loan_settings),
    }


def manifest_bytes(
    files: dict[str, bytes],
    *,
    app_name: str,
    app_version: str,
    exported_at: datetime,
    base_currency: str,
) -> bytes:
    """Build a manifest with a checksum and data-row count for every member."""
    listed: list[dict[str, object]] = []
    paths = (*FILE_ORDER, SECRETS_FILE) if SECRETS_FILE in files else FILE_ORDER
    for path in paths:
        data = files[path]
        row_count = _csv_data_rows(data) if path.endswith(".csv") else None
        listed.append(
            {
                "path": path,
                "sha256": hashlib.sha256(data).hexdigest(),
                "rows": row_count,
                "bytes": len(data),
            }
        )
    return _json_bytes(
        {
            "format": FORMAT,
            "format_version": FORMAT_VERSION,
            "app": {"name": app_name, "version": app_version},
            "exported_at": timestamp_text(exported_at),
            "base_currency": base_currency,
            "files": listed,
        }
    )


def timestamp_text(value: datetime | None) -> str | None:
    """Format a timestamp as the archive's UTC text (naive values are UTC)."""
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return (
        value.astimezone(UTC)
        .isoformat(timespec="microseconds" if value.microsecond else "seconds")
        .replace("+00:00", "Z")
    )


def decimal_text(value: Decimal) -> str:
    """Plain decimal text, never an exponent and without trailing fractional zeros (F6.9).

    ``Decimal("12.3400")`` becomes ``"12.34"`` and ``Decimal("0.000")`` becomes ``"0"``. The
    value is not rounded; ``Decimal`` parses the text back exactly.
    """
    text = format(value, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def lineage_id(row_id: UUID, import_key: str | None) -> UUID:
    """Preserve origin IDs across restore/export cycles; content keys use the local ID."""
    return UUID(import_key[3:]) if import_key and import_key.startswith("id:") else row_id


def zip_bytes(files: dict[str, bytes], *, exported_at: datetime) -> bytes:
    """Create a deterministic deflated ZIP with fixed entry order and timestamps."""
    stamp = exported_at.astimezone(UTC)
    year = max(1980, min(stamp.year, 2107))
    zip_time = (year, stamp.month, stamp.day, stamp.hour, stamp.minute, stamp.second // 2 * 2)
    output = io.BytesIO()
    names = (*REQUIRED_FILES, SECRETS_FILE) if SECRETS_FILE in files else REQUIRED_FILES
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name in names:
            info = zipfile.ZipInfo(name, zip_time)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 0
            archive.writestr(info, files[name])
    return output.getvalue()


def write_archive(
    rows: ArchiveRows,
    *,
    app_name: str,
    app_version: str,
    exported_at: datetime,
    base_currency: str,
    secrets: bytes | None = None,
) -> bytes:
    files = build_files(rows)
    if secrets is not None:
        files[SECRETS_FILE] = secrets
    files["manifest.json"] = manifest_bytes(
        files,
        app_name=app_name,
        app_version=app_version,
        exported_at=exported_at,
        base_currency=base_currency,
    )
    return zip_bytes(files, exported_at=exported_at)


def parse_archive(data: bytes) -> tuple[ParsedArchive | None, tuple[ArchiveError, ...]]:
    """Read an in-memory archive and verify its member set, checksums and row counts."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            names = archive.namelist()
            if len(names) != len(set(names)):
                return None, (ArchiveError("archive", "duplicate member names"),)
            # F4.2's documented limits also bound this shared reader before upload exists.
            if len(names) > MAX_MEMBERS:
                return None, (ArchiveError("archive", "too many members"),)
            files: dict[str, bytes] = {}
            total = 0
            for info in archive.infolist():
                mode = info.external_attr >> 16
                if (
                    any(part in info.filename for part in ("/", "\\", "..", ":"))
                    or (stat.S_IFMT(mode) not in (0, stat.S_IFREG))
                    or info.flag_bits & 1
                    or info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
                ):
                    return None, (ArchiveError("archive", "unsafe member"),)
                with archive.open(info) as member:
                    content = member.read(MAX_MEMBER_BYTES + 1)
                total += len(content)
                if (
                    len(content) > MAX_MEMBER_BYTES
                    or total > MAX_TOTAL_BYTES
                    or (
                        len(content) >= RATIO_EXEMPT_BYTES
                        and len(content) > info.compress_size * MAX_COMPRESSION_RATIO
                    )
                ):
                    return None, (ArchiveError("archive", "uncompressed size or ratio limit"),)
                files[info.filename] = content
    except (
        zipfile.BadZipFile,
        OSError,
        RuntimeError,
        NotImplementedError,
        EOFError,
        zlib.error,
    ) as exc:
        return None, (ArchiveError("archive", str(exc)),)
    if "manifest.json" not in files:
        return None, (ArchiveError("archive", "missing required members"),)
    try:
        loaded_manifest: object = json.loads(files["manifest.json"])
    except (ValueError, RecursionError):  # also over-long integers and deep nesting
        return None, (ArchiveError("manifest.json", "invalid JSON"),)
    manifest = _string_keyed_object(loaded_manifest)
    if manifest is None:
        return None, (ArchiveError("manifest.json", "invalid JSON object"),)
    if manifest.get("format") != FORMAT:
        return None, (ArchiveError("manifest.json", "unsupported archive format"),)
    version = manifest.get("format_version")
    match = (
        re.fullmatch(r"([0-9]{1,4})\.([0-9]{1,4})", version) if isinstance(version, str) else None
    )
    if match is None:
        return None, (ArchiveError("manifest.json", "unsupported archive version"),)
    major, minor = int(match.group(1)), int(match.group(2))
    current_major, current_minor = (int(part) for part in FORMAT_VERSION.split("."))
    if major > current_major:
        return None, (ArchiveError("manifest.json", "made by a newer version of the app"),)
    if major < 1:  # 1.x is the first format; it upgrades to 2.0 in the reader
        return None, (ArchiveError("manifest.json", "unsupported archive version"),)
    required = required_files(str(version))
    if not set(required) <= set(names):
        return None, (ArchiveError("archive", "missing required members"),)
    warnings = [
        ArchiveError(name, "unknown file ignored") for name in names if name not in KNOWN_FILES
    ]
    if major == current_major and minor > current_minor:
        warnings.append(ArchiveError("manifest.json", f"newer minor version: {version}"))
    warnings.extend(
        ArchiveError("manifest.json", f"unknown key: {key}")
        for key in manifest.keys()
        - {"format", "format_version", "app", "exported_at", "base_currency", "files"}
    )
    try:
        _parse_timestamp(str(manifest.get("exported_at", "")))
        currency = manifest.get("base_currency")
        if not isinstance(currency, str) or currency != currency.upper():
            raise ValueError
        minor_unit_for(currency)
        app = _string_keyed_object(manifest.get("app"))
        if app is None or not all(isinstance(app.get(key), str) for key in ("name", "version")):
            raise ValueError
    except (TypeError, ValueError):
        return None, (ArchiveError("manifest.json", "invalid metadata"),)
    entries_value = manifest.get("files")
    if not isinstance(entries_value, list):
        return None, (ArchiveError("manifest.json", "files must be a list"),)
    entries = cast(list[object], entries_value)
    expected: dict[str, dict[str, object]] = {}
    for value in entries:
        entry = _string_keyed_object(value)
        if entry is None:
            return None, (ArchiveError("manifest.json", "invalid file entry"),)
        path = entry.get("path")
        if not isinstance(path, str):
            return None, (ArchiveError("manifest.json", "invalid file path"),)
        expected[path] = entry
    # Unlisted extra members are only warned about above (ADR-0016: readers ignore what they
    # do not know); every listed file must exist and every data file must be listed.
    if (
        len(expected) != len(entries)
        or "manifest.json" in expected
        or not set(required) - {"manifest.json"} <= set(expected)
        or not set(expected) <= set(files)
        or (SECRETS_FILE in files and SECRETS_FILE not in expected)
    ):
        return None, (ArchiveError("manifest.json", "invalid file list"),)
    errors: list[ArchiveError] = []
    data_rows = 0
    for name, entry in expected.items():
        raw = files[name]
        if entry.get("sha256") != hashlib.sha256(raw).hexdigest():
            errors.append(ArchiveError(name, "checksum mismatch"))
        if entry.get("bytes") != len(raw):
            errors.append(ArchiveError(name, "byte count mismatch"))
        if not name.endswith(".csv"):
            if entry.get("rows") is not None:
                errors.append(ArchiveError(name, "JSON row count must be null"))
        else:
            try:
                rows = _csv_data_rows(raw)
            except (UnicodeDecodeError, csv.Error):
                errors.append(ArchiveError(name, "invalid UTF-8 or CSV"))
            else:
                if entry.get("rows") != rows:
                    errors.append(ArchiveError(name, "row count mismatch"))
                data_rows += rows
    if errors:
        return None, tuple(errors)
    if data_rows > MAX_DATA_ROWS:
        return None, (ArchiveError("archive", "too many data rows"),)
    secrets: SecretsEnvelope | None = None
    if SECRETS_FILE in files:
        try:
            secrets = parse_secrets_envelope(files[SECRETS_FILE])
        except ValueError:
            return None, (ArchiveError(SECRETS_FILE, "invalid secrets envelope"),)
    try:
        workspace = _string_keyed_object(json.loads(files["workspace.json"]))
    except (ValueError, RecursionError):
        workspace = None
    if workspace is None:
        return None, (ArchiveError("workspace.json", "invalid JSON object"),)
    if workspace.get("base_currency") != currency:
        return None, (ArchiveError("workspace.json", "base currency differs from manifest"),)
    if (
        not all(
            isinstance(workspace.get(key), str) and workspace[key]
            for key in ("name", "timezone", "locale")
        )
        or type(workspace.get("auto_copy_plan")) is not bool
        or (
            workspace.get("country_code") is not None
            and not re.fullmatch(r"[A-Z]{2}", str(workspace["country_code"]))
        )
        or ("taxes_enabled" in workspace and type(workspace["taxes_enabled"]) is not bool)
        or not _valid_upcoming_days(workspace.get("upcoming_days"))
        or not _valid_cost_basis(workspace.get("investment_cost_basis", "average"))
    ):
        return None, (ArchiveError("workspace.json", "invalid workspace settings"),)
    risk_policy: RiskTargetPolicyRow | None = None
    raw_policy = workspace.get("risk_target_policy")
    if raw_policy is not None:
        try:
            risk_policy = _risk_target_policy(raw_policy)
        except ValueError:
            return None, (ArchiveError("workspace.json", "invalid workspace settings"),)
        if isinstance(raw_policy, dict):
            warnings.extend(
                ArchiveError("workspace.json", f"unknown key: risk_target_policy.{key}")
                for key in cast("dict[object, object]", raw_policy).keys()
                - {"mode", "safe_bp", "growth_bp", "speculative_bp", "tolerance_bp"}
            )
    warnings.extend(
        ArchiveError("workspace.json", f"unknown key: {key}")
        for key in workspace.keys()
        - {
            "name",
            "base_currency",
            "country_code",
            "timezone",
            "locale",
            "auto_copy_plan",
            "taxes_enabled",
            "upcoming_days",
            "investment_cost_basis",
            "risk_target_policy",
        }
    )
    parsed = _read_rows(
        files, workspace, currency, str(version), errors, warnings, risk_policy=risk_policy
    )
    if errors:
        return None, tuple(errors)
    return ParsedArchive(manifest, files, parsed, tuple(warnings), secrets), ()


def _valid_upcoming_days(value: object) -> bool:
    """``upcoming_days`` (1.1) is optional: absent or ``null`` means the instance default."""
    return value is None or (type(value) is int and MIN_UPCOMING_DAYS <= value <= MAX_UPCOMING_DAYS)


def _valid_cost_basis(value: object) -> bool:
    return isinstance(value, str) and value in {"average", "fifo"}


def _risk_target_policy(value: object) -> RiskTargetPolicyRow:
    """Validate the optional 1.4 ``risk_target_policy`` object with the editor's rules."""
    data = _string_keyed_object(value)
    if data is None:
        raise ValueError("invalid risk target policy")
    mode = data.get("mode")
    if mode not in {"fixed", "age_scaled", "age_in_bonds"}:
        raise ValueError("invalid risk target policy")
    values: dict[str, int] = {}
    for key in ("safe_bp", "growth_bp", "speculative_bp", "tolerance_bp"):
        number = data.get(key)
        if type(number) is not int or not 0 <= number <= 10_000:
            raise ValueError("invalid risk target policy")
        values[key] = number
    if (
        mode == "fixed"
        and values["safe_bp"] + values["growth_bp"] + values["speculative_bp"] != 10_000
    ):
        raise ValueError("invalid risk target policy")
    return RiskTargetPolicyRow(
        mode=cast("str", mode),
        safe_bp=values["safe_bp"],
        growth_bp=values["growth_bp"],
        speculative_bp=values["speculative_bp"],
        tolerance_bp=values["tolerance_bp"],
    )


def _parse_timestamp(value: str) -> str:
    if not re.fullmatch(
        r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?(?:Z|[+-][0-9]{2}:[0-9]{2})",
        value,
    ):
        raise ValueError("invalid timestamp")
    try:
        result = timestamp_text(datetime.fromisoformat(value))
    except OverflowError:  # an offset that moves year 1 or 9999 out of range
        raise ValueError("invalid timestamp") from None
    assert result is not None
    return result


def _decimal_text(value: str, currency: str, *, allow_zero: bool) -> str:
    if not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", value):
        raise ValueError("invalid unsigned decimal")
    whole, _, fractional = value.partition(".")
    digits = minor_unit_for(currency)
    if fractional[digits:].strip("0") or (not allow_zero and not (whole + fractional).strip("0")):
        raise ValueError("invalid precision or zero amount")
    return value


def _plain_decimal(value: str, *, allow_zero: bool) -> str:
    """A positive plain decimal that fits ``DecimalType``; no exponent or locale format."""
    if not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", value):
        raise ValueError("invalid decimal")
    try:
        number = Decimal(value)
    except InvalidOperation:
        raise ValueError("invalid decimal") from None
    if not number.is_finite() or number < 0 or (number == 0 and not allow_zero):
        raise ValueError("invalid decimal")
    exponent = number.as_tuple().exponent
    if not isinstance(exponent, int):
        raise ValueError("invalid decimal")
    scale = max(-exponent, 0)
    integer_digits = 0 if number.is_zero() else max(number.adjusted() + 1, 0)
    if scale > 18 or integer_digits > 20 or integer_digits + scale > 38:
        raise ValueError("invalid decimal")
    return value


def _money_minor(value: str, currency: str, *, allow_zero: bool) -> int:
    """A currency amount with at most the currency's minor digits, returned as minor units."""
    text = value or "0"
    try:
        number = Decimal(text)
    except InvalidOperation:
        raise ValueError("invalid decimal") from None
    if not number.is_finite() or number < 0:
        raise ValueError("invalid decimal")
    minor = number.scaleb(minor_unit_for(currency))
    if minor != minor.to_integral_value():
        raise ValueError("too many decimals")
    result = int(minor)
    if result == 0 and not allow_zero:
        raise ValueError("amount must be positive")
    return result


def _signed_money_minor(value: str, currency: str) -> int:
    """A signed currency amount with at most the currency's minor digits, in minor units."""
    text = value or "0"
    try:
        number = Decimal(text)
    except InvalidOperation:
        raise ValueError("invalid decimal") from None
    if not number.is_finite():
        raise ValueError("invalid decimal")
    minor = number.scaleb(minor_unit_for(currency))
    if minor != minor.to_integral_value():
        raise ValueError("too many decimals")
    result = int(minor)
    if abs(result) > MAX_AMOUNT_MINOR:
        raise ValueError("amount too large")
    return result


def _nonnegative_money_minor(value: str, currency: str) -> int:
    """A non-negative currency amount within the shared amount limit, in minor units."""
    result = _money_minor(value, currency, allow_zero=True)
    if result > MAX_AMOUNT_MINOR:
        raise ValueError("amount too large")
    return result


def _valid_currency(value: str) -> str:
    code = value.upper()
    if not code:
        raise ValueError("required value missing")
    try:
        minor_unit_for(code)
    except ValueError:
        raise ValueError("invalid currency") from None
    return code


def _valid_fx_backfilled(value: str) -> str:
    if not value:
        return ""
    try:
        parsed = json.loads(value)
    except (ValueError, RecursionError):
        raise ValueError("invalid fx history") from None
    if not isinstance(parsed, dict):
        raise ValueError("invalid fx history")
    normalized: dict[str, str] = {}
    for currency, day in cast("dict[object, object]", parsed).items():
        if not isinstance(currency, str) or not isinstance(day, str):
            raise ValueError("invalid fx history")
        try:
            code = _valid_currency(currency)
            date.fromisoformat(day)
        except ValueError:
            raise ValueError("invalid fx history") from None
        normalized[code] = day
    return json.dumps(normalized, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def _valid_rate_schedule(value: str) -> str:
    try:
        parsed = json.loads(value)
    except (ValueError, RecursionError):
        raise ValueError("invalid rate schedule") from None
    if not isinstance(parsed, list) or not parsed:
        raise ValueError("invalid rate schedule")
    entries: list[object] = cast("list[object]", parsed)
    periods: list[BondRatePeriod] = []
    for entry in entries:
        row = _string_keyed_object(entry)
        if row is None or set(row) != {"from_date", "annual_rate_bp"}:
            raise ValueError("invalid rate schedule")
        day, rate = row["from_date"], row["annual_rate_bp"]
        if not isinstance(day, str) or type(rate) is not int or not 0 <= rate <= MAX_ANNUAL_RATE_BP:
            raise ValueError("invalid rate schedule")
        try:
            periods.append(BondRatePeriod(date.fromisoformat(day), rate))
        except ValueError:
            raise ValueError("invalid rate schedule") from None
    if any(
        periods[index].from_date <= periods[index - 1].from_date for index in range(1, len(periods))
    ):
        raise ValueError("invalid rate schedule")
    return json.dumps(
        [
            {"from_date": period.from_date.isoformat(), "annual_rate_bp": period.annual_rate_bp}
            for period in periods
        ],
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    )


def _validate_cell(file: str, column: str, value: str, currency: str) -> str:
    if column in (
        "id",
        "category_id",
        "item_id",
        "link_id",
        "instrument_id",
        "asset_class_id",
        "income_transaction_id",
        "reference_rate_id",
        "loan_id",
        "property_item_id",
        "transaction_id",
        "planned_overpayment_id",
        "source_loan_id",
        "scheduled_item_id",
        "income_source_id",
        "parent_occurrence_id",
        "income_source_tax_rule_id",
        "tax_rule_id",
        "scheduled_occurrence_id",
        "previous_transaction_id",
    ):
        return str(UUID(value)) if value else ""
    if column == "kind":
        if file == "loans.csv":
            return LoanKind(value).value if value else ""
        if file == "loan_payments.csv":
            return LoanPaymentKind(value).value if value else ""
        if file == "fire_events.csv":
            return EventKind(value).value
        if file == "income_sources.csv":
            return IncomeKind(value).value if value else ""
        if file == "tax_rules.csv":
            return TaxKind(value).value if value else ""
        return Kind(value).value if value else ""
    if column == "base":
        return TaxBase(value).value if value else ""
    if column in ("freq", "month_day", "weekend_policy", "amount_mode", "expected_mode"):
        if column == "freq":
            return Frequency(value).value if value else ""
        if column == "month_day":
            if not value:
                return ""
            if value.lstrip("-").isdigit():
                number = int(value)
                if not (-1 <= number <= 31) or number == 0:
                    raise ValueError("invalid month day")
                return str(number)
            return MonthDay(value).value
        if column == "weekend_policy":
            return WeekendPolicy(value).value if value else ""
        if column == "amount_mode":
            if value not in {"fixed", "estimate", "from_loan"}:
                raise ValueError("invalid amount mode")
            return value
        return ExpectedUnitsMode(value).value if value else ""
    if column in ("amount_state", "status", "generated_by", "payment_timing"):
        allowed = {
            "amount_state": {"estimated", "confirmed"},
            "status": {"pending", "posted", "skipped"},
            "generated_by": {"rule", "manual", "income", "tax"},
            "payment_timing": {timing.value for timing in PaymentTiming},
        }[column]
        if value not in allowed:
            raise ValueError(f"invalid {column.replace('_', ' ')}")
        return value
    if column == "weekdays":
        if not value:
            return "[]"
        try:
            parsed = json.loads(value)
        except (ValueError, RecursionError):
            raise ValueError("invalid weekdays") from None
        if not isinstance(parsed, list):
            raise ValueError("invalid weekdays")
        days = cast("list[object]", parsed)
        if any(type(day) is not int or day not in range(7) for day in days):
            raise ValueError("invalid weekdays")
        return json.dumps(sorted(set(cast("list[int]", days))), separators=(",", ":"))
    if column == "direction":
        return Kind(value).value if value else ""
    if column == "side":
        return Side(value).value if value else ""
    if column == "treatment":
        return Treatment(value or "regular").value
    if column == "rate_mode":
        return RateMode(value).value
    if column == "rule":
        return Rule(value).value
    if column == "income_mode":
        return IncomeMode(value).value
    if column == "expenses_mode":
        return ExpensesMode(value).value
    if column == "portfolio_mode":
        return PortfolioMode(value).value
    if column in ("birth_year", "start_year"):
        if not re.fullmatch(r"[0-9]{4}", value):
            raise ValueError("invalid year")
        number = int(value)
        if not MIN_YEAR <= number <= MAX_YEAR:
            raise ValueError("invalid year")
        return str(number)
    if column in ("stop_working_age", "horizon_age"):
        if not re.fullmatch(r"[0-9]{1,3}", value):
            raise ValueError("invalid age")
        number = int(value)
        if not 0 <= number <= MAX_STOP_WORKING_AGE:
            raise ValueError("invalid age")
        if column == "horizon_age" and not 1 <= number <= MAX_HORIZON_AGE:
            raise ValueError("invalid age")
        return str(number)
    if column in ("inflation_bp", "real_return_bp", "income_growth_bp"):
        if not re.fullmatch(r"-?[0-9]{1,5}", value):
            raise ValueError("invalid rate")
        number = int(value)
        if not RATE_HARD_MIN_BP <= number <= RATE_HARD_MAX_BP:
            raise ValueError("invalid rate")
        return str(number)
    if column == "swr_bp":
        if not value:
            return ""
        if not re.fullmatch(r"[0-9]{1,4}", value):
            raise ValueError("invalid swr")
        number = int(value)
        if not SWR_HARD_MIN_BP <= number <= SWR_HARD_MAX_BP:
            raise ValueError("invalid swr")
        return str(number)
    if column == "day_count":
        return DayCount(value).value
    if column == "actual_365_payment_mode":
        return Actual365PaymentMode(value or Actual365PaymentMode.LEGACY).value
    if column == "overpayment_mode":
        return OverpaymentMode(value).value if value else ""
    if column == "overpayment_strategy":
        return OverpaymentStrategy(value).value if value else ""
    if column == "valuation_mode":
        if value not in {"", "manual", "linked"}:
            raise ValueError("invalid valuation mode")
        return value or "manual"
    if column == "link_type":
        if value and value not in LINK_TYPES:
            raise ValueError("invalid link type")
        return value
    if column in (
        "include_in_net_worth",
        "investable",
        "enabled",
        "auto_record_payments",
    ):
        if column == "investable":
            default = "true" if file == "asset_classes.csv" else "false"
        elif column == "include_in_net_worth":
            default = "true"
        else:
            default = "false"
        chosen = value or default
        if chosen not in {"true", "false"}:
            raise ValueError("invalid boolean")
        return chosen
    if column in (
        "auto_post",
        "is_tax",
        "amount_overridden",
        "generate_payment",
        "derived_from_days",
    ):
        chosen = value or "false"
        if chosen not in {"true", "false"}:
            raise ValueError("invalid boolean")
        return chosen
    if column == "is_default":
        chosen = value or "false"
        if chosen not in {"true", "false"}:
            raise ValueError("invalid boolean")
        return chosen
    if column == "needs_review":
        chosen = value or "false"
        if chosen not in {"true", "false"}:
            raise ValueError("invalid boolean")
        return chosen
    if column == "estimate_between":
        if value not in {"", "true", "false"}:
            raise ValueError("invalid boolean")
        return value
    if column in (
        "archived_at",
        "deleted_at",
        "closed_at",
        "plan_started_at",
        "created_at",
        "provider_backfilled_at",
        "paused_at",
        "rescheduled_at",
    ):
        return _parse_timestamp(value) if value else ""
    if column == "month" and file == "scheduled_items.csv":
        if not re.fullmatch(r"[0-9]{1,2}", value) or not 1 <= int(value) <= 12:
            raise ValueError("invalid month")
        return str(int(value))
    if column in (
        "date",
        "month",
        "as_of",
        "acquired_on",
        "maturity_date",
        "origination_date",
        "first_payment_date",
        "effective_from",
        "effective_to",
        "rate_shift_from",
        "one_off_date",
        "end_date",
        "start_date",
        "nominal_date",
        "due_date",
        "work_date",
        "work_month",
        "active_from",
        "active_to",
    ):
        optional_dates = {
            "acquired_on",
            "origination_date",
            "effective_to",
            "rate_shift_from",
            "one_off_date",
            "active_to",
        }
        if not value and (
            column in optional_dates
            or column == "work_month"
            or (file == "scheduled_items.csv" and column == "end_date")
            or file == "investment_transactions.csv"
        ):
            return ""
        month_like = column in {"month", "work_month"}
        pattern = r"[0-9]{4}-[0-9]{2}" + ("" if month_like else r"-[0-9]{2}")
        if not re.fullmatch(pattern, value):
            raise ValueError("invalid date or month")
        try:
            date.fromisoformat(value + "-01" if month_like else value)
        except ValueError:
            raise ValueError("invalid date or month") from None
    if column == "year":
        if not re.fullmatch(r"[0-9]{4}", value):
            raise ValueError("invalid year")
        number = int(value)
        if not MIN_YEAR <= number <= MAX_YEAR:
            raise ValueError("invalid year")
        return str(number)
    if column in (
        "income_manual",
        "income_fallback",
        "expenses_manual",
        "expenses_fallback",
        "portfolio_manual",
        "portfolio_fallback",
    ):
        if not value:
            return ""
        return _plain_decimal(value, allow_zero=True)
    if file == "fire_plan.csv" and column in ("income", "expenses", "portfolio"):
        if not value:
            raise ValueError("required value missing")
        return _plain_decimal(value, allow_zero=True)
    if file in {"fire_contributions.csv", "fire_events.csv"} and column in {
        "net_amount",
        "amount",
    }:
        if not re.fullmatch(r"-?[0-9]+(?:\.[0-9]+)?", value):
            raise ValueError("invalid signed decimal")
        try:
            number = Decimal(value)
        except InvalidOperation:
            raise ValueError("invalid signed decimal") from None
        if not number.is_finite() or abs(number) > MAX_DECIMAL_MAJOR:
            raise ValueError("invalid signed decimal")
        exponent = number.as_tuple().exponent
        if not isinstance(exponent, int) or max(-exponent, 0) > 18:
            raise ValueError("invalid signed decimal")
        return value
    if column in ("amount", "planned", "value", "assets", "liabilities"):
        if column == "planned" and not value:
            return "0"
        return _decimal_text(
            value,
            currency,
            allow_zero=(
                column in {"planned", "value", "assets", "liabilities"}
                or (column == "amount" and file == "scheduled_items.csv")
            ),
        )
    if column in ("fixed_amount", "expected"):
        if not value:
            return ""
        if column == "fixed_amount" and file != "tax_rule_versions.csv":
            return _decimal_text(value, currency, allow_zero=False)
        return _decimal_text(value, currency, allow_zero=True)
    if column == "expected_units":
        return _plain_decimal(value, allow_zero=True) if value else ""
    if column == "default_units_per_click":
        if not value:
            return ""
        units = Decimal(_plain_decimal(value, allow_zero=False))
        if not units.is_finite() or units > MAX_WORK_DAY_UNITS:
            raise ValueError("invalid default units per click")
        return str(units)
    if column == "rate" and file == "income_sources.csv":
        return _decimal_text(value, currency, allow_zero=False) if value else ""
    if column in ("pay_day", "pay_lag_months", "average_months", "due_day", "due_month_offset"):
        if not value:
            return ""
        maximum = {
            "pay_day": 31,
            "pay_lag_months": 24,
            "average_months": 24,
            "due_day": 31,
            "due_month_offset": 24,
        }[column]
        minimum = 0 if column in {"pay_lag_months", "due_month_offset"} else 1
        if not re.fullmatch(r"[0-9]{1,2}", value) or not minimum <= int(value) <= maximum:
            raise ValueError(f"invalid {column.replace('_', ' ')}")
        return str(int(value))
    if column == "interval":
        if not re.fullmatch(r"[0-9]{1,10}", value) or not 1 <= int(value) <= 2_147_483_647:
            raise ValueError("invalid interval")
        return str(int(value))
    if column == "max_count":
        if not value:
            return ""
        if not re.fullmatch(r"[0-9]{1,10}", value) or not 1 <= int(value) <= 2_147_483_647:
            raise ValueError("invalid maximum count")
        return str(int(value))
    if column == "reminder_lead_days":
        if not value:
            return ""
        if not re.fullmatch(r"[0-9]{1,2}", value) or not 0 <= int(value) <= MAX_LEAD_DAYS:
            raise ValueError("invalid reminder lead days")
        return str(int(value))
    if column == "units":
        return _plain_decimal(value, allow_zero=True)
    if column in (
        "principal_original",
        "installment_override",
        "overpayment_amount",
        "fixed_amount",
        "one_off_amount",
    ):
        return _decimal_text(value, currency, allow_zero=False) if value else ""
    if column in ("total", "installment"):
        return _decimal_text(value, currency, allow_zero=False)
    if column in ("principal", "interest", "costs", "overpayment", "remaining_principal"):
        return _decimal_text(value, currency, allow_zero=True)
    if column == "rate_bp" and file == "tax_rule_versions.csv":
        if not value:
            return ""
        if not re.fullmatch(r"[0-9]{1,10}", value):
            raise ValueError("invalid rate")
        number = int(value)
        if not 0 <= number <= MAX_RATE_BP:
            raise ValueError("invalid rate")
        return str(number)
    if column in ("value_bp", "rate_bp", "margin_bp"):
        if not value and column in {"rate_bp", "margin_bp"}:
            return ""
        if not re.fullmatch(r"[0-9]{1,5}", value):
            raise ValueError("invalid rate")
        number = int(value)
        if not 0 <= number <= 10_000:
            raise ValueError("invalid rate")
        return str(number)
    if column == "rate_shift_bp":
        if not value:
            return ""
        if not re.fullmatch(r"-?[0-9]{1,5}", value):
            raise ValueError("invalid rate shift")
        number = int(value)
        if number == 0 or not -10_000 <= number <= 10_000:
            raise ValueError("invalid rate shift")
        return str(number)
    if column == "payment_day":
        if not re.fullmatch(r"[0-9]{1,2}", value) or not 1 <= int(value) <= 31:
            raise ValueError("invalid payment day")
        return str(int(value))
    if column == "term_months":
        if not re.fullmatch(r"[0-9]{1,3}", value) or not 0 <= int(value) <= MAX_TERM_MONTHS:
            raise ValueError("invalid term")
        return str(int(value))
    if column == "remaining_count":
        if not re.fullmatch(r"[0-9]{1,3}", value) or not 0 <= int(value) <= MAX_TERM_MONTHS:
            raise ValueError("invalid remaining count")
        return str(int(value))
    if column == "basis":
        if value != "opening_balance":
            raise ValueError("invalid cost basis")
        return value
    if column == "drawdown_mode":
        chosen = value or "full_at_origination"
        if chosen not in {"full_at_origination", "tranches"}:
            raise ValueError("invalid drawdown mode")
        return chosen
    if column == "interest_only_months":
        chosen = value or "0"
        if not re.fullmatch(r"[0-9]{1,3}", chosen) or not 0 <= int(chosen) <= MAX_TERM_MONTHS:
            raise ValueError("invalid interest-only period")
        return str(int(chosen))
    if column == "mode":
        if file == "loan_rate_changes.csv":
            return RateMode(value or "fixed").value
        if value not in {"percent", "fixed"}:
            raise ValueError("invalid cost mode")
        return value
    if column == "currency":
        if file in {
            "networth_items.csv",
            "item_valuations.csv",
            "networth_snapshots.csv",
            "fire_plan.csv",
            "fire_scenarios.csv",
        }:
            return _valid_currency(value)
        if value and value != currency:
            raise ValueError("currency differs from workspace")
        return currency
    if column in ("quote_currency", "settlement_currency", "base_currency"):
        if column == "settlement_currency" and not value:
            return ""
        return _valid_currency(value)
    if column in ("quantity", "unit_price", "price", "settlement_unit_price"):
        if column == "settlement_unit_price" and not value:
            return ""
        return _plain_decimal(value, allow_zero=True)
    if column in ("rate", "fx_to_base"):
        if column == "fx_to_base" and not value:
            return ""
        return _plain_decimal(value, allow_zero=False)
    if column == "fee":
        return _plain_decimal(value or "0", allow_zero=True)
    if column == "settlement_fee":
        return _plain_decimal(value, allow_zero=True) if value else ""
    if column == "early_redemption_fee":
        return _plain_decimal(value, allow_zero=True) if value else ""
    if column == "face_value":
        return _plain_decimal(value, allow_zero=False)
    if column in ("risk_tier", "risk_tier_override"):
        if value and value not in {tier.value for tier in RiskTier}:
            raise ValueError("invalid risk tier")
        return value
    if column == "type":
        if file == "instruments.csv":
            if value not in {kind.value for kind in InstrumentType}:
                raise ValueError("invalid instrument type")
            return value
        if value not in {kind.value for kind in InvestmentTransactionType}:
            raise ValueError("invalid transaction type")
        return value
    if column == "valuation_source":
        if value not in {source.value for source in ValuationSource}:
            raise ValueError("invalid valuation source")
        return value
    if column == "interest_mode":
        if value not in {mode.value for mode in InterestMode}:
            raise ValueError("invalid interest mode")
        return value
    if column == "early_redemption_fee_mode":
        if value not in {"", "percent", "fixed"}:
            raise ValueError("invalid early redemption fee")
        return value
    if column in ("weight_bp", "tax_rate_bp", "daily_call_budget"):
        if not re.fullmatch(r"[0-9]{1,6}", value):
            raise ValueError("invalid whole number")
        number = int(value)
        if column == "weight_bp" and not 1 <= number <= 10_000:
            raise ValueError("invalid allocation weight")
        if column == "tax_rate_bp" and not 0 <= number <= 10_000:
            raise ValueError("invalid tax rate")
        if column == "daily_call_budget" and not 1 <= number <= 100_000:
            raise ValueError("invalid daily call budget")
        return str(number)
    if column == "early_redemption_fee_rate_bp":
        if value and not re.fullmatch(r"[0-9]{1,5}", value):
            raise ValueError("invalid early redemption fee")
        if value and not 0 <= int(value) <= 10_000:
            raise ValueError("invalid early redemption fee")
        return value
    if column == "fx_backfilled":
        return _valid_fx_backfilled(value)
    if column == "rate_schedule":
        return _valid_rate_schedule(value)
    if column == "category":
        if not 1 <= len(value) <= 80:
            raise ValueError("invalid category name")
    elif column == "scenario":
        try:
            clean_scenario_name(value)
        except ValueError:
            raise ValueError("invalid scenario name") from None
    elif column == "label":
        try:
            return clean_event_label(value)
        except ValueError:
            raise ValueError("invalid event label") from None
    elif column in ("reference_rate", "property_item"):
        if not value:
            return ""
        maximum = MAX_LOAN_NAME_LENGTH if column == "reference_rate" else MAX_ITEM_NAME_LENGTH
        if len(value) > maximum:
            raise ValueError("invalid name")
    elif column in ("name", "instrument", "asset_class", "loan"):
        if column == "instrument":
            maximum = MAX_INSTRUMENT_NAME_LENGTH
        elif column == "asset_class":
            maximum = MAX_ASSET_CLASS_NAME_LENGTH
        elif column == "loan":
            if not value and file == "scheduled_items.csv":
                return ""
            maximum = MAX_LOAN_NAME_LENGTH
        elif file == "fire_scenarios.csv":
            try:
                return clean_scenario_name(value)
            except ValueError:
                raise ValueError("invalid scenario name") from None
        elif file == "networth_items.csv":
            maximum = MAX_ITEM_NAME_LENGTH
        elif file in {"income_sources.csv", "scheduled_items.csv", "tax_rules.csv"}:
            maximum = 200
        elif file == "instruments.csv":
            maximum = MAX_INSTRUMENT_NAME_LENGTH
        else:
            maximum = MAX_ASSET_CLASS_NAME_LENGTH
        if not 1 <= len(value) <= maximum:
            raise ValueError("invalid name")
    elif column in ("income_source", "scheduled_item", "tax_rule"):
        if len(value) > 200:
            raise ValueError("invalid name")
    elif column == "item":
        if not 1 <= len(value) <= MAX_ITEM_NAME_LENGTH:
            raise ValueError("invalid item name")
    elif column in (
        "description",
        "notes",
        "note",
        "provider_symbol",
        "symbol",
        "unit_label",
        "provider_key",
        "series_code",
    ):
        limits = {
            "description": 200,
            "notes": MAX_NOTES_LENGTH,
            "note": MAX_NOTE_LENGTH,
            "provider_symbol": 64,
            "symbol": MAX_SYMBOL_LENGTH,
            "unit_label": MAX_UNIT_LABEL_LENGTH,
            "provider_key": 32,
            "series_code": MAX_SERIES_CODE_LENGTH,
        }
        limit = limits[column]
        if column == "unit_label" and not value:
            raise ValueError("required value missing")
        if column == "unit_label" and file == "income_sources.csv":
            limit = 40
        if column == "notes" and file in {"scheduled_items.csv", "tax_rules.csv"}:
            limit = 200
        if len(value) > limit:
            raise ValueError("text too long")
    elif column == "color":
        if value and not re.fullmatch(r"#[0-9a-f]{6}", value):
            raise ValueError("invalid color")
        return value or "#16a34a"
    elif column == "sort_order":
        if not re.fullmatch(r"[0-9]{1,9}", value):
            raise ValueError("invalid sort order")
    elif column == "source":
        if file == "price_points.csv":
            if value not in {"manual", "provider"}:
                raise ValueError("invalid price source")
        elif file == "fx_rates.csv":
            if not value or len(value) > 32:
                raise ValueError("invalid FX source")
        elif file == "loan_payments.csv":
            if value not in {source.value for source in LoanPaymentSource}:
                raise ValueError("invalid payment source")
        elif file == "transactions.csv":
            if value and value not in {
                "manual",
                "recurring",
                "recurring_auto",
                "import",
                "investment",
            }:
                raise ValueError("invalid transaction source")
        elif value not in SNAPSHOT_SOURCES:
            raise ValueError("invalid snapshot source")
    elif column == "breakdown":
        try:
            parsed = json.loads(value)
        except (ValueError, RecursionError):
            raise ValueError("invalid breakdown JSON") from None
        if not isinstance(parsed, dict):
            raise ValueError("invalid breakdown JSON")
    return value


_REQUIRED_COLUMNS = {
    "categories.csv": {"id", "kind", "name"},
    "transactions.csv": {"date", "direction", "amount", "category", "category_id"},
    "budget_lines.csv": {"month", "category", "planned", "category_id"},
    "months.csv": {"month"},
    "scheduled_items.csv": {
        "id",
        "name",
        "direction",
        "category_id",
        "category",
        "amount_mode",
        "amount",
        "currency",
        "start_date",
        "freq",
        "interval",
        "weekdays",
        "month_day",
        "month",
        "weekend_policy",
    },
    "scheduled_occurrences.csv": {
        "id",
        "direction",
        "category_id",
        "category",
        "nominal_date",
        "due_date",
        "expected",
        "currency",
        "amount_state",
        "status",
        "generated_by",
    },
    "income_sources.csv": {
        "id",
        "name",
        "kind",
        "category_id",
        "category",
        "currency",
        "unit_label",
        "pay_day",
        "pay_lag_months",
        "expected_mode",
        "average_months",
        "active_from",
    },
    "tax_rules.csv": {
        "id",
        "name",
        "kind",
        "base",
        "payment_day",
        "payment_timing",
    },
    "tax_rule_versions.csv": {
        "id",
        "tax_rule_id",
        "tax_rule",
        "effective_from",
        "mode",
    },
    "income_source_tax_rules.csv": {
        "id",
        "income_source_id",
        "income_source",
        "tax_rule_id",
        "tax_rule",
        "sort_order",
        "generate_payment",
    },
    "work_logs.csv": {"id", "income_source_id", "income_source", "work_month", "units"},
    "work_days.csv": {"id", "income_source_id", "income_source", "work_date", "units"},
    "networth_categories.csv": {"id", "side", "name"},
    "networth_items.csv": {"id", "side", "category", "category_id", "name", "currency"},
    "item_valuations.csv": {"id", "item_id", "item", "as_of", "value", "currency"},
    "networth_snapshots.csv": {
        "id",
        "as_of",
        "assets",
        "liabilities",
        "currency",
        "breakdown",
        "source",
    },
    "asset_classes.csv": {"id", "name"},
    "instruments.csv": {
        "id",
        "name",
        "type",
        "quote_currency",
        "unit_label",
        "valuation_source",
    },
    "instrument_allocations.csv": {
        "id",
        "instrument_id",
        "instrument",
        "asset_class_id",
        "asset_class",
        "weight_bp",
    },
    "investment_transactions.csv": {
        "id",
        "instrument_id",
        "instrument",
        "date",
        "type",
        "quantity",
        "unit_price",
        "quote_currency",
    },
    "bond_terms.csv": {
        "id",
        "instrument_id",
        "instrument",
        "face_value",
        "maturity_date",
        "interest_mode",
        "rate_schedule",
        "tax_rate_bp",
    },
    "price_points.csv": {"id", "instrument_id", "instrument", "date", "price", "source"},
    "fx_rates.csv": {
        "id",
        "base_currency",
        "quote_currency",
        "date",
        "rate",
        "source",
    },
    "price_source_configs.csv": {
        "id",
        "provider_key",
        "enabled",
        "daily_call_budget",
    },
    "reference_rates.csv": {"id", "name"},
    "reference_rate_values.csv": {
        "id",
        "reference_rate_id",
        "reference_rate",
        "effective_from",
        "value_bp",
    },
    "loans.csv": {
        "id",
        "name",
        "kind",
        "currency",
        "first_payment_date",
        "term_months",
        "payment_day",
        "rate_mode",
        "day_count",
        "overpayment_mode",
        "overpayment_strategy",
    },
    "loan_rate_changes.csv": {"id", "loan_id", "loan", "effective_from"},
    "loan_transfers.csv": {"id", "loan_id", "loan", "date", "amount"},
    "loan_cost_components.csv": {
        "id",
        "loan_id",
        "loan",
        "name",
        "mode",
        "basis",
        "effective_from",
    },
    "loan_overpayments.csv": {"id", "loan_id", "loan", "date", "amount"},
    "loan_payments.csv": {
        "id",
        "loan_id",
        "loan",
        "date",
        "kind",
        "total",
        "principal",
        "interest",
        "costs",
        "overpayment",
        "source",
    },
    "loan_balance_checkpoints.csv": {
        "id",
        "loan_id",
        "loan",
        "as_of",
        "remaining_principal",
    },
    "loan_scenarios.csv": {"id", "loan_id", "loan", "name"},
    "installment_plans.csv": {
        "id",
        "loan_id",
        "loan",
        "category_id",
        "category",
        "installment",
        "remaining_count",
        "end_date",
    },
    "fire_plan.csv": {
        "id",
        "currency",
        "birth_year",
        "inflation_bp",
        "real_return_bp",
        "income_growth_bp",
        "stop_working_age",
        "horizon_age",
        "rule",
        "income",
        "expenses",
        "portfolio",
    },
    "fire_events.csv": {"id", "year", "kind", "amount", "label"},
    "fire_loan_settings.csv": {"id", "loan_id", "loan", "included"},
}

_LEGACY_REQUIRED_COLUMNS = {
    "fire_scenarios.csv": {
        "id",
        "name",
        "currency",
        "birth_year",
        "start_year",
        "inflation_bp",
        "real_return_bp",
        "income_growth_bp",
        "stop_working_age",
        "horizon_age",
        "rule",
        "income_mode",
        "expenses_mode",
        "portfolio_mode",
    },
    "fire_contributions.csv": {"id", "scenario_id", "scenario", "year", "net_amount"},
    "fire_events.csv": {"id", "scenario_id", "scenario", "year", "kind", "amount", "label"},
    "fire_expense_exclusions.csv": {
        "id",
        "scenario_id",
        "scenario",
        "category_id",
        "category",
    },
}


def required_columns(version: str) -> dict[str, set[str]]:
    """CSV columns required by a compatible ``MAJOR.MINOR`` version."""
    columns = {name: set(names) for name, names in _REQUIRED_COLUMNS.items()}
    major, minor = (int(part) for part in version.split(".", 1))
    if major == 2 and minor < 1:
        columns["fire_loan_settings.csv"] = set()
    if major == 2 and minor < 3:
        for name in M3_CSV_FILES:
            columns.pop(name, None)
    if major == 2 and minor >= 7:
        columns["loans.csv"].add("actual_365_payment_mode")
    if major == 1:
        for name in M3_CSV_FILES:
            columns.pop(name, None)
        columns.update({name: set(names) for name, names in _LEGACY_REQUIRED_COLUMNS.items()})
    if major == 1 and minor >= 3:
        columns["networth_items.csv"].add("estimate_between")
    if major == 1 and minor >= 6:
        columns["loan_rate_changes.csv"].add("mode")
    if major == 1 and minor >= 7:
        columns["loans.csv"].update({"drawdown_mode", "interest_only_months"})
    return columns


def _validate_legacy_fire(
    tables: dict[str, list[dict[str, str]]],
    errors: list[ArchiveError],
    warnings: list[ArchiveError],
) -> tuple[FirePlanRow | None, tuple[FireEventRow, ...], tuple[FireLoanSettingRow, ...]]:
    """Validate 1.x FIRE files and pick the one scenario format 2.0 can keep.

    The default active scenario wins, then the first active scenario, then the first archived
    one. Linked values use the archive's exported fallback; a blank fallback becomes zero with a
    warning. One-click loan-payoff events are removed because live loans replace them.
    """
    scenarios = tables["fire_scenarios.csv"]
    scenarios_by_id: dict[str, dict[str, str]] = {}
    active_names: set[str] = set()
    active_defaults = 0
    for row in scenarios:
        scenario_id = row["id"]
        if scenario_id in scenarios_by_id:
            errors.append(ArchiveError("fire_scenarios.csv", "duplicate FIRE scenario id"))
        scenarios_by_id[scenario_id] = row
        key = name_key(row["name"])
        if not row["archived_at"]:
            if key in active_names:
                errors.append(
                    ArchiveError("fire_scenarios.csv", "duplicate active FIRE scenario name")
                )
            active_names.add(key)
        if row["is_default"] == "true":
            if row["archived_at"]:
                errors.append(ArchiveError("fire_scenarios.csv", "archived default scenario"))
            else:
                active_defaults += 1
                if active_defaults > 1:
                    errors.append(ArchiveError("fire_scenarios.csv", "duplicate default scenario"))
        birth_year = int(row["birth_year"])
        start_year = int(row["start_year"])
        horizon_age = int(row["horizon_age"])
        stop_working_age = int(row["stop_working_age"])
        age = start_year - birth_year
        if birth_year > start_year:
            errors.append(ArchiveError("fire_scenarios.csv", "invalid FIRE scenario years"))
        if horizon_age <= age or birth_year + horizon_age > MAX_YEAR:
            errors.append(ArchiveError("fire_scenarios.csv", "invalid FIRE scenario horizon"))
        if stop_working_age < age:
            errors.append(ArchiveError("fire_scenarios.csv", "invalid FIRE stop-working age"))
        if row["rule"] == "swr":
            if not row["swr_bp"]:
                errors.append(ArchiveError("fire_scenarios.csv", "invalid FIRE withdrawal rate"))
        elif row["swr_bp"]:
            errors.append(ArchiveError("fire_scenarios.csv", "invalid FIRE withdrawal rate"))
        currency = row["currency"]
        for mode_column, manual_column, fallback_column in (
            ("income_mode", "income_manual", "income_fallback"),
            ("expenses_mode", "expenses_manual", "expenses_fallback"),
            ("portfolio_mode", "portfolio_manual", "portfolio_fallback"),
        ):
            mode = row[mode_column]
            manual = row[manual_column]
            fallback = row[fallback_column]
            if mode == "manual":
                if not manual:
                    errors.append(ArchiveError("fire_scenarios.csv", "missing manual FIRE amount"))
                else:
                    try:
                        _nonnegative_money_minor(manual, currency)
                    except ValueError as exc:
                        errors.append(
                            ArchiveError("fire_scenarios.csv", str(exc), column=manual_column)
                        )
                if fallback:
                    errors.append(
                        ArchiveError("fire_scenarios.csv", "fallback for a manual FIRE input")
                    )
            else:
                if manual:
                    errors.append(
                        ArchiveError("fire_scenarios.csv", "manual value for a linked FIRE input")
                    )
                if fallback:
                    try:
                        _nonnegative_money_minor(fallback, currency)
                    except ValueError as exc:
                        errors.append(
                            ArchiveError("fire_scenarios.csv", str(exc), column=fallback_column)
                        )

    contribution_ids: set[str] = set()
    contribution_keys: set[tuple[str, str]] = set()
    for row in tables["fire_contributions.csv"]:
        scenario = scenarios_by_id.get(row["scenario_id"])
        if scenario is None or row["scenario"] != scenario["name"]:
            errors.append(
                ArchiveError("fire_contributions.csv", "FIRE scenario reference mismatch")
            )
            continue
        if row["id"] in contribution_ids:
            errors.append(ArchiveError("fire_contributions.csv", "duplicate FIRE contribution id"))
        contribution_ids.add(row["id"])
        key = (row["scenario_id"], row["year"])
        if key in contribution_keys:
            errors.append(
                ArchiveError("fire_contributions.csv", "duplicate FIRE contribution year")
            )
        contribution_keys.add(key)
        year = int(row["year"])
        first = int(scenario["start_year"]) + 1
        last = int(scenario["birth_year"]) + int(scenario["horizon_age"])
        if not first <= year <= last:
            errors.append(
                ArchiveError("fire_contributions.csv", "FIRE contribution outside the plan window")
            )
        try:
            _signed_money_minor(row["net_amount"], scenario["currency"])
        except ValueError as exc:
            errors.append(ArchiveError("fire_contributions.csv", str(exc), column="net_amount"))

    event_ids: set[str] = set()
    for row in tables["fire_events.csv"]:
        scenario = scenarios_by_id.get(row["scenario_id"])
        if scenario is None or row["scenario"] != scenario["name"]:
            errors.append(ArchiveError("fire_events.csv", "FIRE scenario reference mismatch"))
            continue
        if row["id"] in event_ids:
            errors.append(ArchiveError("fire_events.csv", "duplicate FIRE event id"))
        event_ids.add(row["id"])
        year = int(row["year"])
        window = event_years(
            int(scenario["start_year"]),
            int(scenario["birth_year"]),
            int(scenario["horizon_age"]),
        )
        if year not in window:
            errors.append(ArchiveError("fire_events.csv", "FIRE event outside the plan window"))
        try:
            _signed_money_minor(row["amount"], scenario["currency"])
        except ValueError as exc:
            errors.append(ArchiveError("fire_events.csv", str(exc), column="amount"))

    exclusion_ids: set[str] = set()
    exclusion_keys: set[tuple[str, str]] = set()
    for row in tables["fire_expense_exclusions.csv"]:
        scenario = scenarios_by_id.get(row["scenario_id"])
        if scenario is None or row["scenario"] != scenario["name"]:
            errors.append(
                ArchiveError("fire_expense_exclusions.csv", "FIRE scenario reference mismatch")
            )
            continue
        if row["id"] in exclusion_ids:
            errors.append(
                ArchiveError("fire_expense_exclusions.csv", "duplicate FIRE exclusion id")
            )
        exclusion_ids.add(row["id"])
        key = (row["scenario_id"], row["category_id"])
        if key in exclusion_keys:
            errors.append(ArchiveError("fire_expense_exclusions.csv", "duplicate FIRE exclusion"))
        exclusion_keys.add(key)

    if not scenarios:
        return None, (), ()

    chosen: dict[str, str] | None = None
    for row in scenarios:
        if not row["archived_at"] and row["is_default"] == "true":
            chosen = row
            break
    if chosen is None:
        chosen = next((row for row in scenarios if not row["archived_at"]), None)
    if chosen is None:
        chosen = scenarios[0]
    skipped = [row for row in scenarios if row["id"] != chosen["id"]]
    if skipped:
        warnings.append(
            ArchiveError("fire_scenarios.csv", "legacy FIRE scenarios skipped", column="id")
        )
    warnings.append(ArchiveError("fire_scenarios.csv", "legacy FIRE scenario chosen", column="id"))
    currency = chosen["currency"]

    def chosen_amount(mode: str, manual: str, fallback: str, column: str) -> str:
        if mode == "manual":
            return manual
        if fallback:
            warnings.append(
                ArchiveError("fire_scenarios.csv", "FIRE linked input used its archived fallback")
            )
            return fallback
        warnings.append(
            ArchiveError(
                "fire_scenarios.csv",
                "FIRE linked input had no fallback and was restored as zero",
                column=column,
            )
        )
        return "0"

    plan = FirePlanRow(
        id=chosen["id"],
        currency=currency,
        birth_year=int(chosen["birth_year"]),
        inflation_bp=int(chosen["inflation_bp"]),
        real_return_bp=int(chosen["real_return_bp"]),
        income_growth_bp=int(chosen["income_growth_bp"]),
        stop_working_age=int(chosen["stop_working_age"]),
        horizon_age=int(chosen["horizon_age"]),
        rule=chosen["rule"],
        swr_bp=int(chosen["swr_bp"]) if chosen["swr_bp"] else None,
        income=chosen_amount(
            chosen["income_mode"], chosen["income_manual"], chosen["income_fallback"], "income"
        ),
        expenses=chosen_amount(
            chosen["expenses_mode"],
            chosen["expenses_manual"],
            chosen["expenses_fallback"],
            "expenses",
        ),
        portfolio=chosen_amount(
            chosen["portfolio_mode"],
            chosen["portfolio_manual"],
            chosen["portfolio_fallback"],
            "portfolio",
        ),
        needs_review="true",
    )

    events: list[FireEventRow] = []
    used_ids: set[str] = set()
    payoff_removed = 0
    for row in tables["fire_events.csv"]:
        if row["scenario_id"] != chosen["id"]:
            continue
        if row["source_loan_id"]:
            payoff_removed += 1
            continue
        events.append(
            FireEventRow(
                id=row["id"],
                year=int(row["year"]),
                kind=row["kind"],
                amount=row["amount"],
                label=row["label"],
            )
        )
        used_ids.add(row["id"])
    converted = 0
    for row in tables["fire_contributions.csv"]:
        if row["scenario_id"] != chosen["id"]:
            continue
        event_id = row["id"] if row["id"] not in used_ids else str(uuid4())
        used_ids.add(event_id)
        events.append(
            FireEventRow(
                id=event_id,
                year=int(row["year"]),
                kind="saving_override",
                amount=row["net_amount"],
                label="Saving override",
            )
        )
        converted += 1
    events.sort(key=lambda row: (row.year, row.id))
    if payoff_removed:
        warnings.append(
            ArchiveError("fire_events.csv", "FIRE loan payoff events were removed", column="kind")
        )
    if converted:
        warnings.append(
            ArchiveError(
                "fire_contributions.csv",
                "FIRE contribution overrides became saving overrides",
                column="net_amount",
            )
        )
    return plan, tuple(events), ()


def _validate_current_fire(
    tables: dict[str, list[dict[str, str]]],
    errors: list[ArchiveError],
    warnings: list[ArchiveError],
) -> tuple[FirePlanRow | None, tuple[FireEventRow, ...], tuple[FireLoanSettingRow, ...]]:
    plan_rows = tables["fire_plan.csv"]
    events = tables["fire_events.csv"]
    setting_rows = tables["fire_loan_settings.csv"]
    if len(plan_rows) > 1:
        errors.append(ArchiveError("fire_plan.csv", "more than one FIRE plan"))
    if not plan_rows and events:
        errors.append(ArchiveError("fire_events.csv", "FIRE events without a plan"))
    if not plan_rows and setting_rows:
        warnings.append(
            ArchiveError("fire_loan_settings.csv", "FIRE loan settings without a plan were skipped")
        )
        setting_rows = []
    if not plan_rows:
        return None, (), ()
    row = plan_rows[0]
    currency = row["currency"]
    for column in ("income", "expenses", "portfolio"):
        try:
            _nonnegative_money_minor(row[column], currency)
        except ValueError as exc:
            errors.append(ArchiveError("fire_plan.csv", str(exc), column=column))
    plan = FirePlanRow(
        id=row["id"],
        currency=currency,
        birth_year=int(row["birth_year"]),
        inflation_bp=int(row["inflation_bp"]),
        real_return_bp=int(row["real_return_bp"]),
        income_growth_bp=int(row["income_growth_bp"]),
        stop_working_age=int(row["stop_working_age"]),
        horizon_age=int(row["horizon_age"]),
        rule=row["rule"],
        swr_bp=int(row["swr_bp"]) if row["swr_bp"] else None,
        income=row["income"],
        expenses=row["expenses"],
        portfolio=row["portfolio"],
        needs_review=row["needs_review"],
    )
    last_year = plan.birth_year + plan.horizon_age
    if last_year > MAX_YEAR:
        errors.append(ArchiveError("fire_plan.csv", "invalid FIRE scenario horizon"))
    event_ids: set[str] = set()
    override_years: set[int] = set()
    out: list[FireEventRow] = []
    for row in events:
        if row["id"] in event_ids:
            errors.append(ArchiveError("fire_events.csv", "duplicate FIRE event id"))
        event_ids.add(row["id"])
        year = int(row["year"])
        if not MIN_YEAR <= year <= last_year:
            errors.append(ArchiveError("fire_events.csv", "FIRE event outside the plan window"))
        if row["kind"] == "saving_override":
            if year in override_years:
                errors.append(ArchiveError("fire_events.csv", "duplicate FIRE saving override"))
            override_years.add(year)
        try:
            _signed_money_minor(row["amount"], currency)
        except ValueError as exc:
            errors.append(ArchiveError("fire_events.csv", str(exc), column="amount"))
        out.append(
            FireEventRow(
                id=row["id"],
                year=year,
                kind=row["kind"],
                amount=row["amount"],
                label=row["label"],
            )
        )
    out.sort(key=lambda row: (row.year, row.id))

    loans_by_id = {loan["id"]: loan for loan in tables["loans.csv"]}
    setting_ids: set[str] = set()
    seen_loans: set[str] = set()
    settings_out: list[FireLoanSettingRow] = []
    for setting in setting_rows:
        if setting["id"] in setting_ids:
            errors.append(ArchiveError("fire_loan_settings.csv", "duplicate FIRE loan setting id"))
        setting_ids.add(setting["id"])
        if setting["loan_id"] in seen_loans:
            errors.append(ArchiveError("fire_loan_settings.csv", "duplicate FIRE loan setting"))
        seen_loans.add(setting["loan_id"])
        if setting["included"] not in ("true", "false"):
            errors.append(
                ArchiveError(
                    "fire_loan_settings.csv",
                    "invalid FIRE loan setting",
                    column="included",
                )
            )
            continue
        if setting["loan_id"] not in loans_by_id:
            warnings.append(
                ArchiveError(
                    "fire_loan_settings.csv",
                    "FIRE loan setting for a missing loan was skipped",
                    column="loan_id",
                )
            )
            continue
        settings_out.append(
            FireLoanSettingRow(
                id=setting["id"],
                loan_id=setting["loan_id"],
                loan=setting["loan"],
                included=setting["included"],
            )
        )
    return plan, tuple(out), tuple(settings_out)


def _validate_m3_rows(
    tables: dict[str, list[dict[str, str]]],
    categories_by_id: dict[str, dict[str, str]],
    loans_by_id: dict[str, dict[str, str]],
    errors: list[ArchiveError],
    currency: str,
) -> None:
    """Cross-file checks for the F3.8 recurring, income, tax and work rows."""

    ledger_transaction_ids = {row["id"] for row in tables["transactions.csv"]}

    def category(
        file: str,
        row: dict[str, str],
        name_column: str = "category",
        id_column: str = "category_id",
    ) -> bool:
        found = categories_by_id.get(row[id_column])
        if found is None or row[name_column] != found["name"]:
            errors.append(ArchiveError(file, "category reference mismatch"))
            return False
        return True

    tax_rules = tables["tax_rules.csv"]
    tax_by_id: dict[str, dict[str, str]] = {}
    for row in tax_rules:
        if row["id"] in tax_by_id:
            errors.append(ArchiveError("tax_rules.csv", "duplicate tax rule id"))
        tax_by_id[row["id"]] = row
        if row["payment_category_id"]:
            if not row["payment_category"]:
                errors.append(ArchiveError("tax_rules.csv", "payment category reference mismatch"))
            else:
                category("tax_rules.csv", row, "payment_category", "payment_category_id")
        elif row["payment_category"]:
            errors.append(ArchiveError("tax_rules.csv", "payment category reference mismatch"))
        if row["kind"] == "added" and row["base"] != "net":
            errors.append(ArchiveError("tax_rules.csv", "an added tax must use the net base"))

    tax_versions = tables["tax_rule_versions.csv"]
    version_ids: set[str] = set()
    version_keys: set[tuple[str, str]] = set()
    for row in tax_versions:
        rule = tax_by_id.get(row["tax_rule_id"])
        if rule is None or row["tax_rule"] != rule["name"]:
            errors.append(ArchiveError("tax_rule_versions.csv", "tax rule reference mismatch"))
        if row["id"] in version_ids:
            errors.append(ArchiveError("tax_rule_versions.csv", "duplicate tax rule version id"))
        version_ids.add(row["id"])
        key = (row["tax_rule_id"], row["effective_from"])
        if key in version_keys:
            errors.append(ArchiveError("tax_rule_versions.csv", "duplicate tax rule version"))
        version_keys.add(key)
        if row["mode"] == "percent":
            valid = bool(row["rate_bp"]) and not row["fixed_amount"]
        else:
            valid = not row["rate_bp"] and bool(row["fixed_amount"])
        if not valid:
            errors.append(ArchiveError("tax_rule_versions.csv", "invalid tax rule version"))

    income_sources = tables["income_sources.csv"]
    income_by_id: dict[str, dict[str, str]] = {}
    for row in income_sources:
        if row["id"] in income_by_id:
            errors.append(ArchiveError("income_sources.csv", "duplicate income source id"))
        income_by_id[row["id"]] = row
        if category("income_sources.csv", row) and (
            categories_by_id[row["category_id"]]["kind"] != "income"
        ):
            errors.append(
                ArchiveError("income_sources.csv", "income source category kind mismatch")
            )
        if row["currency"] != currency:
            errors.append(ArchiveError("income_sources.csv", "currency differs from workspace"))
        if row["kind"] == "fixed":
            try:
                positive_amount = _money_minor(row["fixed_amount"], currency, allow_zero=False) > 0
            except ValueError:
                positive_amount = False
            valid = positive_amount and not row["rate"]
        else:
            valid = bool(row["rate"]) and not row["fixed_amount"]
        if not valid:
            errors.append(ArchiveError("income_sources.csv", "invalid income source amount"))
        if row["active_to"] and row["active_to"] < row["active_from"]:
            errors.append(ArchiveError("income_sources.csv", "invalid income source range"))
        if row["active_from"][-2:] != "01" or (row["active_to"] and row["active_to"][-2:] != "01"):
            errors.append(ArchiveError("income_sources.csv", "income source starts mid-month"))

    attachments = tables["income_source_tax_rules.csv"]
    attachment_by_id: dict[str, dict[str, str]] = {}
    attachment_pairs: set[tuple[str, str]] = set()
    attachment_orders: set[tuple[str, str]] = set()
    for row in attachments:
        source = income_by_id.get(row["income_source_id"])
        rule = tax_by_id.get(row["tax_rule_id"])
        if source is None or row["income_source"] != source["name"]:
            errors.append(
                ArchiveError("income_source_tax_rules.csv", "income source reference mismatch")
            )
        if rule is None or row["tax_rule"] != rule["name"]:
            errors.append(
                ArchiveError("income_source_tax_rules.csv", "tax rule reference mismatch")
            )
        if row["id"] in attachment_by_id:
            errors.append(
                ArchiveError("income_source_tax_rules.csv", "duplicate income tax rule id")
            )
        attachment_by_id[row["id"]] = row
        pair = (row["income_source_id"], row["tax_rule_id"])
        if pair in attachment_pairs:
            errors.append(ArchiveError("income_source_tax_rules.csv", "duplicate income tax rule"))
        attachment_pairs.add(pair)
        order = (row["income_source_id"], row["sort_order"])
        if order in attachment_orders:
            errors.append(
                ArchiveError("income_source_tax_rules.csv", "duplicate income tax rule order")
            )
        attachment_orders.add(order)
        if row["payment_category_id"]:
            if not row["payment_category"]:
                errors.append(
                    ArchiveError("income_source_tax_rules.csv", "payment category mismatch")
                )
            else:
                category(
                    "income_source_tax_rules.csv", row, "payment_category", "payment_category_id"
                )
        elif row["payment_category"]:
            errors.append(ArchiveError("income_source_tax_rules.csv", "payment category mismatch"))

    work_logs = tables["work_logs.csv"]
    work_log_ids: set[str] = set()
    work_log_keys: set[tuple[str, str]] = set()
    for row in work_logs:
        source = income_by_id.get(row["income_source_id"])
        if source is None or row["income_source"] != source["name"]:
            errors.append(ArchiveError("work_logs.csv", "income source reference mismatch"))
        if row["id"] in work_log_ids:
            errors.append(ArchiveError("work_logs.csv", "duplicate work log id"))
        work_log_ids.add(row["id"])
        key = (row["income_source_id"], row["work_month"])
        if key in work_log_keys:
            errors.append(ArchiveError("work_logs.csv", "duplicate work log month"))
        work_log_keys.add(key)

    work_days = tables["work_days.csv"]
    work_day_ids: set[str] = set()
    work_day_keys: set[tuple[str, str]] = set()
    for row in work_days:
        source = income_by_id.get(row["income_source_id"])
        if source is None or row["income_source"] != source["name"]:
            errors.append(ArchiveError("work_days.csv", "income source reference mismatch"))
        if row["id"] in work_day_ids:
            errors.append(ArchiveError("work_days.csv", "duplicate work day id"))
        work_day_ids.add(row["id"])
        key = (row["income_source_id"], row["work_date"])
        if key in work_day_keys:
            errors.append(ArchiveError("work_days.csv", "duplicate work day"))
        work_day_keys.add(key)
        try:
            units = Decimal(row["units"])
        except InvalidOperation:  # pragma: no cover - the cell validator already parsed it
            units = Decimal(0)
        if not 0 < units <= MAX_WORK_DAY_UNITS:
            errors.append(ArchiveError("work_days.csv", "invalid work day units"))

    items = tables["scheduled_items.csv"]
    item_by_id: dict[str, dict[str, str]] = {}
    for row in items:
        if row["id"] in item_by_id:
            errors.append(ArchiveError("scheduled_items.csv", "duplicate scheduled item id"))
        item_by_id[row["id"]] = row
        category_found = category("scheduled_items.csv", row)
        if category_found and categories_by_id[row["category_id"]]["kind"] != row["direction"]:
            errors.append(ArchiveError("scheduled_items.csv", "category kind mismatch"))
        if row["currency"] != currency:
            errors.append(ArchiveError("scheduled_items.csv", "currency differs from workspace"))
        amount = _money_minor(row["amount"], currency, allow_zero=True)
        if row["amount_mode"] == "from_loan":
            loan = loans_by_id.get(row["loan_id"]) if row["loan_id"] else None
            if loan is None or row["loan"] != loan["name"] or amount != 0:
                errors.append(ArchiveError("scheduled_items.csv", "invalid loan-linked amount"))
            if row["direction"] != "expense":
                errors.append(ArchiveError("scheduled_items.csv", "invalid loan-linked direction"))
        elif row["loan_id"] or row["loan"] or amount <= 0:
            errors.append(ArchiveError("scheduled_items.csv", "invalid scheduled item amount"))
        weekdays = cast("list[object]", json.loads(row["weekdays"]))
        if row["freq"] == "weekly" and not weekdays:
            errors.append(ArchiveError("scheduled_items.csv", "a weekly item needs weekdays"))
        if row["freq"] == "yearly" and (
            not row["month_day"].lstrip("-").isdigit() or row["month_day"] == "-1"
        ):
            errors.append(ArchiveError("scheduled_items.csv", "a yearly item needs a month day"))
        if row["end_date"] and row["start_date"] and row["end_date"] < row["start_date"]:
            errors.append(ArchiveError("scheduled_items.csv", "invalid scheduled item range"))

    occurrences = tables["scheduled_occurrences.csv"]
    occurrence_by_id: dict[str, dict[str, str]] = {}
    occurrence_ids: set[str] = set()
    item_dates: set[tuple[str, str]] = set()
    income_months: set[tuple[str, str]] = set()
    tax_children: set[tuple[str, str]] = set()
    for row in occurrences:
        if row["id"] in occurrence_ids:
            errors.append(ArchiveError("scheduled_occurrences.csv", "duplicate occurrence id"))
        occurrence_ids.add(row["id"])
        occurrence_by_id[row["id"]] = row
        category_found = category("scheduled_occurrences.csv", row)
        if category_found and categories_by_id[row["category_id"]]["kind"] != row["direction"]:
            errors.append(ArchiveError("scheduled_occurrences.csv", "category kind mismatch"))
        if row["currency"] != currency:
            errors.append(
                ArchiveError("scheduled_occurrences.csv", "currency differs from workspace")
            )
        generated = row["generated_by"]
        if generated in {"rule", "manual"}:
            item = item_by_id.get(row["scheduled_item_id"] or "")
            if item is None or row["scheduled_item"] != item["name"]:
                errors.append(
                    ArchiveError("scheduled_occurrences.csv", "scheduled item reference mismatch")
                )
            if not row["scheduled_item_id"] or row["income_source_id"]:
                errors.append(
                    ArchiveError("scheduled_occurrences.csv", "invalid occurrence source")
                )
            key = (row["scheduled_item_id"] or "", row["nominal_date"])
            if key in item_dates:
                errors.append(
                    ArchiveError("scheduled_occurrences.csv", "duplicate occurrence date")
                )
            item_dates.add(key)
        elif generated == "income":
            source = income_by_id.get(row["income_source_id"] or "")
            if source is None or row["income_source"] != source["name"]:
                errors.append(
                    ArchiveError("scheduled_occurrences.csv", "income source reference mismatch")
                )
            if not row["work_month"] or row["direction"] != "income":
                errors.append(
                    ArchiveError("scheduled_occurrences.csv", "invalid income occurrence")
                )
            key = (row["income_source_id"] or "", row["work_month"] or "")
            if key in income_months:
                errors.append(
                    ArchiveError("scheduled_occurrences.csv", "duplicate income occurrence month")
                )
            income_months.add(key)
            if row["parent_occurrence_id"] or row["income_source_tax_rule_id"]:
                errors.append(
                    ArchiveError("scheduled_occurrences.csv", "invalid income occurrence")
                )
        else:
            parent = occurrence_by_id.get(row["parent_occurrence_id"] or "")
            attachment = attachment_by_id.get(row["income_source_tax_rule_id"] or "")
            if parent is None:
                errors.append(
                    ArchiveError(
                        "scheduled_occurrences.csv", "parent occurrence reference mismatch"
                    )
                )
            if attachment is None:
                errors.append(
                    ArchiveError("scheduled_occurrences.csv", "tax attachment reference mismatch")
                )
            if row["direction"] != "expense" or row["scheduled_item_id"] or row["income_source_id"]:
                errors.append(ArchiveError("scheduled_occurrences.csv", "invalid tax occurrence"))
            if parent is not None and parent["id"] == row["id"]:
                errors.append(ArchiveError("scheduled_occurrences.csv", "invalid tax occurrence"))
            key = (row["parent_occurrence_id"] or "", row["income_source_tax_rule_id"] or "")
            if key in tax_children:
                errors.append(ArchiveError("scheduled_occurrences.csv", "duplicate tax occurrence"))
            tax_children.add(key)
        if row["status"] == "posted" and not row["transaction_id"]:
            errors.append(
                ArchiveError("scheduled_occurrences.csv", "a posted occurrence needs a transaction")
            )
        if row["status"] != "posted" and row["transaction_id"]:
            errors.append(
                ArchiveError("scheduled_occurrences.csv", "invalid occurrence transaction")
            )
        if row["transaction_id"] and row["transaction_id"] not in ledger_transaction_ids:
            errors.append(
                ArchiveError("scheduled_occurrences.csv", "occurrence transaction missing")
            )
        if (
            row["previous_transaction_id"]
            and row["previous_transaction_id"] not in ledger_transaction_ids
        ):
            errors.append(
                ArchiveError("scheduled_occurrences.csv", "occurrence transaction missing")
            )

    for row in tables["transactions.csv"]:
        occurrence_id = row.get("scheduled_occurrence_id", "")
        if not occurrence_id:
            continue
        occurrence = occurrence_by_id.get(occurrence_id)
        if occurrence is None or occurrence["transaction_id"] != row["id"]:
            errors.append(
                ArchiveError("transactions.csv", "scheduled occurrence reference mismatch")
            )


def _read_rows(
    files: dict[str, bytes],
    workspace: dict[str, object],
    currency: str,
    version: str,
    errors: list[ArchiveError],
    warnings: list[ArchiveError],
    *,
    risk_policy: RiskTargetPolicyRow | None = None,
) -> ArchiveRows:
    required = required_columns(version)
    major = int(version.split(".", 1)[0])
    read_columns: dict[str, tuple[str, ...]] = {
        name: tuple(columns) for name, columns in CSV_COLUMNS.items()
    }
    if major == 1:
        read_columns.update({name: tuple(columns) for name, columns in LEGACY_CSV_COLUMNS.items()})
    tables: dict[str, list[dict[str, str]]] = {}
    for name, columns in read_columns.items():
        rows: list[dict[str, str]] = []
        tables[name] = rows
        if name not in files:
            continue
        try:
            reader = csv.reader(
                io.StringIO(files[name].decode("utf-8-sig"), newline=""), strict=True
            )
            header = next(reader, list[str]())
            if (
                len(header) > MAX_COLUMNS
                or len(header) != len(set(header))
                or not required.get(name, set()) <= set(header)
            ):
                errors.append(ArchiveError(name, "invalid or missing header", 1))
                continue
            warnings.extend(
                ArchiveError(name, f"unknown column: {key}", 1, key)
                for key in header
                if key not in columns
            )
            for index, cells in enumerate(reader):
                if len(errors) >= MAX_ERRORS:
                    break
                line = reader.line_num
                if len(cells) != len(header):
                    errors.append(ArchiveError(name, "wrong number of cells", line))
                    continue
                raw = dict(zip(header, cells, strict=True))
                row: dict[str, str] = {}
                for column in columns:
                    value = raw.get(column, "")
                    if column == "sort_order" and not value:
                        value = str(index)
                    try:
                        if (
                            column in required.get(name, set())
                            and not value
                            and not (name == "investment_transactions.csv" and column == "date")
                        ):
                            raise ValueError("required value missing")
                        row[column] = _validate_cell(name, column, value, currency)
                    except ValueError as exc:
                        errors.append(ArchiveError(name, str(exc), line, column))
                if len(row) == len(columns):
                    if name == "loan_rate_changes.csv":
                        mode = row["mode"] or "fixed"
                        if mode == "fixed" and not row["rate_bp"]:
                            errors.append(
                                ArchiveError(name, "a fixed rate change needs a rate", line)
                            )
                            continue
                        if mode == "variable" and (
                            not row["reference_rate_id"] or not row["margin_bp"]
                        ):
                            errors.append(
                                ArchiveError(
                                    name,
                                    "a variable rate change needs a reference rate and margin",
                                    line,
                                )
                            )
                            continue
                    rows.append(row)
        except (UnicodeDecodeError, csv.Error) as exc:
            errors.append(ArchiveError(name, str(exc)))
    if len(errors) >= MAX_ERRORS:
        # The rows are incomplete, so cross-file checks would only add noise.
        errors.append(ArchiveError("archive", "too many errors; later rows were not checked"))
        return ArchiveRows(workspace, (), (), (), ())

    months = tables["months.csv"]
    if len({row["month"] for row in months}) != len(months):
        errors.append(ArchiveError("months.csv", "duplicate month"))

    categories = tables["categories.csv"]
    by_id = {row["id"]: row for row in categories}
    if len(by_id) != len(categories):
        errors.append(ArchiveError("categories.csv", "duplicate category id"))
    for name in ("transactions.csv", "budget_lines.csv"):
        seen: set[object] = set()
        for row in tables[name]:
            category = by_id.get(row["category_id"])
            kind = row.get("direction", row.get("kind", ""))
            if (
                category is None
                or (kind and kind != category["kind"])
                or row["category"] != category["name"]
            ):
                errors.append(ArchiveError(name, "category reference mismatch"))
            key = (row["month"], row["category_id"]) if name == "budget_lines.csv" else row["id"]
            if key and key in seen:
                errors.append(ArchiveError(name, "duplicate row identity"))
            seen.add(key)

    networth_categories = tables["networth_categories.csv"]
    networth_by_id = {row["id"]: row for row in networth_categories}
    if len(networth_by_id) != len(networth_categories):
        errors.append(ArchiveError("networth_categories.csv", "duplicate net-worth category id"))
    active_networth_names: set[tuple[str, str]] = set()
    for row in networth_categories:
        if not row["archived_at"]:
            key = (row["side"], name_key(row["name"]))
            if key in active_networth_names:
                errors.append(
                    ArchiveError(
                        "networth_categories.csv", "duplicate active net-worth category name"
                    )
                )
            active_networth_names.add(key)

    networth_items = tables["networth_items.csv"]
    networth_items_by_id = {row["id"]: row for row in networth_items}
    if len(networth_items_by_id) != len(networth_items):
        errors.append(ArchiveError("networth_items.csv", "duplicate net-worth item id"))
    active_links: set[tuple[str, str]] = set()
    for row in networth_items:
        category = networth_by_id.get(row["category_id"])
        if (
            category is None
            or row["side"] != category["side"]
            or row["category"] != category["name"]
        ):
            errors.append(
                ArchiveError("networth_items.csv", "net-worth category reference mismatch")
            )
        linked = row["valuation_mode"] == "linked"
        if linked != bool(row["link_type"] and row["link_id"]):
            errors.append(ArchiveError("networth_items.csv", "invalid link"))
        elif linked and not row["archived_at"]:
            key = (row["link_type"], row["link_id"])
            if key in active_links:
                errors.append(ArchiveError("networth_items.csv", "duplicate active link"))
            active_links.add(key)

    item_valuations = tables["item_valuations.csv"]
    seen_valuations: set[str] = set()
    for row in item_valuations:
        item = networth_items_by_id.get(row["item_id"])
        if item is None or row["item"] != item["name"]:
            errors.append(ArchiveError("item_valuations.csv", "item valuation reference mismatch"))
        elif row["currency"] != item["currency"]:
            errors.append(ArchiveError("item_valuations.csv", "item valuation currency differs"))
        elif item["valuation_mode"] == "linked":
            errors.append(ArchiveError("item_valuations.csv", "linked item has valuations"))
        if row["id"] in seen_valuations:
            errors.append(ArchiveError("item_valuations.csv", "duplicate item valuation id"))
        seen_valuations.add(row["id"])

    networth_snapshots = tables["networth_snapshots.csv"]
    seen_snapshots: set[tuple[str, str]] = set()
    seen_snapshot_ids: set[str] = set()
    for row in networth_snapshots:
        key = (row["as_of"], row["source"])
        if key in seen_snapshots:
            errors.append(
                ArchiveError("networth_snapshots.csv", "duplicate snapshot date and source")
            )
        seen_snapshots.add(key)
        if row["id"] in seen_snapshot_ids:
            errors.append(ArchiveError("networth_snapshots.csv", "duplicate snapshot id"))
        seen_snapshot_ids.add(row["id"])

    asset_classes = tables["asset_classes.csv"]
    asset_classes_by_id = {row["id"]: row for row in asset_classes}
    if len(asset_classes_by_id) != len(asset_classes):
        errors.append(ArchiveError("asset_classes.csv", "duplicate asset class id"))
    active_asset_names: set[str] = set()
    for row in asset_classes:
        if not row["archived_at"]:
            key = name_key(row["name"])
            if key in active_asset_names:
                errors.append(
                    ArchiveError("asset_classes.csv", "duplicate active asset class name")
                )
            active_asset_names.add(key)

    instruments = tables["instruments.csv"]
    instruments_by_id = {row["id"]: row for row in instruments}
    if len(instruments_by_id) != len(instruments):
        errors.append(ArchiveError("instruments.csv", "duplicate instrument id"))
    active_instrument_names: set[str] = set()
    for row in instruments:
        if row["type"] == "currency" and row["unit_label"] != row["quote_currency"]:
            errors.append(ArchiveError("instruments.csv", "currency unit label mismatch"))
        if not row["archived_at"]:
            key = name_key(row["name"])
            if key in active_instrument_names:
                errors.append(ArchiveError("instruments.csv", "duplicate active instrument name"))
            active_instrument_names.add(key)

    allocations = tables["instrument_allocations.csv"]
    allocation_ids: set[str] = set()
    allocation_pairs: set[tuple[str, str]] = set()
    weights: dict[str, int] = {}
    for row in allocations:
        if row["id"] in allocation_ids:
            errors.append(ArchiveError("instrument_allocations.csv", "duplicate allocation id"))
        allocation_ids.add(row["id"])
        instrument = instruments_by_id.get(row["instrument_id"])
        asset_class = asset_classes_by_id.get(row["asset_class_id"])
        if (
            instrument is None
            or asset_class is None
            or row["instrument"] != instrument["name"]
            or row["asset_class"] != asset_class["name"]
        ):
            errors.append(
                ArchiveError("instrument_allocations.csv", "allocation reference mismatch")
            )
        pair = (row["instrument_id"], row["asset_class_id"])
        if pair in allocation_pairs:
            errors.append(ArchiveError("instrument_allocations.csv", "duplicate allocation row"))
        allocation_pairs.add(pair)
        weights[row["instrument_id"]] = weights.get(row["instrument_id"], 0) + int(row["weight_bp"])
    for instrument in instruments:
        if weights.get(instrument["id"]) != 10_000:
            errors.append(
                ArchiveError("instrument_allocations.csv", "allocation weights must total 100%")
            )

    transactions = tables["investment_transactions.csv"]
    transaction_ids: set[str] = set()
    for row in transactions:
        if row["id"] in transaction_ids:
            errors.append(
                ArchiveError("investment_transactions.csv", "duplicate investment transaction id")
            )
        transaction_ids.add(row["id"])
        instrument = instruments_by_id.get(row["instrument_id"])
        if (
            instrument is None
            or row["instrument"] != instrument["name"]
            or row["quote_currency"] != instrument["quote_currency"]
        ):
            errors.append(
                ArchiveError("investment_transactions.csv", "instrument reference mismatch")
            )
        try:
            _money_minor(row["fee"], row["quote_currency"], allow_zero=True)
        except ValueError as exc:
            errors.append(ArchiveError("investment_transactions.csv", str(exc), column="fee"))
        settlement = (
            row["settlement_currency"],
            row["settlement_unit_price"],
            row["settlement_fee"],
        )
        if any(settlement) and not all(settlement):
            errors.append(
                ArchiveError("investment_transactions.csv", "settlement fields must be all or none")
            )
        elif row["settlement_currency"]:
            if row["settlement_currency"] != currency:
                errors.append(
                    ArchiveError(
                        "investment_transactions.csv",
                        "settlement currency differs from workspace",
                    )
                )
            if instrument is not None and (
                instrument["quote_currency"] == currency or instrument["type"] == "currency"
            ):
                errors.append(
                    ArchiveError("investment_transactions.csv", "settlement is not allowed here")
                )
            try:
                _money_minor(row["settlement_fee"], row["settlement_currency"], allow_zero=True)
            except ValueError as exc:
                errors.append(
                    ArchiveError("investment_transactions.csv", str(exc), column="settlement_fee")
                )
        if row["type"] == "dividend":
            if Decimal(row["quantity"]) != 1:
                errors.append(
                    ArchiveError(
                        "investment_transactions.csv",
                        "invalid dividend encoding",
                        column="quantity",
                    )
                )
            try:
                gross_minor = _money_minor(
                    row["unit_price"], row["quote_currency"], allow_zero=False
                )
                fee_minor = _money_minor(row["fee"], row["quote_currency"], allow_zero=True)
                if fee_minor > gross_minor:
                    raise ValueError("withholding exceeds the gross amount")
            except ValueError as exc:
                errors.append(
                    ArchiveError("investment_transactions.csv", str(exc), column="unit_price")
                )
            if (
                not row["fx_to_base"]
                or Decimal(row["fx_to_base"]) <= 0
                or row["quote_currency"] == currency
                and row["fx_to_base"] != "1"
            ):
                errors.append(
                    ArchiveError(
                        "investment_transactions.csv", "invalid dividend FX", column="fx_to_base"
                    )
                )
            if any(settlement):
                errors.append(
                    ArchiveError("investment_transactions.csv", "dividend has settlement fields")
                )
        elif row["type"] == "split":
            if instrument is not None and instrument["type"] in {"currency", "bond_model"}:
                errors.append(
                    ArchiveError(
                        "investment_transactions.csv", "split is not allowed for this instrument"
                    )
                )
            if (
                row["quantity"] == row["unit_price"]
                or Decimal(row["quantity"]) <= 0
                or Decimal(row["unit_price"]) <= 0
            ):
                errors.append(ArchiveError("investment_transactions.csv", "invalid split encoding"))
            if row["fee"] not in {"", "0", "0.00", "0.0"}:
                errors.append(ArchiveError("investment_transactions.csv", "split fee must be zero"))
            if row["fx_to_base"]:
                errors.append(ArchiveError("investment_transactions.csv", "split must not have FX"))
            if any(settlement):
                errors.append(
                    ArchiveError("investment_transactions.csv", "split has settlement fields")
                )
        elif row["income_transaction_id"]:
            errors.append(
                ArchiveError("investment_transactions.csv", "income link is only for dividends")
            )

    bonds = tables["bond_terms.csv"]
    bond_ids: set[str] = set()
    bond_instruments: set[str] = set()
    for row in bonds:
        if row["id"] in bond_ids:
            errors.append(ArchiveError("bond_terms.csv", "duplicate bond terms id"))
        bond_ids.add(row["id"])
        instrument = instruments_by_id.get(row["instrument_id"])
        if (
            instrument is None
            or row["instrument"] != instrument["name"]
            or instrument["type"] != "bond_model"
        ):
            errors.append(ArchiveError("bond_terms.csv", "bond terms reference mismatch"))
        if row["instrument_id"] in bond_instruments:
            errors.append(ArchiveError("bond_terms.csv", "duplicate bond terms instrument"))
        bond_instruments.add(row["instrument_id"])
        try:
            _money_minor(
                row["face_value"],
                instrument["quote_currency"] if instrument else currency,
                allow_zero=False,
            )
        except ValueError as exc:
            errors.append(ArchiveError("bond_terms.csv", str(exc), column="face_value"))
        mode = row["early_redemption_fee_mode"]
        rate_set = bool(row["early_redemption_fee_rate_bp"])
        fee_set = bool(row["early_redemption_fee"])
        if (
            (mode == "" and (rate_set or fee_set))
            or (mode == "percent" and (not rate_set or fee_set))
            or (mode == "fixed" and (rate_set or not fee_set))
        ):
            errors.append(ArchiveError("bond_terms.csv", "invalid early redemption fee"))
        if mode == "fixed" and instrument is not None:
            try:
                _money_minor(
                    row["early_redemption_fee"], instrument["quote_currency"], allow_zero=True
                )
            except ValueError as exc:
                errors.append(
                    ArchiveError("bond_terms.csv", str(exc), column="early_redemption_fee")
                )
        try:
            periods = [
                BondRatePeriod(
                    date.fromisoformat(str(item["from_date"])),
                    int(str(item["annual_rate_bp"])),
                )
                for item in cast("list[dict[str, object]]", json.loads(row["rate_schedule"]))
            ]
            validate_rate_schedule(periods, date.fromisoformat(row["maturity_date"]))
        except (ValueError, KeyError, TypeError):
            errors.append(ArchiveError("bond_terms.csv", "invalid rate schedule"))

    prices = tables["price_points.csv"]
    price_ids: set[str] = set()
    price_keys: set[tuple[str, str, str]] = set()
    for row in prices:
        if row["id"] in price_ids:
            errors.append(ArchiveError("price_points.csv", "duplicate price point id"))
        price_ids.add(row["id"])
        instrument = instruments_by_id.get(row["instrument_id"])
        if instrument is None or row["instrument"] != instrument["name"]:
            errors.append(ArchiveError("price_points.csv", "price point reference mismatch"))
        key = (row["instrument_id"], row["date"], row["source"])
        if key in price_keys:
            errors.append(ArchiveError("price_points.csv", "duplicate instrument, date and source"))
        price_keys.add(key)

    fx_rates = tables["fx_rates.csv"]
    fx_ids: set[str] = set()
    fx_keys: set[tuple[str, str, str, str]] = set()
    for row in fx_rates:
        if row["id"] in fx_ids:
            errors.append(ArchiveError("fx_rates.csv", "duplicate FX rate id"))
        fx_ids.add(row["id"])
        if row["base_currency"] != currency:
            errors.append(ArchiveError("fx_rates.csv", "FX base currency differs from workspace"))
        key = (row["base_currency"], row["quote_currency"], row["date"], row["source"])
        if key in fx_keys:
            errors.append(ArchiveError("fx_rates.csv", "duplicate FX pair, date and source"))
        fx_keys.add(key)

    configs = tables["price_source_configs.csv"]
    config_ids: set[str] = set()
    config_providers: set[str] = set()
    for row in configs:
        if row["id"] in config_ids:
            errors.append(ArchiveError("price_source_configs.csv", "duplicate provider config id"))
        config_ids.add(row["id"])
        if row["provider_key"] in config_providers:
            errors.append(ArchiveError("price_source_configs.csv", "duplicate provider config"))
        config_providers.add(row["provider_key"])

    reference_rates = tables["reference_rates.csv"]
    reference_rates_by_id: dict[str, dict[str, str]] = {}
    reference_rate_keys: set[str] = set()
    for row in reference_rates:
        if row["id"] in reference_rates_by_id:
            errors.append(ArchiveError("reference_rates.csv", "duplicate reference rate id"))
        reference_rates_by_id[row["id"]] = row
        key = name_key(row["name"])
        if key in reference_rate_keys:
            errors.append(ArchiveError("reference_rates.csv", "duplicate reference rate name"))
        reference_rate_keys.add(key)

    reference_values = tables["reference_rate_values.csv"]
    reference_value_ids: set[str] = set()
    reference_value_keys: set[tuple[str, str]] = set()
    for row in reference_values:
        if row["id"] in reference_value_ids:
            errors.append(
                ArchiveError("reference_rate_values.csv", "duplicate reference rate value id")
            )
        reference_value_ids.add(row["id"])
        rate = reference_rates_by_id.get(row["reference_rate_id"])
        if rate is None or row["reference_rate"] != rate["name"]:
            errors.append(
                ArchiveError("reference_rate_values.csv", "reference rate value reference mismatch")
            )
        key = (row["reference_rate_id"], row["effective_from"])
        if key in reference_value_keys:
            errors.append(
                ArchiveError("reference_rate_values.csv", "duplicate reference rate value")
            )
        reference_value_keys.add(key)

    loans = tables["loans.csv"]
    loans_by_id: dict[str, dict[str, str]] = {}
    ledger_transaction_ids = {row["id"] for row in tables["transactions.csv"]}
    for row in loans:
        if row["id"] in loans_by_id:
            errors.append(ArchiveError("loans.csv", "duplicate loan id"))
        loans_by_id[row["id"]] = row
        term = int(row["term_months"])
        if (row["kind"] == "installment_plan" and term < 0) or (
            row["kind"] != "installment_plan" and term < 1
        ):
            errors.append(ArchiveError("loans.csv", "invalid loan term", column="term_months"))
        if row["origination_date"] and row["first_payment_date"] <= row["origination_date"]:
            errors.append(
                ArchiveError(
                    "loans.csv",
                    "first payment is not after origination",
                    column="first_payment_date",
                )
            )
        drawdown_mode = row.get("drawdown_mode", "full_at_origination")
        interest_only = int(row.get("interest_only_months", "0") or 0)
        if drawdown_mode not in {"full_at_origination", "tranches"}:
            errors.append(ArchiveError("loans.csv", "invalid drawdown mode"))
        if drawdown_mode == "tranches" and not row["principal_original"]:
            errors.append(
                ArchiveError(
                    "loans.csv",
                    "tranched loan needs a principal",
                    column="principal_original",
                )
            )
        if term > 0 and interest_only >= term:
            errors.append(
                ArchiveError(
                    "loans.csv",
                    "invalid interest-only period",
                    column="interest_only_months",
                )
            )
        if row["kind"] == "installment_plan" and interest_only != 0:
            errors.append(
                ArchiveError(
                    "loans.csv",
                    "invalid interest-only period",
                    column="interest_only_months",
                )
            )
        if row["rate_mode"] == "fixed":
            if row["reference_rate_id"] or row["margin_bp"]:
                errors.append(ArchiveError("loans.csv", "invalid loan rate configuration"))
        else:
            rate = reference_rates_by_id.get(row["reference_rate_id"])
            if rate is None or row["reference_rate"] != rate["name"] or not row["margin_bp"]:
                errors.append(ArchiveError("loans.csv", "invalid loan rate configuration"))
        if row["reference_rate_id"] and not row["reference_rate"]:
            errors.append(
                ArchiveError(
                    "loans.csv", "invalid loan rate configuration", column="reference_rate_id"
                )
            )
        if row["property_item_id"]:
            item = networth_items_by_id.get(row["property_item_id"])
            if item is None or row["property_item"] != item["name"]:
                errors.append(
                    ArchiveError(
                        "loans.csv", "loan property item mismatch", column="property_item_id"
                    )
                )
        elif row["property_item"]:
            errors.append(
                ArchiveError("loans.csv", "loan property item mismatch", column="property_item_id")
            )
        if row["kind"] != "annuity" and row["installment_override"]:
            errors.append(ArchiveError("loans.csv", "installment override is annuity only"))
        if (row["overpayment_mode"] == "none" and row["overpayment_amount"]) or (
            row["overpayment_mode"] != "none" and not row["overpayment_amount"]
        ):
            errors.append(ArchiveError("loans.csv", "invalid loan overpayment"))
        if (
            row["overpayment_mode"] == "target_total"
            and row["installment_override"]
            and row["overpayment_amount"]
        ):
            override = _money_minor(row["installment_override"], row["currency"], allow_zero=False)
            target = _money_minor(row["overpayment_amount"], row["currency"], allow_zero=False)
            if target < override:
                errors.append(ArchiveError("loans.csv", "invalid loan overpayment"))

    def _loan_reference(file: str, row: dict[str, str]) -> None:
        loan = loans_by_id.get(row["loan_id"])
        if loan is None or row["loan"] != loan["name"]:
            errors.append(ArchiveError(file, "loan reference mismatch"))

    rate_changes = tables["loan_rate_changes.csv"]
    rate_change_ids: set[str] = set()
    rate_change_keys: set[tuple[str, str]] = set()
    for row in rate_changes:
        _loan_reference("loan_rate_changes.csv", row)
        if row["id"] in rate_change_ids:
            errors.append(ArchiveError("loan_rate_changes.csv", "duplicate loan rate change id"))
        rate_change_ids.add(row["id"])
        key = (row["loan_id"], row["effective_from"])
        if key in rate_change_keys:
            errors.append(ArchiveError("loan_rate_changes.csv", "duplicate loan rate change"))
        rate_change_keys.add(key)
        if row["mode"] == "variable":
            rate = reference_rates_by_id.get(row["reference_rate_id"])
            if rate is None or row["reference_rate"] != rate["name"]:
                errors.append(
                    ArchiveError("loan_rate_changes.csv", "rate change reference mismatch")
                )
        elif row["reference_rate_id"] or row["margin_bp"] or not row["rate_bp"]:
            errors.append(
                ArchiveError("loan_rate_changes.csv", "invalid rate change configuration")
            )

    transfers = tables["loan_transfers.csv"]
    transfer_ids: set[str] = set()
    transfer_totals: dict[str, int] = {}
    for row in transfers:
        _loan_reference("loan_transfers.csv", row)
        if row["id"] in transfer_ids:
            errors.append(ArchiveError("loan_transfers.csv", "duplicate loan transfer id"))
        transfer_ids.add(row["id"])
        if len(row["note"]) > 200:
            errors.append(
                ArchiveError("loan_transfers.csv", "invalid transfer note", column="note")
            )
        loan = loans_by_id.get(row["loan_id"])
        if loan is None:
            continue
        if loan.get("drawdown_mode", "full_at_origination") != "tranches":
            errors.append(ArchiveError("loan_transfers.csv", "transfer on a non-tranched loan"))
            continue
        try:
            amount = _money_minor(row["amount"], loan["currency"], allow_zero=False)
        except ValueError:
            continue
        transfer_totals[row["loan_id"]] = transfer_totals.get(row["loan_id"], 0) + amount
        if row["date"] and loan["origination_date"] and row["date"] < loan["origination_date"]:
            errors.append(
                ArchiveError("loan_transfers.csv", "transfer before loan start", column="date")
            )
    for loan_id, total in transfer_totals.items():
        loan = loans_by_id[loan_id]
        if loan["principal_original"]:
            principal = _money_minor(loan["principal_original"], loan["currency"], allow_zero=False)
            if total > principal:
                errors.append(
                    ArchiveError("loan_transfers.csv", "transfers exceed the loan principal")
                )

    cost_components = tables["loan_cost_components.csv"]
    cost_ids: set[str] = set()
    for row in cost_components:
        _loan_reference("loan_cost_components.csv", row)
        if row["id"] in cost_ids:
            errors.append(
                ArchiveError("loan_cost_components.csv", "duplicate loan cost component id")
            )
        cost_ids.add(row["id"])
        if row["mode"] == "percent":
            valid = bool(row["rate_bp"]) and not row["fixed_amount"]
        else:
            valid = not row["rate_bp"] and bool(row["fixed_amount"])
        if not valid:
            errors.append(ArchiveError("loan_cost_components.csv", "invalid cost component"))
        if row["effective_to"] and row["effective_to"] < row["effective_from"]:
            errors.append(
                ArchiveError(
                    "loan_cost_components.csv",
                    "invalid cost component range",
                    column="effective_to",
                )
            )

    overpayments = tables["loan_overpayments.csv"]
    overpayment_loans: dict[str, str] = {}
    for row in overpayments:
        _loan_reference("loan_overpayments.csv", row)
        if row["id"] in overpayment_loans:
            errors.append(ArchiveError("loan_overpayments.csv", "duplicate loan overpayment id"))
        overpayment_loans[row["id"]] = row["loan_id"]

    payments = tables["loan_payments.csv"]
    payment_ids: set[str] = set()
    for row in payments:
        _loan_reference("loan_payments.csv", row)
        if row["id"] in payment_ids:
            errors.append(ArchiveError("loan_payments.csv", "duplicate loan payment id"))
        payment_ids.add(row["id"])
        total = _money_minor(row["total"], currency, allow_zero=False)
        components = sum(
            _money_minor(row[column], currency, allow_zero=True)
            for column in ("principal", "interest", "costs", "overpayment")
        )
        if total != components:
            errors.append(ArchiveError("loan_payments.csv", "loan payment components differ"))
        if row["transaction_id"] and row["transaction_id"] not in ledger_transaction_ids:
            errors.append(ArchiveError("loan_payments.csv", "loan payment transaction missing"))
        planned_id = row["planned_overpayment_id"]
        if planned_id and (
            row["kind"] != LoanPaymentKind.OVERPAYMENT.value
            or overpayment_loans.get(planned_id) != row["loan_id"]
            or _money_minor(row["overpayment"], currency, allow_zero=True) != total
        ):
            errors.append(ArchiveError("loan_payments.csv", "invalid planned overpayment link"))

    checkpoints = tables["loan_balance_checkpoints.csv"]
    checkpoint_ids: set[str] = set()
    checkpoint_keys: set[tuple[str, str]] = set()
    for row in checkpoints:
        _loan_reference("loan_balance_checkpoints.csv", row)
        if row["id"] in checkpoint_ids:
            errors.append(
                ArchiveError("loan_balance_checkpoints.csv", "duplicate loan balance checkpoint id")
            )
        checkpoint_ids.add(row["id"])
        key = (row["loan_id"], row["as_of"])
        if key in checkpoint_keys:
            errors.append(
                ArchiveError("loan_balance_checkpoints.csv", "duplicate loan balance checkpoint")
            )
        checkpoint_keys.add(key)

    scenarios = tables["loan_scenarios.csv"]
    scenario_ids: set[str] = set()
    scenario_keys: set[tuple[str, str]] = set()
    for row in scenarios:
        _loan_reference("loan_scenarios.csv", row)
        if row["id"] in scenario_ids:
            errors.append(ArchiveError("loan_scenarios.csv", "duplicate loan scenario id"))
        scenario_ids.add(row["id"])
        key = (row["loan_id"], name_key(row["name"]))
        if key in scenario_keys:
            errors.append(ArchiveError("loan_scenarios.csv", "duplicate loan scenario name"))
        scenario_keys.add(key)
        mode = row["overpayment_mode"]
        if (
            (mode == "" and (row["overpayment_amount"] or row["overpayment_strategy"]))
            or (mode == "none" and (row["overpayment_amount"] or row["overpayment_strategy"]))
            or (mode not in {"", "none"} and not row["overpayment_amount"])
        ):
            errors.append(ArchiveError("loan_scenarios.csv", "invalid loan scenario"))
        if bool(row["rate_shift_bp"]) != bool(row["rate_shift_from"]):
            errors.append(ArchiveError("loan_scenarios.csv", "invalid loan scenario"))
        if bool(row["one_off_date"]) != bool(row["one_off_amount"]):
            errors.append(ArchiveError("loan_scenarios.csv", "invalid loan scenario"))

    plans = tables["installment_plans.csv"]
    plan_ids: set[str] = set()
    plan_loans: set[str] = set()
    for row in plans:
        _loan_reference("installment_plans.csv", row)
        if row["id"] in plan_ids:
            errors.append(ArchiveError("installment_plans.csv", "duplicate installment plan id"))
        plan_ids.add(row["id"])
        if row["loan_id"] in plan_loans:
            errors.append(ArchiveError("installment_plans.csv", "duplicate installment plan loan"))
        plan_loans.add(row["loan_id"])
        loan = loans_by_id.get(row["loan_id"])
        if loan is not None and loan["kind"] != "installment_plan":
            errors.append(
                ArchiveError(
                    "installment_plans.csv",
                    "installment plan must reference an installment-plan loan",
                )
            )
        category = by_id.get(row["category_id"])
        if category is None or row["category"] != category["name"]:
            errors.append(
                ArchiveError("installment_plans.csv", "installment plan category mismatch")
            )

    _validate_m3_rows(tables, by_id, loans_by_id, errors, currency)

    if major == 1:
        fire_plan, fire_events, fire_loan_settings = _validate_legacy_fire(tables, errors, warnings)
    else:
        fire_plan, fire_events, fire_loan_settings = _validate_current_fire(
            tables, errors, warnings
        )

    return ArchiveRows(
        workspace=workspace,
        categories=tuple(
            CategoryRow(
                row["id"],
                row["kind"],
                row["name"],
                row["treatment"],
                row["color"],
                int(row["sort_order"]),
                row["archived_at"] or None,
            )
            for row in categories
        ),
        budget_lines=tuple(BudgetLineRow(**row) for row in tables["budget_lines.csv"]),
        transactions=tuple(
            TransactionRow(
                row["date"],
                row["direction"],
                row["amount"],
                row["currency"],
                row["category"],
                row["description"],
                row["category_id"],
                row["id"],
                row["deleted_at"] or None,
                row["source"] or "",
                row["scheduled_occurrence_id"] or None,
            )
            for row in tables["transactions.csv"]
        ),
        months=tuple(
            MonthRow(row["month"], row["closed_at"] or None, row["plan_started_at"] or None)
            for row in tables["months.csv"]
        ),
        scheduled_items=tuple(
            ScheduledItemRow(
                row["id"],
                row["name"],
                row["direction"],
                row["category_id"],
                row["category"],
                row["loan_id"] or None,
                row["loan"],
                row["amount_mode"],
                row["amount"],
                row["currency"],
                row["start_date"],
                row["end_date"] or None,
                int(row["max_count"]) if row["max_count"] else None,
                row["freq"],
                int(row["interval"]),
                row["weekdays"],
                row["month_day"],
                int(row["month"]),
                row["weekend_policy"],
                row["notes"],
                row["auto_post"],
                row["is_tax"],
                int(row["reminder_lead_days"]) if row["reminder_lead_days"] else None,
                row["paused_at"] or None,
                row["archived_at"] or None,
            )
            for row in tables["scheduled_items.csv"]
        ),
        scheduled_occurrences=tuple(
            ScheduledOccurrenceRow(
                row["id"],
                row["scheduled_item_id"] or None,
                row["scheduled_item"],
                row["income_source_id"] or None,
                row["income_source"],
                row["work_month"] or None,
                row["parent_occurrence_id"] or None,
                row["income_source_tax_rule_id"] or None,
                row["direction"],
                row["category_id"],
                row["category"],
                row["nominal_date"],
                row["due_date"],
                row["expected"],
                row["currency"],
                row["amount_state"],
                row["status"],
                row["generated_by"],
                row["transaction_id"] or None,
                row["previous_transaction_id"] or None,
                row["rescheduled_at"] or None,
                row["amount_overridden"],
                row["label"],
            )
            for row in tables["scheduled_occurrences.csv"]
        ),
        income_sources=tuple(
            IncomeSourceRow(
                row["id"],
                row["name"],
                row["kind"],
                row["category_id"],
                row["category"],
                row["currency"],
                row["fixed_amount"],
                row["rate"],
                row["unit_label"],
                row["default_units_per_click"],
                int(row["pay_day"]),
                int(row["pay_lag_months"]),
                row["expected_mode"],
                row["expected_units"],
                int(row["average_months"]),
                row["active_from"],
                row["active_to"] or None,
                row["archived_at"] or None,
            )
            for row in tables["income_sources.csv"]
        ),
        tax_rules=tuple(
            TaxRuleRow(
                row["id"],
                row["name"],
                row["kind"],
                row["base"],
                int(row["payment_day"]),
                row["payment_timing"],
                row["payment_category_id"] or None,
                row["payment_category"],
                row["notes"],
                row["archived_at"] or None,
            )
            for row in tables["tax_rules.csv"]
        ),
        tax_rule_versions=tuple(
            TaxRuleVersionRow(
                row["id"],
                row["tax_rule_id"],
                row["tax_rule"],
                row["effective_from"],
                row["mode"],
                int(row["rate_bp"]) if row["rate_bp"] else None,
                row["fixed_amount"],
            )
            for row in tables["tax_rule_versions.csv"]
        ),
        income_source_tax_rules=tuple(
            IncomeSourceTaxRuleRow(
                row["id"],
                row["income_source_id"],
                row["income_source"],
                row["tax_rule_id"],
                row["tax_rule"],
                int(row["sort_order"]),
                row["generate_payment"],
                row["payment_category_id"] or None,
                row["payment_category"],
                int(row["due_day"]) if row["due_day"] else None,
                int(row["due_month_offset"]) if row["due_month_offset"] else None,
            )
            for row in tables["income_source_tax_rules.csv"]
        ),
        work_logs=tuple(
            WorkLogRow(
                row["id"],
                row["income_source_id"],
                row["income_source"],
                row["work_month"],
                row["units"],
                row["derived_from_days"],
            )
            for row in tables["work_logs.csv"]
        ),
        work_days=tuple(
            WorkDayRow(
                row["id"],
                row["income_source_id"],
                row["income_source"],
                row["work_date"],
                row["units"],
            )
            for row in tables["work_days.csv"]
        ),
        networth_categories=tuple(
            NetWorthCategoryRow(
                row["id"],
                row["side"],
                row["name"],
                row["color"],
                int(row["sort_order"]),
                row["archived_at"] or None,
            )
            for row in networth_categories
        ),
        networth_items=tuple(
            NetWorthItemRow(
                row["id"],
                row["side"],
                row["category"],
                row["category_id"],
                row["name"],
                row["currency"],
                row["notes"],
                row["acquired_on"] or None,
                row["valuation_mode"],
                row["link_type"] or None,
                row["link_id"] or None,
                row["include_in_net_worth"],
                row["investable"],
                row["archived_at"] or None,
                row["estimate_between"],
            )
            for row in networth_items
        ),
        item_valuations=tuple(
            ItemValuationRow(
                row["id"],
                row["item_id"],
                row["item"],
                row["as_of"],
                row["value"],
                row["currency"],
                row["note"],
                row["created_at"] or None,
            )
            for row in item_valuations
        ),
        networth_snapshots=tuple(
            NetWorthSnapshotRow(
                row["id"],
                row["as_of"],
                row["assets"],
                row["liabilities"],
                row["currency"],
                row["breakdown"],
                row["source"],
            )
            for row in networth_snapshots
        ),
        asset_classes=tuple(
            AssetClassRow(
                row["id"],
                row["name"],
                row["investable"],
                row["color"],
                int(row["sort_order"]),
                row["risk_tier"],
                row["archived_at"] or None,
            )
            for row in asset_classes
        ),
        instruments=tuple(
            InstrumentRow(
                row["id"],
                row["name"],
                row["symbol"],
                row["type"],
                row["quote_currency"],
                row["unit_label"],
                row["valuation_source"],
                row["provider_key"],
                row["provider_symbol"],
                row["provider_backfilled_at"] or None,
                row["risk_tier_override"],
                row["archived_at"] or None,
            )
            for row in instruments
        ),
        instrument_allocations=tuple(
            InstrumentAllocationRow(
                row["id"],
                row["instrument_id"],
                row["instrument"],
                row["asset_class_id"],
                row["asset_class"],
                int(row["weight_bp"]),
            )
            for row in allocations
        ),
        investment_transactions=tuple(
            InvestmentTransactionRow(
                row["id"],
                row["instrument_id"],
                row["instrument"],
                row["date"] or None,
                row["type"],
                row["quantity"],
                row["unit_price"],
                row["quote_currency"],
                row["fee"],
                row["fx_to_base"],
                row["note"],
                row["settlement_currency"],
                row["settlement_unit_price"],
                row["settlement_fee"],
                row["deleted_at"] or None,
                row["income_transaction_id"] or None,
            )
            for row in transactions
        ),
        bond_terms=tuple(
            BondTermsRow(
                row["id"],
                row["instrument_id"],
                row["instrument"],
                row["series_code"],
                row["face_value"],
                row["maturity_date"],
                row["interest_mode"],
                row["rate_schedule"],
                int(row["tax_rate_bp"]),
                row["early_redemption_fee_mode"],
                int(row["early_redemption_fee_rate_bp"])
                if row["early_redemption_fee_rate_bp"]
                else None,
                row["early_redemption_fee"],
            )
            for row in bonds
        ),
        price_points=tuple(
            PricePointRow(
                row["id"],
                row["instrument_id"],
                row["instrument"],
                row["date"],
                row["price"],
                row["source"],
                row["provider_key"],
            )
            for row in prices
        ),
        fx_rates=tuple(
            FxRateRow(
                row["id"],
                row["base_currency"],
                row["quote_currency"],
                row["date"],
                row["rate"],
                row["source"],
            )
            for row in fx_rates
        ),
        price_source_configs=tuple(
            PriceSourceConfigRow(
                row["id"],
                row["provider_key"],
                row["enabled"],
                int(row["daily_call_budget"]),
                row["fx_backfilled"],
            )
            for row in configs
        ),
        risk_target_policy=risk_policy,
        reference_rates=tuple(
            ReferenceRateRow(row["id"], row["name"], row["notes"]) for row in reference_rates
        ),
        reference_rate_values=tuple(
            ReferenceRateValueRow(
                row["id"],
                row["reference_rate_id"],
                row["reference_rate"],
                row["effective_from"],
                int(row["value_bp"]),
            )
            for row in reference_values
        ),
        loans=tuple(
            LoanRow(
                row["id"],
                row["name"],
                row["kind"],
                row["currency"],
                row["principal_original"],
                row["origination_date"] or None,
                row["first_payment_date"],
                int(row["term_months"]),
                int(row["payment_day"]),
                row["rate_mode"],
                row["day_count"],
                row.get("drawdown_mode", "full_at_origination"),
                int(row.get("interest_only_months", "0") or 0),
                int(row["margin_bp"]) if row["margin_bp"] else None,
                row["reference_rate_id"] or None,
                row["reference_rate"],
                row["property_item_id"] or None,
                row["property_item"],
                row["auto_record_payments"],
                row["installment_override"],
                row["overpayment_mode"],
                row["overpayment_amount"],
                row["overpayment_strategy"],
                row["archived_at"] or None,
                actual_365_payment_mode=row.get(
                    "actual_365_payment_mode", Actual365PaymentMode.LEGACY.value
                ),
            )
            for row in loans
        ),
        loan_rate_changes=tuple(
            LoanRateChangeRow(
                id=row["id"],
                loan_id=row["loan_id"],
                loan=row["loan"],
                effective_from=row["effective_from"],
                rate_bp=int(row["rate_bp"]) if row["rate_bp"] else None,
                mode=row["mode"] or "fixed",
                reference_rate_id=row["reference_rate_id"] or None,
                reference_rate=row["reference_rate"] or None,
                margin_bp=int(row["margin_bp"]) if row["margin_bp"] else None,
            )
            for row in rate_changes
        ),
        loan_transfers=tuple(
            LoanTransferRow(
                id=row["id"],
                loan_id=row["loan_id"],
                loan=row["loan"],
                date=row["date"],
                amount=row["amount"],
                note=row["note"],
            )
            for row in tables["loan_transfers.csv"]
        ),
        loan_cost_components=tuple(
            LoanCostComponentRow(
                row["id"],
                row["loan_id"],
                row["loan"],
                row["name"],
                row["mode"],
                int(row["rate_bp"]) if row["rate_bp"] else None,
                row["fixed_amount"],
                row["basis"],
                row["effective_from"],
                row["effective_to"] or None,
            )
            for row in cost_components
        ),
        loan_overpayments=tuple(
            LoanOverpaymentRow(
                row["id"],
                row["loan_id"],
                row["loan"],
                row["date"],
                row["amount"],
                row["note"],
            )
            for row in overpayments
        ),
        loan_payments=tuple(
            LoanPaymentRow(
                row["id"],
                row["loan_id"],
                row["loan"],
                row["date"],
                row["kind"],
                row["total"],
                row["principal"],
                row["interest"],
                row["costs"],
                row["overpayment"],
                row["note"],
                row["source"],
                row["transaction_id"] or None,
                row["planned_overpayment_id"] or None,
            )
            for row in payments
        ),
        loan_balance_checkpoints=tuple(
            LoanBalanceCheckpointRow(
                row["id"],
                row["loan_id"],
                row["loan"],
                row["as_of"],
                row["remaining_principal"],
                row["note"],
            )
            for row in checkpoints
        ),
        loan_scenarios=tuple(
            LoanScenarioRow(
                row["id"],
                row["loan_id"],
                row["loan"],
                row["name"],
                row["overpayment_mode"],
                row["overpayment_amount"],
                row["overpayment_strategy"],
                int(row["rate_shift_bp"]) if row["rate_shift_bp"] else None,
                row["rate_shift_from"] or None,
                row["one_off_date"] or None,
                row["one_off_amount"],
            )
            for row in scenarios
        ),
        installment_plans=tuple(
            InstallmentPlanRow(
                row["id"],
                row["loan_id"],
                row["loan"],
                row["category_id"],
                row["category"],
                row["installment"],
                int(row["remaining_count"]),
                row["end_date"],
                row["closed_at"] or None,
            )
            for row in plans
        ),
        fire_plan=fire_plan,
        fire_events=fire_events,
        fire_loan_settings=fire_loan_settings,
    )
