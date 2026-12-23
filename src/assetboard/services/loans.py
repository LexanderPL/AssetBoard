"""Loan configuration use cases (F7.1).

Reads are open to viewers; writes need ``editor`` or ``owner`` and re-check the role inside the
write transaction. Every write locks the workspace row first, reads the base currency from the
workspace row (never the possibly stale Context) and records an audit event. The schedule engine
is F7.2: only ``first_installment`` is used here to validate a target-total overpayment.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date
from typing import Literal
from uuid import UUID

from sqlalchemy.orm import Session, sessionmaker

from assetboard.db.engine import run_immediate
from assetboard.db.models.loans import (
    Loan,
    LoanBalanceCheckpoint,
    LoanCostComponent,
    LoanOverpayment,
    LoanPayment,
    LoanRateChange,
    LoanTransfer,
    ReferenceRate,
    ReferenceRateValue,
)
from assetboard.db.repositories import (
    AuditEventRepository,
    CurrentWorkspaceRepository,
    LoanBalanceCheckpointRepository,
    LoanCostComponentRepository,
    LoanOverpaymentRepository,
    LoanPaymentRepository,
    LoanRateChangeRepository,
    LoanRepository,
    LoanTransferRepository,
    NotFound,
    ReferenceRateRepository,
    ReferenceRateValueRepository,
)
from assetboard.db.repositories.base import WorkspaceScope
from assetboard.domain.loans import (
    MAX_LOAN_RATE_BP,
    Actual365PaymentMode,
    CostBasis,
    DayCount,
    DrawdownMode,
    LoanKind,
    LoanScheduleSummary,
    LoanValidationError,
    OverpaymentMode,
    OverpaymentStrategy,
    RateMode,
    RatePeriod,
    RateSegment,
    ScheduleError,
    clean_loan_name,
    clean_note,
    first_installment,
    latest_value_on_or_before,
    payment_date_matches_day,
    payment_delayed_after_transfer,
    requires_high_rate_confirmation,
    summarize_schedule,
    valid_date,
    validate_actual_365_payment_mode,
    validate_cost_dates,
    validate_cost_rate_bp,
    validate_day_count,
    validate_margin_bp,
    validate_payment_day,
    validate_rate_bp,
    validate_term_months,
)
from assetboard.domain.loans import (
    build_rate_timeline as build_rate_timeline_domain,
)
from assetboard.domain.money import Money
from assetboard.domain.percent_or_fixed import PercentOrFixed
from assetboard.domain.text import text_key
from assetboard.services.context import Context, Role, require_role, require_role_now

EntryPath = Literal["original", "current"]


class LoanError(Exception):
    def __init__(self, field: str, code: str) -> None:
        super().__init__(code)
        self.field = field
        self.code = code


@dataclass(frozen=True, slots=True)
class LoanRateChangeView:
    id: UUID
    effective_from: date
    mode: RateMode
    rate_bp: int | None
    reference_rate_id: UUID | None
    reference_rate_name: str | None
    margin_bp: int | None
    reference_rate_values: tuple[ReferenceRateValueView, ...]
    effective_rate_bp: int | None


@dataclass(frozen=True, slots=True)
class LoanCostComponentView:
    id: UUID
    name: str
    value: PercentOrFixed
    effective_from: date
    effective_to: date | None
    basis: str


@dataclass(frozen=True, slots=True)
class CostComponentInput:
    name: str
    mode: str
    rate_bp: int | None
    fixed: Money | None
    effective_from: date | None
    effective_to: date | None


@dataclass(frozen=True, slots=True)
class LoanOverpaymentView:
    id: UUID
    date: date
    amount: Money
    note: str


@dataclass(frozen=True, slots=True)
class ReconciledOverpayment:
    plan_id: UUID
    date: date
    amount: Money


@dataclass(frozen=True, slots=True)
class LoanTransferView:
    id: UUID
    date: date
    amount: Money
    note: str
    future: bool


@dataclass(frozen=True, slots=True)
class LoanCheckpointView:
    id: UUID
    as_of: date
    remaining_principal: Money
    note: str


@dataclass(frozen=True, slots=True)
class LoanView:
    id: UUID
    name: str
    kind: LoanKind
    currency: str
    entry_path: EntryPath
    principal_original: Money | None
    current_balance: Money | None
    balance_date: date | None
    start_balance: Money | None
    start_date: date | None
    origination_date: date | None
    first_payment_date: date
    term_months: int
    payment_day: int
    rate_mode: RateMode
    day_count: DayCount
    actual_365_payment_mode: Actual365PaymentMode
    drawdown_mode: DrawdownMode
    interest_only_months: int
    transfer_payment_gap: bool
    margin_bp: int | None
    reference_rate_id: UUID | None
    reference_rate_name: str | None
    reference_rate_values: tuple[ReferenceRateValueView, ...]
    property_item_id: UUID | None
    auto_record_payments: bool
    current_rate_bp: int | None
    initial_rate_bp: int | None
    current_rate_mode: RateMode
    current_rate_reference_name: str | None
    current_rate_margin_bp: int | None
    installment_override: Money | None
    overpayment_mode: OverpaymentMode
    overpayment_amount: Money | None
    overpayment_strategy: OverpaymentStrategy
    archived: bool
    rate_changes: tuple[LoanRateChangeView, ...]
    cost_components: tuple[LoanCostComponentView, ...]
    overpayments: tuple[LoanOverpaymentView, ...]
    transfers: tuple[LoanTransferView, ...]
    checkpoints: tuple[LoanCheckpointView, ...]
    first_installment: Money | None
    reconciled_overpayments: tuple[ReconciledOverpayment, ...] = ()

    def can_reconcile_on(self, day: date) -> bool:
        """A current-balance loan's opening balance can include older payments."""
        if self.origination_date is None:
            return True
        opening = self.origination_date
        if self.drawdown_mode is DrawdownMode.TRANCHES:
            first_draw = min((transfer.date for transfer in self.transfers), default=None)
            return first_draw is not None and day > first_draw
        return day > opening


@dataclass(frozen=True, slots=True)
class LoanListFigures:
    """The per-loan totals the list shows; every value comes from the schedule engine."""

    currency: str
    remaining_principal: Money | None
    drawn_principal: Money | None
    undrawn_principal: Money | None
    monthly_installment: Money | None
    percent_repaid_bp: int | None
    next_payment_date: date | None
    payoff_date: date | None
    due_next_30_days: Money
    current_rate_bp: int | None
    paid_off: bool
    schedule_error: str | None


LoanStatus = Literal["active", "paid_off", "not_drawn", "archived"]


@dataclass(frozen=True, slots=True)
class LoanListRow:
    loan: LoanView
    figures: LoanListFigures
    status: LoanStatus


@dataclass(frozen=True, slots=True)
class LoanPortfolioSummary:
    currency: str
    total_remaining: Money
    total_monthly: Money
    due_next_30_days: Money
    weighted_average_rate_bp: int | None
    unavailable_count: int


@dataclass(frozen=True, slots=True)
class LoanPage:
    active: tuple[LoanListRow, ...]
    archived: tuple[LoanListRow, ...]
    summary: LoanPortfolioSummary


@dataclass(frozen=True, slots=True)
class ReferenceRateValueView:
    id: UUID
    effective_from: date
    value_bp: int
    editable: bool


@dataclass(frozen=True, slots=True)
class ReferenceRateLoanRef:
    id: UUID
    name: str
    archived: bool


@dataclass(frozen=True, slots=True)
class ReferenceRateView:
    id: UUID
    name: str
    notes: str
    values: tuple[ReferenceRateValueView, ...]
    current_value_bp: int | None
    used_by: tuple[ReferenceRateLoanRef, ...] = ()
    sparkline: tuple[tuple[int, int], ...] = ()


@dataclass(frozen=True, slots=True)
class ReferenceRatesPage:
    rates: tuple[ReferenceRateView, ...]


def _write[T](factory: sessionmaker[Session], operation: Callable[[Session], T]) -> T:
    return run_immediate(factory, operation)


def _money(minor: int | None, currency: str) -> Money | None:
    return None if minor is None else Money(minor, currency)


def _require_money(value: Money | None, currency: str, field: str) -> int | None:
    if value is None:
        return None
    if value.currency != currency:
        raise LoanError(field, "invalid_currency")
    return value.amount_minor


def _audit(
    session: Session,
    ctx: Context,
    action: str,
    entity_type: str,
    entity_id: UUID,
    data: dict[str, str | int | bool],
) -> None:
    AuditEventRepository(session, ctx).record(
        actor_user_id=ctx.user.id,
        action=action,
        entity_type=entity_type,
        entity_id=str(entity_id),
        ts=ctx.clock.now(),
        data=data,
    )


def _locked_workspace_currency(session: Session, ctx: Context) -> str:
    repository = CurrentWorkspaceRepository(session, ctx)
    repository.lock(exclusive=True)
    return repository.get().base_currency


def _refresh_loan_occurrences(session: Session, ctx: Context, loan_id: UUID) -> None:
    from assetboard.services.loan_scheduled import refresh_loan_occurrences

    refresh_loan_occurrences(session, ctx, loan_id)


@dataclass(frozen=True, slots=True)
class _ReferenceData:
    rates: Mapping[UUID, ReferenceRate]
    values: Mapping[UUID, list[ReferenceRateValue]]


def _load_reference_data(
    session: Session,
    ctx: WorkspaceScope,
    loan: Loan,
    changes: Sequence[LoanRateChange],
) -> _ReferenceData:
    ids = {change.reference_rate_id for change in changes if change.reference_rate_id is not None}
    if loan.reference_rate_id is not None:
        ids.add(loan.reference_rate_id)
    rates: dict[UUID, ReferenceRate] = {}
    values: dict[UUID, list[ReferenceRateValue]] = {}
    rate_repository = ReferenceRateRepository(session, ctx)
    value_repository = ReferenceRateValueRepository(session, ctx)
    for rate_id in ids:
        rate = rate_repository.get(rate_id)
        if rate is not None:
            rates[rate_id] = rate
            values[rate_id] = value_repository.for_rate(rate_id)
    return _ReferenceData(rates=rates, values=values)


def _reference_usage(session: Session, ctx: Context) -> dict[UUID, list[Loan]]:
    """Loans that use each reference rate, through their initial rate or a later segment."""
    usage: dict[UUID, list[Loan]] = {}
    changes = LoanRateChangeRepository(session, ctx)
    for loan in LoanRepository(session, ctx).ordered():
        ids: set[UUID] = set()
        if loan.reference_rate_id is not None:
            ids.add(loan.reference_rate_id)
        ids.update(
            change.reference_rate_id
            for change in changes.for_loan(loan.id)
            if change.reference_rate_id is not None
        )
        for rate_id in ids:
            usage.setdefault(rate_id, []).append(loan)
    return usage


def _refresh_reference_loans(session: Session, ctx: Context, rate_id: UUID) -> None:
    for loan in _reference_usage(session, ctx).get(rate_id, []):
        _refresh_loan_occurrences(session, ctx, loan.id)


def _loan_start(loan: Loan, checkpoints: list[LoanBalanceCheckpoint]) -> date:
    if loan.origination_date is not None:
        return loan.origination_date
    if checkpoints:
        return min(checkpoint.as_of for checkpoint in checkpoints)
    raise LoanError("origination_date", "invalid_date")


def _entry_path(loan: Loan) -> EntryPath:
    return "original" if loan.origination_date is not None else "current"


def _reference_rate_at(values: list[ReferenceRateValue], day: date) -> int | None:
    return latest_value_on_or_before(
        [(value.effective_from, value.value_bp) for value in values], day
    )


