"""Issue #500 in Chromium: the compact Transactions phone header and the square stacked
spreadsheet rows below sm. Covers 360 × 800 and 390 × 844 in English and Polish, light and dark,
plus the 1440 × 900 desktop regression, edit focus/scroll retention, viewer/closed/empty rows,
pending/skipped actions, a no-JavaScript flow and a clean CSP."""

from __future__ import annotations

import os
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, Literal

import pytest
from playwright.sync_api import (
    Browser,
    BrowserContext,
    FloatRect,
    Page,
    expect,
    sync_playwright,
)
from sqlalchemy import delete, select, update

from assetboard.app import create_app
from assetboard.clock import FixedClock
from assetboard.config import Settings
from assetboard.db.models.identity import Membership, User, Workspace
from assetboard.db.models.ledger import Category, MonthState, Transaction
from assetboard.db.models.scheduled import ScheduledItem, ScheduledOccurrence
from assetboard.i18n.dates import format_day
from assetboard.services.auth import run_initial_setup
from tests.conftest import live_server

pytestmark = pytest.mark.skipif(
    os.environ.get("ASSETBOARD_RUN_BROWSER_TESTS") != "1",
    reason="Set ASSETBOARD_RUN_BROWSER_TESTS=1 to run the Chromium tests",
)

PASSWORD = "Correct Horse Battery!"
NOW = "2026-11-20T12:00:00+00:00"
MONTH = "2026-11"
PATH = f"/transactions/{MONTH}"
LONG_CATEGORY = "Długotrwała kategoria testowa z bardzo długim słowem BezPrzerwDlaTelefonu"
LONG_DESCRIPTION = (
    "Synthetic long localized description that wraps over several lines without clipping "
    "or truncation — zażółć gęślą jaźń — averyveryverylongunbrokenmarkerforwrapcheck"
)
PENDING_LABEL = "Pending repeating payment with a long synthetic label for wrapping"
SKIPPED_LABEL = "Skipped repeating payment with a long synthetic label for wrapping"
EXPECTED = {
    "en": {
        "h1": "Transactions",
        "subtitle": "November 2026",
        "month": "November 2026",
        "actions": ["Add transaction", "Add income"],
        "archived": "archived",
        "auto": "Automatically posted",
        "investment": "from investment income",
        "confirm": "Confirm",
        "skip": "Skip",
        "undo": "Undo",
    },
    "pl": {
        "h1": "Transakcje",
        "subtitle": "Listopad 2026",
        "month": "Listopad 2026",
        "actions": ["Dodaj transakcję", "Dodaj przychód"],
        "archived": "zarchiwizowana",
        "auto": "Automatycznie zaksięgowano",
        "investment": "z przychodu inwestycyjnego",
        "confirm": "Potwierdź",
        "skip": "Pomiń",
        "undo": "Cofnij",
    },
}
VIOLATION_RECORDER = """
window.__cspViolations = [];
document.addEventListener("securitypolicyviolation", (event) => {
  window.__cspViolations.push(event.violatedDirective + " " + (event.blockedURI || "inline"));
});
"""


Theme = Literal["light", "dark"]
THEMES: tuple[Theme, ...] = ("light", "dark")


def _app(tmp_path: Path) -> tuple[Any, FixedClock]:
    app = create_app(
        Settings(
            _env_file=None,
            data_dir=tmp_path,
            database_url=f"sqlite:///{tmp_path / 'browser.db'}",
            secret_key="test-key-5d364b22dfd4d0ff6f63873",
            upcoming_days=90,
        )
    )
    clock = FixedClock(NOW)
    app.state.clock = clock
    app.state.session_factory.configure(info={"clock": clock})
    return app, clock


def _setup(app: Any, clock: FixedClock) -> None:
    run_initial_setup(
        app.state.session_factory,
        email="admin@example.com",
        display_name="Browser Admin",
        password=PASSWORD,
        workspace_name="Browser Home",
        settings=app.state.settings,
        clock=clock,
        workspace_locale="en",
    )


