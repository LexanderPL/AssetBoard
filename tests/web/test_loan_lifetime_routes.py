"""Lifetime loan totals, coverage, recorded/estimated breakdown and scenario coverage over HTTP."""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from uuid import UUID

from sqlalchemy import select

from assetboard.clock import FixedClock
from assetboard.db.models.loans import Loan
from assetboard.domain.money import Money
from assetboard.services import loan_payments, loan_schedule, loans
from tests.conftest import OwnerApp
from tests.tenant.harness import context_for


def _wizard_data(**extra: str) -> dict[str, str]:
    data = {
        "entry_path": "original",
        "name": "Mortgage",
        "kind": "annuity",
        "principal_original": "300,000.00",
        "origination_date": "2026-01-01",
        "first_payment_date": "2026-02-01",
        "term_months": "360",
        "payment_day": "1",
        "rate_mode": "fixed",
        "fixed_rate_percent": "5.5",
        "reference_rate_id": "",
        "margin_percent": "",
        "high_rate_confirmed": "",
        "installment_override": "",
        "overpayment_mode": "none",
        "overpayment_amount": "",
        "overpayment_strategy": "reduce_term",
        "current_balance": "",
        "balance_date": "",
        "drawdown_mode": "full_at_origination",
        "interest_only_months": "0",
    }
    data.update(extra)
    return data


def _clock(owner: OwnerApp, value: str) -> None:
    clock = FixedClock(value)
    owner.app.state.clock = clock
    owner.app.state.session_factory.configure(info={"clock": clock})


def _ctx(owner: OwnerApp):
    ctx = context_for(owner.home_id, owner.app.state.clock)
    return replace(ctx, user=replace(ctx.user, id=owner.admin_id))


def _step(owner: OwnerApp, data: dict[str, str], step: int):
    return owner.client.post(
        "/loans/new",
        data={"csrf_token": owner.token("/loans/new"), **data, "step": str(step), "go": "next"},
        follow_redirects=False,
    )


def _create(owner: OwnerApp, **extra: str) -> UUID:
    data = _wizard_data(**extra)
    for step in (1, 2, 3):
        response = _step(owner, data, step)
        assert response.status_code == 200, response.text
    saved = _step(owner, data, 4)
    assert saved.status_code == 303, saved.text
    with owner.db() as session:
        return session.scalars(
            select(Loan.id).where(
                Loan.workspace_id == owner.home_id,
                Loan.name == data["name"],
            )
        ).one()


def _checkpointed_regression_loan(owner: OwnerApp) -> UUID:
    _clock(owner, "2026-03-01T12:00:00+00:00")
    loan_id = _create(
        owner,
        name="Mortgage",
        principal_original="120,000.00",
        term_months="24",
        fixed_rate_percent="6",
    )
    ctx = _ctx(owner)
    before = loan_schedule.loan_schedule(owner.app.state.session_factory, ctx, loan_id)
    assert before.schedule is not None
    balance = next(row.closing for row in before.schedule.rows if row.date == date(2026, 3, 1))
    loan_payments.create_loan_checkpoint(
        owner.app.state.session_factory,
        ctx,
        loan_id,
        as_of=date(2026, 3, 1),
        remaining_principal=balance,
    )
    loan_payments.create_loan_payment(
        owner.app.state.session_factory,
        ctx,
        loan_id,
        date_value=date(2026, 2, 1),
        kind="installment",
        total=Money(531_000, "EUR"),
        principal=Money(470_000, "EUR"),
        interest=Money(60_000, "EUR"),
        costs=Money(1_000, "EUR"),
        overpayment=Money(0, "EUR"),
    )
    return loan_id


def test_overview_shows_lifetime_coverage_recorded_and_estimated_breakdown_in_english_and_polish(
    owner: OwnerApp,
) -> None:
    loan_id = _checkpointed_regression_loan(owner)
    page = owner.client.get(f"/loans/{loan_id}")
    assert page.status_code == 200
    text = page.text
    assert "data-lifetime-summary" in text
    assert 'data-coverage-start="2026-01-01"' in text
    assert 'data-coverage-end="2028-01-01"' in text
    assert "Interest and costs can be estimated from Jan 1, 2026 to Jan 1, 2028." in text
    assert 'data-lifetime-interest="764336"' in text
    assert 'data-lifetime-costs="1000"' in text
    assert "data-overview-interest-remaining" in text
    assert "data-overview-costs-remaining" in text
    assert "data-overview-interest-lifetime" in text
    assert "data-overview-costs-lifetime" in text
    assert "Interest remaining" in text and "Costs remaining" in text
    # Remaining interest stays checkpoint-forward while the lifetime card includes history.
    remaining = text[text.index("data-overview-interest-remaining") :]
    remaining = remaining[: remaining.index("</div>")]
    assert "€6,466.95" in remaining
    lifetime_card = text[text.index("data-overview-interest-lifetime") :]
    lifetime_card = lifetime_card[: lifetime_card.index("</div>")]
    assert "€7,643.36" in lifetime_card
    assert "data-lifetime-prior-unknown" not in text
    assert 'data-recorded-count="1"' in text
    assert 'data-recorded-start="2026-02-01"' in text
    assert 'data-recorded-end="2026-02-01"' in text
    assert "1 recorded payment on Feb 1, 2026." in text
    assert "data-lifetime-breakdown" in text
    assert "data-lifetime-interest-recorded>€600.00<" in text
    assert "data-lifetime-interest-estimated>€7,043.36<" in text
    assert "data-lifetime-interest-total>€7,643.36<" in text
    assert "data-lifetime-costs-recorded>€10.00<" in text
    assert "data-lifetime-costs-estimated>€0.00<" in text
    assert "data-lifetime-costs-total>€10.00<" in text
    assert "Coverage and breakdown" in text
    assert "Recorded" in text and "Estimated" in text and "Lifetime" in text

    owner.client.headers["Accept-Language"] = "pl"
    try:
        polish = owner.client.get(f"/loans/{loan_id}").text
    finally:
        del owner.client.headers["Accept-Language"]
    assert "data-lifetime-summary" in polish
    assert "data-lifetime-breakdown" in polish
    assert 'data-lifetime-interest="764336"' in polish
    assert "Zakres i podział" in polish
    assert "Odsetki i koszty można oszacować od" in polish
    assert "Zarejestrowane" in polish
    assert "Szacowane" in polish
    assert "Łącznie" in polish
    assert "Zarejestrowano 1 płatność dnia" in polish
    assert "Interest and costs can be estimated from" not in polish


