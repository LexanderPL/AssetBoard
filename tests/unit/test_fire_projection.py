"""Golden and edge tests for the pure FIRE projection engine (F8.2, corrected by F8.19).

The oracle below is a literal transcription of the formulas in docs/specs/M8-fire-planner-v2.md
using exact ``Fraction`` values and its own half-up helper. It deliberately does not import or
call any helper from the engine, so a rounding or recurrence mistake in the engine shows up as a
row-by-row mismatch.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import replace
from datetime import date
from fractions import Fraction
from math import ceil, floor
from typing import Any, cast, get_type_hints

import pytest

from assetboard.domain.fire import (
    MAX_YEAR,
    EventKind,
    FireProjectionError,
    Projection,
    ProjectionEvent,
    ProjectionInputs,
    ProjectionLoan,
    ProjectionRow,
    Rule,
    project,
)
from assetboard.domain.money import Money
from assetboard.domain.transactions import MAX_AMOUNT_MINOR


def _eur(minor: int) -> Money:
    return Money(minor, "EUR")


def _half_up(value: Fraction) -> int:
    """Round half away from zero, the projection's one rounding rule."""
    if value >= 0:
        return floor(value + Fraction(1, 2))
    return ceil(value - Fraction(1, 2))


def _oracle(inputs: ProjectionInputs) -> Projection:
    current_age = inputs.start_year - inputs.birth_year
    last_year = inputs.birth_year + inputs.horizon_age
    # Exact nominal compounding straight from the definition:
    # (1 + inflation) * (1 + return above inflation) - 1.
    inflation = Fraction(10_000 + inputs.inflation_bp, 10_000)
    growth = Fraction(10_000 + inputs.income_growth_bp, 10_000)
    gain_rate = inflation * Fraction(10_000 + inputs.real_return_bp, 10_000) - 1

    overrides: dict[int, int] = {}
    cash: defaultdict[int, int] = defaultdict(int)
    income_changes: defaultdict[int, int] = defaultdict(int)
    expense_changes: defaultdict[int, int] = defaultdict(int)
    for event in inputs.events:
        amount = event.amount.amount_minor
        if event.kind is EventKind.CASH:
            cash[event.year] += amount
        elif event.kind is EventKind.INCOME_CHANGE:
            income_changes[event.year] += amount
        elif event.kind is EventKind.EXPENSE_CHANGE:
            expense_changes[event.year] += amount
        else:
            overrides[event.year] = amount

    loans = tuple(
        (loan.annual_payment.amount_minor, loan.payoff_year, loan.included)
        for loan in inputs.loans
        if not loan.scheduled_payments
    )
    included_total = sum(amount for amount, _payoff_year, included in loans if included)

    january = date(inputs.start_year, 1, 1)
    december = date(inputs.start_year, 12, 31)
    valuation = inputs.valuation_date or january
    current_period = Fraction(
        december.toordinal() - valuation.toordinal() + 1,
        december.toordinal() - january.toordinal() + 1,
    )

    def build_rows(stop_working_age: int) -> tuple[list[ProjectionRow], list[int]]:
        income_exact = Fraction(inputs.start_income.amount_minor)
        living_exact = Fraction(inputs.start_expenses.amount_minor - included_total)
        rows: list[ProjectionRow] = []
        annual_spending: list[int] = []
        previous_net_worth = inputs.start_portfolio.amount_minor
        for offset, year in enumerate(range(inputs.start_year, last_year + 1)):
            age = year - inputs.birth_year
            if offset > 0:
                if age < stop_working_age:
                    income_exact *= growth
                else:
                    income_exact = Fraction(0)
                living_exact *= inflation
            elif age >= stop_working_age:
                # The first row also has no base income when income stops at the current age.
                income_exact = Fraction(0)

            income = _half_up(income_exact)
            for event_year, amount in income_changes.items():
                if event_year <= year:
                    income += _half_up(Fraction(amount) * growth**offset)
            base_expenses = _half_up(living_exact)
            active_loan_payments = sum(
                amount for amount, payoff_year, included in loans if included and year < payoff_year
            )
            loan_payment = sum(
                amount
                for amount, payoff_year, included in loans
                if not included or year < payoff_year
            )
            base_gross_expenses = base_expenses + active_loan_payments
            expenses = base_gross_expenses
            for event_year, amount in expense_changes.items():
                if event_year <= year:
                    expenses += _half_up(Fraction(amount) * inflation**offset)
            if expenses < 0:
                field = "loans" if base_gross_expenses < 0 else "events"
                raise FireProjectionError(field, "expenses_negative", year=year)

            scheduled = sum(
                payment.amount_minor
                for loan in inputs.loans
                if loan.included
                for payment_year, payment in loan.scheduled_payments
                if payment_year == year
            )
            annual_spending.append(expenses + scheduled)
            period = current_period if offset == 0 else Fraction(1)
            income = _half_up(income * period)
            expenses = _half_up(expenses * period) + scheduled
            loan_payment = _half_up(loan_payment * period) + scheduled
            net = overrides.get(year, income - expenses)
            cash_amount = cash[year]
            gain = _half_up(previous_net_worth * gain_rate * period)
            net_worth = previous_net_worth + net + gain + cash_amount
            rows.append(
                ProjectionRow(
                    year=year,
                    age=age,
                    income=_eur(income),
                    expenses=_eur(expenses),
                    loan_payment=_eur(loan_payment),
                    net=_eur(net),
                    gain=_eur(gain),
                    cash=_eur(cash_amount),
                    net_worth=_eur(net_worth),
                    is_fire=False,
                    income_stopped=age >= stop_working_age,
                )
            )
            previous_net_worth = net_worth
        return rows, annual_spending

    rows, annual_spending = build_rows(inputs.stop_working_age)
    fire_index: int | None = None
    if inputs.rule is Rule.LASTS_TO_HORIZON:
        last_candidate = max(current_age, min(inputs.stop_working_age, inputs.horizon_age - 1))
        for stop_age in range(current_age, last_candidate + 1):
            candidate, _ = build_rows(stop_age)
            fire_offset = stop_age - current_age
            opening = (
                inputs.start_portfolio.amount_minor
                if fire_offset == 0
                else candidate[fire_offset - 1].net_worth.amount_minor
            )
            if opening < 0:
                continue
            if all(row.net_worth.amount_minor >= 0 for row in candidate[fire_offset:]):
                fire_index = fire_offset
                break
    else:
        for offset, expenses in enumerate(annual_spending):
            opening = (
                inputs.start_portfolio.amount_minor
                if offset == 0
                else rows[offset - 1].net_worth.amount_minor
            )
            if opening < 0:
                continue
            if inputs.rule is Rule.SWR:
                assert inputs.swr_bp is not None
                if opening * inputs.swr_bp >= expenses * 10_000:
                    fire_index = offset
                    break
            elif opening * inputs.real_return_bp > expenses * 10_000:
                fire_index = offset
                break
    if fire_index is not None:
        rows[fire_index] = replace(rows[fire_index], is_fire=True)

    fire_row = rows[fire_index] if fire_index is not None else None
    fire_expenses = annual_spending[fire_index] if fire_index is not None else None
    rate_bp = inputs.swr_bp if inputs.rule is Rule.SWR else inputs.real_return_bp
    fire_number: Money | None = None
    if (
        fire_expenses is not None
        and inputs.rule is not Rule.LASTS_TO_HORIZON
        and rate_bp is not None
        and rate_bp > 0
    ):
        fire_number = _eur(_half_up(Fraction(fire_expenses) / Fraction(rate_bp, 10_000)))

    plan_progress: int | None = None
    if (
        fire_expenses is not None
        and inputs.rule is not Rule.LASTS_TO_HORIZON
        and rate_bp is not None
        and rate_bp > 0
        and fire_expenses > 0
    ):
        plan_progress = _half_up(
            Fraction(inputs.start_portfolio.amount_minor * rate_bp) / Fraction(fire_expenses)
        )

    retirement_start = max(0, inputs.stop_working_age - current_age)
    retirement = rows[retirement_start:]
    depletion_age = next((row.age for row in retirement if row.net_worth.amount_minor < 0), None)
    min_after_stop = min((row.net_worth.amount_minor for row in retirement), default=None)

    return Projection(
        inputs=inputs,
        rows=tuple(rows),
        fire_index=fire_index,
        fire_year=inputs.start_year + fire_index if fire_index is not None else None,
        fire_age=current_age + fire_index if fire_index is not None else None,
        years_to_fire=fire_index,
        networth_at_fire=fire_row.net_worth if fire_row is not None else None,
        fire_number=fire_number,
        plan_progress_bp=plan_progress,
        depletion_age=depletion_age,
        min_networth_after_stop=(_eur(min_after_stop) if min_after_stop is not None else None),
    )