def _seed(app: Any, *, with_income: bool = True) -> None:
    with app.state.session_factory() as session, session.begin():
        workspace = session.scalars(select(Workspace)).one()
        long_category = Category(
            workspace_id=workspace.id,
            name=LONG_CATEGORY,
            name_key=LONG_CATEGORY.casefold(),
            kind="expense",
            treatment="regular",
            color="#16a34a",
            sort_order=0,
            archived_at=datetime(2026, 11, 1, 12, tzinfo=UTC),
        )
        active = Category(
            workspace_id=workspace.id,
            name="Everyday expenses",
            name_key="everyday expenses",
            kind="expense",
            treatment="regular",
            color="#0f766e",
            sort_order=1,
        )
        session.add_all([long_category, active])
        income = None
        if with_income:
            income = Category(
                workspace_id=workspace.id,
                name="Phone income",
                name_key="phone income",
                kind="income",
                treatment="regular",
                color="#0277bd",
                sort_order=0,
            )
            session.add(income)
        session.flush()

        def add_transaction(
            direction: str,
            day: int,
            amount_minor: int,
            category_id,
            description: str,
            source: str = "manual",
        ) -> None:
            session.add(
                Transaction(
                    workspace_id=workspace.id,
                    direction=direction,
                    date=date(2026, 11, day),
                    amount_minor=amount_minor,
                    currency="EUR",
                    category_id=category_id,
                    description=description,
                    description_key=description.casefold(),
                    source=source,
                    created_by_user_id=None,
                )
            )

        # Four expenses: the 2000.00 outlier is tinted (median 37.50, gate 75.00).
        add_transaction("expense", 2, 1250, long_category.id, LONG_DESCRIPTION, "recurring_auto")
        add_transaction("expense", 3, 2500, active.id, "Second row", "investment")
        add_transaction("expense", 4, 5000, active.id, "Similar row")
        add_transaction("expense", 5, 200000, active.id, "Big outlier")
        if income is not None:
            add_transaction("income", 6, 100000, income.id, "Phone income row")

        item = ScheduledItem(
            workspace_id=workspace.id,
            name="Planned repeating",
            direction="expense",
            category_id=active.id,
            amount_mode="fixed",
            amount_minor=5000,
            currency="EUR",
            start_date=date(2026, 11, 20),
            freq="monthly",
            interval=1,
            weekdays=[],
            month_day="20",
            month=11,
            weekend_policy="none",
            notes="",
            auto_post=False,
            is_tax=False,
        )
        session.add(item)
        session.flush()
        session.add(
            ScheduledOccurrence(
                workspace_id=workspace.id,
                scheduled_item_id=item.id,
                direction="expense",
                category_id=active.id,
                nominal_date=date(2026, 11, 20),
                due_date=date(2026, 11, 20),
                expected_minor=5000,
                currency="EUR",
                amount_state="estimated",
                status="pending",
                generated_by="rule",
                label=PENDING_LABEL,
            )
        )
        session.add(
            ScheduledOccurrence(
                workspace_id=workspace.id,
                scheduled_item_id=item.id,
                direction="expense",
                category_id=active.id,
                nominal_date=date(2026, 11, 21),
                due_date=date(2026, 11, 21),
                expected_minor=3000,
                currency="EUR",
                amount_state="confirmed",
                status="skipped",
                generated_by="rule",
                label=SKIPPED_LABEL,
            )
        )


def _sign_in(
    browser: Browser,
    base: str,
    *,
    width: int,
    height: int,
    locale: str,
    theme: Theme,
    java_script: bool = True,
) -> tuple[BrowserContext, Page, list[str]]:
    context = browser.new_context(
        viewport={"width": width, "height": height},
        color_scheme=theme,
        locale="pl-PL" if locale == "pl" else "en-US",
        java_script_enabled=java_script,
    )
    if java_script:
        context.add_init_script(VIOLATION_RECORDER)
    page = context.new_page()
    console_errors: list[str] = []
    page.on(
        "console",
        lambda message: console_errors.append(message.text) if message.type == "error" else None,
    )
    page.goto(f"{base}/login", wait_until="networkidle")
    page.locator("input[name='email']").fill("admin@example.com")
    page.locator("input[name='password']").fill(PASSWORD)
    page.locator("form button[type='submit']").click()
    page.wait_for_url(f"{base}/")
    return context, page, console_errors


def _box(locator: Any) -> FloatRect:
    box = locator.bounding_box()
    assert box is not None
    return box


def _no_page_overflow(page: Page, label: str) -> None:
    sizes = page.evaluate(
        """() => ({
          document: document.documentElement.scrollWidth,
          body: document.body.scrollWidth,
          viewport: window.innerWidth,
        })"""
    )
    assert sizes["document"] <= sizes["viewport"] + 1, (label, sizes)
    assert sizes["body"] <= sizes["viewport"] + 1, (label, sizes)


def _inside(box: FloatRect, width: int, height: int, label: str) -> None:
    assert box["x"] >= -0.5, (label, box)
    assert box["y"] >= -0.5, (label, box)
    assert box["x"] + box["width"] <= width + 0.5, (label, box)
    assert box["y"] + box["height"] <= height + 0.5, (label, box)


def _no_clipping(locator, label: str, viewport_width: int) -> None:
    values = locator.evaluate_all(
        """els => els.map(el => {
          const style = getComputedStyle(el);
          const rect = el.getBoundingClientRect();
          return {
            text: (el.textContent || '').trim().slice(0, 80),
            left: rect.left,
            right: rect.right,
            scrollWidth: el.scrollWidth,
            clientWidth: el.clientWidth,
            scrollHeight: el.scrollHeight,
            clientHeight: el.clientHeight,
            overflowX: style.overflowX,
            textOverflow: style.textOverflow,
            whiteSpace: style.whiteSpace,
          };
        })"""
    )
    assert values, label
    for value in values:
        assert value["left"] >= -1 and value["right"] <= viewport_width + 1, (label, value)
        assert value["scrollWidth"] <= value["clientWidth"] + 1, (label, value)
        assert value["scrollHeight"] <= value["clientHeight"] + 1, (label, value)
        assert value["overflowX"] != "hidden", (label, value)


