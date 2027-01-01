"""Member notification settings and price alerts through their normal web entry points."""

from __future__ import annotations

import re
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from httpx import Response

from assetboard.db.models.investments import Instrument
from assetboard.db.models.price_alerts import LatestAlertQuote
from assetboard.db.models.prices import PriceSourceConfig
from assetboard.services import notifications
from assetboard.services.context import Context, Role, UserRef, WorkspaceRef
from tests.conftest import ADMIN_PASSWORD, OwnerApp, WebHarness, mail_link

PAGE = "/notifications"
ALERTS = f"{PAGE}/price-alerts"
VERIFY = f"{PAGE}/verify"
EMAIL_ADMIN = "/admin/settings/email"


def seed_priced_instrument(
    app, workspace_id: UUID, *, name: str = "Gold", available: bool = True
) -> UUID:
    with app.state.session_factory.begin() as session:
        instrument = Instrument(
            workspace_id=workspace_id,
            name=name,
            name_key=name.lower(),
            symbol="XAU",
            type="metal",
            quote_currency="PLN",
            unit_label="g",
            valuation_source="provider" if available else "manual",
            provider_key="nbp" if available else None,
            provider_symbol="XAU" if available else None,
        )
        session.add(instrument)
        session.flush()
        if available:
            session.add(
                PriceSourceConfig(workspace_id=workspace_id, provider_key="nbp", enabled=True)
            )
            session.add(
                LatestAlertQuote(
                    id=instrument.id,
                    workspace_id=workspace_id,
                    date=app.state.clock.today("UTC"),
                    price=Decimal("384.12"),
                )
            )
        return instrument.id


def _alert_form(instrument_id: UUID, **changes: str) -> dict[str, str]:
    return {
        "instrument_id": str(instrument_id),
        "threshold": "399.25",
        "direction": "above",
        "mode": "once",
        **changes,
    }


def _redirected(owner: OwnerApp, response: Response) -> str:
    assert response.status_code == 303, response.text
    return owner.client.get(response.headers["location"]).text


def test_reminders_are_saved_independently_of_email_consent(owner: OwnerApp) -> None:
    owner.set_admin_role("viewer")
    page = owner.client.get(PAGE).text
    assert "data-notifications-link aria-current" in page
    assert page.index('id="email"') < page.index('id="reminders"') < page.index('id="price-alerts"')
    assert owner.web.admin_email not in page
    assert 'aria-checked="false"' in page
    assert "administrator configures the email server" in page
    assert owner.client.post(f"{PAGE}/email", data={"enabled": "1"}).status_code == 403
    _redirected(owner, owner.post(f"{PAGE}/email", {"enabled": "1"}))

    values = {"mode": "per_item", "digest_time": "07:15", "default_lead_days": "5", "enabled": "0"}
    saved = _redirected(owner, owner.post(f"{PAGE}/reminders", values))
    assert "Settings saved." in saved
    assert 'value="per_item" selected' in saved
    assert 'value="07:15"' in saved
    assert 'aria-checked="true"' in saved
    disabled = _redirected(owner, owner.post(f"{PAGE}/email", {"enabled": "0"}))
    assert 'aria-checked="false"' in disabled
    assert 'value="per_item" selected' in disabled


def test_price_alert_shortcut_crud_and_workspace_isolation(owner: OwnerApp) -> None:
    provider_id = seed_priced_instrument(owner.app, owner.home_id)
    manual_id = seed_priced_instrument(
        owner.app, owner.home_id, name="Manual gold", available=False
    )
    owner.set_admin_role("viewer")
    manual = owner.client.get(f"/investments/instruments/{manual_id}").text
    assert "data-instrument-price-alert" not in manual
    detail = owner.client.get(f"/investments/instruments/{provider_id}").text
    assert "data-instrument-price-alert" in detail
    editor = owner.client.get(f"{PAGE}?form=price-alert&instrument_id={provider_id}").text
    assert f'value="{provider_id}"' in editor and "384.12 PLN" in editor
    assert str(manual_id) not in editor
    assert re.search(rf'<option value="{provider_id}"[^>]+ selected>', editor)
    assert 'name="mode" value="once" checked' in editor

    invalid = owner.post(ALERTS, _alert_form(provider_id, threshold="-12"))
    assert invalid.status_code == 422 and "positive price" in invalid.text
    assert 'value="-12"' in invalid.text
    created = _redirected(owner, owner.post(ALERTS, _alert_form(provider_id, threshold="399,25")))
    assert "Price alert created." in created
    assert "Rises to or above 399.25 PLN" in created
    match = re.search(r'data-alert-id="([^"]+)"', created)
    assert match is not None
    alert_id = match.group(1)
    alert_url = f"{ALERTS}/{alert_id}"
    updated = _redirected(
        owner, owner.post(alert_url, _alert_form(provider_id, direction="below", mode="repeat"))
    )
    assert "Falls to or below 399.25 PLN" in updated
    assert "Every crossing" in updated
    paused = _redirected(owner, owner.post(f"{alert_url}/pause"))
    assert 'data-alert-state="paused"' in paused
    resumed = _redirected(owner, owner.post(f"{alert_url}/resume"))
    assert 'data-alert-state="baseline"' in resumed

    other = owner.add_workspace("Other")
    owner.join(owner.admin_id, other, "viewer")
    owner.post("/workspace/switch", {"workspace_id": str(other)})
    assert alert_id not in owner.client.get(PAGE).text
    assert owner.post(f"{alert_url}/delete").status_code == 404
    assert owner.client.get(f"{PAGE}?edit={uuid4()}").status_code == 404
    owner.post("/workspace/switch", {"workspace_id": str(owner.home_id)})
    removed = _redirected(owner, owner.post(f"{alert_url}/delete"))
    assert "Price alert deleted." in removed
    assert "data-no-price-alerts" in removed


