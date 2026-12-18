"""Explicit one-off overpayment fulfilment (#481), through the public services."""

from collections.abc import Iterator
from datetime import date
from pathlib import Path
from uuid import UUID, uuid4

import pytest

from assetboard.domain.money import Money
from assetboard.services import fire_loans, loan_links, loan_payments, loan_schedule, loans
from assetboard.services.context import Context
from tests.tenant.workspace_db import WorkspaceDb, workspace_db

EARLY = date(2026, 1, 15)
FIRST = date(2026, 2, 1)
SECOND = date(2026, 3, 1)


@pytest.fixture
def db(tmp_path: Path) -> Iterator[WorkspaceDb]:
    for team in workspace_db(tmp_path):
        team.add_member("owner", "owner")
        yield team


@pytest.fixture
def ctx(db: WorkspaceDb) -> Context:
    return db.ctx("owner", "owner")


def _eur(amount: int) -> Money:
    return Money(amount * 100, "EUR")


def _loan(
    db: WorkspaceDb, ctx: Context, *, due: date = FIRST, rate: int = 0, name: str = "Mortgage"
) -> tuple[UUID, UUID]:
    # At zero interest, 24 monthly principal payments of €5,000 before extras.
    loan = loans.create_loan(
        db.factory,
        ctx,
        entry_path="original",
        name=name,
        kind="annuity",
        principal_original=_eur(120_000),
        current_balance=None,
        balance_date=None,
        origination_date=date(2026, 1, 1),
        first_payment_date=FIRST,
        term_months=24,
        payment_day=1,
        rate_mode="fixed",
        fixed_rate_bp=rate,
        reference_rate_id=None,
        margin_bp=None,
        high_rate_confirmed=False,
        installment_override=None,
        overpayment_mode="none",
        overpayment_amount=None,
        overpayment_strategy="reduce_term",
    )
    loans.add_overpayment(db.factory, ctx, loan, date_value=due, amount=_eur(30_000), note="Bonus")
    return loan, loans.get_loan(db.factory, ctx, loan).overpayments[0].id


def _pay(
    db: WorkspaceDb,
    ctx: Context,
    loan: UUID,
    plan: UUID | None,
    *,
    paid: date = FIRST,
    amount: int = 30_000,
) -> UUID:
    return loan_payments.create_loan_payment(
        db.factory,
        ctx,
        loan,
        date_value=paid,
        kind="overpayment",
        total=_eur(amount),
        planned_overpayment_id=plan,
    )


def _balance(db: WorkspaceDb, ctx: Context, loan: UUID, day: date) -> Money:
    with db.factory() as session:
        value = loan_links.loan_balance_at(session, ctx, loan, day)
    assert isinstance(value, Money)
    return value


def test_only_explicitly_linked_payment_fulfils_plan(db: WorkspaceDb, ctx: Context) -> None:
    loan, plan = _loan(db, ctx, rate=600)
    # €120,000 less €4,718.47 principal and €30,000 one-off (M7.F7.2).
    expected = Money(8_528_153, "EUR")
    payment = _pay(db, ctx, loan, None)
    assert _balance(db, ctx, loan, FIRST) == expected - _eur(30_000)
    loan_payments.update_loan_payment(
        db.factory,
        ctx,
        loan,
        payment,
        date_value=FIRST,
        kind="overpayment",
        total=_eur(30_000),
        planned_overpayment_id=plan,
    )
    assert (
        loan_payments.get_loan_payment(db.factory, ctx, loan, payment).planned_overpayment_id
        == plan
    )
    schedule = loan_schedule.loan_schedule(db.factory, ctx, loan).schedule
    assert schedule is not None and schedule.rows[0].closing == expected
    assert _balance(db, ctx, loan, FIRST) == expected
    # Another equal transfer on the same day is independent unless expressly linked.
    _pay(db, ctx, loan, None)
    assert _balance(db, ctx, loan, FIRST) == expected - _eur(30_000)


def test_partial_fulfilment_across_dates_and_excess(db: WorkspaceDb, ctx: Context) -> None:
    loan, plan = _loan(db, ctx, due=SECOND)
    _pay(db, ctx, loan, plan, paid=EARLY, amount=10_000)
    _pay(db, ctx, loan, plan, paid=date(2026, 2, 15), amount=5_000)
    # The later actual must not change earlier balances.
    assert _balance(db, ctx, loan, date(2026, 1, 14)) == _eur(120_000)
    assert _balance(db, ctx, loan, EARLY) == _eur(110_000)
    assert _balance(db, ctx, loan, FIRST) == _eur(105_000)
    assert _balance(db, ctx, loan, date(2026, 2, 15)) == _eur(100_000)
    assert _balance(db, ctx, loan, SECOND) == _eur(80_000)
    data = loan_schedule.loan_schedule(db.factory, ctx, loan)
    assert data.schedule is not None
    first, second = data.schedule.rows[:2]
    # Recorded cash already reduced the debt. Only the remainder is still due.
    assert first.recorded_overpayment_minor == 1_000_000
    assert second.recorded_overpayment_minor == 500_000
    assert (first.overpayment, second.overpayment) == (_eur(0), _eur(15_000))
    assert (first.installment_total, second.installment_total) == (_eur(5_000), _eur(20_000))
    assert data.summary is not None
    assert data.summary.total_overpayments == _eur(30_000)
    assert data.summary.total_paid == _eur(120_000)
    assert data.view.overpayments[0].amount == _eur(30_000)
    _pay(db, ctx, loan, plan, paid=SECOND, amount=20_000)
    assert _balance(db, ctx, loan, SECOND) == _eur(75_000)
    assert loans.list_loans(db.factory, ctx).summary.total_remaining == _eur(75_000)
    fire = fire_loans.load_fire_loans(db.factory, ctx, currency="EUR")
    assert fire.rows[0].current_balance == _eur(75_000)