def _token_color(page: Page, token: str) -> str:
    return page.evaluate(
        """token => {
          const raw = getComputedStyle(document.documentElement)
            .getPropertyValue(`--color-${token}`)
            .trim()
            .split(/\\s+/)
            .map(Number);
          return `rgb(${raw[0]}, ${raw[1]}, ${raw[2]})`;
        }""",
        token,
    )


def _phone_matrix(tmp_path: Path) -> None:
    app, clock = _app(tmp_path)
    with live_server(app, log_level="error", access_log=False) as base, sync_playwright() as pw:
        _setup(app, clock)
        _seed(app)
        browser = pw.chromium.launch()
        try:
            for locale in ("en", "pl"):
                expected = EXPECTED[locale]
                for theme in THEMES:
                    for width, height in ((360, 800), (390, 844)):
                        label = f"{locale}/{theme}/{width}x{height}"
                        context, page, console_errors = _sign_in(
                            browser,
                            base,
                            width=width,
                            height=height,
                            locale=locale,
                            theme=theme,
                        )
                        try:
                            page.goto(f"{base}{PATH}", wait_until="networkidle")
                            _no_page_overflow(page, label)
                            assert page.locator("html").evaluate(
                                "el => el.classList.contains('dark')"
                            ) == (theme == "dark"), label

                            # Destination h1 + localized month subtitle, both one line.
                            h1 = page.locator("h1")
                            expect(h1).to_have_text(expected["h1"])
                            h1_box = h1.bounding_box()
                            assert h1_box is not None
                            h1_line = h1.evaluate(
                                "el => parseFloat(getComputedStyle(el).lineHeight)"
                            )
                            assert h1_box["height"] <= h1_line * 1.4, (label, h1_box, h1_line)
                            assert h1_box["x"] >= 0 and h1_box["x"] + h1_box["width"] <= width
                            subtitle = page.locator("[data-month-subtitle]")
                            expect(subtitle).to_have_text(expected["subtitle"])
                            subtitle_box = subtitle.bounding_box()
                            assert subtitle_box is not None
                            subtitle_line = subtitle.evaluate(
                                "el => parseFloat(getComputedStyle(el).lineHeight)"
                            )
                            assert subtitle_box["height"] <= subtitle_line * 1.4, (
                                label,
                                subtitle_box,
                                subtitle_line,
                            )

                            # Compact account control keeps its accessible name and menu.
                            summary = page.locator("[data-user-menu] summary")
                            expect(summary).to_be_visible()
                            summary_box = summary.bounding_box()
                            assert summary_box is not None
                            _inside(summary_box, width, height, f"{label} summary")
                            assert summary_box["width"] >= 43.5 and summary_box["height"] >= 43.5
                            assert "Browser Admin" in summary.aria_snapshot()
                            summary.click()
                            panel = page.locator("[data-user-menu-panel]")
                            expect(panel).to_be_visible()
                            panel_box = panel.bounding_box()
                            assert panel_box is not None
                            assert panel_box["x"] >= 0
                            assert panel_box["x"] + panel_box["width"] <= width + 0.5
                            page.keyboard.press("Escape")
                            expect(panel).to_be_hidden()
                            expect(summary).to_be_focused()

                            # First-viewport 44px actions without overflow.
                            actions = page.locator("[data-header-actions] > a")
                            expect(actions).to_have_count(2)
                            assert [
                                actions.nth(i).inner_text().strip() for i in range(2)
                            ] == expected["actions"]
                            for index in range(2):
                                action = actions.nth(index)
                                expect(action).to_be_visible()
                                action_box = action.bounding_box()
                                assert action_box is not None
                                _inside(action_box, width, height, f"{label} action {index}")
                                assert action_box["height"] >= 43.5

                            # The table is stacked, square and has no sideways scroller or hint.
                            expense = page.locator("#ledger-expense")
                            hint = expense.locator("[data-table-scroll-hint]")
                            expect(hint).to_be_hidden()
                            scroll = expense.locator("[data-table-scroll]")
                            assert scroll.evaluate("el => el.scrollWidth <= el.clientWidth + 1")
                            assert (
                                expense.locator("table").evaluate(
                                    "el => getComputedStyle(el).borderRadius"
                                )
                                == "0px"
                            )
                            assert (
                                expense.locator("tbody tr").first.evaluate(
                                    "el => getComputedStyle(el).display"
                                )
                                == "grid"
                            )
                            assert (
                                expense.locator("thead").evaluate(
                                    "el => getComputedStyle(el).display"
                                )
                                == "none"
                            )

                            # First posted row: amount, description and Edit/Delete in view.
                            first = expense.locator("tbody tr[data-transaction]").first
                            expect(first).to_be_visible()
                            first_id = first.get_attribute("id")
                            assert first_id and first_id.startswith("tx-")
                            for part in ("amount", "description", "edit", "delete"):
                                needle = (
                                    first.locator("[data-edit]")
                                    if part == "edit"
                                    else first.locator("[data-delete]")
                                    if part == "delete"
                                    else first.locator(f"[data-{part}]")
                                )
                                expect(needle).to_be_visible()
                                box = needle.bounding_box()
                                assert box is not None
                                _inside(box, width, height, f"{label} first {part}")
                                if part in ("edit", "delete"):
                                    assert box["height"] >= 43.5
                            edit_link = first.locator("[data-edit]")
                            assert format_day(date(2026, 11, 2), locale) in (
                                edit_link.get_attribute("aria-label") or ""
                            )
                            assert first.locator("[data-phone-date]").is_visible()
                            expect(first.locator("[data-phone-date]")).to_have_text(
                                format_day(date(2026, 11, 2), locale)
                            )
                            assert (
                                first.locator(
                                    "[data-ledger-cell='date'] time > span:first-child"
                                ).evaluate("el => getComputedStyle(el).display")
                                == "none"
                            )

                            # Entry row controls fit the stacked grid and keep 44 px targets.
                            entry = expense.locator("#entry-expense-row")
                            expect(entry).to_be_visible()
                            for field in (
                                "#entry-expense-day",
                                "#entry-expense-amount",
                                "#entry-expense-description",
                                "#entry-expense-category",
                                "[data-entry-add]",
                            ):
                                field_box = entry.locator(field).bounding_box()
                                assert field_box is not None, (label, field)
                                assert field_box["x"] >= 0, (label, field, field_box)
                                assert field_box["x"] + field_box["width"] <= width + 1, (
                                    label,
                                    field,
                                    field_box,
                                )
                                assert field_box["height"] >= 43.5, (label, field, field_box)

                            # Long description, long category, archived label and badges wrap.
                            long_row = expense.locator(
                                "tr[data-transaction]", has_text=LONG_DESCRIPTION
                            )
                            expect(long_row).to_be_visible()
                            expect(long_row.locator("[data-description]")).to_contain_text(
                                LONG_DESCRIPTION
                            )
                            expect(long_row.locator("[data-category-name]")).to_have_text(
                                LONG_CATEGORY
                            )
                            expect(long_row.locator("[data-archived-label]")).to_have_text(
                                expected["archived"]
                            )
                            expect(
                                long_row.get_by_text(expected["auto"], exact=True)
                            ).to_be_visible()
                            second_row = expense.locator(
                                "tr[data-transaction]", has_text="Second row"
                            )
                            expect(
                                second_row.get_by_text(expected["investment"], exact=True)
                            ).to_be_visible()
                            description_cell = long_row.locator("[data-description]")
                            assert (
                                description_cell.evaluate("el => getComputedStyle(el).whiteSpace")
                                != "nowrap"
                            )
                            line_height = description_cell.evaluate(
                                "el => parseFloat(getComputedStyle(el).lineHeight)"
                            )
                            assert _box(description_cell)["height"] > line_height * 1.2
                            _no_clipping(
                                expense.locator("td[data-ledger-cell]"), f"{label} cells", width
                            )
                            for cell in long_row.locator("td[data-ledger-cell]").all():
                                box = cell.bounding_box()
                                assert box is not None
                                assert box["x"] >= -1 and box["x"] + box["width"] <= width + 1
                            for part in ("description", "category"):
                                box = long_row.locator(
                                    f"[data-ledger-cell='{part}']"
                                ).bounding_box()
                                assert box is not None
                                assert box["x"] >= 0 and box["x"] + box["width"] <= width + 1

                            # Square, full-row tint on the outlier (step 4).
                            tinted = expense.locator("tr[data-transaction][data-shade='4']")
                            expect(tinted).to_have_count(1)
                            assert (
                                tinted.evaluate("el => getComputedStyle(el).backgroundImage")
                                == "none"
                            )
                            assert tinted.evaluate(
                                "el => getComputedStyle(el).backgroundColor"
                            ) == _token_color(page, "danger-tint")
                            assert (
                                tinted.evaluate("el => getComputedStyle(el).borderRadius") == "0px"
                            )
                            assert (
                                tinted.locator("[data-ledger-cell='actions']").evaluate(
                                    "el => getComputedStyle(el).backgroundColor"
                                )
                                == "rgba(0, 0, 0, 0)"
                            )

                            # Pending and skipped rows: full date, wrapping text, visible actions.
                            pending = expense.locator("tr[data-pending-occurrence]")
                            expect(pending).to_have_count(1)
                            expect(pending.locator("[data-phone-date]")).to_have_text(
                                format_day(date(2026, 11, 20), locale)
                            )
                            expect(pending.locator("[data-pending-actions] summary")).to_have_text(
                                expected["confirm"]
                            )
                            expect(pending.locator("[data-skip]")).to_be_visible()
                            for action in (
                                pending.locator("[data-pending-actions] summary"),
                                pending.locator("[data-skip]"),
                            ):
                                box = action.bounding_box()
                                assert box is not None
                                assert box["x"] >= 0 and box["x"] + box["width"] <= width + 1
                                assert box["height"] >= 43.5
                            skipped = expense.locator("tr[data-skipped-occurrence]")
                            expect(skipped).to_have_count(1)
                            expect(skipped.locator("[data-phone-date]")).to_have_text(
                                format_day(date(2026, 11, 21), locale)
                            )
                            expect(skipped.locator("[data-unskip]")).to_be_visible()
                            undo_box = skipped.locator("[data-unskip]").bounding_box()
                            assert undo_box is not None and undo_box["height"] >= 43.5
                            _no_clipping(
                                pending.locator("td[data-ledger-cell]"), f"{label} pending", width
                            )
                            _no_clipping(
                                skipped.locator("td[data-ledger-cell]"), f"{label} skipped", width
                            )

                            assert page.evaluate("window.__cspViolations") == []
                            assert not [
                                error
                                for error in console_errors
                                if "Content Security Policy" in error
                            ]
                        finally:
                            context.close()
        finally:
            browser.close()


