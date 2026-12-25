"""Live FIRE loan resolution (F8.12): annual payments, payoff years and visible states."""

from __future__ import annotations

from datetime import date

import pytest

from assetboard.domain.loans import ScheduleError
from assetboard.domain.money import Money
from assetboard.services import fire_loans, loan_payments, loan_schedule, loans
from assetboard.web import fire_loans as fire_loan_web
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
        "principal_original": _money(12_000_000),
        "current_balance": None,
        "balance_date": None,
        "origination_date": date(2026, 1, 1),
        "first_payment_date": date(2026, 2, 1),
        "term_months": 24,
        "payment_day": 1,
        "rate_mode": "fixed",
        "fixed_rate_bp": 600,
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


def _load(team: WorkspaceDb, **overrides) -> fire_loans.FireLoanData:
    return fire_loans.load_fire_loans(
        team.factory,
        team.ctx("viewer", "viewer"),
        currency="EUR",
        **overrides,
    )


def _row(data: fire_loans.FireLoanData, loan_id) -> fire_loans.FireLoanRow:
    return next(row for row in data.rows if row.loan_id == loan_id)


def test_a_plain_loan_annualises_the_next_scheduled_payment(team: WorkspaceDb) -> None:
    loan_id = _create(team)
    data = _load(team)
    row = _row(data, loan_id)
    assert row.state is fire_loans.LoanPlanState.INCLUDED
    assert row.eligible
    assert row.monthly_payment is not None and row.annual_payment is not None
    assert row.annual_payment.amount_minor == row.monthly_payment.amount_minor * 12
    assert row.payoff_year == 2028
    assert data.included_annual_total == row.annual_payment
    assert data.ignored_annual_total == _money(0)
    assert row.current_balance is not None and row.current_balance.amount_minor > 0


def test_regular_overpayment_is_part_of_the_annual_payment(team: WorkspaceDb) -> None:
    plain_id = _create(team)
    extra_id = _create(
        team,
        name="Extra",
        overpayment_mode="fixed_extra",
        overpayment_amount=_money(100_000),
    )
    data = _load(team)
    plain = _row(data, plain_id)
    extra = _row(data, extra_id)
    assert plain.annual_payment is not None and extra.annual_payment is not None
    assert extra.annual_payment.amount_minor > plain.annual_payment.amount_minor
    assert extra.annual_payment.amount_minor > plain.annual_payment.amount_minor
    assert extra.monthly_payment is not None and extra.annual_payment is not None
    assert extra.annual_payment.amount_minor == extra.monthly_payment.amount_minor * 12


def test_a_future_one_off_changes_payoff_not_the_annual_payment(team: WorkspaceDb) -> None:
    base_id = _create(team)
    one_off_id = _create(team, name="One-off")
    ctx = team.ctx("owner", "owner")
    loans.add_overpayment(
        team.factory,
        ctx,
        one_off_id,
        date_value=date(2026, 9, 1),
        amount=_money(3_000_000),
        note="Bonus",
    )
    data = _load(team)
    base = _row(data, base_id)
    one_off = _row(data, one_off_id)
    assert base.annual_payment == one_off.annual_payment
    assert base.monthly_payment == one_off.monthly_payment
    assert one_off.payoff_year is not None and base.payoff_year is not None
    assert one_off.payoff_year < base.payoff_year


def test_ignored_loan_keeps_its_payment_out_of_the_drop(team: WorkspaceDb) -> None:
    loan_id = _create(team)
    data = _load(team, ignored_loan_ids=frozenset({loan_id}))
    row = _row(data, loan_id)
    assert row.state is fire_loans.LoanPlanState.IGNORED
    assert not row.included
    assert row.eligible
    assert data.included_annual_total == _money(0)
    assert data.ignored_annual_total == row.annual_payment


def test_preview_override_turns_ignored_loan_back_on(team: WorkspaceDb) -> None:
    loan_id = _create(team)
    data = _load(
        team,
        ignored_loan_ids=frozenset({loan_id}),
        included_overrides={loan_id: True},
    )
    row = _row(data, loan_id)
    assert row.state is fire_loans.LoanPlanState.INCLUDED
    assert data.included_annual_total == row.annual_payment


