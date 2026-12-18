"""Pure lifetime summarization: coverage, recorded vs estimated totals and invariants."""

from __future__ import annotations

from dataclasses import replace
from datetime import date

import pytest
from hypothesis import given
from hypothesis import strategies as st

from assetboard.domain.loans import (
    CostPeriod,
    DayCount,
    LoanKind,
    LoanPaymentKind,
    LoanTerms,
    OverpaymentMode,
    OverpaymentStrategy,
    RatePeriod,
    RecordedLoanPayment,
    ScheduleAnchor,
    build_schedule,
    split_loan_payment,
    summarize_lifetime,
    summarize_schedule,
)
from assetboard.domain.money import Money
from assetboard.domain.percent_or_fixed import PercentOrFixed


def _money(minor: int) -> Money:
    return Money(minor, "EUR")


def _terms(**overrides: object) -> LoanTerms:
    values: dict[str, object] = {
        "kind": LoanKind.ANNUITY,
        "currency": "EUR",
        "principal_original": _money(12_000_000),
        "origination_date": date(2026, 1, 1),
        "first_payment_date": date(2026, 2, 1),
        "term_months": 24,
        "payment_day": 1,
        "installment_override": None,
        "overpayment_mode": OverpaymentMode.NONE,
        "overpayment_amount": None,
    }
    values.update(overrides)
    return LoanTerms(**values)  # type: ignore[arg-type]


def _schedule(
    terms: LoanTerms | None = None,
    *,
    rates: list[RatePeriod] | None = None,
    costs: list[CostPeriod] | None = None,
    anchor: ScheduleAnchor | None = None,
    as_of: date = date(2026, 3, 1),
    continuation: object | None = None,
    continuation_dates: frozenset[date] = frozenset(),
):
    chosen_terms = terms or _terms()
    chosen_anchor = anchor or ScheduleAnchor(date(2026, 1, 1), _money(12_000_000))
    return build_schedule(
        chosen_terms,
        rates if rates is not None else [RatePeriod(date(2026, 1, 1), 600)],
        costs or [],
        [],
        chosen_anchor,
        as_of,
        OverpaymentStrategy.REDUCE_TERM,
        DayCount.MONTHLY,
        continuation=continuation,  # type: ignore[arg-type]
        continuation_dates=continuation_dates,
    )


def _recorded(
    day: date,
    *,
    kind: LoanPaymentKind = LoanPaymentKind.INSTALLMENT,
    principal: int = 0,
    interest: int = 0,
    costs: int = 0,
    overpayment: int = 0,
) -> RecordedLoanPayment:
    total = principal + interest + costs + overpayment
    return RecordedLoanPayment(
        date=day,
        kind=kind,
        total=_money(total),
        principal=_money(principal),
        interest=_money(interest),
        costs=_money(costs),
        overpayment=_money(overpayment),
    )


def test_the_checkpoint_regression_preserves_lifetime_interest_and_remaining_interest() -> None:
    full = _schedule(
        as_of=date(2026, 3, 1),
        continuation_dates=frozenset({date(2026, 3, 1)}),
    )
    assert sum(row.interest.amount_minor for row in full.rows) == 764_336
    history_rows = full.rows[:2]
    continuation = dict(full.continuations)[date(2026, 3, 1)]
    assert sum(row.interest.amount_minor for row in history_rows) == 117_641
    # The checkpoint after two payments continues the schedule from row 3.
    checkpoint_terms = replace(_terms(), term_months=22)
    checkpoint_schedule = _schedule(
        checkpoint_terms,
        anchor=ScheduleAnchor(date(2026, 3, 1), full.rows[2].opening),
        as_of=date(2026, 3, 1),
        continuation=continuation,
    )
    # The checkpoint schedule's first row is the same row 3 as the full schedule.
    assert checkpoint_schedule.rows == tuple(
        replace(row, n=index) for index, row in enumerate(full.rows[2:], start=1)
    )
    assert sum(row.interest.amount_minor for row in checkpoint_schedule.rows) == 646_695
    lifetime = summarize_lifetime(
        checkpoint_schedule,
        history_rows,
        (),
        coverage_start=date(2026, 1, 1),
    )
    assert lifetime.coverage_start == date(2026, 1, 1)
    assert lifetime.coverage_end == date(2028, 1, 1)
    assert lifetime.estimated_interest == _money(764_336)
    assert lifetime.recorded_interest == _money(0)
    assert lifetime.lifetime_interest == _money(764_336)
    assert lifetime.remaining_interest == _money(646_695)
    assert (
        lifetime.remaining_interest
        == summarize_schedule(checkpoint_schedule, date(2026, 3, 1)).remaining_interest
    )
    assert lifetime.prior_unknown is False
    assert lifetime.prior_interest_unknown is False
    assert lifetime.prior_costs_unknown is False


