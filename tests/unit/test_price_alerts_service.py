"""Price alerts consume the existing latest quote pipeline and a durable crossing record."""

from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, date, datetime, time
from decimal import Decimal
from pathlib import Path
from uuid import UUID, uuid4

import pytest

from assetboard.clock import FixedClock
from assetboard.config import Settings
from assetboard.db.models.identity import InstanceSettings, User
from assetboard.db.models.notifications import NotificationPreference
from assetboard.db.repositories.base import NotFound
from assetboard.db.repositories.investments import InstrumentRepository
from assetboard.db.repositories.notifications import (
    EmailDeliveryRepository,
    NotificationPreferenceRepository,
)
from assetboard.domain.price_alerts import AlertQuote, crosses, eligible_quote
from assetboard.services import price_alerts
from assetboard.services.context import Context, DemoRestricted
from assetboard.services.investments import (
    archive_instrument,
    create_asset_class,
    restore_instrument,
    update_instrument,
)
from assetboard.services.price_refresh import _upsert_prices, refresh_provider
from assetboard.services.price_sources import save_provider_config
from assetboard.services.providers.nbp import GOLD_LATEST
from assetboard.services.providers.registry import build_provider_runtime
from tests.fake_provider_http import FakeProviderHttpClient, FakeTime
from tests.tenant.workspace_db import WorkspaceDb, workspace_db

SETTINGS = Settings(
    _env_file=None,
    secret_key="test-key-price-alerts-synthetic-example",
    base_url="https://assetboard.example.test",
    smtp_host="smtp.example.test",
    smtp_from="assetboard@example.test",
)


class QuoteClock(FixedClock):
    def on_day(self, day: int) -> None:
        self._value = datetime(2026, 3, day, 12, tzinfo=UTC)


@pytest.fixture
def db(tmp_path: Path) -> Iterator[WorkspaceDb]:
    for prepared in workspace_db(tmp_path):
        clock = QuoteClock("2026-03-01T12:00:00+00:00")
        prepared.clock = clock
        prepared.factory.kw["info"]["clock"] = clock
        prepared.add_member("owner", "owner")
        prepared.add_member("viewer", "viewer")
        owner = prepared.ctx("owner", "owner")
        viewer = prepared.ctx("viewer", "viewer")
        save_provider_config(prepared.factory, owner, SETTINGS, "nbp", enabled=True)
        with prepared.factory.begin() as session:
            user = session.get(User, viewer.user.id)
            assert user is not None
            user.notification_verified_id = uuid4()
            user.notification_verified_address = user.email
            instance = session.get(InstanceSettings, 1)
            assert instance is not None
            instance.email_notifications_enabled = True
            NotificationPreferenceRepository(session, viewer).add(
                NotificationPreference(
                    user_id=viewer.user.id,
                    enabled=True,
                    mode="digest",
                    digest_time=time(9),
                    default_lead_days=3,
                    notify_due_soon=False,
                    notify_overdue=False,
                    notify_work_logs=False,
                    include_amounts=False,
                )
            )
        yield prepared


def _instrument(db: WorkspaceDb) -> UUID:
    with db.factory.begin() as session:
        return (
            InstrumentRepository(session, db.ctx("owner", "owner"))
            .create(
                name="Synthetic Gold",
                name_key="synthetic gold",
                symbol="XAU",
                type="metal",
                quote_currency="PLN",
                unit_label="g",
                valuation_source="provider",
                provider_key="nbp",
                provider_symbol="XAU",
            )
            .id
        )


def _refresh(
    db: WorkspaceDb, day: int, price: int, *, quote_day: int | None = None, mode: str = "full"
) -> FakeProviderHttpClient:
    clock = db.clock
    assert isinstance(clock, QuoteClock)
    clock.on_day(day)
    fake = FakeProviderHttpClient(
        {
            GOLD_LATEST: json.dumps(
                [{"data": f"2026-03-{quote_day or day:02d}", "cena": price}]
            ).encode()
        }
    )
    time_source = FakeTime()
    runtime = build_provider_runtime(
        SETTINGS, clock, http=fake, sleep=time_source.sleep, monotonic=time_source.monotonic
    )
    refresh_provider(db.factory, db.ctx("owner", "owner"), "nbp", runtime, mode=mode)
    return fake


