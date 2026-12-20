"""Property tests for the pure FIRE projection engine (F8.2, corrected by F8.19)."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, timedelta
from fractions import Fraction
from math import ceil, floor

from hypothesis import given, settings
from hypothesis import strategies as st

from assetboard.domain.fire import (
    MAX_HORIZON_AGE,
    RATE_HARD_MAX_BP,
    RATE_HARD_MIN_BP,
    SWR_HARD_MAX_BP,
    SWR_HARD_MIN_BP,
    EventKind,
    FireProjectionError,
    ProjectionEvent,
    ProjectionInputs,
    ProjectionLoan,
    Rule,
    project,
)
from assetboard.domain.money import Money


def _half_up(value: Fraction) -> int:
    if value >= 0:
        return floor(value + Fraction(1, 2))
    return ceil(value - Fraction(1, 2))


@st.composite
def _projection_inputs(
    draw: st.DrawFn,
    *,
    zero_rates: bool = False,
    with_overrides: bool = True,
    with_events: bool = True,
) -> ProjectionInputs:
    start_year = draw(st.integers(min_value=2000, max_value=2090))
    age = draw(st.integers(min_value=18, max_value=69))
    birth_year = start_year - age
    horizon_age = age + draw(st.integers(min_value=1, max_value=MAX_HORIZON_AGE - age))
    stop_working_age = age + draw(st.integers(min_value=0, max_value=50))
    last_year = birth_year + horizon_age

    if zero_rates:
        inflation_bp = 0
        real_return_bp = 0
        income_growth_bp = 0
        rule = Rule.RETURNS_COVER_EXPENSES
        swr_bp = None
    else:
        inflation_bp = draw(st.integers(RATE_HARD_MIN_BP, RATE_HARD_MAX_BP))
        real_return_bp = draw(st.integers(RATE_HARD_MIN_BP, RATE_HARD_MAX_BP))
        income_growth_bp = draw(st.integers(RATE_HARD_MIN_BP, RATE_HARD_MAX_BP))
        rule = draw(st.sampled_from([Rule.RETURNS_COVER_EXPENSES, Rule.SWR, Rule.LASTS_TO_HORIZON]))
        swr_bp = draw(st.integers(SWR_HARD_MIN_BP, SWR_HARD_MAX_BP)) if rule is Rule.SWR else None

    events: list[ProjectionEvent] = []
    if with_overrides:
        years = draw(
            st.lists(
                st.integers(min_value=start_year + 1, max_value=last_year),
                max_size=4,
                unique=True,
            )
        )
        events.extend(
            ProjectionEvent(
                year,
                EventKind.SAVING_OVERRIDE,
                Money(draw(st.integers(-1_000_000_000, 1_000_000_000)), "EUR"),
            )
            for year in years
        )
    if with_events:
        rows = draw(
            st.lists(
                st.tuples(
                    st.integers(min_value=start_year, max_value=last_year),
                    st.sampled_from([EventKind.CASH, EventKind.INCOME_CHANGE]),
                    st.integers(-1_000_000_000, 1_000_000_000),
                ),
                max_size=4,
            )
        )
        events.extend(
            ProjectionEvent(year, kind, Money(amount, "EUR")) for year, kind, amount in rows
        )
        # A negative expense change could make the effective expense line negative, which is a
        # projection error by design. Positive changes keep this generator on the valid path.
        expense_rows = draw(
            st.lists(
                st.tuples(
                    st.integers(min_value=start_year, max_value=last_year),
                    st.integers(0, 1_000_000_000),
                ),
                max_size=4,
            )
        )
        events.extend(
            ProjectionEvent(year, EventKind.EXPENSE_CHANGE, Money(amount, "EUR"))
            for year, amount in expense_rows
        )

    return ProjectionInputs(
        currency="EUR",
        birth_year=birth_year,
        start_year=start_year,
        horizon_age=horizon_age,
        stop_working_age=stop_working_age,
        inflation_bp=inflation_bp,
        real_return_bp=real_return_bp,
        income_growth_bp=income_growth_bp,
        rule=rule,
        swr_bp=swr_bp,
        start_income=Money(draw(st.integers(0, 1_000_000_000)), "EUR"),
        start_expenses=Money(draw(st.integers(0, 1_000_000_000)), "EUR"),
        start_portfolio=Money(draw(st.integers(0, 1_000_000_000)), "EUR"),
        events=tuple(events),
    )


@st.composite
def _with_negative_expense_change(draw: st.DrawFn) -> ProjectionInputs:
    """A valid plan plus one signed expense change, so the effective line may cross zero."""
    inputs = draw(_projection_inputs(with_overrides=False, with_events=False))
    last_year = inputs.birth_year + inputs.horizon_age
    year = draw(st.integers(min_value=inputs.start_year, max_value=last_year))
    amount = draw(st.integers(min_value=-1_000_000_000, max_value=0))
    return replace(
        inputs,
        events=(ProjectionEvent(year, EventKind.EXPENSE_CHANGE, Money(amount, "EUR")),),
    )


@settings(max_examples=50, deadline=None)
@given(inputs=_with_negative_expense_change())
def test_a_negative_expense_line_is_an_error_and_never_a_negative_row(
    inputs: ProjectionInputs,
) -> None:
    try:
        result = project(inputs)
    except FireProjectionError as error:
        assert error.code == "expenses_negative"
        assert error.year is not None
        assert inputs.start_year <= error.year <= inputs.birth_year + inputs.horizon_age
        return
    assert all(row.expenses.amount_minor >= 0 for row in result.rows)
    assert not any(row.is_fire and row.expenses.amount_minor < 0 for row in result.rows)


@settings(max_examples=50, deadline=None)
@given(inputs=_projection_inputs(zero_rates=True, with_events=False))
def test_zero_return_and_inflation_equals_start_plus_cumulative_savings(
    inputs: ProjectionInputs,
) -> None:
    result = project(inputs)
    start = inputs.start_portfolio.amount_minor
    running = start
    for row in result.rows:
        assert row.gain.amount_minor == 0
        running += row.net.amount_minor
        assert row.net_worth.amount_minor == running


@settings(max_examples=50, deadline=None)
@given(
    inputs=_projection_inputs(with_overrides=False, with_events=False),
    elapsed_days=st.integers(0, 364),
)
def test_without_events_or_overrides_the_compounding_recurrence_holds(
    inputs: ProjectionInputs, elapsed_days: int
) -> None:
    new_year = date(inputs.start_year, 1, 1)
    year_length = (date(inputs.start_year + 1, 1, 1) - new_year).days
    result = project(replace(inputs, valuation_date=new_year + timedelta(days=elapsed_days)))
    gain_rate = (
        Fraction(10_000 + inputs.inflation_bp, 10_000)
        * Fraction(10_000 + inputs.real_return_bp, 10_000)
        - 1
    )
    opening = inputs.start_portfolio
    for row in result.rows:
        duration = (
            Fraction(year_length - elapsed_days, year_length)
            if row.year == inputs.start_year
            else 1
        )
        assert row.net == row.income - row.expenses
        assert row.gain.amount_minor == _half_up(
            Fraction(opening.amount_minor) * gain_rate * duration
        )
        assert row.net_worth == opening + row.net + row.gain
        opening = row.net_worth


@settings(max_examples=50, deadline=None)
@given(inputs=_projection_inputs())
def test_nominal_fire_metrics_follow_the_fire_row(inputs: ProjectionInputs) -> None:
    result = project(inputs)
    if inputs.rule is Rule.LASTS_TO_HORIZON:
        assert result.fire_number is None
        assert result.plan_progress_bp is None
        if result.fire_index is not None:
            assert result.rows[result.fire_index].is_fire
        return
    if result.fire_index is None:
        assert result.fire_number is None
        assert result.plan_progress_bp is None
        return
    fire_row = result.rows[result.fire_index]
    rate_bp = inputs.swr_bp if inputs.rule is Rule.SWR else inputs.real_return_bp
    if rate_bp is not None and rate_bp > 0:
        assert result.fire_number == Money(
            _half_up(Fraction(fire_row.expenses.amount_minor * 10_000, rate_bp)), "EUR"
        )
    else:
        assert result.fire_number is None
    if rate_bp is not None and rate_bp > 0 and fire_row.expenses.amount_minor > 0:
        expected_progress = _half_up(
            Fraction(inputs.start_portfolio.amount_minor * rate_bp)
            / Fraction(fire_row.expenses.amount_minor)
        )
        assert result.plan_progress_bp == expected_progress
        assert expected_progress >= 0
    else:
        assert result.plan_progress_bp is None


@settings(max_examples=50, deadline=None)
@given(inputs=_projection_inputs(with_overrides=False, with_events=False))
def test_an_included_loan_never_increases_expenses_and_drops_at_payoff(
    inputs: ProjectionInputs,
) -> None:
    annual = 1_000_000
    payoff_year = inputs.start_year + 2
    # Zero inflation keeps the living baseline flat, so an active included loan adds exactly its
    # fixed payment before payoff and leaves only the reduced baseline after it.
    loaned = replace(
        inputs,
        inflation_bp=0,
        start_expenses=Money(max(inputs.start_expenses.amount_minor, 5_000_000), "EUR"),
        loans=(ProjectionLoan(Money(annual, "EUR"), payoff_year, True),),
    )
    before = project(replace(loaned, loans=()))
    after = project(loaned)
    for plain, with_loan in zip(before.rows, after.rows, strict=True):
        if with_loan.year < payoff_year:
            assert with_loan.expenses == plain.expenses
            assert with_loan.loan_payment == Money(annual, "EUR")
        else:
            assert with_loan.expenses.amount_minor == plain.expenses.amount_minor - annual
            assert with_loan.loan_payment == Money(0, "EUR")


@settings(max_examples=50, deadline=None)
@given(inputs=_projection_inputs(with_overrides=False, with_events=False))
def test_a_fixed_loan_payment_is_a_constant_nominal_component_until_payoff(
    inputs: ProjectionInputs,
) -> None:
    annual = 1_000_000
    payoff_year = inputs.start_year + 2
    entered = inputs.start_expenses.amount_minor + annual
    loaned = replace(
        inputs,
        start_expenses=Money(entered, "EUR"),
        loans=(ProjectionLoan(Money(annual, "EUR"), payoff_year, True),),
    )
    # The comparison is the same projection without the loan and with the living baseline the
    # loan leaves behind; its inflation is arbitrary, including negative rates.
    living_only = replace(
        inputs,
        start_expenses=Money(entered - annual, "EUR"),
        loans=(),
    )
    with_loan_result = project(loaned)
    living_result = project(living_only)
    for row, living in zip(with_loan_result.rows, living_result.rows, strict=True):
        if row.year < payoff_year:
            assert row.expenses == living.expenses + Money(annual, "EUR")
            assert row.loan_payment == Money(annual, "EUR")
        else:
            assert row.expenses == living.expenses
            assert row.loan_payment == Money(0, "EUR")


@settings(max_examples=50, deadline=None)
@given(inputs=_projection_inputs())
def test_an_ignored_loan_only_changes_loan_payment_reporting(
    inputs: ProjectionInputs,
) -> None:
    annual = 1_000_000
    payoff_year = inputs.start_year + 2
    ignored = replace(
        inputs,
        loans=(ProjectionLoan(Money(annual, "EUR"), payoff_year, False),),
    )
    plain = project(inputs)
    result = project(ignored)
    for base_row, row in zip(plain.rows, result.rows, strict=True):
        assert row.expenses == base_row.expenses
        assert row.net == base_row.net
        assert row.net_worth == base_row.net_worth
        assert row.loan_payment == Money(annual, "EUR")
