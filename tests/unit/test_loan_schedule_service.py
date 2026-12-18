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
    ("kind", "strategy", "installment_override"),
    [
        ("annuity", "reduce_installment", None),
        ("annuity", "reduce_term", _money(600_000)),
        ("equal_principal", "reduce_term", None),
    ],
)
def test_matching_checkpoint_preserves_other_repayment_modes(
    team: WorkspaceDb, kind, strategy, installment_override
) -> None:
    loan_id = _create(
        team,
        principal_original=_money(12_000_000),
        term_months=24,
        kind=kind,
        overpayment_strategy=strategy,
        installment_override=installment_override,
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
