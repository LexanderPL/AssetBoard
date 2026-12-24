"""Transactions on the month page over HTTP (F2.2 part B): the two tables, entry and edit rows,
delete and undo, autocomplete, closed months, roles, HTMX fragments and plain forms."""

from __future__ import annotations

import re
from datetime import date
from typing import Any
from uuid import UUID, uuid4

import pytest
from babel.messages.pofile import read_po
from sqlalchemy import select, update

from assetboard.clock import FixedClock
from assetboard.db.models.identity import User
from assetboard.db.models.ledger import Category, Transaction
from assetboard.db.models.scheduled import ScheduledItem, ScheduledOccurrence
from assetboard.i18n import gettext
from assetboard.web.ledger import FIELD_ERRORS, KIND_MISMATCH
from tests.conftest import OwnerApp

NOW = "2026-10-14T00:30:00+00:00"
NO_PERMISSION = "You do not have permission to view this page."
MONTH = "/m/2026-10"  # the write endpoints stay under the month path
PAGE = "/transactions/2026-10"  # F2.7: the entry page
PART_A_CODES = {
    "invalid_date",
    "day_not_in_month",
    "date_out_of_range",
    "invalid_amount",
    "amount_not_positive",
    "amount_too_large",
    "too_many_decimals",
    "invalid_description",
    "description_too_long",
    "description_required_for_plan",
    "future_date_recurring",
    "category_required",
    "invalid_category",
    "category_kind_mismatch",
    "category_archived",
    "invalid_direction",
    "invalid_entry_mode",
    "occurrence_owns_entry_date",
}


@pytest.fixture
def ledger(owner: OwnerApp) -> OwnerApp:
    # Today: October 2026. Only past instants: the access gate checks sessions with this clock.
    owner.app.state.clock = FixedClock(NOW)
    # These tests name their own categories; setup's suggested set would clash with them.
    owner.clear_categories()
    return owner


def _category(app: OwnerApp, name: str, kind: str = "expense") -> UUID:
    form = {"name": name, "kind": kind, "treatment": "regular", "color": "#16a34a"}
    response = app.post("/categories", form, token_from="/categories")
    assert response.status_code == 303, response.text
    with app.db() as session:
        return session.scalars(
            select(Category.id).where(Category.name == name, Category.kind == kind)
        ).one()


def _form(category: UUID | str, day: str = "7", amount: str = "12.50", **values: str) -> dict:
    return {
        "direction": "expense",
        "day": day,
        "amount": amount,
        "description": "Groceries",
        "category_id": str(category),
    } | values


def _add(app: OwnerApp, data: dict[str, str], month: str = MONTH) -> Any:
    return app.post(f"{month}/transactions", data, token_from=month)


def _htmx(app: OwnerApp, path: str, data: dict[str, str] | None = None, *, month: str = MONTH):
    headers = {"HX-Request": "true", "X-CSRF-Token": app.token(month)}
    return app.client.post(path, data=data or {}, headers=headers, follow_redirects=False)


def _htmx_get(app: OwnerApp, path: str) -> Any:
    return app.client.get(path, headers={"HX-Request": "true"}, follow_redirects=False)


def _rows(app: OwnerApp) -> list[Transaction]:
    with app.db() as session:
        return list(session.scalars(select(Transaction).order_by(Transaction.created_at)))


def _id(app: OwnerApp, description: str) -> UUID:
    return next(row.id for row in _rows(app) if row.description == description)


def _section(html: str, direction: str) -> str:
    match = re.search(rf'<section id="ledger-{direction}".*?</section>', html, re.DOTALL)
    assert match is not None
    return match.group(0)


def _descriptions(html: str, direction: str) -> list[str]:
    return re.findall(r"data-description>([^<]*)<", _section(html, direction))


def _page(app: OwnerApp, path: str = PAGE) -> str:
    response = app.client.get(path)
    assert response.status_code == 200, response.text
    return response.text


# The page


def test_the_month_page_has_two_tables_with_entry_rows(ledger: OwnerApp) -> None:
    _category(ledger, "Food")
    _category(ledger, "Salary", "income")
    page = _page(ledger)
    for direction in ("expense", "income"):
        section = _section(page, direction)
        assert f'<form id="entry-{direction}"' in section
        for name in ("day", "amount", "description", "category_id"):
            assert re.search(rf'name="{name}" form="entry-{direction}"', section)
        assert f'<label for="entry-{direction}-day" class="sr-only">Day</label>' in section
        assert f'value="{direction}"' in section
        assert f"ledger-{direction}-hint" not in section
        assert "Enter saves, Esc clears the row or cancels an edit." not in section
        # Entries are chronological: the new-entry row follows the rows already there.
        tbody = section.split("<tbody>", 1)[1].split("</tbody>", 1)[0]
        assert re.search(rf'<tr id="entry-{direction}-row".*?</tr>\s*$', tbody, re.DOTALL)
    assert "<h2" in page and ">Expenses</h2>" in page and ">Income</h2>" in page
    assert "plan-hint" not in page
    # F2.7: the entry page has no summary, flow bar or KPI line.
    assert 'id="month-summary"' not in page and "data-summary-kpis" not in page
    assert 'id="ledger-status"' in page and "data-transactions-link aria-current" in page
    expense = _section(page, "expense")
    assert ">Food</option>" in expense and ">Salary</option>" not in expense
    assert ">Salary</option>" in _section(page, "income")


def test_rows_are_ordered_by_date_then_entry_and_amounts_follow_the_locale(
    ledger: OwnerApp,
) -> None:
    food = _category(ledger, "Food")
    for day, description in (("9", "Late"), ("3", "First"), ("9", "Later still")):
        assert _add(ledger, _form(food, day, "1234.5", description=description)).status_code == 303
    page = _page(ledger)
    assert _descriptions(page, "expense") == ["First", "Late", "Later still"]
    assert "€1,234.50" in page
    assert '<time datetime="2026-10-03"><span aria-hidden="true">3</span>' in page
    assert '<span class="sr-only">Oct 3, 2026</span>' in page
    ledger.client.headers["Accept-Language"] = "pl"
    assert "1234,50 €" in _page(ledger).replace(" ", " ").replace("1 234", "1234")


def test_a_category_less_table_links_the_categories_page(ledger: OwnerApp) -> None:
    _category(ledger, "Food")
    page = _page(ledger)
    income = _section(page, "income")
    assert "Add an income category first." in income and 'href="/categories"' in income
    assert "entry-income" not in income
    # The hint stays the first (and only) row of that table.
    assert income.split("<tbody>", 1)[1].lstrip().startswith("<tr data-no-categories>")


# Adding