def _create(
    db: WorkspaceDb,
    viewer: Context,
    instrument_id: UUID,
    *,
    mode: str = "once",
    direction: str = "above",
) -> UUID:
    return price_alerts.create_price_alert(
        db.factory,
        viewer,
        settings=SETTINGS,
        instrument_id=instrument_id,
        threshold=Decimal(150),
        direction=direction,
        mode=mode,
    )


@pytest.mark.parametrize(
    ("direction", "previous", "current", "days", "expected"),
    [
        ("above", 149, 150, 1, True),
        ("below", 151, 150, 1, True),
        ("above", 150, 150, 1, False),
        ("below", 150, 149, 1, False),
        ("above", 149, 150, 0, False),
        ("above", 149, 150, -1, False),
        ("above", 149, 152, 5, True),
        ("above", 149, 152, 6, False),
    ],
)
def test_crossing_is_strictly_directional_newer_and_fresh(
    direction: str, previous: int, current: int, days: int, expected: bool
) -> None:
    assert (
        crosses(
            AlertQuote(date(2026, 3, 10), Decimal(previous)),
            AlertQuote(date(2026, 3, 10 + days), Decimal(current)),
            Decimal(150),
            direction,
        )
        is expected
    )


def test_future_and_stale_quotes_are_ineligible() -> None:
    today = date(2026, 3, 10)
    assert not eligible_quote(AlertQuote(date(2026, 3, 11), Decimal(149)), today)
    assert not eligible_quote(AlertQuote(date(2026, 3, 4), Decimal(149)), today)
    assert eligible_quote(AlertQuote(date(2026, 3, 5), Decimal(149)), today)


def test_unheld_repeat_alert_uses_latest_quotes_only_and_rearms(db: WorkspaceDb) -> None:
    viewer = db.ctx("viewer", "viewer")
    instrument_id = _instrument(db)
    assert _refresh(db, 2, 155).calls == []
    rule_id = _create(db, viewer, instrument_id, mode="repeat", direction="below")

    fake = _refresh(db, 2, 155)
    assert [url for url, _headers in fake.calls] == [GOLD_LATEST]
    _upsert_prices(
        db.factory,
        viewer,
        [(instrument_id, date(2026, 3, 3), Decimal(140), "nbp")],
        overwrite=False,
    )
    with db.factory() as session:
        assert EmailDeliveryRepository(session, viewer).for_alerts(viewer.user.id, [rule_id]) == []
    _refresh(db, 3, 145, quote_day=4)
    _refresh(db, 3, 150)
    _refresh(db, 3, 152)  # correction must not rearm the alert
    _refresh(db, 4, 147)
    _refresh(db, 5, 152)
    _refresh(db, 6, 148)
    _refresh(db, 6, 140, quote_day=5)
    with db.factory() as session:
        deliveries = EmailDeliveryRepository(session, viewer).for_alerts(viewer.user.id, [rule_id])
        assert sorted(
            (job.params["quote_date"], Decimal(job.params["price"])) for job in deliveries
        ) == [
            ("2026-03-03", Decimal(150)),
            ("2026-03-06", Decimal(148)),
        ]


def test_once_holds_same_delivery_until_smtp_accepts(db: WorkspaceDb) -> None:
    viewer = db.ctx("viewer", "viewer")
    instrument_id = _instrument(db)
    rule_id = _create(db, viewer, instrument_id)
    _refresh(db, 2, 151)  # already beyond threshold when the first observation arrives
    _refresh(db, 3, 149)
    _refresh(db, 4, 150)
    with db.factory.begin() as session:
        jobs = EmailDeliveryRepository(session, viewer).for_alerts(viewer.user.id, [rule_id])
        assert len(jobs) == 1
        delivery = jobs[0]
        delivery_id = delivery.id
        delivery.status = "failed"
    _refresh(db, 5, 149)
    _refresh(db, 6, 151)
    price_alerts.retry_price_alert(
        db.factory,
        viewer,
        rule_id,
        delivery_id=delivery_id,
        delivery_status="failed",
        settings=SETTINGS,
    )
    with db.factory.begin() as session:
        jobs = EmailDeliveryRepository(session, viewer).for_alerts(viewer.user.id, [rule_id])
        assert [(job.id, job.status) for job in jobs] == [(delivery_id, "pending")]
        assert price_alerts.delivery_allowed(session, viewer, viewer.user.id, rule_id, delivery_id)
        price_alerts.delivery_sent(session, viewer, viewer.user.id, rule_id, delivery_id)
        jobs[0].status = "sent"
    assert price_alerts.list_price_alerts(db.factory, viewer)[0].state == "completed"
    assert _refresh(db, 7, 149).calls == []