def test_issue_500_phone_layout_matrix(tmp_path: Path) -> None:
    _phone_matrix(tmp_path)


def test_issue_500_desktop_layout_regression(tmp_path: Path) -> None:
    app, clock = _app(tmp_path)
    with live_server(app, log_level="error", access_log=False) as base, sync_playwright() as pw:
        _setup(app, clock)
        _seed(app)
        browser = pw.chromium.launch()
        try:
            for locale in ("en", "pl"):
                for theme in THEMES:
                    label = f"desktop/{locale}/{theme}"
                    context, page, console_errors = _sign_in(
                        browser,
                        base,
                        width=1440,
                        height=900,
                        locale=locale,
                        theme=theme,
                    )
                    try:
                        page.goto(f"{base}{PATH}", wait_until="networkidle")
                        _no_page_overflow(page, label)
                        expect(page.locator("h1")).to_have_text(EXPECTED[locale]["h1"])
                        expect(page.locator("[data-month-subtitle]")).to_have_text(
                            EXPECTED[locale]["subtitle"]
                        )
                        summary = page.locator("[data-user-menu] summary")
                        expect(summary.locator("[data-user-name]")).to_be_visible()
                        expect(summary.locator("[data-user-name]")).to_have_text("Browser Admin")
                        assert "Browser Admin" in summary.aria_snapshot()
                        actions = page.locator("[data-header-actions] > a")
                        expect(actions).to_have_count(2)
                        for index in range(2):
                            box = actions.nth(index).bounding_box()
                            assert box is not None and box["height"] >= 43.5

                        expense = page.locator("#ledger-expense")
                        expect(expense.locator("[data-table-scroll-hint]")).to_be_hidden()
                        table = expense.locator("table")
                        assert table.evaluate("el => getComputedStyle(el).display") == "table"
                        assert table.evaluate("el => getComputedStyle(el).minWidth") == "640px"
                        assert (
                            expense.locator("thead").evaluate("el => getComputedStyle(el).display")
                            == "table-header-group"
                        )
                        first = expense.locator("tbody tr[data-transaction]").first
                        assert first.evaluate("el => getComputedStyle(el).display") == "table-row"
                        assert (
                            first.locator("td").first.evaluate("el => getComputedStyle(el).display")
                            == "table-cell"
                        )
                        expect(first.locator("[data-phone-date]")).to_be_hidden()
                        assert first.locator(
                            "[data-ledger-cell='date'] time > span:first-child"
                        ).is_visible()
                        tints = expense.locator("tr[data-transaction][data-shade='4']")
                        expect(tints).to_have_count(1)
                        assert tints.evaluate(
                            "el => getComputedStyle(el).backgroundColor"
                        ) == _token_color(page, "danger-tint")
                        assert page.evaluate("window.__cspViolations") == []
                        assert not [
                            error for error in console_errors if "Content Security Policy" in error
                        ]
                    finally:
                        context.close()
        finally:
            browser.close()


