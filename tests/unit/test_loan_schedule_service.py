from __future__ import annotations

from dataclasses import replace
from datetime import date

import pytest

from assetboard.clock import FixedClock
from assetboard.db.repositories import LoanRepository
from assetboard.domain.loans import (
    DayCount,
    LoanValidationError,
    OverpaymentMode,
    OverpaymentStrategy,
    RateMode,
    summarize_schedule,
)
from assetboard.domain.money import Money
from assetboard.services import loan_links, loan_payments, loan_schedule, loans
from tests.tenant.workspace_db import WorkspaceDb, workspace_db


@pytest.fixture
def team(tmp_path):
    for db in workspace_db(tmp_path):
        db.add_member("owner", "owner")
        db.add_member("viewer", "viewer")
        yield db


def _money(minor: int, currency: str = "EUR") -> Money:
    return Money(minor, currency)


def _create(team: WorkspaceDb, **overrides):
    values = {
        "entry_path": "original",
        "name": "Mortgage",
        "kind": "annuity",
        "principal_original": _money(30_000_000),
        "current_balance": None,
        "balance_date": None,
        "origination_date": date(2026, 1, 1),
        "first_payment_date": date(2026, 2, 1),
        "term_months": 360,
        "payment_day": 1,
        "rate_mode": "fixed",
        "fixed_rate_bp": 550,
        "reference_rate_id": None,
        "margin_bp": None,
        "high_rate_confirmed": False,
        "installment_override": None,
        "overpayment_mode": "none",
        "overpayment_amount": None,
        "overpayment_strategy": "reduce_term",
        "drawdown_mode": "full_at_origination",
        "interest_only_months": 0,
    }
    values.update(overrides)
    return loans.create_loan(team.factory, team.ctx("owner", "owner"), **values)


def test_loan_schedule_maps_the_service_and_baseline(team: WorkspaceDb) -> None:
    loan_id = _create(
        team,
        overpayment_mode=OverpaymentMode.FIXED_EXTRA,
        overpayment_amount=_money(100_000),
        overpayment_strategy=OverpaymentStrategy.REDUCE_TERM,
    )
    ctx = team.ctx("owner", "owner")
    loans.add_cost_component(
        team.factory,
        ctx,
        loan_id,
        name="Bank fee",
        mode="fixed",
        rate_bp=None,
        fixed=_money(2_500),
        effective_from=date(2026, 1, 1),
        effective_to=None,
    )
    loans.add_overpayment(
        team.factory,
        ctx,
        loan_id,
        date_value=date(2026, 7, 1),
        amount=_money(500_000),
        note="Bonus",
    )
    data = loan_schedule.loan_schedule(team.factory, ctx, loan_id)
    assert data.error_code is None
    assert data.schedule is not None and data.baseline is not None
    assert data.summary is not None
    assert data.summary == summarize_schedule(data.schedule, data.summary.as_of)
    assert data.has_overpayments
    assert data.schedule.rows != data.baseline.rows
    assert data.summary.total_costs.amount_minor > 0
    assert data.summary.total_overpayments.amount_minor > 0
    assert data.view.day_count is DayCount.MONTHLY
    assert data.view.reference_rate_values == ()


def test_viewer_can_read_a_loan_schedule(team: WorkspaceDb) -> None:
    loan_id = _create(team)
    data = loan_schedule.loan_schedule(team.factory, team.ctx("viewer", "viewer"), loan_id)
    assert data.error_code is None
    assert data.schedule is not None and data.schedule.rows


def test_variable_rate_values_plus_margin_form_the_timeline(team: WorkspaceDb) -> None:
    ctx = team.ctx("owner", "owner")
    rate_id = loans.create_reference_rate(team.factory, ctx, name="WIBOR 3M")
    loans.add_reference_rate_value(
        team.factory,
        ctx,
        rate_id,
        effective_from=date(2026, 1, 1),
        value_bp=400,
        high_rate_confirmed=False,
    )
    loans.add_reference_rate_value(
        team.factory,
        ctx,
        rate_id,
        effective_from=date(2027, 1, 1),
        value_bp=500,
        high_rate_confirmed=False,
    )
    loan_id = _create(
        team,
        name="Variable mortgage",
        rate_mode=RateMode.VARIABLE,
        fixed_rate_bp=None,
        reference_rate_id=rate_id,
        margin_bp=150,
    )
    data = loan_schedule.loan_schedule(team.factory, ctx, loan_id)
    assert data.error_code is None and data.schedule is not None
    assert data.view.reference_rate_values
    assert [row.annual_rate_bp for row in data.schedule.rows[:11]] == [550] * 11
    assert data.schedule.rows[11].annual_rate_bp == 650