def test_lifetime_without_history_or_recorded_matches_the_schedule_summary() -> None:
    schedule = _schedule(as_of=date(2026, 3, 1))
    summary = summarize_schedule(schedule, date(2026, 3, 1))
    lifetime = summarize_lifetime(
        schedule, coverage_start=date(2026, 1, 1), coverage_end=date(2028, 1, 1)
    )
    assert lifetime.estimated_interest == summary.total_interest
    assert lifetime.estimated_costs == summary.total_costs
    assert lifetime.estimated_total == summary.total_paid
    assert lifetime.lifetime_interest == summary.total_interest
    assert lifetime.lifetime_costs == summary.total_costs
    assert lifetime.lifetime_paid == summary.total_paid
    assert lifetime.lifetime_principal == _money(12_000_000)
    assert lifetime.remaining_interest == summary.remaining_interest
    assert lifetime.remaining_costs == summary.remaining_costs
    assert lifetime.remaining_principal == summary.remaining_principal
    assert lifetime.recorded_count == 0
    assert lifetime.recorded_start is None and lifetime.recorded_end is None
    assert lifetime.coverage_start == date(2026, 1, 1)
    assert lifetime.coverage_end == date(2028, 1, 1)
    assert lifetime.lifetime_paid == (
        lifetime.lifetime_principal
        + lifetime.lifetime_interest
        + lifetime.lifetime_costs
        + lifetime.lifetime_overpayment
    )


def test_recorded_payments_on_or_before_as_of_replace_matching_rows_once() -> None:
    terms = _terms(principal_original=_money(30_000), term_months=3)
    schedule = build_schedule(
        terms,
        [RatePeriod(date(2026, 1, 1), 0)],
        [],
        [],
        ScheduleAnchor(date(2026, 1, 1), _money(30_000)),
        date(2026, 3, 1),
        OverpaymentStrategy.REDUCE_TERM,
        DayCount.MONTHLY,
    )
    first, second, third = schedule.rows
    assert [row.installment_total for row in schedule.rows] == [
        _money(10_000),
        _money(10_000),
        _money(10_000),
    ]
    recorded = (
        # Two installment payments on the first row's date replace that row once.
        _recorded(
            first.date,
            principal=6_000,
            interest=2_000,
            costs=500,
            overpayment=500,
        ),
        _recorded(
            first.date,
            principal=4_000,
            interest=1_000,
            costs=250,
            overpayment=250,
        ),
        # An early installment replaces the next projected due row.
        _recorded(
            date(2026, 2, 15),
            principal=1_500,
            interest=200,
            costs=50,
            overpayment=250,
        ),
        # An overpayment row on a projected due date stays unmatched and invents no interest/costs.
        _recorded(
            second.date,
            kind=LoanPaymentKind.OVERPAYMENT,
            overpayment=700,
        ),
        # A payment after as_of is not part of known history at all.
        _recorded(
            date(2026, 4, 15),
            principal=2_000,
            interest=100,
            costs=0,
            overpayment=0,
        ),
    )
    lifetime = summarize_lifetime(
        schedule,
        recorded_payments=recorded,
        coverage_start=date(2026, 1, 1),
        coverage_end=third.date,
    )
    assert lifetime.recorded_count == 4
    assert lifetime.recorded_start == first.date
    assert lifetime.recorded_end == second.date
    assert lifetime.recorded_interest == _money(2_000 + 1_000 + 200)
    assert lifetime.recorded_costs == _money(500 + 250 + 50)
    assert lifetime.recorded_principal == _money(6_000 + 4_000 + 1_500)
    assert lifetime.recorded_overpayment == _money(500 + 250 + 250 + 700)
    assert lifetime.recorded_total == _money(9_000 + 5_500 + 2_000 + 700)
    # The first row is replaced once, the early installment replaces the second,
    # and the standalone overpayment does not replace any row.
    assert lifetime.estimated_principal == _money(10_000)
    assert lifetime.estimated_interest == _money(0)
    assert lifetime.estimated_costs == _money(0)
    assert lifetime.estimated_overpayment == _money(0)
    assert lifetime.estimated_total == _money(10_000)
    assert lifetime.lifetime_interest == lifetime.recorded_interest
    assert lifetime.lifetime_costs == lifetime.recorded_costs
    assert lifetime.lifetime_paid == _money(17_200 + 10_000)
    assert lifetime.estimated_total + lifetime.recorded_total == lifetime.lifetime_paid


