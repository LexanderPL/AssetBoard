"""The Loans pages, two-path wizard and reference-rates page (F7.1)."""

from __future__ import annotations

import re
from datetime import date
from uuid import UUID

import pytest
from sqlalchemy import delete, select

from assetboard.db.models.loans import (
    Loan,
    LoanBalanceCheckpoint,
    LoanCostComponent,
    LoanOverpayment,
    LoanRateChange,
    ReferenceRate,
    ReferenceRateValue,
)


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
    }
    data.update(extra)
    return data


def _step(owner, data: dict[str, str], step: int, *, go: str = "next"):
    return owner.client.post(
        "/loans/new",
        data={"csrf_token": owner.token("/loans/new"), **data, "step": str(step), "go": go},
        follow_redirects=False,
    )


def _create_original(owner, **extra: str) -> str:
    data = _wizard_data(**extra)
    for step in (1, 2, 3):
        response = _step(owner, data, step)
        assert response.status_code == 200, response.text
    saved = _step(owner, data, 4)
    assert saved.status_code == 303, saved.text
    with owner.db() as session:
        return str(
            session.scalars(
                select(Loan.id).where(Loan.workspace_id == owner.home_id, Loan.name == data["name"])
            ).one()
        )


def test_empty_loans_page_has_tabs_and_shared_empty_state(owner):
    page = owner.client.get("/loans")
    assert page.status_code == 200
    assert "data-tab-strip" in page.text
    assert "data-empty-state" in page.text
    assert "No loans yet" in page.text
    assert "data-loans-link" in owner.client.get("/").text


def test_loan_list_shows_the_portfolio_progress_and_status(owner):
    active_id = _create_original(owner, name="Active mortgage")
    paid_id = _create_original(
        owner,
        name="Paid loan",
        principal_original="1,000.00",
        origination_date="2025-12-01",
        first_payment_date="2026-01-01",
        term_months="1",
    )
    archived_id = _create_original(owner, name="Archived loan")
    owner.post(f"/loans/{archived_id}/archive")

    page = owner.client.get("/loans")
    assert page.status_code == 200
    assert "data-loan-portfolio" in page.text
    assert "data-portfolio-remaining" in page.text
    assert "data-portfolio-monthly" in page.text
    assert "data-portfolio-due" in page.text
    assert "data-portfolio-rate" in page.text
    assert "Remaining principal" in page.text
    assert "Monthly installments" in page.text
    assert "Due in the next 30 days" in page.text
    assert "Average rate" in page.text

    assert f'data-loan="{active_id}" data-loan-status="active"' in page.text
    assert f'data-loan="{paid_id}" data-loan-status="paid_off"' in page.text
    assert f'data-archived-loan="{archived_id}"' in page.text
    assert f'data-loan="{archived_id}" data-loan-status="archived"' in page.text
    assert page.text.count("data-loan-row-progress") == 3
    assert ">Paid off</span>" in page.text
    assert ">Archived</span>" in page.text
    assert "data-open-archived-loan" in page.text


def test_loan_list_skips_a_broken_schedule_with_a_note(owner):
    _create_original(owner)
    with owner.db() as session, session.begin():
        session.execute(delete(LoanRateChange).where(LoanRateChange.workspace_id == owner.home_id))
    page = owner.client.get("/loans")
    assert page.status_code == 200
    assert "data-portfolio-unavailable" in page.text
    assert "1 loan is not included" in page.text
    assert 'data-loan-status="active"' in page.text
    assert "data-loan-row-progress" not in page.text


def test_original_path_wizard_keeps_values_and_saves(owner):
    first = owner.client.get("/loans/new")
    assert first.status_code == 200
    assert 'data-loan-wizard="1"' in first.text
    assert "I know the original terms" in first.text

    missing = _step(owner, _wizard_data(name=""), 1)
    assert missing.status_code == 400 and "Enter a name." in missing.text

    second = _step(owner, _wizard_data(), 1)
    assert 'data-loan-wizard="2"' in second.text
    assert 'type="hidden" name="name" value="Mortgage"' in second.text
    assert "Original principal" in second.text

    bad_term = _step(owner, _wizard_data(term_months="0"), 2)
    assert bad_term.status_code == 400 and "term between 1 and 600" in bad_term.text

    third = _step(owner, _wizard_data(), 2)
    assert 'data-loan-wizard="3"' in third.text
    high = _step(owner, _wizard_data(fixed_rate_percent="30"), 3)
    assert high.status_code == 400 and "above 25%" in high.text
    fourth = _step(owner, _wizard_data(high_rate_confirmed="1", fixed_rate_percent="30"), 3)
    assert 'data-loan-wizard="4"' in fourth.text

    saved = _step(
        owner,
        _wizard_data(high_rate_confirmed="1", fixed_rate_percent="30"),
        4,
    )
    assert saved.status_code == 303 and "notice=loan_created" in saved.headers["location"]
    with owner.db() as session:
        loan = session.scalars(select(Loan).where(Loan.workspace_id == owner.home_id)).one()
        assert loan.name == "Mortgage"
        assert loan.currency == "EUR"
        changes = session.scalars(
            select(LoanRateChange).where(LoanRateChange.loan_id == loan.id)
        ).all()
        assert [(row.effective_from, row.rate_bp) for row in changes] == [(date(2026, 1, 1), 3_000)]
        assert (
            session.scalars(
                select(LoanBalanceCheckpoint).where(LoanBalanceCheckpoint.loan_id == loan.id)
            ).all()
            == []
        )


def test_wizard_final_step_reviews_the_loan_and_its_first_installment(owner):
    data = _wizard_data(
        overpayment_mode="fixed_extra",
        overpayment_amount="100.00",
        cost_name_1="Property insurance",
        cost_mode_1="fixed",
        cost_fixed_amount_1="75.00",
    )
    for step in (1, 2, 3):
        response = _step(owner, data, step)
        assert response.status_code == 200, response.text
    assert "data-wizard-review" in response.text
    assert "data-review-name>Mortgage<" in response.text
    assert "data-review-entry>Original terms<" in response.text
    assert "data-review-base>€300,000.00<" in response.text
    assert "data-review-term>360 months<" in response.text
    assert "data-review-first-payment>Feb 1, 2026<" in response.text
    assert "data-review-rate>Fixed · 5.5%<" in response.text
    assert "data-review-overpayment>Extra €100.00 each month" in response.text
    assert "data-review-costs" in response.text and "Property insurance" in response.text
    assert "data-review-first-installment>€1,703.37<" in response.text
    assert "data-wizard-save-add" in response.text