def test_paid_off_loan_is_visible_and_excluded(team: WorkspaceDb) -> None:
    loan_id = _create(
        team,
        name="Small",
        principal_original=_money(100_000),
        term_months=1,
        first_payment_date=date(2026, 2, 1),
    )
    data = _load(team)
    row = _row(data, loan_id)
    assert row.state is fire_loans.LoanPlanState.PAID_OFF
    assert not row.eligible
    assert row.annual_payment is None
    assert row.payoff_year == 2026


def test_archived_loan_is_visible_and_excluded(team: WorkspaceDb) -> None:
    loan_id = _create(team)
    loans.archive_loan(team.factory, team.ctx("owner", "owner"), loan_id)
    data = _load(team)
    row = _row(data, loan_id)
    assert row.state is fire_loans.LoanPlanState.ARCHIVED
    assert not row.eligible
    assert row.annual_payment is None


def _remove_anchor(team: WorkspaceDb, loan_id) -> None:
    from assetboard.db.repositories import LoanRepository

    with team.factory.begin() as session:
        loan = LoanRepository(session, team.ctx("owner", "owner")).get_or_raise(loan_id)
        loan.origination_date = None
        loan.principal_original_minor = None


def test_a_broken_schedule_is_a_reason_not_a_crash(team: WorkspaceDb) -> None:
    loan_id = _create(team, name="Broken")
    _remove_anchor(team, loan_id)
    data = _load(team)
    row = _row(data, loan_id)
    assert row.state is fire_loans.LoanPlanState.SCHEDULE_ERROR
    assert row.error_code is not None
    assert not row.eligible


def test_currency_mismatch_is_excluded_without_conversion(team: WorkspaceDb) -> None:
    loan_id = _create(team)
    with team.factory.begin() as session:
        from assetboard.db.repositories import LoanRepository

        loan = LoanRepository(session, team.ctx("owner", "owner")).get_or_raise(loan_id)
        loan.currency = "USD"
    data = _load(team)
    row = _row(data, loan_id)
    assert row.state is fire_loans.LoanPlanState.CURRENCY_MISMATCH
    assert not row.eligible
    assert row.annual_payment is None
    assert data.included_annual_total == _money(0)


def test_installment_plan_is_listed_as_excluded(team: WorkspaceDb) -> None:
    from tests.tenant.factories import make_installment_plan

    with team.factory.begin() as session:
        plan = make_installment_plan(session, team.workspace_id)
        session.add(plan)
        loan_id = plan.loan_id
    data = _load(team)
    row = _row(data, loan_id)
    assert row.state is fire_loans.LoanPlanState.INSTALLMENT_PLAN
    assert not row.eligible
    assert row.monthly_payment == _money(10_000)
    assert row.payoff_year == 2026


def test_the_next_payment_is_the_recurring_row_not_a_twelve_row_sum(
    team: WorkspaceDb,
) -> None:
    loan_id = _create(team, overpayment_mode="fixed_extra", overpayment_amount=_money(50_000))
    data = _load(team)
    row = _row(data, loan_id)
    view = loans.get_loan(team.factory, team.ctx("owner", "owner"), loan_id)
    actual = loan_schedule.schedule_inputs_from_view(view, date(2026, 3, 1))
    schedule = loan_schedule.build_inputs_schedule(actual, overpayments=[])
    next_row = next(item for item in schedule.rows if item.date > date(2026, 3, 1))
    expected = (
        next_row.interest.amount_minor
        + next_row.principal.amount_minor
        + next_row.costs.amount_minor
        + next_row.overpayment.amount_minor
    ) * 12
    assert row.annual_payment is not None
    assert row.annual_payment.amount_minor == expected
    twelve_rows = sum(
        item.installment_total.amount_minor
        for item in schedule.rows
        if item.date > date(2026, 3, 1)
    )
    assert twelve_rows != row.annual_payment.amount_minor


def test_a_broken_schedule_never_becomes_a_zero(team: WorkspaceDb) -> None:
    loan_id = _create(team, name="Broken")
    _remove_anchor(team, loan_id)
    with pytest.raises((ScheduleError, loans.LoanError)):
        # The M7 path still rejects an anchorless loan; the FIRE resolver catches it above.
        view = loans.get_loan(team.factory, team.ctx("owner", "owner"), loan_id)
        loan_schedule.schedule_inputs_from_view(view, date(2026, 3, 1))


