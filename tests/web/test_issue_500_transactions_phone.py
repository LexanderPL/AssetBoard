"""Issue #500: the Transactions phone header and stacked ledger rows over HTTP."""

from __future__ import annotations

import re
from datetime import date
from uuid import UUID

import pytest
from sqlalchemy import delete, select

from assetboard.branding import APP_NAME
from assetboard.clock import FixedClock
from assetboard.db.models.ledger import Category, Transaction
from assetboard.db.models.scheduled import ScheduledOccurrence
from assetboard.i18n.dates import format_day
from tests.conftest import OwnerApp

MONTH = "2026-10"
PAGE = f"/transactions/{MONTH}"
NOW = "2026-10-14T00:30:00+00:00"


@pytest.fixture
def ledger(owner: OwnerApp) -> OwnerApp:
    owner.app.state.clock = FixedClock(NOW)
    return owner


def _page(app: OwnerApp, path: str = PAGE) -> str:
    response = app.client.get(path)
    assert response.status_code == 200, response.text
    return response.text


def _section(html: str, direction: str) -> str:
    match = re.search(rf'<section id="ledger-{direction}".*?</section>', html, re.DOTALL)
    assert match is not None
    return match.group(0)


def _category_id(app: OwnerApp, name: str = "Food", kind: str = "expense") -> UUID:
    with app.db() as session:
        found = session.scalars(
            select(Category.id).where(Category.name == name, Category.kind == kind)
        ).first()
    if found is not None:
        return found
    form = {
        "name": name,
        "kind": kind,
        "treatment": "regular",
        "color": "#16a34a",
    }
    assert app.post("/categories", form, token_from="/categories").status_code == 303
    with app.db() as session:
        return session.scalars(
            select(Category.id).where(Category.name == name, Category.kind == kind)
        ).one()


def _add(
    app: OwnerApp,
    category: UUID | str,
    *,
    month: str = MONTH,
    day: str = "7",
    amount: str = "12.50",
    description: str = "Groceries",
    direction: str = "expense",
) -> None:
    response = app.post(
        f"/m/{month}/transactions",
        {
            "direction": direction,
            "day": day,
            "amount": amount,
            "description": description,
            "category_id": str(category),
        },
        token_from=f"/m/{month}",
    )
    assert response.status_code == 303, response.text


def test_the_transactions_heading_is_the_destination_and_the_month_is_the_subtitle(
    ledger: OwnerApp,
) -> None:
    page = _page(ledger)
    headings = re.findall(r"<h1[^>]*>(.*?)</h1>", page, re.DOTALL)
    assert [re.sub(r"<[^>]+>", "", heading).strip() for heading in headings] == ["Transactions"]
    assert "data-month-subtitle>October 2026</p>" in page
    assert "data-month-picker-toggle>" in page and 'aria-label="Choose a month"' in page
    assert re.search(r'data-add-entry="expense" class="[^"]*\bdraft-action-primary\b', page)
    assert re.search(r'data-add-entry="income" class="[^"]*\bdraft-action-secondary\b', page)
    assert "Add transaction" in page
    assert f"<title>Transactions: October 2026 · {APP_NAME}</title>" in page

    ledger.client.headers["Accept-Language"] = "pl"
    polish = _page(ledger)
    headings = re.findall(r"<h1[^>]*>(.*?)</h1>", polish, re.DOTALL)
    assert [re.sub(r"<[^>]+>", "", heading).strip() for heading in headings] == ["Transakcje"]
    assert "data-month-subtitle>Październik 2026</p>" in polish
    assert f"<title>Transakcje: Październik 2026 · {APP_NAME}</title>" in polish


def test_the_compact_phone_account_control_keeps_the_profile_name_in_the_header(
    ledger: OwnerApp,
) -> None:
    page = _page(ledger)
    start = page.index("data-user-menu>")
    summary = page[page.index("<summary", start) : page.index("</summary>", start)]
    assert "max-sm:min-h-11 max-sm:min-w-11" in summary
    assert 'max-sm:sr-only" data-user-name>Admin</span>' in summary
    assert 'max-sm:hidden" aria-hidden="true">▾</span>' in summary
    # Desktop sizing and the visible profile name stay in place.
    assert "max-w-[7rem] truncate sm:max-w-[12rem]" in summary
    assert "py-1 pl-1 pr-3" in summary
    assert "data-user-menu-panel" in page


