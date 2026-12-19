"""Performance page in Chromium: an undefined XIRR renders a dash with a localized note and
no CSP violations."""

from __future__ import annotations

import os
import socket
import threading
import time
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
import uvicorn
from playwright.sync_api import expect, sync_playwright
from sqlalchemy import select

from assetboard.app import create_app
from assetboard.config import Settings
from assetboard.db.models.identity import User, Workspace
from assetboard.db.models.investments import AssetClass, InvestmentTransaction
from assetboard.services.auth import run_initial_setup
from assetboard.services.context import Context, Role, UserRef, WorkspaceRef
from assetboard.services.investments import create_instrument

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


def _context(app) -> Context:
    with app.state.session_factory() as session:
        user = session.scalars(select(User)).one()
        workspace = session.scalars(select(Workspace)).one()
        return Context(
            user=UserRef(
                id=user.id,
                email=user.email,
                display_name=user.display_name,
                locale=user.locale,
                is_instance_admin=user.is_instance_admin,
            ),
            workspace=WorkspaceRef(
                id=workspace.id,
                name=workspace.name,
                base_currency=workspace.base_currency,
                locale=workspace.locale,
                timezone=workspace.timezone,
                country_code=workspace.country_code,
                taxes_enabled=workspace.taxes_enabled,
            ),
            role=Role.OWNER,
            clock=app.state.clock,
        )


def _seed_cancelling_flows(app) -> None:
    ctx = _context(app)
    with app.state.session_factory() as session:
        asset_class = session.scalars(select(AssetClass)).first()
    assert asset_class is not None
    instrument = create_instrument(
        app.state.session_factory,
        ctx,
        name="Browser ETF",
        symbol="",
        type="etf",
        quote_currency="EUR",
        unit_label="share",
        allocations=[(asset_class.id, 10_000)],
        locale="en",
    )
    today = app.state.clock.today("UTC")
    day = today - timedelta(days=30)
    first = datetime(day.year, day.month, day.day, 12, tzinfo=UTC)
    with app.state.session_factory.begin() as session:
        workspace = session.scalars(select(Workspace)).one()
        for index, kind in enumerate(("buy", "sell")):
            created = first + timedelta(seconds=index)
            session.add(
                InvestmentTransaction(
                    workspace_id=workspace.id,
                    instrument_id=instrument.id,
                    date=day,
                    type=kind,
                    quantity=Decimal("10"),
                    unit_price=Decimal("100"),
                    quote_currency="EUR",
                    fee_minor=0,
                    fx_to_base=Decimal("1"),
                    note="",
                    created_at=created,
                    updated_at=created,
                )
            )


def test_performance_undefined_return_note_in_a_browser(tmp_path: Path) -> None:
    app = create_app(
        Settings(
            _env_file=None,
            data_dir=tmp_path,
            database_url=f"sqlite:///{tmp_path / 'browser.db'}",
            secret_key="test-key-5d364b22dfd4d0ff6f63873",
        )
    )
    listener = socket.socket()
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.bind(("127.0.0.1", 0))
    listener.listen()
    port = listener.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, log_level="error", access_log=False))
    server_thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
    server_thread.start()
    deadline = time.monotonic() + 10
    while not server.started and server_thread.is_alive() and time.monotonic() < deadline:
        threading.Event().wait(0.01)

    try:
        assert server.started
        run_initial_setup(
            app.state.session_factory,
            email="admin@example.com",
            display_name="Browser Admin",
            password=PASSWORD,
            workspace_name="Browser Home",
            settings=app.state.settings,
            clock=app.state.clock,
        )
        _seed_cancelling_flows(app)
        base = f"http://127.0.0.1:{port}"
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            context = browser.new_context(viewport={"width": 1280, "height": 800})
            context.add_init_script(VIOLATION_RECORDER)
            page = context.new_page()
            page.goto(f"{base}/login", wait_until="networkidle")
            page.get_by_label("Email").fill("admin@example.com")
            page.get_by_label("Password").fill(PASSWORD)
            page.get_by_role("button", name="Sign in").click()
            page.wait_for_url(f"{base}/")

            page.goto(f"{base}/investments/performance", wait_until="networkidle")
            note = page.locator("[data-performance-return-note]").first
            expect(note).to_be_visible()
            expect(note).to_contain_text(
                "Return is undefined: there are no net cash flows in this period."
            )
            row = page.locator('[data-performance-period="all"]')
            expect(row).to_contain_text("—")
            expect(row.locator("[data-performance-return-note]")).to_be_visible()
            expect(page.locator('[data-performance-period="all"]')).to_contain_text("Period return")
            assert page.evaluate("window.__cspViolations") == []
            browser.close()
    finally:
        server.should_exit = True
        server_thread.join(timeout=10)