def test_issue_500_edit_open_save_cancel_focus_and_scroll(tmp_path: Path) -> None:
    app, clock = _app(tmp_path)
    with live_server(app, log_level="error", access_log=False) as base, sync_playwright() as pw:
        _setup(app, clock)
        _seed(app)
        browser = pw.chromium.launch()
        try:
            for locale in ("en", "pl"):
                for width, height in ((360, 800), (390, 844)):
                    label = f"{locale}/{width}x{height}"
                    context, page, console_errors = _sign_in(
                        browser,
                        base,
                        width=width,
                        height=height,
                        locale=locale,
                        theme="light",
                    )
                    try:
                        page.goto(f"{base}{PATH}", wait_until="networkidle")
                        row = page.locator("#ledger-expense tr[data-transaction]").first
                        row_id = row.get_attribute("id")
                        assert row_id
                        row.scroll_into_view_if_needed()
                        page.evaluate(
                            """id => {
                              const el = document.getElementById(id);
                              window.scrollBy(0, el.getBoundingClientRect().top - 180);
                            }""",
                            row_id,
                        )
                        before = _box(row)["y"]
                        assert 160 <= before <= 200, (label, before)

                        row.locator("[data-edit]").click()
                        edit_row = page.locator(f"#{row_id}[data-edit-row]")
                        expect(edit_row).to_be_visible()
                        _no_page_overflow(page, f"{label} edit")
                        edit_day = edit_row.locator("input[name='day']")
                        expect(edit_day).to_be_focused()
                        opened = _box(edit_row)["y"]
                        assert abs(opened - before) <= 3, (label, before, opened)
                        for selector in (
                            "input[name='day']",
                            "input[name='amount']",
                            "input[name='description']",
                            "select[name='category_id']",
                            "[data-edit-save]",
                            "[data-edit-cancel]",
                        ):
                            field_box = edit_row.locator(selector).bounding_box()
                            assert field_box is not None, (label, selector)
                            assert field_box["x"] >= 0, (label, selector, field_box)
                            assert field_box["x"] + field_box["width"] <= width + 1, (
                                label,
                                selector,
                                field_box,
                            )
                            assert field_box["height"] >= 43.5, (label, selector, field_box)

                        page.keyboard.press("Escape")
                        expect(page.locator(f"#{row_id}[data-edit-row]")).to_have_count(0)
                        cancelled = page.locator(f"#{row_id}")
                        expect(cancelled.locator("[data-edit]")).to_be_focused()
                        after_cancel = _box(cancelled)["y"]
                        assert abs(after_cancel - before) <= 3, (label, before, after_cancel)

                        cancelled.locator("[data-edit]").click()
                        edit_row = page.locator(f"#{row_id}[data-edit-row]")
                        expect(edit_row).to_be_visible()
                        expect(edit_row.locator("input[name='day']")).to_be_focused()
                        opened_again = _box(edit_row)["y"]
                        assert abs(opened_again - before) <= 3, (label, before, opened_again)
                        edit_row.locator("input[name='amount']").press("Enter")
                        expect(page.locator(f"#{row_id}[data-edit-row]")).to_have_count(0)
                        saved = page.locator(f"#{row_id}")
                        expect(saved.locator("[data-edit]")).to_be_focused()
                        after_save = _box(saved)["y"]
                        assert abs(after_save - before) <= 3, (label, before, after_save)
                        assert page.evaluate("window.__cspViolations") == []
                    finally:
                        context.close()
        finally:
            browser.close()