def test_a_day_number_is_saved_in_the_viewed_month(ledger: OwnerApp) -> None:
    food = _category(ledger, "Food")
    response = _add(ledger, _form(food, "31", "12,5"), "/m/2026-08")
    assert response.headers["location"] == (
        "/transactions/2026-08?notice=transaction_added&entry=expense&day=31#ledger-expense"
    )
    (row,) = _rows(ledger)
    assert (str(row.date), row.amount_minor, row.currency) == ("2026-08-31", 1250, "EUR")
    page = _page(ledger, "/transactions/2026-08?notice=transaction_added")
    assert "Entry added." in page and "data-toast" in page and "data-notice" not in page


def test_a_future_dated_tombstone_has_no_undo_toast(ledger: OwnerApp) -> None:
    food = _category(ledger, "Food")
    row_id = uuid4()
    with ledger.db() as session, session.begin():
        session.add(
            Transaction(
                id=row_id,
                workspace_id=ledger.home_id,
                direction="expense",
                date=date(2026, 12, 24),
                amount_minor=1250,
                currency="EUR",
                category_id=food,
                description="Future",
                description_key="future",
                source="manual",
                deleted_at=ledger.app.state.clock.now(),
            )
        )
    assert "data-deleted-notice" not in _page(ledger, f"{PAGE}?deleted={row_id}")
    undo = _htmx(ledger, f"{MONTH}/transactions/{row_id}/undo")
    assert undo.status_code == 409


def test_explicit_plan_on_past_date_has_only_a_pending_occurrence(ledger: OwnerApp) -> None:
    food = _category(ledger, "Food")
    response = _add(ledger, _form(food, "7", mode="plan"))
    assert response.status_code == 303
    assert "notice=planned" in response.headers["location"]
    assert not _rows(ledger)
    with ledger.db() as session:
        (occurrence,) = session.scalars(select(ScheduledOccurrence)).all()
        assert occurrence.due_date == date(2026, 10, 7)
        assert occurrence.status == "pending"


def test_explicit_future_record_can_be_undone_after_deletion(ledger: OwnerApp) -> None:
    food = _category(ledger, "Food")
    month = "/m/2026-12"
    response = _add(ledger, _form(food, "24", mode="record"), month)
    assert response.status_code == 303
    assert "notice=transaction_added" in response.headers["location"]
    (row,) = _rows(ledger)
    assert row.date == date(2026, 12, 24)
    assert "Future date" in _page(ledger, "/transactions/2026-12")
    with ledger.db() as session:
        assert not session.scalars(select(ScheduledOccurrence)).all()
    deleted = _htmx(ledger, f"{month}/transactions/{row.id}/delete", month=month)
    assert deleted.status_code == 200
    assert "data-toast-undo" in deleted.text
    undone = _htmx(ledger, f"{month}/transactions/{row.id}/undo", month=month)
    assert undone.status_code == 200
    assert "Entry restored." in undone.text


def test_a_future_dated_entry_is_planned_as_a_one_time_item(ledger: OwnerApp) -> None:
    food = _category(ledger, "Food")
    response = _add(ledger, _form(food, "31", "12,5", description="Christmas gifts"), "/m/2026-12")
    assert response.headers["location"] == (
        "/transactions/2026-12?notice=planned&entry=expense&day=31#ledger-expense"
    )
    page = _page(ledger, "/transactions/2026-12?notice=planned")
    assert "Entry planned." in page
    assert "Christmas gifts" in page  # the pending occurrence is listed
    assert _rows(ledger) == []
    with ledger.db() as session:
        item = session.scalars(select(ScheduledItem)).one()
        occurrence = session.scalars(select(ScheduledOccurrence)).one()
    assert (item.name, item.freq, item.auto_post, item.direction) == (
        "Christmas gifts",
        "once",
        False,
        "expense",
    )
    assert (occurrence.due_date, occurrence.status, occurrence.direction) == (
        date(2026, 12, 31),
        "pending",
        "expense",
    )


def test_a_planned_entry_shows_its_day_and_can_be_deleted(ledger: OwnerApp) -> None:
    food = _category(ledger, "Food")
    assert (
        _add(ledger, _form(food, "31", description="Christmas gifts"), "/m/2026-12").status_code
        == 303
    )
    page = _page(ledger, "/transactions/2026-12")
    # The expected row uses the same day-of-month column as a posted entry.
    assert (
        '<time datetime="2026-12-31"><span aria-hidden="true">31</span>'
        '<span class="sr-only">Dec 31, 2026</span></time>' in page
    )
    assert "data-details-close" in page and ">Cancel</button>" in page
    with ledger.db() as session:
        occurrence = session.scalars(select(ScheduledOccurrence)).one()
        occurrence_id = occurrence.id
    assert f'action="/upcoming/{occurrence_id}/delete"' in page

    response = ledger.post(
        f"/upcoming/{occurrence_id}/delete",
        {"return_month": "2026-12"},
        token_from="/transactions/2026-12",
    )
    assert response.status_code == 303
    assert response.headers["location"] == "/transactions/2026-12?notice=planned_deleted"
    page = _page(ledger, "/transactions/2026-12?notice=planned_deleted")
    assert "Planned entry deleted." in page
    with ledger.db() as session:
        assert session.scalars(select(ScheduledItem)).all() == []
        assert session.scalars(select(ScheduledOccurrence)).all() == []


def test_htmx_add_returns_the_section_with_a_new_entry_row_keeping_the_day(
    ledger: OwnerApp,
) -> None:
    food = _category(ledger, "Food")
    response = _htmx(ledger, f"{MONTH}/transactions", _form(food, "2026-10-07"))
    assert response.status_code == 200
    html = response.text
    assert html.lstrip().startswith('<section id="ledger-expense"')
    assert _descriptions(html, "expense") == ["Groceries"]
    entry = re.search(r'<tr id="entry-expense-row".*?</tr>', html, re.DOTALL)
    assert entry is not None
    assert 'value=""' in entry.group(0) and "data-autofocus" in entry.group(0)
    # The day is kept, as a day number of the viewed month; the rest is empty.
    assert re.search(r'id="entry-expense-day"[^>]*value="7"[^>]*data-autofocus', entry.group(0))
    assert re.search(r'id="entry-expense-amount"[^>]*value=""', entry.group(0))
    assert re.search(r'id="entry-expense-description"[^>]*value=""', entry.group(0))
    assert '<option value="" selected>' not in entry.group(0)  # no category chosen
    assert "selected>Food" not in entry.group(0)
    assert '<p id="ledger-status" hx-swap-oob="innerHTML">Entry added.</p>' in html
    # The write also shows a plain toast in the viewport; it is not the strict undo toast.
    assert html.count('hx-swap-oob="beforeend:#toast-container"') == 1
    toast = html.split('hx-swap-oob="beforeend:#toast-container"', 1)[1]
    assert "Entry added." in toast and "data-toast-strict" not in toast
    # F2.7: the Transactions page has no summary, so none comes out of band.
    assert 'id="month-summary"' not in html and 'id="plan-' not in html
    assert "HX-Request" in response.headers["Vary"]