def _segments_from_changes(
    rate_mode: RateMode,
    reference_rate_id: UUID | None,
    margin_bp: int | None,
    initial_values: Sequence[ReferenceRateValueView],
    changes: Sequence[LoanRateChangeView],
    start: date,
) -> list[RateSegment]:
    """Turn the loan's initial rate and segment starts into the domain's rate segments."""
    segments: list[RateSegment] = []
    first_change = min((change.effective_from for change in changes), default=None)
    if (
        rate_mode is RateMode.VARIABLE
        and reference_rate_id is not None
        and margin_bp is not None
        and (first_change is None or first_change > start)
    ):
        segments.append(
            RateSegment(
                effective_from=start,
                mode=RateMode.VARIABLE,
                margin_bp=margin_bp,
                reference_values=tuple(
                    (value.effective_from, value.value_bp) for value in initial_values
                ),
            )
        )
    for change in changes:
        if change.mode is RateMode.FIXED:
            segments.append(
                RateSegment(
                    effective_from=change.effective_from,
                    mode=RateMode.FIXED,
                    rate_bp=change.rate_bp,
                )
            )
        else:
            segments.append(
                RateSegment(
                    effective_from=change.effective_from,
                    mode=RateMode.VARIABLE,
                    margin_bp=change.margin_bp,
                    reference_values=tuple(
                        (value.effective_from, value.value_bp)
                        for value in change.reference_rate_values
                    ),
                )
            )
    return segments


def _view_segments(view: LoanView) -> list[RateSegment]:
    if view.kind is LoanKind.INSTALLMENT_PLAN:
        return []
    start = view.start_date
    if start is None:
        raise LoanError("origination_date", "invalid_date")
    return _segments_from_changes(
        view.rate_mode,
        view.reference_rate_id,
        view.margin_bp,
        view.reference_rate_values,
        view.rate_changes,
        start,
    )


def rate_timeline(view: LoanView) -> list[RatePeriod]:
    """The flat rate timeline of a loan view: initial rate plus every rate segment start."""
    if view.kind is LoanKind.INSTALLMENT_PLAN:
        return []
    start = view.start_date
    if start is None:
        raise LoanError("origination_date", "invalid_date")
    return build_rate_timeline_domain(_view_segments(view), start)


def _current_rate_source(view: LoanView, today: date) -> tuple[RateMode, str | None, int | None]:
    current: RateSegment | None = None
    for segment in sorted(_view_segments(view), key=lambda row: row.effective_from):
        if segment.effective_from <= today:
            current = segment
    if current is None or current.mode is RateMode.FIXED:
        return current.mode if current is not None else view.rate_mode, None, None
    for change in view.rate_changes:
        if change.effective_from == current.effective_from and change.mode is RateMode.VARIABLE:
            return RateMode.VARIABLE, change.reference_rate_name, change.margin_bp
    return RateMode.VARIABLE, view.reference_rate_name, view.margin_bp


def _rate_on_or_none(timeline: Sequence[RatePeriod], day: date) -> int | None:
    chosen: int | None = None
    for period in timeline:
        if period.effective_from <= day:
            chosen = period.annual_rate_bp
    return chosen


def _validate_rate_timeline(
    session: Session,
    ctx: Context,
    loan: Loan,
    *,
    first_payment_date: date | None = None,
) -> None:
    today = ctx.clock.today(ctx.workspace.timezone)
    view = _load_loan_view(session, ctx, loan, today)
    timeline = rate_timeline(view)
    first = first_payment_date or loan.first_payment_date
    if not timeline or timeline[0].effective_from > first:
        raise LoanError("rate_bp", "rate_change_missing")


def _base_principal(loan: Loan, checkpoints: list[LoanBalanceCheckpoint]) -> Money | None:
    if loan.origination_date is not None:
        return _money(loan.principal_original_minor, loan.currency)
    if checkpoints:
        latest = max(checkpoints, key=lambda row: (row.as_of, row.id))
        return Money(latest.remaining_principal_minor, loan.currency)
    return None


def _target_installment(
    loan: Loan,
    timeline: Sequence[RatePeriod],
    checkpoints: list[LoanBalanceCheckpoint],
) -> Money | None:
    if loan.installment_override_minor is not None:
        return Money(loan.installment_override_minor, loan.currency)
    principal = _base_principal(loan, checkpoints)
    rate = _rate_on_or_none(timeline, loan.first_payment_date)
    if principal is None or rate is None:
        return None
    start = loan.origination_date or max(checkpoint.as_of for checkpoint in checkpoints)
    actual_days = (
        (loan.first_payment_date - start).days
        if loan.day_count == DayCount.ACTUAL_365.value
        and loan.actual_365_payment_mode != Actual365PaymentMode.LEGACY.value
        and loan.drawdown_mode == DrawdownMode.FULL_AT_ORIGINATION.value
        and loan.interest_only_months == 0
        and start < loan.first_payment_date
        else None
    )
    return first_installment(
        principal,
        rate,
        loan.term_months,
        LoanKind(loan.kind),
        actual_days=actual_days,
        actual_365_payment_mode=Actual365PaymentMode(loan.actual_365_payment_mode),
    )


def _validate_target(
    target: Money, installment: Money | None, field: str = "overpayment_amount"
) -> None:
    if installment is None:
        raise LoanError(field, "missing_rate")
    if target.amount_minor < installment.amount_minor:
        raise LoanError(field, "target_below_installment")


def _validate_target_terms(
    *,
    target_minor: int | None,
    entry_path: str,
    principal_minor: int | None,
    current_balance_minor: int | None,
    override_minor: int | None,
    term_months: int,
    kind: LoanKind,
    currency: str,
    rate_bp: int | None,
    actual_days: int | None = None,
    actual_365_payment_mode: Actual365PaymentMode = Actual365PaymentMode.FIXED,
) -> None:
    """Reject a target total below the proposed first installment before the row is flushed.

    The ``ck_loans_target_not_below_override`` check fires on the same UPDATE/INSERT as the new
    override, so this check must run first; otherwise a user edit would surface as a 500.
    """
    if target_minor is None:
        return
    if override_minor is not None:
        installment = Money(override_minor, currency)
    else:
        base_minor = principal_minor if entry_path == "original" else current_balance_minor
        if base_minor is None:
            raise LoanError("overpayment_amount", "missing_rate")
        if rate_bp is None:
            raise LoanError("overpayment_amount", "missing_rate")
        installment = first_installment(
            Money(base_minor, currency),
            rate_bp,
            term_months,
            kind,
            actual_days=actual_days,
            actual_365_payment_mode=actual_365_payment_mode,
        )
    _validate_target(Money(target_minor, currency), installment)


def _validate_high_rate(rate_bp: int, confirmed: bool) -> None:
    if requires_high_rate_confirmation(rate_bp) and not confirmed:
        raise LoanError("rate_bp", "high_rate_confirmation_required")


def _validate_current_target(session: Session, ctx: Context, loan: Loan) -> None:
    """A rate change must not make a target-total overpayment below the first installment."""
    if (
        loan.overpayment_mode != OverpaymentMode.TARGET_TOTAL.value
        or loan.overpayment_amount_minor is None
    ):
        return
    today = ctx.clock.today(ctx.workspace.timezone)
    view = _load_loan_view(session, ctx, loan, today)
    timeline = rate_timeline(view)
    checkpoints = LoanBalanceCheckpointRepository(session, ctx).for_loan(loan.id)
    installment: Money | None = None
    try:
        from assetboard.services import loan_schedule

        inputs = loan_schedule.schedule_inputs_from_view(view, today)
        schedule = loan_schedule.build_inputs_schedule(inputs)
        installment = summarize_schedule(schedule, today).next_installment
    except (ScheduleError, LoanValidationError):
        installment = _target_installment(loan, timeline, checkpoints)
    _validate_target(
        Money(loan.overpayment_amount_minor, loan.currency),
        installment,
    )


def _validate_reference_targets(session: Session, ctx: Context, rate_id: UUID) -> None:
    """Re-check every loan that uses a changed reference-rate series."""
    for loan in _reference_usage(session, ctx).get(rate_id, []):
        _validate_rate_timeline(session, ctx, loan)
        _validate_current_target(session, ctx, loan)


def _value_views(
    values: Sequence[ReferenceRateValue], today: date
) -> tuple[ReferenceRateValueView, ...]:
    return tuple(
        ReferenceRateValueView(
            id=row.id,
            effective_from=row.effective_from,
            value_bp=row.value_bp,
            editable=row.effective_from > today,
        )
        for row in values
    )


def _change_views(
    loan: Loan,
    changes: Sequence[LoanRateChange],
    reference_data: _ReferenceData,
    today: date,
) -> tuple[LoanRateChangeView, ...]:
    views: list[LoanRateChangeView] = []
    for row in changes:
        mode = RateMode(row.mode)
        rate_name = None
        values: tuple[ReferenceRateValueView, ...] = ()
        effective_rate = row.rate_bp
        if row.reference_rate_id is not None:
            reference = reference_data.rates.get(row.reference_rate_id)
            rate_name = reference.name if reference is not None else None
            raw_values = reference_data.values.get(row.reference_rate_id, [])
            values = _value_views(raw_values, today)
            if row.margin_bp is not None:
                reference_value = _reference_rate_at(raw_values, row.effective_from)
                effective_rate = (
                    reference_value + row.margin_bp if reference_value is not None else None
                )
        views.append(
            LoanRateChangeView(
                id=row.id,
                effective_from=row.effective_from,
                mode=mode,
                rate_bp=row.rate_bp,
                reference_rate_id=row.reference_rate_id,
                reference_rate_name=rate_name,
                margin_bp=row.margin_bp,
                reference_rate_values=values,
                effective_rate_bp=effective_rate,
            )
        )
    return tuple(views)