_ROW_FIELDS = (
    "year",
    "age",
    "income",
    "expenses",
    "loan_payment",
    "net",
    "gain",
    "cash",
    "net_worth",
    "is_fire",
    "income_stopped",
)
_METRIC_FIELDS = (
    "fire_index",
    "fire_year",
    "fire_age",
    "years_to_fire",
    "networth_at_fire",
    "fire_number",
    "plan_progress_bp",
    "depletion_age",
    "min_networth_after_stop",
)


def _assert_matches_oracle(inputs: ProjectionInputs) -> Projection:
    result = project(inputs)
    expected = _oracle(inputs)
    assert result.inputs == expected.inputs
    assert len(result.rows) == len(expected.rows)
    for got, want in zip(result.rows, expected.rows, strict=True):
        for field in _ROW_FIELDS:
            assert getattr(got, field) == getattr(want, field), (got.year, field)
    for field in _METRIC_FIELDS:
        assert getattr(result, field) == getattr(expected, field), field
    return result


_BASE = ProjectionInputs(
    currency="EUR",
    birth_year=1985,
    start_year=2026,
    horizon_age=90,
    stop_working_age=55,
    inflation_bp=250,
    real_return_bp=500,
    income_growth_bp=300,
    rule=Rule.RETURNS_COVER_EXPENSES,
    swr_bp=None,
    start_income=_eur(6_000_000),
    start_expenses=_eur(4_000_000),
    start_portfolio=_eur(10_000_000),
)


def _variant(**changes: Any) -> ProjectionInputs:
    return replace(_BASE, **changes)


_RETURNS_FIRE = _variant(start_portfolio=_eur(30_000_000))
_G2 = _variant(
    stop_working_age=50,
    real_return_bp=100,
    start_income=_eur(5_000_000),
    start_expenses=_eur(8_000_000),
    start_portfolio=_eur(1_000_000),
)
_G3 = _variant(
    events=tuple(
        ProjectionEvent(
            2027 + index,
            EventKind.SAVING_OVERRIDE,
            _eur(amount),
        )
        for index, amount in enumerate(
            (300_000, 0, -100_000, 400_000, -250_000, 600_000, 150_000, -50_000, 0, 900_000)
        )
    )
)
_G4 = _variant(
    events=(
        ProjectionEvent(2026, EventKind.CASH, _eur(500_000)),
        ProjectionEvent(2026, EventKind.EXPENSE_CHANGE, _eur(-200_000)),
        ProjectionEvent(2030, EventKind.CASH, _eur(-300_000)),
        ProjectionEvent(2032, EventKind.INCOME_CHANGE, _eur(1_200_000)),
        ProjectionEvent(2032, EventKind.INCOME_CHANGE, _eur(300_000)),
        ProjectionEvent(2035, EventKind.EXPENSE_CHANGE, _eur(500_000)),
    )
)
_G5 = _variant(
    rule=Rule.SWR,
    swr_bp=400,
    start_portfolio=_eur(50_000_000),
)
_HORIZON = _variant(
    rule=Rule.LASTS_TO_HORIZON,
    swr_bp=None,
    horizon_age=87,
    stop_working_age=68,
    inflation_bp=0,
    real_return_bp=0,
    income_growth_bp=0,
    start_income=_eur(5_000_000),
    start_expenses=_eur(3_000_000),
    start_portfolio=_eur(10_000_000),
)


@pytest.mark.parametrize(
    "inputs",
    [
        pytest.param(_BASE, id="G1-base-never-fire-under-real-return"),
        pytest.param(_RETURNS_FIRE, id="G1b-returns-cover-fire"),
        pytest.param(_G2, id="G2-never-fire-depletion"),
        pytest.param(_G3, id="G3-first-ten-years-overrides"),
        pytest.param(_G4, id="G4-events"),
        pytest.param(_G5, id="G5-swr"),
        pytest.param(_HORIZON, id="G6-horizon"),
    ],
)
def test_golden_sets_match_the_independent_oracle(inputs: ProjectionInputs) -> None:
    _assert_matches_oracle(inputs)


def test_t0_and_key_metrics_are_hand_checkable() -> None:
    result = project(_RETURNS_FIRE)
    first = result.rows[0]
    assert (first.year, first.age) == (2026, 41)
    assert (first.income.amount_minor, first.expenses.amount_minor, first.net.amount_minor) == (
        6_000_000,
        4_000_000,
        2_000_000,
    )
    # 30,000,000 * ((1.025 * 1.05) - 1) = 30,000,000 * 7.625% = 2,287,500.
    assert first.gain.amount_minor == 2_287_500
    assert first.net_worth.amount_minor == 34_287_500
    assert (result.fire_index, result.fire_year, result.fire_age) == (11, 2037, 52)
    assert result.years_to_fire == 11
    # 5,248,347 / 5% = 104,966,940, using the FIRE row's nominal expenses and real return.
    assert result.fire_number == _eur(104_966_940)
    # 30,000,000 * 5% / 5,248,347 = 28.580...%, the starting portfolio over the FIRE threshold.
    assert result.plan_progress_bp == 2858
    assert result.depletion_age is None
    assert result.rows[-1].year == 2075


def test_horizon_rule_finds_the_earliest_age_where_stopping_income_lasts() -> None:
    result = project(_HORIZON)
    # Working one more year than 68 would also survive; retiring at 41 or 67 would not.
    assert (result.fire_age, result.fire_year, result.years_to_fire) == (68, 2053, 27)
    assert result.fire_index is not None
    assert result.rows[result.fire_index].is_fire
    assert sum(row.is_fire for row in result.rows) == 1
    assert result.networth_at_fire is not None
    assert result.fire_number is None
    assert result.plan_progress_bp is None


def test_horizon_rule_never_fires_after_income_stops() -> None:
    result = project(replace(_HORIZON, stop_working_age=67))
    assert result.fire_index is None
    assert result.fire_age is None
    assert result.fire_number is None
    assert result.plan_progress_bp is None


def test_horizon_rule_does_not_consider_retiring_at_the_horizon() -> None:
    # Retiring at 43 (the horizon year) would leave a positive balance, but the rule stops at the
    # year before the horizon; retiring at 42 runs out of money, so there is no FIRE age.
    result = project(
        _edge(
            rule=Rule.LASTS_TO_HORIZON,
            horizon_age=43,
            stop_working_age=90,
            start_income=_eur(25_000),
            start_expenses=_eur(10_000),
            start_portfolio=_eur(0),
        )
    )
    assert result.fire_index is None
    assert result.fire_age is None


def test_horizon_rule_allows_the_year_before_the_horizon() -> None:
    # Retiring at 42 fails; retiring at 43 (the last candidate, one year before the horizon)
    # succeeds because the salary at 42 is still paid. The candidate bound is inclusive.
    result = _assert_matches_oracle(
        _edge(
            rule=Rule.LASTS_TO_HORIZON,
            horizon_age=44,
            stop_working_age=90,
            start_income=_eur(25_000),
            start_expenses=_eur(10_000),
            start_portfolio=_eur(0),
        )
    )
    assert result.fire_age == 43
    assert result.fire_index is not None
    # The table keeps the configured income-stop age, so the FIRE row still shows its salary.
    assert result.rows[result.fire_index].income == _eur(25_000)