def test_a_full_date_in_another_month_is_saved_there_and_linked(ledger: OwnerApp) -> None:
    food = _category(ledger, "Food")
    response = _add(ledger, _form(food, "07.09.2026"))
    location = f"{PAGE}?saved_in=2026-09&entry=expense&day=07.09.2026#ledger-expense"
    assert response.headers["location"] == location
    page = _page(ledger, f"{PAGE}?saved_in=2026-09")
    assert (
        '<a href="/transactions/2026-09" class="font-medium underline">'
        "Entry saved in September 2026.</a>" in page
    )
    assert _descriptions(page, "expense") == []
    html = _htmx(ledger, f"{MONTH}/transactions", _form(food, "2026-09-08")).text
    assert '<a href="/transactions/2026-09"' in html and "Entry saved in September 2026." in html
    assert [str(r.date) for r in _rows(ledger)] == ["2026-09-07", "2026-09-08"]


def test_a_future_dated_entry_needs_a_description(ledger: OwnerApp) -> None:
    food = _category(ledger, "Food")
    response = _add(ledger, _form(food, "31", "12,5", description=""), "/m/2026-12")
    assert response.status_code == 400
    html = response.text
    assert "Add a description. A planned entry becomes a recurring item" in html
    assert _rows(ledger) == []


def test_a_planned_entry_in_another_month_links_there(ledger: OwnerApp) -> None:
    food = _category(ledger, "Food")
    response = _htmx(ledger, f"{MONTH}/transactions", _form(food, "2027-02-02"))
    html = response.text
    assert '<a href="/transactions/2027-02"' in html and "Entry planned in February 2027." in html
    assert "Entry planned." in html  # the section's status line
    assert _rows(ledger) == []
    page = _page(ledger, f"{PAGE}?saved_in=2027-02&planned=1")
    assert (
        '<a href="/transactions/2027-02" class="font-medium underline">'
        "Entry planned in February 2027.</a>" in page
    )


@pytest.mark.parametrize(
    ("day", "message"),
    [
        ("abc", "Enter a day of the month (1-31) or a date such as 2026-10-07 or 07.10.2026."),
        ("2026/10/07", "Enter a day of the month (1-31)"),
        ("31", "That month has no such day."),
        ("29.02.2027", "That month has no such day."),
        ("01.01.2300", "Enter a date between the years 1900 and 2199."),
    ],
)
def test_day_errors_are_shown_on_the_day_field(ledger: OwnerApp, day: str, message: str) -> None:
    food = _category(ledger, "Food")
    response = _add(ledger, _form(food, day), "/m/2026-11")
    assert response.status_code == 400
    section = _section(response.text, "expense")
    assert message in section
    assert 'aria-describedby="entry-expense-day-error"' in section
    assert 'aria-invalid="true"' in section and f'value="{day}"' in section
    assert "The entry was not saved. Check the marked fields." in section
    assert _rows(ledger) == []


@pytest.mark.parametrize(
    ("amount", "locale", "minor"),
    [
        ("1 234,56", "pl", 123456),
        ("1,234.56", "en", 123456),
        ("12,5", "pl", 1250),
        ("7", "en", 700),
    ],
)
def test_amounts_are_read_in_the_locale_format(
    ledger: OwnerApp, amount: str, locale: str, minor: int
) -> None:
    food = _category(ledger, "Food")
    ledger.client.headers["Accept-Language"] = locale
    assert _add(ledger, _form(food, amount=amount)).status_code == 303
    assert [r.amount_minor for r in _rows(ledger)] == [minor]


@pytest.mark.parametrize(
    ("amount", "message"),
    [
        ("0", "The amount must be greater than zero."),
        ("-5", "The amount must be greater than zero."),
        ("12.345", "Too many decimal places for EUR."),
        ("10000000000000000", "The amount is too large."),
        ("twelve", "Enter a valid amount."),
        ("", "Enter a valid amount."),
    ],
)
def test_amount_errors(ledger: OwnerApp, amount: str, message: str) -> None:
    food = _category(ledger, "Food")
    response = _add(ledger, _form(food, amount=amount))
    assert response.status_code == 400 and message in response.text
    assert 'id="entry-expense-amount-error"' in response.text


def test_every_invalid_field_is_reported_at_once_and_the_first_is_focused(
    ledger: OwnerApp,
) -> None:
    _category(ledger, "Food")
    data = _form("", "x", "0", description="a" * 201)
    response = _htmx(ledger, f"{MONTH}/transactions", data)
    assert response.status_code == 400
    html = response.text
    for name in ("day", "amount", "description", "category"):
        assert f'id="entry-expense-{name}-error"' in html
    assert "Use at most 200 characters." in html and "Choose a category." in html
    assert re.search(r'id="entry-expense-day"[^>]*data-autofocus', html)
    assert html.count("data-autofocus") == 1


def test_description_and_category_errors(ledger: OwnerApp) -> None:
    food = _category(ledger, "Food")
    salary = _category(ledger, "Salary", "income")
    cases = [
        (_form(food, "20", description="bad\u0000text"), "not allowed"),
        (_form(salary, "20"), "Choose an expense category."),
        (
            _form(salary, "20", direction="income") | {"category_id": str(food)},
            "Choose an income category.",
        ),
        (_form("not-a-uuid"), "Choose one of the listed categories."),
        (_form(UUID(int=7)), "Choose one of the listed categories."),
    ]
    for data, message in cases:
        response = _add(ledger, data)
        assert response.status_code == 400 and message in response.text, message
    response = _add(ledger, _form(food, direction="sideways"))
    assert response.status_code == 400 and "Reload the page and try again." in response.text
    assert _rows(ledger) == []


def test_archived_categories_are_offered_only_on_rows_that_have_them(ledger: OwnerApp) -> None:
    old = _category(ledger, "Old")
    _category(ledger, "Food")
    _add(ledger, _form(old, description="Kept"))
    assert ledger.post(f"/categories/{old}/archive", token_from="/categories").status_code == 303
    page = _page(ledger)
    entry = re.search(r'<tr id="entry-expense-row".*?</tr>', page, re.DOTALL)
    assert entry is not None and ">Old" not in entry.group(0)
    row_id = _id(ledger, "Kept")
    edit = _htmx_get(ledger, f"{MONTH}/transactions/{row_id}/edit").text
    assert f'<option value="{old}" selected>Old (archived)</option>' in edit
    response = _add(ledger, _form(old))
    assert response.status_code == 400
    assert "This category is archived. Choose another one." in response.text