def test_unknown_prefix_is_reported_and_keeps_prior_costs_unknown() -> None:
    schedule = _schedule(
        _terms(principal_original=_money(12_000_000), term_months=6),
        costs=[
            CostPeriod(
                value=PercentOrFixed.fixed_amount(_money(1_000)),
                effective_from=date(2026, 1, 1),
            )
        ],
        anchor=ScheduleAnchor(date(2026, 2, 1), _money(11_000_000)),
        as_of=date(2026, 2, 1),
    )
    lifetime = summarize_lifetime(
        schedule,
        coverage_start=date(2026, 2, 1),
        prior_unknown=True,
    )
    assert lifetime.coverage_start == date(2026, 2, 1)
    assert lifetime.prior_unknown is True
    assert lifetime.prior_interest_unknown is True
    assert lifetime.prior_costs_unknown is True
    assert lifetime.estimated_costs == _money(1_000 * len(schedule.rows))
    assert lifetime.recorded_costs == _money(0)
    assert lifetime.lifetime_costs == lifetime.estimated_costs
    # No prior cost is assumed or invented before the coverage start.
    assert lifetime.coverage_start is not None and lifetime.coverage_start == date(2026, 2, 1)


@given(
    term=st.integers(min_value=1, max_value=12),
    rate=st.sampled_from([0, 100, 550, 600, 2_500]),
    extra=st.integers(min_value=0, max_value=5_000),
    row_index=st.integers(min_value=0, max_value=11),
    total_extra=st.integers(min_value=0, max_value=10_000),
)
def test_recorded_and_estimated_totals_always_sum_to_lifetime_totals(
    term: int, rate: int, extra: int, row_index: int, total_extra: int
) -> None:
    terms = _terms(
        principal_original=_money(1_200_000),
        term_months=term,
        overpayment_mode=OverpaymentMode.FIXED_EXTRA if extra else OverpaymentMode.NONE,
        overpayment_amount=_money(extra) if extra else None,
    )
    schedule = build_schedule(
        terms,
        [RatePeriod(date(2026, 1, 1), rate)],
        [],
        [],
        ScheduleAnchor(date(2026, 1, 1), _money(1_200_000)),
        date(2027, 2, 1),
        OverpaymentStrategy.REDUCE_TERM,
        DayCount.MONTHLY,
    )
    row = schedule.rows[min(row_index, len(schedule.rows) - 1)]
    total = row.installment_total.amount_minor + total_extra
    split = split_loan_payment(_money(total), LoanPaymentKind.INSTALLMENT, row)
    recorded = RecordedLoanPayment(
        date=row.date,
        kind=LoanPaymentKind.INSTALLMENT,
        total=_money(total),
        principal=split.principal,
        interest=split.interest,
        costs=split.costs,
        overpayment=split.overpayment,
    )
    lifetime = summarize_lifetime(
        schedule,
        recorded_payments=(recorded,),
        coverage_start=date(2026, 1, 1),
    )
    assert lifetime.recorded_count == 1
    assert lifetime.recorded_interest == recorded.interest
    assert lifetime.estimated_interest == _money(
        sum(item.interest.amount_minor for item in schedule.rows if item.date != row.date)
    )
    assert lifetime.lifetime_interest == lifetime.recorded_interest + lifetime.estimated_interest
    assert lifetime.lifetime_costs == lifetime.recorded_costs + lifetime.estimated_costs
    assert lifetime.lifetime_principal == lifetime.recorded_principal + lifetime.estimated_principal
    assert lifetime.lifetime_paid == _money(
        total
        + sum(
            item.installment_total.amount_minor for item in schedule.rows if item.date != row.date
        )
    )
    summary = summarize_schedule(schedule, schedule.as_of)
    assert lifetime.remaining_interest == summary.remaining_interest
    assert lifetime.remaining_costs == summary.remaining_costs
    assert lifetime.prior_unknown is False


