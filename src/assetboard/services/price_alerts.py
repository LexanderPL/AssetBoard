"""Member price alert management and transactional evaluation of latest provider quotes."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, DecimalException
from typing import TYPE_CHECKING
from uuid import UUID

from assetboard.db.engine import run_immediate
from assetboard.db.models.price_alerts import PriceAlert
from assetboard.db.repositories.base import NotFound, WorkspaceScope
from assetboard.db.repositories.investments import InstrumentRepository
from assetboard.db.repositories.notifications import EmailDeliveryRepository
from assetboard.db.repositories.price_alerts import LatestAlertQuoteRepository, PriceAlertRepository
from assetboard.db.repositories.prices import PriceSourceConfigRepository
from assetboard.db.repositories.workspace import CurrentWorkspaceRepository
from assetboard.domain.price_alerts import AlertQuote, crosses, eligible_quote, on_trigger_side
from assetboard.domain.providers import (
    InvalidProviderRate,
    UnsupportedUnit,
    normalize_provider_decimal,
    provider_definition,
    provider_price_to_unit,
    provider_supports_instrument,
)
from assetboard.services.context import (
    Context,
    Role,
    require_not_demo,
    require_role,
    require_role_now,
)

if TYPE_CHECKING:
    from sqlalchemy.orm import Session, sessionmaker

    from assetboard.config import Settings
    from assetboard.db.models.investments import Instrument
    from assetboard.db.models.notifications import EmailDelivery


class PriceAlertError(ValueError):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True, slots=True)
class AlertInstrument:
    id: UUID
    symbol: str | None
    name: str
    currency: str
    provider: str
    latest_date: date | None
    latest_price: Decimal | None


@dataclass(frozen=True, slots=True)
class AlertView:
    id: UUID
    instrument_id: UUID
    symbol: str | None
    name: str
    currency: str
    provider: str
    threshold: Decimal
    direction: str
    mode: str
    state: str
    last_quote_date: date | None
    last_price: Decimal | None
    last_event_date: date | None
    delivery_id: UUID | None
    delivery_status: str | None


def _provider(instrument: Instrument) -> str | None:
    key = instrument.provider_key
    if (
        key is None
        or instrument.archived_at is not None
        or instrument.valuation_source != "provider"
    ):
        return None
    if instrument.type == "currency":
        return None
    definition = provider_definition(key)
    if definition is None or not provider_supports_instrument(
        definition,
        type=instrument.type,
        quote_currency=instrument.quote_currency,
        provider_symbol=instrument.provider_symbol,
    ):
        return None
    try:
        provider_price_to_unit(key, Decimal(1), instrument.unit_label)
    except UnsupportedUnit:
        return None
    return key


def _enabled_providers(session: Session, scope: WorkspaceScope) -> set[str]:
    return {
        row.provider_key
        for row in PriceSourceConfigRepository(session, scope).list()
        if row.enabled
    }


def _state(rule: PriceAlert, instrument: Instrument, providers: set[str], today: date) -> str:
    if rule.status == "completed":
        return "completed"
    if instrument.archived_at is not None:
        return "suspended"
    if rule.status != "enabled":
        return rule.status
    provider = _provider(instrument)
    if provider != rule.provider or instrument.quote_currency != rule.currency:
        return "review"
    if provider not in providers:
        return "suspended"
    baseline = _baseline(rule)
    if baseline is None or not eligible_quote(baseline, today):
        return "baseline"
    return (
        "waiting" if on_trigger_side(baseline.price, rule.threshold, rule.direction) else "active"
    )


def list_price_alerts(factory: sessionmaker[Session], ctx: Context) -> list[AlertView]:
    require_role(ctx, Role.VIEWER)
    today = ctx.clock.today(ctx.workspace.timezone)
    with factory() as session:
        rules = PriceAlertRepository(session, ctx).matching(user_id=ctx.user.id)
        if not rules:
            return []
        instruments = {row.id: row for row in InstrumentRepository(session, ctx).ordered()}
        providers = _enabled_providers(session, ctx)
        deliveries = EmailDeliveryRepository(session, ctx).for_alerts(
            ctx.user.id, [rule.id for rule in rules]
        )
        by_alert: dict[UUID, list[EmailDelivery]] = {}
        for delivery in deliveries:
            if delivery.alert_id is not None:
                by_alert.setdefault(delivery.alert_id, []).append(delivery)
        return [
            _view(
                rule, instruments[rule.instrument_id], providers, today, by_alert.get(rule.id, [])
            )
            for rule in rules
        ]


def _view(
    rule: PriceAlert,
    instrument: Instrument,
    providers: set[str],
    today: date,
    deliveries: list[EmailDelivery],
) -> AlertView:
    job = _latest_delivery(rule, deliveries)
    return AlertView(
        id=rule.id,
        instrument_id=instrument.id,
        symbol=instrument.symbol,
        name=instrument.name,
        currency=rule.currency,
        provider=rule.provider,
        threshold=rule.threshold,
        direction=rule.direction,
        mode=rule.mode,
        state=_state(rule, instrument, providers, today),
        last_quote_date=rule.last_quote_date,
        last_price=rule.last_price,
        last_event_date=date.fromisoformat(job.params["quote_date"]) if job is not None else None,
        delivery_id=job.id if job is not None else None,
        delivery_status=job.status if job is not None else None,
    )


def list_alert_instruments(factory: sessionmaker[Session], ctx: Context) -> list[AlertInstrument]:
    require_role(ctx, Role.VIEWER)
    if ctx.user.is_demo or ctx.workspace.is_demo:
        return []
    with factory() as session:
        instruments = InstrumentRepository(session, ctx).ordered()
        providers = _enabled_providers(session, ctx)
        snapshots = {row.id: row for row in LatestAlertQuoteRepository(session, ctx).list()}
        today = ctx.clock.today(ctx.workspace.timezone)
        return [
            AlertInstrument(
                instrument.id,
                instrument.symbol,
                instrument.name,
                instrument.quote_currency,
                provider,
                quote.date
                if (quote := snapshots.get(instrument.id)) and quote.date <= today
                else None,
                quote.price if quote is not None and quote.date <= today else None,
            )
            for instrument in instruments
            if (provider := _provider(instrument)) is not None and provider in providers
        ]


def can_create_price_alert(
    factory: sessionmaker[Session], ctx: Context, instrument_id: UUID
) -> bool:
    require_role(ctx, Role.VIEWER)
    if ctx.user.is_demo or ctx.workspace.is_demo:
        return False
    with factory() as session:
        instrument = InstrumentRepository(session, ctx).get(instrument_id)
        return (
            instrument is not None
            and (provider := _provider(instrument)) is not None
            and provider in _enabled_providers(session, ctx)
        )


def _validate(threshold: Decimal, direction: str, mode: str) -> Decimal:
    if direction not in {"above", "below"}:
        raise PriceAlertError("invalid_direction")
    if mode not in {"once", "repeat"}:
        raise PriceAlertError("invalid_mode")
    try:
        threshold = normalize_provider_decimal(threshold, positive=True)
    except (DecimalException, InvalidProviderRate) as error:
        raise PriceAlertError("invalid_threshold") from error
    if threshold <= 0:
        raise PriceAlertError("invalid_threshold")
    return threshold


def _write_guard(session: Session, ctx: Context) -> None:
    CurrentWorkspaceRepository(session, ctx).lock(exclusive=False)
    require_role_now(session, ctx, Role.VIEWER)


def _require_write(ctx: Context) -> None:
    require_role(ctx, Role.VIEWER)
    require_not_demo(ctx)


def _available_provider(session: Session, scope: WorkspaceScope, instrument: Instrument) -> str:
    provider = _provider(instrument)
    if provider is None or provider not in _enabled_providers(session, scope):
        raise PriceAlertError("ineligible_instrument")
    return provider


def create_price_alert(
    factory: sessionmaker[Session],
    ctx: Context,
    *,
    settings: Settings,
    instrument_id: UUID,
    threshold: Decimal,
    direction: str,
    mode: str = "once",
) -> UUID:
    from assetboard.services.notifications import email_eligible

    _require_write(ctx)
    threshold = _validate(threshold, direction, mode)

    def write(session: Session) -> UUID:
        _write_guard(session, ctx)
        instrument = InstrumentRepository(session, ctx).get_for_update(instrument_id)
        if instrument is None:
            raise NotFound
        provider = _available_provider(session, ctx, instrument)
        baseline = None
        if email_eligible(session, ctx, ctx.user.id, settings):
            row = LatestAlertQuoteRepository(session, ctx).get(instrument.id)
            if row is not None and eligible_quote(
                AlertQuote(row.date, row.price), ctx.clock.today(ctx.workspace.timezone)
            ):
                baseline = row
        rule = PriceAlertRepository(session, ctx).create(
            user_id=ctx.user.id,
            instrument_id=instrument.id,
            provider=provider,
            currency=instrument.quote_currency,
            threshold=threshold,
            direction=direction,
            mode=mode,
            status="enabled",
            last_quote_date=baseline.date if baseline is not None else None,
            last_price=baseline.price if baseline is not None else None,
        )
        return rule.id

    return run_immediate(factory, write)


def _owned_for_update(
    session: Session, ctx: Context, alert_id: UUID
) -> tuple[PriceAlert, Instrument]:
    rules = PriceAlertRepository(session, ctx)
    row = rules.get(alert_id)
    if row is None or row.user_id != ctx.user.id:
        raise NotFound
    instrument = InstrumentRepository(session, ctx).get_for_update(row.instrument_id)
    if instrument is None:
        raise NotFound
    matching = rules.matching(user_id=ctx.user.id, alert_id=alert_id, lock=True)
    if not matching:
        raise NotFound
    return matching[0], instrument


def _baseline(rule: PriceAlert) -> AlertQuote | None:
    if rule.last_quote_date is None or rule.last_price is None:
        return None
    return AlertQuote(rule.last_quote_date, rule.last_price)


def _clear_baseline(rule: PriceAlert) -> None:
    rule.last_quote_date = None
    rule.last_price = None
    rule.pending_delivery_id = None


def _clear_rule(session: Session, scope: WorkspaceScope, rule: PriceAlert) -> None:
    _clear_baseline(rule)
    EmailDeliveryRepository(session, scope).cancel_for_alert(rule.user_id, rule.id)


def update_price_alert(
    factory: sessionmaker[Session],
    ctx: Context,
    alert_id: UUID,
    *,
    threshold: Decimal,
    direction: str,
    mode: str,
) -> None:
    _require_write(ctx)
    threshold = _validate(threshold, direction, mode)

    def write(session: Session) -> None:
        _write_guard(session, ctx)
        rule, _ = _owned_for_update(session, ctx, alert_id)
        if (rule.threshold, rule.direction, rule.mode) == (threshold, direction, mode):
            return
        _clear_rule(session, ctx, rule)
        rule.threshold = threshold
        rule.direction = direction
        rule.mode = mode
        if rule.status == "completed":
            rule.status = "paused"

    run_immediate(factory, write)


def pause_price_alert(factory: sessionmaker[Session], ctx: Context, alert_id: UUID) -> None:
    _require_write(ctx)

    def write(session: Session) -> None:
        _write_guard(session, ctx)
        rule, _ = _owned_for_update(session, ctx, alert_id)
        if rule.status == "enabled":
            _clear_rule(session, ctx, rule)
            rule.status = "paused"

    run_immediate(factory, write)


def resume_price_alert(factory: sessionmaker[Session], ctx: Context, alert_id: UUID) -> None:
    _require_write(ctx)

    def write(session: Session) -> None:
        _write_guard(session, ctx)
        rule, instrument = _owned_for_update(session, ctx, alert_id)
        if rule.status in {"paused", "review"}:
            provider = _available_provider(session, ctx, instrument)
            _clear_rule(session, ctx, rule)
            rule.provider = provider
            rule.currency = instrument.quote_currency
            rule.status = "enabled"

    run_immediate(factory, write)


def delete_price_alert(factory: sessionmaker[Session], ctx: Context, alert_id: UUID) -> None:
    _require_write(ctx)

    def write(session: Session) -> None:
        _write_guard(session, ctx)
        rule, _ = _owned_for_update(session, ctx, alert_id)
        _clear_rule(session, ctx, rule)
        PriceAlertRepository(session, ctx).delete(rule)

    run_immediate(factory, write)


def _latest_delivery(rule: PriceAlert, deliveries: list[EmailDelivery]) -> EmailDelivery | None:
    if rule.pending_delivery_id is not None:
        return next((row for row in deliveries if row.id == rule.pending_delivery_id), None)
    return max(
        (row for row in deliveries if row.alert_id == rule.id),
        key=lambda row: (row.params["quote_date"], row.created_at, row.id),
        default=None,
    )


def retry_price_alert(
    factory: sessionmaker[Session],
    ctx: Context,
    alert_id: UUID,
    *,
    delivery_id: UUID,
    delivery_status: str,
    settings: Settings,
) -> None:
    from assetboard.services.notifications import email_eligible

    _require_write(ctx)

    def write(session: Session) -> None:
        _write_guard(session, ctx)
        rule, instrument = _owned_for_update(session, ctx, alert_id)
        if rule.status != "enabled" or not _matches_instrument(rule, instrument):
            raise PriceAlertError("no_retryable_delivery")
        if not email_eligible(session, ctx, ctx.user.id, settings):
            raise PriceAlertError("email_unavailable")
        queue = EmailDeliveryRepository(session, ctx)
        if (rule.mode == "once" and rule.pending_delivery_id != delivery_id) or not queue.retry(
            ctx.user.id, rule.id, delivery_id, ctx.clock.now(), expected_status=delivery_status
        ):
            raise PriceAlertError("no_retryable_delivery")

    run_immediate(factory, write)


def reset_user_baselines(session: Session, scope: WorkspaceScope, user_id: UUID) -> None:
    for rule in PriceAlertRepository(session, scope).matching(user_id=user_id, lock=True):
        _clear_rule(session, scope, rule)


def reset_workspace_baselines(session: Session, scope: WorkspaceScope) -> None:
    for rule in PriceAlertRepository(session, scope).matching(lock=True):
        _clear_rule(session, scope, rule)


def instrument_changed(session: Session, scope: WorkspaceScope, instrument_id: UUID) -> None:
    """Invalidate the previous quote and pause rules when instrument terms change."""
    snapshots = LatestAlertQuoteRepository(session, scope)
    if (snapshot := snapshots.get(instrument_id)) is not None:
        snapshots.delete(snapshot)
    for rule in PriceAlertRepository(session, scope).matching(
        instrument_id=instrument_id, lock=True
    ):
        if rule.status != "completed":
            _clear_rule(session, scope, rule)
            rule.status = "review"


def _matches_instrument(rule: PriceAlert, instrument: Instrument) -> bool:
    return rule.provider == _provider(instrument) and rule.currency == instrument.quote_currency


def provider_disabled(session: Session, scope: WorkspaceScope, provider: str) -> None:
    """Stop using a provider's observations and deliveries until it resumes."""
    snapshots = LatestAlertQuoteRepository(session, scope)
    for instrument in InstrumentRepository(session, scope).provider_instruments(provider):
        if (snapshot := snapshots.get(instrument.id)) is not None:
            snapshots.delete(snapshot)
    for rule in PriceAlertRepository(session, scope).matching(enabled_only=True, lock=True):
        if rule.provider == provider:
            _clear_rule(session, scope, rule)


