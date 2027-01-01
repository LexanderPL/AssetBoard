"""One row factory per workspace-owned model, for the tenant-isolation test.

A factory builds an unsaved row for the requested workspace (creating any non-workspace rows it
needs, such as users). ``update_values`` is a valid change for the cross-tenant update check.
Adding a workspace-owned model without an entry here fails
``test_discovery_finds_every_workspace_owned_model_with_repository_and_factory``.
"""

from __future__ import annotations

import itertools
import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from assetboard.db.models.api import ApiToken, ApiTransactionKey
from assetboard.db.models.dashboard import DashboardPreference
from assetboard.db.models.fire import FireEvent, FireLoanSetting, FireScenario
from assetboard.db.models.identity import AuditEvent, Invitation, Membership, User
from assetboard.db.models.import_batch import ImportBatch, ImportCategoryMapping
from assetboard.db.models.income import IncomeSource, IncomeSourceTaxRule, WorkDay, WorkLog
from assetboard.db.models.investments import (
    AssetClass,
    BondTerms,
    Instrument,
    InstrumentAllocation,
    InvestmentTransaction,
    RiskTargetPolicy,
)
from assetboard.db.models.ledger import BudgetLine, Category, MonthState, Transaction
from assetboard.db.models.loans import (
    InstallmentPlan,
    Loan,
    LoanBalanceCheckpoint,
    LoanCostComponent,
    LoanOverpayment,
    LoanPayment,
    LoanRateChange,
    LoanScenario,
    LoanTransfer,
    ReferenceRate,
    ReferenceRateValue,
)
from assetboard.db.models.networth import (
    ItemValuation,
    NetWorthCategory,
    NetWorthItem,
    NetWorthSnapshot,
)
from assetboard.db.models.notifications import EmailDelivery, NotificationPreference, ReminderSlot
from assetboard.db.models.price_alerts import LatestAlertQuote, PriceAlert
from assetboard.db.models.prices import (
    FxRate,
    PricePoint,
    PriceSourceConfig,
    ProviderError,
)
from assetboard.db.models.scheduled import ScheduledItem, ScheduledOccurrence
from assetboard.db.models.tax import TaxRule, TaxRuleVersion
from assetboard.services.invitations import new_token


@dataclass(frozen=True)
class TenantCase:
    factory: Callable[[Session, UUID], Any]
    update_values: Mapping[str, object] = field(default_factory=dict[str, object])
    # Operations the repository must refuse; asserted against the repository's own declaration.
    unsupported: frozenset[str] = frozenset()


def _user(session: Session) -> User:
    user = User(email=f"member-{uuid4().hex[:12]}@example.com", display_name="Member")
    session.add(user)
    session.flush()
    return user


def make_membership(session: Session, workspace_id: UUID) -> Membership:
    return Membership(workspace_id=workspace_id, user_id=_user(session).id, role="viewer")


def make_api_token(session: Session, workspace_id: UUID) -> ApiToken:
    membership = make_membership(session, workspace_id)
    session.add(membership)
    session.flush()
    return ApiToken(
        workspace_id=workspace_id,
        membership_id=membership.id,
        name="Integration",
        token_hash=uuid4().hex + uuid4().hex,
        scope="read",
        mfa_verified=False,
    )


def make_api_transaction_key(session: Session, workspace_id: UUID) -> ApiTransactionKey:
    token = make_api_token(session, workspace_id)
    session.add(token)
    session.flush()
    return ApiTransactionKey(
        workspace_id=workspace_id,
        token_id=token.id,
        key="example",
        request_hash="a" * 64,
        transaction_id=uuid4(),
    )


def make_dashboard_preference(session: Session, workspace_id: UUID) -> DashboardPreference:
    return DashboardPreference(
        workspace_id=workspace_id,
        user_id=_user(session).id,
        widgets=["month-in-out", "upcoming"],
        customised_at=session.info["clock"].now(),
    )


def make_audit_event(session: Session, workspace_id: UUID) -> AuditEvent:
    return AuditEvent(
        id=uuid4(),
        workspace_id=workspace_id,
        actor_type="user",
        action="test.created",
        entity_type="test",
        entity_id=uuid4().hex,
        data={"synthetic": True},
        ts=session.info["clock"].now(),
    )