def test_horizon_rule_tests_today_when_income_already_stopped() -> None:
    # Base income already stopped, so today is the only candidate; a portfolio that lasts from
    # today is independent now.
    result = project(
        replace(
            _HORIZON,
            stop_working_age=40,
            start_portfolio=_eur(200_000_000),
        )
    )
    assert result.rows[-1].net_worth.amount_minor > 0
    assert result.fire_age == 41
    assert result.rows[0].is_fire
    assert result.networth_at_fire is not None
    assert result.fire_number is None
    assert result.plan_progress_bp is None


def test_horizon_rule_keeps_events_and_loans_in_the_candidate_simulation() -> None:
    # The loan payoff drop, the post-retirement saving override and the expense change stay in
    # the candidate simulation; without the drop the plan would not last at 66.
    inputs = replace(
        _HORIZON,
        stop_working_age=67,
        events=(
            ProjectionEvent(2060, EventKind.SAVING_OVERRIDE, _eur(1_000_000)),
            ProjectionEvent(2071, EventKind.EXPENSE_CHANGE, _eur(500_000)),
        ),
        loans=(ProjectionLoan(_eur(1_000_000), 2070, True),),
    )
    result = _assert_matches_oracle(inputs)
    assert result.fire_age == 66
    assert result.rows[-1].net_worth.amount_minor > 0


def test_horizon_rule_counts_zero_at_the_horizon_as_lasting() -> None:
    result = project(
        replace(_HORIZON, horizon_age=86, stop_working_age=67, start_portfolio=_eur(8_000_000))
    )
    assert result.fire_age == 67
    assert result.rows[-1].net_worth == _eur(0)


@pytest.mark.parametrize(("cash_minor", "fire_age"), [(200, 41), (199, None)])
def test_horizon_rule_counts_a_one_time_cash_event_and_includes_the_last_year(
    cash_minor: int, fire_age: int | None
) -> None:
    result = project(
        _edge(
            rule=Rule.LASTS_TO_HORIZON,
            horizon_age=43,
            stop_working_age=41,
            valuation_date=date(2026, 12, 31),
            events=(
                ProjectionEvent(2026, EventKind.CASH, _eur(cash_minor)),
                ProjectionEvent(2027, EventKind.EXPENSE_CHANGE, _eur(100)),
            ),
        )
    )
    # The 2026 receipt funds €1 in 2027 and €1 in 2028. It must not be replayed.
    assert [row.net_worth for row in result.rows] == [
        _eur(cash_minor),
        _eur(cash_minor - 100),
        _eur(cash_minor - 200),
    ]
    assert result.fire_age == fire_age


def test_horizon_rule_tests_income_stopping_at_the_candidate_not_the_plan_path() -> None:
    # The full plan (income to 68) survives to the horizon, but retiring at 41 does not; a rule
    # that checked the full plan's path would wrongly fire at the current age.
    result = project(_HORIZON)
    assert result.fire_age == 68
    assert not result.rows[0].is_fire


def test_horizon_rule_validates_without_a_withdrawal_rate() -> None:
    result = project(
        _edge(
            rule=Rule.LASTS_TO_HORIZON,
            horizon_age=43,
            stop_working_age=42,
            start_expenses=_eur(0),
            start_portfolio=_eur(0),
        )
    )
    assert result.fire_age == 41
    assert result.fire_number is None
    assert result.plan_progress_bp is None


def test_oracle_agrees_when_income_stops_in_the_current_year() -> None:
    inputs = _edge(
        rule=Rule.LASTS_TO_HORIZON,
        horizon_age=43,
        stop_working_age=41,
        start_income=_eur(100_000),
        start_expenses=_eur(50_000),
        start_portfolio=_eur(0),
    )
    result = _assert_matches_oracle(inputs)
    assert result.rows[0].income == _eur(0)
    assert result.fire_index is None


def test_the_gain_compounds_inflation_and_real_return_exactly() -> None:
    result = project(_variant(start_portfolio=_eur(10_000_000)))
    # 10,000,000 * ((1.025 * 1.05) - 1) = 762,500, not the additive 10,000,000 * 7.5%.
    assert result.rows[0].gain == _eur(762_500)
    assert result.rows[0].gain != _eur(750_000)


def test_returns_cover_uses_the_real_return_not_the_nominal_gain() -> None:
    # The nominal gain (15.5%) covers 100,000 on a 1,000,000 portfolio, but the return above
    # inflation (5%) does not: the plan has not preserved its real capital, so this is not FIRE.
    nominal_only = _edge(
        horizon_age=43,
        inflation_bp=1_000,
        real_return_bp=500,
        start_expenses=_eur(100_000),
        start_portfolio=_eur(1_000_000),
    )
    result = project(nominal_only)
    assert result.rows[0].gain == _eur(155_000)
    assert not result.rows[0].is_fire
    assert result.fire_index != 0

    # With a 2,500,000 portfolio the real return alone covers the same expenses.
    real_cover = replace(nominal_only, start_portfolio=_eur(2_500_000))
    assert project(real_cover).rows[0].is_fire


def _edge(**changes: Any) -> ProjectionInputs:
    return replace(
        ProjectionInputs(
            currency="EUR",
            birth_year=1985,
            start_year=2026,
            horizon_age=50,
            stop_working_age=60,
            inflation_bp=0,
            real_return_bp=0,
            income_growth_bp=0,
            rule=Rule.RETURNS_COVER_EXPENSES,
            swr_bp=None,
            start_income=_eur(0),
            start_expenses=_eur(0),
            start_portfolio=_eur(0),
        ),
        **changes,
    )


def test_first_row_net_is_saving_and_cash_starts_earning_next_year() -> None:
    inputs = _edge(
        horizon_age=43,
        real_return_bp=1_000,
        start_income=_eur(500_000),
        start_expenses=_eur(500_000),
        start_portfolio=_eur(1_000_000),
        events=(ProjectionEvent(2026, EventKind.CASH, _eur(100_000)),),
    )
    result = project(inputs)
    first, second = result.rows[:2]
    assert first.net == _eur(0)
    assert first.gain == _eur(100_000)
    assert first.cash == _eur(100_000)
    assert first.net_worth == _eur(1_200_000)
    # The cash added after the gain earns only from the following year.
    assert second.gain == _eur(120_000)
    assert second.net_worth == _eur(1_320_000)


def test_every_row_keeps_the_net_worth_recurrence() -> None:
    result = project(_G4)
    previous = result.inputs.start_portfolio
    for row in result.rows:
        assert row.net_worth == previous + row.net + row.gain + row.cash
        previous = row.net_worth


@pytest.mark.parametrize(
    ("valuation_date", "income", "expenses", "net", "gain", "loan_payment"),
    [
        (date(2024, 1, 1), 73_200, 36_600, 36_600, 11_346, 3_660),
        (date(2024, 2, 29), 61_400, 30_700, 30_700, 9_517, 3_070),
        (date(2026, 12, 31), 201, 100, 101, 31, 10),
    ],
)
def test_first_row_prorates_recurring_amounts_and_gain_but_keeps_cash_whole(
    valuation_date: date, income: int, expenses: int, net: int, gain: int, loan_payment: int
) -> None:
    year = valuation_date.year
    inputs = _edge(
        start_year=year,
        valuation_date=valuation_date,
        inflation_bp=500,
        real_return_bp=1_000,
        start_income=_eur(65_880),
        start_expenses=_eur(29_280),
        start_portfolio=_eur(73_200),
        events=(
            ProjectionEvent(year, EventKind.INCOME_CHANGE, _eur(7_320)),
            ProjectionEvent(year, EventKind.EXPENSE_CHANGE, _eur(7_320)),
            ProjectionEvent(year, EventKind.CASH, _eur(44)),
        ),
        loans=(ProjectionLoan(_eur(3_660), year + 2),),
    )
    projection = _assert_matches_oracle(inputs)
    first, second = projection.rows[:2]
    assert (first.income, first.expenses, first.net, first.gain) == tuple(
        _eur(amount) for amount in (income, expenses, net, gain)
    )
    assert first.cash == _eur(44)
    assert first.net_worth == _eur(73_200 + net + gain + 44)
    assert first.loan_payment == _eur(loan_payment)
    assert second.income == _eur(73_200)
    assert second.expenses == _eur(38_247)
    assert second.cash == _eur(0)