def test_repeat_retry_requires_the_displayed_delivery_and_status(db: WorkspaceDb) -> None:
    viewer = db.ctx("viewer", "viewer")
    rule_id = _create(db, viewer, _instrument(db), mode="repeat")
    _refresh(db, 2, 149)
    _refresh(db, 3, 150)
    with db.factory.begin() as session:
        first = EmailDeliveryRepository(session, viewer).for_alerts(viewer.user.id, [rule_id])[0]
        first.status = "failed"
        first_id = first.id
    seen = price_alerts.list_price_alerts(db.factory, viewer)[0]
    assert seen.delivery_id == first_id and seen.delivery_status == "failed"

    _refresh(db, 4, 149)
    _refresh(db, 5, 151)
    with db.factory.begin() as session:
        jobs = EmailDeliveryRepository(session, viewer).for_alerts(viewer.user.id, [rule_id])
        latest = next(job for job in jobs if job.id != first_id)
        latest.status = "uncertain"
        latest_id = latest.id
    assert price_alerts.list_price_alerts(db.factory, viewer)[0].delivery_id == latest_id

    price_alerts.retry_price_alert(
        db.factory,
        viewer,
        rule_id,
        delivery_id=first_id,
        delivery_status="failed",
        settings=SETTINGS,
    )
    with pytest.raises(price_alerts.PriceAlertError, match="no_retryable_delivery"):
        price_alerts.retry_price_alert(
            db.factory,
            viewer,
            rule_id,
            delivery_id=latest_id,
            delivery_status="failed",
            settings=SETTINGS,
        )
    with db.factory() as session:
        jobs = EmailDeliveryRepository(session, viewer).for_alerts(viewer.user.id, [rule_id])
        assert {job.id: job.status for job in jobs} == {first_id: "pending", latest_id: "uncertain"}


def test_viewer_edits_pause_archive_and_resume_reset_rule_baseline(db: WorkspaceDb) -> None:
    owner = db.ctx("owner", "owner")
    viewer = db.ctx("viewer", "viewer")
    instrument_id = _instrument(db)
    rule_id = _create(db, viewer, instrument_id)
    _refresh(db, 2, 140)
    second_rule = _create(db, viewer, instrument_id)
    with db.factory() as session:
        rule = price_alerts.PriceAlertRepository(session, viewer).get_or_raise(second_rule)
        assert rule.last_price == Decimal(140)
    assert price_alerts.can_create_price_alert(db.factory, viewer, instrument_id)
    assert price_alerts.list_alert_instruments(db.factory, viewer)[0].latest_price == Decimal(140)

    with pytest.raises(NotFound):
        price_alerts.pause_price_alert(db.factory, owner, rule_id)
    assert price_alerts.list_price_alerts(db.factory, owner) == []
    with pytest.raises(DemoRestricted):
        price_alerts.pause_price_alert(
            db.factory, replace(viewer, user=replace(viewer.user, is_demo=True)), rule_id
        )

    price_alerts.pause_price_alert(db.factory, viewer, rule_id)
    price_alerts.resume_price_alert(db.factory, viewer, rule_id)
    price_alerts.update_price_alert(
        db.factory, viewer, second_rule, threshold=Decimal(145), direction="above", mode="repeat"
    )
    _refresh(db, 3, 152)
    with db.factory() as session:
        queue = EmailDeliveryRepository(session, viewer)
        assert queue.for_alerts(viewer.user.id, [rule_id, second_rule]) == []
    archive_instrument(db.factory, owner, instrument_id)
    assert {rule.state for rule in price_alerts.list_price_alerts(db.factory, viewer)} == {
        "suspended"
    }
    restore_instrument(db.factory, owner, instrument_id)
    assert {rule.state for rule in price_alerts.list_price_alerts(db.factory, viewer)} == {"review"}
    price_alerts.delete_price_alert(db.factory, viewer, second_rule)
    assert [rule.id for rule in price_alerts.list_price_alerts(db.factory, viewer)] == [rule_id]