@pytest.mark.parametrize(
    ("mode_fields", "saved_mode", "installment"),
    [
        ({}, "fixed", "€5,318.47"),
        ({"actual_365_payment_mode": "variable"}, "variable", "€5,329.98"),
    ],
)
@pytest.mark.parametrize("entry_path", ["original", "current"])
def test_wizard_saves_actual_365_payment_mode(
    owner, mode_fields, saved_mode, installment, entry_path
):
    data = _wizard_data(
        entry_path=entry_path,
        day_count="actual_365",
        principal_original="150,000.00" if entry_path == "current" else "120,000.00",
        origination_date="" if entry_path == "current" else "2026-01-01",
        current_balance="120,000.00" if entry_path == "current" else "",
        balance_date="2026-01-01" if entry_path == "current" else "",
        fixed_rate_percent="6",
        term_months="24",
        **mode_fields,
    )
    review = _step(owner, data, 3)
    assert review.status_code == 200
    assert "data-review-day-count>Actual/365<" in review.text
    assert f"data-review-first-installment>{installment}<" in review.text
    saved = _step(owner, data, 4)
    assert saved.status_code == 303, saved.text
    with owner.db() as session:
        loan = session.scalars(select(Loan).where(Loan.workspace_id == owner.home_id)).one()
        assert loan.day_count == "actual_365"
        assert loan.actual_365_payment_mode == saved_mode
        loan_id = loan.id
    settings = owner.client.get(saved.headers["location"])
    assert f"data-actual-365-payment>{saved_mode.title()} installment<" in settings.text
    schedule = owner.client.get(f"/loans/{loan_id}/schedule?schedule_page=1")
    assert schedule.status_code == 200
    first = re.search(r'data-schedule-row="1">.*?</tr>', schedule.text, re.DOTALL)
    assert first is not None
    assert "€611.51" in first.group()
    assert installment in first.group()


def test_edit_keeps_legacy_until_an_actual_365_mode_is_selected(owner):
    data = _wizard_data(
        day_count="actual_365",
        principal_original="120,000.00",
        fixed_rate_percent="6",
        term_months="24",
    )
    loan_id = _create_original(owner, **data)
    with owner.db() as session:
        loan = session.get(Loan, UUID(loan_id))
        assert loan is not None
        loan.actual_365_payment_mode = "legacy"
        session.commit()

    url = f"/loans/{loan_id}/edit"
    edit = owner.client.get(url)
    assert 'value="legacy" selected>Keep existing calculation<' in edit.text
    assert owner.post(url, data).status_code == 303
    with owner.db() as session:
        loan = session.get(Loan, UUID(loan_id))
        assert loan is not None and loan.actual_365_payment_mode == "legacy"
    invalid = owner.post(url, {**data, "actual_365_payment_mode": "other"})
    assert invalid.status_code == 400
    assert "Choose a valid Actual/365 installment." in invalid.text
    assert owner.post(url, {**data, "actual_365_payment_mode": "fixed"}).status_code == 303
    with owner.db() as session:
        loan = session.get(Loan, UUID(loan_id))
        assert loan is not None and loan.actual_365_payment_mode == "fixed"


def test_wizard_review_uses_the_current_balance_and_an_override(owner):
    data = _wizard_data(
        entry_path="current",
        current_balance="200,000.00",
        balance_date="2026-01-01",
        principal_original="300,000.00",
        first_payment_date="2026-02-01",
        term_months="240",
        installment_override="1,200.00",
    )
    for step in (1, 2, 3):
        response = _step(owner, data, step)
        assert response.status_code == 200, response.text
    assert "data-review-base>€200,000.00<" in response.text
    assert "data-review-entry>Current balance<" in response.text
    assert "data-review-first-installment>€1,200.00 " in response.text
    assert ">override</span>" in response.text


def test_wizard_save_and_add_another_redirects_to_a_fresh_form(owner):
    data = _wizard_data()
    for step in (1, 2, 3):
        assert _step(owner, data, step).status_code == 200
    saved = _step(owner, data, 4, go="save_add")
    assert saved.status_code == 303
    assert saved.headers["location"] == "/loans/new?notice=loan_created_another"
    with owner.db() as session:
        rows = session.scalars(select(Loan).where(Loan.workspace_id == owner.home_id)).all()
        assert len(rows) == 1
    fresh = owner.client.get(saved.headers["location"])
    assert fresh.status_code == 200
    assert "Loan saved. Add the next loan below." in fresh.text
    assert 'data-loan-wizard="1"' in fresh.text
    assert 'name="name" value=""' in fresh.text


def test_wizard_marks_field_errors_next_to_the_matching_input(owner):
    name_error = _step(owner, _wizard_data(name=""), 1)
    assert name_error.status_code == 400
    assert 'data-field-error="name"' in name_error.text
    assert 'aria-invalid="true"' in name_error.text
    assert "data-form-error" not in name_error.text

    term_error = _step(owner, _wizard_data(term_months="0"), 2)
    assert term_error.status_code == 400
    assert 'data-field-error="term_months"' in term_error.text
    assert 'aria-describedby="wizard-term_months-error"' in term_error.text

    rate_error = _step(owner, _wizard_data(fixed_rate_percent=""), 3)
    assert rate_error.status_code == 400
    assert 'data-field-error="fixed_rate_percent"' in rate_error.text
    assert "data-form-error" not in rate_error.text

    data = _wizard_data()
    for step in (1, 2, 3):
        assert _step(owner, data, step).status_code == 200
    cost_error = _step(
        owner,
        data | {"cost_name_1": "", "cost_mode_1": "fixed", "cost_fixed_amount_1": "75.00"},
        4,
    )
    assert cost_error.status_code == 400
    assert 'data-field-error="cost_name_1"' in cost_error.text
    assert 'aria-describedby="wizard-cost_name_1-error"' in cost_error.text


