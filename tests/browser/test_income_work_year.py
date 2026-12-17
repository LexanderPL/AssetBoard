"""Income work-year totals and the hourly click default in Chromium."""

from __future__ import annotations

import os
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from playwright.sync_api import Page, expect, sync_playwright

from assetboard.app import create_app
from assetboard.config import Settings
from assetboard.db.repositories import CategoryRepository
from assetboard.services import income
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


def _seed_work(app, admin, workspace) -> tuple[str, str]:
    ctx = _context(app, admin, workspace)
    with app.state.session_factory.begin() as session:
        category = CategoryRepository(session, ctx).create(
            name="Contract income",
            name_key="contract income",
            kind="income",
            treatment="regular",
            color="#16a34a",
            sort_order=0,
        )
        category_id = category.id
    days = income.create_source(
        app.state.session_factory,
        ctx,
        name="Client days",
        kind="variable",
        category_id=category_id,
        fixed_minor=None,
        rate_minor=50_000,
        unit_label="day",
        pay_day_value=10,
        pay_lag_months=1,
        expected_mode="manual",
        expected_units_value=None,
        average_months=3,
        active_from=date(2025, 1, 1),
        active_to=None,
    )
    hours = income.create_source(
        app.state.session_factory,
        ctx,
        name="Client hours",
        kind="variable",
        category_id=category_id,
        fixed_minor=None,
        rate_minor=6_000,
        unit_label="hour",
        pay_day_value=10,
        pay_lag_months=1,
        expected_mode="manual",
        expected_units_value=None,
        average_months=3,
        active_from=date(2025, 1, 1),
        active_to=None,
        default_units_per_click=Decimal("7.5"),
    )
    income.log_work(app.state.session_factory, ctx, days, date(2025, 12, 1), Decimal("3"))
    income.log_work(app.state.session_factory, ctx, days, date(2026, 1, 1), Decimal("10"))
    income.log_work(app.state.session_factory, ctx, days, date(2026, 2, 1), Decimal("5.5"))
    income.log_work(app.state.session_factory, ctx, hours, date(2026, 3, 1), Decimal("8"))
    income.log_work(app.state.session_factory, ctx, hours, date(2026, 4, 1), Decimal("7.5"))
    return str(days), str(hours)


def test_income_work_year_and_hourly_click_in_a_browser(tmp_path: Path) -> None:
    app = create_app(
        Settings(
            _env_file=None,
            data_dir=tmp_path,
            database_url=f"sqlite:///{tmp_path / 'browser.db'}",
            secret_key="browser-test-key-income-work-year",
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
        _days, hours = _seed_work(app, admin, workspace)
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

            page.goto(f"{base}/income?year=2026", wait_until="networkidle")
            summary = page.locator("[data-work-year-summary]")
            expect(summary).to_be_visible()
            expect(summary).to_contain_text("Work logged in 2026")
            expect(summary).to_contain_text("15.5 days")
            expect(summary).to_contain_text("15.5 hours")
            expect(summary).to_contain_text("Client days")
            expect(summary).to_contain_text("Client hours")
            expect(page.locator("[data-income-year-total]")).to_have_count(2)
            page.locator("[data-work-year-sources] summary").click()
            expect(page.locator("[data-work-year-source]")).to_have_count(2)
            page.set_viewport_size({"width": 390, "height": 844})
            page.wait_for_timeout(200)
            _no_page_overflow(page)
            page.set_viewport_size({"width": 1440, "height": 900})

            page.goto(f"{base}/income/{hours}/calendar?month=2026-03", wait_until="networkidle")
            expect(page.locator("[data-calendar-click-units]")).to_contain_text(
                "Clicking an unmarked day logs 7.5 hours by default."
            )
            page.locator('[data-day="2026-03-03"]').click()
            expect(page.locator("[data-calendar-total]")).to_contain_text("Month total: 7.5 (hour)")
            assert page.evaluate("window.__cspViolations") == []
            browser.close()
