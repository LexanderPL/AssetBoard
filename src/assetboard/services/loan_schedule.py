"""Loan schedule mapping (F7.3/F7.4).

The service maps the stored loan configuration to the pure F7.2 engine types, builds the
configured schedule and a no-overpayment baseline, and returns the summary. There is no finance
math here: every row and total comes from ``domain.loans.build_schedule`` and
``summarize_schedule``. F7.4 reuses the loaded inputs for what-if scenarios.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from uuid import UUID

from sqlalchemy.orm import Session, sessionmaker

from assetboard.db.repositories import LoanPaymentRepository
from assetboard.domain.loans import (
    BalanceCheckpoint,
    CostPeriod,
    DayCount,
    Drawdown,
    DrawdownMode,
    LoanPaymentKind,
    LoanScheduleSummary,
    LoanTerms,
    LoanValidationError,
    OneOffOverpayment,
    OverpaymentMode,
    OverpaymentStrategy,
    RatePeriod,
    Schedule,
    ScheduleAnchor,
    ScheduleContinuation,
    ScheduleError,
    build_schedule,
    select_anchor,
    summarize_schedule,
)
from assetboard.domain.money import Money
from assetboard.services import loans
from assetboard.services.context import Context, Role, require_role


@dataclass(frozen=True, slots=True)
class SchedulePaymentActual:
    id: UUID
    date: date
    kind: LoanPaymentKind
    total: Money
    principal: Money
    interest: Money
    costs: Money
    overpayment: Money
    note: str


@dataclass(frozen=True, slots=True)
class ScheduleActual:
    principal: Money
    interest: Money
    costs: Money
    overpayment: Money
    total: Money
    count: int


@dataclass(frozen=True, slots=True)
class LoanScheduleData:
    view: loans.LoanView
    schedule: Schedule | None
    baseline: Schedule | None
    summary: LoanScheduleSummary | None
    has_overpayments: bool
    error_code: str | None
    actual_payments: tuple[SchedulePaymentActual, ...] = ()
    actual_by_date: Mapping[date, ScheduleActual] = field(
        default_factory=dict[date, ScheduleActual]
    )


@dataclass(frozen=True, slots=True)
class LoanScheduleInputs:
    """Everything the pure engine needs for one loan, loaded once."""

    view: loans.LoanView
    terms: LoanTerms
    rate_timeline: list[RatePeriod]
    costs: list[CostPeriod]
    overpayments: list[OneOffOverpayment]
    anchor: ScheduleAnchor
    as_of: date
    day_count: DayCount
    strategy: OverpaymentStrategy
    drawdowns: list[Drawdown]


def _terms(view: loans.LoanView) -> LoanTerms:
    return LoanTerms(
        kind=view.kind,
        currency=view.currency,
        principal_original=view.principal_original,
        origination_date=view.origination_date,
        first_payment_date=view.first_payment_date,
        term_months=view.term_months,
        payment_day=view.payment_day,
        installment_override=view.installment_override,
        overpayment_mode=view.overpayment_mode,
        overpayment_amount=view.overpayment_amount,
        drawdown_mode=view.drawdown_mode,
        interest_only_months=view.interest_only_months,
    )


def _rate_timeline(view: loans.LoanView) -> list[RatePeriod]:
    return loans.rate_timeline(view)


def _costs(view: loans.LoanView) -> list[CostPeriod]:
    return [
        CostPeriod(
            value=row.value,
            effective_from=row.effective_from,
            effective_to=row.effective_to,
        )
        for row in view.cost_components
    ]


def _overpayments(view: loans.LoanView, as_of: date) -> list[OneOffOverpayment]:
    """Project the unpaid part and apply each linked payment once on its recorded date."""
    paid_by_plan: dict[UUID, int] = {}
    result: list[OneOffOverpayment] = []
    for payment in view.reconciled_overpayments:
        if payment.date > as_of or not view.can_reconcile_on(payment.date):
            continue
        paid_by_plan[payment.plan_id] = (
            paid_by_plan.get(payment.plan_id, 0) + payment.amount.amount_minor
        )
        result.append(OneOffOverpayment(payment.date, payment.amount, recorded=True))
    for plan in view.overpayments:
        remainder = plan.amount.amount_minor - paid_by_plan.get(plan.id, 0)
        if remainder > 0:
            result.append(OneOffOverpayment(plan.date, Money(remainder, view.currency)))
    return result


def _drawdowns(view: loans.LoanView) -> list[Drawdown]:
    return [Drawdown(date=row.date, amount=row.amount) for row in view.transfers]


def _checkpoints(view: loans.LoanView) -> list[BalanceCheckpoint]:
    return [
        BalanceCheckpoint(as_of=row.as_of, remaining_principal=row.remaining_principal)
        for row in view.checkpoints
    ]


def schedule_inputs_from_view(view: loans.LoanView, as_of: date) -> LoanScheduleInputs:
    terms = _terms(view)
    drawdowns = _drawdowns(view)
    anchor = select_anchor(terms, _checkpoints(view), as_of, drawdowns)
    return LoanScheduleInputs(
        view=view,
        terms=terms,
        rate_timeline=_rate_timeline(view),
        costs=_costs(view),
        overpayments=_overpayments(view, as_of),
        anchor=anchor,
        as_of=as_of,
        day_count=view.day_count,
        strategy=view.overpayment_strategy,
        drawdowns=drawdowns,
    )


def load_loan_schedule_inputs(
    factory: sessionmaker[Session], ctx: Context, loan_id: UUID
) -> LoanScheduleInputs:
    """Load and map one loan for the engine; domain errors propagate with their code."""
    require_role(ctx, Role.VIEWER)
    view = loans.get_loan(factory, ctx, loan_id)
    return schedule_inputs_from_view(view, ctx.clock.today(ctx.workspace.timezone))


def load_loan_schedule_inputs_in_session(
    session: Session, ctx: Context, loan_id: UUID, as_of: date
) -> LoanScheduleInputs:
    """The same mapping inside the caller's transaction, anchored at ``as_of``."""
    require_role(ctx, Role.VIEWER)
    today = ctx.clock.today(ctx.workspace.timezone)
    view = loans.load_loan_view_in_session(session, ctx, loan_id, today)
    return schedule_inputs_from_view(view, as_of)