def test_admin_smtp_test_and_verification_across_workspaces(web: WebHarness) -> None:
    app = web.mail_app()
    with TestClient(app) as client:
        web.complete_setup(app)
        assert web.sign_in(client).status_code == 303
        owner = OwnerApp(app, client, web)
        assert "SMTP configured" in client.get("/admin/settings").text
        assert client.post(f"{EMAIL_ADMIN}/test").status_code == 403
        tested = owner.post(f"{EMAIL_ADMIN}/test")
        assert tested.status_code == 200 and "email server accepted" in tested.text
        assert app.state.fake_mailer.recipients == [web.admin_email]
        assert owner.post(EMAIL_ADMIN, {"enabled": "on"}).status_code == 200
        assert owner.post(f"{PAGE}/email", {"enabled": "1"}).status_code == 303
        requested = owner.post(f"{VERIFY}/request")
        assert requested.status_code == 303, requested.text
        ctx = Context(
            UserRef(owner.admin_id, web.admin_email, "Admin", "en", True),
            WorkspaceRef(owner.home_id, "Home", "PLN", "en", "UTC", None),
            Role.OWNER,
            app.state.clock,
        )
        notifications.run_workspace(
            app.state.session_factory,
            ctx,
            app.state.clock,
            app.state.settings,
            app.state.fake_mailer,
        )
        link = mail_link(app.state.fake_mailer.sent[-1], prefix=VERIFY)
        token = link.split("token=", 1)[1]
        assert client.get(link).status_code == 200
        assert client.get(link).headers["cache-control"] == "no-store"
        assert client.get(link).headers["referrer-policy"] == "same-origin"
        assert client.get(link).status_code == 200  # GET does not consume the link
        assert client.post(VERIFY, data={"token": token}).status_code == 403

        other = owner.add_workspace("Other")
        owner.join(owner.admin_id, other, "viewer")
        owner.post("/workspace/switch", {"workspace_id": str(other)})
        confirmed = owner.post(VERIFY, {"token": token}, token_from=link)
        assert confirmed.status_code == 200
        assert "Your email address is confirmed." in confirmed.text
        assert client.get(link).status_code == 400
        assert owner.post(VERIFY, {"token": token}).status_code == 400
        other_page = client.get(PAGE).text
        assert "Address confirmed" in other_page and 'aria-checked="false"' in other_page
        owner.post("/workspace/switch", {"workspace_id": str(owner.home_id)})
        home = client.get(PAGE).text
        assert "Address confirmed" in home and 'aria-checked="true"' in home

        user_id = owner.add_user("ordinary-member")
        owner.join(user_id, owner.home_id, "viewer")
        with TestClient(app) as member:
            assert (
                web.sign_in(
                    member,
                    email="ordinary-member@example.com",
                    password=ADMIN_PASSWORD,
                ).status_code
                == 303
            )
            member_token = web.csrf(member.get(PAGE).text)
            assert (
                member.post(f"{EMAIL_ADMIN}/test", data={"csrf_token": member_token}).status_code
                == 403
            )
        assert app.state.fake_mailer.recipients == [web.admin_email, web.admin_email]


@pytest.mark.parametrize("operation", ("test", "enable"))
def test_operator_disable_blocks_admin_email(web: WebHarness, operation: str) -> None:
    app = web.mail_app(notifications_enabled=False)
    with TestClient(app) as client:
        web.complete_setup(app)
        assert web.sign_in(client).status_code == 303
        owner = OwnerApp(app, client, web)
        assert "Disabled by server configuration" in client.get("/admin/settings").text
        result = (
            owner.post(f"{EMAIL_ADMIN}/test")
            if operation == "test"
            else owner.post(EMAIL_ADMIN, {"enabled": "on"})
        )
        assert result.status_code == 400
        assert app.state.fake_mailer.recipients == []


def test_emailed_instrument_link_checks_membership_and_switches_only_on_post(
    owner: OwnerApp,
) -> None:
    other = owner.add_workspace("Investments")
    owner.join(owner.admin_id, other, "viewer")
    instrument = seed_priced_instrument(owner.app, other, name="Workspace gold")
    url = f"{PAGE}/open-instrument"
    params = {"workspace_id": str(other), "instrument_id": str(instrument)}

    confirmation = owner.client.get(url, params=params)
    assert confirmation.status_code == 200 and "data-alert-instrument-link" in confirmation.text
    assert "Open Workspace gold in the Investments workspace." in confirmation.text
    assert "Your notifications for Home" in owner.client.get(PAGE).text
    assert owner.client.post(url, data=params).status_code == 403
    inaccessible = owner.add_workspace("Private")
    assert (
        owner.client.get(url, params=params | {"workspace_id": str(inaccessible)}).status_code
        == 404
    )
    assert owner.post(url, params | {"workspace_id": str(inaccessible)}).status_code == 404
    assert (
        owner.client.get(url, params=params | {"workspace_id": str(owner.home_id)}).status_code
        == 404
    )

    opened = owner.post(url, params)
    assert opened.status_code == 303
    assert opened.headers["location"] == f"/investments/instruments/{instrument}"
    assert owner.client.get(opened.headers["location"]).status_code == 200
    assert "Your notifications for Investments" in owner.client.get(PAGE).text
    active = owner.client.get(url, params=params, follow_redirects=False)
    assert active.status_code == 303 and active.headers["location"] == opened.headers["location"]