def test_current_balance_entry_shows_unknown_prior_interest_and_costs_note(
    owner: OwnerApp,
) -> None:
    _clock(owner, "2026-03-01T12:00:00+00:00")
    loan_id = _create(
        owner,
        entry_path="current",
        name="Car loan",
        principal_original="120,000.00",
        current_balance="120,000.00",
        balance_date="2026-02-01",
        origination_date="",
        first_payment_date="2026-03-01",
        term_months="24",
        fixed_rate_percent="6",
    )
    ctx = _ctx(owner)
    loans.add_cost_component(
        owner.app.state.session_factory,
        ctx,
        loan_id,
        name="Admin fee",
        mode="fixed",
        rate_bp=None,
        fixed=Money(500, "EUR"),
        effective_from=date(2026, 1, 1),
        effective_to=None,
    )
    page = owner.client.get(f"/loans/{loan_id}")
    assert page.status_code == 200
    text = page.text
    assert 'data-coverage-start="2026-02-01"' in text
    assert "Interest and costs can be estimated from Feb 1, 2026 to" in text
    assert "data-lifetime-prior-unknown" in text
    assert 'role="note"' in text
    assert "Interest and costs before Feb 1, 2026 are included only where recorded." in text
    # Costs are still estimated for the covered rows, but no earlier cost is invented.
    assert "data-lifetime-costs-estimated>€120.00<" in text
    assert "data-lifetime-costs-recorded>€0.00<" in text

    owner.client.headers["Accept-Language"] = "pl"
    try:
        polish = owner.client.get(f"/loans/{loan_id}").text
        scenarios = owner.client.get(f"/loans/{loan_id}/scenarios").text
    finally:
        del owner.client.headers["Accept-Language"]
    assert "data-lifetime-prior-unknown" in polish
    assert "uwzględniono tylko wtedy" in polish
    assert "data-scenario-prior-unknown" in scenarios
    assert "uwzględniono tylko wtedy" in scenarios


def test_scenario_page_shows_shared_recorded_history_and_coverage(owner: OwnerApp) -> None:
    loan_id = _checkpointed_regression_loan(owner)
    path = f"/loans/{loan_id}/scenarios"
    response = owner.post(
        path,
        {
            "name_1": "Extra",
            "overpayment_mode_1": "fixed_extra",
            "overpayment_amount_1": "100.00",
            "overpayment_strategy_1": "same",
            "rate_shift_1": "",
            "rate_shift_from_1": "",
            "one_off_amount_1": "",
            "one_off_date_1": "",
        },
        token_from=path,
    )
    assert response.status_code == 200, response.text
    page = owner.client.get(path)
    assert page.status_code == 200
    text = page.text
    assert "data-scenario-comparison" in text
    assert "data-scenario-coverage" in text
    assert 'data-coverage-start="2026-01-01"' in text
    assert "Interest and costs can be estimated from Jan 1, 2026 to each row's payoff date." in text
    assert 'data-recorded-count="1"' in text
    assert 'data-recorded-start="2026-02-01"' in text
    assert "1 recorded payment on Feb 1, 2026." in text
    assert "data-scenario-shared-history" in text
    assert "Every row uses the same recorded payments and earlier projections" in text
    assert "data-scenario-prior-unknown" not in text
    assert 'data-scenario-row="1"' in text
    assert 'data-scenario-payoff="' in text
    assert "data-saved-scenario=" in text
    assert "data-saved-delta" in text
    # Lifetime interest includes the shared history (7,643.36), not only forward projection.
    assert "€7,643.36" in text

    owner.client.headers["Accept-Language"] = "pl"
    try:
        polish = owner.client.get(path).text
    finally:
        del owner.client.headers["Accept-Language"]
    assert "data-scenario-coverage" in polish
    assert "Odsetki i koszty można oszacować od" in polish
    assert "Każdy wiersz korzysta" in polish
    assert "Interest and costs can be estimated from" not in polish