def test_a_tranched_loan_accrues_interest_only_on_drawn_money(
    team: WorkspaceDb,
) -> None:
    ctx = team.ctx("owner", "owner")
    loan_id = _create(
        team,
        principal_original=_money(50_000_000),
        origination_date=date(2026, 1, 1),
        first_payment_date=date(2026, 2, 15),
        term_months=60,
        payment_day=15,
        drawdown_mode="tranches",
        interest_only_months=24,
        day_count="actual_365",
    )
    for day, amount in (
        (date(2026, 1, 15), 20_000_000),
        (date(2026, 3, 10), 15_000_000),
        (date(2026, 6, 1), 15_000_000),
    ):
        loans.add_transfer(
            team.factory,
            ctx,
            loan_id,
            date_value=day,
            amount=_money(amount),
        )

    data = loan_schedule.loan_schedule(team.factory, ctx, loan_id)
    assert data.error_code is None and data.schedule is not None
    rows = data.schedule.rows
    assert len(rows) == 60
    assert [row.transfer.amount_minor for row in rows[:6]] == [
        0,
        15_000_000,
        0,
        0,
        15_000_000,
        0,
    ]
    assert rows[0].opening.amount_minor == 20_000_000
    assert rows[0].interest.amount_minor == 93_425
    assert rows[0].principal.amount_minor == 0
    assert rows[1].opening.amount_minor == 20_000_000
    assert rows[2].opening.amount_minor == 35_000_000
    assert rows[4].opening.amount_minor == 35_000_000
    assert rows[5].opening.amount_minor == 50_000_000
    assert rows[6].opening.amount_minor == 50_000_000
    assert rows[24].principal.amount_minor > 0
    assert data.summary is not None
    assert data.summary.percent_repaid_bp == 0
    assert data.summary.drawn_principal.amount_minor == 20_000_000
    assert data.summary.undrawn_principal.amount_minor == 30_000_000


def test_a_future_first_transfer_does_not_create_zero_payment_rows(
    team: WorkspaceDb,
) -> None:
    ctx = team.ctx("owner", "owner")
    loan_id = _create(
        team,
        principal_original=_money(20_000_000),
        first_payment_date=date(2026, 4, 1),
        term_months=4,
        drawdown_mode="tranches",
    )
    loans.add_transfer(
        team.factory,
        ctx,
        loan_id,
        date_value=date(2026, 6, 15),
        amount=_money(20_000_000),
    )
    data = loan_schedule.loan_schedule(team.factory, ctx, loan_id)
    assert data.schedule is not None and data.summary is not None
    assert [row.date for row in data.schedule.rows] == [
        date(2026, 7, 1),
        date(2026, 8, 1),
        date(2026, 9, 1),
        date(2026, 10, 1),
    ]
    assert data.summary.next_payment_date == date(2026, 7, 1)
    assert all(row.installment_total.amount_minor > 0 for row in data.schedule.rows)