def _view(
    loan: Loan,
    changes: list[LoanRateChange],
    costs: list[LoanCostComponent],
    overpayments: list[LoanOverpayment],
    checkpoints: list[LoanBalanceCheckpoint],
    transfers: list[LoanTransfer],
    reference_data: _ReferenceData,
    today: date,
    *,
    tolerant_rates: bool = False,
    reconciled_overpayments: Sequence[LoanPayment] = (),
) -> LoanView:
    """One loan view.

    ``tolerant_rates`` is for callers that must list a loan whose schedule is broken (the FIRE
    planner's live-loan resolver): a missing loan start leaves an empty rate timeline and the
    top-level rate fields instead of raising. The loan pages keep the strict default, where a
    missing anchor on a schedule loan is a real data error.
    """
    entry = _entry_path(loan)
    latest_checkpoint = None
    earliest_checkpoint = None
    if checkpoints:
        latest_checkpoint = max(checkpoints, key=lambda row: (row.as_of, row.id))
        earliest_checkpoint = min(checkpoints, key=lambda row: (row.as_of, row.id))
    initial_reference = (
        reference_data.rates.get(loan.reference_rate_id)
        if loan.reference_rate_id is not None
        else None
    )
    initial_values = (
        reference_data.values.get(loan.reference_rate_id, [])
        if loan.reference_rate_id is not None
        else []
    )
    change_views = _change_views(loan, changes, reference_data, today)
    view = LoanView(
        id=loan.id,
        name=loan.name,
        kind=LoanKind(loan.kind),
        currency=loan.currency,
        entry_path=entry,
        principal_original=_money(loan.principal_original_minor, loan.currency),
        current_balance=(
            Money(latest_checkpoint.remaining_principal_minor, loan.currency)
            if latest_checkpoint is not None
            else None
        ),
        balance_date=latest_checkpoint.as_of if latest_checkpoint is not None else None,
        start_balance=(
            _money(loan.principal_original_minor, loan.currency)
            if loan.origination_date is not None
            else (
                Money(earliest_checkpoint.remaining_principal_minor, loan.currency)
                if earliest_checkpoint is not None
                else None
            )
        ),
        start_date=loan.origination_date
        or (earliest_checkpoint.as_of if earliest_checkpoint is not None else None),
        origination_date=loan.origination_date,
        first_payment_date=loan.first_payment_date,
        term_months=loan.term_months,
        payment_day=loan.payment_day,
        rate_mode=RateMode(loan.rate_mode),
        day_count=DayCount(loan.day_count),
        actual_365_payment_mode=Actual365PaymentMode(loan.actual_365_payment_mode),
        drawdown_mode=DrawdownMode(loan.drawdown_mode),
        interest_only_months=loan.interest_only_months,
        transfer_payment_gap=(
            loan.drawdown_mode == DrawdownMode.TRANCHES.value
            and bool(transfers)
            and payment_delayed_after_transfer(
                min(row.date for row in transfers),
                loan.first_payment_date,
                loan.payment_day,
            )
        ),
        margin_bp=loan.margin_bp,
        reference_rate_id=loan.reference_rate_id,
        reference_rate_name=initial_reference.name if initial_reference is not None else None,
        property_item_id=loan.property_item_id,
        auto_record_payments=loan.auto_record_payments,
        reference_rate_values=_value_views(initial_values, today),
        current_rate_bp=None,
        initial_rate_bp=None,
        current_rate_mode=RateMode(loan.rate_mode),
        current_rate_reference_name=initial_reference.name
        if initial_reference is not None
        else None,
        current_rate_margin_bp=loan.margin_bp,
        installment_override=_money(loan.installment_override_minor, loan.currency),
        overpayment_mode=OverpaymentMode(loan.overpayment_mode),
        overpayment_amount=_money(loan.overpayment_amount_minor, loan.currency),
        overpayment_strategy=OverpaymentStrategy(loan.overpayment_strategy),
        archived=loan.archived_at is not None,
        rate_changes=change_views,
        cost_components=tuple(
            LoanCostComponentView(
                id=row.id,
                name=row.name,
                value=(
                    PercentOrFixed.percent(row.rate_bp)
                    if row.mode == "percent" and row.rate_bp is not None
                    else PercentOrFixed.fixed_amount(Money(row.fixed_minor or 0, loan.currency))
                ),
                effective_from=row.effective_from,
                effective_to=row.effective_to,
                basis=row.basis,
            )
            for row in costs
        ),
        reconciled_overpayments=tuple(
            ReconciledOverpayment(
                row.planned_overpayment_id, row.date, Money(row.total_minor, loan.currency)
            )
            for row in reconciled_overpayments
            if row.planned_overpayment_id is not None
        ),
        overpayments=tuple(
            LoanOverpaymentView(
                id=row.id,
                date=row.date,
                amount=Money(row.amount_minor, loan.currency),
                note=row.note,
            )
            for row in overpayments
        ),
        transfers=tuple(
            LoanTransferView(
                id=row.id,
                date=row.date,
                amount=Money(row.amount_minor, loan.currency),
                note=row.note,
                future=row.date > today,
            )
            for row in transfers
        ),
        checkpoints=tuple(
            LoanCheckpointView(
                id=row.id,
                as_of=row.as_of,
                remaining_principal=Money(row.remaining_principal_minor, loan.currency),
                note=row.note,
            )
            for row in checkpoints
        ),
        first_installment=None,
    )
    try:
        timeline = rate_timeline(view)
    except LoanValidationError:
        timeline = []
    except LoanError:
        if not tolerant_rates:
            raise
        timeline = []
    initial_on = view.start_date
    try:
        current_mode, current_name, current_margin = _current_rate_source(view, today)
    except LoanError:
        if not tolerant_rates:
            raise
        current_mode = RateMode(loan.rate_mode)
        current_name = initial_reference.name if initial_reference is not None else None
        current_margin = loan.margin_bp
    return replace(
        view,
        current_rate_bp=_rate_on_or_none(timeline, today),
        initial_rate_bp=_rate_on_or_none(timeline, initial_on) if initial_on else None,
        current_rate_mode=current_mode,
        current_rate_reference_name=current_name,
        current_rate_margin_bp=current_margin,
        first_installment=(
            None
            if loan.interest_only_months > 0 or loan.drawdown_mode == DrawdownMode.TRANCHES.value
            else _target_installment(loan, timeline, checkpoints)
        ),
    )


def _load_loan_view(session: Session, ctx: WorkspaceScope, loan: Loan, today: date) -> LoanView:
    changes = LoanRateChangeRepository(session, ctx).for_loan(loan.id)
    costs = LoanCostComponentRepository(session, ctx).for_loan(loan.id)
    overpayments = LoanOverpaymentRepository(session, ctx).for_loan(loan.id)
    checkpoints = LoanBalanceCheckpointRepository(session, ctx).for_loan(loan.id)
    transfers = LoanTransferRepository(session, ctx).for_loan(loan.id)
    reference_data = _load_reference_data(session, ctx, loan, changes)
    reconciled = (
        LoanPaymentRepository(session, ctx).reconciled_for_loans([loan.id]) if overpayments else []
    )
    return _view(
        loan,
        changes,
        costs,
        overpayments,
        checkpoints,
        transfers,
        reference_data,
        today,
        reconciled_overpayments=reconciled,
    )


def status_from_summary(view: LoanView, summary: LoanScheduleSummary | None) -> LoanStatus:
    """The display status for a loan from its schedule summary (detail and list agree)."""
    if view.archived:
        return "archived"
    remaining = summary.remaining_principal.amount_minor if summary is not None else 0
    undrawn = summary.undrawn_principal.amount_minor if summary is not None else 0
    if view.drawdown_mode is DrawdownMode.TRANCHES and not view.transfers and remaining == 0:
        return "not_drawn"
    if summary is not None and remaining == 0 and undrawn == 0:
        return "paid_off"
    return "active"


def _loan_status(view: LoanView, figures: LoanListFigures) -> LoanStatus:
    if view.archived:
        return "archived"
    remaining = figures.remaining_principal
    undrawn = figures.undrawn_principal
    if (
        view.drawdown_mode is DrawdownMode.TRANCHES
        and not view.transfers
        and (remaining is None or remaining.amount_minor == 0)
    ):
        return "not_drawn"
    if figures.paid_off and (undrawn is None or undrawn.amount_minor == 0):
        return "paid_off"
    return "active"


def _portfolio_summary(rows: tuple[LoanListRow, ...], currency: str) -> LoanPortfolioSummary:
    """Totals over the non-archived loans, skipping a loan whose schedule cannot be built."""
    total_remaining = Money(0, currency)
    total_monthly = Money(0, currency)
    due_next_30_days = Money(0, currency)
    rated_balance = 0
    weighted_rate = 0
    unavailable = 0
    for row in rows:
        figures = row.figures
        if figures.schedule_error is not None:
            unavailable += 1
            continue
        if figures.remaining_principal is not None:
            total_remaining += figures.remaining_principal
        if figures.monthly_installment is not None:
            total_monthly += figures.monthly_installment
        due_next_30_days += figures.due_next_30_days
        if (
            figures.remaining_principal is not None
            and figures.remaining_principal.amount_minor > 0
            and figures.current_rate_bp is not None
        ):
            balance = figures.remaining_principal.amount_minor
            rated_balance += balance
            weighted_rate += balance * figures.current_rate_bp
    average = (
        (2 * weighted_rate + rated_balance) // (2 * rated_balance) if rated_balance > 0 else None
    )
    return LoanPortfolioSummary(
        currency=currency,
        total_remaining=total_remaining,
        total_monthly=total_monthly,
        due_next_30_days=due_next_30_days,
        weighted_average_rate_bp=average,
        unavailable_count=unavailable,
    )


def list_loans(
    factory: sessionmaker[Session], ctx: Context, *, include_archived: bool = True
) -> LoanPage:
    """The loan list, or only its active rows when a caller does not need archived loans.

    Views load in one bounded workspace-scoped pass (no per-loan N+1); schedule figures are
    then computed outside the session. Missing rate anchors stay strict, matching
    ``load_loan_view_in_session``.
    """
    require_role(ctx, Role.VIEWER)
    today = ctx.clock.today(ctx.workspace.timezone)
    with factory() as session:
        views = load_loan_views_in_session(
            session,
            ctx,
            today=today,
            include_archived=include_archived,
            tolerant_rates=False,
        )
    # Import here: loan_schedule imports this module for LoanView and the schedule helpers.
    from assetboard.services import loan_schedule as schedule_service

    def listed(view: LoanView) -> LoanListRow:
        figures = schedule_service.list_figures(view, today)
        return LoanListRow(loan=view, figures=figures, status=_loan_status(view, figures))

    active = tuple(listed(view) for view in views if not view.archived)
    archived = tuple(listed(view) for view in views if view.archived)
    return LoanPage(
        active=active,
        archived=archived,
        summary=_portfolio_summary(active, ctx.workspace.base_currency),
    )


def get_loan(factory: sessionmaker[Session], ctx: Context, loan_id: UUID) -> LoanView:
    require_role(ctx, Role.VIEWER)
    today = ctx.clock.today(ctx.workspace.timezone)
    with factory() as session:
        return load_loan_view_in_session(session, ctx, loan_id, today)


def load_loan_view_in_session(
    session: Session, ctx: WorkspaceScope, loan_id: UUID, today: date
) -> LoanView:
    """One loan view inside the caller's transaction; archived loans remain readable."""
    loan = LoanRepository(session, ctx).get_or_raise(loan_id)
    return _load_loan_view(session, ctx, loan, today)


def load_loan_views_in_session(
    session: Session,
    ctx: WorkspaceScope,
    *,
    today: date,
    include_archived: bool = True,
    loan_ids: Collection[UUID] | None = None,
    tolerant_rates: bool = True,
) -> list[LoanView]:
    """Every schedule loan's view in a bounded number of queries (no per-loan N+1).

    Rates, cost components, overpayments, checkpoints and reference-rate values are loaded once
    and grouped by loan (or reference rate). Installment plans are not schedule loans and are
    omitted, matching ``list_loans``. ``tolerant_rates`` defaults to True for the FIRE resolver,
    whose live-loan rows tolerate a missing start so the caller can report a schedule error;
    the loan list passes False to keep its strict rate-anchor behavior. Schedule builders raise
    their own error for a loan whose schedule cannot be built.
    """
    repository = LoanRepository(session, ctx)
    requested = set(loan_ids) if loan_ids is not None else None
    rows = [
        row
        for row in repository.ordered(include_archived=include_archived)
        if row.kind != LoanKind.INSTALLMENT_PLAN.value
        and (requested is None or row.id in requested)
    ]
    if not rows:
        return []
    ids = [row.id for row in rows]
    changes_by_loan: dict[UUID, list[LoanRateChange]] = defaultdict(list)
    for change in LoanRateChangeRepository(session, ctx).for_loans(ids):
        changes_by_loan[change.loan_id].append(change)
    costs_by_loan: dict[UUID, list[LoanCostComponent]] = defaultdict(list)
    for cost in LoanCostComponentRepository(session, ctx).for_loans(ids):
        costs_by_loan[cost.loan_id].append(cost)
    overpayments_by_loan: dict[UUID, list[LoanOverpayment]] = defaultdict(list)
    for overpayment in LoanOverpaymentRepository(session, ctx).for_loans(ids):
        overpayments_by_loan[overpayment.loan_id].append(overpayment)
    reconciled_by_loan: dict[UUID, list[LoanPayment]] = defaultdict(list)
    for payment in LoanPaymentRepository(session, ctx).reconciled_for_loans(
        list(overpayments_by_loan)
    ):
        reconciled_by_loan[payment.loan_id].append(payment)
    checkpoints_by_loan: dict[UUID, list[LoanBalanceCheckpoint]] = defaultdict(list)
    for checkpoint in LoanBalanceCheckpointRepository(session, ctx).for_loans(ids):
        checkpoints_by_loan[checkpoint.loan_id].append(checkpoint)
    transfers_by_loan: dict[UUID, list[LoanTransfer]] = defaultdict(list)
    for transfer in LoanTransferRepository(session, ctx).for_loans(ids):
        transfers_by_loan[transfer.loan_id].append(transfer)

    reference_ids: set[UUID] = set()
    for row in rows:
        if row.reference_rate_id is not None:
            reference_ids.add(row.reference_rate_id)
        reference_ids.update(
            change.reference_rate_id
            for change in changes_by_loan.get(row.id, ())
            if change.reference_rate_id is not None
        )
    rate_rows = ReferenceRateRepository(session, ctx).by_ids(reference_ids)
    rates = {row.id: row for row in rate_rows}
    values_by_rate: dict[UUID, list[ReferenceRateValue]] = defaultdict(list)
    for value in ReferenceRateValueRepository(session, ctx).for_rates(list(rates)):
        values_by_rate[value.reference_rate_id].append(value)
    reference_data = _ReferenceData(rates=rates, values=values_by_rate)

    return [
        _view(
            row,
            changes_by_loan.get(row.id, []),
            costs_by_loan.get(row.id, []),
            overpayments_by_loan.get(row.id, []),
            checkpoints_by_loan.get(row.id, []),
            transfers_by_loan.get(row.id, []),
            reference_data,
            today,
            tolerant_rates=tolerant_rates,
            reconciled_overpayments=reconciled_by_loan.get(row.id, ()),
        )
        for row in rows
    ]