def test_issue_500_viewer_closed_and_no_category_rows(tmp_path: Path) -> None:
    app, clock = _app(tmp_path)
    with live_server(app, log_level="error", access_log=False) as base, sync_playwright() as pw:
        _setup(app, clock)
        _seed(app)
        with app.state.session_factory() as session, session.begin():
            admin = session.scalars(select(User).where(User.email == "admin@example.com")).one()
            workspace = session.scalars(select(Workspace)).one()
            session.execute(
                update(Membership)
                .where(Membership.user_id == admin.id, Membership.workspace_id == workspace.id)
                .values(role="viewer")
            )
        browser = pw.chromium.launch()
        try:
            # Viewer: rows reflow, no entry row or row actions.
            for locale in ("en", "pl"):
                for width, height in ((360, 800), (390, 844)):
                    label = f"viewer/{locale}/{width}x{height}"
                    context, page, _errors = _sign_in(
                        browser, base, width=width, height=height, locale=locale, theme="light"
                    )
                    try:
                        page.goto(f"{base}{PATH}", wait_until="networkidle")
                        _no_page_overflow(page, label)
                        expense = page.locator("#ledger-expense")
                        expect(expense.locator("tbody tr[data-transaction]")).to_have_count(4)
                        expect(expense.locator("[data-entry-row]")).to_have_count(0)
                        expect(expense.locator("[data-edit], [data-delete]")).to_have_count(0)
                        expect(expense.locator("[data-pending-actions]")).to_have_count(0)
                        expect(expense.locator("[data-skipped-actions]")).to_have_count(0)
                        expect(
                            expense.locator("tr[data-skipped-occurrence] [data-unskip]")
                        ).to_have_count(0)
                        assert (
                            expense.locator("tbody tr").first.evaluate(
                                "el => getComputedStyle(el).display"
                            )
                            == "grid"
                        )
                        _no_clipping(
                            expense.locator("td[data-ledger-cell]"), f"{label} cells", width
                        )
                        assert page.evaluate("window.__cspViolations") == []
                    finally:
                        context.close()

            # Owner with the month closed: banner, badge, subtitle and no actions.
            with app.state.session_factory() as session, session.begin():
                admin = session.scalars(select(User).where(User.email == "admin@example.com")).one()
                workspace = session.scalars(select(Workspace)).one()
                session.execute(
                    update(Membership)
                    .where(Membership.user_id == admin.id, Membership.workspace_id == workspace.id)
                    .values(role="owner")
                )
                session.add(
                    MonthState(
                        workspace_id=workspace.id,
                        month=date(2026, 11, 1),
                        closed_at=datetime(2026, 11, 20, 12, tzinfo=UTC),
                        closed_by_user_id=admin.id,
                    )
                )
            for locale in ("en", "pl"):
                for width, height in ((360, 800), (390, 844)):
                    label = f"closed/{locale}/{width}x{height}"
                    context, page, _errors = _sign_in(
                        browser, base, width=width, height=height, locale=locale, theme="dark"
                    )
                    try:
                        page.goto(f"{base}{PATH}", wait_until="networkidle")
                        _no_page_overflow(page, label)
                        expect(page.locator("[data-closed-banner]")).to_be_visible()
                        expect(page.locator("[data-closed-badge]")).to_be_visible()
                        expect(page.locator("h1")).to_contain_text(EXPECTED[locale]["h1"])
                        expect(page.locator("[data-month-subtitle]")).to_have_text(
                            EXPECTED[locale]["subtitle"]
                        )
                        expense = page.locator("#ledger-expense")
                        expect(expense.locator("tbody tr[data-transaction]")).to_have_count(4)
                        expect(expense.locator("[data-entry-row]")).to_have_count(0)
                        expect(expense.locator("[data-edit], [data-delete]")).to_have_count(0)
                        expect(expense.locator("[data-pending-actions]")).to_have_count(0)
                        expect(expense.locator("[data-skipped-actions]")).to_have_count(0)
                        assert (
                            expense.locator("tbody tr").first.evaluate(
                                "el => getComputedStyle(el).display"
                            )
                            == "grid"
                        )
                        assert page.evaluate("window.__cspViolations") == []
                    finally:
                        context.close()
        finally:
            browser.close()