def test_horizon_rule_requires_first_period_expenses_to_retire_today() -> None:
    inputs = _edge(
        birth_year=1986,
        valuation_date=date(2026, 12, 31),
        horizon_age=90,
        stop_working_age=41,
        rule=Rule.LASTS_TO_HORIZON,
        start_income=_eur(200_000),
        start_expenses=_eur(100_000),
        start_portfolio=_eur(5_000_000),
    )
    work_to_next_year = _assert_matches_oracle(inputs)
    assert work_to_next_year.fire_age == 41
    assert work_to_next_year.rows[0].income == _eur(548)
    assert work_to_next_year.rows[0].expenses == _eur(274)
    assert work_to_next_year.rows[-1].age == 90
    assert work_to_next_year.rows[-1].net_worth == _eur(274)

    retire_today = _assert_matches_oracle(replace(inputs, stop_working_age=40))
    assert retire_today.fire_age is None
    assert retire_today.rows[0].income == _eur(0)
    assert retire_today.rows[0].income_stopped
    assert retire_today.rows[-1].net_worth == _eur(-274)

    exactly_funded = _assert_matches_oracle(
        replace(inputs, stop_working_age=40, start_portfolio=_eur(5_000_274))
    )
    assert exactly_funded.fire_age == 40
    assert exactly_funded.rows[-1].net_worth == _eur(0)


@pytest.mark.parametrize(
    ("rule", "swr_bp", "fire_number"),
    [
        (Rule.SWR, 400, 912_500),
        (Rule.RETURNS_COVER_EXPENSES, None, 730_000),
    ],
)
def test_rate_rules_keep_the_full_year_expense_threshold(
    rule: Rule, swr_bp: int | None, fire_number: int
) -> None:
    inputs = _edge(
        valuation_date=date(2026, 12, 31),
        start_expenses=_eur(36_500),
        start_portfolio=_eur(10_000),
        real_return_bp=500,
        rule=rule,
        swr_bp=swr_bp,
    )
    low_balance = _assert_matches_oracle(inputs)
    assert low_balance.rows[0].expenses == _eur(100)
    assert low_balance.fire_index is None

    funded = _assert_matches_oracle(replace(inputs, start_portfolio=_eur(1_000_000)))
    assert funded.fire_index == 0
    assert funded.fire_number == _eur(fire_number)


def test_an_override_replaces_the_net_line_but_keeps_cash_and_shown_series() -> None:
    inputs = _edge(
        horizon_age=43,
        start_income=_eur(100_000),
        start_expenses=_eur(40_000),
        start_portfolio=_eur(1_000_000),
        events=(
            ProjectionEvent(2027, EventKind.SAVING_OVERRIDE, _eur(0)),
            ProjectionEvent(2028, EventKind.SAVING_OVERRIDE, _eur(-200_000)),
            ProjectionEvent(2027, EventKind.CASH, _eur(50_000)),
        ),
    )
    result = project(inputs)
    zero_override, negative_override = result.rows[1], result.rows[2]
    assert (zero_override.income, zero_override.expenses) == (_eur(100_000), _eur(40_000))
    assert zero_override.net == _eur(0)
    assert zero_override.cash == _eur(50_000)
    assert zero_override.net_worth == _eur(1_110_000)
    assert (negative_override.income, negative_override.expenses) == (
        _eur(100_000),
        _eur(40_000),
    )
    assert negative_override.net == _eur(-200_000)
    assert negative_override.net_worth == _eur(910_000)


def test_event_changes_are_inflated_from_the_start_year_and_start_at_their_year() -> None:
    inputs = _edge(
        horizon_age=46,
        inflation_bp=1_000,
        income_growth_bp=2_000,
        start_income=_eur(100_000),
        start_expenses=_eur(100_000),
        events=(
            ProjectionEvent(2028, EventKind.EXPENSE_CHANGE, _eur(10_000)),
            ProjectionEvent(2030, EventKind.INCOME_CHANGE, _eur(5_000)),
        ),
    )
    rows = project(inputs).rows
    # 2027 (t=1): no event yet; both series have grown once.
    assert rows[1].income == _eur(120_000)
    assert rows[1].expenses == _eur(110_000)
    # The 2028 expense change is start-year money, so at t=2 it is 10,000 * 1.1^2.
    assert rows[2].expenses == _eur(121_000 + 12_100)
    assert rows[3].expenses == _eur(133_100 + 13_310)
    assert rows[3].income == _eur(172_800)
    # The 2030 income change is start-year money too: 5,000 * 1.2^4.
    assert rows[4].income == _eur(207_360 + 10_368)
    assert rows[4].expenses == _eur(146_410 + 14_641)


def test_same_kind_and_year_events_are_summed_before_the_single_rounding() -> None:
    inputs = _edge(
        horizon_age=43,
        inflation_bp=5_000,
        events=(
            ProjectionEvent(2027, EventKind.EXPENSE_CHANGE, _eur(1)),
            ProjectionEvent(2027, EventKind.EXPENSE_CHANGE, _eur(1)),
        ),
    )
    # Summed first: round(2 * 1.5) = 3. Rounding separately would give 2 + 2 = 4.
    assert project(inputs).rows[1].expenses == _eur(3)


def test_different_event_years_are_inflated_and_rounded_separately() -> None:
    inputs = _edge(
        horizon_age=44,
        inflation_bp=5_000,
        events=(
            ProjectionEvent(2027, EventKind.EXPENSE_CHANGE, _eur(1)),
            ProjectionEvent(2028, EventKind.EXPENSE_CHANGE, _eur(1)),
        ),
    )
    # At t=2 each year's amount is round(1 * 1.5^2) = 2, so the total is 4. Summing the
    # two event years first would give round(2 * 1.5^2) = 5.
    assert project(inputs).rows[2].expenses == _eur(4)


def test_income_changes_continue_after_the_salary_stop() -> None:
    inputs = _edge(
        horizon_age=45,
        stop_working_age=42,
        start_income=_eur(100_000),
        events=(ProjectionEvent(2027, EventKind.INCOME_CHANGE, _eur(10_000)),),
    )
    rows = project(inputs).rows
    assert rows[0].income == _eur(100_000)
    assert not rows[0].income_stopped
    assert rows[1].income == _eur(10_000)
    assert rows[1].income_stopped
    assert rows[2].income == _eur(10_000)
    assert rows[2].income_stopped


def test_start_year_income_is_zero_when_the_salary_stops_at_the_current_age() -> None:
    inputs = _edge(horizon_age=43, stop_working_age=41, start_income=_eur(100_000))
    rows = project(inputs).rows
    # v2: income is paid only while age < stop age, including the current row.
    assert rows[0].income == _eur(0)
    assert rows[0].income_stopped
    assert rows[1].income == _eur(0)
    assert rows[1].income_stopped


def test_negative_overrides_are_not_clamped_and_expense_changes_stay_non_negative() -> None:
    inputs = _edge(
        horizon_age=43,
        start_income=_eur(100_000),
        start_expenses=_eur(50_000),
        events=(
            ProjectionEvent(2027, EventKind.SAVING_OVERRIDE, _eur(-300_000)),
            ProjectionEvent(2026, EventKind.EXPENSE_CHANGE, _eur(-20_000)),
        ),
    )
    rows = project(inputs).rows
    assert rows[0].expenses == _eur(30_000)
    assert rows[1].expenses == _eur(30_000)
    assert rows[1].income == _eur(100_000)
    assert rows[1].net == _eur(-300_000)


