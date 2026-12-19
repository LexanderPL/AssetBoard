"""The review-first loan wizard: optional costs, advanced options, HTMX and no-JS paths.

Covers the basic loan going straight to Review, one-at-a-time mixed cost rows with count,
removal and the three-row limit, advanced override/overpayment state, Back/Next, review accuracy,
focus, keyboard use, Polish copy, CSP cleanliness and no horizontal overflow at 1440 and 390.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

import pytest
from playwright.sync_api import Page, expect, sync_playwright
from sqlalchemy import select

from assetboard.app import create_app
from assetboard.config import Settings
from assetboard.db.models.identity import User
from assetboard.services.auth import run_initial_setup
from tests.conftest import live_server

pytestmark = pytest.mark.skipif(
    os.environ.get("ASSETBOARD_RUN_BROWSER_TESTS") != "1",
    reason="Set ASSETBOARD_RUN_BROWSER_TESTS=1 to run the Chromium tests",
)

PASSWORD = "Correct Horse Battery!"
VIOLATION_RECORDER = """
window.__cspViolations = [];
document.addEventListener("securitypolicyviolation", (event) => {
  window.__cspViolations.push(event.violatedDirective + " " + (event.blockedURI || "inline"));
});
"""


def _no_page_overflow(page: Page) -> None:
    sizes = page.evaluate(
        """() => ({
          document: document.documentElement.scrollWidth,
          body: document.body.scrollWidth,
          viewport: window.innerWidth,
        })"""
    )
    assert sizes["document"] <= sizes["viewport"] + 1, sizes
    assert sizes["body"] <= sizes["viewport"] + 1, sizes


def _advanced_open(page: Page) -> bool:
    return page.locator("details[data-wizard-advanced]").evaluate("el => el.open")


def _app(tmp_path: Path):
    return create_app(
        Settings(
            _env_file=None,
            data_dir=tmp_path,
            database_url=f"sqlite:///{tmp_path / 'browser-loan-wizard.db'}",
            secret_key="test-key-5d364b22dfd4d0ff6f63873",
        )
    )


def _setup_users(app) -> None:
    run_initial_setup(
        app.state.session_factory,
        email="admin@example.com",
        display_name="Browser Admin",
        password=PASSWORD,
        workspace_name="Browser Home",
        settings=app.state.settings,
        clock=app.state.clock,
    )


def _sign_in(page: Page, base: str) -> None:
    page.goto(f"{base}/login", wait_until="networkidle")
    page.get_by_label("Email").fill("admin@example.com")
    page.get_by_label("Password").fill(PASSWORD)
    page.get_by_role("button", name="Sign in").click()
    page.wait_for_url(f"{base}/")


def _fill_to_review(page: Page, base: str, name: str = "Home mortgage") -> None:
    page.goto(f"{base}/loans/new", wait_until="networkidle")
    page.locator('input[name="name"]').fill(name)
    page.locator("[data-wizard-next]").click()
    page.wait_for_load_state("networkidle")
    page.locator('input[name="principal_original"]').fill("300,000.00")
    page.locator('input[name="origination_date"]').fill("2026-01-01")
    page.locator('input[name="term_months"]').fill("360")
    page.locator('input[name="first_payment_date"]').fill("2026-02-01")
    page.locator("[data-wizard-next]").click()
    page.wait_for_load_state("networkidle")
    page.locator('input[name="fixed_rate_percent"]').fill("5.5")
    page.locator("[data-wizard-next]").click()
    page.wait_for_load_state("networkidle")
    expect(page.locator("[data-wizard-review]")).to_be_visible()


def test_review_first_wizard_htmx_keyboard_and_csp_at_1440(tmp_path: Path) -> None:
    app = _app(tmp_path)
    with live_server(app) as base, sync_playwright() as playwright:
        _setup_users(app)
        browser = playwright.chromium.launch()
        context = browser.new_context(viewport={"width": 1440, "height": 900})
        context.add_init_script(VIOLATION_RECORDER)
        page = context.new_page()
        _sign_in(page, base)
        _fill_to_review(page, base)

        expect(page.locator("[data-wizard-steps] li").last).to_contain_text("Review")
        expect(page.locator("[data-wizard-review]")).to_be_visible()
        review_box = page.locator("[data-wizard-review]").bounding_box()
        advanced_box = page.locator("details[data-wizard-advanced]").bounding_box()
        costs_box = page.locator("[data-wizard-costs]").bounding_box()
        assert review_box is not None and advanced_box is not None and costs_box is not None
        assert review_box["y"] < advanced_box["y"] < costs_box["y"]
        assert _advanced_open(page) is False
        expect(page.locator("[data-wizard-cost-row]")).to_have_count(0)
        expect(page.locator("[data-wizard-cost-count]")).to_contain_text("0 of 3")
        expect(page.locator("[data-wizard-cost-add]")).to_be_visible()
        expect(page.locator("#loan-wizard-region script, #loan-wizard-region style")).to_have_count(
            0
        )
        _no_page_overflow(page)

        # Enter on the add button uses HTMX; the new row's name is focused and the mode
        # disclosure hides the inapplicable field after the swap.
        add = page.locator("[data-wizard-cost-add]")
        add.focus()
        page.keyboard.press("Enter")
        expect(page.locator("[data-wizard-cost-row]")).to_have_count(1)
        expect(page.locator('input[name="cost_name_1"]')).to_be_focused()
        expect(page.locator('input[name="cost_fixed_amount_1"]')).to_be_hidden()
        expect(page.locator('input[name="cost_rate_percent_1"]')).to_be_visible()
        page.locator('select[name="cost_mode_1"]').select_option("fixed")
        expect(page.locator('input[name="cost_rate_percent_1"]')).to_be_hidden()
        expect(page.locator('input[name="cost_fixed_amount_1"]')).to_be_visible()
        page.locator('select[name="cost_mode_1"]').select_option("percent")
        expect(page.locator('input[name="cost_fixed_amount_1"]')).to_be_hidden()

        page.locator('input[name="cost_name_1"]').fill("Property insurance")
        page.locator('select[name="cost_mode_1"]').select_option("fixed")
        page.locator('input[name="cost_fixed_amount_1"]').fill("75")
        page.locator('input[name="cost_effective_from_1"]').fill("2026-02-01")
        page.locator("[data-wizard-cost-add]").click()
        expect(page.locator("[data-wizard-cost-row]")).to_have_count(2)
        expect(page.locator('input[name="cost_name_2"]')).to_be_focused()
        expect(page.locator("[data-wizard-cost-count]")).to_contain_text("2 of 3")
        expect(page.locator('input[name="cost_name_1"]')).to_have_value("Property insurance")
        expect(page.locator("[data-review-costs]")).to_contain_text("Property insurance")

        page.locator('input[name="cost_name_2"]').fill("Life insurance")
        page.locator('select[name="cost_mode_2"]').select_option("percent")
        page.locator('input[name="cost_rate_percent_2"]').fill("0.25")

        # Advanced options open by keyboard and preserve their state over HTMX swaps.
        summary = page.locator("details[data-wizard-advanced] summary")
        summary.focus()
        page.keyboard.press("Enter")
        expect(page.locator("details[data-wizard-advanced]")).to_have_js_property("open", True)
        page.locator('input[name="installment_override"]').fill("1200")
        page.locator('select[name="overpayment_mode"]').select_option("fixed_extra")
        expect(page.locator('input[name="overpayment_amount"]')).to_be_visible()
        page.locator('input[name="overpayment_amount"]').fill("100")
        page.locator('select[name="overpayment_strategy"]').select_option("reduce_installment")

        page.locator("[data-wizard-cost-add]").click()
        expect(page.locator("[data-wizard-cost-row]")).to_have_count(3)
        expect(page.locator('input[name="cost_name_3"]')).to_be_focused()
        expect(page.locator("[data-wizard-cost-count]")).to_contain_text("3 of 3")
        expect(page.locator("[data-wizard-cost-add]")).to_have_count(0)
        assert _advanced_open(page) is True
        expect(page.locator('input[name="installment_override"]')).to_have_value("1200")
        expect(page.locator('input[name="cost_name_1"]')).to_have_value("Property insurance")
        expect(page.locator('input[name="cost_name_2"]')).to_have_value("Life insurance")
        expect(page.locator("[data-review-first-installment]")).to_contain_text("1,200.00")
        expect(page.locator("[data-review-first-installment]")).to_contain_text("override")
        expect(page.locator("[data-review-overpayment]")).to_contain_text(
            "Extra €100.00 each month · lower the installment"
        )
        page.locator('input[name="cost_name_3"]').fill("Administration fee")
        page.locator('select[name="cost_mode_3"]').select_option("fixed")
        page.locator('input[name="cost_fixed_amount_3"]').fill("12.50")
        page.locator('input[name="cost_effective_from_3"]').fill("2026-03-01")
        page.locator('input[name="cost_effective_to_3"]').fill("2026-12-31")
        _no_page_overflow(page)

        # Removing row 2 by keyboard compacts the rows, updates count/review and focuses Add.
        remove_two = page.locator('[data-wizard-cost-remove="2"]')
        remove_two.focus()
        page.keyboard.press("Enter")
        expect(page.locator("[data-wizard-cost-row]")).to_have_count(2)
        expect(page.locator("[data-wizard-cost-add]")).to_be_focused()
        expect(page.locator("[data-wizard-cost-count]")).to_contain_text("2 of 3")
        expect(page.locator("[data-review-cost]")).to_have_count(2)
        expect(page.locator("[data-review-costs]")).not_to_contain_text("Life insurance")
        expect(page.locator("[data-review-costs]")).to_contain_text("Administration fee")
        expect(page.locator('input[name="cost_name_2"]')).to_have_value("Administration fee")
        assert _advanced_open(page) is True
        _no_page_overflow(page)

        page.locator("[data-wizard-cost-add]").click()
        expect(page.locator("[data-wizard-cost-row]")).to_have_count(3)
        expect(page.locator('input[name="cost_name_3"]')).to_be_focused()
        page.locator('input[name="cost_name_3"]').fill("Life insurance")
        page.locator('select[name="cost_mode_3"]').select_option("percent")
        page.locator('input[name="cost_rate_percent_3"]').fill("0.25")

        # Back and Next keep every row and the advanced state, and refresh the review.
        page.locator("[data-wizard-back]").click()
        page.wait_for_load_state("networkidle")
        expect(page.locator('[data-loan-wizard="3"]')).to_be_visible()
        page.locator("[data-wizard-next]").click()
        page.wait_for_load_state("networkidle")
        expect(page.locator("[data-wizard-review]")).to_be_visible()
        expect(page.locator("[data-review-cost]")).to_have_count(3)
        expect(page.locator("[data-review-costs]")).to_contain_text("Life insurance")
        expect(page.locator("[data-review-first-installment]")).to_contain_text("1,200.00")
        assert _advanced_open(page) is True

        # Enter in a field uses the save/next default, not an add/remove button.
        page.locator('input[name="cost_name_3"]').focus()
        page.keyboard.press("Enter")
        page.wait_for_url(re.compile(r"/loans/[0-9a-f-]+/settings(?:\?.*)?$"))
        page.wait_for_load_state("networkidle")
        expect(page.locator("[data-loan-settings-page]")).to_be_visible()
        expect(page.locator("[data-cost]")).to_have_count(3)
        expect(page.locator("#costs")).to_contain_text("Property insurance")
        expect(page.locator("#costs")).to_contain_text("Administration fee")
        expect(page.locator("#costs")).to_contain_text("Life insurance")
        _no_page_overflow(page)
        assert page.evaluate("window.__cspViolations") == []
        browser.close()


def test_review_first_wizard_keyboard_polish_and_phone_390(tmp_path: Path) -> None:
    app = _app(tmp_path)
    with live_server(app) as base, sync_playwright() as playwright:
        _setup_users(app)
        with app.state.session_factory.begin() as session:
            user = session.scalars(select(User).where(User.email == "admin@example.com")).one()
            user.locale = "pl"
        browser = playwright.chromium.launch()
        context = browser.new_context(viewport={"width": 390, "height": 844})
        context.add_init_script(VIOLATION_RECORDER)
        page = context.new_page()
        _sign_in(page, base)
        _fill_to_review(page, base, name="Kredyt hipoteczny")
        expect(page.locator("html")).to_have_attribute("lang", "pl")
        expect(page.locator("[data-wizard-review]")).to_contain_text("Podsumowanie")
        expect(page.locator("details[data-wizard-advanced] summary")).to_have_text(
            "Opcje zaawansowane"
        )
        expect(page.locator("[data-wizard-cost-add]")).to_have_text("Dodaj składnik kosztów")
        expect(page.locator("[data-wizard-cost-count]")).to_contain_text("0 z 3")
        _no_page_overflow(page)

        add = page.locator("[data-wizard-cost-add]")
        add.focus()
        page.keyboard.press("Enter")
        expect(page.locator("[data-wizard-cost-row]")).to_have_count(1)
        expect(page.locator('input[name="cost_name_1"]')).to_be_focused()
        expect(page.locator("[data-wizard-cost-count]")).to_contain_text("1 z 3")
        expect(page.locator('[data-wizard-cost-remove="1"]')).to_have_attribute(
            "aria-label", "Usuń składnik kosztów 1"
        )
        expect(page.locator("[data-wizard-costs]")).to_contain_text("Składnik kosztów 1")
        add_box = page.locator("[data-wizard-cost-add]").bounding_box()
        remove_box = page.locator('[data-wizard-cost-remove="1"]').bounding_box()
        assert add_box is not None and remove_box is not None
        assert add_box["height"] >= 43 and remove_box["height"] >= 43
        _no_page_overflow(page)

        page.locator('input[name="cost_name_1"]').fill("Ubezpieczenie")
        page.locator('select[name="cost_mode_1"]').select_option("fixed")
        page.locator('input[name="cost_fixed_amount_1"]').fill("75")
        summary = page.locator("details[data-wizard-advanced] summary")
        summary.focus()
        page.keyboard.press("Enter")
        expect(page.locator("details[data-wizard-advanced]")).to_have_js_property("open", True)
        page.locator('input[name="installment_override"]').fill("1200")
        _no_page_overflow(page)

        page.locator("[data-wizard-cost-add]").click()
        expect(page.locator("[data-wizard-cost-row]")).to_have_count(2)
        expect(page.locator('input[name="cost_name_2"]')).to_be_focused()
        expect(page.locator("[data-wizard-cost-count]")).to_contain_text("2 z 3")
        assert _advanced_open(page) is True
        page.locator('input[name="cost_name_2"]').fill("Prowizja")
        page.locator('select[name="cost_mode_2"]').select_option("percent")
        page.locator('input[name="cost_rate_percent_2"]').fill("0.25")
        _no_page_overflow(page)

        remove_one = page.locator('[data-wizard-cost-remove="1"]')
        remove_one.focus()
        page.keyboard.press("Enter")
        expect(page.locator("[data-wizard-cost-row]")).to_have_count(1)
        expect(page.locator("[data-wizard-cost-add]")).to_be_focused()
        expect(page.locator("[data-wizard-cost-count]")).to_contain_text("1 z 3")
        expect(page.locator("[data-review-cost]")).to_have_count(1)
        expect(page.locator("[data-review-costs]")).to_contain_text("Prowizja")
        expect(page.locator("[data-review-costs]")).not_to_contain_text("Ubezpieczenie")
        assert _advanced_open(page) is True
        _no_page_overflow(page)

        page.locator("[data-wizard-next]").click()
        page.wait_for_url(re.compile(r"/loans/[0-9a-f-]+/settings(?:\?.*)?$"))
        page.wait_for_load_state("networkidle")
        expect(page.locator("[data-loan-settings-page]")).to_be_visible()
        expect(page.locator("[data-cost]")).to_have_count(1)
        expect(page.locator("#costs")).to_contain_text("Prowizja")
        assert page.evaluate("window.__cspViolations") == []
        browser.close()


def test_review_first_wizard_works_without_javascript(tmp_path: Path) -> None:
    app = _app(tmp_path)
    with live_server(app) as base, sync_playwright() as playwright:
        _setup_users(app)
        browser = playwright.chromium.launch()
        context = browser.new_context(
            java_script_enabled=False, viewport={"width": 390, "height": 844}
        )
        page = context.new_page()
        page.goto(f"{base}/login", wait_until="networkidle")
        page.get_by_label("Email").fill("admin@example.com")
        page.get_by_label("Password").fill(PASSWORD)
        page.get_by_role("button", name="Sign in").click()
        page.wait_for_url(f"{base}/")
        _fill_to_review(page, base, name="No-JS mortgage")
        assert _advanced_open(page) is False
        expect(page.locator("[data-wizard-cost-row]")).to_have_count(0)
        expect(page.locator("[data-wizard-cost-count]")).to_contain_text("0 of 3")
        expect(page.locator("[data-review-costs]")).to_contain_text("None")

        # A normal full-page POST adds one row and keeps the review in step.
        page.locator("[data-wizard-cost-add]").click()
        page.wait_for_load_state("networkidle")
        expect(page.locator("[data-wizard-cost-row]")).to_have_count(1)
        expect(page.locator("[data-wizard-cost-count]")).to_contain_text("1 of 3")
        expect(page.locator('input[name="cost_name_1"]')).to_be_focused()
        page.locator('input[name="cost_name_1"]').fill("First fee")
        page.locator('select[name="cost_mode_1"]').select_option("fixed")
        page.locator('input[name="cost_fixed_amount_1"]').fill("75")

        # Native <details> opens without JavaScript and values survive a full-page POST.
        page.locator("details[data-wizard-advanced] summary").click()
        expect(page.locator("details[data-wizard-advanced]")).to_have_js_property("open", True)
        page.locator('input[name="installment_override"]').fill("1,200.00")
        page.locator('select[name="overpayment_mode"]').select_option("fixed_extra")
        page.locator('input[name="overpayment_amount"]').fill("100")
        page.locator("[data-wizard-cost-add]").click()
        page.wait_for_load_state("networkidle")
        expect(page.locator("[data-wizard-cost-row]")).to_have_count(2)
        expect(page.locator("[data-wizard-cost-count]")).to_contain_text("2 of 3")
        expect(page.locator("details[data-wizard-advanced]")).to_have_js_property("open", True)
        expect(page.locator('input[name="cost_name_1"]')).to_have_value("First fee")
        expect(page.locator('input[name="installment_override"]')).to_have_value("1,200.00")
        expect(page.locator("[data-review-first-installment]")).to_contain_text("1,200.00")
        expect(page.locator("[data-review-overpayment]")).to_contain_text(
            "Extra €100.00 each month"
        )
        page.locator('input[name="cost_name_2"]').fill("Second fee")
        page.locator('select[name="cost_mode_2"]').select_option("percent")
        page.locator('input[name="cost_rate_percent_2"]').fill("0.25")
        _no_page_overflow(page)

        # Removal is a full-page POST too; the removed row stays gone after Back/Next.
        page.locator('[data-wizard-cost-remove="1"]').click()
        page.wait_for_load_state("networkidle")
        expect(page.locator("[data-wizard-cost-row]")).to_have_count(1)
        expect(page.locator("[data-wizard-cost-count]")).to_contain_text("1 of 3")
        expect(page.locator("[data-review-costs]")).to_contain_text("Second fee")
        expect(page.locator("[data-review-costs]")).not_to_contain_text("First fee")
        expect(page.locator("details[data-wizard-advanced]")).to_have_js_property("open", True)
        expect(page.locator('input[name="cost_name_1"]')).to_have_value("Second fee")
        _no_page_overflow(page)

        page.locator("[data-wizard-back]").click()
        page.wait_for_load_state("networkidle")
        expect(page.locator('[data-loan-wizard="3"]')).to_be_visible()
        assert page.locator('input[name="cost_name_1"]').input_value() == "Second fee"
        assert page.locator('input[name="installment_override"]').input_value() == "1,200.00"
        assert page.locator('input[name="advanced_open"]').input_value() == "1"
        page.locator("[data-wizard-next]").click()
        page.wait_for_load_state("networkidle")
        expect(page.locator("[data-wizard-review]")).to_be_visible()
        expect(page.locator("[data-review-costs]")).to_contain_text("Second fee")
        expect(page.locator("[data-review-costs]")).not_to_contain_text("First fee")
        expect(page.locator("[data-review-first-installment]")).to_contain_text("1,200.00")
        expect(page.locator("details[data-wizard-advanced]")).to_have_js_property("open", True)
        _no_page_overflow(page)

        # Enter in a field uses the default save button, not Add/Remove.
        page.locator('input[name="cost_name_1"]').focus()
        page.keyboard.press("Enter")
        page.wait_for_url(re.compile(r"/loans/[0-9a-f-]+/settings(?:\?.*)?$"))
        page.wait_for_load_state("networkidle")
        expect(page.locator("[data-loan-settings-page]")).to_be_visible()
        expect(page.locator("[data-cost]")).to_have_count(1)
        expect(page.locator("#costs")).to_contain_text("Second fee")
        _no_page_overflow(page)
        browser.close()
