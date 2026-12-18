"""Issue #502 in Chromium at 390 × 844 (EN and PL): Home's earned-only net is labelled
"Left from earnings" and excludes withdrawals from savings, while the Month page's cash left is
labelled "Left including withdrawals" / "Short by including withdrawals" and includes them.
The €3,000 earned / €500 withdrawn / €3,200 spent example is checked with its pending forecast
and toggle, no page overflow or clipped labels/notes, and no CSP violations."""

from __future__ import annotations

import os
from datetime import date
from functools import partial
from pathlib import Path
from uuid import UUID

import pytest
from playwright.sync_api import Browser, BrowserContext, Page, expect, sync_playwright
from sqlalchemy import select

from assetboard.app import create_app
from assetboard.clock import FixedClock
from assetboard.config import Settings
from assetboard.db.models.identity import Workspace
from assetboard.db.models.ledger import Category, Transaction
from assetboard.db.models.scheduled import ScheduledItem, ScheduledOccurrence
from assetboard.domain.money import Money
from assetboard.i18n.numbers import format_money
from assetboard.services.auth import run_initial_setup
from tests.conftest import live_server

pytestmark = pytest.mark.skipif(
    os.environ.get("ASSETBOARD_RUN_BROWSER_TESTS") != "1",
    reason="Set ASSETBOARD_RUN_BROWSER_TESTS=1 to run the Chromium tests",
)

VIOLATION_RECORDER = """
window.__cspViolations = [];
document.addEventListener("securitypolicyviolation", (event) => {
  window.__cspViolations.push(event.violatedDirective + " " + (event.blockedURI || "inline"));
});
"""
PASSWORD = "Correct Horse Battery!"
NOW = "2026-10-14T12:00:00+00:00"
OCTOBER, SEPTEMBER = "2026-10", "2026-09"

EXPECTED = {
    "en": {
        "home_label": "Left from earnings",
        "home_note": "Does not include withdrawals from savings.",
        "month_left": "Left including withdrawals",
        "month_short": "Short by including withdrawals",
        "month_note": "Includes withdrawals from savings.",
        "hide_pending": "Hide pending",
        "show_pending": "Show pending",
    },
    "pl": {
        "home_label": "Zostało z zarobków",
        "home_note": "Nie uwzględnia wypłat z oszczędności.",
        "month_left": "Zostało, wliczając wypłaty z oszczędności",
        "month_short": "Brakuje, wliczając wypłaty z oszczędności",
        "month_note": "Uwzględnia wypłaty z oszczędności.",
        "hide_pending": "Ukryj oczekujące",
        "show_pending": "Pokaż oczekujące",
    },
}


def _money(minor: int, locale: str) -> str:
    return format_money(Money(minor, "EUR"), locale)


def _norm(text: str | None) -> str:
    return " ".join((text or "").split())


def _seed(app) -> None:
    with app.state.session_factory() as session, session.begin():
        workspace = session.scalars(select(Workspace)).one()
        ids: dict[str, UUID] = {}
        for order, (key, name, kind, treatment) in enumerate(
            (
                ("food", "Browser Food", "expense", "regular"),
                ("withdrawal", "Browser Withdrawal", "income", "savings"),
                ("salary", "Browser Salary", "income", "regular"),
            )
        ):
            category = Category(
                workspace_id=workspace.id,
                name=name,
                name_key=name.casefold(),
                kind=kind,
                treatment=treatment,
                color="#16a34a",
                sort_order=order,
            )
            session.add(category)
            session.flush()
            ids[key] = category.id
        rows = (
            # October (current month): the issue #502 example, with a withdrawal.
            ("income", date(2026, 10, 5), 300_000, "salary", "Pay"),
            ("income", date(2026, 10, 6), 50_000, "withdrawal", "Savings withdrawal"),
            ("expense", date(2026, 10, 7), 320_000, "food", "Groceries"),
            # September: same earnings and spending, without a withdrawal -> Short by.
            ("income", date(2026, 9, 5), 300_000, "salary", "Pay"),
            ("expense", date(2026, 9, 7), 320_000, "food", "Groceries"),
        )
        for direction, day, minor, key, description in rows:
            session.add(
                Transaction(
                    workspace_id=workspace.id,
                    direction=direction,
                    date=day,
                    amount_minor=minor,
                    currency="EUR",
                    category_id=ids[key],
                    description=description,
                    description_key=description.casefold(),
                    source="manual",
                    created_by_user_id=None,
                )
            )
        # Pending entries in October: a €50 withdrawal and a €100 expense. The confirmed left
        # is €300; the forecast including withdrawals is €250.
        for key, direction, minor, day, name in (
            ("withdrawal", "income", 5_000, date(2026, 10, 20), "Pending withdrawal"),
            ("food", "expense", 10_000, date(2026, 10, 21), "Pending food"),
        ):
            item = ScheduledItem(
                workspace_id=workspace.id,
                name=name,
                direction=direction,
                category_id=ids[key],
                amount_mode="estimate",
                amount_minor=minor,
                currency="EUR",
                start_date=day,
                freq="once",
                interval=1,
                weekdays=[],
                month_day=str(day.day),
                month=1,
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
                    direction=direction,
                    category_id=ids[key],
                    nominal_date=day,
                    due_date=day,
                    expected_minor=minor,
                    currency="EUR",
                    amount_state="estimated",
                    status="pending",
                    generated_by="rule",
                    label=name,
                )
            )


