from __future__ import annotations

import re
from datetime import date
from typing import Any
from uuid import UUID

from sqlalchemy import select

from assetboard.clock import FixedClock
from assetboard.db.models.identity import Workspace
from assetboard.db.models.ledger import MonthState, Transaction
from assetboard.db.models.scheduled import ScheduledItem, ScheduledOccurrence


def create_recurring(owner, **changes):
    page = owner.client.get("/recurring/new")
    import re

    category = re.search(r'<option value="([a-f0-9-]{36})"', page.text)
    assert category
    return owner.post(
        "/recurring",
        {
            "name": "Rent",
            "direction": "expense",
            "category_id": category.group(1),
            "amount": "100",
            "amount_mode": "estimate",
            "start_date": "2026-01-01",
            "freq": "monthly",
            "interval": "1",
            "month_day": "1",
            "month": "1",
            "weekend_policy": "none",
            **changes,
        },
    )


def fixed_clock(owner, at: str = "2026-03-01T12:00:00+00:00"):
    clock = FixedClock(at)
    owner.app.state.clock = clock
    owner.app.state.session_factory.configure(info={"clock": clock})


def test_upcoming_post_undo_and_filtering(owner):
    fixed_clock(owner)
    assert create_recurring(owner, include_past="1").status_code == 303
    with owner.db() as session:
        occurrence = session.scalars(select(ScheduledOccurrence)).first()
        assert occurrence is not None
        occurrence_id = occurrence.id

    response = owner.client.get("/upcoming")
    assert response.status_code == 200
    assert "Rent" in response.text and "Overdue" in response.text
    assert "Mark paid or received" in response.text
    assert owner.client.get("/upcoming?direction=income").status_code == 200
    assert owner.client.get("/upcoming?direction=bogus").status_code == 400

    posted = owner.post(
        f"/upcoming/{occurrence_id}/post",
        {"day": "2026-03-01", "amount": "123.45"},
        token_from="/upcoming",
    )
    assert posted.status_code == 303 and f"posted={occurrence_id}" in posted.headers["location"]
    inbox = owner.client.get(posted.headers["location"])
    assert "data-post-undo" in inbox.text
    assert "Undo" in inbox.text
    undone = owner.post(
        f"/upcoming/{occurrence_id}/undo",
        {"anchor": "week-2026-03-02"},
        token_from="/upcoming",
    )
    assert undone.status_code == 303 and "at=week-2026-03-02" in undone.headers["location"]

    with owner.db() as session:
        transaction = session.scalars(select(Transaction)).one()
        occurrence = session.get(ScheduledOccurrence, occurrence_id)
        assert occurrence is not None
        assert transaction.deleted_at is not None
        assert occurrence.status == "pending" and occurrence.transaction_id is None


def test_a_future_payment_date_is_refused(owner):
    fixed_clock(owner)
    assert create_recurring(owner, include_past="1").status_code == 303
    with owner.db() as session:
        occurrence = session.scalars(
            select(ScheduledOccurrence).where(ScheduledOccurrence.status == "pending")
        ).first()
        assert occurrence is not None
        occurrence_id = occurrence.id

    response = owner.post(
        f"/upcoming/{occurrence_id}/post",
        {"day": "2026-03-02", "amount": "100"},
        token_from="/upcoming",
    )

    assert response.status_code == 303
    assert "error=future_date" in response.headers["location"]
    page = owner.client.get(response.headers["location"])
    assert "A payment cannot be recorded in the future" in page.text
    with owner.db() as session:
        stored = session.get(ScheduledOccurrence, occurrence_id)
        assert stored is not None and stored.status == "pending"
        assert session.scalars(select(Transaction)).all() == []


def test_skip_keeps_the_week_in_view(owner):
    fixed_clock(owner)
    assert create_recurring(owner, include_past="1").status_code == 303
    with owner.db() as session:
        occurrence = session.scalars(select(ScheduledOccurrence)).first()
        assert occurrence is not None
        occurrence_id = occurrence.id
    page = owner.client.get("/upcoming").text
    assert 'name="anchor" value="week-2026-02-23"' in page
    skipped = owner.post(
        f"/upcoming/{occurrence_id}/skip",
        {"anchor": "week-2026-02-23"},
        token_from="/upcoming",
    )
    assert skipped.status_code == 303
    assert skipped.headers["location"].endswith("#week-2026-02-23")