def anchor_for_date(inputs: LoanScheduleInputs, day: date) -> ScheduleAnchor:
    """The latest checkpoint at or before ``day``, else the first transfer or origination."""
    return select_anchor(inputs.terms, _checkpoints(inputs.view), day, inputs.drawdowns)


def _base_anchor(inputs: LoanScheduleInputs) -> ScheduleAnchor:
    if DrawdownMode(inputs.terms.drawdown_mode) is DrawdownMode.TRANCHES:
        if not inputs.drawdowns:
            return ScheduleAnchor(inputs.as_of, Money(0, inputs.terms.currency))
        first = min(row.date for row in inputs.drawdowns)
        first_total = sum(row.amount.amount_minor for row in inputs.drawdowns if row.date == first)
        return ScheduleAnchor(first, Money(first_total, inputs.terms.currency))
    if inputs.view.origination_date is not None and inputs.view.principal_original is not None:
        return ScheduleAnchor(
            date=inputs.view.origination_date,
            balance=inputs.view.principal_original,
        )
    checkpoints = _checkpoints(inputs.view)
    if not checkpoints:
        raise ScheduleError("no_anchor")
    earliest = min(
        checkpoints, key=lambda item: (item.as_of, item.remaining_principal.amount_minor)
    )
    return ScheduleAnchor(date=earliest.as_of, balance=earliest.remaining_principal)


def schedule_from_anchor(
    inputs: LoanScheduleInputs, anchor: ScheduleAnchor, as_of: date
) -> Schedule:
    """Build from ``anchor``; ``build_inputs_schedule`` adjusts the remaining term and IO."""
    overpayments = (
        inputs.overpayments if inputs.as_of == as_of else _overpayments(inputs.view, as_of)
    )
    return build_inputs_schedule(
        replace(inputs, anchor=anchor, as_of=as_of, overpayments=overpayments)
    )


def _remaining_terms(terms: LoanTerms, elapsed: int) -> LoanTerms:
    """Reduce the contractual term, keeping the established interest-only boundary."""
    remaining = max(1, terms.term_months - elapsed)
    if terms.origination_date is not None or terms.drawdown_mode is DrawdownMode.TRANCHES:
        io_remaining = 0 if remaining <= terms.interest_only_months else terms.interest_only_months
    else:
        io_remaining = max(0, terms.interest_only_months - elapsed)
        io_remaining = min(io_remaining, max(0, remaining - 1))
    return replace(terms, term_months=remaining, interest_only_months=io_remaining)