def test_wizard_saves_cost_components_with_effective_dates(owner):
    data = _wizard_data(
        cost_name_1="Property insurance",
        cost_mode_1="fixed",
        cost_fixed_amount_1="75.00",
        cost_effective_from_1="2026-02-01",
        cost_name_2="Life insurance",
        cost_mode_2="percent",
        cost_rate_percent_2="0.25",
    )
    for step in (1, 2, 3):
        assert _step(owner, data, step).status_code == 200
    saved = _step(owner, data, 4)
    assert saved.status_code == 303 and "notice=loan_created" in saved.headers["location"]
    with owner.db() as session:
        loan = session.scalars(select(Loan).where(Loan.workspace_id == owner.home_id)).one()
        components = {
            row.name: row
            for row in session.scalars(
                select(LoanCostComponent).where(LoanCostComponent.loan_id == loan.id)
            )
        }
    fixed = components["Property insurance"]
    assert fixed.mode == "fixed"
    assert fixed.fixed_minor == 7_500
    assert fixed.effective_from == date(2026, 2, 1)
    percent = components["Life insurance"]
    assert percent.mode == "percent"
    assert percent.rate_bp == 25
    assert percent.effective_from == date(2026, 1, 1)


def test_wizard_rejects_a_cost_row_without_a_name_or_amount(owner):
    data = _wizard_data(
        cost_name_1="Insurance",
        cost_mode_1="fixed",
        cost_fixed_amount_1="",
    )
    for step in (1, 2, 3):
        assert _step(owner, data, step).status_code == 200
    response = _step(owner, data, 4)
    assert response.status_code == 400
    assert "Enter a cost name" in response.text
    assert 'value="Insurance"' in response.text
    with owner.db() as session:
        assert session.scalars(select(Loan)).all() == []


def test_loan_overview_shows_the_same_status_badge_as_the_list(owner):
    loan_id = _create_original(owner)
    page = owner.client.get(f"/loans/{loan_id}")
    assert 'data-loan-status-badge="active"' in page.text
    assert ">Active</span>" in page.text

    owner.post(f"/loans/{loan_id}/archive")
    archived = owner.client.get(f"/loans/{loan_id}")
    assert 'data-loan-status-badge="archived"' in archived.text
    assert ">Archived</span>" in archived.text

    paid_id = _create_original(
        owner,
        name="Almost paid",
        principal_original="1,000.00",
        origination_date="2025-12-01",
        first_payment_date="2026-01-01",
        term_months="1",
    )
    paid = owner.client.get(f"/loans/{paid_id}")
    assert 'data-loan-status-badge="paid_off"' in paid.text
    assert ">Paid off</span>" in paid.text


def test_loan_detail_renders_a_notice_and_ignores_unknown_codes(owner):
    loan_id = _create_original(owner)
    notice = owner.client.get(f"/loans/{loan_id}?notice=loan_created")
    assert notice.status_code == 200
    assert "Loan saved." in notice.text
    assert 'id="toast-container"' in notice.text and "data-toast" in notice.text
    unknown = owner.client.get(f"/loans/{loan_id}?notice=unknown")
    assert unknown.status_code == 200


def test_payment_day_defaults_to_the_first_payment_date(owner):
    loan_id = _create_original(owner, first_payment_date="2026-02-15", payment_day="")
    with owner.db() as session:
        loan = session.get(Loan, UUID(loan_id))
        assert loan is not None
        assert loan.payment_day == 15


def test_rate_change_requires_an_explicit_rate(owner):
    loan_id = _create_original(owner)
    response = owner.post(
        f"/loans/{loan_id}/rate-changes",
        {"effective_from": "2027-01-01", "rate_percent": "", "high_rate_confirmed": ""},
    )
    assert response.status_code == 400
    assert "Enter a rate" in response.text


def test_a_rate_change_cannot_push_a_target_below_the_installment(owner):
    loan_id = _create_original(
        owner,
        overpayment_mode="target_total",
        overpayment_amount="2,000.00",
    )
    response = owner.post(
        f"/loans/{loan_id}/rate-changes",
        {
            "effective_from": "2026-01-15",
            "rate_percent": "30",
            "high_rate_confirmed": "1",
        },
    )
    assert response.status_code == 400
    assert "target total cannot be below" in response.text
    with owner.db() as session:
        assert len(session.scalars(select(LoanRateChange)).all()) == 1


@pytest.mark.parametrize(
    ("entry_path", "new_start", "expected_status"),
    [
        ("original", "2026-12-01", 303),
        ("current", "2026-12-01", 303),
        ("original", "2026-10-01", 303),
        ("original", "2027-02-01", 400),
        ("original", "2027-03-01", 400),
    ],
)
def test_editing_a_loan_start_moves_only_its_initial_fixed_rate(
    owner, entry_path, new_start, expected_status
):
    start_field = "origination_date" if entry_path == "original" else "balance_date"
    data = _wizard_data(
        entry_path=entry_path,
        origination_date="",
        current_balance="250,000.00" if entry_path == "current" else "",
        first_payment_date="2026-12-01",
    )
    data[start_field] = "2026-11-01"
    for step in (1, 2, 3):
        assert _step(owner, data, step).status_code == 200
    assert _step(owner, data, 4).status_code == 303
    with owner.db() as session:
        loan_id = session.scalars(select(Loan.id)).one()
        initial_rate_id = session.scalars(select(LoanRateChange.id)).one()

    response = owner.post(
        f"/loans/{loan_id}/rate-changes",
        {"effective_from": "2027-02-01", "rate_percent": "6.0"},
    )
    assert response.status_code == 303
    updated = owner.post(
        f"/loans/{loan_id}/edit",
        {**data, start_field: new_start, "first_payment_date": "2027-04-01"},
    )
    assert updated.status_code == expected_status

    recorded_start = date.fromisoformat(new_start if expected_status == 303 else "2026-11-01")
    with owner.db() as session:
        loan = session.get(Loan, loan_id)
        assert loan is not None
        if entry_path == "original":
            assert loan.origination_date == recorded_start
        else:
            assert session.scalars(select(LoanBalanceCheckpoint.as_of)).one() == recorded_start
        rates = session.scalars(
            select(LoanRateChange).order_by(LoanRateChange.effective_from)
        ).all()
        assert [(rate.effective_from, rate.rate_bp) for rate in rates] == [
            (recorded_start, 550),
            (date(2027, 2, 1), 600),
        ]
        assert rates[0].id == initial_rate_id


