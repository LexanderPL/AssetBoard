"""Member email preferences, address confirmation and instrument price alerts."""

from __future__ import annotations

from datetime import time
from typing import Annotated
from urllib.parse import urlencode
from uuid import UUID

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from starlette.concurrency import run_in_threadpool
from starlette.responses import RedirectResponse, Response

from assetboard.db.repositories import NotFound
from assetboard.domain.notifications import MAX_LEAD_DAYS
from assetboard.i18n import gettext
from assetboard.i18n.dates import format_day
from assetboard.i18n.numbers import format_quantity_input, parse_amount
from assetboard.services import notifications, price_alerts
from assetboard.services.context import Context
from assetboard.services.notification_links import instrument_link_target
from assetboard.services.notifications import NotificationError, PreferencesInput
from assetboard.services.price_alerts import PriceAlertError
from assetboard.web.context import CurrentContext
from assetboard.web.rendering import render_template, scoped_url
from assetboard.web.security import require_csrf, web_session

router = APIRouter(dependencies=[Depends(require_csrf)])


def _(message: str) -> str:
    """Marks a message for extraction; it is translated when rendered."""
    return message


ERRORS = {
    "invalid_mode": _("Choose one of the available delivery options."),
    "invalid_lead_days": _("Enter a number of days from 0 to 60."),
    "invalid_time": _("Enter a time such as 08:00."),
    "throttled": _("Too many email requests. Try again in a few minutes."),
    "disabled": _("The administrator has turned notifications off on this server."),
    "smtp_unavailable": _("An administrator needs to configure the email server first."),
    "email_unavailable": _("Email delivery is paused. Check the email setup above."),
    "invalid_address": _("Add a valid email address to your account."),
    "invalid_preferences": _("Check the delivery options and try again."),
    "invalid_threshold": _("Enter a positive price within the supported precision."),
    "invalid_direction": _("Choose which direction the price should cross the threshold."),
    "ineligible_instrument": _("Choose an active instrument with an available price provider."),
    "no_retryable_delivery": _("This alert has no delivery to retry."),
    "failed": _("The change could not be saved. Check the form and try again."),
}
NOTICES = {
    "saved": _("Settings saved."),
    "verification_requested": _("Confirmation email requested. Check your inbox."),
    "alert_created": _("Price alert created."),
    "alert_updated": _("Price alert updated."),
    "alert_paused": _("Price alert paused."),
    "alert_resumed": _("Price alert resumed."),
    "alert_retried": _("Price alert delivery queued again."),
    "alert_deleted": _("Price alert deleted."),
}
KINDS = {
    "due_soon": _("Due soon"),
    "overdue": _("Overdue"),
    "work_log": _("Work log"),
    "reminder": _("Reminder"),
    "price_alert": _("Price alert"),
    "verification": _("Address confirmation"),
}
STATUSES = {
    "pending": _("Queued"),
    "sent": _("Sent"),
    "failed": _("Failed"),
    "retry_wait": _("Waiting to retry"),
    "sending": _("Sending"),
    "uncertain": _("Delivery uncertain"),
    "cancelled": _("Cancelled"),
}
ALERT_STATES = {
    "active": _("Watching for a crossing"),
    "waiting": _("Waiting for the next crossing"),
    "baseline": _("Waiting for the first quote"),
    "paused": _("Paused"),
    "review": _("Needs review"),
    "suspended": _("Suspended"),
    "completed": _("Completed"),
}


def _id(value: str) -> UUID:
    try:
        return UUID(value)
    except ValueError:
        raise NotFound from None


def _redirect(request: Request, *, anchor: str = "", **params: str) -> Response:
    target = scoped_url(request, "notifications")
    if params:
        target += "?" + urlencode({"section": anchor, **params})
    if anchor:
        target += "#" + anchor
    return RedirectResponse(target, status_code=303)


async def _form_values(request: Request) -> dict[str, str]:
    return {key: value for key, value in (await request.form()).items() if isinstance(value, str)}


def _preferences(values: dict[str, str]) -> PreferencesInput:
    try:
        digest_time = time.fromisoformat(values.get("digest_time", "") or "08:00")
        if digest_time.tzinfo is not None or digest_time.second or digest_time.microsecond:
            raise ValueError
    except ValueError:
        raise NotificationError("invalid_time") from None
    try:
        lead_days = int(values.get("default_lead_days", "") or "3")
    except ValueError:
        raise NotificationError("invalid_lead_days") from None
    return PreferencesInput(
        mode=values.get("mode", ""),
        digest_time=digest_time,
        default_lead_days=lead_days,
        notify_due_soon=values.get("notify_due_soon") == "1",
        notify_overdue=values.get("notify_overdue") == "1",
        notify_work_logs=values.get("notify_work_logs") == "1",
        include_amounts=values.get("include_amounts") == "1",
    )


