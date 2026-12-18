"""Issue #490 partial FIRE suggestions in Chromium: coverage, copy, preview, CSP and widths."""

from __future__ import annotations

import os
from datetime import date
from pathlib import Path

import pytest
from playwright.sync_api import Page, expect, sync_playwright

from assetboard.app import create_app
from assetboard.config import Settings
from assetboard.db.repositories import CategoryRepository, TransactionRepository
from assetboard.domain.fire import trailing_window
from assetboard.services.auth import run_initial_setup
from assetboard.services.context import Context, Role, UserRef, WorkspaceRef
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


def _context(app, admin, workspace) -> Context:
    return Context(
        user=UserRef(
            id=admin.id,
            email=admin.email,
            display_name=admin.display_name,
            locale="en",
            is_instance_admin=True,
        ),
        workspace=WorkspaceRef(
            id=workspace.id,
            name=workspace.name,
            base_currency=workspace.base_currency,
            locale=workspace.locale,
            timezone=workspace.timezone,
            country_code=workspace.country_code,
        ),
        role=Role.OWNER,
        clock=app.state.clock,
    )


def _months(window) -> list[date]:
    months: list[date] = []
    year, month = window.first_day.year, window.first_day.month
    for _ in range(12):
        months.append(date(year, month, 1))
        month += 1
        if month > 12:
            year, month = year + 1, 1
    return months


def _seed_partial_ledger(app, admin, workspace) -> None:
    ctx = _context(app, admin, workspace)
    today = app.state.clock.today(workspace.timezone)
    months = _months(trailing_window(today))
    with app.state.session_factory.begin() as session:
        income = CategoryRepository(session, ctx).create(
            name="Contractor browser",
            name_key="contractor browser",
            kind="income",
            treatment="regular",
            color="#16a34a",
            sort_order=0,
        )
        expenses = CategoryRepository(session, ctx).create(
            name="Food browser",
            name_key="food browser",
            kind="expense",
            treatment="regular",
            color="#dc2626",
            sort_order=0,
        )
        # Quarterly contractor income: 4 x €15,000 = €60,000 recorded, €180,000 scaled.
        for index in (1, 4, 7, 10):
            TransactionRepository(session, ctx).create(
                direction="income",
                day=months[index],
                amount_minor=1_500_000,
                currency="EUR",
                category_id=income.id,
                description="Synthetic contractor payment",
                description_key="synthetic contractor payment",
                source="manual",
                created_by_user_id=admin.id,
            )
        # Six months of expenses: €6,000 recorded, €12,000 scaled.
        for index in range(6):
            TransactionRepository(session, ctx).create(
                direction="expense",
                day=months[index],
                amount_minor=100_000,
                currency="EUR",
                category_id=expenses.id,
                description="Synthetic food",
                description_key="synthetic food",
                source="manual",
                created_by_user_id=admin.id,
            )