def test_every_field_error_code_has_a_polish_message() -> None:
    assert set(FIELD_ERRORS) == PART_A_CODES
    messages = [m for m in FIELD_ERRORS.values() if m] + list(KIND_MISMATCH.values())
    with open("src/assetboard/locales/pl/LC_MESSAGES/messages.po", encoding="utf-8") as po:
        catalog = read_po(po)
    for message in messages:
        entry = catalog.get(message)
        assert entry is not None and entry.string and not entry.fuzzy, message
        assert gettext(message, "pl") != message


def test_messages_follow_the_language(ledger: OwnerApp) -> None:
    food = _category(ledger, "Food")
    ledger.client.headers["Accept-Language"] = "pl"
    response = _add(ledger, _form(food, "31", "0"), "/m/2026-11")
    assert "Ten miesiąc nie ma takiego dnia." in response.text
    assert "Kwota musi być większa od zera." in response.text
    assert ">Wydatki</h2>" in response.text


# Editing


def test_edit_opens_an_edit_row_with_the_stored_values(ledger: OwnerApp) -> None:
    food = _category(ledger, "Food")
    _add(ledger, _form(food, "7", "1234.5"))
    row_id = _id(ledger, "Groceries")
    ledger.client.headers["Accept-Language"] = "pl"
    response = _htmx_get(ledger, f"{MONTH}/transactions/{row_id}/edit")
    html = response.text
    assert response.status_code == 200 and html.lstrip().startswith(f'<tr id="tx-{row_id}"')
    assert "data-edit-row" in html and f'<form id="edit-{row_id}"' in html
    assert 'value="7"' in html and 'value="1234,50"' in html and 'value="Groceries"' in html
    assert f'<option value="{food}" selected>' in html
    assert re.search(rf'id="edit-{row_id}-day"[^>]*data-autofocus', html)
    cancel = _htmx_get(ledger, f"{MONTH}/transactions/{row_id}/row").text
    assert "data-edit-row" not in cancel and re.search(r"data-autofocus data-edit", cancel)


def test_edit_without_javascript_uses_the_page(ledger: OwnerApp) -> None:
    food = _category(ledger, "Food")
    _add(ledger, _form(food))
    row_id = _id(ledger, "Groceries")
    response = ledger.client.get(f"{MONTH}/transactions/{row_id}/edit", follow_redirects=False)
    assert response.headers["location"] == f"{PAGE}?edit={row_id}#tx-{row_id}"
    page = _page(ledger, f"{PAGE}?edit={row_id}")
    assert "data-edit-row" in page and f'href="{PAGE}#tx-{row_id}"' in page
    assert (
        ledger.client.get(f"{MONTH}/transactions/{row_id}/row", follow_redirects=False).headers[
            "location"
        ]
        == PAGE
    )
    assert "data-edit-row" not in _page(ledger, f"{PAGE}?edit=nonsense")


def test_an_update_saves_and_returns_the_section(ledger: OwnerApp) -> None:
    food = _category(ledger, "Food")
    _add(ledger, _form(food))
    row_id = _id(ledger, "Groceries")
    data = {"day": "2", "amount": "3.10", "description": "Bread", "category_id": str(food)}
    response = _htmx(ledger, f"{MONTH}/transactions/{row_id}", data)
    assert response.status_code == 200
    assert _descriptions(response.text, "expense") == ["Bread"]
    assert "Entry saved." in response.text and 'id="month-summary"' not in response.text
    assert re.search(r"data-autofocus data-edit", response.text)
    (row,) = _rows(ledger)
    assert (str(row.date), row.amount_minor) == ("2026-10-02", 310)
    plain = ledger.post(f"{MONTH}/transactions/{row_id}", data | {"day": "3"}, token_from=MONTH)
    assert plain.headers["location"] == f"{PAGE}?notice=transaction_saved#tx-{row_id}"


def test_a_refused_update_rerenders_the_edit_row(ledger: OwnerApp) -> None:
    food = _category(ledger, "Food")
    _add(ledger, _form(food))
    row_id = _id(ledger, "Groceries")
    data = {"day": "40", "amount": "3.10", "description": "Bread", "category_id": str(food)}
    response = _htmx(ledger, f"{MONTH}/transactions/{row_id}", data)
    assert response.status_code == 400
    assert "data-edit-row" in response.text and 'value="40"' in response.text
    assert f'id="edit-{row_id}-day-error"' in response.text
    page = ledger.post(f"{MONTH}/transactions/{row_id}", data, token_from=MONTH)
    assert page.status_code == 400 and "data-edit-row" in page.text and "<html" in page.text


def test_moving_an_entry_to_another_month_links_it(ledger: OwnerApp) -> None:
    food = _category(ledger, "Food")
    _add(ledger, _form(food))
    row_id = _id(ledger, "Groceries")
    data = {"day": "2026-09-30", "amount": "1", "description": "Moved", "category_id": str(food)}
    response = _htmx(ledger, f"{MONTH}/transactions/{row_id}", data)
    assert "Entry saved in September 2026." in response.text
    assert _descriptions(response.text, "expense") == []


# A future date is a plan on every path (issue #164)


def test_editing_to_a_future_date_plans_it_like_the_create_path(ledger: OwnerApp) -> None:
    food = _category(ledger, "Food")
    _add(ledger, _form(food))
    row_id = _id(ledger, "Groceries")
    future = {"day": "31", "amount": "12.50", "description": "Christmas gifts",
              "category_id": str(food)}  # fmt: skip
    response = _htmx(ledger, f"{MONTH}/transactions/{row_id}", future)
    assert response.status_code == 200
    assert "Entry planned." in response.text
    assert _descriptions(response.text, "expense") == []
    assert "Christmas gifts" in response.text  # the pending occurrence is listed
    with ledger.db() as session:
        item = session.scalars(select(ScheduledItem)).one()
        occurrence = session.scalars(select(ScheduledOccurrence)).one()
    assert (item.name, item.freq, occurrence.due_date, occurrence.status) == (
        "Christmas gifts",
        "once",
        date(2026, 10, 31),
        "pending",
    )

    # A plan in another month answers like creation, with the planned variant of the link.
    _add(ledger, _form(food, "8", description="Second"))
    second = _id(ledger, "Second")
    data = {"day": "2026-12-24", "amount": "99.00", "description": "Christmas gifts",
            "category_id": str(food)}  # fmt: skip
    plain = ledger.post(f"{MONTH}/transactions/{second}", data, token_from=MONTH)
    assert plain.status_code == 303
    assert plain.headers["location"] == (f"{PAGE}?saved_in=2026-12&planned=1#ledger-expense")
    page = _page(ledger, f"{PAGE}?saved_in=2026-12&planned=1")
    assert (
        '<a href="/transactions/2026-12" class="font-medium underline">'
        "Entry planned in December 2026.</a>" in page
    )
    assert _descriptions(page, "expense") == []  # neither row is a live transaction
    assert all(row.deleted_at is not None for row in _rows(ledger))
    with ledger.db() as session:
        assert len(session.scalars(select(ScheduledItem)).all()) == 2