@pytest.mark.parametrize(
    "threshold", [Decimal("NaN"), Decimal("1.234e-20"), Decimal(0), Decimal(-1)]
)
def test_invalid_threshold_is_rejected(db: WorkspaceDb, threshold: Decimal) -> None:
    with pytest.raises(price_alerts.PriceAlertError, match="invalid_threshold"):
        price_alerts.create_price_alert(
            db.factory,
            db.ctx("viewer", "viewer"),
            settings=SETTINGS,
            instrument_id=uuid4(),
            threshold=threshold,
            direction="above",
        )


def test_delivery_suspension_cancels_once_and_requires_a_new_crossing(db: WorkspaceDb) -> None:
    viewer = db.ctx("viewer", "viewer")
    rule_id = _create(db, viewer, _instrument(db))
    _refresh(db, 2, 149)
    _refresh(db, 3, 150)
    with db.factory.begin() as session:
        price_alerts.reset_user_baselines(session, viewer, viewer.user.id)
        preference = NotificationPreferenceRepository(session, viewer).for_user(viewer.user.id)
        assert preference is not None
        preference.enabled = False
    assert _refresh(db, 4, 149).calls == []
    with db.factory.begin() as session:
        preference = NotificationPreferenceRepository(session, viewer).for_user(viewer.user.id)
        assert preference is not None
        preference.enabled = True
    _refresh(db, 4, 150)
    with db.factory() as session:
        jobs = EmailDeliveryRepository(session, viewer).for_alerts(viewer.user.id, [rule_id])
        assert [(job.params["quote_date"], job.status) for job in jobs] == [
            ("2026-03-03", "cancelled")
        ]
    _refresh(db, 5, 147)
    _refresh(db, 6, 150)
    with db.factory() as session:
        jobs = EmailDeliveryRepository(session, viewer).for_alerts(viewer.user.id, [rule_id])
        assert sorted((job.params["quote_date"], job.status) for job in jobs) == [
            ("2026-03-03", "cancelled"),
            ("2026-03-06", "pending"),
        ]


def test_provider_and_currency_change_cancels_the_old_crossing(db: WorkspaceDb) -> None:
    owner = db.ctx("owner", "owner")
    viewer = db.ctx("viewer", "viewer")
    instrument_id = _instrument(db)
    rule_id = _create(db, viewer, instrument_id)
    _refresh(db, 2, 149)
    _refresh(db, 3, 150)
    category = create_asset_class(
        db.factory, owner, name="Synthetic Metals", color="#6a764f", investable=True
    )
    save_provider_config(
        db.factory,
        owner,
        SETTINGS,
        "goldapi",
        enabled=True,
        settings_values={"api_key": "test-key-not-sent-over-network"},
    )
    update_instrument(
        db.factory,
        owner,
        instrument_id,
        name="Synthetic Gold",
        symbol="XAU",
        type="metal",
        quote_currency="USD",
        unit_label="g",
        allocations=[(category.id, 10_000)],
        locale="en",
        provider_key="goldapi",
        provider_symbol="XAU",
    )
    view = price_alerts.list_price_alerts(db.factory, viewer)[0]
    assert (view.state, view.currency, view.delivery_status) == ("review", "PLN", "cancelled")
    assert price_alerts.list_alert_instruments(db.factory, viewer)[0].latest_date is None
    price_alerts.resume_price_alert(db.factory, viewer, rule_id)
    view = price_alerts.list_price_alerts(db.factory, viewer)[0]
    assert (view.state, view.provider, view.currency) == ("baseline", "goldapi", "USD")