def test_partial_fire_suggestions_in_a_browser(tmp_path: Path) -> None:
    app = create_app(
        Settings(
            _env_file=None,
            data_dir=tmp_path,
            database_url=f"sqlite:///{tmp_path / 'browser.db'}",
            secret_key="test-key-5d364b22dfd4d0ff6f63873",
        )
    )
    with live_server(app) as base:
        admin, workspace = run_initial_setup(
            app.state.session_factory,
            email="admin@example.com",
            display_name="Browser Admin",
            password=PASSWORD,
            workspace_name="Browser Home",
            settings=app.state.settings,
            clock=app.state.clock,
        )
        _seed_partial_ledger(app, admin, workspace)
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            context = browser.new_context(viewport={"width": 1440, "height": 900})
            context.add_init_script(VIOLATION_RECORDER)
            page = context.new_page()
            page.goto(f"{base}/login", wait_until="networkidle")
            page.get_by_label("Email").fill("admin@example.com")
            page.get_by_label("Password").fill(PASSWORD)
            page.get_by_role("button", name="Sign in").click()
            page.wait_for_url(f"{base}/")

            page.goto(f"{base}/fire", wait_until="networkidle")
            page.get_by_label("Birth year").fill("1985")
            page.get_by_label("Horizon age").fill("90")
            page.get_by_label("Income stops at age").fill("55")
            with page.expect_navigation(wait_until="networkidle"):
                page.get_by_role("button", name="Next").click()

            expect(page.locator("[data-fire-wizard]")).to_have_attribute("data-fire-wizard", "2")
            income_card = page.locator('[data-fire-suggestion="income"]')
            expense_card = page.locator('[data-fire-suggestion="expenses"]')
            expect(income_card).to_have_attribute("data-fire-suggestion-coverage", "partial")
            expect(income_card).to_have_attribute("data-fire-suggestion-missing-months", "8")
            expect(income_card.locator("[data-fire-recorded-minor]")).to_have_count(1)
            expect(income_card.locator('[data-fire-recorded-minor="6000000"]')).to_be_visible()
            expect(income_card.locator('[data-suggested-minor="18000000"]')).to_be_visible()
            expect(expense_card).to_have_attribute("data-fire-suggestion-coverage", "partial")
            expect(expense_card).to_have_attribute("data-fire-suggestion-missing-months", "6")
            expect(expense_card.locator('[data-fire-recorded-minor="600000"]')).to_be_visible()
            expect(expense_card.locator('[data-suggested-minor="1200000"]')).to_be_visible()
            for card, field in ((income_card, "income_manual"), (expense_card, "expenses_manual")):
                expect(
                    card.locator(
                        f'[data-use-suggestion="{field}"][data-use-suggestion-basis="recorded"]'
                    )
                ).to_be_visible()
                expect(
                    card.locator(
                        f'[data-use-suggestion="{field}"][data-use-suggestion-basis="scaled"]'
                    )
                ).to_be_visible()
                expect(
                    card.locator(
                        f'[data-use-suggestion="{field}"][data-use-suggestion-basis="recorded"]'
                    )
                ).to_contain_text("Use recorded total as a full year")
                expect(
                    card.locator(
                        f'[data-use-suggestion="{field}"][data-use-suggestion-basis="scaled"]'
                    )
                ).to_contain_text("Use scaled annual estimate")
                expect(card.get_by_text("Use suggested value", exact=False)).to_have_count(0)
            _no_page_overflow(page)
            page.set_viewport_size({"width": 390, "height": 844})
            page.wait_for_timeout(200)
            _no_page_overflow(page)
            for card in (income_card, expense_card):
                for button in card.locator("[data-use-suggestion]").all():
                    box = button.bounding_box()
                    assert box is not None
                    assert box["x"] >= 0 and box["x"] + box["width"] <= 391
            page.set_viewport_size({"width": 1440, "height": 900})

            with page.expect_navigation(wait_until="networkidle"):
                income_card.locator(
                    '[data-use-suggestion="income_manual"][data-use-suggestion-basis="recorded"]'
                ).click()
            assert page.locator('input[name="income_manual"]').input_value() == "60000.00"
            expect(
                page.locator(
                    '[data-fire-suggestion="income"] [data-fire-suggestion-selected="recorded"]'
                )
            ).to_be_visible()
            expect(page.locator('input[name="income_manual_suggestion_basis"]')).to_have_value(
                "recorded"
            )

            with page.expect_navigation(wait_until="networkidle"):
                page.locator(
                    '[data-fire-suggestion="expenses"] '
                    '[data-use-suggestion="expenses_manual"][data-use-suggestion-basis="scaled"]'
                ).click()
            assert page.locator('input[name="expenses_manual"]').input_value() == "12000.00"
            expect(
                page.locator(
                    '[data-fire-suggestion="expenses"] [data-fire-suggestion-selected="scaled"]'
                )
            ).to_be_visible()
            expect(page.locator('input[name="expenses_manual_suggestion_basis"]')).to_have_value(
                "scaled"
            )

            # Save a plan with scaled income and scaled expenses so the edit copy changes both.
            page.locator('input[name="income_manual"]').fill("180000")
            with page.expect_navigation(wait_until="networkidle"):
                page.get_by_role("button", name="Next").click()
            expect(page.locator("[data-fire-wizard]")).to_have_attribute("data-fire-wizard", "3")
            page.locator('input[name="portfolio_manual"]').fill("1000000")
            with page.expect_navigation(wait_until="networkidle"):
                page.get_by_role("button", name="Next").click()
            expect(page.locator("[data-fire-wizard]")).to_have_attribute("data-fire-wizard", "4")
            with page.expect_navigation(wait_until="networkidle"):
                page.locator("[data-fire-create]").click()
            assert "/fire?notice=created" in page.url

            page.goto(f"{base}/fire/edit", wait_until="networkidle")
            page.locator("#amounts > summary").click()
            expect(page.locator('[data-fire-suggestion="income"]')).to_be_visible()
            expect(
                page.locator(
                    '[data-fire-suggestion="income"] [data-fire-suggestion-saved-match="scaled"]'
                )
            ).to_be_visible()
            expect(
                page.locator(
                    '[data-fire-suggestion="expenses"] [data-fire-suggestion-saved-match="scaled"]'
                )
            ).to_be_visible()
            page.set_viewport_size({"width": 390, "height": 844})
            page.wait_for_timeout(200)
            _no_page_overflow(page)
            page.set_viewport_size({"width": 1440, "height": 900})

            page.locator(
                '[data-fire-suggestion="income"] '
                '[data-use-suggestion="income_manual"][data-use-suggestion-basis="recorded"]'
            ).click()
            assert page.locator('input[name="income_manual"]').input_value() == "60000.00"
            page.locator(
                '[data-fire-suggestion="expenses"] '
                '[data-use-suggestion="expenses_manual"][data-use-suggestion-basis="recorded"]'
            ).click()
            assert page.locator('input[name="expenses_manual"]').input_value() == "6000.00"
            expect(page.locator("[data-fire-form]")).to_have_attribute("data-fire-dirty", "1")
            expect(page.locator("[data-fire-dirty-status]")).to_be_visible()
            expect(page.locator("[data-fire-preview-note]")).to_be_visible()
            assert page.url == f"{base}/fire/edit"

            # Leaving discards the unsaved copies: the saved plan still has both scaled amounts.
            page.once("dialog", lambda dialog: dialog.accept())
            page.goto(f"{base}/fire/edit", wait_until="networkidle")
            page.locator("#amounts > summary").click()
            assert page.locator('input[name="income_manual"]').input_value() == "180000.00"
            assert page.locator('input[name="expenses_manual"]').input_value() == "12000.00"
            expect(page.locator("[data-fire-preview-note]")).to_have_count(0)

            assert page.evaluate("window.__cspViolations") == []
            browser.close()