def _validated_terms(
    *,
    entry_path: EntryPath,
    name: str,
    kind: str,
    principal_original: Money | None,
    current_balance: Money | None,
    balance_date: date | None,
    origination_date: date | None,
    first_payment_date: date,
    term_months: int,
    payment_day: int,
    installment_override: Money | None,
    currency: str,
) -> tuple[
    str,
    LoanKind,
    int | None,
    int | None,
    date | None,
    date,
    int,
    int,
    int | None,
]:
    clean_name = clean_loan_name(name)
    try:
        wanted_kind = LoanKind(kind)
    except ValueError:
        raise LoanError("kind", "invalid_kind") from None
    validate_term_months(term_months)
    validate_payment_day(payment_day)
    valid_date(first_payment_date, "first_payment_date")
    if not payment_date_matches_day(first_payment_date, payment_day):
        raise LoanError("first_payment_date", "invalid_first_payment")
    principal_minor = _require_money(principal_original, currency, "principal_original")
    if principal_minor is not None and principal_minor <= 0:
        raise LoanError("principal_original", "invalid_principal")
    override_minor = _require_money(installment_override, currency, "installment_override")
    if override_minor is not None and override_minor <= 0:
        raise LoanError("installment_override", "invalid_override")
    if wanted_kind is LoanKind.EQUAL_PRINCIPAL and override_minor is not None:
        raise LoanError("installment_override", "override_annuity_only")

    if entry_path == "original":
        if origination_date is None:
            raise LoanError("origination_date", "invalid_date")
        valid_date(origination_date, "origination_date")
        if first_payment_date <= origination_date:
            raise LoanError("first_payment_date", "invalid_first_payment")
        if principal_minor is None:
            raise LoanError("principal_original", "invalid_principal")
        if current_balance is not None or balance_date is not None:
            raise LoanError("current_balance", "invalid_balance")
    else:
        if origination_date is not None:
            raise LoanError("origination_date", "invalid_date")
        if current_balance is None or balance_date is None:
            raise LoanError("current_balance", "invalid_balance")
        valid_date(balance_date, "balance_date")
        balance_minor = _require_money(current_balance, currency, "current_balance")
        if balance_minor is None or balance_minor <= 0:
            raise LoanError("current_balance", "invalid_balance")
        if first_payment_date <= balance_date:
            raise LoanError("first_payment_date", "invalid_first_payment")
        if principal_minor is not None and principal_minor < balance_minor:
            raise LoanError("principal_original", "invalid_principal")
    return (
        clean_name,
        wanted_kind,
        principal_minor,
        None,
        origination_date,
        first_payment_date,
        term_months,
        payment_day,
        override_minor,
    )


def _validated_rate_config(
    *,
    rate_mode: str,
    fixed_rate_bp: int | None,
    reference_rate_id: UUID | None,
    margin_bp: int | None,
    high_rate_confirmed: bool,
    start: date,
    session: Session,
    ctx: Context,
) -> tuple[RateMode, int | None, UUID | None, int | None]:
    try:
        wanted_mode = RateMode(rate_mode)
    except ValueError:
        raise LoanError("rate_mode", "invalid_rate_mode") from None
    if wanted_mode is RateMode.FIXED:
        if fixed_rate_bp is None:
            raise LoanError("rate_bp", "invalid_rate")
        validate_rate_bp(fixed_rate_bp)
        _validate_high_rate(fixed_rate_bp, high_rate_confirmed)
        if reference_rate_id is not None or margin_bp is not None:
            raise LoanError("rate_mode", "invalid_rate_mode")
        return wanted_mode, fixed_rate_bp, None, None
    if reference_rate_id is None or margin_bp is None:
        raise LoanError("reference_rate_id", "invalid_reference_rate")
    validate_margin_bp(margin_bp)
    reference = ReferenceRateRepository(session, ctx).get(reference_rate_id)
    if reference is None:
        raise LoanError("reference_rate_id", "invalid_reference_rate")
    values = ReferenceRateValueRepository(session, ctx).for_rate(reference_rate_id)
    reference_value = _reference_rate_at(values, start)
    if reference_value is None:
        raise LoanError("reference_rate_id", "missing_reference_value")
    total = reference_value + margin_bp
    if total > MAX_LOAN_RATE_BP:
        raise LoanError("margin_bp", "invalid_rate")
    _validate_high_rate(total, high_rate_confirmed)
    return wanted_mode, None, reference_rate_id, margin_bp


def _validated_variable_config(
    *,
    reference_rate_id: UUID | None,
    margin_bp: int | None,
    high_rate_confirmed: bool,
    start: date,
    session: Session,
    ctx: Context,
) -> tuple[UUID, int]:
    if reference_rate_id is None or margin_bp is None:
        raise LoanError("reference_rate_id", "invalid_reference_rate")
    validate_margin_bp(margin_bp)
    reference = ReferenceRateRepository(session, ctx).get(reference_rate_id)
    if reference is None:
        raise LoanError("reference_rate_id", "invalid_reference_rate")
    values = ReferenceRateValueRepository(session, ctx).for_rate(reference_rate_id)
    reference_value = _reference_rate_at(values, start)
    if reference_value is None:
        raise LoanError("reference_rate_id", "missing_reference_value")
    total = reference_value + margin_bp
    if total > MAX_LOAN_RATE_BP:
        raise LoanError("margin_bp", "invalid_rate")
    _validate_high_rate(total, high_rate_confirmed)
    return reference_rate_id, margin_bp


def _validated_overpayment(
    *,
    mode: str,
    amount: Money | None,
    strategy: str,
    currency: str,
) -> tuple[OverpaymentMode, int | None, OverpaymentStrategy]:
    try:
        wanted_mode = OverpaymentMode(mode)
        wanted_strategy = OverpaymentStrategy(strategy)
    except ValueError:
        raise LoanError("overpayment_mode", "invalid_overpayment") from None
    amount_minor = _require_money(amount, currency, "overpayment_amount")
    if wanted_mode is OverpaymentMode.NONE:
        if amount_minor is not None:
            raise LoanError("overpayment_amount", "invalid_overpayment")
    else:
        if amount_minor is None or amount_minor <= 0:
            raise LoanError("overpayment_amount", "invalid_overpayment")
    return wanted_mode, amount_minor, wanted_strategy


def _validated_cost_inputs(
    costs: Sequence[CostComponentInput], *, start: date, currency: str
) -> list[tuple[str, str, int | None, int | None, date, date | None]]:
    """Validate wizard costs before the loan row exists so a bad row cannot leave a loan."""
    validated: list[tuple[str, str, int | None, int | None, date, date | None]] = []
    for cost in costs:
        clean_name = clean_loan_name(cost.name)
        effective_from = cost.effective_from or start
        validate_cost_dates(effective_from, cost.effective_to)
        mode, rate, fixed_minor = _cost_value(
            mode=cost.mode, rate_bp=cost.rate_bp, fixed=cost.fixed, currency=currency
        )
        validated.append((clean_name, mode, rate, fixed_minor, effective_from, cost.effective_to))
    return validated


def preview_first_installment(
    *,
    entry_path: EntryPath,
    principal_original: Money | None,
    current_balance: Money | None,
    term_months: int,
    kind: LoanKind,
    rate_bp: int | None,
    installment_override: Money | None,
    actual_days: int | None = None,
    actual_365_payment_mode: Actual365PaymentMode = Actual365PaymentMode.FIXED,
) -> Money:
    """The first installment the wizard will save; the route never calculates finance itself.

    A current-balance loan is based on the balance entered today. An installment override wins
    over the calculated amount. Missing terms raise the same errors as the save path.
    """
    if entry_path not in ("original", "current"):
        raise LoanError("entry_path", "invalid_entry_path")
    if installment_override is not None:
        return installment_override
    base = principal_original if entry_path == "original" else current_balance
    if base is None:
        field = "principal_original" if entry_path == "original" else "current_balance"
        code = "invalid_principal" if entry_path == "original" else "invalid_balance"
        raise LoanError(field, code)
    if rate_bp is None:
        raise LoanError("rate_bp", "missing_rate")
    return first_installment(
        base,
        rate_bp,
        term_months,
        kind,
        actual_days=actual_days,
        actual_365_payment_mode=actual_365_payment_mode,
    )