def test_a_schedule_error_returns_the_code_and_no_schedule(team: WorkspaceDb) -> None:
    ctx = team.ctx("owner", "owner")
    with team.factory.begin() as session:
        LoanRepository(session, ctx).create(
            name="No rate loan",
            kind="annuity",
            currency="EUR",
            principal_original_minor=100_000,
            origination_date=date(2026, 1, 1),
            first_payment_date=date(2026, 2, 1),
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
        loan_id = LoanRepository(session, ctx).ordered()[0].id
    data = loan_schedule.loan_schedule(team.factory, ctx, loan_id)
    assert data.schedule is None and data.summary is None
    assert data.error_code == "missing_rate"


def test_day_count_is_passed_to_the_engine(team: WorkspaceDb) -> None:
    loan_id = _create(team, day_count="actual_365")
    data = loan_schedule.loan_schedule(team.factory, team.ctx("owner", "owner"), loan_id)
    assert data.view.day_count is DayCount.ACTUAL_365
    assert data.schedule is not None and data.schedule.rows
    # The first actual/365 period runs from 1 Jan to 1 Feb: 31 days.
    expected = (30_000_000 * 550 * 31 * 2 + 3_650_000) // (2 * 3_650_000)
    assert data.schedule.rows[0].interest.amount_minor == expected


def test_invalid_day_count_is_refused(team: WorkspaceDb) -> None:
    with pytest.raises(LoanValidationError):
        _create(team, day_count="weekly")


def test_a_fixed_loan_can_switch_to_a_reference_rate_and_back(team: WorkspaceDb) -> None:
    ctx = team.ctx("owner", "owner")
    rate_id = loans.create_reference_rate(team.factory, ctx, name="WIBOR 3M")
    loans.add_reference_rate_value(
        team.factory,
        ctx,
        rate_id,
        effective_from=date(2026, 1, 1),
        value_bp=400,
        high_rate_confirmed=False,
    )
    loans.add_reference_rate_value(
        team.factory,
        ctx,
        rate_id,
        effective_from=date(2026, 7, 1),
        value_bp=450,
        high_rate_confirmed=False,
    )
    loans.add_reference_rate_value(
        team.factory,
        ctx,
        rate_id,
        effective_from=date(2028, 1, 1),
        value_bp=500,
        high_rate_confirmed=False,
    )
    loan_id = _create(team, term_months=48)
    loans.add_rate_change(
        team.factory,
        ctx,
        loan_id,
        effective_from=date(2027, 1, 1),
        mode="variable",
        reference_rate_id=rate_id,
        margin_bp=150,
        high_rate_confirmed=False,
    )
    loans.add_rate_change(
        team.factory,
        ctx,
        loan_id,
        effective_from=date(2029, 1, 1),
        rate_bp=700,
        high_rate_confirmed=False,
    )
    data = loan_schedule.loan_schedule(team.factory, ctx, loan_id)
    assert data.error_code is None and data.schedule is not None
    rates = {(row.date.year, row.date.month): row.annual_rate_bp for row in data.schedule.rows}
    assert rates[(2026, 12)] == 550
    assert rates[(2027, 1)] == 600
    assert rates[(2028, 1)] == 650
    assert rates[(2029, 1)] == 700
    assert [change.mode for change in data.view.rate_changes] == [
        RateMode.FIXED,
        RateMode.VARIABLE,
        RateMode.FIXED,
    ]
    assert data.view.rate_changes[1].effective_rate_bp == 600

    used_by = loans.list_reference_rates(team.factory, ctx).rates[0].used_by
    assert [reference.id for reference in used_by] == [loan_id]
    with pytest.raises(loans.LoanError) as error:
        loans.delete_reference_rate(team.factory, ctx, rate_id)
    assert error.value.code == "reference_rate_in_use"


def test_a_new_reference_value_reprices_its_variable_segment(team: WorkspaceDb) -> None:
    ctx = team.ctx("owner", "owner")
    rate_id = loans.create_reference_rate(team.factory, ctx, name="WIBOR 3M")
    loans.add_reference_rate_value(
        team.factory,
        ctx,
        rate_id,
        effective_from=date(2026, 1, 1),
        value_bp=400,
        high_rate_confirmed=False,
    )
    loan_id = _create(team, term_months=36)
    loans.add_rate_change(
        team.factory,
        ctx,
        loan_id,
        effective_from=date(2027, 1, 1),
        mode="variable",
        reference_rate_id=rate_id,
        margin_bp=150,
        high_rate_confirmed=False,
    )
    loans.add_reference_rate_value(
        team.factory,
        ctx,
        rate_id,
        effective_from=date(2027, 7, 1),
        value_bp=500,
        high_rate_confirmed=False,
    )
    data = loan_schedule.loan_schedule(team.factory, ctx, loan_id)
    assert data.error_code is None and data.schedule is not None
    rates = {(row.date.year, row.date.month): row.annual_rate_bp for row in data.schedule.rows}
    assert rates[(2027, 6)] == 550
    assert rates[(2027, 7)] == 650


def _schedule_after(team: WorkspaceDb, loan_id, day: date):
    owner = team.ctx("owner", "owner")
    with team.factory() as session:
        inputs = loan_schedule.load_loan_schedule_inputs_in_session(session, owner, loan_id, day)
    return loan_schedule.build_inputs_schedule(inputs)


def _assert_same_remaining_rows(before, after, day: date) -> None:
    expected = [row for row in before.rows if row.date > day]
    assert [replace(row, n=index) for index, row in enumerate(expected, 1)] == list(after.rows)


def test_confirming_a_shortened_annuity_preserves_installments_payoff_and_interest(
    team: WorkspaceDb,
) -> None:
    loan_id = _create(
        team, principal_original=_money(12_000_000), fixed_rate_bp=600, term_months=24
    )
    ctx = team.ctx("owner", "owner")
    loans.add_overpayment(
        team.factory,
        ctx,
        loan_id,
        date_value=date(2026, 2, 1),
        amount=_money(3_000_000),
        note="",
    )
    day = date(2026, 3, 1)
    before = _schedule_after(team, loan_id, day)
    loan_payments.create_loan_checkpoint(
        team.factory, ctx, loan_id, as_of=day, remaining_principal=_money(8_038_946)
    )
    after = _schedule_after(team, loan_id, day)
    summary = summarize_schedule(after, day)
    assert summary.next_installment == _money(531_848)
    assert summary.payoff_date == date(2027, 7, 1)
    assert summary.remaining_interest == _money(341_131)
    _assert_same_remaining_rows(before, after, day)
    data = loan_schedule.loan_schedule(team.factory, ctx, loan_id)
    assert data.baseline is not None
    assert data.baseline.rows == after.rows
    with team.factory() as session:
        valuation_date = date(2027, 2, 1)
        assert loan_links.loan_balance_at(session, ctx, loan_id, valuation_date) == next(
            row.closing for row in before.rows if row.date == valuation_date
        )


@pytest.mark.parametrize(
    ("kind", "strategy", "installment_override", "day_count"),
    [
        ("annuity", "reduce_installment", None, "monthly"),
        ("annuity", "reduce_term", _money(600_000), "monthly"),
        ("equal_principal", "reduce_term", None, "monthly"),
        ("annuity", "reduce_installment", None, "actual_365"),
        ("annuity", "reduce_term", None, "actual_365"),
    ],
)
def test_matching_checkpoint_preserves_other_repayment_modes(
    team: WorkspaceDb, kind, strategy, installment_override, day_count
) -> None:
    loan_id = _create(
        team,
        principal_original=_money(12_000_000),
        term_months=24,
        kind=kind,
        overpayment_strategy=strategy,
        installment_override=installment_override,
        day_count=day_count,
    )
    ctx = team.ctx("owner", "owner")
    loans.add_overpayment(
        team.factory,
        ctx,
        loan_id,
        date_value=date(2026, 2, 1),
        amount=_money(2_000_000),
        note="",
    )
    day = date(2026, 3, 1)
    before = _schedule_after(team, loan_id, day)
    loan_payments.create_loan_checkpoint(
        team.factory,
        ctx,
        loan_id,
        as_of=day,
        remaining_principal=next(row.closing for row in before.rows if row.date == day),
    )
    _assert_same_remaining_rows(before, _schedule_after(team, loan_id, day), day)


def test_matching_checkpoints_follow_previous_changed_balance_and_future_rate_reset(
    team: WorkspaceDb,
) -> None:
    team.clock = FixedClock("2026-07-14T12:00:00+00:00")
    loan_id = _create(
        team, principal_original=_money(12_000_000), fixed_rate_bp=600, term_months=24
    )
    ctx = team.ctx("owner", "owner")
    loans.add_overpayment(
        team.factory,
        ctx,
        loan_id,
        date_value=date(2026, 2, 1),
        amount=_money(2_000_000),
        note="",
    )
    loans.add_overpayment(
        team.factory,
        ctx,
        loan_id,
        date_value=date(2026, 5, 1),
        amount=_money(2_000_000),
        note="",
    )
    loans.add_rate_change(
        team.factory,
        ctx,
        loan_id,
        effective_from=date(2026, 8, 1),
        rate_bp=900,
        high_rate_confirmed=False,
    )
    changed_day = date(2026, 4, 1)
    day = date(2026, 6, 1)
    original = _schedule_after(team, loan_id, day)
    changed_balance = _money(11_234_567)
    loan_payments.create_loan_checkpoint(
        team.factory, ctx, loan_id, as_of=changed_day, remaining_principal=changed_balance
    )
    before = _schedule_after(team, loan_id, day)
    assert before.starting_balance == changed_balance
    assert before.rows[0].installment_total != next(
        row.installment_total for row in original.rows if row.date > changed_day
    )
    for matching_day in (date(2026, 5, 1), day):
        balance = next(row.closing for row in before.rows if row.date == matching_day)
        loan_payments.create_loan_checkpoint(
            team.factory, ctx, loan_id, as_of=matching_day, remaining_principal=balance
        )
    after = _schedule_after(team, loan_id, day)
    assert after.rows[0].annual_rate_bp == 600
    assert after.rows[1].annual_rate_bp == 900
    assert after.rows[0].installment_total != after.rows[1].installment_total
    _assert_same_remaining_rows(before, after, day)


def test_tranche_checkpoint_preserves_interest_only_boundary_and_later_draw(
    team: WorkspaceDb,
) -> None:
    loan_id = _create(
        team,
        principal_original=_money(12_000_000),
        term_months=6,
        drawdown_mode="tranches",
        interest_only_months=4,
    )
    ctx = team.ctx("owner", "owner")
    for day, amount in ((date(2026, 1, 1), 8_000_000), (date(2026, 6, 1), 4_000_000)):
        loans.add_transfer(team.factory, ctx, loan_id, date_value=day, amount=_money(amount))
    day = date(2026, 3, 1)
    before = _schedule_after(team, loan_id, day)
    loan_payments.create_loan_checkpoint(
        team.factory,
        ctx,
        loan_id,
        as_of=day,
        remaining_principal=next(row.closing for row in before.rows if row.date == day),
    )
    after = _schedule_after(team, loan_id, day)
    assert after.rows[0].principal.amount_minor == 0
    assert after.rows[1].principal.amount_minor == 0
    assert after.rows[2].transfer.amount_minor == 4_000_000
    _assert_same_remaining_rows(before, after, day)


def test_matching_zero_checkpoint_between_draws_keeps_due_dates(team: WorkspaceDb) -> None:
    loan_id = _create(
        team,
        principal_original=_money(12_000_000),
        fixed_rate_bp=600,
        term_months=6,
        drawdown_mode="tranches",
    )
    ctx = team.ctx("owner", "owner")
    for day, amount in ((date(2026, 1, 1), 8_000_000), (date(2026, 5, 1), 4_000_000)):
        loans.add_transfer(team.factory, ctx, loan_id, date_value=day, amount=_money(amount))
    day = date(2026, 2, 1)
    loans.add_overpayment(
        team.factory,
        ctx,
        loan_id,
        date_value=day,
        amount=_money(8_000_000),
        note="",
    )
    before = _schedule_after(team, loan_id, day)
    assert before.rows[0].closing == _money(0)
    loan_payments.create_loan_checkpoint(
        team.factory, ctx, loan_id, as_of=day, remaining_principal=_money(0)
    )
    after = _schedule_after(team, loan_id, day)
    assert after.rows[0].date == date(2026, 3, 1)
    assert summarize_schedule(after, day).payoff_date == date(2026, 7, 1)
    _assert_same_remaining_rows(before, after, day)


def test_new_checkpoint_recovers_from_an_earlier_unusable_projection(team: WorkspaceDb) -> None:
    loan_id = _create(
        team,
        principal_original=_money(12_000_000),
        fixed_rate_bp=600,
        term_months=24,
        installment_override=_money(100_000),
    )
    ctx = team.ctx("owner", "owner")
    loan_payments.create_loan_checkpoint(
        team.factory,
        ctx,
        loan_id,
        as_of=date(2026, 2, 1),
        remaining_principal=_money(100_000_000),
    )
    broken = loan_schedule.loan_schedule(team.factory, ctx, loan_id)
    assert broken.error_code == "negative_amortization"
    day = date(2026, 3, 1)
    confirmed = _money(10_000_000)
    loan_payments.create_loan_checkpoint(
        team.factory, ctx, loan_id, as_of=day, remaining_principal=confirmed
    )
    recovered = _schedule_after(team, loan_id, day)
    assert recovered.starting_balance == confirmed
    assert recovered.rows[0].installment_total == _money(100_000)


def test_lifetime_summary_preserves_history_interest_at_a_matching_checkpoint(
    team: WorkspaceDb,
) -> None:
    loan_id = _create(
        team, principal_original=_money(12_000_000), fixed_rate_bp=600, term_months=24
    )
    ctx = team.ctx("owner", "owner")
    before = loan_schedule.loan_schedule(team.factory, ctx, loan_id)
    assert before.schedule is not None
    balance = next(row.closing for row in before.schedule.rows if row.date == date(2026, 3, 1))
    loan_payments.create_loan_checkpoint(
        team.factory, ctx, loan_id, as_of=date(2026, 3, 1), remaining_principal=balance
    )
    data = loan_schedule.loan_schedule(team.factory, ctx, loan_id)
    assert data.error_code is None and data.schedule is not None and data.summary is not None
    assert data.summary == summarize_schedule(data.schedule, data.summary.as_of)
    assert data.summary.remaining_interest == _money(646_695)
    # summarize_schedule() itself stays checkpoint-forward (unchanged).
    assert data.summary.total_interest == _money(646_695)
    assert data.lifetime is not None
    assert data.lifetime.coverage_start == date(2026, 1, 1)
    assert data.lifetime.coverage_end == date(2028, 1, 1)
    assert data.lifetime.prior_unknown is False
    assert data.lifetime.recorded_interest == _money(0)
    assert data.lifetime.estimated_interest == _money(764_336)
    assert data.lifetime.lifetime_interest == _money(764_336)
    assert data.lifetime.remaining_interest == _money(646_695)
    assert data.lifetime.lifetime_interest.amount_minor == 117_641 + 646_695


def test_lifetime_costs_preserve_history_and_remaining_costs_at_a_checkpoint(
    team: WorkspaceDb,
) -> None:
    loan_id = _create(
        team, principal_original=_money(12_000_000), fixed_rate_bp=600, term_months=24
    )
    ctx = team.ctx("owner", "owner")
    loans.add_cost_component(
        team.factory,
        ctx,
        loan_id,
        name="Fee",
        mode="fixed",
        rate_bp=None,
        fixed=_money(2_500),
        effective_from=date(2026, 1, 1),
        effective_to=None,
    )
    loans.add_cost_component(
        team.factory,
        ctx,
        loan_id,
        name="Insurance",
        mode="percent",
        rate_bp=50,
        fixed=None,
        effective_from=date(2026, 1, 1),
        effective_to=None,
    )
    before = loan_schedule.loan_schedule(team.factory, ctx, loan_id)
    assert before.schedule is not None and before.summary is not None
    full_costs = before.summary.total_costs
    assert full_costs.amount_minor > 0
    balance = next(row.closing for row in before.schedule.rows if row.date == date(2026, 3, 1))
    loan_payments.create_loan_checkpoint(
        team.factory, ctx, loan_id, as_of=date(2026, 3, 1), remaining_principal=balance
    )
    data = loan_schedule.loan_schedule(team.factory, ctx, loan_id)
    assert data.schedule is not None and data.summary is not None
    assert data.lifetime is not None
    assert data.lifetime.lifetime_costs == full_costs
    assert data.lifetime.remaining_costs == data.summary.remaining_costs
    history_costs = sum(
        row.costs.amount_minor for row in before.schedule.rows if row.date <= date(2026, 3, 1)
    )
    assert history_costs > 0
    assert data.lifetime.estimated_costs.amount_minor == full_costs.amount_minor
    assert data.summary.total_costs.amount_minor == full_costs.amount_minor - history_costs


def test_current_balance_entry_starts_coverage_at_the_earliest_checkpoint_and_keeps_prior_unknown(
    team: WorkspaceDb,
) -> None:
    loan_id = _create(
        team,
        entry_path="current",
        name="Car loan",
        principal_original=_money(12_000_000),
        current_balance=_money(12_000_000),
        balance_date=date(2026, 2, 1),
        origination_date=None,
        first_payment_date=date(2026, 3, 1),
        term_months=12,
        fixed_rate_bp=600,
    )
    ctx = team.ctx("owner", "owner")
    loans.add_cost_component(
        team.factory,
        ctx,
        loan_id,
        name="Admin fee",
        mode="fixed",
        rate_bp=None,
        fixed=_money(1_000),
        effective_from=date(2026, 1, 1),
        effective_to=None,
    )
    data = loan_schedule.loan_schedule(team.factory, ctx, loan_id)
    assert data.schedule is not None and data.summary is not None and data.lifetime is not None
    assert data.lifetime.coverage_start == date(2026, 2, 1)
    assert data.lifetime.coverage_end == data.summary.payoff_date
    assert data.lifetime.prior_unknown is True
    assert data.lifetime.prior_interest_unknown is True
    assert data.lifetime.prior_costs_unknown is True
    assert data.lifetime.estimated_interest == data.summary.total_interest
    assert data.lifetime.lifetime_interest == data.summary.total_interest
    assert data.lifetime.estimated_costs == data.summary.total_costs
    assert data.lifetime.lifetime_costs == data.summary.total_costs
    assert data.lifetime.recorded_count == 0


def test_repeated_matching_checkpoints_preserve_the_full_lifetime(team: WorkspaceDb) -> None:
    loan_id = _create(
        team, principal_original=_money(12_000_000), fixed_rate_bp=600, term_months=24
    )
    ctx = team.ctx("owner", "owner")
    full = loan_schedule.loan_schedule(team.factory, ctx, loan_id)
    assert full.schedule is not None
    march = next(row.closing for row in full.schedule.rows if row.date == date(2026, 3, 1))
    july = next(row.closing for row in full.schedule.rows if row.date == date(2026, 7, 1))
    team.clock = FixedClock("2026-07-15T12:00:00+00:00")
    ctx = team.ctx("owner", "owner")
    loan_payments.create_loan_checkpoint(
        team.factory, ctx, loan_id, as_of=date(2026, 3, 1), remaining_principal=march
    )
    loan_payments.create_loan_checkpoint(
        team.factory, ctx, loan_id, as_of=date(2026, 7, 1), remaining_principal=july
    )
    data = loan_schedule.loan_schedule(team.factory, ctx, loan_id)
    assert data.schedule is not None and data.lifetime is not None
    assert data.lifetime.coverage_start == date(2026, 1, 1)
    assert data.lifetime.estimated_interest == _money(764_336)
    assert data.lifetime.lifetime_interest == _money(764_336)
    assert data.lifetime.remaining_interest.amount_minor < 646_695


@pytest.mark.parametrize(
    ("day", "balance_minor", "history_rows_through"),
    [
        (date(2026, 3, 15), 10_500_000, date(2026, 3, 1)),
        (date(2026, 4, 1), 10_000_000, date(2026, 4, 1)),
    ],
)
def test_changed_and_off_cycle_checkpoints_preserve_prior_projected_segments(
    team: WorkspaceDb, day: date, balance_minor: int, history_rows_through: date
) -> None:
    loan_id = _create(
        team, principal_original=_money(12_000_000), fixed_rate_bp=600, term_months=24
    )
    ctx = team.ctx("owner", "owner")
    full = loan_schedule.loan_schedule(team.factory, ctx, loan_id)
    assert full.schedule is not None
    history_interest = sum(
        row.interest.amount_minor for row in full.schedule.rows if row.date <= history_rows_through
    )
    assert history_interest > 0
    team.clock = FixedClock("2026-05-01T12:00:00+00:00")
    ctx = team.ctx("owner", "owner")
    loan_payments.create_loan_checkpoint(
        team.factory, ctx, loan_id, as_of=day, remaining_principal=_money(balance_minor)
    )
    data = loan_schedule.loan_schedule(team.factory, ctx, loan_id)
    assert data.schedule is not None and data.lifetime is not None
    assert data.lifetime.coverage_start == date(2026, 1, 1)
    assert data.lifetime.prior_unknown is False
    forward_interest = sum(row.interest.amount_minor for row in data.schedule.rows)
    assert data.summary is not None
    assert data.summary.total_interest.amount_minor == forward_interest
    assert data.lifetime.estimated_interest.amount_minor == history_interest + forward_interest
    assert data.lifetime.lifetime_interest == data.lifetime.estimated_interest


def test_current_balance_entry_with_later_checkpoint_keeps_earliest_coverage_and_history(
    team: WorkspaceDb,
) -> None:
    loan_id = _create(
        team,
        entry_path="current",
        name="Car loan",
        principal_original=_money(12_000_000),
        current_balance=_money(12_000_000),
        balance_date=date(2026, 2, 1),
        origination_date=None,
        first_payment_date=date(2026, 3, 1),
        term_months=24,
        fixed_rate_bp=600,
    )
    team.clock = FixedClock("2026-07-01T12:00:00+00:00")
    ctx = team.ctx("owner", "owner")
    loan_payments.create_loan_checkpoint(
        team.factory,
        ctx,
        loan_id,
        as_of=date(2026, 6, 1),
        remaining_principal=_money(10_000_000),
    )
    data = loan_schedule.loan_schedule(team.factory, ctx, loan_id)
    assert data.schedule is not None and data.lifetime is not None
    assert data.lifetime.coverage_start == date(2026, 2, 1)
    assert data.lifetime.prior_unknown is True
    forward_interest = sum(row.interest.amount_minor for row in data.schedule.rows)
    assert data.lifetime.estimated_interest.amount_minor > forward_interest
    assert data.lifetime.lifetime_interest == data.lifetime.estimated_interest


def test_an_earlier_unreplayable_segment_stays_unknown_until_a_later_checkpoint(
    team: WorkspaceDb,
) -> None:
    loan_id = _create(
        team,
        principal_original=_money(12_000_000),
        fixed_rate_bp=600,
        term_months=24,
        installment_override=_money(100_000),
    )
    ctx = team.ctx("owner", "owner")
    loan_payments.create_loan_checkpoint(
        team.factory,
        ctx,
        loan_id,
        as_of=date(2026, 2, 1),
        remaining_principal=_money(100_000_000),
    )
    broken = loan_schedule.loan_schedule(team.factory, ctx, loan_id)
    assert broken.error_code == "negative_amortization"
    confirmed = _money(10_000_000)
    loan_payments.create_loan_checkpoint(
        team.factory, ctx, loan_id, as_of=date(2026, 3, 1), remaining_principal=confirmed
    )
    data = loan_schedule.loan_schedule(team.factory, ctx, loan_id)
    assert data.error_code is None and data.schedule is not None and data.summary is not None
    assert data.schedule.starting_balance == confirmed
    assert data.lifetime is not None
    assert data.lifetime.coverage_start == date(2026, 3, 1)
    assert data.lifetime.coverage_end == data.summary.payoff_date
    assert data.lifetime.prior_unknown is True
    assert data.lifetime.prior_interest_unknown is True
    assert data.lifetime.prior_costs_unknown is True
    forward_interest = sum(row.interest.amount_minor for row in data.schedule.rows)
    assert data.summary is not None
    assert data.summary.total_interest.amount_minor == forward_interest
    # The base projection failed, so no earlier history is invented or retained.
    assert data.lifetime.estimated_interest.amount_minor == forward_interest
    assert data.lifetime.lifetime_interest == data.lifetime.estimated_interest


def test_a_broken_base_projection_can_recover_from_a_current_balance_checkpoint(
    team: WorkspaceDb,
) -> None:
    loan_id = _create(
        team,
        principal_original=_money(12_000_000),
        fixed_rate_bp=600,
        term_months=24,
        installment_override=_money(50_000),
    )
    ctx = team.ctx("owner", "owner")
    loan_payments.create_loan_checkpoint(
        team.factory,
        ctx,
        loan_id,
        as_of=date(2026, 3, 1),
        remaining_principal=_money(5_000_000),
    )
    data = loan_schedule.loan_schedule(team.factory, ctx, loan_id)
    assert data.error_code is None and data.schedule is not None and data.summary is not None
    assert data.schedule.starting_balance == _money(5_000_000)
    assert data.lifetime is not None
    assert data.lifetime.coverage_start == date(2026, 3, 1)
    assert data.lifetime.prior_unknown is True
    forward_interest = sum(row.interest.amount_minor for row in data.schedule.rows)
    assert data.summary.total_interest.amount_minor == forward_interest
    assert data.lifetime.estimated_interest.amount_minor == forward_interest


def test_recorded_payments_replace_matching_rows_without_double_counting(
    team: WorkspaceDb,
) -> None:
    loan_id = _create(
        team,
        principal_original=_money(30_000),
        fixed_rate_bp=0,
        term_months=3,
    )
    ctx = team.ctx("owner", "owner")
    schedule = loan_schedule.loan_schedule(team.factory, ctx, loan_id).schedule
    assert schedule is not None
    first, second, _third = schedule.rows

    def pay(day: date, kind: str, total: int, **parts: int) -> None:
        loan_payments.create_loan_payment(
            team.factory,
            ctx,
            loan_id,
            date_value=day,
            kind=kind,
            total=_money(total),
            principal=_money(parts.get("principal", 0)),
            interest=_money(parts.get("interest", 0)),
            costs=_money(parts.get("costs", 0)),
            overpayment=_money(parts.get("overpayment", 0)),
        )

    pay(
        first.date,
        "installment",
        9_000,
        principal=6_000,
        interest=2_000,
        costs=500,
        overpayment=500,
    )
    pay(
        first.date,
        "installment",
        5_500,
        principal=4_000,
        interest=1_000,
        costs=250,
        overpayment=250,
    )
    pay(
        date(2026, 2, 15),
        "installment",
        2_000,
        principal=1_500,
        interest=200,
        costs=50,
        overpayment=250,
    )
    pay(second.date, "overpayment", 700, overpayment=700)
    pay(date(2026, 4, 15), "installment", 1_000, principal=1_000)

    data = loan_schedule.loan_schedule(team.factory, ctx, loan_id)
    assert data.schedule is not None and data.summary is not None
    assert data.summary == summarize_schedule(data.schedule, data.summary.as_of)
    lifetime = data.lifetime
    assert lifetime is not None
    assert lifetime.recorded_count == 4
    assert lifetime.recorded_start == first.date
    assert lifetime.recorded_end == second.date
    assert lifetime.recorded_interest == _money(3_200)
    assert lifetime.recorded_costs == _money(800)
    assert lifetime.recorded_principal == _money(11_500)
    assert lifetime.recorded_overpayment == _money(1_700)
    assert lifetime.recorded_total == _money(17_200)
    # The first row is replaced once, the early installment replaces the second,
    # and the standalone overpayment does not replace any row.
    assert lifetime.estimated_principal == _money(10_000)
    assert lifetime.estimated_interest == _money(0)
    assert lifetime.estimated_costs == _money(0)
    assert lifetime.estimated_overpayment == _money(0)
    assert lifetime.estimated_total == _money(10_000)
    assert lifetime.lifetime_interest == _money(3_200)
    assert lifetime.lifetime_costs == _money(800)
    assert lifetime.lifetime_paid == _money(27_200)
    assert lifetime.remaining_interest == _money(0)
    assert lifetime.remaining_costs == _money(0)


def test_recorded_payment_replaces_a_history_row_at_a_checkpoint(team: WorkspaceDb) -> None:
    loan_id = _create(
        team, principal_original=_money(12_000_000), fixed_rate_bp=600, term_months=24
    )
    ctx = team.ctx("owner", "owner")
    before = loan_schedule.loan_schedule(team.factory, ctx, loan_id)
    assert before.schedule is not None
    february = before.schedule.rows[0]
    balance = next(row.closing for row in before.schedule.rows if row.date == date(2026, 3, 1))
    loan_payments.create_loan_checkpoint(
        team.factory, ctx, loan_id, as_of=date(2026, 3, 1), remaining_principal=balance
    )
    loan_payments.create_loan_payment(
        team.factory,
        ctx,
        loan_id,
        date_value=february.date,
        kind="installment",
        total=_money(531_000),
        principal=_money(470_000),
        interest=_money(60_000),
        costs=_money(1_000),
        overpayment=_money(0),
    )
    data = loan_schedule.loan_schedule(team.factory, ctx, loan_id)
    assert data.schedule is not None and data.summary is not None
    assert data.lifetime is not None
    lifetime = data.lifetime
    assert lifetime.recorded_count == 1
    assert lifetime.recorded_interest == _money(60_000)
    assert lifetime.recorded_costs == _money(1_000)
    assert lifetime.recorded_total == _money(531_000)
    assert lifetime.coverage_start == date(2026, 1, 1)
    assert lifetime.prior_unknown is False
    # Row 1's projected interest (600.00) was replaced by the actual 600.00; row 2 remains
    # estimated (576.41) plus the forward schedule interest (6,466.95).
    assert lifetime.estimated_interest == _money(57_641 + 646_695)
    assert lifetime.lifetime_interest == _money(60_000 + 57_641 + 646_695)
    assert lifetime.remaining_interest == _money(646_695)


def test_tranched_lifetime_coverage_starts_at_first_transfer_and_no_transfer_is_not_drawn(
    team: WorkspaceDb,
) -> None:
    loan_id = _create(
        team,
        principal_original=_money(12_000_000),
        fixed_rate_bp=600,
        term_months=6,
        first_payment_date=date(2026, 2, 1),
        drawdown_mode="tranches",
        interest_only_months=0,
    )
    ctx = team.ctx("owner", "owner")
    not_drawn = loan_schedule.loan_schedule(team.factory, ctx, loan_id)
    assert not_drawn.error_code is None and not_drawn.schedule is not None
    assert not_drawn.schedule.rows == ()
    assert not_drawn.lifetime is not None
    assert not_drawn.lifetime.coverage_start is None
    assert not_drawn.lifetime.coverage_end is None
    assert not_drawn.lifetime.lifetime_interest == _money(0)
    assert not_drawn.lifetime.lifetime_costs == _money(0)
    assert not_drawn.lifetime.prior_unknown is False

    loans.add_transfer(
        team.factory,
        ctx,
        loan_id,
        date_value=date(2026, 1, 15),
        amount=_money(8_000_000),
    )
    drawn = loan_schedule.loan_schedule(team.factory, ctx, loan_id)
    assert drawn.schedule is not None and drawn.summary is not None and drawn.lifetime is not None
    assert drawn.schedule.rows
    assert drawn.lifetime.coverage_start == date(2026, 1, 15)
    assert drawn.lifetime.coverage_end == drawn.summary.payoff_date
    assert drawn.lifetime.prior_unknown is False
    assert drawn.lifetime.estimated_interest == drawn.summary.total_interest
    assert drawn.lifetime.estimated_interest.amount_minor > 0

    balance = next(row.closing for row in drawn.schedule.rows if row.date == date(2026, 3, 1))
    loan_payments.create_loan_checkpoint(
        team.factory, ctx, loan_id, as_of=date(2026, 3, 1), remaining_principal=balance
    )
    confirmed = loan_schedule.loan_schedule(team.factory, ctx, loan_id)
    assert confirmed.schedule is not None and confirmed.lifetime is not None
    assert confirmed.lifetime.coverage_start == date(2026, 1, 15)
    assert confirmed.lifetime.estimated_interest == drawn.summary.total_interest


def test_lifetime_counts_a_recorded_linked_overpayment_once_without_invented_interest(
    team: WorkspaceDb,
) -> None:
    loan_id = _create(
        team,
        principal_original=_money(12_000_000),
        fixed_rate_bp=0,
        term_months=12,
    )
    ctx = team.ctx("owner", "owner")
    loans.add_overpayment(
        team.factory,
        ctx,
        loan_id,
        date_value=date(2026, 2, 1),
        amount=_money(1_200_000),
        note="Bonus",
    )
    plan = loans.get_loan(team.factory, ctx, loan_id).overpayments[0]
    loan_payments.create_loan_payment(
        team.factory,
        ctx,
        loan_id,
        date_value=date(2026, 2, 1),
        kind="overpayment",
        total=_money(1_200_000),
        planned_overpayment_id=plan.id,
    )
    data = loan_schedule.loan_schedule(team.factory, ctx, loan_id)
    assert data.schedule is not None and data.summary is not None and data.lifetime is not None
    lifetime = data.lifetime
    assert data.summary.total_paid == _money(12_000_000)
    assert lifetime.recorded_count == 1
    assert lifetime.recorded_total == _money(1_200_000)
    assert lifetime.recorded_overpayment == _money(1_200_000)
    assert lifetime.recorded_interest == _money(0)
    assert lifetime.recorded_costs == _money(0)
    assert lifetime.estimated_interest == _money(0)
    assert lifetime.lifetime_paid == _money(12_000_000)
    assert lifetime.lifetime_interest == _money(0)
    assert lifetime.lifetime_costs == _money(0)