def _posted_recurring_payment(app: OwnerApp, category: UUID) -> UUID:
    created = app.post(
        "/recurring",
        {
            "name": "Rent",
            "direction": "expense",
            "category_id": str(category),
            "amount": "100",
            "amount_mode": "estimate",
            "start_date": "2026-10-14",
            "freq": "monthly",
            "interval": "1",
            "month_day": "14",
            "month": "1",
            "weekend_policy": "none",
        },
        token_from="/recurring/new",
    )
    assert created.status_code == 303
    with app.db() as session:
        occurrence_id = session.scalars(
            select(ScheduledOccurrence.id).where(
                ScheduledOccurrence.label == "Rent",
                ScheduledOccurrence.status == "pending",
                ScheduledOccurrence.due_date == date(2026, 10, 14),
            )
        ).one()
    posted = app.post(
        f"/upcoming/{occurrence_id}/post",
        {"day": "2026-10-14", "amount": "100"},
        token_from="/upcoming",
    )
    assert posted.status_code == 303
    with app.db() as session:
        return session.scalars(
            select(Transaction.id).where(Transaction.source == "recurring")
        ).one()


def test_a_posted_recurring_payment_cannot_be_moved_to_a_future_date(
    ledger: OwnerApp,
) -> None:
    food = _category(ledger, "Food")
    transaction_id = _posted_recurring_payment(ledger, food)
    data = {"day": "2026-12-31", "amount": "20", "description": "Changed",
            "category_id": str(food)}  # fmt: skip
    response = ledger.post(f"{MONTH}/transactions/{transaction_id}", data, token_from=MONTH)
    assert response.status_code == 400
    assert "An entry recorded from a recurring item cannot be moved to a future date." in (
        response.text
    )
    assert f'id="edit-{transaction_id}-day-error"' in response.text
    with ledger.db() as session:
        row = session.get(Transaction, transaction_id)
        assert row is not None
        assert (row.date, row.amount_minor, row.description, row.deleted_at) == (
            date(2026, 10, 14),
            10000,
            "Rent",
            None,
        )
        assert len(session.scalars(select(ScheduledItem)).all()) == 1
    # Keeping the date today or in the past still edits the row normally.
    changed = ledger.post(
        f"{MONTH}/transactions/{transaction_id}",
        {
            "day": "2026-10-05",
            "amount": "20",
            "description": "Changed",
            "category_id": str(food),
        },  # fmt: skip
        token_from=MONTH,
    )
    assert changed.status_code == 303
    assert changed.headers["location"] == f"{PAGE}?notice=transaction_saved#tx-{transaction_id}"
    with ledger.db() as session:
        row = session.get(Transaction, transaction_id)
        assert row is not None and (row.date, row.amount_minor, row.description) == (
            date(2026, 10, 5),
            2000,
            "Changed",
        )


@pytest.mark.parametrize(("day", "mode"), [("2026-12-24", "auto"), ("2026-10-07", "plan")])
def test_undo_of_a_converted_entry_is_refused(ledger: OwnerApp, day: str, mode: str) -> None:
    food = _category(ledger, "Food")
    _add(ledger, _form(food, description="Christmas gifts"))
    row_id = _id(ledger, "Christmas gifts")
    converted = ledger.post(
        f"{MONTH}/transactions/{row_id}",
        {
            "day": day,
            "mode": mode,
            "amount": "12.50",
            "description": "Christmas gifts",
            "category_id": str(food),
        },  # fmt: skip
        token_from=MONTH,
    )
    assert converted.status_code == 303
    response = ledger.post(f"{MONTH}/transactions/{row_id}/undo", token_from=MONTH)
    assert response.headers["location"] == f"{PAGE}?error=undo_future_dated"
    page = _page(ledger, f"{PAGE}?error=undo_future_dated")
    assert "This entry became a plan." in page
    htmx = _htmx(ledger, f"{MONTH}/transactions/{row_id}/undo")
    assert htmx.status_code == 409
    assert "Cannot undo this entry" in htmx.text
    with ledger.db() as session:
        row = session.get(Transaction, row_id)
        assert row is not None and row.deleted_at is not None


# Deleting and undo


def test_delete_returns_the_section_and_an_undo_toast(ledger: OwnerApp) -> None:
    food = _category(ledger, "Food")
    _add(ledger, _form(food))
    row_id = _id(ledger, "Groceries")
    response = _htmx(ledger, f"{MONTH}/transactions/{row_id}/delete")
    html = response.text
    assert response.status_code == 200 and _descriptions(html, "expense") == []
    assert 'hx-swap-oob="beforeend:#toast-container"' in html and "data-toast-strict" in html
    # One toast only: the deletion keeps its undo toast, not an extra plain one.
    assert html.count('hx-swap-oob="beforeend:#toast-container"') == 1
    assert f'hx-post="{MONTH}/transactions/{row_id}/undo"' in html
    assert 'hx-target="closest [data-toast]"' in html and "Entry deleted." in html
    assert re.search(r'id="entry-expense-day"[^>]*data-autofocus', html)
    assert 'id="month-summary"' not in html
    undo = _htmx(ledger, f"{MONTH}/transactions/{row_id}/undo")
    assert undo.status_code == 200
    assert '<section id="ledger-expense"' in undo.text and 'hx-swap-oob="outerHTML"' in undo.text
    assert _descriptions(undo.text, "expense") == ["Groceries"]
    assert "Entry restored." in undo.text and 'id="month-summary"' not in undo.text
    assert 'hx-swap-oob="beforeend:#toast-container"' in undo.text
    assert "data-toast-strict" not in undo.text
    assert _rows(ledger)[0].deleted_at is None


def test_undo_after_ten_seconds_is_too_late(ledger: OwnerApp) -> None:
    food = _category(ledger, "Food")
    _add(ledger, _form(food))
    row_id = _id(ledger, "Groceries")
    _htmx(ledger, f"{MONTH}/transactions/{row_id}/delete")
    ledger.app.state.clock = FixedClock("2026-10-14T00:30:11+00:00")
    response = _htmx(ledger, f"{MONTH}/transactions/{row_id}/undo")
    assert response.status_code == 409 and "Too late to undo" in response.text
    assert response.headers["HX-Retarget"] == "#toast-container"
    plain = ledger.post(f"{MONTH}/transactions/{row_id}/undo", token_from=MONTH)
    assert plain.headers["location"] == f"{PAGE}?error=undo_expired"
    assert "Too late to undo: the entry stays deleted." in _page(
        ledger, f"{PAGE}?error=undo_expired"
    )
    assert _rows(ledger)[0].deleted_at is not None