def test_edit_shows_the_regular_overpayment_and_links_to_its_settings(owner):
    loan_id = _create_original(
        owner,
        principal_original="900.00",
        overpayment_mode="target_total",
        overpayment_amount="900.00",
    )
    edit = owner.client.get(f"/loans/{loan_id}/edit")
    assert edit.status_code == 200
    assert "data-edit-overpayment-note" in edit.text
    assert "Target total" in edit.text
    assert "#overpayments" in edit.text

    response = owner.post(
        f"/loans/{loan_id}/edit",
        {
            "name": "Mortgage",
            "kind": "annuity",
            "principal_original": "900,000.00",
            "origination_date": "2026-01-01",
            "first_payment_date": "2026-02-01",
            "term_months": "360",
            "payment_day": "1",
            "installment_override": "7,260.30",
        },
    )
    assert response.status_code == 400
    assert "target total cannot be below" in response.text
    assert "data-target-error-link" in response.text
    assert "#overpayments" in response.text
    assert "data-form-error" in response.text
    with owner.db() as session:
        loan = session.get(Loan, UUID(loan_id))
        assert loan is not None
        assert loan.principal_original_minor == 90_000
        assert loan.installment_override_minor is None


def test_current_balance_wizard_creates_one_checkpoint(owner):
    data = _wizard_data(
        entry_path="current",
        name="Car loan",
        kind="equal_principal",
        principal_original="20,000.00",
        current_balance="15,000.00",
        balance_date="2026-02-01",
        origination_date="",
        first_payment_date="2026-03-01",
        term_months="60",
        payment_day="1",
        fixed_rate_percent="5",
    )
    for step in (1, 2, 3):
        assert _step(owner, data, step).status_code == 200
    saved = _step(owner, data, 4)
    assert saved.status_code == 303
    with owner.db() as session:
        loan = session.scalars(select(Loan).where(Loan.workspace_id == owner.home_id)).one()
        assert loan.origination_date is None
        assert loan.principal_original_minor == 2_000_000
        checkpoints = session.scalars(
            select(LoanBalanceCheckpoint).where(LoanBalanceCheckpoint.loan_id == loan.id)
        ).all()
        assert len(checkpoints) == 1
        assert checkpoints[0].as_of == date(2026, 2, 1)
        assert checkpoints[0].remaining_principal_minor == 1_500_000


def test_settings_supports_rate_cost_and_overpayment_dialogs(owner):
    loan_id = _create_original(owner)
    detail = owner.client.get(f"/loans/{loan_id}")
    assert detail.status_code == 200
    assert "Rate changes" not in detail.text and "Cost components" not in detail.text
    settings = owner.client.get(f"/loans/{loan_id}/settings")
    assert settings.status_code == 200
    assert "Rate changes" in settings.text and "Cost components" in settings.text
    assert "Overpayments" in settings.text and "Starting balance" not in settings.text

    rate = owner.post(
        f"/loans/{loan_id}/rate-changes",
        {"effective_from": "2027-01-01", "rate_percent": "6", "high_rate_confirmed": ""},
    )
    assert rate.status_code == 303
    assert f"/loans/{loan_id}/settings" in rate.headers["location"]
    assert "notice=rate_saved" in rate.headers["location"]
    cost = owner.post(
        f"/loans/{loan_id}/costs",
        {
            "name": "Insurance",
            "mode": "fixed",
            "fixed_amount": "25.00",
            "effective_from": "2026-01-01",
            "effective_to": "",
        },
    )
    assert cost.status_code == 303 and "notice=cost_saved" in cost.headers["location"]
    overpayment = owner.post(
        f"/loans/{loan_id}/overpayments",
        {"date": "2026-06-01", "amount": "1,000.00", "note": "Bonus"},
    )
    assert overpayment.status_code == 303
    with owner.db() as session:
        assert session.scalars(select(LoanRateChange)).all()
        component = session.scalars(select(LoanCostComponent)).one()
        assert component.fixed_minor == 2_500
        item = session.scalars(select(LoanOverpayment)).one()
        assert item.amount_minor == 100_000

    edited = owner.post(
        f"/loans/{loan_id}/edit",
        {
            "name": "Renamed mortgage",
            "kind": "annuity",
            "principal_original": "300,000.00",
            "origination_date": "2026-01-01",
            "first_payment_date": "2026-02-01",
            "term_months": "240",
            "payment_day": "1",
            "installment_override": "",
        },
    )
    assert edited.status_code == 303 and "notice=terms_saved" in edited.headers["location"]
    archived = owner.post(f"/loans/{loan_id}/archive")
    assert archived.status_code == 303 and "notice=loan_archived" in archived.headers["location"]
    assert "archived" in owner.client.get(f"/loans/{loan_id}").text
    restored = owner.post(f"/loans/{loan_id}/restore")
    assert restored.status_code == 303 and "notice=loan_restored" in restored.headers["location"]


def test_reference_rates_page_crud(owner):
    page = owner.client.get("/loans/reference-rates")
    assert page.status_code == 200 and "No reference rates yet" in page.text
    created = owner.post("/loans/reference-rates", {"name": "EURIBOR 6M", "notes": "Euro area"})
    assert (
        created.status_code == 303 and "notice=reference_rate_saved" in created.headers["location"]
    )
    with owner.db() as session:
        rate = session.scalars(select(ReferenceRate)).one()
        rate_id = rate.id
    added = owner.post(
        f"/loans/reference-rates/{rate_id}/values",
        {
            "effective_from": "2027-04-01",
            "value_percent": "4.5",
            "high_rate_confirmed": "",
        },
    )
    assert added.status_code == 303
    with owner.db() as session:
        value = session.scalars(select(ReferenceRateValue)).one()
        assert value.value_bp == 450 and value.effective_from == date(2027, 4, 1)
        value_id = value.id
    updated = owner.post(
        f"/loans/reference-rates/{rate_id}/values/{value_id}",
        {
            "effective_from": "2027-05-01",
            "value_percent": "4.75",
            "high_rate_confirmed": "",
        },
    )
    assert updated.status_code == 303
    deleted = owner.post(f"/loans/reference-rates/{rate_id}/values/{value_id}/delete")
    assert (
        deleted.status_code == 303
        and "notice=reference_value_deleted" in deleted.headers["location"]
    )