def _message(table: dict[str, str], code: str | None, locale: str) -> str | None:
    if not code:
        return None
    message = table.get(code, ERRORS["failed"] if table is ERRORS else None)
    return gettext(message, locale) if message else None


async def _render_notifications(
    request: Request,
    ctx: CurrentContext,
    *,
    alert_values: dict[str, str] | None = None,
    alert_error: str | None = None,
    editing: str | None = None,
) -> Response:
    state = request.app.state

    def load():
        factory = state.session_factory
        return (
            notifications.page(factory, ctx, state.settings),
            price_alerts.list_price_alerts(factory, ctx),
            price_alerts.list_alert_instruments(factory, ctx),
        )

    view, alerts, instruments = await run_in_threadpool(load)
    locale = request.state.locale
    query = request.query_params
    editing = editing if editing is not None else query.get("edit")
    alert = next((row for row in alerts if str(row.id) == editing), None)
    if editing is not None and alert is None:
        raise NotFound
    if alert_values is None:
        alert_values = {
            "instrument_id": str(alert.instrument_id) if alert else query.get("instrument_id", ""),
            "threshold": format_quantity_input(alert.threshold, locale) if alert else "",
            "direction": alert.direction if alert else "above",
            "mode": alert.mode if alert else "once",
        }
    instrument = next(
        (row for row in instruments if str(row.id) == alert_values["instrument_id"]), None
    )
    return render_template(
        request,
        "notifications/index.html",
        context={
            "page": view,
            "error": _message(ERRORS, query.get("error"), locale),
            "notice": _message(NOTICES, query.get("notice"), locale),
            "alerts": alerts,
            "instruments": instruments,
            "instruments_by_id": {row.id: row for row in instruments},
            "alert_editor_open": bool(alert or alert_error or query.get("form") == "price-alert"),
            "alert_editing": alert,
            "alert_instrument": instrument,
            "alert_values": alert_values,
            "alert_error": _message(ERRORS, alert_error, locale),
            "kinds": KINDS,
            "statuses": STATUSES,
            "alert_states": ALERT_STATES,
            "max_lead_days": MAX_LEAD_DAYS,
            "format_day": format_day,
            "format_quantity_input": format_quantity_input,
        },
        status_code=422 if alert_error else 200,
    )


@router.get("/notifications", name="notifications")
async def notifications_page(request: Request, ctx: CurrentContext) -> Response:
    return await _render_notifications(request, ctx)


@router.post("/notifications/email", name="notification_email_consent")
async def email_consent(request: Request, ctx: CurrentContext) -> Response:
    state = request.app.state
    enabled = (await _form_values(request)).get("enabled")
    if enabled not in {"0", "1"}:
        return _redirect(request, anchor="email", error="failed")
    try:
        await run_in_threadpool(
            notifications.set_member_email_enabled,
            state.session_factory,
            ctx,
            state.settings,
            enabled == "1",
        )
    except NotificationError as exc:
        return _redirect(request, anchor="email", error=exc.code)
    return _redirect(request, anchor="email", notice="saved")


@router.post("/notifications/reminders", name="notification_reminders")
async def reminders(request: Request, ctx: CurrentContext) -> Response:
    state = request.app.state
    try:
        preferences = _preferences(await _form_values(request))
        await run_in_threadpool(
            notifications.save_preferences,
            state.session_factory,
            ctx,
            state.settings,
            preferences,
            update_enabled=False,
        )
    except NotificationError as exc:
        return _redirect(request, anchor="reminders", error=exc.code)
    return _redirect(request, anchor="reminders", notice="saved")


@router.post("/notifications/verify/request", name="notification_verification_request")
async def request_verification(request: Request, ctx: CurrentContext) -> Response:
    state = request.app.state
    try:
        await run_in_threadpool(
            notifications.request_verification, state.session_factory, ctx, state.settings
        )
    except NotificationError as exc:
        return _redirect(request, anchor="email", error=exc.code)
    return _redirect(request, anchor="email", notice="verification_requested")


def _verification_page(request: Request, *, token: str = "", confirmed: bool = False) -> Response:
    return render_template(
        request,
        "notifications/verify.html",
        context={"token": token, "confirmed": confirmed},
        status_code=200 if token or confirmed else 400,
    )


@router.get("/notifications/verify", name="notification_verify")
async def verify(request: Request, token: str = "") -> Response:
    actor = web_session(request)
    if actor is None:
        raise HTTPException(status_code=404)
    state = request.app.state
    valid = token and await run_in_threadpool(
        notifications.verification_valid, state.session_factory, actor.user_id, state.clock, token
    )
    return _verification_page(request, token=token if valid else "")


@router.post("/notifications/verify")
async def confirm(request: Request, token: Annotated[str, Form(max_length=256)] = "") -> Response:
    actor = web_session(request)
    if actor is None:
        raise HTTPException(status_code=404)
    state = request.app.state
    try:
        await run_in_threadpool(
            notifications.confirm_verification,
            state.session_factory,
            actor.user_id,
            state.clock,
            token,
        )
    except NotificationError:
        return _verification_page(request)
    return _verification_page(request, confirmed=True)