def test_edit_unlink_and_delete_restore_the_remainder(db: WorkspaceDb, ctx: Context) -> None:
    loan, plan = _loan(db, ctx, due=SECOND)
    payment = _pay(db, ctx, loan, plan)
    with pytest.raises(loans.LoanError, match="overpayment_in_use"):
        loans.delete_overpayment(db.factory, ctx, loan, plan)
    loan_payments.update_loan_payment(
        db.factory,
        ctx,
        loan,
        payment,
        date_value=EARLY,
        kind="overpayment",
        total=_eur(8_000),
        planned_overpayment_id=plan,
    )
    assert _balance(db, ctx, loan, EARLY) == _eur(112_000)
    assert _balance(db, ctx, loan, SECOND) == _eur(80_000)
    loans.update_overpayment(
        db.factory, ctx, loan, plan, date_value=SECOND, amount=_eur(20_000), note="Revised"
    )
    assert _balance(db, ctx, loan, SECOND) == _eur(90_000)
    loan_payments.update_loan_payment(
        db.factory,
        ctx,
        loan,
        payment,
        date_value=EARLY,
        kind="overpayment",
        total=_eur(8_000),
        planned_overpayment_id=None,
    )
    assert _balance(db, ctx, loan, SECOND) == _eur(82_000)
    linked = _pay(db, ctx, loan, plan, amount=7_000)
    assert _balance(db, ctx, loan, FIRST) == _eur(100_000)
    loan_payments.delete_loan_payment(db.factory, ctx, loan, linked)
    assert _balance(db, ctx, loan, FIRST) == _eur(107_000)
    assert _balance(db, ctx, loan, SECOND) == _eur(82_000)
    loans.delete_overpayment(db.factory, ctx, loan, plan)
    assert _balance(db, ctx, loan, SECOND) == _eur(102_000)


def test_checkpoint_includes_early_payment_but_future_plan_stays_fulfilled(
    db: WorkspaceDb, ctx: Context
) -> None:
    loan, plan = _loan(db, ctx)
    _pay(db, ctx, loan, plan, paid=EARLY)
    loan_payments.create_loan_checkpoint(
        db.factory, ctx, loan, as_of=EARLY, remaining_principal=_eur(90_000)
    )
    assert _balance(db, ctx, loan, EARLY) == _eur(90_000)
    # A new 24-month schedule starts from the confirmed €90,000 balance.
    assert _balance(db, ctx, loan, FIRST) == _eur(86_250)


@pytest.mark.parametrize("installment_first", [True, False])
def test_separate_installment_keeps_the_matched_extra(
    db: WorkspaceDb, ctx: Context, installment_first: bool
) -> None:
    loan, plan = _loan(db, ctx)
    if not installment_first:
        _pay(db, ctx, loan, plan)
    loan_payments.create_loan_payment(
        db.factory, ctx, loan, date_value=FIRST, kind="installment", total=_eur(5_000)
    )
    if installment_first:
        _pay(db, ctx, loan, plan)
    assert _balance(db, ctx, loan, FIRST) == _eur(85_000)


def test_reject_invalid_links_without_changing_records(db: WorkspaceDb, ctx: Context) -> None:
    loan, plan = _loan(db, ctx)
    _, other = _loan(db, ctx, name="Other loan")
    workspace = db.add_workspace("Other workspace")
    db.add_member("owner", "owner", workspace)
    _, foreign = _loan(db, db.ctx("owner", "owner", workspace))
    for invalid in [uuid4(), other, foreign]:
        with pytest.raises(loans.LoanError, match="invalid_planned_overpayment"):
            _pay(db, ctx, loan, invalid)
    assert not loan_payments.list_loan_payments(db.factory, ctx, loan)
    payment = _pay(db, ctx, loan, plan)
    for kind, selected in [("installment", plan), ("overpayment", foreign)]:
        with pytest.raises(loans.LoanError, match="invalid_planned_overpayment"):
            loan_payments.update_loan_payment(
                db.factory,
                ctx,
                loan,
                payment,
                date_value=FIRST,
                kind=kind,
                total=_eur(30_000),
                planned_overpayment_id=selected,
            )
    assert _balance(db, ctx, loan, FIRST) == _eur(85_000)


def test_late_payment_does_not_change_a_prior_valuation(db: WorkspaceDb, ctx: Context) -> None:
    loan, plan = _loan(db, ctx)
    late = date(2026, 2, 15)
    _pay(db, ctx, loan, plan, paid=late)
    # As of February 1 the plan was still projected, even if queried after payment.
    assert _balance(db, ctx, loan, FIRST) == _eur(85_000)
    assert _balance(db, ctx, loan, late) == _eur(85_000)
    assert _balance(db, ctx, loan, SECOND) == _eur(80_000)
    schedule = loan_schedule.loan_schedule(db.factory, ctx, loan).schedule
    assert schedule is not None
    assert [r.recorded_overpayment_minor for r in schedule.rows[:2]] == [0, 3_000_000]
    assert [r.overpayment for r in schedule.rows[:2]] == [_eur(0), _eur(0)]