def _sign_in(browser: Browser, base: str, locale: str) -> tuple[BrowserContext, Page, list[str]]:
    context = browser.new_context(
        color_scheme="light",
        viewport={"width": 390, "height": 844},
        locale="pl-PL" if locale == "pl" else "en-US",
    )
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


def _assert_no_overflow(page: Page, label: str) -> None:
    sizes = page.evaluate(
        """() => ({
          document: document.documentElement.scrollWidth,
          body: document.body.scrollWidth,
          viewport: window.innerWidth,
        })"""
    )
    assert sizes["document"] <= sizes["viewport"] + 1, (label, sizes)
    assert sizes["body"] <= sizes["viewport"] + 1, (label, sizes)


def _assert_fits(page: Page, selector: str, label: str) -> None:
    boxes = page.locator(selector).evaluate_all(
        """els => els.map(el => {
          const r = el.getBoundingClientRect();
          return {
            left: r.left,
            right: r.right,
            clientWidth: el.clientWidth,
            scrollWidth: el.scrollWidth,
            text: el.textContent,
          };
        })"""
    )
    assert boxes, (label, selector)
    for box in boxes:
        assert box["left"] >= -1 and box["right"] <= 391, (label, selector, box)
        assert box["scrollWidth"] <= box["clientWidth"] + 1, (label, selector, box)


def _expect_text(locator, expected: str, label: str) -> None:
    expect(locator).to_be_visible()
    assert _norm(locator.text_content()) == _norm(expected), (label, locator.text_content())


