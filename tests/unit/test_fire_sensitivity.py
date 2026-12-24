"""The pure F8.5 sensitivity grid: axes, scaling, base cell and validation."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest

from assetboard.domain import fire
from assetboard.domain.fire import (
    DEFAULT_EXPENSE_FACTORS_BP,
    DEFAULT_RETURN_DELTAS_BP,
    MAX_AMOUNT_MINOR,
    ProjectionInputs,
    ProjectionLoan,
    Rule,
    SensitivityError,
    project,
    sensitivity,
)
from assetboard.domain.money import Money


def _inputs(**overrides: object) -> ProjectionInputs:
    values: dict[str, Any] = {
        "currency": "EUR",
        "birth_year": 1985,
        "start_year": 2026,
        "horizon_age": 90,
        "stop_working_age": 55,
        "inflation_bp": 250,
        "real_return_bp": 500,
        "income_growth_bp": 300,
        "rule": Rule.RETURNS_COVER_EXPENSES,
        "swr_bp": None,
        "start_income": Money(5_000_000, "EUR"),
        "start_expenses": Money(3_000_000, "EUR"),
        "start_portfolio": Money(100_000_000, "EUR"),
    }
    values.update(overrides)
    return ProjectionInputs(**values)  # type: ignore[arg-type]


def _never_inputs() -> ProjectionInputs:
    return _inputs(
        inflation_bp=0,
        real_return_bp=0,
        income_growth_bp=0,
        stop_working_age=41,
        start_income=Money(0, "EUR"),
        start_expenses=Money(3_000_000, "EUR"),
        start_portfolio=Money(10_000_000, "EUR"),
    )


def test_default_grid_shape_order_and_effective_returns() -> None:
    inputs = _inputs()
    grid = sensitivity(inputs, DEFAULT_RETURN_DELTAS_BP, DEFAULT_EXPENSE_FACTORS_BP)
    assert grid.return_deltas_bp == DEFAULT_RETURN_DELTAS_BP
    assert grid.expense_factors_bp == DEFAULT_EXPENSE_FACTORS_BP
    assert len(grid.rows) == 5
    assert all(len(row.cells) == 5 for row in grid.rows)
    assert [row.expense_factor_bp for row in grid.rows] == list(DEFAULT_EXPENSE_FACTORS_BP)
    assert [cell.effective_return_bp for cell in grid.rows[0].cells] == [
        300,
        400,
        500,
        600,
        700,
    ]
    base = grid.base_cell
    assert (base.return_delta_bp, base.expense_factor_bp, base.is_base) == (0, 10_000, True)
    expected = project(inputs)
    assert (base.fire_age, base.fire_year) == (expected.fire_age, expected.fire_year)


def test_the_base_cell_equals_the_saved_projection_for_each_rule() -> None:
    reached = project(_inputs())
    never = project(_never_inputs())
    withdrawal = project(_inputs(rule=Rule.SWR, swr_bp=400))
    horizon = project(_inputs(rule=Rule.LASTS_TO_HORIZON))
    for inputs, expected in (
        (_inputs(), reached),
        (_never_inputs(), never),
        (_inputs(rule=Rule.SWR, swr_bp=400), withdrawal),
        (_inputs(rule=Rule.LASTS_TO_HORIZON), horizon),
    ):
        grid = sensitivity(inputs, DEFAULT_RETURN_DELTAS_BP, DEFAULT_EXPENSE_FACTORS_BP)
        assert grid.base_cell.fire_age == expected.fire_age
        assert grid.base_cell.fire_year == expected.fire_year


def test_the_whole_expense_line_scales_with_exact_half_up_scaling(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    inputs = _inputs(
        events=(
            fire.ProjectionEvent(
                year=2027,
                kind=fire.EventKind.SAVING_OVERRIDE,
                amount=Money(1_200_000, "EUR"),
            ),
            fire.ProjectionEvent(
                year=2028,
                kind=fire.EventKind.EXPENSE_CHANGE,
                amount=Money(-500_001, "EUR"),
            ),
            fire.ProjectionEvent(
                year=2027,
                kind=fire.EventKind.INCOME_CHANGE,
                amount=Money(300_000, "EUR"),
            ),
            fire.ProjectionEvent(
                year=2026,
                kind=fire.EventKind.CASH,
                amount=Money(100_000, "EUR"),
            ),
        ),
        start_expenses=Money(1_000_001, "EUR"),
    )
    captured: list[ProjectionInputs] = []
    real_project = fire.project

    def recording(value: ProjectionInputs) -> fire.Projection:
        captured.append(value)
        return real_project(value)

    monkeypatch.setattr(fire, "project", recording)
    sensitivity(inputs, (0, -100), (10_000, 15_000))
    assert len(captured) == 4
    by_factor = {(item.real_return_bp, item.start_expenses.amount_minor): item for item in captured}
    # 1,000,001 * 1.5 = 1,500,001.5, half up to 1,500,002; the expense change scales the same way.
    assert set(by_factor) == {
        (500, 1_000_001),
        (400, 1_000_001),
        (500, 1_500_002),
        (400, 1_500_002),
    }
    for item in by_factor.values():
        assert item.start_income == inputs.start_income
        assert item.start_portfolio == inputs.start_portfolio
        assert item.inflation_bp == inputs.inflation_bp
        assert item.income_growth_bp == inputs.income_growth_bp
        by_kind = {event.kind: event.amount.amount_minor for event in item.events}
        assert by_kind[fire.EventKind.SAVING_OVERRIDE] == 1_200_000
        assert by_kind[fire.EventKind.INCOME_CHANGE] == 300_000
        assert by_kind[fire.EventKind.CASH] == 100_000
        expected_expense_change = (
            -500_001 if item.start_expenses.amount_minor == 1_000_001 else -750_002
        )
        assert by_kind[fire.EventKind.EXPENSE_CHANGE] == expected_expense_change


def test_a_live_loan_scales_with_the_expense_factor_and_keeps_its_payoff(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    inputs = replace(
        _inputs(start_expenses=Money(1_000_001, "EUR")),
        loans=(
            ProjectionLoan(Money(333_337, "EUR"), 2030, True),
            ProjectionLoan(Money(100_001, "EUR"), 2028, False),
        ),
    )
    captured: list[ProjectionInputs] = []
    real_project = fire.project

    def recording(value: ProjectionInputs) -> fire.Projection:
        captured.append(value)
        return real_project(value)

    monkeypatch.setattr(fire, "project", recording)
    grid = sensitivity(inputs, (0,), (5_000, 10_000, 15_000))
    by_factor = {item.start_expenses.amount_minor: item for item in captured}
    assert set(by_factor) == {500_001, 1_000_001, 1_500_002}
    assert [
        (loan.annual_payment.amount_minor, loan.payoff_year, loan.included)
        for loan in by_factor[500_001].loans
    ] == [(166_669, 2030, True), (50_001, 2028, False)]
    assert [
        (loan.annual_payment.amount_minor, loan.payoff_year, loan.included)
        for loan in by_factor[1_000_001].loans
    ] == [(333_337, 2030, True), (100_001, 2028, False)]
    assert [
        (loan.annual_payment.amount_minor, loan.payoff_year, loan.included)
        for loan in by_factor[1_500_002].loans
    ] == [(500_006, 2030, True), (150_002, 2028, False)]
    base = grid.base_cell
    expected = project(inputs)
    assert (base.fire_age, base.fire_year) == (expected.fire_age, expected.fire_year)


def test_sensitivity_scales_the_schedule_separately_from_baseline_expenses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    inputs = _inputs(
        loans=(
            ProjectionLoan(
                Money(10_000, "EUR"),
                2029,
                scheduled_payments=((2027, Money(10_000, "EUR")), (2029, Money(7_501, "EUR"))),
            ),
        ),
    )
    captured: list[ProjectionInputs] = []
    real_project = fire.project

    def recording(value: ProjectionInputs) -> fire.Projection:
        captured.append(value)
        return real_project(value)

    monkeypatch.setattr(fire, "project", recording)
    sensitivity(inputs, (0,), (5_000, 10_000))
    scaled = next(item for item in captured if item.start_expenses.amount_minor == 1_500_000)
    assert scaled.loans[0].scheduled_payments == (
        (2027, Money(5_000, "EUR")),
        (2029, Money(3_751, "EUR")),
    )


def test_a_zero_expense_factor_leaves_no_fixed_loan_payment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    inputs = replace(
        _inputs(),
        loans=(ProjectionLoan(Money(1_000_000, "EUR"), 2030, True),),
    )
    captured: list[ProjectionInputs] = []
    real_project = fire.project

    def recording(value: ProjectionInputs) -> fire.Projection:
        captured.append(value)
        return real_project(value)

    monkeypatch.setattr(fire, "project", recording)
    sensitivity(inputs, (0,), (0, 10_000))
    zero = next(item for item in captured if item.start_expenses.amount_minor == 0)
    assert zero.loans == ()
    base = next(item for item in captured if item.start_expenses.amount_minor == 3_000_000)
    assert base.loans == inputs.loans


def test_every_nominal_expense_component_scales_with_payoff_and_include_flags_fixed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    inputs = replace(
        _inputs(start_expenses=Money(1_000_001, "EUR")),
        events=(
            fire.ProjectionEvent(
                year=2026,
                kind=fire.EventKind.EXPENSE_CHANGE,
                amount=Money(200_001, "EUR"),
            ),
        ),
        loans=(
            ProjectionLoan(Money(333_337, "EUR"), 2030, True),
            ProjectionLoan(Money(100_001, "EUR"), 2028, False),
        ),
    )
    captured: list[ProjectionInputs] = []
    real_project = fire.project

    def recording(value: ProjectionInputs) -> fire.Projection:
        captured.append(value)
        return real_project(value)

    monkeypatch.setattr(fire, "project", recording)
    sensitivity(inputs, (0,), (5_000, 10_000, 15_000))
    by_expenses = {item.start_expenses.amount_minor: item for item in captured}
    assert set(by_expenses) == {500_001, 1_000_001, 1_500_002}
    assert [
        (by_expenses[expenses].events[0].amount.amount_minor)
        for expenses in (500_001, 1_000_001, 1_500_002)
    ] == [100_001, 200_001, 300_002]
    assert [
        [
            (loan.annual_payment.amount_minor, loan.payoff_year, loan.included)
            for loan in by_expenses[expenses].loans
        ]
        for expenses in (500_001, 1_000_001, 1_500_002)
    ] == [
        [(166_669, 2030, True), (50_001, 2028, False)],
        [(333_337, 2030, True), (100_001, 2028, False)],
        [(500_006, 2030, True), (150_002, 2028, False)],
    ]
    half = real_project(by_expenses[500_001])
    base = real_project(by_expenses[1_000_001])
    one_half = real_project(by_expenses[1_500_002])
    # All components scale with one rounding each: the living baseline (entered expenses minus
    # the included loan total), the active fixed included payment, the ignored payment kept in
    # the baseline, and the expense-change event.
    assert half.rows[0].expenses == Money(600_002, "EUR")
    assert base.rows[0].expenses == Money(1_200_002, "EUR")
    assert one_half.rows[0].expenses == Money(1_800_004, "EUR")
    assert half.rows[0].loan_payment == Money(216_670, "EUR")
    assert base.rows[0].loan_payment == Money(433_338, "EUR")
    assert one_half.rows[0].loan_payment == Money(650_008, "EUR")
    # At the included payoff year the fixed payment is gone while the ignored loan still stays
    # in the scaled baseline and reporting.
    assert half.rows[4].expenses == Money(478_318, "EUR")
    assert base.rows[4].expenses == Money(956_636, "EUR")
    assert one_half.rows[4].expenses == Money(1_434_954, "EUR")
    assert one_half.rows[4].loan_payment == Money(150_002, "EUR")


def test_never_cells_keep_none_and_the_age_range_covers_reached_cells_only() -> None:
    grid = sensitivity(_never_inputs(), DEFAULT_RETURN_DELTAS_BP, DEFAULT_EXPENSE_FACTORS_BP)
    assert all(
        cell.fire_age is None and cell.fire_year is None for row in grid.rows for cell in row.cells
    )
    assert grid.min_fire_age is None
    assert grid.max_fire_age is None

    reached = sensitivity(_inputs(), DEFAULT_RETURN_DELTAS_BP, DEFAULT_EXPENSE_FACTORS_BP)
    ages = [
        cell.fire_age for row in reached.rows for cell in row.cells if cell.fire_age is not None
    ]
    assert ages
    assert reached.min_fire_age == min(ages)
    assert reached.max_fire_age == max(ages)


def test_custom_axes_keep_their_own_order() -> None:
    grid = sensitivity(_inputs(), (100, -100, 0), (12_000, 10_000))
    assert grid.return_deltas_bp == (100, -100, 0)
    assert [cell.return_delta_bp for cell in grid.rows[0].cells] == [100, -100, 0]
    assert [row.expense_factor_bp for row in grid.rows] == [12_000, 10_000]
    assert grid.base_cell is grid.rows[1].cells[2]


def test_sensitivity_is_deterministic_and_does_not_mutate_its_inputs() -> None:
    inputs = _inputs()
    before = replace(inputs)
    first = sensitivity(inputs, DEFAULT_RETURN_DELTAS_BP, DEFAULT_EXPENSE_FACTORS_BP)
    second = sensitivity(inputs, DEFAULT_RETURN_DELTAS_BP, DEFAULT_EXPENSE_FACTORS_BP)
    assert first == second
    assert inputs == before
    assert all(row.cells for row in first.rows)


@pytest.mark.parametrize(
    ("deltas", "factors", "field", "code"),
    [
        ((), DEFAULT_EXPENSE_FACTORS_BP, "return_deltas_bp", "empty_axis"),
        (DEFAULT_RETURN_DELTAS_BP, (), "expense_factors_bp", "empty_axis"),
        (
            DEFAULT_RETURN_DELTAS_BP + (0,),
            DEFAULT_EXPENSE_FACTORS_BP,
            "return_deltas_bp",
            "duplicate_value",
        ),
        (
            DEFAULT_RETURN_DELTAS_BP,
            DEFAULT_EXPENSE_FACTORS_BP + (10_000,),
            "expense_factors_bp",
            "duplicate_value",
        ),
        ((0.0, 100), DEFAULT_EXPENSE_FACTORS_BP, "return_deltas_bp", "invalid_value"),
        (None, DEFAULT_EXPENSE_FACTORS_BP, "return_deltas_bp", "invalid_value"),
        ((100, 200), DEFAULT_EXPENSE_FACTORS_BP, "return_deltas_bp", "missing_base"),
        (DEFAULT_RETURN_DELTAS_BP, (9000, 11_000), "return_deltas_bp", "missing_base"),
        (tuple(range(10)), DEFAULT_EXPENSE_FACTORS_BP, "return_deltas_bp", "too_many_values"),
    ],
)
def test_axis_validation(deltas: object, factors: object, field: str, code: str) -> None:
    with pytest.raises(SensitivityError) as exc:
        sensitivity(_inputs(), deltas, factors)  # type: ignore[arg-type]
    assert (exc.value.field, exc.value.code) == (field, code)


def test_effective_returns_must_stay_inside_the_hard_rate_bounds() -> None:
    with pytest.raises(SensitivityError) as exc:
        sensitivity(
            _inputs(real_return_bp=4_900), DEFAULT_RETURN_DELTAS_BP, DEFAULT_EXPENSE_FACTORS_BP
        )
    assert (exc.value.field, exc.value.code) == ("return_deltas_bp", "return_out_of_range")
    with pytest.raises(SensitivityError) as low:
        sensitivity(
            _inputs(real_return_bp=-1_900), DEFAULT_RETURN_DELTAS_BP, DEFAULT_EXPENSE_FACTORS_BP
        )
    assert (low.value.field, low.value.code) == ("return_deltas_bp", "return_out_of_range")


def test_expense_factors_are_bounded_and_scaled_expenses_must_fit() -> None:
    with pytest.raises(SensitivityError) as exc:
        sensitivity(_inputs(), (0, 100, 10_000), (0, 10_000, 100_001))
    assert (exc.value.field, exc.value.code) == (
        "expense_factors_bp",
        "expense_factor_out_of_range",
    )
    with pytest.raises(SensitivityError) as large:
        sensitivity(
            _inputs(start_expenses=Money(MAX_AMOUNT_MINOR, "EUR")),
            (0, 100),
            (10_000, 12_000),
        )
    assert (large.value.field, large.value.code) == ("expense_factors_bp", "expense_too_large")


def test_scaled_expense_events_and_loans_respect_the_amount_limit() -> None:
    event = fire.ProjectionEvent(
        year=2027,
        kind=fire.EventKind.EXPENSE_CHANGE,
        amount=Money(MAX_AMOUNT_MINOR, "EUR"),
    )
    with pytest.raises(SensitivityError) as event_error:
        sensitivity(_inputs(events=(event,)), (0,), (10_000, 15_000))
    assert (event_error.value.field, event_error.value.code) == (
        "expense_factors_bp",
        "expense_too_large",
    )

    loan_payment = MAX_AMOUNT_MINOR * 3 // 4 + 1
    loaned = replace(
        _inputs(start_expenses=Money(1, "EUR")),
        loans=(ProjectionLoan(Money(loan_payment, "EUR"), 2030, True),),
    )
    with pytest.raises(SensitivityError) as loan_error:
        sensitivity(loaned, (0,), (10_000, 15_000))
    assert (loan_error.value.field, loan_error.value.code) == (
        "expense_factors_bp",
        "expense_too_large",
    )


def test_the_base_cell_equals_the_direct_projection_with_expense_events() -> None:
    inputs = _inputs(
        events=(
            fire.ProjectionEvent(
                year=2027,
                kind=fire.EventKind.EXPENSE_CHANGE,
                amount=Money(123_457, "EUR"),
            ),
            fire.ProjectionEvent(
                year=2029,
                kind=fire.EventKind.EXPENSE_CHANGE,
                amount=Money(-41_111, "EUR"),
            ),
            fire.ProjectionEvent(
                year=2028,
                kind=fire.EventKind.INCOME_CHANGE,
                amount=Money(222_222, "EUR"),
            ),
        )
    )
    direct = project(inputs)
    grid = sensitivity(inputs, DEFAULT_RETURN_DELTAS_BP, DEFAULT_EXPENSE_FACTORS_BP)
    assert (grid.base_cell.fire_age, grid.base_cell.fire_year) == (
        direct.fire_age,
        direct.fire_year,
    )


def test_scaling_multiple_loans_preserves_zero_living_expenses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Each €12,000.12 payment scales to €10,800.11 at 90%. Scaling the entered
    # €36,000.36 instead would yield €32,400.32, one cent below the loan total.
    inputs = replace(
        _inputs(start_expenses=Money(3_600_036, "EUR")),
        loans=(ProjectionLoan(Money(1_200_012, "EUR"), 2030, True),) * 3,
    )
    captured: list[fire.Projection] = []
    real_project = fire.project

    def recording(value: ProjectionInputs) -> fire.Projection:
        projection = real_project(value)
        captured.append(projection)
        return projection

    monkeypatch.setattr(fire, "project", recording)
    sensitivity(inputs, (0,), (9_000, 10_000))
    scaled = captured[-1]
    assert scaled.inputs.start_expenses == Money(3_240_033, "EUR")
    assert scaled.rows[0].expenses == scaled.rows[0].loan_payment == Money(3_240_033, "EUR")
    payoff = next(row for row in scaled.rows if row.year == 2030)
    assert payoff.expenses == payoff.loan_payment == Money(0, "EUR")


def test_a_scaled_cell_with_negative_expense_changes_fails_the_grid() -> None:
    # The living baseline and individual changes are rounded separately. At 50%
    # €0.02 becomes €0.01, while each of the two −€0.01 changes stays −€0.01.
    inputs = _inputs(
        start_expenses=Money(2, "EUR"),
        events=(
            fire.ProjectionEvent(2026, fire.EventKind.EXPENSE_CHANGE, Money(-1, "EUR")),
            fire.ProjectionEvent(2026, fire.EventKind.EXPENSE_CHANGE, Money(-1, "EUR")),
        ),
    )
    assert project(inputs).rows[0].expenses == Money(0, "EUR")
    with pytest.raises(SensitivityError) as error:
        sensitivity(inputs, (0,), (5_000, 10_000))
    assert (error.value.field, error.value.code, error.value.year) == (
        "expense_factors_bp",
        "expenses_negative",
        2026,
    )


def test_a_base_plan_with_included_loans_above_expenses_keeps_the_projection_error() -> None:
    # The saved plan itself has a negative signed living baseline at the payoff year, so the
    # grid reports the direct projection's error rather than a scaled-cell error.
    inputs = replace(
        _inputs(
            start_expenses=Money(1_000, "EUR"),
            start_portfolio=Money(0, "EUR"),
            rule=Rule.SWR,
            swr_bp=400,
        ),
        loans=(ProjectionLoan(Money(2_000, "EUR"), 2030, True),),
    )
    with pytest.raises(fire.FireProjectionError) as error:
        sensitivity(inputs, DEFAULT_RETURN_DELTAS_BP, (10_000,))
    assert (error.value.field, error.value.code, error.value.year) == (
        "loans",
        "expenses_negative",
        2030,
    )


def test_an_invalid_plan_keeps_the_projection_error() -> None:
    with pytest.raises(fire.FireProjectionError):
        sensitivity(
            _inputs(start_expenses=Money(1, "USD")),
            DEFAULT_RETURN_DELTAS_BP,
            DEFAULT_EXPENSE_FACTORS_BP,
        )


def test_a_negative_base_plan_keeps_the_projection_error() -> None:
    # The saved plan is invalid, not a scaled cell: report the projection's own error even though
    # the first factor in the axis would also be negative.
    inputs = _inputs(
        start_expenses=Money(0, "EUR"),
        start_portfolio=Money(0, "EUR"),
        events=(
            fire.ProjectionEvent(
                year=2026,
                kind=fire.EventKind.EXPENSE_CHANGE,
                amount=Money(-1, "EUR"),
            ),
        ),
    )
    with pytest.raises(fire.FireProjectionError) as error:
        sensitivity(inputs, DEFAULT_RETURN_DELTAS_BP, DEFAULT_EXPENSE_FACTORS_BP)
    assert (error.value.code, error.value.year) == ("expenses_negative", 2026)