def test_first_payoff_year_counts_included_loans_only(team: WorkspaceDb) -> None:
    early = _create(team, name="Early", term_months=12)
    _create(team, name="Later", term_months=24)
    data = _load(team, ignored_loan_ids=frozenset({early}))
    early_row = _row(data, early)
    assert early_row.state is fire_loans.LoanPlanState.IGNORED
    assert early_row.payoff_year == 2027
    assert data.first_payoff_year == 2028
    assert data.payoff_names_by_year == {2028: ("Later",)}
    assert (
        fire_loan_web.build_loan_section(
            data, currency="EUR", last_year=2050, expenses=None, locale="en"
        ).first_payoff_year
        == 2028
    )


def test_planned_tranches_stay_outside_the_baseline_after_the_first_drawdown(
    team: WorkspaceDb,
) -> None:
    loan_id = _create(team, name="Future tranche", drawdown_mode="tranches")
    ctx = team.ctx("owner", "owner")
    loans.add_transfer(
        team.factory,
        ctx,
        loan_id,
        date_value=date(2026, 9, 1),
        amount=_money(1_000_000),
        note="First tranche",
    )
    loans.add_transfer(
        team.factory,
        ctx,
        loan_id,
        date_value=date(2027, 2, 1),
        amount=_money(2_000_000),
        note="Second tranche",
    )
    baseline = date(2026, 6, 1)
    data = _load(team, today=baseline)
    row = _row(data, loan_id)
    assert row.state is fire_loans.LoanPlanState.INCLUDED
    assert row.current_balance == _money(0)
    assert data.included_annual_total == _money(0)
    payments = dict(row.scheduled_payments)
    assert payments[2026].amount_minor > 0
    assert payments[2027].amount_minor > payments[2026].amount_minor
    assert data.projection_loans()[0].scheduled_payments == row.scheduled_payments
    after = _load(team, today=date(2026, 10, 1), baseline_date=baseline)
    after_row = _row(after, loan_id)
    assert after_row.current_balance is not None and after_row.current_balance.amount_minor > 0
    assert _money(0).amount_minor < dict(after_row.scheduled_payments)[2026].amount_minor
    assert dict(after_row.scheduled_payments)[2026].amount_minor < payments[2026].amount_minor
    assert after.included_annual_total == _money(0)


def test_a_tranched_loan_without_any_drawdowns_is_excluded(team: WorkspaceDb) -> None:
    loan_id = _create(team, drawdown_mode="tranches")
    assert _row(_load(team), loan_id).state is fire_loans.LoanPlanState.NOT_DRAWN


def test_a_drawn_tranche_with_a_future_drawdown_is_included_and_flagged(
    team: WorkspaceDb,
) -> None:
    loan_id = _create(team, name="Tranched", drawdown_mode="tranches")
    ctx = team.ctx("owner", "owner")
    loans.add_transfer(
        team.factory,
        ctx,
        loan_id,
        date_value=date(2026, 1, 15),
        amount=_money(10_000_000),
        note="First tranche",
    )
    loans.add_transfer(
        team.factory,
        ctx,
        loan_id,
        date_value=date(2026, 9, 1),
        amount=_money(2_000_000),
        note="Second tranche",
    )
    data = _load(team)
    row = _row(data, loan_id)
    assert row.state is fire_loans.LoanPlanState.INCLUDED
    assert row.eligible
    assert row.future_drawdown
    assert row.annual_payment is not None and row.annual_payment.amount_minor > 0
    assert row.interest_only is False


def test_a_target_total_overpayment_is_part_of_the_annual_payment(team: WorkspaceDb) -> None:
    loan_id = _create(
        team,
        overpayment_mode="target_total",
        overpayment_amount=_money(700_000),
    )
    data = _load(team)
    row = _row(data, loan_id)
    view = loans.get_loan(team.factory, team.ctx("owner", "owner"), loan_id)
    actual = loan_schedule.schedule_inputs_from_view(view, date(2026, 3, 1))
    schedule = loan_schedule.build_inputs_schedule(actual)
    next_row = next(item for item in schedule.rows if item.date > date(2026, 3, 1))
    expected = (
        next_row.interest.amount_minor
        + next_row.principal.amount_minor
        + next_row.costs.amount_minor
        + next_row.overpayment.amount_minor
    ) * 12
    assert row.annual_payment is not None
    assert row.annual_payment.amount_minor == expected
    assert next_row.overpayment.amount_minor > 0