def test_mark_paid_dialog_is_a_modal_and_starts_at_today(owner):
    fixed_clock(owner)  # 2026-03-01
    assert create_recurring(owner, start_date="2026-03-21", month_day="21").status_code == 303
    with owner.db() as session:
        occurrence = session.scalars(
            select(ScheduledOccurrence).where(ScheduledOccurrence.due_date == date(2026, 3, 21))
        ).one()
        occurrence_id = occurrence.id

    page = owner.client.get("/upcoming").text
    # The filters are a disclosure, collapsed by default; the summary is the no-JS opener.
    assert '<details class="panel" data-filter-disclosure>' in page
    assert '<details class="panel" data-filter-disclosure open>' not in page
    card = re.search(rf'<article [^>]*data-occurrence="{occurrence_id}".*?</article>', page, re.S)
    assert card is not None
    # One primary action and the overflow menu; the other actions are menu items. F9.9 adds a
    # phone-only one-tap form with the same prefilled date and amount (and a direct Skip).
    assert card.group(0).count('class="btn-primary btn-sm h-8 max-sm:hidden"') == 1
    assert f'data-dialog-open="paid-{occurrence_id}-dialog"' in card.group(0)
    assert "data-phone-post" in card.group(0) and "data-phone-skip" in card.group(0)
    assert "data-row-menu" in card.group(0)
    assert 'class="row-menu-item"' in card.group(0)
    assert "Reschedule" in card.group(0) and "Edit amount" in card.group(0)
    opening = re.search(rf'<dialog id="paid-{occurrence_id}-dialog"[^>]*>', page)
    assert opening is not None and " open" not in opening.group(0)

    # ?form=paid-<id> renders the dialog open for the no-JavaScript path. The due date is in the
    # future, so the date defaults to today: a future posting date is refused.
    opened = owner.client.get(f"/upcoming?form=paid-{occurrence_id}").text
    opening = re.search(rf'<dialog id="paid-{occurrence_id}-dialog"[^>]*>', opened)
    assert opening is not None and " open" in opening.group(0)
    assert re.search(
        rf'<input id="post-day-{occurrence_id}" name="day" type="date" value="2026-03-01"', opened
    )
    assert f'action="/upcoming/{occurrence_id}/post"' in opened

    # The fallback link keeps the active filters.
    filtered = owner.client.get("/upcoming?direction=expense").text
    assert f"direction=expense&amp;form=paid-{occurrence_id}" in filtered
    assert "1 filter" in filtered


def test_mark_paid_dialog_keeps_an_overdue_due_date(owner):
    fixed_clock(owner, "2026-03-15T12:00:00+00:00")
    occurrence_id = _one_time_on_upcoming(owner, "2026-03-10")
    page = owner.client.get(f"/upcoming?form=paid-{occurrence_id}").text
    assert re.search(
        rf'<input id="post-day-{occurrence_id}" name="day" type="date" value="2026-03-10"', page
    )


def test_skipping_from_upcoming_shows_a_notice_and_undo(owner):
    fixed_clock(owner)
    assert create_recurring(owner, include_past="1").status_code == 303
    with owner.db() as session:
        occurrence_id = session.scalars(select(ScheduledOccurrence.id)).first()

    skipped = owner.post(f"/upcoming/{occurrence_id}/skip", token_from="/upcoming")
    assert skipped.status_code == 303
    assert skipped.headers["location"] == f"/upcoming?notice=skipped&skipped={occurrence_id}"
    page = owner.client.get(skipped.headers["location"])
    assert "Skipped. It no longer counts as pending." in page.text
    assert "data-upcoming-notice" in page.text and "data-skip-undo" in page.text
    assert f'action="/upcoming/{occurrence_id}/unskip"' in page.text

    undone = owner.post(
        f"/upcoming/{occurrence_id}/unskip",
        {"anchor": "week-2026-03-02"},
        token_from="/upcoming",
    )
    assert undone.status_code == 303
    assert undone.headers["location"] == (
        "/upcoming?notice=skip_undone&at=week-2026-03-02#week-2026-03-02"
    )
    page = owner.client.get(undone.headers["location"])
    assert "Skip undone. It is pending again." in page.text
    with owner.db() as session:
        stored = session.get(ScheduledOccurrence, occurrence_id)
        assert stored is not None and stored.status == "pending"


