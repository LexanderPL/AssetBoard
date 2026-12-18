"""The loan list as a small portfolio (F7 list UX)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date

import pytest
from sqlalchemy import delete, event

from assetboard.db.models.loans import LoanRateChange
from assetboard.db.repositories import LoanRepository
from assetboard.domain.money import Money
from assetboard.services import loan_payments, loan_schedule, loans
from tests.tenant.workspace_db import WorkspaceDb, workspace_db


@pytest.fixture
def team(tmp_path):
    for db in workspace_db(tmp_path):
        db.add_member("owner", "owner")
        db.add_member("viewer", "viewer")
        yield db


def _money(minor: int) -> Money:
    return Money(minor, "EUR")


def _loan(team: WorkspaceDb, *, ctx=None, **overrides):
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
    }
    values.update(overrides)
    return loans.create_loan(team.factory, ctx or team.ctx("owner", "owner"), **values)


def _current_loan(team: WorkspaceDb, *, name: str, balance: int, rate_bp: int, **overrides):
    values = {
        "entry_path": "current",
        "name": name,
        "kind": "annuity",
        "principal_original": _money(balance),
        "current_balance": _money(balance),
        "balance_date": date(2026, 2, 1),
        "origination_date": None,
        "first_payment_date": date(2026, 4, 1),
        "term_months": 60,
        "payment_day": 1,
        "rate_mode": "fixed",
        "fixed_rate_bp": rate_bp,
        "reference_rate_id": None,
        "margin_bp": None,
        "high_rate_confirmed": False,
        "installment_override": None,
        "overpayment_mode": "none",
        "overpayment_amount": None,
        "overpayment_strategy": "reduce_term",
    }
    values.update(overrides)
    return loans.create_loan(team.factory, team.ctx("owner", "owner"), **values)


def _page(team: WorkspaceDb) -> loans.LoanPage:
    return loans.list_loans(team.factory, team.ctx("viewer", "viewer"))


def _selects(team: WorkspaceDb, operation: Callable[[], object]) -> int:
    seen = 0

    def before(
        _connection: object,
        _cursor: object,
        statement: str,
        _parameters: object,
        _context: object,
        _executemany: bool,
    ) -> None:
        nonlocal seen
        if statement.lstrip().upper().startswith("SELECT"):
            seen += 1

    event.listen(team.engine, "before_cursor_execute", before)
    try:
        operation()
    finally:
        event.remove(team.engine, "before_cursor_execute", before)
    return seen


def _add_mixed_loan(
    team: WorkspaceDb,
    ctx,
    rate_id,
    name: str,
    *,
    margin_bp: int = 150,
    overpayment_minor: int = 10_000,
):
    loan_id = _loan(
        team,
        ctx=ctx,
        name=name,
        rate_mode="variable",
        fixed_rate_bp=None,
        reference_rate_id=rate_id,
        margin_bp=margin_bp,
        principal_original=_money(20_000_000),
        term_months=120,
        overpayment_mode="fixed_extra",
        overpayment_amount=_money(overpayment_minor),
    )
    loans.add_cost_component(
        team.factory,
        ctx,
        loan_id,
        name="Fee",
        mode="fixed",
        rate_bp=None,
        fixed=_money(5_000),
        effective_from=date(2026, 1, 1),
        effective_to=None,
    )
    loans.add_overpayment(
        team.factory,
        ctx,
        loan_id,
        date_value=date(2026, 2, 1),
        amount=_money(overpayment_minor),
        note="Bonus",
    )
    plan_id = loans.get_loan(team.factory, ctx, loan_id).overpayments[-1].id
    loan_payments.create_loan_payment(
        team.factory,
        ctx,
        loan_id,
        date_value=date(2026, 2, 1),
        kind="overpayment",
        total=_money(overpayment_minor),
        planned_overpayment_id=plan_id,
    )
    return loan_id


def test_empty_list_has_zero_portfolio_and_no_rows(team: WorkspaceDb) -> None:
    page = _page(team)
    assert page.active == ()
    assert page.archived == ()
    assert page.summary.currency == "EUR"
    assert page.summary.total_remaining == _money(0)
    assert page.summary.total_monthly == _money(0)
    assert page.summary.due_next_30_days == _money(0)
    assert page.summary.weighted_average_rate_bp is None
    assert page.summary.unavailable_count == 0


def test_active_paid_off_and_archived_rows(team: WorkspaceDb) -> None:
    active_id = _loan(team, name="Active mortgage")
    paid_id = _loan(
        team,
        name="Paid loan",
        principal_original=_money(100_000),
        origination_date=date(2025, 12, 1),
        first_payment_date=date(2026, 1, 1),
        term_months=1,
    )
    archived_id = _loan(team, name="Archived loan")
    loans.archive_loan(team.factory, team.ctx("owner", "owner"), archived_id)

    page = _page(team)
    active = {row.loan.id: row for row in page.active}
    archived = {row.loan.id: row for row in page.archived}
    assert set(active) == {active_id, paid_id}
    assert set(archived) == {archived_id}
    assert active[active_id].status == "active"
    assert active[paid_id].status == "paid_off"
    assert archived[archived_id].status == "archived"

    paid = active[paid_id].figures
    assert paid.remaining_principal == _money(0)
    assert paid.monthly_installment == _money(0)
    assert paid.percent_repaid_bp == 10_000
    assert paid.next_payment_date is None
    assert paid.payoff_date == date(2026, 1, 1)
    assert active[active_id].figures.payoff_date is not None

    assert page.summary.total_remaining == active[active_id].figures.remaining_principal
    assert page.summary.total_monthly == active[active_id].figures.monthly_installment
    assert page.summary.weighted_average_rate_bp == 550


def test_the_dashboard_can_skip_archived_loans(team: WorkspaceDb) -> None:
    active_id = _loan(team, name="Active loan")
    archived_id = _loan(team, name="Archived loan")
    loans.archive_loan(team.factory, team.ctx("owner", "owner"), archived_id)
    page = loans.list_loans(team.factory, team.ctx("owner", "owner"), include_archived=False)
    assert {row.loan.id for row in page.active} == {active_id}
    assert page.archived == ()


def test_portfolio_totals_and_balance_weighted_average_rate(team: WorkspaceDb) -> None:
    _current_loan(team, name="Large loan", balance=30_000_000, rate_bp=400)
    _current_loan(team, name="Small loan", balance=10_000_000, rate_bp=600)

    summary = _page(team).summary
    assert summary.total_remaining == _money(40_000_000)
    # (30,000,000 * 400 + 10,000,000 * 600) / 40,000,000 = 450 bp
    assert summary.weighted_average_rate_bp == 450
    assert summary.unavailable_count == 0
    assert summary.due_next_30_days == _money(0)


def test_next_30_days_uses_the_projected_installments(team: WorkspaceDb) -> None:
    due_id = _loan(
        team,
        name="Due soon",
        origination_date=date(2026, 1, 1),
        first_payment_date=date(2026, 3, 15),
        payment_day=15,
        term_months=12,
    )
    _loan(
        team,
        name="Due later",
        origination_date=date(2026, 1, 1),
        first_payment_date=date(2026, 5, 1),
        payment_day=1,
        term_months=12,
    )

    page = _page(team)
    row = next(item for item in page.active if item.loan.id == due_id)
    schedule = loan_schedule.loan_schedule(
        team.factory, team.ctx("viewer", "viewer"), due_id
    ).schedule
    assert schedule is not None
    first_due = schedule.rows[0]
    assert first_due.date == date(2026, 3, 15)
    assert row.figures.next_payment_date == first_due.date
    assert row.figures.monthly_installment == first_due.installment_total
    assert row.figures.due_next_30_days == first_due.installment_total
    assert page.summary.due_next_30_days == first_due.installment_total


def test_a_broken_schedule_is_skipped_with_a_count(team: WorkspaceDb) -> None:
    broken_id = _loan(team, name="Broken loan")
    good_id = _loan(
        team,
        name="Good loan",
        principal_original=_money(10_000_000),
    )
    with team.factory.begin() as session:
        session.execute(delete(LoanRateChange).where(LoanRateChange.loan_id == broken_id))

    page = _page(team)
    rows = {row.loan.id: row for row in page.active}
    broken = rows[broken_id]
    assert broken.status == "active"
    assert broken.figures.schedule_error == "missing_rate"
    assert broken.figures.remaining_principal is None
    assert broken.figures.monthly_installment is None
    assert broken.figures.percent_repaid_bp is None
    assert broken.figures.next_payment_date is None
    assert broken.figures.payoff_date is None
    assert broken.figures.due_next_30_days == _money(0)

    good = rows[good_id]
    assert page.summary.unavailable_count == 1
    assert page.summary.total_remaining == good.figures.remaining_principal
    assert page.summary.total_monthly == good.figures.monthly_installment


def test_the_list_keeps_strict_missing_start_errors(team: WorkspaceDb) -> None:
    loan_id = _loan(team, name="No anchor")
    with team.factory.begin() as session:
        loan = LoanRepository(session, team.ctx("owner", "owner")).get_or_raise(loan_id)
        loan.origination_date = None
        loan.principal_original_minor = None

    with pytest.raises(loans.LoanError) as raised:
        _page(team)
    assert raised.value.code == "invalid_date"


def test_list_query_count_does_not_grow_with_loans(team: WorkspaceDb) -> None:
    viewer = team.ctx("viewer", "viewer")
    _loan(team, name="Loan 01")
    one = _selects(team, lambda: loans.list_loans(team.factory, viewer))
    _loan(team, name="Loan 02")
    _loan(team, name="Loan 03")
    three = _selects(team, lambda: loans.list_loans(team.factory, viewer))
    for index in range(4, 11):
        _loan(team, name=f"Loan {index:02d}")
    ten = _selects(team, lambda: loans.list_loans(team.factory, viewer))
    assert 0 < one == three == ten <= 7


def test_mixed_loan_list_query_count_does_not_grow_with_loans(team: WorkspaceDb) -> None:
    owner = team.ctx("owner", "owner")
    viewer = team.ctx("viewer", "viewer")
    rate_id = loans.create_reference_rate(team.factory, owner, name="WIBOR 6M")
    loans.add_reference_rate_value(
        team.factory,
        owner,
        rate_id,
        effective_from=date(2026, 1, 1),
        value_bp=400,
        high_rate_confirmed=False,
    )
    _add_mixed_loan(team, owner, rate_id, "Mixed 01")
    one = _selects(team, lambda: loans.list_loans(team.factory, viewer))
    for index in range(2, 4):
        _add_mixed_loan(team, owner, rate_id, f"Mixed {index:02d}")
    three = _selects(team, lambda: loans.list_loans(team.factory, viewer))
    for index in range(4, 11):
        _add_mixed_loan(team, owner, rate_id, f"Mixed {index:02d}")
    ten = _selects(team, lambda: loans.list_loans(team.factory, viewer))
    assert 0 < one == three == ten <= 9


def test_list_views_figures_and_order_match_per_loan_loading(team: WorkspaceDb) -> None:
    owner = team.ctx("owner", "owner")
    viewer = team.ctx("viewer", "viewer")
    rate_id = loans.create_reference_rate(team.factory, owner, name="WIBOR 6M")
    loans.add_reference_rate_value(
        team.factory,
        owner,
        rate_id,
        effective_from=date(2026, 1, 1),
        value_bp=400,
        high_rate_confirmed=False,
    )
    loans.add_reference_rate_value(
        team.factory,
        owner,
        rate_id,
        effective_from=date(2027, 1, 1),
        value_bp=500,
        high_rate_confirmed=False,
    )
    variable_id = _add_mixed_loan(team, owner, rate_id, "Alpha variable")
    fixed_id = _loan(team, name="Beta fixed")
    paid_id = _loan(
        team,
        name="Gamma paid",
        principal_original=_money(100_000),
        origination_date=date(2025, 12, 1),
        first_payment_date=date(2026, 1, 1),
        term_months=1,
    )
    archived_id = _loan(team, name="Delta archived")
    loans.archive_loan(team.factory, owner, archived_id)
    current_id = _current_loan(team, name="Epsilon current", balance=15_000_000, rate_bp=500)
    tranched_id = _loan(
        team,
        name="Zeta tranched",
        principal_original=_money(20_000_000),
        term_months=60,
        drawdown_mode="tranches",
    )
    loans.add_transfer(
        team.factory,
        owner,
        tranched_id,
        date_value=date(2026, 1, 15),
        amount=_money(5_000_000),
        note="First",
    )
    loans.add_transfer(
        team.factory,
        owner,
        tranched_id,
        date_value=date(2026, 9, 1),
        amount=_money(5_000_000),
        note="Future",
    )
    broken_id = _loan(team, name="Eta broken")
    with team.factory.begin() as session:
        session.execute(delete(LoanRateChange).where(LoanRateChange.loan_id == broken_id))

    page = loans.list_loans(team.factory, viewer)
    assert [row.loan.name for row in page.active] == [
        "Alpha variable",
        "Beta fixed",
        "Epsilon current",
        "Eta broken",
        "Gamma paid",
        "Zeta tranched",
    ]
    assert [row.loan.name for row in page.archived] == ["Delta archived"]

    today = viewer.clock.today(viewer.workspace.timezone)
    rows = {row.loan.id: row for row in (*page.active, *page.archived)}
    for loan_id in (
        variable_id,
        fixed_id,
        paid_id,
        archived_id,
        current_id,
        tranched_id,
        broken_id,
    ):
        expected_view = loans.get_loan(team.factory, viewer, loan_id)
        expected_figures = loan_schedule.list_figures(expected_view, today)
        row = rows[loan_id]
        assert row.loan == expected_view
        assert row.figures == expected_figures

    variable = rows[variable_id]
    assert variable.status == "active"
    assert variable.figures.schedule_error is None
    assert variable.figures.current_rate_bp == 550
    assert variable.loan.reference_rate_name == "WIBOR 6M"
    assert [value.value_bp for value in variable.loan.reference_rate_values] == [400, 500]
    assert len(variable.loan.cost_components) == 1
    assert len(variable.loan.overpayments) == 1
    assert len(variable.loan.reconciled_overpayments) == 1
    assert rows[archived_id].status == "archived"
    assert rows[paid_id].status == "paid_off"
    assert rows[tranched_id].figures.drawn_principal == _money(5_000_000)
    assert rows[tranched_id].figures.undrawn_principal == _money(15_000_000)
    assert rows[broken_id].figures.schedule_error == "missing_rate"
    assert page.summary.unavailable_count == 1

    without_archived = loans.list_loans(team.factory, viewer, include_archived=False)
    assert [row.loan.id for row in without_archived.active] == [row.loan.id for row in page.active]
    assert without_archived.archived == ()


def test_the_list_reads_only_the_callers_workspace(team: WorkspaceDb) -> None:
    home_ctx = team.ctx("owner", "owner")
    viewer = team.ctx("viewer", "viewer")
    other_workspace = team.add_workspace("Other")
    team.add_member("other", "owner", other_workspace)
    team.add_member("otherviewer", "viewer", other_workspace)
    other_ctx = team.ctx("other", "owner", other_workspace)
    other_viewer = team.ctx("otherviewer", "viewer", other_workspace)

    home_rate = loans.create_reference_rate(team.factory, home_ctx, name="WIBOR 6M")
    other_rate = loans.create_reference_rate(team.factory, other_ctx, name="WIBOR 6M")
    loans.add_reference_rate_value(
        team.factory,
        home_ctx,
        home_rate,
        effective_from=date(2026, 1, 1),
        value_bp=400,
        high_rate_confirmed=False,
    )
    loans.add_reference_rate_value(
        team.factory,
        other_ctx,
        other_rate,
        effective_from=date(2026, 1, 1),
        value_bp=600,
        high_rate_confirmed=False,
    )
    home_loan = _add_mixed_loan(
        team, home_ctx, home_rate, "Shared loan", margin_bp=150, overpayment_minor=10_000
    )
    other_loan = _add_mixed_loan(
        team, other_ctx, other_rate, "Shared loan", margin_bp=200, overpayment_minor=50_000
    )
    home_archived = _loan(team, ctx=home_ctx, name="Archived loan")
    other_archived = _loan(team, ctx=other_ctx, name="Archived loan")
    loans.archive_loan(team.factory, home_ctx, home_archived)
    loans.archive_loan(team.factory, other_ctx, other_archived)

    home = loans.list_loans(team.factory, viewer)
    other = loans.list_loans(team.factory, other_viewer)
    assert [row.loan.id for row in home.active] == [home_loan]
    assert [row.loan.id for row in home.archived] == [home_archived]
    assert [row.loan.id for row in other.active] == [other_loan]
    assert [row.loan.id for row in other.archived] == [other_archived]

    home_row = home.active[0]
    other_row = other.active[0]
    assert home_row.loan.reference_rate_name == "WIBOR 6M"
    assert home_row.figures.current_rate_bp == 550
    assert other_row.figures.current_rate_bp == 800
    assert [value.value_bp for value in home_row.loan.reference_rate_values] == [400]
    assert [value.value_bp for value in other_row.loan.reference_rate_values] == [600]
    assert home_row.loan.overpayments[0].amount == _money(10_000)
    assert other_row.loan.overpayments[0].amount == _money(50_000)
    assert len(home_row.loan.reconciled_overpayments) == 1
    assert len(other_row.loan.reconciled_overpayments) == 1

    with team.factory() as session:
        cross = loans.load_loan_views_in_session(
            session,
            viewer,
            today=viewer.clock.today(viewer.workspace.timezone),
            loan_ids=[other_loan],
        )
    assert cross == []