def test_delete_and_undo_work_without_javascript(ledger: OwnerApp) -> None:
    food = _category(ledger, "Food")
    _add(ledger, _form(food))
    row_id = _id(ledger, "Groceries")
    response = ledger.post(f"{MONTH}/transactions/{row_id}/delete", token_from=MONTH)
    assert response.headers["location"] == f"{PAGE}?deleted={row_id}#ledger-expense"
    page = _page(ledger, f"{PAGE}?deleted={row_id}")
    assert "data-deleted-notice" in page and f'action="{MONTH}/transactions/{row_id}/undo"' in page
    response = ledger.post(f"{MONTH}/transactions/{row_id}/undo", token_from=MONTH)
    assert response.headers["location"] == f"{PAGE}?notice=transaction_restored#tx-{row_id}"
    assert _descriptions(_page(ledger), "expense") == ["Groceries"]


def test_a_vanished_entry_reloads_the_page_with_a_message(ledger: OwnerApp) -> None:
    food = _category(ledger, "Food")
    _add(ledger, _form(food))
    row_id = _id(ledger, "Groceries")
    ledger.post(f"{MONTH}/transactions/{row_id}/delete", token_from=MONTH)
    response = _htmx(ledger, f"{MONTH}/transactions/{row_id}/delete")
    assert response.headers["HX-Redirect"] == f"{PAGE}?error=transaction_gone"
    data = {"day": "1", "amount": "1", "description": "", "category_id": str(food)}
    plain = ledger.post(f"{MONTH}/transactions/{row_id}", data, token_from=MONTH)
    assert plain.headers["location"] == f"{PAGE}?error=transaction_gone"
    assert "This entry no longer exists." in _page(ledger, f"{PAGE}?error=transaction_gone")
    assert _htmx_get(ledger, f"{MONTH}/transactions/{row_id}/edit").status_code == 404
    assert _htmx_get(ledger, f"{MONTH}/transactions/{UUID(int=1)}/edit").status_code == 404
    assert _htmx_get(ledger, f"{MONTH}/transactions/nonsense/edit").status_code == 404


# Autocomplete


def test_suggestions_are_options_with_their_category(ledger: OwnerApp) -> None:
    food = _category(ledger, "Food")
    _add(ledger, _form(food, description="Żabka <corner>"))
    _add(ledger, _form(food, description="Żabka <corner>"))
    response = ledger.client.get(
        "/transactions/suggestions",
        params={"direction": "expense", "description": "żA"},
        headers={"HX-Request": "true", "HX-Target": "entry-expense-suggestions"},
    )
    assert response.status_code == 200
    html = response.text
    assert html.count('role="option"') == 1
    assert 'id="entry-expense-suggestions-1"' in html and 'aria-selected="false"' in html
    assert f'data-category-id="{food}"' in html
    assert "Żabka &lt;corner&gt;" in html and "<corner>" not in html
    other = ledger.client.get(
        "/transactions/suggestions", params={"direction": "income", "description": "ż"}
    )
    assert 'role="option"' not in other.text
    empty = ledger.client.get(
        "/transactions/suggestions", params={"direction": "expense", "description": ""}
    )
    assert 'role="option"' not in empty.text
    bad = ledger.client.get("/transactions/suggestions", params={"direction": "x"})
    assert bad.status_code == 400
    odd = ledger.client.get(
        "/transactions/suggestions",
        params={"direction": "expense", "description": "Ż"},
        headers={"HX-Target": '"><script>'},
    )
    assert 'id="suggestions-1"' in odd.text


def test_the_description_field_is_a_combobox(ledger: OwnerApp) -> None:
    _category(ledger, "Food")
    entry = _section(_page(ledger), "expense")
    assert 'role="combobox" aria-autocomplete="list" aria-expanded="false"' in entry
    assert 'aria-controls="entry-expense-suggestions"' in entry
    assert 'hx-get="/transactions/suggestions?direction=expense"' in entry
    assert '<ul id="entry-expense-suggestions" role="listbox"' in entry


# Closed months and roles


def test_a_closed_month_is_read_only(ledger: OwnerApp) -> None:
    food = _category(ledger, "Food")
    _add(ledger, _form(food))
    _add(ledger, _form(food, description="Gone"))
    row_id, gone = _id(ledger, "Groceries"), _id(ledger, "Gone")
    assert ledger.post(f"{MONTH}/transactions/{gone}/delete", token_from=MONTH).status_code == 303
    assert ledger.post(f"{MONTH}/close", token_from=MONTH).status_code == 303
    page = _page(ledger)
    assert _descriptions(page, "expense") == ["Groceries"]
    for marker in ("entry-expense", "data-edit", "data-delete", ">Actions<"):
        assert marker not in page
    assert "data-edit-row" not in _page(ledger, f"{PAGE}?edit={row_id}")
    response = _add(ledger, _form(food))
    assert response.headers["location"] == f"{PAGE}?error=month_closed"
    htmx = _htmx(ledger, f"{MONTH}/transactions", _form(food))
    assert htmx.status_code == 409 and htmx.headers["HX-Redirect"] == f"{PAGE}?error=month_closed"
    data = {"day": "1", "amount": "1", "description": "", "category_id": str(food)}
    for path, form in (
        (f"{MONTH}/transactions/{row_id}", data),
        (f"{MONTH}/transactions/{row_id}/delete", {}),
        (f"{MONTH}/transactions/{gone}/undo", {}),
    ):
        assert _htmx(ledger, path, form).headers["HX-Redirect"] == f"{PAGE}?error=month_closed"
    assert "This month is closed. Its entries and planned values cannot change" in _page(
        ledger, f"{PAGE}?error=month_closed"
    )
    assert [r.deleted_at is None for r in _rows(ledger)] == [True, False]


def test_a_full_date_in_another_closed_month_is_a_day_error(ledger: OwnerApp) -> None:
    food = _category(ledger, "Food")
    assert ledger.post("/m/2026-09/close", token_from="/m/2026-09").status_code == 303
    response = _htmx(ledger, f"{MONTH}/transactions", _form(food, "2026-09-30"))
    assert response.status_code == 409
    assert "September 2026 is closed. Choose a date in an open month." in response.text
    assert 'value="2026-09-30"' in response.text and "HX-Redirect" not in response.headers
    _add(ledger, _form(food))
    row_id = _id(ledger, "Groceries")
    data = {"day": "01.09.2026", "amount": "1", "description": "", "category_id": str(food)}
    response = ledger.post(f"{MONTH}/transactions/{row_id}", data, token_from=MONTH)
    assert response.status_code == 409 and "September 2026 is closed." in response.text
    assert "data-edit-row" in response.text