async def _open_instrument(
    request: Request,
    workspace_id: str,
    instrument_id: str,
    *,
    switch: bool,
) -> Response:
    actor = web_session(request)
    if actor is None:
        raise NotFound
    workspace, instrument = _id(workspace_id), _id(instrument_id)
    state = request.app.state
    target = await run_in_threadpool(
        instrument_link_target,
        state.session_factory,
        actor,
        state.clock,
        workspace,
        instrument,
        switch=switch,
    )
    ctx: Context | None = getattr(request.state, "context", None)
    if switch or (ctx is not None and ctx.workspace.id == workspace):
        return RedirectResponse(
            scoped_url(request, "investments_instrument", instrument_id=str(instrument)),
            status_code=303,
        )
    return render_template(
        request,
        "notifications/open_instrument.html",
        context={
            "target": target,
            "workspace_id": workspace,
            "instrument_id": instrument,
        },
    )


@router.get("/notifications/open-instrument", name="notification_open_instrument")
async def open_instrument(
    request: Request, workspace_id: str = "", instrument_id: str = ""
) -> Response:
    return await _open_instrument(request, workspace_id, instrument_id, switch=False)


@router.post("/notifications/open-instrument")
async def switch_and_open_instrument(
    request: Request,
    workspace_id: Annotated[str, Form()] = "",
    instrument_id: Annotated[str, Form()] = "",
) -> Response:
    return await _open_instrument(request, workspace_id, instrument_id, switch=True)


async def _save_alert(request: Request, ctx: CurrentContext, alert_id: UUID | None) -> Response:
    state = request.app.state
    form = await _form_values(request)
    values = {key: form.get(key, "") for key in ("instrument_id", "threshold", "direction", "mode")}
    try:
        try:
            threshold = parse_amount(values["threshold"], request.state.locale)
        except ValueError:
            raise PriceAlertError("invalid_threshold") from None
        if alert_id is None:
            try:
                instrument_id = UUID(values["instrument_id"])
            except ValueError:
                raise PriceAlertError("ineligible_instrument") from None
            await run_in_threadpool(
                price_alerts.create_price_alert,
                state.session_factory,
                ctx,
                settings=state.settings,
                instrument_id=instrument_id,
                threshold=threshold,
                direction=values["direction"],
                mode=values["mode"],
            )
        else:
            await run_in_threadpool(
                price_alerts.update_price_alert,
                state.session_factory,
                ctx,
                alert_id,
                threshold=threshold,
                direction=values["direction"],
                mode=values["mode"],
            )
    except PriceAlertError as exc:
        return await _render_notifications(
            request,
            ctx,
            alert_values=values,
            alert_error=exc.code,
            editing=str(alert_id) if alert_id is not None else None,
        )
    return _redirect(
        request,
        anchor="price-alerts",
        notice="alert_created" if alert_id is None else "alert_updated",
    )


@router.post("/notifications/price-alerts", name="price_alert_create")
async def create_alert(request: Request, ctx: CurrentContext) -> Response:
    return await _save_alert(request, ctx, None)


@router.post("/notifications/price-alerts/{alert_id}", name="price_alert_update")
async def update_alert(request: Request, ctx: CurrentContext, alert_id: str) -> Response:
    return await _save_alert(request, ctx, _id(alert_id))


@router.post("/notifications/price-alerts/{alert_id}/{action}", name="price_alert_action")
async def alert_action(
    request: Request, ctx: CurrentContext, alert_id: str, action: str
) -> Response:
    state = request.app.state
    identifier = _id(alert_id)
    try:
        match action:
            case "pause":
                await run_in_threadpool(
                    price_alerts.pause_price_alert, state.session_factory, ctx, identifier
                )
            case "resume":
                await run_in_threadpool(
                    price_alerts.resume_price_alert, state.session_factory, ctx, identifier
                )
            case "retry":
                form = await _form_values(request)
                try:
                    delivery_id = UUID(form.get("delivery_id", ""))
                except ValueError:
                    raise PriceAlertError("no_retryable_delivery") from None
                await run_in_threadpool(
                    price_alerts.retry_price_alert,
                    state.session_factory,
                    ctx,
                    identifier,
                    delivery_id=delivery_id,
                    delivery_status=form.get("delivery_status", ""),
                    settings=state.settings,
                )
            case "delete":
                await run_in_threadpool(
                    price_alerts.delete_price_alert, state.session_factory, ctx, identifier
                )
            case _:
                raise NotFound
    except PriceAlertError as exc:
        return _redirect(request, anchor="price-alerts", error=exc.code)
    return _redirect(
        request,
        anchor="price-alerts",
        notice={
            "pause": "alert_paused",
            "resume": "alert_resumed",
            "retry": "alert_retried",
            "delete": "alert_deleted",
        }[action],
    )