def test_reference_rates_compact_view_shows_sparkline_values_and_used_by(owner):
    owner.post("/loans/reference-rates", {"name": "EURIBOR 6M", "notes": "Euro area"})
    with owner.db() as session:
        rate = session.scalars(select(ReferenceRate)).one()
        rate_id = rate.id
    for day, value in (("2026-01-01", "4.0"), ("2027-01-01", "4.5")):
        added = owner.post(
            f"/loans/reference-rates/{rate_id}/values",
            {"effective_from": day, "value_percent": value, "high_rate_confirmed": ""},
        )
        assert added.status_code == 303
    loan_id = _create_original(
        owner,
        name="Variable mortgage",
        rate_mode="variable",
        fixed_rate_percent="",
        reference_rate_id=str(rate_id),
        margin_percent="1.5",
    )
    page = owner.client.get("/loans/reference-rates")
    assert page.status_code == 200
    assert "data-reference-rates-list" in page.text
    assert f'data-reference-rate="{rate_id}"' in page.text
    assert "data-reference-current" in page.text and "4%" in page.text
    assert "data-reference-sparkline" in page.text and "<polyline points=" in page.text
    assert "data-reference-used-by" in page.text and "1 loan" in page.text
    assert f'href="/loans/{loan_id}"' in page.text
    assert "data-reference-values" in page.text
    assert "Past value" in page.text
    assert "data-reference-value=" in page.text

    owner.post("/loans/reference-rates", {"name": "WIRON", "notes": ""})
    page = owner.client.get("/loans/reference-rates")
    assert page.text.count("data-reference-sparkline") == 2
    assert "No values yet." in page.text
    assert "Not used" in page.text


def test_loan_and_archived_titles_open_the_detail_without_an_actions_column(owner):
    loan_id = _create_original(owner)
    page = owner.client.get("/loans")
    assert f'href="/loans/{loan_id}"' in page.text
    assert "data-open-loan>Mortgage</a>" in page.text
    assert ">Open<" not in page.text
    assert "Actions" not in page.text

    owner.post(f"/loans/{loan_id}/archive")
    archived = owner.client.get("/loans")
    assert "data-open-archived-loan>Mortgage</a>" in archived.text
    assert ">Open<" not in archived.text
    assert "Actions" not in archived.text


def test_viewer_sees_loans_but_not_write_controls(owner):
    _create_original(owner)
    owner.set_admin_role("viewer")
    page = owner.client.get("/loans")
    assert page.status_code == 200
    assert "Add loan" not in page.text
    loan_id = page.text.split('data-loan="')[1].split('"')[0]
    detail = owner.client.get("/loans/" + loan_id)
    assert detail.status_code == 200
    assert "Edit terms" not in detail.text
    settings = owner.client.get(f"/loans/{loan_id}/settings")
    assert settings.status_code == 200
    assert "data-edit-terms" not in settings.text
    assert "Save overpayment settings" not in settings.text
    post = owner.post(
        "/loans/new",
        _wizard_data() | {"step": "1", "go": "next"},
    )
    assert post.status_code == 403


def test_settings_short_forms_open_from_query_parameters_without_javascript(owner):
    loan_id = _create_original(owner)
    for form, dialog in (
        ("cost", "cost-dialog"),
        ("overpayment", "overpayment-dialog"),
        ("rate", "rate-dialog"),
    ):
        page = owner.client.get(f"/loans/{loan_id}/settings?form={form}")
        assert page.status_code == 200
        assert f'id="{dialog}"' in page.text
        start = page.text.index(f'id="{dialog}"')
        assert " open>" in page.text[start : start + 600]


def test_current_balance_terms_edit_updates_the_checkpoint(owner):
    data = _wizard_data(
        entry_path="current",
        name="Car loan",
        kind="equal_principal",
        principal_original="20,000.00",
        current_balance="15,000.00",
        balance_date="2026-02-01",
        origination_date="",
        first_payment_date="2026-03-01",
        term_months="60",
        payment_day="1",
        fixed_rate_percent="5",
    )
    for step in (1, 2, 3):
        assert _step(owner, data, step).status_code == 200
    saved = _step(owner, data, 4)
    assert saved.status_code == 303
    with owner.db() as session:
        loan = session.scalars(select(Loan).where(Loan.workspace_id == owner.home_id)).one()
        loan_id = loan.id
    edit = owner.client.get(f"/loans/{loan_id}/edit")
    assert edit.status_code == 200 and "Starting balance" in edit.text
    assert 'name="balance_date" type="date" value="2026-02-01"' in edit.text
    updated = owner.post(
        f"/loans/{loan_id}/edit",
        {
            "name": "Car loan",
            "kind": "annuity",
            "principal_original": "20,000.00",
            "current_balance": "14,000.00",
            "balance_date": "2026-02-01",
            "first_payment_date": "2026-03-01",
            "term_months": "59",
            "payment_day": "1",
            "installment_override": "260.00",
        },
    )
    assert updated.status_code == 303
    with owner.db() as session:
        checkpoint = session.scalars(
            select(LoanBalanceCheckpoint).where(LoanBalanceCheckpoint.loan_id == loan_id)
        ).one()
        assert checkpoint.remaining_principal_minor == 1_400_000
        loan = session.get(Loan, loan_id)
        assert loan is not None
        assert loan.term_months == 59 and loan.kind == "annuity"


def test_variable_loan_wizard_uses_a_reference_rate(owner):
    created = owner.post("/loans/reference-rates", {"name": "EURIBOR 6M", "notes": ""})
    assert created.status_code == 303
    with owner.db() as session:
        rate = session.scalars(select(ReferenceRate)).one()
        rate_id = rate.id
    value = owner.post(
        f"/loans/reference-rates/{rate_id}/values",
        {
            "effective_from": "2026-01-01",
            "value_percent": "4",
            "high_rate_confirmed": "",
        },
    )
    assert value.status_code == 303
    data = _wizard_data(
        name="Variable mortgage",
        rate_mode="variable",
        fixed_rate_percent="",
        reference_rate_id=str(rate_id),
        margin_percent="1.5",
    )
    for step in (1, 2, 3):
        assert _step(owner, data, step).status_code == 200
    saved = _step(owner, data, 4)
    assert saved.status_code == 303
    with owner.db() as session:
        loan = session.scalars(select(Loan).where(Loan.workspace_id == owner.home_id)).one()
        assert loan.rate_mode == "variable"
        assert loan.reference_rate_id == rate_id
        assert loan.margin_bp == 150


def _wizard_post(owner, data: dict[str, str], *, headers: dict[str, str] | None = None):
    return owner.client.post(
        "/loans/new",
        data={"csrf_token": owner.token("/loans/new"), **data},
        headers=headers or {},
        follow_redirects=False,
    )


def _cost_row(index: int, **fields: str) -> dict[str, str]:
    return {f"cost_{field}_{index}": value for field, value in fields.items()}


def _open_review(owner, data: dict[str, str]):
    response = None
    for step in (1, 2, 3):
        response = _step(owner, data, step)
        assert response.status_code == 200, response.text
    assert response is not None
    return response


def _count_costs(owner) -> list[LoanCostComponent]:
    with owner.db() as session:
        return list(session.scalars(select(LoanCostComponent).order_by(LoanCostComponent.name)))