def test_a_negative_expense_line_raises_with_the_row_year() -> None:
    from_change = _edge(
        horizon_age=43,
        start_expenses=_eur(100_000),
        events=(ProjectionEvent(2026, EventKind.EXPENSE_CHANGE, _eur(-200_000)),),
    )
    with pytest.raises(FireProjectionError) as error:
        project(from_change)
    assert (error.value.field, error.value.code, error.value.year) == (
        "events",
        "expenses_negative",
        2026,
    )

    from_loan = _edge(
        horizon_age=43,
        start_expenses=_eur(100_000),
        start_portfolio=_eur(0),
        loans=(ProjectionLoan(_eur(150_000), 2026, True),),
    )
    with pytest.raises(FireProjectionError) as error:
        project(from_loan)
    assert (error.value.field, error.value.code, error.value.year) == (
        "loans",
        "expenses_negative",
        2026,
    )


def test_a_zero_portfolio_with_negative_expenses_cannot_declare_fire() -> None:
    inputs = _edge(
        horizon_age=43,
        start_expenses=_eur(0),
        start_portfolio=_eur(0),
        events=(ProjectionEvent(2026, EventKind.EXPENSE_CHANGE, _eur(-1)),),
    )
    with pytest.raises(FireProjectionError) as error:
        project(inputs)
    assert error.value.code == "expenses_negative"
    assert error.value.year == 2026


def test_returns_rule_uses_strictly_greater_and_the_previous_net_worth() -> None:
    inputs = _edge(
        horizon_age=43,
        real_return_bp=1_000,
        start_income=_eur(100_000),
        start_expenses=_eur(100_000),
        start_portfolio=_eur(1_000_000),
    )
    result = project(inputs)
    # At t=0 the opening portfolio's real return equals expenses exactly: 1,000,000 * 10% is
    # not strictly greater than 100,000, so the strict comparison does not fire.
    assert not result.rows[0].is_fire
    # At t=1 the opening balance is 1,100,000, so its real return (110,000) is strictly above
    # expenses.
    assert result.rows[1].is_fire
    assert result.fire_index == 1
    # Progress uses the FIRE row's threshold (100,000 / 10% = 1,000,000), not closing wealth.
    assert result.fire_number == _eur(1_000_000)
    assert result.plan_progress_bp == 10_000

    # A strict overshoot at t=0 fires now and reports above 100%.
    overshoot = project(
        _edge(
            horizon_age=43,
            real_return_bp=1_000,
            start_expenses=_eur(100_000),
            start_portfolio=_eur(1_050_000),
        )
    )
    assert overshoot.fire_index == 0
    assert overshoot.plan_progress_bp == 10_500
    assert overshoot.fire_number == _eur(1_000_000)


def test_swr_rule_is_inclusive_and_uses_the_previous_net_worth() -> None:
    boundary = _edge(
        horizon_age=43,
        rule=Rule.SWR,
        swr_bp=400,
        start_expenses=_eur(40_000),
        start_portfolio=_eur(1_000_000),
    )
    result = project(boundary)
    # 1,000,000 * 400 == 40,000 * 10,000 exactly: the >= boundary fires at t=0 and progress is
    # exactly 100%.
    assert result.rows[0].is_fire
    assert result.fire_index == 0
    assert result.fire_number == _eur(1_000_000)
    assert result.plan_progress_bp == 10_000

    later = _edge(
        horizon_age=44,
        rule=Rule.SWR,
        swr_bp=400,
        real_return_bp=500,
        start_income=_eur(40_000),
        start_expenses=_eur(40_000),
        start_portfolio=_eur(900_000),
    )
    result = project(later)
    assert [row.is_fire for row in result.rows] == [False, False, False, True]
    # t=2 used the previous row's 992,250 opening and rounded 49,612.5 half up to 49,613.
    assert result.rows[2].gain == _eur(49_613)
    assert result.fire_index == 3


def test_negative_opening_net_worth_blocks_the_fire_predicate() -> None:
    inputs = _edge(
        horizon_age=45,
        real_return_bp=500,
        start_expenses=_eur(10_000),
        start_portfolio=_eur(100_000),
        events=(ProjectionEvent(2027, EventKind.SAVING_OVERRIDE, _eur(-200_000)),),
    )
    result = project(inputs)
    # First-year expenses use 10,000 and gain adds 5,000. The second year earns
    # 5% on that closing balance and applies the -200,000 override.
    assert result.rows[0].net_worth == _eur(95_000)
    assert result.rows[1].net_worth == _eur(-100_250)
    # The return on a negative opening balance cannot cover positive expenses.
    assert not result.rows[2].is_fire
    assert result.fire_index is None


def test_fire_can_happen_at_the_horizon() -> None:
    inputs = _edge(
        horizon_age=43,
        rule=Rule.SWR,
        swr_bp=400,
        real_return_bp=1_000,
        start_income=_eur(40_000),
        start_expenses=_eur(40_000),
        start_portfolio=_eur(900_000),
    )
    result = project(inputs)
    assert result.fire_index == 2
    assert (result.fire_year, result.fire_age, result.years_to_fire) == (2028, 43, 2)
    assert result.rows[-1].is_fire


def test_cash_does_not_enter_the_fire_predicate_in_its_event_year() -> None:
    inputs = _edge(
        horizon_age=43,
        real_return_bp=1_000,
        start_expenses=_eur(50_000),
        events=(ProjectionEvent(2026, EventKind.CASH, _eur(1_000_000)),),
    )
    result = project(inputs)
    # If cash were added before the gain, t=0 would fire with a 100,000 gain.
    assert result.rows[0].gain == _eur(0)
    assert not result.rows[0].is_fire
    # The receipt, less this year's 50,000 expenses, earns from the next year.
    assert result.rows[1].gain == _eur(95_000)
    assert result.rows[1].is_fire


def test_never_fire_leaves_every_fire_metric_undefined() -> None:
    result = project(_G2)
    assert result.fire_index is None
    assert result.fire_year is None
    assert result.fire_age is None
    assert result.years_to_fire is None
    assert result.networth_at_fire is None
    assert result.fire_number is None
    assert result.plan_progress_bp is None
    assert result.depletion_age == 50
    assert result.min_networth_after_stop is not None


def test_fire_number_needs_a_fire_row_and_a_positive_rate() -> None:
    no_gain = _edge(horizon_age=43, start_expenses=_eur(100_000))
    result = project(no_gain)
    assert result.fire_number is None
    assert result.plan_progress_bp is None

    # A zero real return can never cover a positive expense line, so there is no FIRE row and
    # therefore no FIRE number, even with a positive portfolio.
    zero_return = _edge(
        horizon_age=43,
        real_return_bp=0,
        start_expenses=_eur(0),
        start_portfolio=_eur(1_000_000),
    )
    result = project(zero_return)
    assert result.fire_index is None
    assert result.fire_number is None
    assert result.plan_progress_bp is None


def test_zero_expenses_with_a_positive_rate_give_a_zero_fire_number() -> None:
    swr_zero = _edge(
        horizon_age=43,
        rule=Rule.SWR,
        swr_bp=400,
        start_expenses=_eur(0),
    )
    result = project(swr_zero)
    assert result.fire_index == 0
    assert result.fire_number == _eur(0)
    # The FIRE number is zero, so progress has no positive threshold.
    assert result.plan_progress_bp is None

    returns_zero = _edge(
        horizon_age=43,
        real_return_bp=1_000,
        start_expenses=_eur(0),
        start_portfolio=_eur(1_000_000),
    )
    result = project(returns_zero)
    assert result.fire_index == 0
    assert result.fire_number == _eur(0)


def test_a_negative_expense_line_is_never_a_fire_row_even_under_swr() -> None:
    inputs = _edge(
        horizon_age=43,
        rule=Rule.SWR,
        swr_bp=400,
        start_expenses=_eur(100_000),
        start_portfolio=_eur(1_000_000),
        events=(ProjectionEvent(2026, EventKind.EXPENSE_CHANGE, _eur(-500_000)),),
    )
    with pytest.raises(FireProjectionError) as error:
        project(inputs)
    assert (error.value.code, error.value.year) == ("expenses_negative", 2026)