def create_loan(
    factory: sessionmaker[Session],
    ctx: Context,
    *,
    entry_path: EntryPath,
    name: str,
    kind: str,
    principal_original: Money | None,
    current_balance: Money | None,
    balance_date: date | None,
    origination_date: date | None,
    first_payment_date: date,
    term_months: int,
    payment_day: int,
    rate_mode: str,
    fixed_rate_bp: int | None,
    reference_rate_id: UUID | None,
    margin_bp: int | None,
    high_rate_confirmed: bool,
    installment_override: Money | None,
    overpayment_mode: str,
    overpayment_amount: Money | None,
    overpayment_strategy: str,
    costs: Sequence[CostComponentInput] = (),
    day_count: str = "monthly",
    actual_365_payment_mode: str = Actual365PaymentMode.FIXED,
    drawdown_mode: str = "full_at_origination",
    interest_only_months: int = 0,
) -> UUID:
    require_role(ctx, Role.EDITOR)
    if entry_path not in ("original", "current"):
        raise LoanError("entry_path", "invalid_entry_path")

    def write(session: Session) -> UUID:
        require_role_now(session, ctx, Role.EDITOR)
        currency = _locked_workspace_currency(session, ctx)
        (
            clean_name,
            wanted_kind,
            principal_minor,
            _,
            wanted_origination,
            first_date,
            term,
            day,
            override_minor,
        ) = _validated_terms(
            entry_path=entry_path,
            name=name,
            kind=kind,
            principal_original=principal_original,
            current_balance=current_balance,
            balance_date=balance_date,
            origination_date=origination_date,
            first_payment_date=first_payment_date,
            term_months=term_months,
            payment_day=payment_day,
            installment_override=installment_override,
            currency=currency,
        )
        start = wanted_origination if wanted_origination is not None else balance_date
        assert start is not None
        wanted_rate_mode, fixed_rate, rate_id, margin = _validated_rate_config(
            rate_mode=rate_mode,
            fixed_rate_bp=fixed_rate_bp,
            reference_rate_id=reference_rate_id,
            margin_bp=margin_bp,
            high_rate_confirmed=high_rate_confirmed,
            start=start,
            session=session,
            ctx=ctx,
        )
        wanted_overpayment, overpayment_minor, wanted_strategy = _validated_overpayment(
            mode=overpayment_mode,
            amount=overpayment_amount,
            strategy=overpayment_strategy,
            currency=currency,
        )
        wanted_day_count = validate_day_count(day_count)
        payment_mode = validate_actual_365_payment_mode(actual_365_payment_mode)
        try:
            wanted_drawdown_mode = DrawdownMode(drawdown_mode)
        except ValueError:
            raise LoanError("drawdown_mode", "invalid_drawdown_mode") from None
        if type(interest_only_months) is not int or not 0 <= interest_only_months < term:
            raise LoanError("interest_only_months", "invalid_interest_only")
        if wanted_drawdown_mode is DrawdownMode.TRANCHES:
            if entry_path != "original" or principal_minor is None:
                raise LoanError("drawdown_mode", "drawdown_requires_original")
            if wanted_kind is LoanKind.INSTALLMENT_PLAN:
                raise LoanError("drawdown_mode", "invalid_drawdown_mode")
        rate_bp: int | None
        if wanted_rate_mode is RateMode.FIXED:
            rate_bp = fixed_rate
        else:
            reference_values = (
                ReferenceRateValueRepository(session, ctx).for_rate(rate_id)
                if rate_id is not None
                else []
            )
            reference_value = _reference_rate_at(reference_values, first_date)
            rate_bp = (
                reference_value + margin
                if reference_value is not None and margin is not None
                else None
            )
        _validate_target_terms(
            target_minor=(
                overpayment_minor if wanted_overpayment is OverpaymentMode.TARGET_TOTAL else None
            ),
            entry_path=entry_path,
            principal_minor=principal_minor,
            current_balance_minor=current_balance.amount_minor if current_balance else None,
            override_minor=override_minor,
            term_months=term,
            kind=wanted_kind,
            currency=currency,
            rate_bp=rate_bp,
            actual_days=(
                (first_date - start).days
                if wanted_day_count is DayCount.ACTUAL_365
                and payment_mode is not Actual365PaymentMode.LEGACY
                and wanted_drawdown_mode is DrawdownMode.FULL_AT_ORIGINATION
                and interest_only_months == 0
                else None
            ),
            actual_365_payment_mode=payment_mode,
        )
        validated_costs = _validated_cost_inputs(costs, start=start, currency=currency)
        loan = LoanRepository(session, ctx).create(
            name=clean_name,
            kind=wanted_kind.value,
            currency=currency,
            principal_original_minor=principal_minor,
            origination_date=wanted_origination,
            first_payment_date=first_date,
            term_months=term,
            payment_day=day,
            rate_mode=wanted_rate_mode.value,
            day_count=wanted_day_count.value,
            actual_365_payment_mode=payment_mode.value,
            drawdown_mode=wanted_drawdown_mode.value,
            interest_only_months=interest_only_months,
            margin_bp=margin,
            reference_rate_id=rate_id,
            installment_override_minor=override_minor,
            overpayment_mode=wanted_overpayment.value,
            overpayment_amount_minor=overpayment_minor,
            overpayment_strategy=wanted_strategy.value,
        )
        if entry_path == "current":
            assert current_balance is not None and balance_date is not None
            LoanBalanceCheckpointRepository(session, ctx).create(
                loan_id=loan.id,
                as_of=balance_date,
                remaining_principal_minor=current_balance.amount_minor,
                note="",
            )
        if wanted_rate_mode is RateMode.FIXED:
            assert fixed_rate is not None
            LoanRateChangeRepository(session, ctx).create(
                loan_id=loan.id,
                effective_from=start,
                rate_bp=fixed_rate,
            )
        _validate_rate_timeline(session, ctx, loan)
        for cost_name, cost_mode, cost_rate, cost_fixed, cost_from, cost_to in validated_costs:
            component = LoanCostComponentRepository(session, ctx).create(
                loan_id=loan.id,
                name=cost_name,
                mode=cost_mode,
                rate_bp=cost_rate,
                fixed_minor=cost_fixed,
                basis=CostBasis.OPENING_BALANCE.value,
                effective_from=cost_from,
                effective_to=cost_to,
            )
            _audit(
                session,
                ctx,
                "loan_cost_component.created",
                "loan",
                loan.id,
                {"component_id": str(component.id), "mode": cost_mode},
            )
        if (
            wanted_day_count is DayCount.ACTUAL_365
            and wanted_kind is LoanKind.ANNUITY
            and payment_mode is Actual365PaymentMode.FIXED
            and override_minor is None
        ):
            _validate_transfer_schedule(
                session, ctx, loan, date_field="first_payment_date", not_before=start
            )
        _audit(
            session,
            ctx,
            "loan.created",
            "loan",
            loan.id,
            {"entry_path": entry_path, "kind": wanted_kind.value, "currency": currency},
        )
        return loan.id

    return _write(factory, write)


def _get_active_loan(session: Session, ctx: Context, loan_id: UUID) -> Loan:
    loan = LoanRepository(session, ctx).get_or_raise(loan_id)
    if loan.archived_at is not None:
        raise LoanError("loan", "archived")
    return loan


def update_loan_terms(
    factory: sessionmaker[Session],
    ctx: Context,
    loan_id: UUID,
    *,
    name: str,
    kind: str,
    principal_original: Money | None,
    current_balance: Money | None,
    balance_date: date | None,
    origination_date: date | None,
    first_payment_date: date,
    term_months: int,
    payment_day: int,
    installment_override: Money | None,
    reference_rate_id: UUID | None = None,
    margin_bp: int | None = None,
    high_rate_confirmed: bool = False,
    day_count: str | None = None,
    actual_365_payment_mode: str | None = None,
    interest_only_months: int | None = None,
) -> None:
    require_role(ctx, Role.EDITOR)

    def write(session: Session) -> None:
        require_role_now(session, ctx, Role.EDITOR)
        currency = _locked_workspace_currency(session, ctx)
        loan = _get_active_loan(session, ctx, loan_id)
        wanted_day_count = validate_day_count(
            day_count if day_count is not None else loan.day_count
        )
        payment_mode = validate_actual_365_payment_mode(
            actual_365_payment_mode
            if actual_365_payment_mode is not None
            else loan.actual_365_payment_mode
        )
        entry = _entry_path(loan)
        checkpoints = LoanBalanceCheckpointRepository(session, ctx).for_loan(loan.id)
        if entry == "current" and balance_date is not None:
            ordered = sorted(checkpoints, key=lambda row: (row.as_of, row.id))
            if len(ordered) > 1 and balance_date >= ordered[1].as_of:
                raise LoanError("balance_date", "checkpoint_order")
        (
            clean_name,
            wanted_kind,
            principal_minor,
            _,
            wanted_origination,
            first_date,
            term,
            day,
            override_minor,
        ) = _validated_terms(
            entry_path=entry,
            name=name,
            kind=kind,
            principal_original=principal_original,
            current_balance=current_balance,
            balance_date=balance_date,
            origination_date=origination_date,
            first_payment_date=first_payment_date,
            term_months=term_months,
            payment_day=payment_day,
            installment_override=installment_override,
            currency=currency,
        )
        start = wanted_origination if wanted_origination is not None else balance_date
        assert start is not None
        if loan.rate_mode == RateMode.VARIABLE.value:
            rate_id, margin = _validated_variable_config(
                reference_rate_id=reference_rate_id,
                margin_bp=margin_bp,
                high_rate_confirmed=high_rate_confirmed,
                start=start,
                session=session,
                ctx=ctx,
            )
        else:
            if reference_rate_id is not None or margin_bp is not None:
                raise LoanError("rate_mode", "invalid_rate_mode")
            rate_id, margin = None, None
        wanted_interest_only = (
            loan.interest_only_months if interest_only_months is None else interest_only_months
        )
        if type(wanted_interest_only) is not int or not 0 <= wanted_interest_only < term:
            raise LoanError("interest_only_months", "invalid_interest_only")
        transfers = LoanTransferRepository(session, ctx).for_loan(loan.id)
        if (
            principal_minor is not None
            and sum(row.amount_minor for row in transfers) > principal_minor
        ):
            raise LoanError("principal_original", "drawdown_exceeds_principal")
        if entry == "current" and (current_balance is None or balance_date is None):
            raise LoanError("current_balance", "invalid_balance")
        today = ctx.clock.today(ctx.workspace.timezone)
        current_view = _load_loan_view(session, ctx, loan, today)
        initial_fixed_rate = None
        rate_changes = current_view.rate_changes
        if start != current_view.start_date and current_view.rate_mode is RateMode.FIXED:
            # The fixed-rate wizard stores the opening rate as a row on the starting date.
            initial_fixed_rate = next(
                (
                    change
                    for change in rate_changes
                    if change.effective_from == current_view.start_date
                    and change.mode is RateMode.FIXED
                ),
                None,
            )
            if initial_fixed_rate is not None:
                rate_changes = tuple(
                    replace(change, effective_from=start)
                    if change == initial_fixed_rate
                    else change
                    for change in rate_changes
                )
        if entry == "current" and any(change.effective_from < start for change in rate_changes):
            raise LoanError("balance_date", "starting_date_rate_change")
        if (
            entry == "original"
            and start != current_view.start_date
            and any(row.as_of < start for row in checkpoints)
        ):
            raise LoanError("origination_date", "checkpoint_before_start")
        reference_values = (
            ReferenceRateValueRepository(session, ctx).for_rate(rate_id)
            if rate_id is not None
            else []
        )
        proposed = replace(
            current_view,
            start_date=start,
            rate_changes=rate_changes,
            origination_date=wanted_origination,
            balance_date=balance_date if entry == "current" else None,
            first_payment_date=first_date,
            term_months=term,
            interest_only_months=wanted_interest_only,
            reference_rate_id=rate_id,
            margin_bp=margin,
            reference_rate_values=_value_views(reference_values, today),
        )
        if start != current_view.start_date and any(
            not proposed.can_reconcile_on(payment.date)
            for payment in current_view.reconciled_overpayments
        ):
            raise LoanError("origination_date", "reconciled_payment_before_loan_start")
        timeline = rate_timeline(proposed)
        _validate_target_terms(
            target_minor=(
                loan.overpayment_amount_minor
                if loan.overpayment_mode == OverpaymentMode.TARGET_TOTAL.value
                else None
            ),
            entry_path=entry,
            principal_minor=principal_minor,
            current_balance_minor=current_balance.amount_minor if current_balance else None,
            override_minor=override_minor,
            term_months=term,
            kind=wanted_kind,
            currency=currency,
            rate_bp=_rate_on_or_none(timeline, first_date),
            actual_days=(
                (first_date - start).days
                if wanted_day_count is DayCount.ACTUAL_365
                and payment_mode is not Actual365PaymentMode.LEGACY
                and loan.drawdown_mode == DrawdownMode.FULL_AT_ORIGINATION.value
                and wanted_interest_only == 0
                else None
            ),
            actual_365_payment_mode=payment_mode,
        )
        if entry == "current":
            assert balance_date is not None
            assert current_balance is not None
            ordered = sorted(checkpoints, key=lambda row: (row.as_of, row.id))
            if not ordered:
                raise LoanError("current_balance", "invalid_balance")
            LoanBalanceCheckpointRepository(session, ctx).update(
                ordered[0].id,
                as_of=balance_date,
                remaining_principal_minor=current_balance.amount_minor,
            )
        LoanRepository(session, ctx).update(
            loan.id,
            name=clean_name,
            kind=wanted_kind.value,
            principal_original_minor=principal_minor,
            origination_date=wanted_origination,
            first_payment_date=first_date,
            term_months=term,
            payment_day=day,
            installment_override_minor=override_minor,
            reference_rate_id=rate_id,
            margin_bp=margin,
            day_count=wanted_day_count.value,
            actual_365_payment_mode=payment_mode.value,
            interest_only_months=wanted_interest_only,
        )
        if initial_fixed_rate is not None:
            LoanRateChangeRepository(session, ctx).update(
                initial_fixed_rate.id, effective_from=start
            )
        _validate_rate_timeline(session, ctx, loan, first_payment_date=first_date)
        _validate_transfer_schedule(session, ctx, loan)
        _validate_current_target(session, ctx, loan)
        _refresh_loan_occurrences(session, ctx, loan.id)
        _audit(session, ctx, "loan.updated", "loan", loan.id, {"kind": wanted_kind.value})

    _write(factory, write)