def _adjusted_terms(
    inputs: LoanScheduleInputs,
) -> tuple[LoanTerms, ScheduleContinuation | None]:
    """Recover the current repayment state by following confirmed checkpoints in order."""
    base = _base_anchor(inputs)
    if inputs.anchor.date <= base.date:
        return inputs.terms, None
    earlier = [
        ScheduleAnchor(row.as_of, row.remaining_principal)
        for row in _checkpoints(inputs.view)
        if base.date < row.as_of < inputs.anchor.date
    ]
    anchors = [*sorted(earlier, key=lambda anchor: anchor.date), inputs.anchor]
    continuation_dates = frozenset(anchor.date for anchor in anchors)

    def project(terms: LoanTerms, anchor: ScheduleAnchor) -> Schedule:
        return build_schedule(
            terms,
            inputs.rate_timeline,
            inputs.costs,
            inputs.overpayments,
            anchor,
            inputs.as_of,
            inputs.strategy,
            inputs.day_count,
            inputs.drawdowns,
            continuation_dates=continuation_dates,
        )

    base_schedule = project(inputs.terms, base)
    projected: Schedule | None = base_schedule
    projected_terms = inputs.terms
    for anchor in anchors:
        row = (
            next((row for row in projected.rows if row.date == anchor.date), None)
            if projected is not None
            else None
        )
        if projected is not None and row is not None and row.closing == anchor.balance:
            # The entire next installment still follows the prior repayment plan. Keep the
            # held payment across the checkpoint and let the next rate change or draw reset it.
            if anchor == inputs.anchor:
                continuation = dict(projected.continuations)[row.date]
                return _remaining_terms(projected_terms, row.n), continuation
            continue
        elapsed = sum(1 for row in base_schedule.rows if row.date <= anchor.date)
        adjusted = _remaining_terms(inputs.terms, elapsed)
        if anchor == inputs.anchor:
            return adjusted, None
        # A changed (or off-cycle) balance starts a new projection. Later checkpoints match it,
        # even when they no longer match the original schedule.
        projected_terms = adjusted
        try:
            projected = project(adjusted, anchor)
        except (ScheduleError, LoanValidationError):
            # A later usable bank balance can recover from a broken historical projection.
            projected = None
    raise AssertionError("the final anchor is always present")


def build_inputs_schedule(
    inputs: LoanScheduleInputs,
    *,
    terms: LoanTerms | None = None,
    rates: list[RatePeriod] | None = None,
    overpayments: list[OneOffOverpayment] | None = None,
    strategy: OverpaymentStrategy | str | None = None,
) -> Schedule:
    """Build a schedule from loaded inputs, replacing only what a scenario changes."""
    adjusted, continuation = _adjusted_terms(inputs)
    if terms is None:
        effective_terms = adjusted
    else:
        # Apply the caller's overrides on top of the anchor-adjusted contractual terms, so a
        # baseline or scenario does not silently fall back to the full term from the checkpoint.
        term_delta = terms.term_months - inputs.terms.term_months
        io_delta = terms.interest_only_months - inputs.terms.interest_only_months
        term_months = max(1, adjusted.term_months + term_delta)
        io_remaining = max(0, adjusted.interest_only_months + io_delta)
        effective_terms = replace(
            terms,
            term_months=term_months,
            interest_only_months=min(io_remaining, max(0, term_months - 1)),
        )
    return build_schedule(
        effective_terms,
        rates if rates is not None else inputs.rate_timeline,
        inputs.costs,
        overpayments if overpayments is not None else inputs.overpayments,
        inputs.anchor,
        inputs.as_of,
        strategy if strategy is not None else inputs.strategy,
        inputs.day_count,
        inputs.drawdowns,
        continuation=continuation,
    )


def list_figures(view: loans.LoanView, today: date) -> loans.LoanListFigures:
    """The loan-list figures for one loan; a broken schedule becomes an unavailable row."""
    try:
        inputs = schedule_inputs_from_view(view, today)
        schedule = build_inputs_schedule(inputs)
        summary = summarize_schedule(schedule, today)
    except (ScheduleError, LoanValidationError) as exc:
        return loans.LoanListFigures(
            currency=view.currency,
            remaining_principal=None,
            drawn_principal=None,
            undrawn_principal=None,
            monthly_installment=None,
            percent_repaid_bp=None,
            next_payment_date=None,
            payoff_date=None,
            due_next_30_days=Money(0, view.currency),
            current_rate_bp=view.current_rate_bp,
            paid_off=False,
            schedule_error=exc.code,
        )
    window_end = today + timedelta(days=30)
    due = sum(
        row.installment_total.amount_minor
        for row in schedule.rows
        if today < row.date <= window_end
    )
    return loans.LoanListFigures(
        currency=view.currency,
        remaining_principal=summary.remaining_principal,
        drawn_principal=summary.drawn_principal,
        undrawn_principal=summary.undrawn_principal,
        monthly_installment=summary.next_installment or Money(0, view.currency),
        percent_repaid_bp=max(0, min(10_000, summary.percent_repaid_bp)),
        next_payment_date=summary.next_payment_date,
        payoff_date=summary.payoff_date,
        due_next_30_days=Money(due, view.currency),
        current_rate_bp=view.current_rate_bp,
        paid_off=(
            summary.remaining_principal.amount_minor == 0
            and summary.undrawn_principal.amount_minor == 0
        ),
        schedule_error=None,
    )