def test_occurrence_actions_preserve_rule_and_closed_month_blocks_post(owner):
    fixed_clock(owner)
    assert create_recurring(owner).status_code == 303
    with owner.db() as session:
        occurrence = session.scalars(select(ScheduledOccurrence)).first()
        assert occurrence is not None
        occurrence_id = occurrence.id
        workspace_id = session.scalar(select(ScheduledOccurrence.workspace_id).limit(1))
        assert workspace_id is not None
    rescheduled = owner.post(
        f"/upcoming/{occurrence_id}/reschedule",
        {"day": "2026-03-05"},
        token_from="/upcoming",
    )
    assert rescheduled.status_code == 303
    edited = owner.post(
        f"/upcoming/{occurrence_id}/amount",
        {"amount": "250"},
        token_from="/upcoming",
    )
    assert edited.status_code == 303
    with owner.db() as session:
        occurrence = session.get(ScheduledOccurrence, occurrence_id)
        assert occurrence is not None
        assert occurrence.nominal_date == date(2026, 3, 1)
        assert occurrence.due_date == date(2026, 3, 5)
        assert occurrence.expected_minor == 25000 and occurrence.amount_overridden

    assert owner.post(f"/upcoming/{occurrence_id}/skip", token_from="/upcoming").status_code == 303
    with owner.db() as session:
        occurrence = session.get(ScheduledOccurrence, occurrence_id)
        assert occurrence is not None and occurrence.status == "skipped"

    assert create_recurring(owner, name="Closed rent").status_code == 303
    with owner.db() as session:
        occurrence = session.scalars(
            select(ScheduledOccurrence).where(
                ScheduledOccurrence.label == "Closed rent",
                ScheduledOccurrence.due_date == date(2026, 3, 1),
                ScheduledOccurrence.status == "pending",
            )
        ).first()
        assert occurrence is not None
        other_id = occurrence.id

    with owner.db() as session, session.begin():
        session.add(
            MonthState(
                workspace_id=workspace_id,
                month=date(2026, 3, 1),
                closed_at=FixedClock("2026-03-01T12:00:00+00:00").now(),
            )
        )
    fixed_clock(owner, "2026-04-01T12:00:00+00:00")
    blocked = owner.post(
        f"/upcoming/{other_id}/post",
        {"day": "2026-03-01", "amount": "100"},
        token_from="/upcoming",
    )
    assert blocked.status_code == 303 and "month_closed" in blocked.headers["location"]
    assert "month is closed" in owner.client.get(blocked.headers["location"]).text

    still_blocked = owner.post(
        f"/upcoming/{other_id}/post",
        {"day": "2026-04-01", "amount": "100"},
        token_from="/upcoming",
    )
    assert "month_closed" in still_blocked.headers["location"]

    # COR-02: moving an occurrence out of a closed month is itself refused.
    moved = owner.post(
        f"/upcoming/{other_id}/reschedule",
        {"day": "2026-04-01"},
        token_from="/upcoming",
    )
    assert moved.status_code == 303 and "month_closed" in moved.headers["location"]
    with owner.db() as session, session.begin():
        state = session.scalars(
            select(MonthState).where(
                MonthState.workspace_id == workspace_id,
                MonthState.month == date(2026, 3, 1),
            )
        ).one()
        state.closed_at = None
    assert (
        owner.post(
            f"/upcoming/{other_id}/reschedule",
            {"day": "2026-04-01"},
            token_from="/upcoming",
        ).status_code
        == 303
    )
    posted = owner.post(
        f"/upcoming/{other_id}/post",
        {"day": "2026-04-01", "amount": "100"},
        token_from="/upcoming",
    )
    assert posted.status_code == 303 and f"posted={other_id}" in posted.headers["location"]