def set_overpayment_settings(
    factory: sessionmaker[Session],
    ctx: Context,
    loan_id: UUID,
    *,
    mode: str,
    amount: Money | None,
    strategy: str,
) -> None:
    require_role(ctx, Role.EDITOR)

    def write(session: Session) -> None:
        require_role_now(session, ctx, Role.EDITOR)
        currency = _locked_workspace_currency(session, ctx)
        loan = _get_active_loan(session, ctx, loan_id)
        wanted_mode, amount_minor, wanted_strategy = _validated_overpayment(
            mode=mode, amount=amount, strategy=strategy, currency=currency
        )
        if wanted_mode is OverpaymentMode.TARGET_TOTAL and amount_minor is not None:
            today = ctx.clock.today(ctx.workspace.timezone)
            view = _load_loan_view(session, ctx, loan, today)
            timeline = rate_timeline(view)
            checkpoints = LoanBalanceCheckpointRepository(session, ctx).for_loan(loan.id)
            installment = _target_installment(loan, timeline, checkpoints)
            _validate_target(Money(amount_minor, currency), installment)
        LoanRepository(session, ctx).update(
            loan.id,
            overpayment_mode=wanted_mode.value,
            overpayment_amount_minor=amount_minor,
            overpayment_strategy=wanted_strategy.value,
        )
        _audit(
            session,
            ctx,
            "loan.overpayment_updated",
            "loan",
            loan.id,
            {"mode": wanted_mode.value, "strategy": wanted_strategy.value},
        )
        _refresh_loan_occurrences(session, ctx, loan.id)

    _write(factory, write)


def archive_loan(factory: sessionmaker[Session], ctx: Context, loan_id: UUID) -> None:
    require_role(ctx, Role.EDITOR)

    def write(session: Session) -> None:
        require_role_now(session, ctx, Role.EDITOR)
        _locked_workspace_currency(session, ctx)
        loan = LoanRepository(session, ctx).get_or_raise(loan_id)
        if loan.archived_at is None:
            LoanRepository(session, ctx).update(loan.id, archived_at=ctx.clock.now())
            _audit(session, ctx, "loan.archived", "loan", loan.id, {})

    _write(factory, write)


def restore_loan(factory: sessionmaker[Session], ctx: Context, loan_id: UUID) -> None:
    require_role(ctx, Role.EDITOR)

    def write(session: Session) -> None:
        require_role_now(session, ctx, Role.EDITOR)
        _locked_workspace_currency(session, ctx)
        loan = LoanRepository(session, ctx).get_or_raise(loan_id)
        if loan.archived_at is not None:
            LoanRepository(session, ctx).update(loan.id, archived_at=None)
            _audit(session, ctx, "loan.restored", "loan", loan.id, {})

    _write(factory, write)


def _rate_change_fields(
    *,
    mode: str,
    rate_bp: int | None,
    reference_rate_id: UUID | None,
    margin_bp: int | None,
    high_rate_confirmed: bool,
    effective_from: date,
    session: Session,
    ctx: Context,
) -> dict[str, str | int | UUID | None]:
    try:
        wanted_mode = RateMode(mode)
    except ValueError:
        raise LoanError("mode", "invalid_rate_mode") from None
    if wanted_mode is RateMode.FIXED:
        if rate_bp is None:
            raise LoanError("rate_bp", "invalid_rate")
        validate_rate_bp(rate_bp)
        _validate_high_rate(rate_bp, high_rate_confirmed)
        if reference_rate_id is not None or margin_bp is not None:
            raise LoanError("mode", "invalid_rate_mode")
        return {
            "mode": RateMode.FIXED.value,
            "rate_bp": rate_bp,
            "reference_rate_id": None,
            "margin_bp": None,
        }
    reference_rate_id, margin_bp = _validated_variable_config(
        reference_rate_id=reference_rate_id,
        margin_bp=margin_bp,
        high_rate_confirmed=high_rate_confirmed,
        start=effective_from,
        session=session,
        ctx=ctx,
    )
    return {
        "mode": RateMode.VARIABLE.value,
        "rate_bp": None,
        "reference_rate_id": reference_rate_id,
        "margin_bp": margin_bp,
    }


def add_rate_change(
    factory: sessionmaker[Session],
    ctx: Context,
    loan_id: UUID,
    *,
    effective_from: date,
    rate_bp: int | None = None,
    high_rate_confirmed: bool = False,
    mode: str = RateMode.FIXED.value,
    reference_rate_id: UUID | None = None,
    margin_bp: int | None = None,
) -> None:
    require_role(ctx, Role.EDITOR)

    def write(session: Session) -> None:
        require_role_now(session, ctx, Role.EDITOR)
        _locked_workspace_currency(session, ctx)
        loan = _get_active_loan(session, ctx, loan_id)
        valid_date(effective_from, "effective_from")
        checkpoints = LoanBalanceCheckpointRepository(session, ctx).for_loan(loan.id)
        if effective_from < _loan_start(loan, checkpoints):
            raise LoanError("effective_from", "rate_change_before_start")
        repository = LoanRateChangeRepository(session, ctx)
        if repository.exists_on(loan.id, effective_from):
            raise LoanError("effective_from", "rate_change_exists")
        fields = _rate_change_fields(
            mode=mode,
            rate_bp=rate_bp,
            reference_rate_id=reference_rate_id,
            margin_bp=margin_bp,
            high_rate_confirmed=high_rate_confirmed,
            effective_from=effective_from,
            session=session,
            ctx=ctx,
        )
        repository.create(loan_id=loan.id, effective_from=effective_from, **fields)
        _validate_rate_timeline(session, ctx, loan)
        _validate_current_target(session, ctx, loan)
        audit: dict[str, str | int | bool] = {
            "effective_from": effective_from.isoformat(),
            "mode": str(fields["mode"]),
        }
        fixed_rate = fields["rate_bp"]
        if isinstance(fixed_rate, int):
            audit["rate_bp"] = fixed_rate
        reference_rate = fields["reference_rate_id"]
        if isinstance(reference_rate, UUID):
            audit["reference_rate_id"] = str(reference_rate)
            margin = fields["margin_bp"]
            if isinstance(margin, int):
                audit["margin_bp"] = margin
        _audit(session, ctx, "loan_rate_change.created", "loan", loan.id, audit)
        _refresh_loan_occurrences(session, ctx, loan.id)

    _write(factory, write)


def update_rate_change(
    factory: sessionmaker[Session],
    ctx: Context,
    loan_id: UUID,
    change_id: UUID,
    *,
    effective_from: date,
    rate_bp: int | None = None,
    high_rate_confirmed: bool = False,
    mode: str = RateMode.FIXED.value,
    reference_rate_id: UUID | None = None,
    margin_bp: int | None = None,
) -> None:
    require_role(ctx, Role.EDITOR)

    def write(session: Session) -> None:
        require_role_now(session, ctx, Role.EDITOR)
        _locked_workspace_currency(session, ctx)
        loan = _get_active_loan(session, ctx, loan_id)
        valid_date(effective_from, "effective_from")
        repository = LoanRateChangeRepository(session, ctx)
        change = repository.get_for_loan(loan.id, change_id)
        if change is None:
            raise NotFound
        checkpoints = LoanBalanceCheckpointRepository(session, ctx).for_loan(loan.id)
        if effective_from < _loan_start(loan, checkpoints):
            raise LoanError("effective_from", "rate_change_before_start")
        if repository.exists_on(loan.id, effective_from, exclude_id=change.id):
            raise LoanError("effective_from", "rate_change_exists")
        fields = _rate_change_fields(
            mode=mode,
            rate_bp=rate_bp,
            reference_rate_id=reference_rate_id,
            margin_bp=margin_bp,
            high_rate_confirmed=high_rate_confirmed,
            effective_from=effective_from,
            session=session,
            ctx=ctx,
        )
        repository.update(change.id, effective_from=effective_from, **fields)
        _validate_rate_timeline(session, ctx, loan)
        _validate_current_target(session, ctx, loan)
        audit: dict[str, str | int | bool] = {
            "effective_from": effective_from.isoformat(),
            "mode": str(fields["mode"]),
        }
        fixed_rate = fields["rate_bp"]
        if isinstance(fixed_rate, int):
            audit["rate_bp"] = fixed_rate
        reference_rate = fields["reference_rate_id"]
        if isinstance(reference_rate, UUID):
            audit["reference_rate_id"] = str(reference_rate)
            margin = fields["margin_bp"]
            if isinstance(margin, int):
                audit["margin_bp"] = margin
        _audit(session, ctx, "loan_rate_change.updated", "loan", loan.id, audit)
        _refresh_loan_occurrences(session, ctx, loan.id)

    _write(factory, write)


def delete_rate_change(
    factory: sessionmaker[Session], ctx: Context, loan_id: UUID, change_id: UUID
) -> None:
    require_role(ctx, Role.EDITOR)

    def write(session: Session) -> None:
        require_role_now(session, ctx, Role.EDITOR)
        _locked_workspace_currency(session, ctx)
        loan = _get_active_loan(session, ctx, loan_id)
        repository = LoanRateChangeRepository(session, ctx)
        change = repository.get_for_loan(loan.id, change_id)
        if change is None:
            raise NotFound
        effective_from = change.effective_from
        repository.delete(change)
        _validate_rate_timeline(session, ctx, loan)
        _validate_current_target(session, ctx, loan)
        _audit(
            session,
            ctx,
            "loan_rate_change.deleted",
            "loan",
            loan.id,
            {"effective_from": effective_from.isoformat()},
        )
        _refresh_loan_occurrences(session, ctx, loan.id)

    _write(factory, write)


def _validate_transfer_sum(
    loan: Loan,
    transfers: Sequence[LoanTransfer],
    *,
    extra_minor: int = 0,
    exclude_id: UUID | None = None,
) -> None:
    if loan.principal_original_minor is None:
        raise LoanError("amount", "drawdown_requires_principal")
    total = extra_minor + sum(row.amount_minor for row in transfers if row.id != exclude_id)
    if total > loan.principal_original_minor:
        raise LoanError("amount", "drawdown_exceeds_principal")


def _validate_transfer_schedule(
    session: Session,
    ctx: Context,
    loan: Loan,
    *,
    date_field: str = "date",
    not_before: date | None = None,
) -> None:
    """Build the projection after a transfer write so the final row still clears."""
    from assetboard.services import loan_schedule

    today = ctx.clock.today(ctx.workspace.timezone)
    view = _load_loan_view(session, ctx, loan, today)
    try:
        inputs = loan_schedule.schedule_inputs_from_view(view, max(today, not_before or today))
        loan_schedule.build_inputs_schedule(inputs)
    except (ScheduleError, LoanValidationError) as exc:
        code = getattr(exc, "code", "invalid_schedule")
        field = (
            "origination_date"
            if code == "transfer_before_start"
            else "term_months"
            if code == "transfer_after_final_payment"
            else date_field
        )
        raise LoanError(field, code) from None


def _validate_transfer_date(
    loan: Loan, value: date, checkpoints: list[LoanBalanceCheckpoint]
) -> None:
    valid_date(value, "date")
    if value < _loan_start(loan, checkpoints):
        raise LoanError("date", "transfer_before_start")


def add_transfer(
    factory: sessionmaker[Session],
    ctx: Context,
    loan_id: UUID,
    *,
    date_value: date,
    amount: Money,
    note: str = "",
) -> None:
    require_role(ctx, Role.EDITOR)
    clean_transfer_note = clean_note(note)

    def write(session: Session) -> None:
        require_role_now(session, ctx, Role.EDITOR)
        currency = _locked_workspace_currency(session, ctx)
        loan = _get_active_loan(session, ctx, loan_id)
        if loan.drawdown_mode != DrawdownMode.TRANCHES.value:
            raise LoanError("drawdown_mode", "loan_not_tranched")
        amount_minor = _require_money(amount, currency, "amount")
        assert amount_minor is not None
        if amount_minor <= 0:
            raise LoanError("amount", "invalid_amount")
        checkpoints = LoanBalanceCheckpointRepository(session, ctx).for_loan(loan.id)
        _validate_transfer_date(loan, date_value, checkpoints)
        repository = LoanTransferRepository(session, ctx)
        _validate_transfer_sum(loan, repository.for_loan(loan.id), extra_minor=amount_minor)
        repository.create(
            loan_id=loan.id,
            date=date_value,
            amount_minor=amount_minor,
            note=clean_transfer_note,
        )
        _validate_transfer_schedule(session, ctx, loan)
        _validate_current_target(session, ctx, loan)
        _audit(
            session,
            ctx,
            "loan_transfer.created",
            "loan",
            loan.id,
            {
                "date": date_value.isoformat(),
                "amount": str(amount.to_decimal()),
                "currency": currency,
            },
        )
        _refresh_loan_occurrences(session, ctx, loan.id)

    _write(factory, write)