def test_issue_500_no_category_and_empty_rows_reflow(tmp_path: Path) -> None:
    app, clock = _app(tmp_path)
    with live_server(app, log_level="error", access_log=False) as base, sync_playwright() as pw:
        _setup(app, clock)
        _seed(app, with_income=False)
        with app.state.session_factory() as session, session.begin():
            session.execute(delete(Category).where(Category.kind == "income"))
        browser = pw.chromium.launch()
        try:
            context, page, _errors = _sign_in(
                browser, base, width=390, height=844, locale="pl", theme="light"
            )
            try:
                page.goto(f"{base}{PATH}", wait_until="networkidle")
                _no_page_overflow(page, "no category")
                income = page.locator("#ledger-income")
                no_category = income.locator("tr[data-no-categories]")
                expect(no_category).to_be_visible()
                assert no_category.evaluate("el => getComputedStyle(el).display") == "grid"
                _no_clipping(no_category.locator("td"), "no category row", 390)
                box = no_category.bounding_box()
                assert box is not None and box["x"] >= 0 and box["x"] + box["width"] <= 391
                expect(no_category.locator("a[href='/categories']")).to_be_visible()
            finally:
                context.close()

            with app.state.session_factory() as session, session.begin():
                admin = session.scalars(select(User).where(User.email == "admin@example.com")).one()
                workspace = session.scalars(select(Workspace)).one()
                session.execute(
                    update(Membership)
                    .where(Membership.user_id == admin.id, Membership.workspace_id == workspace.id)
                    .values(role="viewer")
                )
            context, page, _errors = _sign_in(
                browser, base, width=360, height=800, locale="en", theme="dark"
            )
            try:
                page.goto(f"{base}/transactions/2026-12", wait_until="networkidle")
                _no_page_overflow(page, "empty viewer")
                for direction in ("expense", "income"):
                    section = page.locator(f"#ledger-{direction}")
                    empty = section.locator("tr[data-ledger-empty]")
                    expect(empty).to_be_visible()
                    assert empty.evaluate("el => getComputedStyle(el).display") == "grid"
                    _no_clipping(empty.locator("td"), f"empty {direction}", 360)
                assert page.evaluate("window.__cspViolations") == []
            finally:
                context.close()
        finally:
            browser.close()