def test_savings_withdrawals_on_home_and_month_at_phone_width(tmp_path: Path) -> None:
    app = create_app(
        Settings(
            _env_file=None,
            data_dir=tmp_path,
            database_url=f"sqlite:///{tmp_path / 'browser.db'}",
            secret_key="test-key-5d364b22dfd4d0ff6f63873",
        )
    )
    clock = FixedClock(NOW)
    app.state.clock = clock
    app.state.session_factory.configure(info={"clock": clock})
    with live_server(app) as base, sync_playwright() as playwright:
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
        _seed(app)
        browser = playwright.chromium.launch()
        try:
            for locale in ("en", "pl"):
                expected = EXPECTED[locale]
                m = partial(_money, locale=locale)
                context, page, console_errors = _sign_in(browser, base, locale)

                # Home: the earnings-only flow is labelled Left from earnings and notes that
                # withdrawals from savings are excluded; the pending entries do not change it.
                page.goto(f"{base}/", wait_until="networkidle")
                home = page.locator("[data-home-widget='month-in-out']")
                expect(home.locator("[data-summary-kpis]")).to_have_count(1)
                expect(home.locator("[data-kpi='earned']")).to_have_text(m(300_000))
                expect(home.locator("[data-kpi='spent']")).to_have_text(m(320_000))
                expect(home.locator("[data-kpi='saved']")).to_have_text(m(0))
                _expect_text(home.locator("[data-kpi='net']"), m(-20_000), f"{locale} home net")
                home_labels = home.locator("dt").filter(has_text=expected["home_label"])
                assert home_labels.count() == 1
                _expect_text(home_labels, expected["home_label"], f"{locale} home label")
                _expect_text(
                    home.locator("[data-net-note]"),
                    expected["home_note"],
                    f"{locale} home note",
                )
                home_summary = _norm(home.locator("[data-flow-summary]").text_content())
                if locale == "en":
                    assert "left from earnings -€200.00." in home_summary
                    assert "Does not include" not in home_summary  # the note is readable text
                else:
                    assert "zostało z zarobków -200,00 €." in home_summary
                assert home.locator("[data-pending]").count() == 0
                expect(
                    page.locator("[data-home-widget='month-plan'] [data-savings-rate]")
                ).to_contain_text("0.0%" if locale == "en" else "0,0%")
                _assert_no_overflow(page, f"{locale} home")
                _assert_fits(
                    page,
                    "[data-home-widget='month-in-out'] [data-flow] dt, "
                    "[data-home-widget='month-in-out'] [data-flow] dd, "
                    "[data-home-widget='month-in-out'] [data-net-note]",
                    f"{locale} home labels and note",
                )
                assert page.evaluate("window.__cspViolations") == []

                # Month with a withdrawal: Left including withdrawals = 300; the confirmed
                # forecast includes the pending withdrawal and expense (250).
                page.goto(f"{base}/m/{OCTOBER}", wait_until="networkidle")
                result_label = page.locator("#summary-kpis [data-flow-result] dt")
                _expect_text(result_label, expected["month_left"], f"{locale} month left label")
                _expect_text(
                    page.locator("#summary-kpis [data-flow-result] [data-kpi='left']"),
                    m(30_000),
                    f"{locale} month left",
                )
                assert (
                    page.locator("#summary-kpis dt").filter(has_text=expected["month_left"]).count()
                    == 2  # header and legend
                )
                _expect_text(
                    page.locator("#summary-kpis [data-kpi='net']"),
                    m(30_000),
                    f"{locale} month legend net",
                )
                _expect_text(
                    page.locator("#summary-kpis [data-left-note]"),
                    expected["month_note"],
                    f"{locale} month note",
                )
                _expect_text(
                    page.locator("#summary-kpis [data-kpi-pending='net']"),
                    (
                        f"{m(25_000)} including withdrawals if everything pending arrives"
                        if locale == "en"
                        else f"{m(25_000)} z uwzględnieniem wypłat z oszczędności, "
                        "jeśli wszystko oczekujące wpłynie"
                    ),
                    f"{locale} month pending forecast",
                )
                sr = _norm(page.locator("#summary-kpis [data-flow-summary]").text_content())
                expected_sr = (
                    f"Pending: in {m(5_000)} (earned {m(0)}, withdrawn {m(5_000)}), "
                    f"out {m(10_000)} (spent {m(10_000)}, saved or invested {m(0)}). "
                    f"If everything pending arrives, left {m(25_000)} including withdrawals."
                    if locale == "en"
                    else f"Oczekujące: wpływy {m(5_000)} (zarobione {m(0)}, wypłacone "
                    f"{m(5_000)}), wydane i odłożone {m(10_000)} (wydane {m(10_000)}, "
                    f"zaoszczędzone lub zainwestowane {m(0)}). Jeśli wszystko oczekujące "
                    f"wpłynie, zostanie {m(25_000)} z uwzględnieniem wypłat z oszczędności."
                )
                assert _norm(expected_sr) in sr, (locale, sr)
                _assert_no_overflow(page, f"{locale} month")
                _assert_fits(
                    page,
                    "#summary-kpis [data-flow-result] dt, "
                    "#summary-kpis [data-flow-result] dd, "
                    "#summary-kpis dl dt, #summary-kpis dl dd, "
                    "#summary-kpis [data-left-note]",
                    f"{locale} month labels and note",
                )
                assert page.evaluate("window.__cspViolations") == []

                # The pending toggle hides the forecast/pending parts, keeps the distinct
                # labels and note, and the confirmed values stay unchanged.
                toggle = page.locator("[data-pending-toggle]")
                _expect_text(toggle, expected["hide_pending"], f"{locale} hide pending")
                toggle.click()
                _expect_text(toggle, expected["show_pending"], f"{locale} show pending")
                expect(page.locator("#summary-kpis [data-kpi-pending='net']")).to_be_hidden()
                assert page.locator("#summary-kpis [data-pending]:visible").count() == 0
                expect(page.locator("#summary-kpis [data-pending-off]")).to_be_visible()
                _expect_text(result_label, expected["month_left"], f"{locale} month left label")
                _expect_text(
                    page.locator("#summary-kpis [data-flow-result] [data-kpi='left']"),
                    m(30_000),
                    f"{locale} month left after toggle",
                )
                _expect_text(
                    page.locator("#summary-kpis [data-left-note]"),
                    expected["month_note"],
                    f"{locale} month note after toggle",
                )
                _assert_no_overflow(page, f"{locale} month pending hidden")
                toggle.click()
                _expect_text(toggle, expected["hide_pending"], f"{locale} hide pending again")
                expect(page.locator("#summary-kpis [data-kpi-pending='net']")).to_be_visible()

                # September has no withdrawal: Short by including withdrawals = 200.
                page.goto(f"{base}/m/{SEPTEMBER}", wait_until="networkidle")
                _expect_text(
                    page.locator("#summary-kpis [data-flow-result] dt"),
                    expected["month_short"],
                    f"{locale} month short label",
                )
                _expect_text(
                    page.locator("#summary-kpis [data-flow-result] [data-kpi='short']"),
                    m(20_000),
                    f"{locale} month short",
                )
                _expect_text(
                    page.locator("#summary-kpis [data-left-note]"),
                    expected["month_note"],
                    f"{locale} September month note",
                )
                _assert_no_overflow(page, f"{locale} September")
                _assert_fits(
                    page,
                    "#summary-kpis [data-flow-result] dt, "
                    "#summary-kpis [data-flow-result] dd, "
                    "#summary-kpis [data-left-note]",
                    f"{locale} September labels and note",
                )

                assert page.evaluate("window.__cspViolations") == []
                assert not [e for e in console_errors if "Content Security Policy" in e]
                context.close()
        finally:
            browser.close()