def test_recorded_payment_on_as_of_is_counted_and_replaces_its_matching_row() -> None:
    schedule = _schedule(_terms(principal_original=_money(30_000), term_months=3))
    second = schedule.rows[1]
    payment = _recorded(
        date(2026, 3, 1),
        principal=9_000,
        interest=500,
        costs=100,
        overpayment=400,
    )
    lifetime = summarize_lifetime(
        schedule,
        recorded_payments=(payment,),
        coverage_start=date(2026, 1, 1),
    )
    assert second.date == schedule.as_of == date(2026, 3, 1)
    assert lifetime.recorded_count == 1
    assert lifetime.recorded_start == lifetime.recorded_end == date(2026, 3, 1)
    assert lifetime.recorded_total == _money(10_000)
    assert lifetime.recorded_principal == _money(9_000)
    assert lifetime.recorded_interest == _money(500)
    assert lifetime.recorded_costs == _money(100)
    assert lifetime.recorded_overpayment == _money(400)
    expected_estimated = sum(
        row.installment_total.amount_minor for row in schedule.rows if row.date != second.date
    )
    assert lifetime.estimated_total == _money(expected_estimated)
    assert lifetime.lifetime_interest == _money(
        500 + sum(row.interest.amount_minor for row in schedule.rows if row.date != second.date)
    )
    assert lifetime.lifetime_paid == lifetime.recorded_total + lifetime.estimated_total


@pytest.mark.parametrize("kind", [LoanPaymentKind.INSTALLMENT, LoanPaymentKind.OVERPAYMENT])
def test_future_recorded_payments_are_excluded(kind: LoanPaymentKind) -> None:
    schedule = _schedule(_terms(principal_original=_money(1_200_000), term_months=3))
    payment = _recorded(
        date(2026, 4, 1),
        kind=kind,
        interest=100 if kind is LoanPaymentKind.INSTALLMENT else 0,
        costs=50 if kind is LoanPaymentKind.INSTALLMENT else 0,
        principal=1_000 if kind is LoanPaymentKind.INSTALLMENT else 0,
        overpayment=500,
    )
    lifetime = summarize_lifetime(
        schedule, recorded_payments=(payment,), coverage_start=date(2026, 1, 1)
    )
    assert lifetime.recorded_count == 0
    assert lifetime.recorded_total == _money(0)
    assert lifetime.estimated_total == _money(
        sum(row.installment_total.amount_minor for row in schedule.rows)
    )


def test_full_installment_paid_early_does_not_duplicate_estimated_costs() -> None:
    schedule = _schedule(
        costs=[
            CostPeriod(
                value=PercentOrFixed.fixed_amount(_money(1_000)),
                effective_from=date(2026, 1, 1),
            )
        ],
        as_of=date(2026, 2, 28),
    )
    row = schedule.rows[1]
    payment = _recorded(
        schedule.as_of,
        principal=row.principal.amount_minor,
        interest=row.interest.amount_minor,
        costs=row.costs.amount_minor,
    )
    lifetime = summarize_lifetime(schedule, recorded_payments=(payment,))
    summary = summarize_schedule(schedule, schedule.as_of)

    assert payment.date < row.date
    assert lifetime.recorded_interest == row.interest
    assert lifetime.lifetime_interest == summary.total_interest
    assert lifetime.lifetime_costs == summary.total_costs
    assert lifetime.lifetime_paid == summary.total_paid


@pytest.mark.parametrize("prior_unknown", [True, False])
def test_payment_before_checkpoint_does_not_replace_future_segment(
    prior_unknown: bool,
) -> None:
    checkpoint = date(2026, 2, 15)
    schedule = _schedule(
        anchor=ScheduleAnchor(checkpoint, _money(11_000_000)),
    )
    payment = _recorded(date(2026, 2, 14), principal=10_000, interest=500, costs=250)
    lifetime = summarize_lifetime(
        schedule,
        recorded_payments=[payment],
        coverage_start=checkpoint if prior_unknown else date(2026, 1, 1),
        prior_unknown=prior_unknown,
        checkpoint_dates=[checkpoint],
    )
    summary = summarize_schedule(schedule, schedule.as_of)

    assert lifetime.prior_unknown is prior_unknown
    assert lifetime.estimated_interest == summary.total_interest
    assert lifetime.lifetime_interest == summary.total_interest + payment.interest
    assert lifetime.lifetime_costs == summary.total_costs + payment.costs