def test_plan_progress_uses_the_fire_number_threshold_not_closing_wealth() -> None:
    result = project(_RETURNS_FIRE)
    assert result.networth_at_fire is not None
    assert result.fire_number is not None
    assert result.fire_index is not None
    fire_row = result.rows[result.fire_index]
    assert result.plan_progress_bp == _half_up(
        Fraction(_RETURNS_FIRE.start_portfolio.amount_minor * _RETURNS_FIRE.real_return_bp)
        / Fraction(fire_row.expenses.amount_minor)
    )
    assert result.plan_progress_bp == 2858
    assert result.plan_progress_bp != _half_up(
        Fraction(
            _RETURNS_FIRE.start_portfolio.amount_minor * 10_000,
            result.networth_at_fire.amount_minor,
        )
    )
    assert result.plan_progress_bp != _half_up(
        Fraction(
            result.rows[0].net_worth.amount_minor * 10_000,
            result.networth_at_fire.amount_minor,
        )
    )


def test_swr_progress_at_the_exact_threshold_is_100_percent_issue_492() -> None:
    # €900,000 portfolio, €36,000 expenses, 4% SWR, 3% inflation and 4% real return: the
    # opening portfolio meets the threshold now. The closing balance of €928,080 includes
    # the 7.12% nominal gain and €36,000 in expenses.
    inputs = _edge(
        inflation_bp=300,
        real_return_bp=400,
        rule=Rule.SWR,
        swr_bp=400,
        start_expenses=_eur(3_600_000),
        start_portfolio=_eur(90_000_000),
    )
    result = project(inputs)
    assert result.fire_index == 0
    assert result.rows[0].is_fire
    networth_at_fire = result.networth_at_fire
    assert networth_at_fire is not None
    assert networth_at_fire == _eur(92_808_000)
    assert result.fire_number == _eur(90_000_000)
    assert result.plan_progress_bp == 10_000
    assert result.plan_progress_bp != _half_up(
        Fraction(inputs.start_portfolio.amount_minor * 10_000)
        / Fraction(networth_at_fire.amount_minor)
    )


def test_swr_progress_overshoot_is_above_100_percent() -> None:
    result = project(
        _edge(
            inflation_bp=300,
            real_return_bp=400,
            rule=Rule.SWR,
            swr_bp=400,
            start_expenses=_eur(3_600_000),
            start_portfolio=_eur(100_000_000),
        )
    )
    assert result.fire_index == 0
    assert result.fire_number == _eur(90_000_000)
    # 100,000,000 * 400 / 3,600,000 = 111.111...%, rounded once.
    assert result.plan_progress_bp == 11_111
    assert result.networth_at_fire == _eur(103_520_000)


def test_swr_progress_without_a_crossing_is_undefined() -> None:
    result = project(
        _edge(
            horizon_age=43,
            inflation_bp=300,
            real_return_bp=400,
            rule=Rule.SWR,
            swr_bp=400,
            start_expenses=_eur(3_600_000),
            start_portfolio=_eur(80_000_000),
        )
    )
    assert result.fire_index is None
    assert result.fire_number is None
    assert result.networth_at_fire is None
    assert result.plan_progress_bp is None


def test_swr_progress_uses_the_fire_row_threshold_for_a_future_fire() -> None:
    # FIRE first happens in a later row; progress compares the starting portfolio with that
    # row's nominal threshold (its expenses divided by the SWR), not its closing net worth.
    result = project(
        _edge(
            horizon_age=45,
            inflation_bp=300,
            real_return_bp=500,
            rule=Rule.SWR,
            swr_bp=400,
            start_income=_eur(4_000_000),
            start_expenses=_eur(4_000_000),
            start_portfolio=_eur(90_000_000),
        )
    )
    assert result.fire_index is not None and result.fire_index > 0
    assert result.fire_number is not None
    fire_row = result.rows[result.fire_index]
    assert result.fire_number == _eur(
        _half_up(Fraction(fire_row.expenses.amount_minor * 10_000, 400))
    )
    assert result.plan_progress_bp == _half_up(
        Fraction(90_000_000 * 400, fire_row.expenses.amount_minor)
    )
    assert result.plan_progress_bp != _half_up(
        Fraction(90_000_000 * 10_000, fire_row.net_worth.amount_minor)
    )


def test_live_loan_payoff_changes_the_nominal_metrics() -> None:
    included = project(replace(_RETURNS_FIRE, loans=(ProjectionLoan(_eur(1_000_000), 2030, True),)))
    ignored = project(replace(_RETURNS_FIRE, loans=(ProjectionLoan(_eur(1_000_000), 2030, False),)))
    assert (included.fire_index, included.fire_year) == (7, 2033)
    assert included.fire_number == _eur(71_321_140)
    assert included.plan_progress_bp == 4206
    included_index = included.fire_index
    assert included_index is not None
    assert included.rows[included_index].loan_payment == _eur(0)

    assert (ignored.fire_index, ignored.fire_year) == (11, 2037)
    assert ignored.fire_number == _eur(104_966_940)
    assert ignored.plan_progress_bp == 2858
    ignored_index = ignored.fire_index
    assert ignored_index is not None
    assert ignored.rows[ignored_index].loan_payment == _eur(1_000_000)


def test_issue_489_fixed_loan_payments_do_not_inflate() -> None:
    # Start in 2025 with €36,000 annual expenses including a €12,000 fixed loan ending in 2035
    # and 3% inflation. Only the €24,000 living baseline inflates: 2034 still includes the
    # fixed €12,000, and 2035 is €24,000 * 1.03^10 = €32,253.99 (not the old inflated-payment
    # result of €36,380.99).
    inputs = _edge(
        start_year=2025,
        birth_year=1984,
        horizon_age=51,
        inflation_bp=300,
        start_expenses=_eur(3_600_000),
        loans=(ProjectionLoan(_eur(1_200_000), 2035, True),),
    )
    result = _assert_matches_oracle(inputs)
    rows = {row.year: row for row in result.rows}
    assert rows[2034].expenses == _eur(4_331_456)
    assert rows[2034].loan_payment == _eur(1_200_000)
    assert rows[2035].expenses == _eur(3_225_399)
    assert rows[2035].expenses != _eur(3_638_099)
    assert rows[2035].loan_payment == _eur(0)


def test_multiple_loans_are_fixed_until_their_own_payoff_years() -> None:
    inputs = _edge(
        start_year=2025,
        birth_year=1984,
        horizon_age=60,
        inflation_bp=300,
        start_expenses=_eur(3_600_000),
        loans=(
            ProjectionLoan(_eur(1_200_000), 2035, True),
            ProjectionLoan(_eur(600_000), 2030, True),
        ),
    )
    result = _assert_matches_oracle(inputs)
    rows = {row.year: row for row in result.rows}
    # Living baseline €18,000 inflates; both fixed payments (€12,000 + €6,000) are active to 2029.
    assert rows[2029].expenses == _eur(3_825_916)
    assert rows[2029].loan_payment == _eur(1_800_000)
    # The €600 loan ends in 2030, leaving the €1,200 fixed payment until its 2035 payoff.
    assert rows[2030].expenses == _eur(3_286_693)
    assert rows[2030].loan_payment == _eur(1_200_000)
    assert rows[2034].expenses == _eur(3_548_592)
    assert rows[2034].loan_payment == _eur(1_200_000)
    assert rows[2035].expenses == _eur(2_419_049)
    assert rows[2035].loan_payment == _eur(0)