def test_ledger_unskip_explains_a_paused_item(owner):
    fixed_clock(owner)
    assert create_recurring(owner, include_past="1").status_code == 303
    with owner.db() as session:
        occurrence = session.scalars(select(ScheduledOccurrence)).first()
        assert occurrence is not None
        occurrence_id = occurrence.id
        item = session.get(ScheduledItem, occurrence.scheduled_item_id)
        assert item is not None
        item_id = item.id
    assert owner.post(f"/upcoming/{occurrence_id}/skip", token_from="/upcoming").status_code == 303
    with owner.db() as session, session.begin():
        item = session.get(ScheduledItem, item_id)
        assert item is not None
        item.paused_at = FixedClock("2026-03-01T12:00:00+00:00").now()
    response = owner.post(
        f"/upcoming/{occurrence_id}/unskip",
        {"return_month": "2026-03"},
        token_from="/upcoming",
    )
    assert response.status_code == 303 and "error=paused_item" in response.headers["location"]
    page = owner.client.get(response.headers["location"])
    assert "paused" in page.text


def test_deleting_a_posted_transaction_in_the_ledger_returns_it_to_the_inbox(owner):
    fixed_clock(owner)
    assert create_recurring(owner).status_code == 303
    with owner.db() as session:
        occurrence = session.scalars(select(ScheduledOccurrence)).first()
        assert occurrence is not None
        occurrence_id = occurrence.id
    form = {"day": "2026-03-01", "amount": "100"}
    owner.post(f"/upcoming/{occurrence_id}/post", form, token_from="/upcoming")
    with owner.db() as session:
        transaction_id = session.scalars(select(Transaction.id)).one()

    response = owner.post(
        f"/m/2026-03/transactions/{transaction_id}/delete", token_from="/m/2026-03"
    )
    assert response.status_code == 303

    with owner.db() as session:
        occurrence = session.get(ScheduledOccurrence, occurrence_id)
        assert occurrence is not None
        assert occurrence.status == "pending" and occurrence.transaction_id is None
    assert "Mark paid or received" in owner.client.get("/upcoming").text
    reposted = owner.post(f"/upcoming/{occurrence_id}/post", form, token_from="/upcoming")
    assert reposted.status_code == 303
    with owner.db() as session:
        live = session.scalars(select(Transaction).where(Transaction.deleted_at.is_(None))).all()
        assert len(live) == 1


def test_upcoming_and_recurring_pages_have_no_links_to_other_sections(owner):
    upcoming = owner.client.get("/upcoming").text
    main = upcoming.split("<main", 1)[1]
    assert "<h1" in main and "Upcoming payments" in main
    assert "<title>Upcoming payments" in upcoming
    assert 'href="/recurring"' not in main
    assert main.count('href="/notifications"') == 1
    assert 'href="/notifications" data-notifications-link' in main
    assert "data-notifications-shortcut" not in upcoming
    recurring = owner.client.get("/recurring").text.split("<main", 1)[1]
    assert 'href="/upcoming"' not in recurring


def test_upcoming_page_shows_a_monthly_item_due_in_twenty_days(owner):
    fixed_clock(owner)  # 2026-03-01
    assert create_recurring(owner, start_date="2026-03-21", month_day="21").status_code == 303
    page = owner.client.get("/upcoming").text
    assert 'datetime="2026-03-21"' in page
    assert "the next 30 days" in page
    # The week heading sits outside the panel; the occurrences form one list inside it.
    week_start = page.index('<section class="mb-8" aria-labelledby="week-')
    heading = page.index('class="mb-3 text-base font-semibold"', week_start)
    panel = page.index('class="panel divide-y divide-line"', week_start)
    assert week_start < heading < panel
    # Home uses the same window (it was a hard-coded week).
    home = owner.client.get("/dashboard/widgets/upcoming", headers={"HX-Request": "true"}).text
    assert re.search(r'<li [^>]*data-occurrence="[0-9a-f-]+"', home)
    assert 'datetime="2026-03-21"' in home


def _save_window(owner, days: str):
    form = {"name": "Home", "base_currency": "EUR", "timezone": "UTC", "locale": "en"}
    return owner.post(
        "/workspace/settings", form | {"upcoming_days": days}, token_from="/workspace/settings"
    )