def _advanced_details_open(html: str) -> bool:
    marker = '<details class="border border-line p-4" data-wizard-advanced'
    start = html.index(marker)
    end = html.index(">", start)
    return " open" in html[start:end]


def test_review_first_wizard_collapses_costs_and_advanced_options(owner):
    response = _open_review(owner, _wizard_data())
    assert response.status_code == 200
    assert "data-wizard-review" in response.text
    review_at = response.text.index("data-wizard-review")
    advanced_at = response.text.index("data-wizard-advanced")
    costs_at = response.text.index("data-wizard-costs")
    assert review_at < advanced_at < costs_at
    assert not _advanced_details_open(response.text)
    assert ' name="installment_override"' in response.text
    assert "data-wizard-cost-row" not in response.text
    assert 'name="cost_name_1"' not in response.text
    assert "data-wizard-cost-add" in response.text
    assert "data-wizard-cost-count" in response.text and "0 of 3" in response.text
    assert "data-wizard-default-submit" in response.text
    assert (
        '<li class="flex items-center gap-2 font-semibold text-ink " aria-current="step">'
        in response.text
    )
    assert "Review" in response.text


def test_wizard_costs_add_one_at_a_time_count_remove_and_limit(owner):
    data = _wizard_data()
    _open_review(owner, data)

    first = _wizard_post(owner, data | {"step": "4", "cost_add": "1"})
    assert first.status_code == 200
    assert first.text.count("data-wizard-cost-row=") == 1
    assert "1 of 3" in first.text
    assert "data-autofocus" in first.text
    assert 'name="cost_name_1"' in first.text

    row1 = _cost_row(1, name="Insurance", mode="fixed", fixed_amount="75.00")
    second = _wizard_post(
        owner,
        data
        | {
            "step": "4",
            "cost_add": "1",
            "cost_present_1": "1",
        }
        | row1,
    )
    assert second.status_code == 200
    assert second.text.count("data-wizard-cost-row=") == 2
    assert "2 of 3" in second.text
    assert "data-review-cost" in second.text and "Insurance" in second.text
    assert 'value="75.00"' in second.text

    third = _wizard_post(
        owner,
        data
        | {"step": "4", "cost_add": "1", "cost_present_1": "1", "cost_present_2": "1"}
        | row1
        | _cost_row(2, name="Life insurance", mode="percent", rate_percent="0.25"),
    )
    assert third.status_code == 200
    assert third.text.count("data-wizard-cost-row=") == 3
    assert "3 of 3" in third.text
    assert "data-wizard-cost-add" not in third.text
    assert "Life insurance" in third.text

    rows = (
        data
        | {"step": "4", "cost_present_1": "1", "cost_present_2": "1", "cost_present_3": "1"}
        | row1
        | _cost_row(2, name="Life insurance", mode="percent", rate_percent="0.25")
        | _cost_row(3, name="Property tax", mode="fixed", fixed_amount="12.50")
    )
    refused = _wizard_post(owner, rows | {"go": "next", "cost_add": "1"})
    assert refused.status_code == 400
    assert "You can add up to three cost components." in refused.text
    assert refused.text.count("data-wizard-cost-row=") == 3
    assert "data-wizard-cost-add" not in refused.text
    assert _count_costs(owner) == []

    removed = _wizard_post(owner, rows | {"go": "save_add", "cost_remove": "2"})
    assert removed.status_code == 200
    assert removed.text.count("data-wizard-cost-row=") == 2
    assert "2 of 3" in removed.text
    assert "data-wizard-cost-add" in removed.text
    assert "Life insurance" not in removed.text
    assert "Property tax" in removed.text
    assert removed.text.count("data-review-cost>") == 2
    assert _count_costs(owner) == []

    bad_remove = _wizard_post(owner, data | {"step": "4", "cost_remove": "9"})
    assert bad_remove.status_code == 400
    assert "That cost component is no longer available." in bad_remove.text


def test_wizard_three_mixed_fees_are_reviewed_and_saved(owner):
    data = _wizard_data()
    _open_review(owner, data)
    rows = {
        "cost_present_1": "1",
        "cost_present_2": "1",
        "cost_present_3": "1",
    }
    row1 = _cost_row(
        1,
        name="Property insurance",
        mode="fixed",
        fixed_amount="75.00",
        effective_from="2026-02-01",
    )
    row2 = _cost_row(2, name="Life insurance", mode="percent", rate_percent="0.25")
    row3 = _cost_row(
        3,
        name="Administration fee",
        mode="fixed",
        fixed_amount="12.50",
        effective_from="2026-03-01",
        effective_to="2026-12-31",
    )
    values = data | {"step": "4"} | rows | row1 | row2 | row3
    added = _wizard_post(owner, values | {"cost_add": "1"})
    # Already three rows: the limit refuses a fourth without saving or losing the rows.
    assert added.status_code == 400
    assert added.text.count("data-review-cost>") == 3
    for name in ("Property insurance", "Life insurance", "Administration fee"):
        assert name in added.text
    saved = _wizard_post(owner, values | {"go": "next"})
    assert saved.status_code == 303
    with owner.db() as session:
        loan = session.scalars(select(Loan).where(Loan.workspace_id == owner.home_id)).one()
        components = {
            row.name: row
            for row in session.scalars(
                select(LoanCostComponent).where(LoanCostComponent.loan_id == loan.id)
            )
        }
    assert set(components) == {"Property insurance", "Life insurance", "Administration fee"}
    assert components["Property insurance"].mode == "fixed"
    assert components["Property insurance"].fixed_minor == 7_500
    assert components["Property insurance"].effective_from == date(2026, 2, 1)
    assert components["Property insurance"].effective_to is None
    assert components["Life insurance"].mode == "percent"
    assert components["Life insurance"].rate_bp == 25
    assert components["Life insurance"].effective_from == date(2026, 1, 1)
    assert components["Administration fee"].fixed_minor == 1_250
    assert components["Administration fee"].effective_from == date(2026, 3, 1)
    assert components["Administration fee"].effective_to == date(2026, 12, 31)