def test_ignored_loans_stay_entirely_in_the_inflating_baseline() -> None:
    base = _edge(
        start_year=2025,
        birth_year=1984,
        horizon_age=60,
        inflation_bp=300,
        start_expenses=_eur(3_600_000),
    )
    ignored = replace(base, loans=(ProjectionLoan(_eur(1_200_000), 2035, False),))
    plain_result = project(base)
    result = _assert_matches_oracle(ignored)
    assert all(
        row.expenses == plain.expenses and row.net == plain.net and row.net_worth == plain.net_worth
        for row, plain in zip(result.rows, plain_result.rows, strict=True)
    )
    # The ignored loan is reported in loan_payment but never subtracted, fixed or dropped.
    assert all(row.loan_payment == _eur(1_200_000) for row in result.rows)
    assert result.rows[10].expenses == _eur(4_838_099)

    # Mixing an ignored loan with an included one only changes loan_payment reporting: it does
    # not enter the subtracted included total or add a fixed component.
    included_only = replace(
        base,
        loans=(ProjectionLoan(_eur(1_200_000), 2035, True),),
    )
    mixed = replace(
        base,
        loans=(
            ProjectionLoan(_eur(1_200_000), 2035, True),
            ProjectionLoan(_eur(600_000), 2030, False),
        ),
    )
    mixed_result = _assert_matches_oracle(mixed)
    included_result = project(included_only)
    assert all(
        row.expenses == included.expenses and row.net_worth == included.net_worth
        for row, included in zip(mixed_result.rows, included_result.rows, strict=True)
    )
    assert all(
        row.loan_payment.amount_minor == included.loan_payment.amount_minor + 600_000
        for row, included in zip(mixed_result.rows, included_result.rows, strict=True)
    )


def test_a_current_year_loan_payoff_disappears_from_the_first_row_and_never_inflates() -> None:
    inputs = _edge(
        start_year=2025,
        birth_year=1984,
        horizon_age=60,
        inflation_bp=300,
        start_expenses=_eur(3_600_000),
        loans=(ProjectionLoan(_eur(1_200_000), 2025, True),),
    )
    result = _assert_matches_oracle(inputs)
    without_loan = _assert_matches_oracle(replace(inputs, start_expenses=_eur(2_400_000), loans=()))
    assert result.rows == without_loan.rows
    assert result.rows[0].expenses == _eur(2_400_000)
    assert result.rows[1].expenses == _eur(2_472_000)
    assert all(row.loan_payment == _eur(0) for row in result.rows)


def test_expense_changes_are_added_to_the_fixed_loan_convention() -> None:
    inputs = _edge(
        start_year=2025,
        birth_year=1984,
        horizon_age=60,
        inflation_bp=300,
        start_expenses=_eur(3_600_000),
        events=(
            ProjectionEvent(2027, EventKind.EXPENSE_CHANGE, _eur(600_000)),
            ProjectionEvent(2028, EventKind.EXPENSE_CHANGE, _eur(-100_000)),
        ),
        loans=(ProjectionLoan(_eur(1_200_000), 2030, True),),
    )
    result = _assert_matches_oracle(inputs)
    rows = {row.year: row for row in result.rows}
    assert rows[2026].expenses == _eur(3_672_000)
    assert rows[2027].expenses == _eur(4_382_700)
    assert rows[2028].expenses == _eur(4_368_908)
    assert rows[2029].expenses == _eur(4_463_975)
    assert rows[2030].expenses == _eur(3_361_895)
    assert rows[2029].loan_payment == _eur(1_200_000)
    assert rows[2030].loan_payment == _eur(0)


def test_zero_inflation_keeps_the_living_baseline_and_fixed_loan_payment_flat() -> None:
    inputs = _edge(
        start_year=2025,
        birth_year=1984,
        horizon_age=60,
        inflation_bp=0,
        start_expenses=_eur(3_600_000),
        loans=(ProjectionLoan(_eur(1_200_000), 2030, True),),
    )
    result = _assert_matches_oracle(inputs)
    rows = {row.year: row for row in result.rows}
    assert all(rows[year].expenses == _eur(3_600_000) for year in range(2025, 2030))
    assert all(rows[year].loan_payment == _eur(1_200_000) for year in range(2025, 2030))
    assert rows[2030].expenses == _eur(2_400_000)
    assert rows[2030].loan_payment == _eur(0)


def test_negative_expense_lines_attribute_the_loans_or_events_cause() -> None:
    # A loan larger than the entered expenses turns the signed baseline negative: when its
    # payment is still active the early rows stay positive, then the payoff-year row fails.
    future_payoff = _edge(
        start_expenses=_eur(100_000),
        start_portfolio=_eur(0),
        loans=(ProjectionLoan(_eur(150_000), 2028, True),),
    )
    with pytest.raises(FireProjectionError) as error:
        project(future_payoff)
    assert (error.value.field, error.value.code, error.value.year) == (
        "loans",
        "expenses_negative",
        2028,
    )

    # With a positive living baseline and active loan payment, an expense change that drives the
    # line negative is attributed to the adjustment events.
    event_driven = _edge(
        start_expenses=_eur(200_000),
        events=(ProjectionEvent(2026, EventKind.EXPENSE_CHANGE, _eur(-250_000)),),
        loans=(ProjectionLoan(_eur(50_000), 2030, True),),
    )
    with pytest.raises(FireProjectionError) as error:
        project(event_driven)
    assert (error.value.field, error.value.code, error.value.year) == (
        "events",
        "expenses_negative",
        2026,
    )


def test_projection_outputs_have_no_real_money_fields() -> None:
    from dataclasses import fields

    row_fields = {field.name for field in fields(ProjectionRow)}
    metric_fields = {field.name for field in fields(Projection)}
    assert row_fields == {
        "year",
        "age",
        "income",
        "expenses",
        "loan_payment",
        "net",
        "gain",
        "cash",
        "net_worth",
        "is_fire",
        "income_stopped",
    }
    assert metric_fields == {
        "inputs",
        "rows",
        "fire_index",
        "fire_year",
        "fire_age",
        "years_to_fire",
        "networth_at_fire",
        "fire_number",
        "plan_progress_bp",
        "depletion_age",
        "min_networth_after_stop",
    }
    assert not any(name.startswith("real_") for name in row_fields | metric_fields)
    assert not any("today" in name or "sheet" in name for name in metric_fields)


def test_depletion_window_starts_at_the_stop_row_inclusive() -> None:
    inputs = _edge(
        horizon_age=45,
        stop_working_age=42,
        start_income=_eur(10_000),
        start_expenses=_eur(10_000),
    )
    result = project(inputs)
    assert result.rows[0].net_worth == _eur(0)
    assert result.rows[1].net_worth == _eur(-10_000)
    assert result.depletion_age == 42
    assert result.min_networth_after_stop == _eur(-40_000)


def test_depletion_window_includes_the_start_row_when_already_retired() -> None:
    inputs = _edge(
        horizon_age=45,
        stop_working_age=41,
        start_expenses=_eur(10_000),
        events=(ProjectionEvent(2026, EventKind.CASH, _eur(-100_000)),),
    )
    result = project(inputs)
    assert result.rows[0].net_worth == _eur(-110_000)
    assert result.depletion_age == 41


def test_no_retirement_rows_when_the_stop_age_is_after_the_horizon() -> None:
    inputs = _edge(horizon_age=45, stop_working_age=90)
    result = project(inputs)
    assert result.rows[-1].age == 45
    assert result.depletion_age is None
    assert result.min_networth_after_stop is None


def test_rows_run_to_the_horizon_after_fire_and_income_stop() -> None:
    result = project(_RETURNS_FIRE)
    assert len(result.rows) == 50
    assert (result.rows[0].year, result.rows[-1].year) == (2026, 2075)
    assert result.fire_index == 11
    assert sum(row.is_fire for row in result.rows) == 1
    assert result.rows[-1].income_stopped
    assert result.rows[-1].income == _eur(0)


def test_half_up_rounds_negative_values_away_from_zero() -> None:
    negative_gain = _edge(
        horizon_age=43,
        real_return_bp=5_000,
        events=(ProjectionEvent(2026, EventKind.CASH, _eur(-3)),),
    )
    result = project(negative_gain)
    assert result.rows[0].net_worth == _eur(-3)
    # -3 * 50% = -1.5, rounded away from zero.
    assert result.rows[1].gain == _eur(-2)

    negative_expense = _edge(
        horizon_age=43,
        inflation_bp=5_000,
        start_expenses=_eur(100_000),
        events=(ProjectionEvent(2027, EventKind.EXPENSE_CHANGE, _eur(-1)),),
    )
    # The base line is 150,000 and the change -1 * 1.5 = -1.5, rounded away from zero to -2.
    assert project(negative_expense).rows[1].expenses == _eur(149_998)


