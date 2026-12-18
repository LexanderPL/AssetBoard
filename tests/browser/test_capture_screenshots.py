"""Smoke test for the documented screenshot generator (F9.7): default seed path and sign-in."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from playwright.sync_api import Browser, expect, sync_playwright
from scripts.capture_screenshots import (
    DEFAULT_EMAIL,
    DEFAULT_PASSWORD,
    DEFAULT_REFERENCE,
    PAGES,
    _capture,
    _seed_instance,
    _sign_in,
    _start_server,
)

pytestmark = pytest.mark.skipif(
    os.environ.get("ASSETBOARD_RUN_BROWSER_TESTS") != "1",
    reason="Set ASSETBOARD_RUN_BROWSER_TESTS=1 to run the Chromium tests",
)


def test_default_seed_signs_in_and_captures(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    output = tmp_path / "screenshots"
    output.mkdir()
    app, port = _seed_instance(data_dir, DEFAULT_REFERENCE)
    assert not (data_dir / "secret_key").exists()
    server, thread = _start_server(app, port)
    base_url = f"http://127.0.0.1:{port}"
    try:
        with sync_playwright() as playwright:
            browser: Browser = playwright.chromium.launch()
            try:
                context = browser.new_context(
                    viewport={"width": 1440, "height": 900},
                    color_scheme="light",
                    device_scale_factor=1,
                    locale="en-US",
                    timezone_id="UTC",
                )
                try:
                    page = context.new_page()
                    _sign_in(
                        page,
                        base_url,
                        demo_login=False,
                        email=DEFAULT_EMAIL,
                        password=DEFAULT_PASSWORD,
                    )
                    expect(page.locator("[data-current-workspace]")).to_have_text("Home")
                    _capture(
                        page,
                        base_url,
                        output,
                        month=DEFAULT_REFERENCE.strftime("%Y-%m"),
                    )
                finally:
                    context.close()
            finally:
                browser.close()
    finally:
        server.should_exit = True
        thread.join(timeout=15)
        assert not thread.is_alive(), "the screenshot server did not stop"

    captured = sorted(path.name for path in output.glob("*.jpg"))
    assert captured == sorted(f"{slug}.jpg" for slug, _template, _title in PAGES)
    assert all((output / name).stat().st_size > 0 for name in captured)