def test_wizard_advanced_state_and_rows_survive_errors_back_and_next(owner):
    data = _wizard_data(
        installment_override="1,200.00",
        overpayment_mode="fixed_extra",
        overpayment_amount="100.00",
        overpayment_strategy="reduce_installment",
        advanced_open="1",
        cost_present_1="1",
        cost_present_2="1",
        cost_name_1="Insurance",
        cost_mode_1="fixed",
        cost_fixed_amount_1="75.00",
        cost_name_2="Life insurance",
        cost_mode_2="percent",
        cost_rate_percent_2="0.25",
    )
    review = _open_review(owner, data)
    assert review.status_code == 200
    assert _advanced_details_open(review.text)
    assert "data-review-first-installment>€1,200.00 " in review.text
    assert ">override</span>" in review.text
    assert "data-review-overpayment>Extra €100.00 each month · lower the installment" in review.text
    assert review.text.count("data-review-cost>") == 2

    back = _wizard_post(owner, data | {"step": "4", "go": "back"})
    assert back.status_code == 200
    assert 'data-loan-wizard="3"' in back.text
    assert 'type="hidden" name="installment_override" value="1,200.00"' in back.text
    assert 'type="hidden" name="overpayment_mode" value="fixed_extra"' in back.text
    assert 'type="hidden" name="advanced_open" value="1"' in back.text
    assert 'type="hidden" name="cost_name_1" value="Insurance"' in back.text
    assert 'type="hidden" name="cost_present_2" value="1"' in back.text

    next_values = data | {"step": "3", "go": "next", "fixed_rate_percent": "6"}
    next_review = _wizard_post(owner, next_values)
    assert next_review.status_code == 200
    assert 'data-loan-wizard="4"' in next_review.text
    assert "data-review-rate>Fixed · 6%" in next_review.text
    assert next_review.text.count("data-review-cost>") == 2
    assert "data-review-cost>Life insurance" in next_review.text
    assert ">override</span>" in next_review.text
    assert "data-review-overpayment>Extra €100.00 each month" in next_review.text
    assert _advanced_details_open(next_review.text)
    saved = _wizard_post(owner, next_values | {"step": "4", "go": "next"})
    assert saved.status_code == 303
    with owner.db() as session:
        loan = session.scalars(select(Loan).where(Loan.workspace_id == owner.home_id)).one()
        assert loan.installment_override_minor == 120_000
        assert loan.overpayment_mode == "fixed_extra"
        assert loan.overpayment_amount_minor == 10_000
        assert loan.overpayment_strategy == "reduce_installment"
        assert len(session.scalars(select(LoanCostComponent)).all()) == 2


def test_wizard_validation_errors_keep_sections_and_omit_invalid_optional_values(owner):
    data = _wizard_data()
    _open_review(owner, data)

    bad_cost = _wizard_post(
        owner,
        data
        | {
            "step": "4",
            "go": "next",
            "cost_present_1": "1",
            "cost_name_1": "",
            "cost_mode_1": "fixed",
            "cost_fixed_amount_1": "75.00",
            "advanced_open": "0",
        },
    )
    assert bad_cost.status_code == 400
    assert 'data-field-error="cost_name_1"' in bad_cost.text
    assert 'aria-describedby="wizard-cost_name_1-error"' in bad_cost.text
    review_panel = bad_cost.text[
        bad_cost.text.index("data-wizard-review") : bad_cost.text.index("data-wizard-advanced")
    ]
    assert "€75.00" not in review_panel
    assert "data-review-cost>" not in bad_cost.text
    assert not _advanced_details_open(bad_cost.text)

    override_data = _wizard_data(
        kind="equal_principal",
        installment_override="1,200.00",
        advanced_open="1",
    )
    override_review = _open_review(owner, override_data)
    assert ">override</span>" not in override_review.text
    override_error = _wizard_post(
        owner, override_data | {"step": "4", "go": "next", "fixed_rate_percent": "5.5"}
    )
    assert override_error.status_code == 400
    assert "An installment override applies only to an annuity loan." in override_error.text
    assert 'data-field-error="installment_override"' in override_error.text
    assert 'aria-invalid="true"' in override_error.text
    assert _advanced_details_open(override_error.text)
    override_panel = override_error.text[
        override_error.text.index("data-wizard-review") : override_error.text.index(
            "data-wizard-advanced"
        )
    ]
    assert "€1,200.00" not in override_panel
    assert ">override</span>" not in override_panel

    target_data = _wizard_data(
        overpayment_mode="target_total",
        overpayment_amount="100.00",
        advanced_open="0",
    )
    target_review = _open_review(owner, target_data)
    assert "data-review-overpayment>" in target_review.text
    assert "Target total" not in target_review.text
    target_error = _wizard_post(owner, target_data | {"step": "4", "go": "next"})
    assert target_error.status_code == 400
    assert "The target total cannot be below the monthly installment." in target_error.text
    assert 'data-field-error="overpayment_amount"' in target_error.text
    target_panel = target_error.text[
        target_error.text.index("data-wizard-review") : target_error.text.index(
            "data-wizard-advanced"
        )
    ]
    assert "Target total" not in target_panel
    assert "€100.00" not in target_panel
    assert _advanced_details_open(target_error.text)


def test_wizard_removed_cost_does_not_return_after_back_next_or_save(owner):
    data = _wizard_data(
        cost_present_1="1",
        cost_present_2="1",
        cost_name_1="Keep me",
        cost_mode_1="fixed",
        cost_fixed_amount_1="75.00",
        cost_name_2="Remove me",
        cost_mode_2="percent",
        cost_rate_percent_2="0.25",
    )
    removed = _wizard_post(owner, data | {"step": "4", "cost_remove": "2"})
    assert removed.status_code == 200
    assert "Remove me" not in removed.text
    assert "Keep me" in removed.text
    assert _count_costs(owner) == []
    cleaned = {
        "entry_path": "original",
        "name": "Mortgage",
        "kind": "annuity",
        "principal_original": "300,000.00",
        "origination_date": "2026-01-01",
        "current_balance": "",
        "balance_date": "",
        "first_payment_date": "2026-02-01",
        "term_months": "360",
        "payment_day": "1",
        "rate_mode": "fixed",
        "fixed_rate_percent": "5.5",
        "reference_rate_id": "",
        "margin_percent": "",
        "high_rate_confirmed": "",
        "drawdown_mode": "full_at_origination",
        "interest_only_months": "0",
        "installment_override": "",
        "overpayment_mode": "none",
        "overpayment_amount": "",
        "overpayment_strategy": "reduce_term",
        "advanced_open": "0",
        "step": "4",
        "cost_present_1": "1",
        "cost_name_1": "Keep me",
        "cost_mode_1": "fixed",
        "cost_fixed_amount_1": "75.00",
    }
    back_ok = _wizard_post(owner, cleaned | {"go": "back"})
    assert back_ok.status_code == 200 and 'data-loan-wizard="3"' in back_ok.text
    assert "Remove me" not in back_ok.text
    next_review = _wizard_post(owner, cleaned | {"step": "3", "go": "next"})
    assert next_review.status_code == 200
    assert "Keep me" in next_review.text and "Remove me" not in next_review.text
    saved = _wizard_post(owner, cleaned | {"step": "4", "go": "next"})
    assert saved.status_code == 303
    assert [row.name for row in _count_costs(owner)] == ["Keep me"]


