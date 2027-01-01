"""Confirm the shared price-alert editor works in Chromium without CSP violations."""

from __future__ import annotations

import os
import socket
import threading
import time
from pathlib import Path

import pytest
import uvicorn
from playwright.sync_api import expect, sync_playwright

from assetboard.app import create_app
from assetboard.config import Settings
from assetboard.db.migrate import upgrade_database
from assetboard.services.auth import run_initial_setup
from tests.web.test_notification_routes import seed_priced_instrument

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


def test_price_alert_editor_in_a_browser(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path,
        database_url=f"sqlite:///{tmp_path / 'browser.db'}",
        secret_key="test-key-5d364b22dfd4d0ff6f63873",
    )
    upgrade_database(settings)
    app = create_app(settings)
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
        _, workspace = run_initial_setup(
            app.state.session_factory,
            email="admin@example.com",
            display_name="Browser Admin",
            password=PASSWORD,
            workspace_name="Browser Home",
            settings=app.state.settings,
            clock=app.state.clock,
        )
        instrument_id = seed_priced_instrument(app, workspace.id)
        base = f"http://127.0.0.1:{port}"
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            context = browser.new_context()
            context.add_init_script(VIOLATION_RECORDER)
            page = context.new_page()
            page.goto(f"{base}/login", wait_until="networkidle")
            page.get_by_label("Email").fill("admin@example.com")
            page.get_by_label("Password").fill(PASSWORD)
            page.get_by_role("button", name="Sign in").click()
            page.wait_for_url(f"{base}/")

            page.goto(f"{base}/investments/instruments/{instrument_id}", wait_until="networkidle")
            page.locator("[data-instrument-price-alert]").click()
            form = page.locator("[data-alert-editor]")
            expect(form).to_be_visible()
            expect(form.get_by_label("Instrument")).to_have_value(str(instrument_id))
            expect(form.locator("#alert-quote")).to_contain_text("384.12 PLN")
            form.get_by_label("Price threshold").fill("390.25")
            form.get_by_label("Every crossing").check()
            form.get_by_role("button", name="Create price alert").click()
            alert = page.locator("[data-alert-id]")
            expect(alert).to_contain_text("Rises to or above 390.25 PLN")
            expect(alert).to_contain_text("Every crossing")

            alert.get_by_role("link", name="Edit").click()
            expect(form.get_by_label("Price threshold")).to_have_value("390.25")
            form.get_by_label("Price threshold").fill("399.25")
            form.get_by_role("button", name="Save price alert").click()
            expect(alert).to_contain_text("Rises to or above 399.25 PLN")

            alert.get_by_role("button", name="Delete").click()
            expect(page.locator("#confirm-dialog")).to_contain_text(
                "Delete the price alert for XAU?"
            )
            page.get_by_role("button", name="Continue").click()
            expect(page.locator("[data-no-price-alerts]")).to_be_visible()
            assert page.evaluate("window.__cspViolations") == []
            browser.close()
    finally:
        server.should_exit = True
        server_thread.join(timeout=10)