def make_invitation(session: Session, workspace_id: UUID) -> Invitation:
    _token, token_hash = new_token()
    now = session.info["clock"].now()
    return Invitation(
        workspace_id=workspace_id,
        token_hash=token_hash,
        role="viewer",
        email=None,
        expires_at=now + timedelta(days=7),
        failed_email_attempts=0,
        created_by_user_id=_user(session).id,
    )


def make_category(session: Session, workspace_id: UUID) -> Category:
    name = f"Category {uuid4().hex[:8]}"
    return Category(
        workspace_id=workspace_id,
        name=name,
        name_key=name.casefold(),
        kind="expense",
        treatment="regular",
        color="#16a34a",
        sort_order=0,
    )


# (workspace, month) is unique: each row gets its own month.
_MONTHS = itertools.count()
# (workspace, as_of, source) is unique: each snapshot gets its own month too.
_SNAPSHOT_MONTHS = itertools.count()
# (workspace, base, quote, date, source) is unique: each FX row gets its own date.
_FX_DATES = itertools.count()


def make_month_state(session: Session, workspace_id: UUID) -> MonthState:
    index = next(_MONTHS)
    return MonthState(workspace_id=workspace_id, month=date(2000 + index // 12, 1 + index % 12, 1))


def make_transaction(session: Session, workspace_id: UUID) -> Transaction:
    """A transaction with its own category in the same workspace (composite foreign key)."""
    category = make_category(session, workspace_id)
    session.add(category)
    session.flush()
    return Transaction(
        workspace_id=workspace_id,
        direction="expense",
        date=date(2026, 10, 7),
        amount_minor=1250,
        currency="EUR",
        category_id=category.id,
        description="Groceries",
        description_key="groceries",
        source="manual",
        created_by_user_id=None,
    )


def make_budget_line(session: Session, workspace_id: UUID) -> BudgetLine:
    """A planned value with its own category in the same workspace (composite foreign key)."""
    category = make_category(session, workspace_id)
    session.add(category)
    session.flush()
    return BudgetLine(
        workspace_id=workspace_id,
        month=date(2026, 10, 1),
        category_id=category.id,
        planned_minor=55000,
        currency="EUR",
    )


def make_scheduled_item(session: Session, workspace_id: UUID) -> ScheduledItem:
    category = make_category(session, workspace_id)
    session.add(category)
    session.flush()
    return ScheduledItem(
        workspace_id=workspace_id,
        name="Insurance",
        direction="expense",
        category_id=category.id,
        amount_mode="fixed",
        amount_minor=180000,
        currency="EUR",
        start_date=date(2026, 1, 1),
        freq="monthly",
        interval=1,
        weekdays=[],
        month_day="14",
        month=1,
        weekend_policy="none",
        notes="",
    )


def make_scheduled_occurrence(session: Session, workspace_id: UUID) -> ScheduledOccurrence:
    item = make_scheduled_item(session, workspace_id)
    session.add(item)
    session.flush()
    return ScheduledOccurrence(
        workspace_id=workspace_id,
        scheduled_item_id=item.id,
        category_id=item.category_id,
        direction="expense",
        nominal_date=date(2026, 3, 14),
        due_date=date(2026, 3, 14),
        expected_minor=180000,
        currency="EUR",
        amount_state="confirmed",
        status="pending",
        label="Insurance",
    )


def make_tax_rule(session: Session, workspace_id: UUID) -> TaxRule:
    return TaxRule(
        workspace_id=workspace_id,
        name=f"Tax {uuid4().hex[:8]}",
        kind="payer_withheld",
        base="net",
        notes="Synthetic fixture",
    )


def make_tax_rule_version(session: Session, workspace_id: UUID) -> TaxRuleVersion:
    rule = make_tax_rule(session, workspace_id)
    session.add(rule)
    session.flush()
    return TaxRuleVersion(
        workspace_id=workspace_id,
        tax_rule_id=rule.id,
        effective_from=date(2026, 1, 1),
        mode="percent",
        rate_bp=1200,
        fixed_minor=None,
    )


def make_income_source(session: Session, workspace_id: UUID) -> IncomeSource:
    # (workspace, kind, name_key) is unique: each income source gets its own category.
    name = f"Salary {uuid4().hex[:8]}"
    category = Category(
        workspace_id=workspace_id,
        name=name,
        name_key=name.casefold(),
        kind="income",
        treatment="regular",
        color="#16a34a",
        sort_order=0,
    )
    session.add(category)
    session.flush()
    return IncomeSource(
        workspace_id=workspace_id,
        name="Salary",
        kind="variable",
        category_id=category.id,
        currency="EUR",
        fixed_minor=None,
        rate_minor=123000,
        unit_label="day",
        pay_day=10,
        pay_lag_months=1,
        expected_mode="manual",
        expected_units=None,
        average_months=3,
        active_from=date(2026, 1, 1),
        active_to=None,
    )


def make_work_log(session: Session, workspace_id: UUID) -> WorkLog:
    source = make_income_source(session, workspace_id)
    session.add(source)
    session.flush()
    return WorkLog(
        workspace_id=workspace_id,
        income_source_id=source.id,
        work_month=date(2026, 1, 1),
        units=Decimal("19"),
    )


def make_work_day(session: Session, workspace_id: UUID) -> WorkDay:
    source = make_income_source(session, workspace_id)
    session.add(source)
    session.flush()
    return WorkDay(
        workspace_id=workspace_id,
        income_source_id=source.id,
        work_date=date(2026, 1, 5),
        units=Decimal("1"),
    )


def make_income_source_tax_rule(session: Session, workspace_id: UUID) -> IncomeSourceTaxRule:
    source = make_income_source(session, workspace_id)
    category = make_category(session, workspace_id)
    rule = make_tax_rule(session, workspace_id)
    session.add_all([source, category, rule])
    session.flush()
    return IncomeSourceTaxRule(
        workspace_id=workspace_id,
        income_source_id=source.id,
        tax_rule_id=rule.id,
        sort_order=0,
        generate_payment=True,
        payment_category_id=category.id,
        due_day=10,
        due_month_offset=1,
    )


def make_notification_preference(session: Session, workspace_id: UUID) -> NotificationPreference:
    member = make_membership(session, workspace_id)
    session.add(member)
    session.flush()
    return NotificationPreference(
        workspace_id=workspace_id,
        user_id=member.user_id,
        enabled=True,
        mode="digest",
        digest_time=time(8, 0),
        default_lead_days=3,
        notify_due_soon=True,
        notify_overdue=True,
        notify_work_logs=True,
        include_amounts=False,
    )


def make_email_delivery(session: Session, workspace_id: UUID) -> EmailDelivery:
    member = make_membership(session, workspace_id)
    session.add(member)
    session.flush()
    return EmailDelivery(
        workspace_id=workspace_id,
        user_id=member.user_id,
        kind="reminder",
        dedupe_key=str(uuid4()),
        verification_id=uuid4(),
        status="pending",
        params={},
        attempts=0,
        available_at=session.info["clock"].now(),
    )


def make_reminder_slot(session: Session, workspace_id: UUID) -> ReminderSlot:
    delivery = make_email_delivery(session, workspace_id)
    session.add(delivery)
    session.flush()
    return ReminderSlot(
        workspace_id=workspace_id,
        user_id=delivery.user_id,
        kind="overdue",
        subject_key=str(uuid4()),
        sent_on=date(2026, 1, 1),
        delivery_id=delivery.id,
    )


def make_price_alert(session: Session, workspace_id: UUID) -> PriceAlert:
    member = make_membership(session, workspace_id)
    instrument = make_instrument(session, workspace_id)
    session.add_all((member, instrument))
    session.flush()
    return PriceAlert(
        workspace_id=workspace_id,
        user_id=member.user_id,
        instrument_id=instrument.id,
        provider="eodhd",
        currency="EUR",
        direction="above",
        mode="once",
        status="enabled",
        threshold=Decimal("100"),
    )


def make_latest_alert_quote(session: Session, workspace_id: UUID) -> LatestAlertQuote:
    instrument = make_instrument(session, workspace_id)
    session.add(instrument)
    session.flush()
    return LatestAlertQuote(
        id=instrument.id, workspace_id=workspace_id, date=date(2026, 1, 1), price=Decimal("50")
    )


def make_import_batch(session: Session, workspace_id: UUID) -> ImportBatch:
    return ImportBatch(
        workspace_id=workspace_id,
        source="transactions_csv",
        mode="merge",
        filename="synthetic.csv",
        file_sha256="a" * 64,
        size_bytes=1,
        options={},
        status="uploaded",
        started_by_user_id=None,
    )


def make_import_category_mapping(session: Session, workspace_id: UUID) -> ImportCategoryMapping:
    category = make_category(session, workspace_id)
    session.add(category)
    session.flush()
    return ImportCategoryMapping(
        workspace_id=workspace_id,
        kind="expense",
        source_name_key=f"source-{category.id.hex}",
        category_id=category.id,
        action="map",
    )


def make_asset_class(session: Session, workspace_id: UUID) -> AssetClass:
    name = f"Asset class {uuid4().hex[:8]}"
    return AssetClass(
        workspace_id=workspace_id,
        name=name,
        name_key=name.casefold(),
        investable=True,
        color="#16a34a",
        sort_order=0,
    )


def make_risk_target_policy(session: Session, workspace_id: UUID) -> RiskTargetPolicy:
    return RiskTargetPolicy(
        workspace_id=workspace_id,
        mode="fixed",
        safe_bp=5000,
        growth_bp=4000,
        speculative_bp=1000,
        tolerance_bp=500,
    )


def make_instrument(session: Session, workspace_id: UUID) -> Instrument:
    name = f"Instrument {uuid4().hex[:8]}"
    return Instrument(
        workspace_id=workspace_id,
        name=name,
        name_key=name.casefold(),
        symbol="TEST",
        type="etf",
        quote_currency="EUR",
        unit_label="share",
        valuation_source="manual",
    )


def make_instrument_allocation(session: Session, workspace_id: UUID) -> InstrumentAllocation:
    asset_class = make_asset_class(session, workspace_id)
    session.add(asset_class)
    instrument = make_instrument(session, workspace_id)
    session.add(instrument)
    session.flush()
    return InstrumentAllocation(
        workspace_id=workspace_id,
        instrument_id=instrument.id,
        asset_class_id=asset_class.id,
        weight_bp=10_000,
    )


def make_investment_transaction(session: Session, workspace_id: UUID) -> InvestmentTransaction:
    instrument = make_instrument(session, workspace_id)
    session.add(instrument)
    session.flush()
    return InvestmentTransaction(
        workspace_id=workspace_id,
        instrument_id=instrument.id,
        date=date(2026, 3, 1),
        type="buy",
        quantity=Decimal("1"),
        unit_price=Decimal("100"),
        quote_currency="EUR",
        fee_minor=0,
        fx_to_base=Decimal("1"),
        note="Synthetic",
    )


def make_bond_terms(session: Session, workspace_id: UUID) -> BondTerms:
    instrument = make_instrument(session, workspace_id)
    instrument.type = "bond_model"
    instrument.valuation_source = "bond_model"
    session.add(instrument)
    session.flush()
    return BondTerms(
        workspace_id=workspace_id,
        instrument_id=instrument.id,
        series_code="OTS",
        face_value_minor=10_000,
        maturity_date=date(2027, 1, 1),
        interest_mode="capitalized_annually",
        rate_schedule=[{"from_date": "2026-01-01", "annual_rate_bp": 500}],
        tax_rate_bp=1_900,
    )


def make_price_point(session: Session, workspace_id: UUID) -> PricePoint:
    instrument = make_instrument(session, workspace_id)
    session.add(instrument)
    session.flush()
    return PricePoint(
        workspace_id=workspace_id,
        instrument_id=instrument.id,
        date=date(2026, 3, 1),
        price=Decimal("100"),
        source="manual",
    )


def make_fx_rate(session: Session, workspace_id: UUID) -> FxRate:
    index = next(_FX_DATES)
    return FxRate(
        workspace_id=workspace_id,
        base_currency="EUR",
        quote_currency="USD",
        date=date(2026, 1, 1) + timedelta(days=index),
        rate=Decimal("0.92"),
        source="manual",
    )


def make_price_source_config(session: Session, workspace_id: UUID) -> PriceSourceConfig:
    return PriceSourceConfig(
        workspace_id=workspace_id,
        provider_key=f"p{uuid4().hex[:8]}",
        enabled=False,
        settings_encrypted=None,
    )


def make_provider_error(session: Session, workspace_id: UUID) -> ProviderError:
    instrument = make_instrument(session, workspace_id)
    session.add(instrument)
    session.flush()
    return ProviderError(
        workspace_id=workspace_id,
        provider_key="nbp",
        instrument_id=instrument.id,
        scope="latest",
        code="http_500",
        occurred_at=session.info["clock"].now(),
        attempts=1,
    )


def make_networth_category(session: Session, workspace_id: UUID) -> NetWorthCategory:
    name = f"Net worth category {uuid4().hex[:8]}"
    return NetWorthCategory(
        workspace_id=workspace_id,
        name=name,
        name_key=name.casefold(),
        side="asset",
        color="#16a34a",
        sort_order=0,
    )


def make_reference_rate(session: Session, workspace_id: UUID) -> ReferenceRate:
    name = f"Reference rate {uuid4().hex[:8]}"
    return ReferenceRate(
        workspace_id=workspace_id,
        name=name,
        name_key=name.casefold(),
        notes="",
    )


def make_reference_rate_value(session: Session, workspace_id: UUID) -> ReferenceRateValue:
    rate = make_reference_rate(session, workspace_id)
    session.add(rate)
    session.flush()
    return ReferenceRateValue(
        workspace_id=workspace_id,
        reference_rate_id=rate.id,
        effective_from=date(2026, 1, 1),
        value_bp=500,
    )


def make_loan(session: Session, workspace_id: UUID) -> Loan:
    return Loan(
        workspace_id=workspace_id,
        name=f"Loan {uuid4().hex[:8]}",
        kind="annuity",
        currency="EUR",
        principal_original_minor=None,
        origination_date=None,
        first_payment_date=date(2026, 1, 1),
        term_months=12,
        payment_day=1,
        rate_mode="fixed",
        day_count="monthly",
        margin_bp=None,
        reference_rate_id=None,
        installment_override_minor=None,
        overpayment_mode="none",
        overpayment_amount_minor=None,
        overpayment_strategy="reduce_term",
        archived_at=None,
    )


def make_installment_plan(session: Session, workspace_id: UUID) -> InstallmentPlan:
    loan = make_loan(session, workspace_id)
    loan.kind = "installment_plan"
    loan.principal_original_minor = 100_000
    loan.term_months = 10
    session.add(loan)
    session.flush()
    category = make_category(session, workspace_id)
    session.add(category)
    session.flush()
    return InstallmentPlan(
        workspace_id=workspace_id,
        loan_id=loan.id,
        category_id=category.id,
        installment_minor=10_000,
        remaining_count=10,
        end_date=date(2026, 10, 1),
        closed_at=None,
    )


def make_loan_rate_change(session: Session, workspace_id: UUID) -> LoanRateChange:
    loan = make_loan(session, workspace_id)
    session.add(loan)
    session.flush()
    return LoanRateChange(
        workspace_id=workspace_id,
        loan_id=loan.id,
        effective_from=date(2026, 1, 1),
        rate_bp=500,
    )


def make_loan_transfer(session: Session, workspace_id: UUID) -> LoanTransfer:
    loan = make_loan(session, workspace_id)
    session.add(loan)
    session.flush()
    return LoanTransfer(
        workspace_id=workspace_id,
        loan_id=loan.id,
        date=date(2026, 1, 15),
        amount_minor=10_000,
        note="",
    )


def make_loan_cost_component(session: Session, workspace_id: UUID) -> LoanCostComponent:
    loan = make_loan(session, workspace_id)
    session.add(loan)
    session.flush()
    return LoanCostComponent(
        workspace_id=workspace_id,
        loan_id=loan.id,
        name="Insurance",
        mode="fixed",
        rate_bp=None,
        fixed_minor=1_000,
        basis="opening_balance",
        effective_from=date(2026, 1, 1),
        effective_to=None,
    )


def make_loan_overpayment(session: Session, workspace_id: UUID) -> LoanOverpayment:
    loan = make_loan(session, workspace_id)
    session.add(loan)
    session.flush()
    return LoanOverpayment(
        workspace_id=workspace_id,
        loan_id=loan.id,
        date=date(2026, 1, 15),
        amount_minor=10_000,
        note="",
    )


def make_loan_balance_checkpoint(session: Session, workspace_id: UUID) -> LoanBalanceCheckpoint:
    loan = make_loan(session, workspace_id)
    session.add(loan)
    session.flush()
    return LoanBalanceCheckpoint(
        workspace_id=workspace_id,
        loan_id=loan.id,
        as_of=date(2026, 1, 1),
        remaining_principal_minor=100_000,
        note="",
    )


def make_loan_payment(session: Session, workspace_id: UUID) -> LoanPayment:
    loan = make_loan(session, workspace_id)
    session.add(loan)
    session.flush()
    return LoanPayment(
        workspace_id=workspace_id,
        loan_id=loan.id,
        date=date(2026, 1, 1),
        kind="installment",
        total_minor=10_000,
        principal_minor=8_000,
        interest_minor=2_000,
        costs_minor=0,
        overpayment_minor=0,
        note="",
        source="manual",
        transaction_id=None,
    )


def make_loan_scenario(session: Session, workspace_id: UUID) -> LoanScenario:
    loan = make_loan(session, workspace_id)
    session.add(loan)
    session.flush()
    return LoanScenario(
        workspace_id=workspace_id,
        loan_id=loan.id,
        name=f"Scenario {uuid4().hex[:8]}",
        name_key=f"scenario-{uuid4().hex}",
        overpayment_mode="fixed_extra",
        overpayment_amount_minor=50_000,
        overpayment_strategy="reduce_term",
        rate_shift_bp=None,
        rate_shift_from=None,
        one_off_date=None,
        one_off_amount_minor=None,
    )


def make_fire_scenario(session: Session, workspace_id: UUID) -> FireScenario:
    payload = {
        "v": 1,
        "name": f"FIRE plan {uuid4().hex[:8]}",
        "name_key": "fire plan",
        "start_year": 2026,
        "is_default": False,
        "archived_at": None,
        "income_mode": "manual",
        "expenses_mode": "manual",
        "portfolio_mode": "manual",
        "income_manual_minor": 500_000,
        "expenses_manual_minor": 300_000,
        "portfolio_manual_minor": 10_000_000,
        "expense_exclusion_ids": [],
    }
    return FireScenario(
        workspace_id=workspace_id,
        currency="EUR",
        birth_year=1985,
        inflation_bp=250,
        real_return_bp=500,
        income_growth_bp=300,
        stop_working_age=55,
        horizon_age=90,
        rule="returns_cover_expenses",
        swr_bp=None,
        income_minor=500_000,
        expenses_minor=300_000,
        portfolio_minor=10_000_000,
        needs_review=True,
        is_live=False,
        legacy=json.dumps(payload, sort_keys=True),
    )


def make_legacy_fire_scenario(session: Session, workspace_id: UUID) -> FireScenario:
    payload = {
        "v": 1,
        "name": f"Old FIRE plan {uuid4().hex[:8]}",
        "name_key": "old fire plan",
        "start_year": 2026,
        "is_default": True,
        "archived_at": None,
        "income_mode": "manual",
        "expenses_mode": "manual",
        "portfolio_mode": "manual",
        "income_manual_minor": 500_000,
        "expenses_manual_minor": 300_000,
        "portfolio_manual_minor": 10_000_000,
        "expense_exclusion_ids": [],
    }
    return FireScenario(
        workspace_id=workspace_id,
        currency="EUR",
        birth_year=1985,
        inflation_bp=250,
        real_return_bp=500,
        income_growth_bp=300,
        stop_working_age=55,
        horizon_age=90,
        rule="returns_cover_expenses",
        swr_bp=None,
        income_minor=500_000,
        expenses_minor=300_000,
        portfolio_minor=10_000_000,
        needs_review=True,
        is_live=False,
        legacy=json.dumps(payload, sort_keys=True),
    )


def make_fire_event(session: Session, workspace_id: UUID) -> FireEvent:
    scenario = make_legacy_fire_scenario(session, workspace_id)
    session.add(scenario)
    session.flush()
    return FireEvent(
        workspace_id=workspace_id,
        scenario_id=scenario.id,
        year=2028,
        kind="expense_change",
        amount_minor=-50_000,
        label="Mortgage repaid",
    )


def make_fire_loan_setting(session: Session, workspace_id: UUID) -> FireLoanSetting:
    loan = make_loan(session, workspace_id)
    session.add(loan)
    session.flush()
    plan = session.scalars(
        select(FireScenario).where(
            FireScenario.workspace_id == workspace_id, FireScenario.is_live.is_(True)
        )
    ).first()
    if plan is None:
        plan = FireScenario(
            workspace_id=workspace_id,
            currency="EUR",
            birth_year=1985,
            inflation_bp=250,
            real_return_bp=500,
            income_growth_bp=300,
            stop_working_age=55,
            horizon_age=90,
            rule="returns_cover_expenses",
            swr_bp=None,
            income_minor=500_000,
            expenses_minor=300_000,
            portfolio_minor=10_000_000,
            needs_review=False,
            is_live=True,
            legacy=None,
        )
        session.add(plan)
        session.flush()
    return FireLoanSetting(
        workspace_id=workspace_id,
        scenario_id=plan.id,
        loan_id=loan.id,
        included=False,
    )


def make_networth_item(session: Session, workspace_id: UUID) -> NetWorthItem:
    category = make_networth_category(session, workspace_id)
    session.add(category)
    session.flush()
    return NetWorthItem(
        workspace_id=workspace_id,
        side="asset",
        category_id=category.id,
        name="Synthetic item",
        currency="EUR",
        notes="",
        acquired_on=None,
        valuation_mode="manual",
        link_type=None,
        link_id=None,
        include_in_net_worth=True,
        investable=False,
        estimate_between=True,
    )


def make_item_valuation(session: Session, workspace_id: UUID) -> ItemValuation:
    item = make_networth_item(session, workspace_id)
    session.add(item)
    session.flush()
    return ItemValuation(
        workspace_id=workspace_id,
        item_id=item.id,
        as_of=date(2026, 10, 7),
        value_minor=125000,
        currency="EUR",
        note="Synthetic",
    )


def make_networth_snapshot(session: Session, workspace_id: UUID) -> NetWorthSnapshot:
    index = next(_SNAPSHOT_MONTHS)
    return NetWorthSnapshot(
        workspace_id=workspace_id,
        as_of=date(2000 + index // 12, 1 + index % 12, 1),
        assets_minor=125000,
        liabilities_minor=25000,
        net_minor=100000,
        currency="EUR",
        breakdown={"v": 1, "categories": [], "not_counted": {"non_base": 0, "no_value": 0}},
        source="manual",
    )


TENANT_CASES: dict[type[Any], TenantCase] = {
    ApiToken: TenantCase(make_api_token, update_values={"name": "Updated integration"}),
    ApiTransactionKey: TenantCase(make_api_transaction_key, update_values={"key": "updated"}),
    ScheduledItem: TenantCase(make_scheduled_item, update_values={"name": "Rent"}),
    ScheduledOccurrence: TenantCase(make_scheduled_occurrence, update_values={"label": "Rent"}),
    Membership: TenantCase(make_membership, update_values={"role": "editor"}),
    DashboardPreference: TenantCase(
        make_dashboard_preference, update_values={"widgets": ["month-in-out"]}
    ),
    AuditEvent: TenantCase(make_audit_event, unsupported=frozenset({"update", "delete"})),
    # Invitations change only through named transitions (revoke, mark_used, ...).
    Invitation: TenantCase(make_invitation, unsupported=frozenset({"update", "delete"})),
    Category: TenantCase(make_category, update_values={"color": "#e11d48"}),
    AssetClass: TenantCase(make_asset_class, update_values={"color": "#e11d48"}),
    Instrument: TenantCase(make_instrument, update_values={"name": "Updated instrument"}),
    RiskTargetPolicy: TenantCase(make_risk_target_policy, update_values={"mode": "age_scaled"}),
    InstrumentAllocation: TenantCase(
        make_instrument_allocation, update_values={"weight_bp": 5_000}
    ),
    InvestmentTransaction: TenantCase(
        make_investment_transaction, update_values={"note": "Updated"}
    ),
    BondTerms: TenantCase(
        make_bond_terms,
        update_values={"series_code": "EDO"},
        unsupported=frozenset({"delete"}),
    ),
    PricePoint: TenantCase(make_price_point, update_values={"price": Decimal("101")}),
    FxRate: TenantCase(make_fx_rate, update_values={"rate": Decimal("0.93")}),
    PriceSourceConfig: TenantCase(make_price_source_config, update_values={"enabled": True}),
    ProviderError: TenantCase(make_provider_error, unsupported=frozenset({"update"})),
    NetWorthCategory: TenantCase(make_networth_category, update_values={"color": "#e11d48"}),
    NetWorthItem: TenantCase(make_networth_item, update_values={"name": "Updated item"}),
    # Valuations are append-only.
    ItemValuation: TenantCase(
        make_item_valuation,
        update_values={"value_minor": 130000},
        unsupported=frozenset({"delete"}),
    ),
    # Snapshots are replaced as a whole (delete and recreate), never edited.
    NetWorthSnapshot: TenantCase(
        make_networth_snapshot,
        unsupported=frozenset({"update"}),
    ),
    # Reopening clears the closed fields; rows are never deleted.
    MonthState: TenantCase(
        make_month_state,
        update_values={"closed_at": datetime(2026, 1, 31, 12, tzinfo=UTC)},
        unsupported=frozenset({"delete"}),
    ),
    # Soft delete only (``deleted_at`` through ``update``); rows are never removed.
    Transaction: TenantCase(
        make_transaction,
        update_values={"description": "Market", "description_key": "market"},
        unsupported=frozenset({"delete"}),
    ),
    # A zero plan removes the line (generic delete); values change through update.
    BudgetLine: TenantCase(make_budget_line, update_values={"planned_minor": 999}),
    TaxRule: TenantCase(make_tax_rule, update_values={"name": "Updated tax"}),
    TaxRuleVersion: TenantCase(
        make_tax_rule_version,
        unsupported=frozenset({"update", "delete"}),
    ),
    IncomeSource: TenantCase(make_income_source, update_values={"name": "Updated salary"}),
    WorkLog: TenantCase(make_work_log, update_values={"units": Decimal("20")}),
    WorkDay: TenantCase(make_work_day, update_values={"units": Decimal("0.5")}),
    IncomeSourceTaxRule: TenantCase(make_income_source_tax_rule, update_values={"due_day": 12}),
    NotificationPreference: TenantCase(
        make_notification_preference, update_values={"enabled": False}
    ),
    EmailDelivery: TenantCase(make_email_delivery, update_values={"status": "failed"}),
    ReminderSlot: TenantCase(make_reminder_slot, update_values={"subject_key": "edited"}),
    PriceAlert: TenantCase(make_price_alert, update_values={"status": "paused"}),
    LatestAlertQuote: TenantCase(make_latest_alert_quote, update_values={"price": Decimal("51")}),
    ImportBatch: TenantCase(
        make_import_batch,
        update_values={"status": "failed"},
        unsupported=frozenset({"delete"}),
    ),
    ImportCategoryMapping: TenantCase(
        make_import_category_mapping,
        update_values={"source_name_key": "renamed"},
    ),
    ReferenceRate: TenantCase(make_reference_rate, update_values={"notes": "Updated"}),
    ReferenceRateValue: TenantCase(make_reference_rate_value, update_values={"value_bp": 600}),
    Loan: TenantCase(make_loan, update_values={"name": "Updated loan"}),
    LoanRateChange: TenantCase(make_loan_rate_change, update_values={"rate_bp": 600}),
    LoanTransfer: TenantCase(make_loan_transfer, update_values={"amount_minor": 20_000}),
    LoanCostComponent: TenantCase(make_loan_cost_component, update_values={"name": "Updated cost"}),
    LoanOverpayment: TenantCase(make_loan_overpayment, update_values={"amount_minor": 20_000}),
    LoanBalanceCheckpoint: TenantCase(
        make_loan_balance_checkpoint,
        update_values={"remaining_principal_minor": 90_000},
    ),
    LoanScenario: TenantCase(make_loan_scenario, update_values={"name": "Updated scenario"}),
    LoanPayment: TenantCase(make_loan_payment, update_values={"note": "Updated payment"}),
    InstallmentPlan: TenantCase(make_installment_plan, update_values={"remaining_count": 9}),
    FireScenario: TenantCase(make_fire_scenario, update_values={"income_minor": 600_000}),
    FireEvent: TenantCase(make_fire_event, update_values={"label": "Updated event"}),
    FireLoanSetting: TenantCase(make_fire_loan_setting, update_values={"included": True}),
}