def test_wizard_htmx_add_remove_fragments_and_full_page_responses(owner):
    data = _wizard_data()
    _open_review(owner, data)
    token = owner.token("/loans/new")
    headers = {"HX-Request": "true", "X-CSRF-Token": token}

    full = _wizard_post(owner, data | {"step": "4", "cost_add": "1"})
    assert full.status_code == 200
    assert "<!doctype html>" in full.text
    assert "data-sidebar" in full.text
    assert 'data-wizard-cost-row="1"' in full.text
    assert "1 of 3" in full.text
    assert "HX-Request" in full.headers["Vary"]

    fragment = owner.client.post(
        "/loans/new",
        data=data | {"step": "4", "cost_add": "1"},
        headers=headers,
        follow_redirects=False,
    )
    assert fragment.status_code == 200
    assert "<!doctype html>" not in fragment.text.lower()
    assert "data-sidebar" not in fragment.text
    assert 'id="loan-wizard-region"' in fragment.text
    assert 'data-wizard-cost-row="1"' in fragment.text
    assert "1 of 3" in fragment.text
    assert "data-wizard-review" in fragment.text
    assert "data-autofocus" in fragment.text
    assert "cost_name_1" in fragment.text
    assert "HX-Request" in fragment.headers["Vary"]

    rows = (
        data
        | {"step": "4", "cost_present_1": "1", "cost_present_2": "1"}
        | _cost_row(1, name="Insurance", mode="fixed", fixed_amount="75.00")
        | _cost_row(2, name="Life insurance", mode="percent", rate_percent="0.25")
    )
    removed = owner.client.post(
        "/loans/new",
        data=rows | {"cost_remove": "1"},
        headers=headers,
        follow_redirects=False,
    )
    assert removed.status_code == 200
    assert "<!doctype html>" not in removed.text.lower()
    assert 'data-wizard-cost-row="1"' in removed.text
    assert 'data-wizard-cost-row="2"' not in removed.text
    assert "Life insurance" in removed.text and "Insurance" not in removed.text
    assert "1 of 3" in removed.text
    assert "data-wizard-cost-add" in removed.text and "data-autofocus" in removed.text
    assert "HX-Request" in removed.headers["Vary"]

    limit_rows = (
        data
        | {
            "step": "4",
            "cost_present_1": "1",
            "cost_present_2": "1",
            "cost_present_3": "1",
        }
        | _cost_row(1, name="A", mode="fixed", fixed_amount="1.00")
        | _cost_row(2, name="B", mode="fixed", fixed_amount="2.00")
        | _cost_row(3, name="C", mode="fixed", fixed_amount="3.00")
    )
    refused = owner.client.post(
        "/loans/new",
        data=limit_rows | {"cost_add": "1"},
        headers=headers,
        follow_redirects=False,
    )
    assert refused.status_code == 400
    assert "<!doctype html>" not in refused.text.lower()
    assert "You can add up to three cost components." in refused.text
    assert refused.text.count("data-wizard-cost-row=") == 3
    assert "HX-Request" in refused.headers["Vary"]


def test_wizard_cost_actions_require_csrf_and_editor(owner):
    data = _wizard_data()
    _open_review(owner, data)
    no_csrf = owner.client.post(
        "/loans/new",
        data=data | {"step": "4", "cost_add": "1"},
        follow_redirects=False,
    )
    assert no_csrf.status_code == 403
    assert "Form expired" in no_csrf.text
    bad_csrf = owner.client.post(
        "/loans/new",
        data=data | {"step": "4", "cost_add": "1", "csrf_token": "forged"},
        follow_redirects=False,
    )
    assert bad_csrf.status_code == 403
    assert "Form expired" in bad_csrf.text

    owner.set_admin_role("viewer")
    token = owner.token("/")
    for action in ({"cost_add": "1"}, {"cost_remove": "1"}):
        response = owner.client.post(
            "/loans/new",
            data=data | {"step": "4"} | action,
            headers={"X-CSRF-Token": token},
            follow_redirects=False,
        )
        assert response.status_code == 403
        assert "Access denied" in response.text
    with owner.db() as session:
        assert session.scalars(select(Loan)).all() == []


def test_wizard_polish_review_first_copy(owner):
    owner.client.headers["Accept-Language"] = "pl"
    data = _wizard_data()
    response = _open_review(owner, data)
    assert response.status_code == 200
    assert "Podsumowanie" in response.text
    assert "Opcje zaawansowane" in response.text
    assert "Dodaj składnik kosztów" in response.text
    assert "Składniki kosztów: 0 z 3" in response.text
    added = _wizard_post(owner, data | {"step": "4", "cost_add": "1"})
    assert added.status_code == 200
    assert "Składnik kosztów 1" in added.text
    assert "Usuń składnik kosztów 1" in added.text
    assert "Składniki kosztów: 1 z 3" in added.text


def test_wizard_cost_date_error_keeps_the_row_and_omits_it_from_review(owner):
    data = _wizard_data(
        cost_present_1="1",
        cost_present_2="1",
        cost_name_1="Good fee",
        cost_mode_1="fixed",
        cost_fixed_amount_1="10.00",
        cost_name_2="Bad fee",
        cost_mode_2="fixed",
        cost_fixed_amount_2="20.00",
        cost_effective_from_2="2026-05-01",
        cost_effective_to_2="2026-04-01",
    )
    review = _open_review(owner, data)
    assert review.status_code == 200
    panel = review.text[
        review.text.index("data-wizard-review") : review.text.index("data-wizard-advanced")
    ]
    assert "Good fee" in panel
    assert "Bad fee" not in panel
    response = _wizard_post(owner, data | {"step": "4", "go": "next"})
    assert response.status_code == 400
    assert "The end date must be on or after the start date." in response.text
    assert 'value="Bad fee"' in response.text
    panel = response.text[
        response.text.index("data-wizard-review") : response.text.index("data-wizard-advanced")
    ]
    assert "Good fee" in panel
    assert "Bad fee" not in panel
    assert _count_costs(owner) == []