def test_an_interest_only_next_payment_is_flagged(team: WorkspaceDb) -> None:
    loan_id = _create(team, interest_only_months=6)
    data = _load(team)
    row = _row(data, loan_id)
    assert row.state is fire_loans.LoanPlanState.INCLUDED
    assert row.interest_only
    assert row.monthly_payment is not None and row.annual_payment is not None
    assert row.annual_payment.amount_minor == row.monthly_payment.amount_minor * 12


@pytest.mark.parametrize(
    ("mode", "extra", "strategy", "march", "april", "payoff"),
    [
        ("none", None, "reduce_term", 531_848, 531_848, date(2027, 7, 15)),
        ("none", None, "reduce_installment", 531_848, 387_506, date(2028, 1, 15)),
        ("fixed_extra", 100_000, "reduce_term", 631_848, 631_847, date(2027, 4, 15)),
        ("target_total", 700_000, "reduce_term", 700_000, 700_000, date(2027, 3, 15)),
    ],
)
def test_one_off_is_never_annualised_across_plan_and_due_dates(
    team: WorkspaceDb,
    mode: str,
    extra: int | None,
    strategy: str,
    march: int,
    april: int,
    payoff: date,
) -> None:
    loan_id = _create(
        team,
        origination_date=date(2026, 1, 15),
        first_payment_date=date(2026, 2, 15),
        payment_day=15,
        overpayment_mode=mode,
        overpayment_amount=_money(extra) if extra else None,
        overpayment_strategy=strategy,
    )
    loans.add_overpayment(
        team.factory,
        team.ctx("owner", "owner"),
        loan_id,
        date_value=date(2026, 2, 27),
        amount=_money(3_000_000),
        note="Bonus",
    )
    # M7 rounds interest and principal separately. March is €576.41 + €4,742.07
    # without regular extras. The €30,000 first reduces principal on March 15.
    for month, day in ((2, 26), (2, 27), (2, 28), (3, 1), (3, 14), (3, 15), (3, 16)):
        today = date(2026, month, day)
        data = _load(team, today=today)
        row = _row(data, loan_id)
        monthly = march if today < date(2026, 3, 15) else april
        assert row.monthly_payment == _money(monthly), today
        assert row.annual_payment == data.included_annual_total == _money(monthly * 12)
        assert row.payoff_date == payoff


def test_capped_one_off_preserves_regular_extra_on_interest_only_row(team: WorkspaceDb) -> None:
    loan_id = _create(
        team,
        interest_only_months=6,
        overpayment_mode="fixed_extra",
        overpayment_amount=_money(100_000),
    )
    ctx = team.ctx("owner", "owner")
    for day in (10, 12):
        loans.add_overpayment(
            team.factory,
            ctx,
            loan_id,
            date_value=date(2026, 1, day),
            amount=_money(6_000_000),
            note="Partial bonus",
        )
    row = _row(_load(team, today=date(2026, 1, 20)), loan_id)
    assert row.interest_only
    assert row.payoff_date == date(2026, 2, 1)
    # €600 interest + €1,000 regular extra. Only €119,000 of the two plans fits.
    assert row.annual_payment == _money(160_000 * 12)


def test_partial_reconciliation_excludes_both_paid_and_pending_one_off(team: WorkspaceDb) -> None:
    loan_id = _create(team, fixed_rate_bp=0)
    ctx = team.ctx("owner", "owner")
    loans.add_overpayment(
        team.factory,
        ctx,
        loan_id,
        date_value=date(2026, 1, 10),
        amount=_money(3_000_000),
        note="Bonus",
    )
    plan = loans.get_loan(team.factory, ctx, loan_id).overpayments[0].id
    loan_payments.create_loan_payment(
        team.factory,
        ctx,
        loan_id,
        date_value=date(2026, 1, 12),
        kind="overpayment",
        total=_money(1_000_000),
        planned_overpayment_id=plan,
    )
    row = _row(_load(team, today=date(2026, 1, 20)), loan_id)
    assert row.current_balance == _money(11_000_000)
    assert row.annual_payment == _money(500_000 * 12)
    assert row.payoff_date == date(2027, 7, 1)