def test_viewers_see_the_tables_without_controls_and_cannot_write(ledger: OwnerApp) -> None:
    food = _category(ledger, "Food")
    _add(ledger, _form(food))
    row_id = _id(ledger, "Groceries")
    ledger.set_admin_role("viewer")
    page = _page(ledger)
    assert _descriptions(page, "expense") == ["Groceries"]
    for marker in (
        "entry-expense",
        "data-edit",
        "data-delete",
        "Enter saves",
        "ledger-expense-hint",
    ):
        assert marker not in page
    assert "data-edit-row" not in _page(ledger, f"{PAGE}?edit={row_id}")
    row = _htmx_get(ledger, f"{MONTH}/transactions/{row_id}/edit").text
    assert "data-edit-row" not in row and "data-edit" not in row
    for path, form in (
        (f"{MONTH}/transactions", _form(food)),
        (f"{MONTH}/transactions/{row_id}", _form(food)),
        (f"{MONTH}/transactions/{row_id}/delete", {}),
        (f"{MONTH}/transactions/{row_id}/undo", {}),
    ):
        response = ledger.post(path, form, token_from=MONTH)
        assert response.status_code == 403 and NO_PERMISSION in response.text
    assert len(_rows(ledger)) == 1


def test_editors_can_write(ledger: OwnerApp) -> None:
    food = _category(ledger, "Food")
    ledger.set_admin_role("editor")
    assert "entry-expense" in _page(ledger)
    assert _add(ledger, _form(food)).status_code == 303


def test_writes_need_the_csrf_token(ledger: OwnerApp) -> None:
    food = _category(ledger, "Food")
    response = ledger.client.post(f"{MONTH}/transactions", data=_form(food), follow_redirects=False)
    assert response.status_code == 403 and _rows(ledger) == []


def test_another_workspaces_entry_is_not_found(ledger: OwnerApp) -> None:
    food = _category(ledger, "Food")
    _add(ledger, _form(food))
    row_id = _id(ledger, "Groceries")
    other = ledger.add_workspace("Other")
    ledger.join(ledger.admin_id, other, "owner")
    token = ledger.token("/")
    switch = {"workspace_id": str(other), "csrf_token": token}
    assert ledger.client.post("/workspace/switch", data=switch).status_code == 200
    assert _htmx_get(ledger, f"{MONTH}/transactions/{row_id}/edit").status_code == 404
    response = ledger.post(f"{MONTH}/transactions/{row_id}/delete", token_from=MONTH)
    assert response.headers["location"] == f"{PAGE}?error=transaction_gone"
    assert _rows(ledger)[0].deleted_at is None


def test_the_page_has_no_inline_scripts_or_styles(ledger: OwnerApp) -> None:
    food = _category(ledger, "Food")
    _add(ledger, _form(food))
    row_id = _id(ledger, "Groceries")
    for html in (
        _page(ledger, f"{PAGE}?edit={row_id}"),
        _htmx(ledger, f"{MONTH}/transactions/{row_id}/delete").text,
    ):
        assert not re.search(r"<script(?![^>]*\bsrc=)", html)
        assert " style=" not in html and "<style" not in html
        assert not re.search(r"\s(x-|@|:)[a-z]", html)


def test_each_table_keeps_its_own_day_and_another_months_day_stays_as_typed(
    ledger: OwnerApp,
) -> None:
    food = _category(ledger, "Food")
    salary = _category(ledger, "Salary", "income")
    html = _htmx(ledger, f"{MONTH}/transactions", _form(food, "2026-09-03")).text
    assert re.search(r'id="entry-expense-day"[^>]*value="2026-09-03"', html)
    income = _form(salary, "25", direction="income")
    html = _htmx(ledger, f"{MONTH}/transactions", income).text
    assert re.search(r'id="entry-income-day"[^>]*value="25"', html)
    assert 'id="entry-expense-day"' not in html  # only the income table is returned


def test_the_kept_day_prefills_the_page_without_javascript(ledger: OwnerApp) -> None:
    _category(ledger, "Food")
    _category(ledger, "Salary", "income")
    page = _page(ledger, f"{PAGE}?notice=transaction_added&entry=income&day=12")
    assert re.search(r'id="entry-income-day"[^>]*value="12"', page)
    assert re.search(r'id="entry-expense-day"[^>]*value=""', page)
    for query in ("entry=income&day=%3Cb%3E", "entry=income&day=123", "entry=x&day=12"):
        page = _page(ledger, f"{PAGE}?{query}")
        assert re.search(r'id="entry-income-day"[^>]*value=""', page), query
        assert "<b>" not in page