def test_projection_returns_inputs_with_the_canonical_currency() -> None:
    result = project(_variant(currency="eur"))
    assert result.inputs.currency == "EUR"
    assert result.rows[0].net_worth.currency == "EUR"


def test_the_projection_contract_uses_integers_for_money_and_rates() -> None:
    hints = []
    for cls in (
        ProjectionEvent,
        ProjectionInputs,
        ProjectionRow,
        Projection,
    ):
        hints.extend(get_type_hints(cls).values())
    assert all("float" not in str(hint) for hint in hints)
    result = project(_RETURNS_FIRE)
    assert type(result.rows[0].net_worth.amount_minor) is int
    assert type(result.fire_index) is int


@pytest.mark.parametrize(
    ("changes", "field", "code"),
    [
        ({"currency": "ZZZ"}, "currency", "invalid_currency"),
        ({"currency": None}, "currency", "invalid_currency"),
        ({"currency": 978}, "currency", "invalid_currency"),
        ({"start_income": Money(1, "USD")}, "start_income", "invalid_currency"),
        ({"birth_year": 2027}, "birth_year", "invalid_birth_year"),
        ({"birth_year": 1899}, "birth_year", "invalid_birth_year"),
        ({"birth_year": "1985"}, "birth_year", "invalid_birth_year"),
        ({"start_year": 2200}, "start_year", "invalid_start_year"),
        ({"start_year": 2026.0}, "start_year", "invalid_start_year"),
        ({"valuation_date": date(2027, 1, 1)}, "valuation_date", "invalid_valuation_date"),
        ({"horizon_age": 41}, "horizon_age", "horizon_not_after_age"),
        ({"horizon_age": 0}, "horizon_age", "invalid_horizon"),
        ({"horizon_age": 121}, "horizon_age", "invalid_horizon"),
        (
            {"start_year": 2199, "birth_year": 2100, "horizon_age": 120},
            "horizon_age",
            "invalid_horizon",
        ),
        ({"stop_working_age": 121}, "stop_working_age", "invalid_stop_age"),
        ({"stop_working_age": -1}, "stop_working_age", "invalid_stop_age"),
        ({"stop_working_age": 55.0}, "stop_working_age", "invalid_stop_age"),
        ({"inflation_bp": -2_001}, "inflation_bp", "invalid_rate"),
        ({"inflation_bp": 250.0}, "inflation_bp", "invalid_rate"),
        ({"real_return_bp": 5_001}, "real_return_bp", "invalid_rate"),
        ({"real_return_bp": True}, "real_return_bp", "invalid_rate"),
        ({"income_growth_bp": -2_001}, "income_growth_bp", "invalid_rate"),
        ({"rule": "bogus"}, "rule", "invalid_rule"),
        ({"rule": None}, "rule", "invalid_rule"),
        ({"rule": Rule.SWR, "swr_bp": None}, "swr_bp", "invalid_swr"),
        ({"rule": Rule.SWR, "swr_bp": 49}, "swr_bp", "invalid_swr"),
        ({"rule": Rule.SWR, "swr_bp": 2_001}, "swr_bp", "invalid_swr"),
        ({"rule": Rule.SWR, "swr_bp": 400.0}, "swr_bp", "invalid_swr"),
        ({"rule": Rule.LASTS_TO_HORIZON, "swr_bp": 400}, "swr_bp", "invalid_swr"),
        ({"swr_bp": 400}, "swr_bp", "invalid_swr"),
        ({"start_income": _eur(-1)}, "start_income", "invalid_amount"),
        ({"start_expenses": _eur(MAX_AMOUNT_MINOR + 1)}, "start_expenses", "invalid_amount"),
        ({"start_portfolio": _eur(-1)}, "start_portfolio", "invalid_amount"),
        (
            {"events": (ProjectionEvent(2026, EventKind.SAVING_OVERRIDE, _eur(1)),)},
            "events",
            "saving_override_current_year",
        ),
        (
            {"events": (ProjectionEvent(2076, EventKind.SAVING_OVERRIDE, _eur(1)),)},
            "events",
            "rows_outside_window",
        ),
        (
            {
                "events": (
                    ProjectionEvent(2027, EventKind.SAVING_OVERRIDE, _eur(1)),
                    ProjectionEvent(2027, EventKind.SAVING_OVERRIDE, _eur(2)),
                )
            },
            "events",
            "duplicate_saving_override",
        ),
        (
            {
                "events": (
                    ProjectionEvent(2027, EventKind.SAVING_OVERRIDE, _eur(MAX_AMOUNT_MINOR + 1)),
                )
            },
            "events",
            "invalid_amount",
        ),
        (
            {"events": (ProjectionEvent(2027, EventKind.SAVING_OVERRIDE, Money(1, "USD")),)},
            "events",
            "invalid_currency",
        ),
        (
            {"events": (ProjectionEvent(2025, EventKind.CASH, _eur(1)),)},
            "events",
            "rows_outside_window",
        ),
        (
            {"events": (ProjectionEvent(2076, EventKind.CASH, _eur(1)),)},
            "events",
            "rows_outside_window",
        ),
        (
            {"events": (ProjectionEvent(2026, cast(EventKind, "bogus"), _eur(1)),)},
            "events",
            "invalid_event_kind",
        ),
        (
            {"events": (ProjectionEvent(2026, cast(EventKind, None), _eur(1)),)},
            "events",
            "invalid_event_kind",
        ),
        (
            {"events": (ProjectionEvent(2026, EventKind.CASH, _eur(MAX_AMOUNT_MINOR + 1)),)},
            "events",
            "invalid_amount",
        ),
        (
            {"events": (ProjectionEvent(2026, EventKind.CASH, Money(1, "USD")),)},
            "events",
            "invalid_currency",
        ),
        ({"inflation_bp": "250"}, "inflation_bp", "invalid_rate"),
        ({"horizon_age": "90"}, "horizon_age", "invalid_horizon"),
    ],
)
def test_validation_reports_the_field_and_code(
    changes: dict[str, Any], field: str, code: str
) -> None:
    with pytest.raises(FireProjectionError) as error:
        project(replace(_BASE, **changes))
    assert (error.value.field, error.value.code) == (field, code)


def test_max_year_is_the_last_supported_horizon_year() -> None:
    inputs = _edge(
        start_year=2179,
        birth_year=2100,
        horizon_age=99,
        stop_working_age=99,
        valuation_date=date(2179, 12, 31),
        start_expenses=_eur(36_500),
    )
    result = project(inputs)
    assert result.rows[0].expenses == _eur(100)
    assert result.rows[-1].year == MAX_YEAR
    assert result.rows[-1].expenses == _eur(36_500)


@pytest.mark.parametrize("included", [True, False])
def test_scheduled_loan_payments_are_added_once_in_their_calendar_year(included: bool) -> None:
    planned = ProjectionLoan(
        annual_payment=_eur(12_000),
        payoff_year=2029,
        included=included,
        scheduled_payments=((2026, _eur(12_000)), (2027, _eur(45_000)), (2029, _eur(7_000))),
    )
    inputs = ProjectionInputs(
        currency="EUR",
        birth_year=1980,
        start_year=2026,
        valuation_date=date(2026, 10, 1),
        horizon_age=51,
        stop_working_age=50,
        inflation_bp=0,
        real_return_bp=0,
        income_growth_bp=0,
        rule=Rule.RETURNS_COVER_EXPENSES,
        swr_bp=None,
        start_income=_eur(900_000),
        start_expenses=_eur(365_000),
        start_portfolio=_eur(0),
        loans=(ProjectionLoan(_eur(100_000), payoff_year=2028), planned),
    )
    result = _assert_matches_oracle(inputs)
    # The legacy loan is already in the baseline. Only its own portion is removed at payoff.
    # October through December has 92 days. Scheduled payments are added after prorating.
    assert [row.expenses.amount_minor for row in result.rows[:5]] == [
        92_000 + (12_000 if included else 0),
        365_000 + (45_000 if included else 0),
        265_000,
        265_000 + (7_000 if included else 0),
        265_000,
    ]