def update_transfer(
    factory: sessionmaker[Session],
    ctx: Context,
    loan_id: UUID,
    transfer_id: UUID,
    *,
    date_value: date,
    amount: Money,
    note: str = "",
) -> None:
    require_role(ctx, Role.EDITOR)
    clean_transfer_note = clean_note(note)

    def write(session: Session) -> None:
        require_role_now(session, ctx, Role.EDITOR)
        currency = _locked_workspace_currency(session, ctx)
        loan = _get_active_loan(session, ctx, loan_id)
        if loan.drawdown_mode != DrawdownMode.TRANCHES.value:
            raise LoanError("drawdown_mode", "loan_not_tranched")
        repository = LoanTransferRepository(session, ctx)
        transfer = repository.get_for_loan(loan.id, transfer_id)
        if transfer is None:
            raise NotFound
        amount_minor = _require_money(amount, currency, "amount")
        assert amount_minor is not None
        if amount_minor <= 0:
            raise LoanError("amount", "invalid_amount")
        checkpoints = LoanBalanceCheckpointRepository(session, ctx).for_loan(loan.id)
        _validate_transfer_date(loan, date_value, checkpoints)
        _validate_transfer_sum(
            loan,
            repository.for_loan(loan.id),
            extra_minor=amount_minor,
            exclude_id=transfer.id,
        )
        repository.update(
            transfer.id,
            date=date_value,
            amount_minor=amount_minor,
            note=clean_transfer_note,
        )
        _validate_transfer_schedule(session, ctx, loan)
        _validate_current_target(session, ctx, loan)
        _audit(
            session,
            ctx,
            "loan_transfer.updated",
            "loan",
            loan.id,
            {
                "date": date_value.isoformat(),
                "amount": str(amount.to_decimal()),
                "currency": currency,
            },
        )
        _refresh_loan_occurrences(session, ctx, loan.id)

    _write(factory, write)


def delete_transfer(
    factory: sessionmaker[Session], ctx: Context, loan_id: UUID, transfer_id: UUID
) -> None:
    require_role(ctx, Role.EDITOR)

    def write(session: Session) -> None:
        require_role_now(session, ctx, Role.EDITOR)
        _locked_workspace_currency(session, ctx)
        loan = _get_active_loan(session, ctx, loan_id)
        repository = LoanTransferRepository(session, ctx)
        transfer = repository.get_for_loan(loan.id, transfer_id)
        if transfer is None:
            raise NotFound
        date_value = transfer.date
        repository.delete(transfer)
        _validate_transfer_schedule(session, ctx, loan)
        _validate_current_target(session, ctx, loan)
        _audit(
            session,
            ctx,
            "loan_transfer.deleted",
            "loan",
            loan.id,
            {"date": date_value.isoformat()},
        )
        _refresh_loan_occurrences(session, ctx, loan.id)

    _write(factory, write)


def convert_loan_to_tranched(factory: sessionmaker[Session], ctx: Context, loan_id: UUID) -> None:
    require_role(ctx, Role.EDITOR)

    def write(session: Session) -> None:
        require_role_now(session, ctx, Role.EDITOR)
        currency = _locked_workspace_currency(session, ctx)
        loan = _get_active_loan(session, ctx, loan_id)
        if loan.drawdown_mode == DrawdownMode.TRANCHES.value:
            raise LoanError("drawdown_mode", "already_tranched")
        checkpoints = LoanBalanceCheckpointRepository(session, ctx).for_loan(loan.id)
        latest = max(checkpoints, key=lambda row: (row.as_of, row.id), default=None)
        if loan.origination_date is not None and loan.principal_original_minor is not None:
            # Original terms: seed at the origination so the interest-only clock and the
            # repaid-principal progress keep their real start. Checkpoints still win on reading.
            seed_date = loan.origination_date
            seed_minor = loan.principal_original_minor
        elif latest is not None:
            seed_date = latest.as_of
            seed_minor = latest.remaining_principal_minor
        else:
            raise LoanError("drawdown_mode", "drawdown_requires_original")
        if seed_minor <= 0:
            raise LoanError("current_balance", "invalid_balance")
        principal_minor = loan.principal_original_minor
        if principal_minor is None:
            principal_minor = seed_minor
        LoanRepository(session, ctx).update(
            loan.id,
            drawdown_mode=DrawdownMode.TRANCHES.value,
            principal_original_minor=principal_minor,
        )
        LoanTransferRepository(session, ctx).create(
            loan_id=loan.id,
            date=seed_date,
            amount_minor=seed_minor,
            note="",
        )
        _validate_transfer_schedule(session, ctx, loan)
        _validate_current_target(session, ctx, loan)
        _audit(
            session,
            ctx,
            "loan.updated",
            "loan",
            loan.id,
            {"fields": "drawdown_mode,principal_original_minor"},
        )
        _audit(
            session,
            ctx,
            "loan_transfer.created",
            "loan",
            loan.id,
            {
                "date": seed_date.isoformat(),
                "amount": str(Money(seed_minor, currency).to_decimal()),
                "currency": currency,
            },
        )
        _refresh_loan_occurrences(session, ctx, loan.id)

    _write(factory, write)


def _cost_value(
    *,
    mode: str,
    rate_bp: int | None,
    fixed: Money | None,
    currency: str,
) -> tuple[str, int | None, int | None]:
    if mode == "percent":
        if rate_bp is None or fixed is not None:
            raise LoanError("rate_bp", "invalid_cost")
        validate_cost_rate_bp(rate_bp)
        return "percent", rate_bp, None
    if mode == "fixed":
        fixed_minor = _require_money(fixed, currency, "fixed_amount")
        if rate_bp is not None or fixed_minor is None or fixed_minor <= 0:
            raise LoanError("fixed_amount", "invalid_cost")
        return "fixed", None, fixed_minor
    raise LoanError("mode", "invalid_cost")


def add_cost_component(
    factory: sessionmaker[Session],
    ctx: Context,
    loan_id: UUID,
    *,
    name: str,
    mode: str,
    rate_bp: int | None,
    fixed: Money | None,
    effective_from: date,
    effective_to: date | None,
) -> None:
    require_role(ctx, Role.EDITOR)

    def write(session: Session) -> None:
        require_role_now(session, ctx, Role.EDITOR)
        currency = _locked_workspace_currency(session, ctx)
        loan = _get_active_loan(session, ctx, loan_id)
        clean_name = clean_loan_name(name)
        validate_cost_dates(effective_from, effective_to)
        wanted_mode, wanted_rate, fixed_minor = _cost_value(
            mode=mode, rate_bp=rate_bp, fixed=fixed, currency=currency
        )
        component = LoanCostComponentRepository(session, ctx).create(
            loan_id=loan.id,
            name=clean_name,
            mode=wanted_mode,
            rate_bp=wanted_rate,
            fixed_minor=fixed_minor,
            basis=CostBasis.OPENING_BALANCE.value,
            effective_from=effective_from,
            effective_to=effective_to,
        )
        _audit(
            session,
            ctx,
            "loan_cost_component.created",
            "loan",
            loan.id,
            {"component_id": str(component.id), "mode": wanted_mode},
        )
        _refresh_loan_occurrences(session, ctx, loan.id)

    _write(factory, write)


def update_cost_component(
    factory: sessionmaker[Session],
    ctx: Context,
    loan_id: UUID,
    component_id: UUID,
    *,
    name: str,
    mode: str,
    rate_bp: int | None,
    fixed: Money | None,
    effective_from: date,
    effective_to: date | None,
) -> None:
    require_role(ctx, Role.EDITOR)

    def write(session: Session) -> None:
        require_role_now(session, ctx, Role.EDITOR)
        currency = _locked_workspace_currency(session, ctx)
        loan = _get_active_loan(session, ctx, loan_id)
        repository = LoanCostComponentRepository(session, ctx)
        component = repository.get_for_loan(loan.id, component_id)
        if component is None:
            raise NotFound
        clean_name = clean_loan_name(name)
        validate_cost_dates(effective_from, effective_to)
        wanted_mode, wanted_rate, fixed_minor = _cost_value(
            mode=mode, rate_bp=rate_bp, fixed=fixed, currency=currency
        )
        repository.update(
            component.id,
            name=clean_name,
            mode=wanted_mode,
            rate_bp=wanted_rate,
            fixed_minor=fixed_minor,
            basis=CostBasis.OPENING_BALANCE.value,
            effective_from=effective_from,
            effective_to=effective_to,
        )
        _audit(
            session,
            ctx,
            "loan_cost_component.updated",
            "loan",
            loan.id,
            {"component_id": str(component.id), "mode": wanted_mode},
        )
        _refresh_loan_occurrences(session, ctx, loan.id)

    _write(factory, write)


def delete_cost_component(
    factory: sessionmaker[Session], ctx: Context, loan_id: UUID, component_id: UUID
) -> None:
    require_role(ctx, Role.EDITOR)

    def write(session: Session) -> None:
        require_role_now(session, ctx, Role.EDITOR)
        _locked_workspace_currency(session, ctx)
        loan = _get_active_loan(session, ctx, loan_id)
        repository = LoanCostComponentRepository(session, ctx)
        component = repository.get_for_loan(loan.id, component_id)
        if component is None:
            raise NotFound
        repository.delete(component)
        _audit(
            session,
            ctx,
            "loan_cost_component.deleted",
            "loan",
            loan.id,
            {"component_id": str(component.id)},
        )
        _refresh_loan_occurrences(session, ctx, loan.id)

    _write(factory, write)


def add_overpayment(
    factory: sessionmaker[Session],
    ctx: Context,
    loan_id: UUID,
    *,
    date_value: date,
    amount: Money,
    note: str,
) -> None:
    require_role(ctx, Role.EDITOR)

    def write(session: Session) -> None:
        require_role_now(session, ctx, Role.EDITOR)
        currency = _locked_workspace_currency(session, ctx)
        loan = _get_active_loan(session, ctx, loan_id)
        valid_date(date_value, "date")
        amount_minor = _require_money(amount, currency, "amount")
        if amount_minor is None or amount_minor <= 0:
            raise LoanError("amount", "invalid_overpayment")
        clean = clean_note(note)
        overpayment = LoanOverpaymentRepository(session, ctx).create(
            loan_id=loan.id,
            date=date_value,
            amount_minor=amount_minor,
            note=clean,
        )
        _audit(
            session,
            ctx,
            "loan_overpayment.created",
            "loan",
            loan.id,
            {"overpayment_id": str(overpayment.id)},
        )
        _refresh_loan_occurrences(session, ctx, loan.id)

    _write(factory, write)


def update_overpayment(
    factory: sessionmaker[Session],
    ctx: Context,
    loan_id: UUID,
    overpayment_id: UUID,
    *,
    date_value: date,
    amount: Money,
    note: str,
) -> None:
    require_role(ctx, Role.EDITOR)

    def write(session: Session) -> None:
        require_role_now(session, ctx, Role.EDITOR)
        currency = _locked_workspace_currency(session, ctx)
        loan = _get_active_loan(session, ctx, loan_id)
        repository = LoanOverpaymentRepository(session, ctx)
        overpayment = repository.get_for_loan(loan.id, overpayment_id)
        if overpayment is None:
            raise NotFound
        valid_date(date_value, "date")
        amount_minor = _require_money(amount, currency, "amount")
        if amount_minor is None or amount_minor <= 0:
            raise LoanError("amount", "invalid_overpayment")
        repository.update(
            overpayment.id,
            date=date_value,
            amount_minor=amount_minor,
            note=clean_note(note),
        )
        _audit(
            session,
            ctx,
            "loan_overpayment.updated",
            "loan",
            loan.id,
            {"overpayment_id": str(overpayment.id)},
        )
        _refresh_loan_occurrences(session, ctx, loan.id)

    _write(factory, write)