def test_workspace_upcoming_window_applies_to_upcoming_and_home(owner):
    fixed_clock(owner)  # 2026-03-01
    assert create_recurring(owner, start_date="2026-03-21", month_day="21").status_code == 303
    settings = owner.client.get("/workspace/settings").text
    assert 'name="upcoming_days"' in settings and 'placeholder="30"' in settings
    assert "How far ahead Upcoming payments and the Home page look." in settings

    assert _save_window(owner, "10").status_code == 303
    with owner.db() as session:
        assert session.scalars(select(Workspace.upcoming_days)).one() == 10
    assert 'value="10"' in owner.client.get("/workspace/settings").text
    page = owner.client.get("/upcoming").text
    assert "the next 10 days" in page and 'datetime="2026-03-21"' not in page
    home = owner.client.get("/dashboard/widgets/upcoming", headers={"HX-Request": "true"}).text
    assert 'datetime="2026-03-21"' not in home
    assert "Nothing is overdue or due in the next 10 days." in home

    # 1-365, a whole number; empty goes back to the instance setting.
    for bad in ("0", "366", "abc", "7.5", "1000"):
        refused = _save_window(owner, bad)
        assert refused.status_code == 400, bad
        assert "Enter a number of days from 1 to 365" in refused.text
    assert _save_window(owner, "").status_code == 303
    with owner.db() as session:
        assert session.scalars(select(Workspace.upcoming_days)).one() is None
    assert "the next 30 days" in owner.client.get("/upcoming").text


def test_instance_upcoming_days_applies_without_a_workspace_value(owner):
    fixed_clock(owner)
    owner.app.state.settings = owner.app.state.settings.model_copy(update={"upcoming_days": 12})
    assert "the next 12 days" in owner.client.get("/upcoming").text
    assert 'placeholder="12"' in owner.client.get("/workspace/settings").text


def _categories(owner, kind: str) -> list[str]:
    from assetboard.db.models.ledger import Category

    with owner.db() as session:
        return [
            str(category_id)
            for category_id in session.scalars(
                select(Category.id).where(
                    Category.kind == kind,
                    Category.archived_at.is_(None),
                    Category.treatment != "transfer",
                )
            )
        ]