def latest_target_ids(
    session: Session, scope: WorkspaceScope, provider: str, settings: Settings
) -> set[UUID]:
    from assetboard.services.notifications import eligible_users

    owners = eligible_users(session, scope, settings)
    if not owners:
        return set()
    return {
        rule.instrument_id
        for rule in PriceAlertRepository(session, scope).matching(enabled_only=True)
        if rule.provider == provider and rule.user_id in owners and rule.pending_delivery_id is None
    }


def record_latest_quote(
    session: Session,
    scope: WorkspaceScope,
    instrument: Instrument,
    quote: AlertQuote,
    *,
    today: date,
    now: datetime,
    settings: Settings,
) -> None:
    """Store the latest observation and queue any crossing in the quote transaction."""
    from assetboard.services.notifications import eligible_users, queue_email

    if not eligible_quote(quote, today):
        return
    snapshots = LatestAlertQuoteRepository(session, scope)
    saved = snapshots.get(instrument.id)
    if saved is not None and saved.date > quote.date:
        return
    if saved is None:
        snapshots.create(id=instrument.id, date=quote.date, price=quote.price)
    elif saved.date < quote.date:
        saved.date = quote.date
        saved.price = quote.price
    else:
        quote = AlertQuote(saved.date, saved.price)

    rules = PriceAlertRepository(session, scope).matching(
        instrument_id=instrument.id, enabled_only=True, lock=True
    )
    if not rules:
        return
    owners = eligible_users(session, scope, settings)
    for rule in rules:
        if not _matches_instrument(rule, instrument):
            _clear_rule(session, scope, rule)
            rule.status = "review"
        elif rule.user_id not in owners:
            _clear_rule(session, scope, rule)
        elif rule.last_quote_date is None or rule.last_quote_date < quote.date:
            previous = _baseline(rule)
            crossing = (
                rule.pending_delivery_id is None
                and previous is not None
                and eligible_quote(previous, today)
                and crosses(previous, quote, rule.threshold, rule.direction)
            )
            rule.last_quote_date = quote.date
            rule.last_price = quote.price
            if not crossing:
                continue
            delivery = queue_email(
                session,
                scope,
                rule.user_id,
                kind="price_alert",
                dedupe_key=f"price:{rule.id}:{quote.date.isoformat()}",
                params={
                    "instrument": instrument.name,
                    "instrument_id": str(instrument.id),
                    "direction": rule.direction,
                    "threshold": str(rule.threshold),
                    "price": str(quote.price),
                    "currency": rule.currency,
                    "provider": rule.provider,
                    "quote_date": quote.date.isoformat(),
                },
                now=now,
                alert_id=rule.id,
                settings=settings,
            )
            if delivery is not None and rule.mode == "once":
                rule.pending_delivery_id = delivery.id


def delivery_allowed(
    session: Session, scope: WorkspaceScope, user_id: UUID, alert_id: UUID, delivery_id: UUID
) -> bool:
    rule = PriceAlertRepository(session, scope).get(alert_id)
    if rule is None or rule.user_id != user_id or rule.status != "enabled":
        return False
    if rule.mode == "once" and rule.pending_delivery_id != delivery_id:
        return False
    instrument = InstrumentRepository(session, scope).get(rule.instrument_id)
    return (
        instrument is not None
        and _matches_instrument(rule, instrument)
        and rule.provider in _enabled_providers(session, scope)
    )


def delivery_sent(
    session: Session, scope: WorkspaceScope, user_id: UUID, alert_id: UUID, delivery_id: UUID
) -> None:
    for rule in PriceAlertRepository(session, scope).matching(
        user_id=user_id, alert_id=alert_id, lock=True
    ):
        if rule.mode == "once" and rule.pending_delivery_id == delivery_id:
            rule.pending_delivery_id = None
            rule.status = "completed"