def _actual_payments(
    factory: sessionmaker[Session], ctx: Context, loan_id: UUID, currency: str
) -> tuple[SchedulePaymentActual, ...]:
    with factory() as session:
        rows = LoanPaymentRepository(session, ctx).for_loan(loan_id)
    return tuple(
        SchedulePaymentActual(
            id=row.id,
            date=row.date,
            kind=LoanPaymentKind(row.kind),
            total=Money(row.total_minor, currency),
            principal=Money(row.principal_minor, currency),
            interest=Money(row.interest_minor, currency),
            costs=Money(row.costs_minor, currency),
            overpayment=Money(row.overpayment_minor, currency),
            note=row.note,
        )
        for row in rows
    )


def _actual_by_date(
    actuals: tuple[SchedulePaymentActual, ...],
) -> dict[date, ScheduleActual]:
    sums: dict[date, ScheduleActual] = {}
    for payment in actuals:
        if payment.kind is not LoanPaymentKind.INSTALLMENT:
            continue
        previous = sums.get(payment.date)
        if previous is None:
            sums[payment.date] = ScheduleActual(
                principal=payment.principal,
                interest=payment.interest,
                costs=payment.costs,
                overpayment=payment.overpayment,
                total=payment.total,
                count=1,
            )
        else:
            sums[payment.date] = ScheduleActual(
                principal=Money(
                    previous.principal.amount_minor + payment.principal.amount_minor,
                    payment.total.currency,
                ),
                interest=Money(
                    previous.interest.amount_minor + payment.interest.amount_minor,
                    payment.total.currency,
                ),
                costs=Money(
                    previous.costs.amount_minor + payment.costs.amount_minor,
                    payment.total.currency,
                ),
                overpayment=Money(
                    previous.overpayment.amount_minor + payment.overpayment.amount_minor,
                    payment.total.currency,
                ),
                total=Money(
                    previous.total.amount_minor + payment.total.amount_minor,
                    payment.total.currency,
                ),
                count=previous.count + 1,
            )
    return sums


def loan_schedule(factory: sessionmaker[Session], ctx: Context, loan_id: UUID) -> LoanScheduleData:
    """The configured schedule, its no-overpayment baseline and the summary for one loan."""
    require_role(ctx, Role.VIEWER)
    try:
        inputs = load_loan_schedule_inputs(factory, ctx, loan_id)
        has_overpayments = inputs.view.overpayment_mode is not OverpaymentMode.NONE or bool(
            inputs.view.overpayments
        )
        schedule = build_inputs_schedule(inputs)
        if has_overpayments:
            baseline = build_inputs_schedule(
                inputs,
                terms=replace(
                    inputs.terms,
                    overpayment_mode=OverpaymentMode.NONE,
                    overpayment_amount=None,
                ),
                overpayments=[],
            )
        else:
            baseline = schedule
        summary = summarize_schedule(schedule, inputs.as_of)
        actual_payments = _actual_payments(factory, ctx, loan_id, inputs.view.currency)
        actual_by_date = _actual_by_date(actual_payments)
    except (ScheduleError, LoanValidationError) as exc:
        view = loans.get_loan(factory, ctx, loan_id)
        return LoanScheduleData(
            view=view,
            schedule=None,
            baseline=None,
            summary=None,
            has_overpayments=(
                view.overpayment_mode is not OverpaymentMode.NONE or bool(view.overpayments)
            ),
            error_code=exc.code,
        )
    return LoanScheduleData(
        view=inputs.view,
        schedule=schedule,
        baseline=baseline,
        summary=summary,
        has_overpayments=has_overpayments,
        error_code=None,
        actual_payments=actual_payments,
        actual_by_date=actual_by_date,
    )


__all__ = [
    "LoanScheduleData",
    "LoanScheduleInputs",
    "ScheduleActual",
    "SchedulePaymentActual",
    "anchor_for_date",
    "build_inputs_schedule",
    "list_figures",
    "load_loan_schedule_inputs",
    "load_loan_schedule_inputs_in_session",
    "loan_schedule",
    "schedule_from_anchor",
    "schedule_inputs_from_view",
]