def test_the_undo_countdown_is_the_time_the_server_still_allows(
    ledger: OwnerApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    from datetime import timedelta

    from assetboard.services import transactions as service
    from assetboard.web import transaction_routes

    food = _category(ledger, "Food")
    _add(ledger, _form(food))
    row_id = _id(ledger, "Groceries")
    real_delete = service.delete_transaction

    def slow_delete(*args: object) -> service.DeletedTransaction:
        deleted = real_delete(*args)  # type: ignore[arg-type]
        return service.DeletedTransaction(
            deleted.id,
            deleted.month,
            deleted.undo_until - timedelta(seconds=3, milliseconds=500),
            can_undo=True,
        )

    monkeypatch.setattr(transaction_routes, "delete_transaction", slow_delete)
    html = _htmx(ledger, f"{MONTH}/transactions/{row_id}/delete").text
    assert 'data-toast-strict data-toast-seconds="7"' in html
    assert "data-toast-countdown>7</span>" in html


def test_undo_is_offered_without_javascript_only_for_a_pending_deletion(ledger: OwnerApp) -> None:
    food = _category(ledger, "Food")
    _add(ledger, _form(food))
    _add(ledger, _form(food, "2026-09-05", description="September"))
    row_id, september = _id(ledger, "Groceries"), _id(ledger, "September")
    assert "data-deleted-notice" not in _page(ledger, f"{PAGE}?deleted={row_id}")  # live row
    ledger.post(f"{MONTH}/transactions/{row_id}/delete", token_from=MONTH)
    ledger.post(f"/m/2026-09/transactions/{september}/delete", token_from="/m/2026-09")
    assert "data-deleted-notice" in _page(ledger, f"{PAGE}?deleted={row_id}")
    assert "data-deleted-notice" not in _page(ledger, f"{PAGE}?deleted={september}")  # other month
    assert "data-deleted-notice" not in _page(ledger, f"{PAGE}?deleted={UUID(int=3)}")
    ledger.app.state.clock = FixedClock("2026-10-14T00:30:11+00:00")
    assert "data-deleted-notice" not in _page(ledger, f"{PAGE}?deleted={row_id}")  # too late


def test_after_a_delete_without_an_entry_row_the_heading_takes_the_focus(
    ledger: OwnerApp,
) -> None:
    food = _category(ledger, "Food")
    _add(ledger, _form(food))
    row_id = _id(ledger, "Groceries")
    assert ledger.post(f"/categories/{food}/archive", token_from="/categories").status_code == 303
    html = _htmx(ledger, f"{MONTH}/transactions/{row_id}/delete").text
    assert "Add an expense category first." in html
    assert (
        'id="ledger-expense-heading" class="text-base font-semibold" tabindex="-1" data-autofocus'
        in html
    )


def test_the_description_limit_comes_from_the_domain(ledger: OwnerApp) -> None:
    from assetboard.domain.transactions import MAX_DESCRIPTION_LENGTH

    _category(ledger, "Food")
    assert f'maxlength="{MAX_DESCRIPTION_LENGTH}"' in _section(_page(ledger), "expense")


# Amount shading: larger rows are tinted (user setting, on by default)


def _shades(html: str, direction: str) -> dict[str, int]:
    """Description -> tint step (0 without one) of the stored rows in ``direction``'s table."""
    rows = re.findall(
        r'<tr id="tx-[^"]*" data-transaction="[^"]*"(?: class="[^"]*")?( data-shade="(\d)")?>'
        r".*?data-description>"
        r"([^<]*)<",
        _section(html, direction),
        re.DOTALL,
    )
    return {description: int(step or 0) for _, step, description in rows}


def _set_highlight(app: OwnerApp, value: bool) -> None:
    with app.db() as session:
        session.execute(update(User).values(highlight_large_amounts=value))
        session.commit()


def _shading_month(app: OwnerApp) -> tuple[UUID, UUID]:
    food, rent = _category(app, "Food"), _category(app, "Rent")
    salary = _category(app, "Salary", "income")
    for category, amount, description in (
        (rent, "4000", "Rent"),
        (food, "2500", "Big shop"),
        (food, "1000", "Half"),
        (food, "800", "Small"),
        (food, "500", "Coffee"),
    ):
        _add(app, _form(category, amount=amount, description=description))
    for amount, description in (
        ("10000", "Pay"),
        ("2500", "Bonus"),
        ("100", "Interest"),
        ("100", "Gift"),
        ("100", "Refund"),
    ):
        _add(app, _form(salary, amount=amount, description=description, direction="income"))
    return food, rent


@pytest.mark.parametrize(
    ("amounts", "expected"),
    [
        (("100",), {"Row 1": 0}),
        (("100", "120"), {"Row 1": 0, "Row 2": 0}),
        (("100", "105", "110"), {"Row 1": 0, "Row 2": 0, "Row 3": 0}),
        (("100", "100", "1000"), {"Row 1": 0, "Row 2": 0, "Row 3": 4}),
    ],
)
def test_the_median_gate_controls_the_ledger(
    ledger: OwnerApp, amounts: tuple[str, ...], expected: dict[str, int]
) -> None:
    food = _category(ledger, "Food")
    for number, amount in enumerate(amounts, 1):
        _add(ledger, _form(food, amount=amount, description=f"Row {number}"))
    assert _shades(_page(ledger), "expense") == expected


def test_only_entries_at_twice_the_month_median_are_tinted(ledger: OwnerApp) -> None:
    _shading_month(ledger)
    page = _page(ledger)
    # Expenses: median 1000, gate 2000; Big shop (62.5% of the largest) and Rent stand out.
    assert _shades(page, "expense") == {
        "Rent": 4,
        "Big shop": 2,
        "Half": 0,
        "Small": 0,
        "Coffee": 0,
    }
    # Income: median 100, gate 200; Bonus is exactly 25% of the largest, Pay is the maximum.
    assert _shades(page, "income") == {
        "Pay": 4,
        "Bonus": 1,
        "Interest": 0,
        "Gift": 0,
        "Refund": 0,
    }
    expense, income = _section(page, "expense"), _section(page, "income")
    # Step 4 is the Month page's above-plan tint; the tint is on the row, actions cell included.
    assert 'class="bg-danger-tint" data-shade="4"' in expense and "bg-success" not in expense
    assert 'class="bg-danger-shade-2" data-shade="2"' in expense
    assert 'class="bg-success-tint" data-shade="4"' in income
    assert 'class="bg-success-shade-1" data-shade="1"' in income and "bg-danger-t" not in income


def test_turning_the_setting_off_removes_every_tint(ledger: OwnerApp) -> None:
    _shading_month(ledger)
    _set_highlight(ledger, False)
    page = _page(ledger)
    assert "data-shade" not in page
    assert not re.search(r"bg-(danger|success)-(shade-\d|tint)", page)
    _set_highlight(ledger, True)
    assert "data-shade" in _page(ledger)


def test_a_filtered_view_compares_with_the_whole_months_group(ledger: OwnerApp) -> None:
    food, _rent = _shading_month(ledger)
    page = _page(ledger, f"{PAGE}?category={food}")
    # Rent is hidden, but the gate and the maximum still come from the whole month.
    assert _shades(page, "expense") == {
        "Big shop": 2,
        "Half": 0,
        "Small": 0,
        "Coffee": 0,
    }


def test_htmx_writes_recompute_the_tints(ledger: OwnerApp) -> None:
    food, rent = _shading_month(ledger)
    rent_id = _id(ledger, "Rent")
    data = {"day": "7", "amount": "5000", "description": "Rent", "category_id": str(rent)}
    edited = _htmx(ledger, f"{MONTH}/transactions/{rent_id}", data)
    assert _shades(edited.text, "expense") == {
        "Rent": 4,
        "Big shop": 2,
        "Half": 0,
        "Small": 0,
        "Coffee": 0,
    }
    deleted = _htmx(ledger, f"{MONTH}/transactions/{rent_id}/delete")
    assert _shades(deleted.text, "expense") == {
        "Big shop": 4,
        "Half": 0,
        "Small": 0,
        "Coffee": 0,
    }
    undone = _htmx(ledger, f"{MONTH}/transactions/{rent_id}/undo")
    assert _shades(undone.text, "expense")["Rent"] == 4
    added = _htmx(ledger, f"{MONTH}/transactions", _form(food, amount="8000", description="Car"))
    assert _shades(added.text, "expense")["Car"] == 4
    assert _shades(added.text, "expense")["Rent"] == 2
    assert _shades(added.text, "expense")["Big shop"] == 0
    row = _htmx_get(ledger, f"{MONTH}/transactions/{rent_id}/row")
    assert 'class="bg-danger-shade-2" data-shade="2"' in row.text