def test_add_edit_and_delete_a_one_time_payment_on_upcoming(owner):
    fixed_clock(owner)
    page = owner.client.get("/upcoming").text
    assert "data-add-one-time" in page
    assert 'data-dialog-open="one-time-dialog"' in page and ">Add one-time payment</a>" in page
    dialog = re.search(r'<dialog id="one-time-dialog".*?</dialog>', page, re.S)
    assert dialog is not None and "data-one-time-form" in dialog.group(0)
    opening = re.search(r'<dialog id="one-time-dialog"[^>]*>', page)
    assert opening is not None and " open" not in opening.group(0)
    opened = re.search(
        r'<dialog id="one-time-dialog"[^>]*>', owner.client.get("/upcoming?form=one-time").text
    )
    assert opened is not None and " open" in opened.group(0)
    assert "data-details-close" not in dialog.group(0)
    assert "data-dialog-close" in dialog.group(0)

    expense, income = _categories(owner, "expense")[0], _categories(owner, "income")[0]
    created = owner.post(
        "/upcoming/one-time",
        {
            "name": "Car insurance",
            "amount": "1,234.50",
            "direction": "expense",
            "category_id": expense,
            "day": "2026-03-20",
        },
        token_from="/upcoming",
    )
    assert created.status_code == 303
    assert created.headers["location"] == "/upcoming?added=2026-03-20"
    with owner.db() as session:
        occurrence = session.scalars(select(ScheduledOccurrence)).one()
        assert (occurrence.label, occurrence.expected_minor, occurrence.due_date) == (
            "Car insurance",
            123450,
            date(2026, 3, 20),
        )
        occurrence_id = occurrence.id
    page = owner.client.get(created.headers["location"]).text
    assert "One-time payment added for" in page
    assert "data-toast" in page and "data-upcoming-notice" not in page
    card = re.search(rf'<article [^>]*data-occurrence="{occurrence_id}".*?</article>', page, re.S)
    assert card is not None
    # A one-time row: Mark paid in the row, Edit and Delete in the overflow menu; no Skip,
    # Reschedule or "Edit rule".
    assert "Mark paid or received" in card.group(0)
    assert "data-row-menu" in card.group(0)
    assert f'data-dialog-open="paid-{occurrence_id}-dialog"' in card.group(0)
    assert f'data-dialog-open="edit-{occurrence_id}-dialog"' in card.group(0)
    assert "data-delete" in card.group(0)
    assert 'data-confirm-tone="danger"' in card.group(0)
    assert ">Skip<" not in card.group(0) and "Edit rule" not in card.group(0)
    assert 'value="Car insurance"' in card.group(0)
    # The Recurring page does not list it.
    assert "Car insurance" not in owner.client.get("/recurring").text

    edited = owner.post(
        f"/upcoming/{occurrence_id}/one-time",
        {
            "name": "Car insurance 2026",
            "amount": "1300",
            "direction": "expense",
            "category_id": expense,
            "day": "2026-03-25",
        },
        token_from="/upcoming",
    )
    assert edited.headers["location"] == "/upcoming?notice=one_time_saved"
    edited_page = owner.client.get(edited.headers["location"]).text
    assert "One-time payment saved." in edited_page
    assert "data-toast" in edited_page and "data-upcoming-notice" not in edited_page
    with owner.db() as session:
        stored = session.get(ScheduledOccurrence, occurrence_id)
        assert stored is not None
        assert (stored.label, stored.expected_minor, stored.due_date) == (
            "Car insurance 2026",
            130000,
            date(2026, 3, 25),
        )

    # Errors re-render the form with the values and a message.
    mismatch = owner.post(
        f"/upcoming/{occurrence_id}/one-time",
        {
            "name": "Car insurance 2026",
            "amount": "1300",
            "direction": "income",
            "category_id": expense,
            "day": "2026-03-25",
        },
        token_from="/upcoming",
    )
    assert mismatch.status_code == 400
    assert "Choose an expense category for an expense" in mismatch.text
    reopened = re.search(rf'<dialog id="edit-{occurrence_id}-dialog"[^>]*>', mismatch.text)
    assert reopened is not None and " open" in reopened.group(0)
    missing = owner.post(
        "/upcoming/one-time",
        {"name": "", "amount": "5", "direction": "income", "category_id": income, "day": ""},
        token_from="/upcoming",
    )
    assert missing.status_code == 400
    reopened = re.search(r'<dialog id="one-time-dialog"[^>]*>', missing.text)
    assert reopened is not None and " open" in reopened.group(0)
    assert "Enter a description." in missing.text

    deleted = owner.post(f"/upcoming/{occurrence_id}/delete", token_from="/upcoming")
    assert deleted.headers["location"] == "/upcoming?notice=planned_deleted"
    with owner.db() as session:
        assert session.scalars(select(ScheduledOccurrence)).first() is None


def test_a_far_one_time_payment_says_when_it_shows_and_viewers_cannot_add(owner):
    fixed_clock(owner)
    created = owner.post(
        "/upcoming/one-time",
        {
            "name": "Holiday",
            "amount": "800",
            "direction": "expense",
            "category_id": _categories(owner, "expense")[0],
            "day": "2026-12-01",
        },
        token_from="/upcoming",
    )
    page = owner.client.get(created.headers["location"]).text
    assert "It shows here when it is due within the next" in page
    owner.set_admin_role("viewer")
    page = owner.client.get("/upcoming").text
    assert "data-add-one-time" not in page
    refused = owner.post(
        "/upcoming/one-time",
        {"name": "X", "amount": "1", "direction": "expense", "day": "2026-04-01"},
        token_from="/upcoming",
    )
    assert refused.status_code == 403


def _one_time_on_upcoming(owner, day: str) -> UUID:
    expense = _categories(owner, "expense")[0]
    created = owner.post(
        "/upcoming/one-time",
        {
            "name": "Car insurance",
            "amount": "450",
            "direction": "expense",
            "category_id": expense,
            "day": day,
        },
        token_from="/upcoming",
    )
    assert created.status_code == 303
    with owner.db() as session:
        return session.scalars(
            select(ScheduledOccurrence.id).where(ScheduledOccurrence.label == "Car insurance")
        ).one()