def test_phone_stack_markup_is_opt_in_and_keeps_table_cells(
    ledger: OwnerApp,
) -> None:
    food = _category_id(ledger)
    _add(ledger, food)
    with ledger.db() as session:
        row_id = session.scalars(select(Transaction.id)).one()
    page = _page(ledger)
    section = _section(page, "expense")
    assert "<table" in section and "sheet ledger-table" in section
    assert "min-w-0 sm:min-w-[40rem]" in section
    assert "data-phone-stack" in section
    assert 'class="mb-1 text-xs text-muted hidden sm:block md:hidden"' in section
    assert "data-table-scroll-hint" in section
    assert "max-sm:overflow-visible md:overflow-visible" in section
    assert "<thead>" in section and "<tbody>" in section
    row = re.search(rf'<tr id="tx-{row_id}".*?</tr>', section, re.DOTALL)
    assert row is not None
    assert re.findall(r'data-ledger-cell="([a-z]+)"', row.group(0)) == [
        "date",
        "amount",
        "description",
        "category",
        "actions",
    ]
    full_date = format_day(date(2026, 10, 7), "en")
    assert f"data-phone-date>{full_date}</span>" in row.group(0)
    assert 'data-edit data-keep-visible="#tx-' in row.group(0)
    assert "data-delete" in row.group(0)
    assert (
        f'<time datetime="2026-10-07"><span aria-hidden="true">7</span>'
        f'<span class="sr-only">{full_date}</span></time>'
    ) in row.group(0)

    edit = _page(ledger, f"{PAGE}?edit={row_id}")
    edit_row = _section(edit, "expense")
    assert f'data-keep-visible="#tx-{row_id}"' in edit_row
    assert "data-edit-cancel data-keep-visible" in edit_row
    assert edit_row.count('data-ledger-cell="') >= 5

    # Other wide tables keep their existing horizontal scroll without the phone stack.
    for path in ("/history", "/reports"):
        other = _page(ledger, path)
        assert "data-phone-stack" not in other
        assert "hidden sm:block md:hidden" not in other


def test_pending_skipped_and_archived_rows_keep_their_cells_and_actions(
    ledger: OwnerApp,
) -> None:
    food = _category_id(ledger)
    _add(ledger, food, description="Archived row")
    assert ledger.post(f"/categories/{food}/archive", token_from="/categories").status_code == 303
    planned = _category_id(ledger, "Planned Food", "expense")
    # A one-time future plan (skipped below) and a repeating plan that stays pending.
    _add(ledger, planned, month="2026-11", day="20", description="Planned once")
    recurring = ledger.post(
        "/recurring",
        {
            "name": "Planned Repeat",
            "direction": "expense",
            "category_id": str(planned),
            "amount": "50",
            "amount_mode": "fixed",
            "start_date": "2026-11-21",
            "freq": "monthly",
            "interval": "1",
            "month_day": "21",
            "month": "11",
            "weekend_policy": "none",
        },
        token_from="/recurring/new",
    )
    assert recurring.status_code == 303, recurring.text
    with ledger.db() as session:
        occurrences = list(
            session.scalars(
                select(ScheduledOccurrence)
                .where(
                    ScheduledOccurrence.due_date >= date(2026, 11, 1),
                    ScheduledOccurrence.due_date <= date(2026, 11, 30),
                )
                .order_by(ScheduledOccurrence.due_date)
            )
        )
    assert len(occurrences) == 2
    skipped_id = occurrences[0].id
    assert (
        ledger.post(
            f"/upcoming/{skipped_id}/skip",
            {"return_month": "2026-11"},
            token_from="/transactions/2026-11",
        ).status_code
        == 303
    )
    october = _section(_page(ledger), "expense")
    assert "data-archived-label>archived</span>" in october
    november = _page(ledger, "/transactions/2026-11")
    section = _section(november, "expense")
    pending = re.search(
        r'<tr class="bg-primary-soft/40" data-pending-occurrence=.*?</tr>', section, re.DOTALL
    )
    assert pending is not None
    assert pending.group(0).count('data-ledger-cell="') == 5
    assert "data-pending-actions" in pending.group(0) and "data-skip" in pending.group(0)
    skipped = re.search(
        r'<tr class="text-muted" data-skipped-occurrence=.*?</tr>', section, re.DOTALL
    )
    assert skipped is not None
    assert skipped.group(0).count('data-ledger-cell="') == 5
    assert "data-skipped-actions" in skipped.group(0) and "data-unskip" in skipped.group(0)


def test_no_category_and_viewer_empty_rows_stay_table_rows(ledger: OwnerApp) -> None:
    _add(ledger, _category_id(ledger))
    with ledger.db() as session, session.begin():
        session.execute(delete(Category).where(Category.kind == "income"))
    page = _page(ledger)
    income = _section(page, "income")
    assert "<tr data-no-categories>" in income
    assert 'colspan="5"' in income

    ledger.set_admin_role("viewer")
    viewer = _page(ledger, "/transactions/2026-12")
    for direction in ("expense", "income"):
        section = _section(viewer, direction)
        assert "data-phone-stack" in section
        assert "<tr data-ledger-empty>" in section
        assert "data-entry-row" not in section and "data-edit" not in section