def delete_overpayment(
    factory: sessionmaker[Session], ctx: Context, loan_id: UUID, overpayment_id: UUID
) -> None:
    require_role(ctx, Role.EDITOR)

    def write(session: Session) -> None:
        require_role_now(session, ctx, Role.EDITOR)
        _locked_workspace_currency(session, ctx)
        loan = _get_active_loan(session, ctx, loan_id)
        repository = LoanOverpaymentRepository(session, ctx)
        overpayment = repository.get_for_loan(loan.id, overpayment_id)
        if overpayment is None:
            raise NotFound
        if LoanPaymentRepository(session, ctx).has_planned_overpayment(loan.id, overpayment_id):
            raise LoanError("overpayment_id", "overpayment_in_use")
        repository.delete(overpayment)
        _audit(
            session,
            ctx,
            "loan_overpayment.deleted",
            "loan",
            loan.id,
            {"overpayment_id": str(overpayment.id)},
        )
        _refresh_loan_occurrences(session, ctx, loan.id)

    _write(factory, write)


def workspace_has_loans(session: Session, ctx: Context) -> bool:
    """Part of ``services.workspaces.BASE_CURRENCY_LOCKS``."""
    return LoanRepository(session, ctx).any_exists()


def _reference_name_key(name: str) -> str:
    key = text_key(name)
    if len(key) > 255:
        raise LoanError("name", "invalid_name")
    return key


def _sparkline(values: list[ReferenceRateValue]) -> tuple[tuple[int, int], ...]:
    """A 100 x 24 viewBox path for the value history; no floats, no chart dependency."""
    if not values:
        return ()
    if len(values) == 1:
        return ((0, 12), (100, 12))
    low = min(value.value_bp for value in values)
    high = max(value.value_bp for value in values)
    span = high - low
    last = len(values) - 1
    if span == 0:
        return tuple((index * 100 // last, 12) for index in range(len(values)))
    return tuple(
        (index * 100 // last, 22 - (value.value_bp - low) * 20 // span)
        for index, value in enumerate(values)
    )


def _reference_view(
    rate: ReferenceRate,
    values: list[ReferenceRateValue],
    today: date,
    loans: Sequence[Loan] = (),
) -> ReferenceRateView:
    return ReferenceRateView(
        id=rate.id,
        name=rate.name,
        notes=rate.notes,
        values=tuple(
            ReferenceRateValueView(
                id=value.id,
                effective_from=value.effective_from,
                value_bp=value.value_bp,
                editable=value.effective_from > today,
            )
            for value in values
        ),
        current_value_bp=latest_value_on_or_before(
            [(value.effective_from, value.value_bp) for value in values], today
        ),
        used_by=tuple(
            ReferenceRateLoanRef(id=loan.id, name=loan.name, archived=loan.archived_at is not None)
            for loan in loans
        ),
        sparkline=_sparkline(values),
    )


def list_reference_rates(factory: sessionmaker[Session], ctx: Context) -> ReferenceRatesPage:
    require_role(ctx, Role.VIEWER)
    today = ctx.clock.today(ctx.workspace.timezone)
    with factory() as session:
        rates = ReferenceRateRepository(session, ctx).ordered()
        values = ReferenceRateValueRepository(session, ctx)
        usage = _reference_usage(session, ctx)
        return ReferenceRatesPage(
            rates=tuple(
                _reference_view(rate, values.for_rate(rate.id), today, usage.get(rate.id, ()))
                for rate in rates
            )
        )


def get_reference_rate(
    factory: sessionmaker[Session], ctx: Context, rate_id: UUID
) -> ReferenceRateView:
    require_role(ctx, Role.VIEWER)
    today = ctx.clock.today(ctx.workspace.timezone)
    with factory() as session:
        rate = ReferenceRateRepository(session, ctx).get_or_raise(rate_id)
        values = ReferenceRateValueRepository(session, ctx).for_rate(rate.id)
        usage = _reference_usage(session, ctx)
        return _reference_view(rate, values, today, usage.get(rate.id, ()))


def create_reference_rate(
    factory: sessionmaker[Session], ctx: Context, *, name: str, notes: str = ""
) -> UUID:
    require_role(ctx, Role.EDITOR)

    def write(session: Session) -> UUID:
        require_role_now(session, ctx, Role.EDITOR)
        _locked_workspace_currency(session, ctx)
        clean_name = clean_loan_name(name)
        clean = clean_note(notes)
        repository = ReferenceRateRepository(session, ctx)
        key = _reference_name_key(clean_name)
        if repository.by_name_key(key) is not None:
            raise LoanError("name", "reference_rate_exists")
        rate = repository.create(name=clean_name, name_key=key, notes=clean)
        _audit(
            session,
            ctx,
            "reference_rate.created",
            "reference_rate",
            rate.id,
            {"name": clean_name},
        )
        return rate.id

    return _write(factory, write)


def update_reference_rate(
    factory: sessionmaker[Session],
    ctx: Context,
    rate_id: UUID,
    *,
    name: str,
    notes: str = "",
) -> None:
    require_role(ctx, Role.EDITOR)

    def write(session: Session) -> None:
        require_role_now(session, ctx, Role.EDITOR)
        _locked_workspace_currency(session, ctx)
        repository = ReferenceRateRepository(session, ctx)
        rate = repository.get_or_raise(rate_id)
        clean_name = clean_loan_name(name)
        key = _reference_name_key(clean_name)
        clash = repository.by_name_key(key)
        if clash is not None and clash.id != rate.id:
            raise LoanError("name", "reference_rate_exists")
        repository.update(
            rate.id,
            name=clean_name,
            name_key=key,
            notes=clean_note(notes),
        )
        _audit(
            session,
            ctx,
            "reference_rate.updated",
            "reference_rate",
            rate.id,
            {"name": clean_name},
        )

    _write(factory, write)


def delete_reference_rate(factory: sessionmaker[Session], ctx: Context, rate_id: UUID) -> None:
    require_role(ctx, Role.EDITOR)

    def write(session: Session) -> None:
        require_role_now(session, ctx, Role.EDITOR)
        _locked_workspace_currency(session, ctx)
        repository = ReferenceRateRepository(session, ctx)
        rate = repository.get_or_raise(rate_id)
        if repository.used_by_loan(rate.id):
            raise LoanError("reference_rate_id", "reference_rate_in_use")
        values = ReferenceRateValueRepository(session, ctx)
        for value in values.for_rate(rate.id):
            values.delete(value)
        repository.delete(rate)
        _audit(
            session,
            ctx,
            "reference_rate.deleted",
            "reference_rate",
            rate.id,
            {"name": rate.name},
        )

    _write(factory, write)


def add_reference_rate_value(
    factory: sessionmaker[Session],
    ctx: Context,
    rate_id: UUID,
    *,
    effective_from: date,
    value_bp: int,
    high_rate_confirmed: bool,
) -> None:
    require_role(ctx, Role.EDITOR)

    def write(session: Session) -> None:
        require_role_now(session, ctx, Role.EDITOR)
        _locked_workspace_currency(session, ctx)
        rate = ReferenceRateRepository(session, ctx).get_or_raise(rate_id)
        valid_date(effective_from, "effective_from")
        validate_rate_bp(value_bp)
        _validate_high_rate(value_bp, high_rate_confirmed)
        repository = ReferenceRateValueRepository(session, ctx)
        if repository.exists_on(rate.id, effective_from):
            raise LoanError("effective_from", "value_exists")
        repository.create(
            reference_rate_id=rate.id,
            effective_from=effective_from,
            value_bp=value_bp,
        )
        _validate_reference_targets(session, ctx, rate.id)
        _audit(
            session,
            ctx,
            "reference_rate_value.created",
            "reference_rate",
            rate.id,
            {"effective_from": effective_from.isoformat(), "value_bp": value_bp},
        )
        _refresh_reference_loans(session, ctx, rate.id)

    _write(factory, write)


def _future_reference_value(
    session: Session,
    ctx: Context,
    rate_id: UUID,
    value_id: UUID,
    today: date,
) -> ReferenceRateValue:
    value = ReferenceRateValueRepository(session, ctx).get_for_rate(rate_id, value_id)
    if value is None:
        raise NotFound
    if value.effective_from <= today:
        raise LoanError("effective_from", "value_not_future")
    return value


def update_reference_rate_value(
    factory: sessionmaker[Session],
    ctx: Context,
    rate_id: UUID,
    value_id: UUID,
    *,
    effective_from: date,
    value_bp: int,
    high_rate_confirmed: bool,
) -> None:
    require_role(ctx, Role.EDITOR)

    def write(session: Session) -> None:
        require_role_now(session, ctx, Role.EDITOR)
        _locked_workspace_currency(session, ctx)
        rate = ReferenceRateRepository(session, ctx).get_or_raise(rate_id)
        today = ctx.clock.today(ctx.workspace.timezone)
        value = _future_reference_value(session, ctx, rate.id, value_id, today)
        valid_date(effective_from, "effective_from")
        if effective_from <= today:
            raise LoanError("effective_from", "value_not_future")
        validate_rate_bp(value_bp)
        _validate_high_rate(value_bp, high_rate_confirmed)
        repository = ReferenceRateValueRepository(session, ctx)
        if repository.exists_on(rate.id, effective_from, exclude_id=value.id):
            raise LoanError("effective_from", "value_exists")
        repository.update(value.id, effective_from=effective_from, value_bp=value_bp)
        _validate_reference_targets(session, ctx, rate.id)
        _audit(
            session,
            ctx,
            "reference_rate_value.updated",
            "reference_rate",
            rate.id,
            {"effective_from": effective_from.isoformat(), "value_bp": value_bp},
        )
        _refresh_reference_loans(session, ctx, rate.id)

    _write(factory, write)


def delete_reference_rate_value(
    factory: sessionmaker[Session], ctx: Context, rate_id: UUID, value_id: UUID
) -> None:
    require_role(ctx, Role.EDITOR)

    def write(session: Session) -> None:
        require_role_now(session, ctx, Role.EDITOR)
        _locked_workspace_currency(session, ctx)
        rate = ReferenceRateRepository(session, ctx).get_or_raise(rate_id)
        today = ctx.clock.today(ctx.workspace.timezone)
        value = _future_reference_value(session, ctx, rate.id, value_id, today)
        ReferenceRateValueRepository(session, ctx).delete(value)
        _validate_reference_targets(session, ctx, rate.id)
        _audit(
            session,
            ctx,
            "reference_rate_value.deleted",
            "reference_rate",
            rate.id,
            {"effective_from": value.effective_from.isoformat()},
        )
        _refresh_reference_loans(session, ctx, rate.id)

    _write(factory, write)


__all__ = [
    "LoanCheckpointView",
    "LoanCostComponentView",
    "LoanError",
    "LoanListFigures",
    "LoanListRow",
    "LoanOverpaymentView",
    "LoanPage",
    "LoanPortfolioSummary",
    "LoanRateChangeView",
    "LoanStatus",
    "LoanTransferView",
    "LoanView",
    "status_from_summary",
    "ReferenceRateLoanRef",
    "ReferenceRateValueView",
    "ReferenceRateView",
    "ReferenceRatesPage",
    "add_cost_component",
    "add_overpayment",
    "add_rate_change",
    "add_reference_rate_value",
    "add_transfer",
    "archive_loan",
    "create_loan",
    "convert_loan_to_tranched",
    "create_reference_rate",
    "delete_cost_component",
    "delete_overpayment",
    "delete_rate_change",
    "delete_reference_rate",
    "delete_reference_rate_value",
    "delete_transfer",
    "get_loan",
    "get_reference_rate",
    "list_loans",
    "load_loan_views_in_session",
    "list_reference_rates",
    "preview_first_installment",
    "rate_timeline",
    "restore_loan",
    "set_overpayment_settings",
    "update_cost_component",
    "update_loan_terms",
    "update_overpayment",
    "update_rate_change",
    "update_reference_rate",
    "update_reference_rate_value",
    "update_transfer",
    "workspace_has_loans",
]