def _edit_one_time(owner, occurrence_id: UUID, day: str, mode: str = "auto") -> Any:
    return owner.post(
        f"/upcoming/{occurrence_id}/one-time",
        {
            "name": "Car insurance",
            "amount": "450",
            "direction": "expense",
            "category_id": _categories(owner, "expense")[0],
            "day": day,
            "mode": mode,
        },
        token_from="/upcoming",
    )


def test_editing_a_future_one_time_to_today_posts_it_and_leads_to_transactions(owner):
    fixed_clock(owner)
    occurrence_id = _one_time_on_upcoming(owner, "2026-03-20")
    response = _edit_one_time(owner, occurrence_id, "2026-03-01")
    assert response.status_code == 303
    assert response.headers["location"] == "/transactions/2026-03?saved_in=2026-03"
    page = owner.client.get(response.headers["location"]).text
    assert "Car insurance" in page
    with owner.db() as session:
        assert session.scalars(select(ScheduledOccurrence)).all() == []
        assert session.scalars(select(ScheduledItem)).all() == []
        [transaction] = session.scalars(select(Transaction)).all()
        assert (transaction.date, transaction.amount_minor, transaction.source) == (
            date(2026, 3, 1),
            45000,
            "manual",
        )


def test_editing_a_future_one_time_to_a_past_month_links_the_transaction(owner):
    fixed_clock(owner)
    occurrence_id = _one_time_on_upcoming(owner, "2026-03-20")
    response = _edit_one_time(owner, occurrence_id, "2026-02-10")
    assert response.status_code == 303
    assert response.headers["location"] == "/transactions/2026-03?saved_in=2026-02"
    page = owner.client.get(response.headers["location"]).text
    assert "Entry saved in February 2026." in page
    assert '<a href="/transactions/2026-02"' in page
    with owner.db() as session:
        [transaction] = session.scalars(select(Transaction)).all()
        assert transaction.date == date(2026, 2, 10)


def test_editing_an_overdue_one_time_stays_on_upcoming(owner):
    fixed_clock(owner)
    occurrence_id = _one_time_on_upcoming(owner, "2026-02-10")
    response = _edit_one_time(owner, occurrence_id, "2026-03-01")
    assert response.status_code == 303
    assert response.headers["location"] == "/upcoming?notice=one_time_saved"
    with owner.db() as session:
        [occurrence] = session.scalars(select(ScheduledOccurrence)).all()
        assert occurrence.id == occurrence_id
        assert (occurrence.due_date, occurrence.status) == (date(2026, 3, 1), "pending")
        assert session.scalars(select(Transaction)).all() == []


def test_explicit_plan_keeps_a_future_one_time_pending_when_moved_to_today(owner):
    fixed_clock(owner)
    occurrence_id = _one_time_on_upcoming(owner, "2026-03-20")
    response = _edit_one_time(owner, occurrence_id, "2026-03-01", mode="plan")
    assert response.headers["location"] == "/upcoming?notice=one_time_saved"
    with owner.db() as session:
        [occurrence] = session.scalars(select(ScheduledOccurrence)).all()
        assert (occurrence.id, occurrence.due_date, occurrence.status) == (
            occurrence_id,
            date(2026, 3, 1),
            "pending",
        )
        assert not session.scalars(select(Transaction)).all()


def test_explicit_record_posts_a_one_time_entry_with_a_future_date(owner):
    fixed_clock(owner)
    occurrence_id = _one_time_on_upcoming(owner, "2026-03-20")
    response = _edit_one_time(owner, occurrence_id, "2026-03-22", mode="record")
    assert response.headers["location"] == "/transactions/2026-03?saved_in=2026-03"
    with owner.db() as session:
        assert not session.scalars(select(ScheduledOccurrence)).all()
        assert not session.scalars(select(ScheduledItem)).all()
        [row] = session.scalars(select(Transaction)).all()
        assert (row.date, row.source) == (date(2026, 3, 22), "manual")