def test_issue_500_pending_and_skipped_actions_on_phone(tmp_path: Path) -> None:
    app, clock = _app(tmp_path)
    with live_server(app, log_level="error", access_log=False) as base, sync_playwright() as pw:
        _setup(app, clock)
        _seed(app)
        browser = pw.chromium.launch()
        try:
            context, page, console_errors = _sign_in(
                browser, base, width=390, height=844, locale="en", theme="light"
            )
            try:
                page.goto(f"{base}{PATH}", wait_until="networkidle")
                expense = page.locator("#ledger-expense")
                pending = expense.locator("tr[data-pending-occurrence]")
                expect(pending).to_have_count(1)
                confirm = pending.locator("[data-pending-actions] summary")
                skip = pending.locator("[data-skip]")
                expect(confirm).to_be_visible()
                expect(skip).to_be_visible()
                confirm_box = confirm.bounding_box()
                skip_box = skip.bounding_box()
                assert confirm_box is not None and skip_box is not None
                assert confirm_box["height"] >= 43.5 and skip_box["height"] >= 43.5
                assert "Pending repeating payment" in (skip.get_attribute("aria-label") or "")

                confirm.click()
                popup = pending.locator("[data-pending-actions] form.popup")
                expect(popup).to_be_visible()
                popup_box = popup.bounding_box()
                assert popup_box is not None
                assert popup_box["x"] >= 0 and popup_box["x"] + popup_box["width"] <= 391
                expect(popup.locator("input[name='amount']")).to_be_visible()
                _no_page_overflow(page, "confirm popover")
                page.keyboard.press("Escape")
                expect(popup).to_be_hidden()
                expect(confirm).to_be_focused()

                skip.click()
                page.wait_for_load_state("networkidle")
                expect(expense.locator("tr[data-pending-occurrence]")).to_have_count(0)
                skipped_rows = expense.locator("tr[data-skipped-occurrence]")
                expect(skipped_rows).to_have_count(2)
                new_skipped = skipped_rows.filter(has_text=PENDING_LABEL)
                expect(new_skipped).to_have_count(1)
                undo = new_skipped.locator("[data-unskip]")
                expect(undo).to_be_visible()
                assert _box(undo)["height"] >= 43.5
                assert "Pending repeating payment" in (undo.get_attribute("aria-label") or "")
                undo.click()
                page.wait_for_load_state("networkidle")
                expect(expense.locator("tr[data-pending-occurrence]")).to_have_count(1)
                expect(expense.locator("tr[data-skipped-occurrence]")).to_have_count(1)
                assert page.evaluate("window.__cspViolations") == []
                assert not [error for error in console_errors if "Content Security Policy" in error]
            finally:
                context.close()
        finally:
            browser.close()


def test_issue_500_without_javascript_flow_on_phone(tmp_path: Path) -> None:
    app, clock = _app(tmp_path)
    with live_server(app, log_level="error", access_log=False) as base, sync_playwright() as pw:
        _setup(app, clock)
        _seed(app)
        browser = pw.chromium.launch()
        try:
            context, page, _errors = _sign_in(
                browser,
                base,
                width=390,
                height=844,
                locale="en",
                theme="light",
                java_script=False,
            )
            try:
                page.goto(f"{base}{PATH}", wait_until="networkidle")
                _no_page_overflow(page, "no-js")
                expect(page.locator("h1")).to_have_text("Transactions")
                expect(page.locator("[data-month-subtitle]")).to_have_text("November 2026")
                expense = page.locator("#ledger-expense")
                expect(expense.locator("[data-table-scroll-hint]")).to_be_hidden()
                assert (
                    expense.locator("tbody tr").first.evaluate("el => getComputedStyle(el).display")
                    == "grid"
                )
                expect(page.locator("[data-user-menu] summary")).to_be_visible()
                assert "Browser Admin" in page.locator("[data-user-menu] summary").aria_snapshot()

                # Add, edit, delete and undo through plain forms and redirects.
                expense.locator("#entry-expense-day").fill("15")
                expense.locator("#entry-expense-amount").fill("77.50")
                expense.locator("#entry-expense-description").fill("No JS row")
                expense.locator("#entry-expense-category").select_option(label="Everyday expenses")
                expense.locator("[data-entry-add]").click()
                page.wait_for_load_state("networkidle")
                _no_page_overflow(page, "no-js added")
                new_row = expense.locator("tr[data-transaction]", has_text="No JS row")
                expect(new_row).to_be_visible()
                expect(new_row.locator("[data-amount]")).to_have_text("€77.50")
                expect(expense.locator("#entry-expense-day")).to_have_value("15")

                new_row.locator("[data-edit]").click()
                page.wait_for_load_state("networkidle")
                _no_page_overflow(page, "no-js edit")
                edit_row = expense.locator("tr[data-edit-row]")
                expect(edit_row).to_be_visible()
                edit_row.locator("input[name='amount']").fill("88.50")
                edit_row.locator("[data-edit-save]").click()
                page.wait_for_load_state("networkidle")
                _no_page_overflow(page, "no-js saved")
                edited = expense.locator("tr[data-transaction]", has_text="No JS row")
                expect(edited).to_be_visible()
                expect(edited.locator("[data-amount]")).to_have_text("€88.50")

                edited.locator("[data-delete]").click()
                page.wait_for_load_state("networkidle")
                _no_page_overflow(page, "no-js deleted")
                expect(expense.locator("tr[data-transaction]", has_text="No JS row")).to_have_count(
                    0
                )
                notice = page.locator("[data-deleted-notice]")
                expect(notice).to_be_visible()
                notice.locator("[data-undo]").click()
                page.wait_for_load_state("networkidle")
                _no_page_overflow(page, "no-js undone")
                restored = expense.locator("tr[data-transaction]", has_text="No JS row")
                expect(restored).to_be_visible()
                expect(restored.locator("[data-amount]")).to_have_text("€88.50")
            finally:
                context.close()
        finally:
            browser.close()
