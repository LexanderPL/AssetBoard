"""Instance administration of user accounts (F1.5 part B).

* ``GET /admin/users``: every account, with sign-in methods as labels (never subjects).
* ``GET /admin/users/{id}/{action}`` and ``POST``: one confirm page per action, the action from
  ``ADMIN_ACTIONS`` (activate, deactivate, promote, demote).
* ``GET /admin/users/new`` and ``POST``: create an account with a generated temporary password,
  shown once in the POST response (no redirect, no cookie, no flash, never logged or audited).
  Both answer 404 under ``OIDC_ONLY``.
* ``GET /admin/settings`` and ``POST``: instance settings (pre-release A): who may create a
  workspace, open registration and the opt-in update check (ADR-0023).

Only active instance administrators get these pages (403 otherwise). Account changes and
general instance settings are confirmed through ``web.confirm``.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool
from starlette.responses import Response

from assetboard.db.models.identity import User
from assetboard.domain.backups import validate_retention
from assetboard.domain.identity import (
    InvalidDisplayName,
    InvalidEmail,
    normalize_display_name,
    normalize_email,
)
from assetboard.i18n import gettext, ngettext
from assetboard.i18n.dates import format_day, format_time
from assetboard.services import notifications
from assetboard.services.admin_users import (
    ADMIN_ACTIONS,
    ActionStatus,
    AdminAction,
    BlockingWorkspace,
    NotInstanceAdmin,
    OwnershipBlocked,
    UserRow,
    apply_admin_action,
    deactivation_warning,
    generate_temporary_password,
    get_user,
    list_users,
    record_user_created,
    reset_password_as_admin,
)
from assetboard.services.auth import WebSession, argon2_hash, create_user_with_temporary_password
from assetboard.services.backups import BackupPanel, build_panel
from assetboard.services.demo_mode import (
    DemoStatus,
    delete_demo_instance,
    next_reset_at,
    read_demo_status,
    reset_demo_instance,
)
from assetboard.services.instance_settings import (
    InstanceSettingsView,
    get_settings,
    registration_blocker,
    update_settings,
)
from assetboard.services.notifications import NotificationError
from assetboard.services.profile import ConfirmMethod
from assetboard.web.confirm import Refusal, confirm_only, confirm_view, refusal, run_confirmed
from assetboard.web.errors import BUSY_RETRY_AFTER
from assetboard.web.rendering import render_template, scoped_url
from assetboard.web.security import client_host, require_csrf, web_session

router = APIRouter(dependencies=[Depends(require_csrf)])

FormStr = Annotated[str, Form()]


def _(message: str) -> str:
    """Marks a message for extraction; it is translated when rendered."""
    return message


ACTION_TITLES: dict[str, str] = {
    "activate": _("Activate account"),
    "deactivate": _("Deactivate account"),
    "promote": _("Make instance administrator"),
    "demote": _("Remove instance administrator"),
    "reset_totp": _("Reset two-factor authentication"),
    "reset_password": _("Reset password"),
    "delete": _("Delete account"),
}
ACTION_EXPLANATIONS: dict[str, str] = {
    "activate": _("%(user)s can sign in again."),
    "deactivate": _(
        "%(user)s can no longer sign in, and every session of this account ends now: "
        "password, identity provider and proxy sign-ins alike."
    ),
    "promote": _("%(user)s can manage every account on this instance."),
    "demote": _("%(user)s can no longer manage accounts on this instance."),
    "reset_totp": _(
        "Remove %(user)s's authenticator and recovery codes, end every session, and require "
        "them to enroll again before accessing workspaces that require two-factor authentication."
    ),
    "reset_password": _(
        "Replace %(user)s's password with a temporary password and end all of their sessions."
    ),
    "delete": _(
        "Permanently delete %(user)s. Their workspace memberships, sessions, linked sign-in "
        "methods and personal settings are removed. Audit log entries are kept."
    ),
}
ACTION_RESULTS: dict[str, str] = {
    "done": _("Done."),
    "unchanged": _("Nothing to change: the account is already in that state."),
    "self": _(
        "You cannot deactivate or delete your own account, or remove your own administrator role."
    ),
    "self_totp_reset": _(
        "Use your own account security page to manage your two-factor authentication."
    ),
    "last_admin": _("This is the last active administrator, so this would leave none."),
    "active_user": _("Only a deactivated account can be deleted. Deactivate it first."),
}
DELETE_DONE = _("The account was deleted.")
DELETE_WARNING = _(
    "This action cannot be undone. The account, its memberships, sessions, linked sign-in "
    "methods and personal settings are removed. Audit log entries are kept."
)

# With OIDC_ADMIN_GROUP set, the provider's group decides the role again at each OIDC sign-in
# (``oidc_accounts._sync_admin``), so promote and demote never claim a durable result.
GROUP_DECIDES = _(
    "The identity provider decides this at each sign-in; to change it, change the group there."
)
ROLE_ACTIONS = frozenset({"promote", "demote"})
SECOND_FACTOR_ACTIONS = frozenset({"reset_totp", "delete"})
SETTINGS_RESULTS: dict[str, str] = {
    "done": _("Instance settings saved."),
    "unchanged": _("Nothing to change: the settings already had these values."),
    "registration_needs_mail": _(
        "Open registration needs an email server: set ASSETBOARD_SMTP_HOST first."
    ),
    "registration_oidc_only": _(
        "Open registration is not available while only the identity provider signs people in "
        "(ASSETBOARD_OIDC_ONLY)."
    ),
}
SETTINGS_INVALID = _("Choose a value for each setting.")
EMAIL_ERRORS = {
    "disabled": _("The server configuration has turned off notifications."),
    "email_unavailable": _("Configure SMTP before sending a test email."),
    "smtp_unavailable": _("Configure SMTP before sending a test email."),
    "invalid_address": _("Add a valid email address to your account."),
    "throttled": _("Too many test emails. Try again in a few minutes."),
    "delivery_failed": _("The email server did not accept the test. Check the SMTP configuration."),
    "demo": _("Not available in the demo workspace."),
}
BACKUP_NOTICES = {
    "created": _("Backup created."),
    "failed": _("The backup failed. Check the log for the reason."),
    "unavailable": _("Backups are not available for this database type."),
}
DEMO_RESET_DONE = _("The demo workspace was rebuilt.")
DEMO_RESET_FAILED = _("The demo workspace could not be reset. The previous data was kept.")
DEMO_DELETED = _("The demo workspace and its account were deleted.")
DEMO_NOTHING_TO_DELETE = _("There is no demo workspace to delete.")
CREATE_ERRORS = {
    "email": _("Enter a valid email address."),
    "email_taken": _("An account with this email address already exists."),
    "display_name": _(
        "Enter a display name of 1 to 120 characters, without control or invisible characters."
    ),
}


def _state(request: Request) -> Any:
    return request.app.state


def _t(request: Request, message: str, **values: str) -> str:
    return (
        gettext(message, request.state.locale) % values
        if values
        else gettext(message, request.state.locale)
    )


def _delete_blocked_message(request: Request, count: int) -> str:
    return ngettext(
        "This account is the only owner of %(num)d workspace. Make another member an owner "
        "there first.",
        "This account is the only owner of %(num)d workspaces. Make another member an owner "
        "there first.",
        count,
        request.state.locale,
    ) % {"num": count}


def _blocking_workspace_rows(
    request: Request, workspaces: tuple[BlockingWorkspace, ...]
) -> tuple[dict[str, str | None], ...]:
    """Names plus a settings link only for the workspace already selected in this session."""
    nav = getattr(request.state, "workspace_nav", None)
    current_id = nav.current.id if nav is not None else None
    return tuple(
        {
            "name": workspace.name,
            "href": scoped_url(request, "workspace_settings")
            if workspace.id == current_id
            else None,
        }
        for workspace in workspaces
    )


def _require_admin(request: Request) -> WebSession:
    current = web_session(request)
    if current is None:  # the gate redirects first; this guards direct use
        raise HTTPException(status_code=404)
    if not current.is_instance_admin:
        raise NotInstanceAdmin
    return current


def _group_decides(request: Request, action: str) -> bool:
    return action in ROLE_ACTIONS and _state(request).settings.oidc_admin_group is not None


def _creation_allowed(request: Request) -> None:
    if _state(request).settings.oidc_only:
        raise HTTPException(status_code=404)


def _action(name: str) -> AdminAction:
    if name not in ADMIN_ACTIONS:
        raise HTTPException(status_code=404)
    return name  # type: ignore[return-value]


async def _users_page(
    request: Request,
    current: WebSession,
    *,
    notice: str | None = None,
    error: str | None = None,
    status_code: int = 200,
) -> Response:
    state = _state(request)
    users = await run_in_threadpool(
        lambda: list_users(state.session_factory, actor_id=current.user_id)
    )
    return render_template(
        request,
        "admin/users.html",
        context={
            "users": users,
            "can_create": not state.settings.oidc_only,
            "oidc_only": state.settings.oidc_only,
            "group_decides_admin": state.settings.oidc_admin_group is not None,
            "notice": notice,
            "error": error,
        },
        status_code=status_code,
    )


def _with_retry_after(response: Response, refused: Refusal) -> Response:
    if refused.retry_after is not None:
        response.headers["Retry-After"] = refused.retry_after
    return response


@router.get("/admin/users", name="admin_users")
async def users(request: Request) -> Response:
    return await _users_page(request, _require_admin(request))


# One confirm page per action


async def _target(request: Request, current: WebSession, user_id: str) -> UserRow:
    state = _state(request)
    try:
        target_id = UUID(user_id)
    except ValueError:
        raise HTTPException(status_code=404) from None
    row = await run_in_threadpool(
        lambda: get_user(state.session_factory, actor_id=current.user_id, user_id=target_id)
    )
    if row is None:
        raise HTTPException(status_code=404)
    return row


async def _confirm_page(
    request: Request,
    current: WebSession,
    action: AdminAction | Literal["reset_password"],
    target: UserRow,
    *,
    error: str | None = None,
    status_code: int = 200,
    blocking_workspaces: tuple[BlockingWorkspace, ...] = (),
) -> Response:
    warning_workspaces = ()
    if action == "deactivate":
        warning_workspaces = await run_in_threadpool(
            lambda: deactivation_warning(
                _state(request).session_factory, actor_id=current.user_id, user_id=target.id
            )
        )
    response = render_template(
        request,
        "admin/confirm.html",
        context={
            "action": action,
            "title": _t(request, ACTION_TITLES[action]),
            "explanation": _t(request, ACTION_EXPLANATIONS[action], user=target.email),
            "group_notice": _t(request, GROUP_DECIDES) if _group_decides(request, action) else None,
            "danger": action == "delete",
            "delete_warning": _t(request, DELETE_WARNING) if action == "delete" else None,
            "blocking_workspaces": _blocking_workspace_rows(request, blocking_workspaces),
            "blocking_hint": _t(
                request,
                _(
                    "Open another workspace from the workspace switcher first, "
                    "then manage its members."
                ),
            )
            if blocking_workspaces
            else None,
            "owner_warnings": warning_workspaces,
            "target": target,
            "confirm": await confirm_view(request, current),
            "error": error,
        },
        status_code=status_code,
    )
    if status_code == 503:
        response.headers["Retry-After"] = BUSY_RETRY_AFTER
    return response


async def _password_reset_target(request: Request, current: WebSession, user_id: str) -> UserRow:
    target = await _target(request, current, user_id)
    if target.id == current.user_id or (
        _state(request).settings.oidc_only and "password" not in target.methods
    ):
        raise HTTPException(status_code=404)
    return target


@router.get("/admin/users/{user_id}/reset_password", name="admin_reset_password")
async def password_reset_form(request: Request, user_id: str) -> Response:
    current = _require_admin(request)
    target = await _password_reset_target(request, current, user_id)
    return await _confirm_page(request, current, "reset_password", target)


@router.post("/admin/users/{user_id}/reset_password")
async def password_reset_submit(
    request: Request, user_id: str, confirm_password: FormStr = ""
) -> Response:
    current = _require_admin(request)
    target = await _password_reset_target(request, current, user_id)
    state = _state(request)
    # Use the same bounded hashing as account creation, outside the database write lock.
    password = generate_temporary_password(target.email, target.display_name)
    password_hash = await state.hash_gate.run(lambda: argon2_hash(password))

    def apply(session: Session, actor: User, _method: ConfirmMethod):
        return reset_password_as_admin(
            session,
            actor,
            target.id,
            password=password,
            password_hash=password_hash,
            oidc_only=state.settings.oidc_only,
            clock=state.clock,
            host=client_host(request),
            user_agent=request.headers.get("user-agent"),
        )

    outcome = await run_confirmed(
        request, current, purpose="admin_reset_password", password=confirm_password, action=apply
    )
    if outcome.status != "confirmed" or outcome.value is None:
        refused = refusal(request, outcome)
        page = await _confirm_page(
            request,
            current,
            "reset_password",
            target,
            error=refused.message,
            status_code=refused.status_code,
        )
        return _with_retry_after(page, refused)
    if outcome.value == "not_found":
        raise HTTPException(status_code=404)
    if outcome.value == "target_changed":
        return await _confirm_page(
            request,
            current,
            "reset_password",
            target,
            error=_t(request, _("This account changed. Reload the page and try again.")),
            status_code=409,
        )
    response = render_template(
        request,
        "admin/user_created.html",
        context={
            "email": target.email,
            "display_name": target.display_name,
            "password": password,
            "password_reset": True,
        },
    )
    response.headers["Cache-Control"] = "no-store"
    return response


@router.get("/admin/users/{user_id}/{action}", name="admin_user_action")
async def action_form(request: Request, user_id: str, action: str) -> Response:
    current = _require_admin(request)
    chosen = _action(action)
    return await _confirm_page(request, current, chosen, await _target(request, current, user_id))


@router.post("/admin/users/{user_id}/{action}")
async def action_submit(
    request: Request,
    user_id: str,
    action: str,
    confirm_password: FormStr = "",
    second_factor: FormStr = "",
) -> Response:
    current = _require_admin(request)
    chosen = _action(action)
    target = await _target(request, current, user_id)
    state = _state(request)

    def apply(
        session: Session, actor: User, _method: ConfirmMethod
    ) -> ActionStatus | OwnershipBlocked:
        return apply_admin_action(
            session,
            actor,
            target.id,
            chosen,
            clock=state.clock,
            host=client_host(request),
            user_agent=request.headers.get("user-agent"),
        )

    outcome = await run_confirmed(
        request,
        current,
        purpose=f"admin_{chosen}",
        password=confirm_password,
        second_factor=second_factor if chosen in SECOND_FACTOR_ACTIONS else None,
        action=apply,
    )
    if outcome.status != "confirmed" or outcome.value is None:
        refused = refusal(request, outcome)
        page = await _confirm_page(
            request, current, chosen, target, error=refused.message, status_code=refused.status_code
        )
        return _with_retry_after(page, refused)
    if outcome.value == "not_found":
        raise HTTPException(status_code=404)
    if isinstance(outcome.value, OwnershipBlocked):
        return await _confirm_page(
            request,
            current,
            chosen,
            target,
            error=_delete_blocked_message(request, len(outcome.value.workspaces)),
            status_code=409,
            blocking_workspaces=outcome.value.workspaces,
        )
    message = _t(
        request,
        DELETE_DONE
        if chosen == "delete" and outcome.value == "done"
        else ACTION_RESULTS[outcome.value],
    )
    if outcome.value == "done" and _group_decides(request, chosen):
        message = f"{message} {_t(request, GROUP_DECIDES)}"
    if outcome.value in {"self", "self_totp_reset", "last_admin", "active_user"}:
        return await _confirm_page(request, current, chosen, target, error=message, status_code=409)
    return await _users_page(request, current, notice=message)


# Create an account with a temporary password


async def _new_user_page(
    request: Request,
    current: WebSession,
    *,
    values: dict[str, str] | None = None,
    errors: dict[str, str] | None = None,
    error: str | None = None,
    status_code: int = 200,
) -> Response:
    response = render_template(
        request,
        "admin/user_new.html",
        context={
            "values": values or {"email": "", "display_name": ""},
            "errors": {key: _t(request, message) for key, message in (errors or {}).items()},
            "confirm": await confirm_view(request, current),
            "error": error,
        },
        status_code=status_code,
    )
    if status_code == 503:
        response.headers["Retry-After"] = BUSY_RETRY_AFTER
    return response


@router.get("/admin/users/new", name="admin_user_new")
async def new_user_form(request: Request) -> Response:
    current = _require_admin(request)
    _creation_allowed(request)
    return await _new_user_page(request, current)


@router.post("/admin/users/new")
async def new_user_submit(
    request: Request,
    email: FormStr = "",
    display_name: FormStr = "",
    confirm_password: FormStr = "",
) -> Response:
    current = _require_admin(request)
    _creation_allowed(request)
    state = _state(request)
    values = {"email": email[:400], "display_name": display_name[:400]}
    errors: dict[str, str] = {}
    try:
        clean_email = normalize_email(email)
    except InvalidEmail:
        errors["email"] = CREATE_ERRORS["email"]
        clean_email = ""
    try:
        clean_name = normalize_display_name(display_name)
    except InvalidDisplayName:
        errors["display_name"] = CREATE_ERRORS["display_name"]
        clean_name = ""
    if errors:
        return await _new_user_page(request, current, values=values, errors=errors, status_code=400)

    # Generated and hashed outside the write transaction; shown once below, kept nowhere.
    password = generate_temporary_password(clean_email, clean_name)
    # Through the hash gate like every other hash (a full gate is the usual 503).
    password_hash = await state.hash_gate.run(lambda: argon2_hash(password))

    def create(session: Session, actor: User, _method: ConfirmMethod) -> str:
        if not actor.is_active or not actor.is_instance_admin:
            raise NotInstanceAdmin
        if session.scalar(select(User.id).where(User.email == clean_email)) is not None:
            return "email_taken"
        try:
            with session.begin_nested():
                user = create_user_with_temporary_password(
                    session,
                    email=clean_email,
                    display_name=clean_name,
                    password=password,
                    password_hash=password_hash,
                    settings=state.settings,
                )
                session.flush()
        except IntegrityError:
            return "email_taken"
        record_user_created(
            session,
            actor,
            user,
            clock=state.clock,
            host=client_host(request),
            user_agent=request.headers.get("user-agent"),
        )
        return "created"

    outcome = await run_confirmed(
        request, current, purpose="admin_create_user", password=confirm_password, action=create
    )
    if outcome.status != "confirmed" or outcome.value is None:
        refused = refusal(request, outcome)
        page = await _new_user_page(
            request, current, values=values, error=refused.message, status_code=refused.status_code
        )
        return _with_retry_after(page, refused)
    if outcome.value == "email_taken":
        return await _new_user_page(
            request,
            current,
            values=values,
            errors={"email": CREATE_ERRORS["email_taken"]},
            status_code=409,
        )
    # The only place the temporary password ever appears. Every page is Cache-Control:
    # no-store (security headers); it is set here as well so this never depends on that.
    response = render_template(
        request,
        "admin/user_created.html",
        context={"email": clean_email, "display_name": clean_name, "password": password},
    )
    response.headers["Cache-Control"] = "no-store"
    return response


# Instance settings (pre-release A)


def _demo_time_text(moment: datetime, *, zone: str, locale: str) -> str:
    local = moment.astimezone(ZoneInfo(zone))
    return f"{format_day(local.date(), locale)} {format_time(local.strftime('%H:%M'), locale)}"


def _demo_panel_context(
    request: Request, status: DemoStatus | None, settings: Any, now: datetime
) -> dict[str, object]:
    locale = request.state.locale
    zone = settings.demo_timezone
    last_reset = (
        _demo_time_text(status.last_reset_at, zone=zone, locale=locale)
        if status is not None and status.last_reset_at is not None
        else None
    )
    next_reset = (
        _demo_time_text(next_reset_at(settings, now), zone=zone, locale=locale)
        if settings.demo_enabled
        else None
    )
    return {
        "demo_configured": settings.demo_enabled,
        "demo_status": status,
        "demo_last_reset_at": last_reset,
        "demo_next_reset_at": next_reset,
        "demo_workspace_exists": status is not None and status.workspace_id is not None,
    }


async def _settings_page(
    request: Request,
    current: WebSession,
    *,
    wanted: tuple[bool, bool, bool] | None = None,
    wanted_retention: tuple[int, int, int] | None = None,
    notice: str | None = None,
    backup_notice: str | None = None,
    backup_notice_tone: str = "success",
    email_notice: str | None = None,
    email_error: str | None = None,
    error: str | None = None,
    status_code: int = 200,
) -> Response:
    state = _state(request)
    stored = await run_in_threadpool(get_settings, state.session_factory)
    demo_status = await run_in_threadpool(
        lambda: read_demo_status(state.session_factory, clock=state.clock)
    )
    allow_workspace_creation, allow_registration, check_for_updates = wanted or (
        stored.allow_workspace_creation,
        stored.allow_registration,
        stored.check_for_updates,
    )
    daily, weekly, monthly = wanted_retention or (
        stored.backup_daily_retention,
        stored.backup_weekly_retention,
        stored.backup_monthly_retention,
    )
    panel: BackupPanel = await run_in_threadpool(
        build_panel, state.session_factory, state.settings, state.clock
    )
    blocker = registration_blocker(state.settings)
    email_status = await run_in_threadpool(
        notifications.admin_email_status, state.session_factory, current.user_id, state.settings
    )
    response = render_template(
        request,
        "admin/settings.html",
        context={
            "allow_workspace_creation": allow_workspace_creation,
            "allow_registration": allow_registration,
            "check_for_updates": check_for_updates,
            "backup_daily_retention": daily,
            "backup_weekly_retention": weekly,
            "backup_monthly_retention": monthly,
            "backup_panel": panel,
            "email_status": email_status,
            "email_notice": email_notice,
            "email_error": email_error,
            # Turning registration on is impossible; turning it off stays possible.
            "registration_locked": blocker is not None and not stored.allow_registration,
            "registration_blocker": _t(request, SETTINGS_RESULTS[blocker]) if blocker else None,
            "confirm": await confirm_view(request, current),
            "notice": notice,
            "backup_notice": backup_notice,
            "backup_notice_tone": backup_notice_tone,
            "error": error,
            **_demo_panel_context(request, demo_status, state.settings, state.clock.now()),
        },
        status_code=status_code,
    )
    if status_code == 503:
        response.headers["Retry-After"] = BUSY_RETRY_AFTER
    return response


@router.get("/admin/settings", name="admin_settings")
async def settings_form(request: Request) -> Response:
    notice_key = request.query_params.get("backup", "")
    notice = _t(request, BACKUP_NOTICES[notice_key]) if notice_key in BACKUP_NOTICES else None
    tone = {"created": "success", "failed": "danger", "unavailable": "warning"}.get(
        notice_key, "success"
    )
    return await _settings_page(
        request, _require_admin(request), backup_notice=notice, backup_notice_tone=tone
    )


@router.post("/admin/settings/email", name="admin_notification_email")
async def notification_email(request: Request, enabled: FormStr = "") -> Response:
    current = _require_admin(request)
    state = _state(request)
    if enabled not in {"on", "off"}:
        return await _settings_page(
            request, current, email_error=_t(request, SETTINGS_INVALID), status_code=400
        )
    try:
        await run_in_threadpool(
            notifications.set_email_enabled,
            state.session_factory,
            current.user_id,
            state.clock,
            state.settings,
            enabled == "on",
        )
    except NotificationError as exc:
        message = EMAIL_ERRORS.get(exc.code, _("Email notification settings could not be saved."))
        return await _settings_page(
            request, current, email_error=_t(request, message), status_code=400
        )
    return await _settings_page(request, current, email_notice=_t(request, _("Settings saved.")))


@router.post("/admin/settings/email/test", name="admin_notification_test")
async def notification_test(request: Request) -> Response:
    current = _require_admin(request)
    state = _state(request)
    try:
        await run_in_threadpool(
            notifications.send_admin_test,
            state.session_factory,
            current.user_id,
            state.clock,
            state.settings,
            state.notification_mailer,
        )
    except NotificationError as exc:
        message = EMAIL_ERRORS.get(exc.code, EMAIL_ERRORS["delivery_failed"])
        return await _settings_page(
            request, current, email_error=_t(request, message), status_code=400
        )
    return await _settings_page(
        request, current, email_notice=_t(request, _("The email server accepted the test email."))
    )


def _retention_values(
    stored: InstanceSettingsView,
    daily: str,
    weekly: str,
    monthly: str,
) -> tuple[int, int, int] | None:
    """Submitted retention counts; a blank field keeps the stored value (older forms)."""
    current = (
        stored.backup_daily_retention,
        stored.backup_weekly_retention,
        stored.backup_monthly_retention,
    )
    values: list[int] = []
    for raw, fallback in zip((daily, weekly, monthly), current, strict=True):
        if not raw.strip():
            values.append(fallback)
            continue
        try:
            values.append(validate_retention(int(raw, 10)))
        except (TypeError, ValueError):
            return None
    if sum(values) == 0:
        # Keeping no bucket at all would delete the backup that was just made.
        return None
    return values[0], values[1], values[2]


@router.post("/admin/settings")
async def settings_submit(
    request: Request,
    allow_workspace_creation: FormStr = "",
    allow_registration: FormStr = "",
    check_for_updates: FormStr = "",
    backup_daily_retention: FormStr = "",
    backup_weekly_retention: FormStr = "",
    backup_monthly_retention: FormStr = "",
    confirm_password: FormStr = "",
) -> Response:
    current = _require_admin(request)
    if (
        allow_workspace_creation not in {"on", "off"}
        or allow_registration not in {"on", "off"}
        or check_for_updates not in {"", "on"}  # a checkbox: absent when unticked
    ):
        return await _settings_page(
            request, current, error=_t(request, SETTINGS_INVALID), status_code=400
        )
    wanted = (
        allow_workspace_creation == "on",
        allow_registration == "on",
        check_for_updates == "on",
    )
    state = _state(request)
    stored = await run_in_threadpool(get_settings, state.session_factory)
    retention = _retention_values(
        stored,
        backup_daily_retention,
        backup_weekly_retention,
        backup_monthly_retention,
    )
    if retention is None:
        return await _settings_page(
            request, current, wanted=wanted, error=_t(request, SETTINGS_INVALID), status_code=400
        )
    was_checking = stored.check_for_updates

    def apply(session: Session, actor: User, _method: ConfirmMethod) -> str:
        return update_settings(
            session,
            actor,
            allow_workspace_creation=wanted[0],
            allow_registration=wanted[1],
            check_for_updates=wanted[2],
            backup_daily_retention=retention[0],
            backup_weekly_retention=retention[1],
            backup_monthly_retention=retention[2],
            settings=state.settings,
            clock=state.clock,
            host=client_host(request),
            user_agent=request.headers.get("user-agent"),
        )

    outcome = await run_confirmed(
        request, current, purpose="admin_settings", password=confirm_password, action=apply
    )
    if outcome.status != "confirmed" or outcome.value is None:
        refused = refusal(request, outcome)
        page = await _settings_page(
            request,
            current,
            wanted=wanted,
            wanted_retention=retention,
            error=refused.message,
            status_code=refused.status_code,
        )
        return _with_retry_after(page, refused)
    if outcome.value in {"registration_needs_mail", "registration_oidc_only"}:
        return await _settings_page(
            request,
            current,
            wanted=wanted,
            wanted_retention=retention,
            error=_t(request, SETTINGS_RESULTS[outcome.value]),
            status_code=400,
        )
    if outcome.value == "done" and wanted[2] and not was_checking:
        # Just turned on: check shortly instead of waiting for the hourly look (ADR-0023).
        jobs = getattr(state, "recurring_jobs", None)
        if jobs is not None:
            jobs.request_update_check()
    return await _settings_page(
        request, current, notice=_t(request, SETTINGS_RESULTS[outcome.value])
    )


# Demo mode panel (F9.11b)


@router.post("/admin/settings/demo/reset", name="admin_demo_reset")
async def demo_reset_now(request: Request, confirm_password: FormStr = "") -> Response:
    current = _require_admin(request)
    state = _state(request)
    if not state.settings.demo_enabled:
        raise HTTPException(status_code=404)
    outcome = await confirm_only(request, current, purpose="demo_reset", password=confirm_password)
    if outcome.status != "confirmed":
        refused = refusal(request, outcome)
        page = await _settings_page(
            request, current, error=refused.message, status_code=refused.status_code
        )
        return _with_retry_after(page, refused)
    result = await run_in_threadpool(
        reset_demo_instance,
        state.session_factory,
        state.settings,
        state.clock,
        state.settings.data_dir,
        reason="manual",
        actor_id=current.user_id,
        host=client_host(request),
        user_agent=request.headers.get("user-agent"),
    )
    if result.ok:
        return await _settings_page(request, current, notice=_t(request, DEMO_RESET_DONE))
    return await _settings_page(
        request, current, error=_t(request, DEMO_RESET_FAILED), status_code=409
    )


@router.post("/admin/settings/demo/delete", name="admin_demo_delete")
async def demo_delete(request: Request, confirm_password: FormStr = "") -> Response:
    current = _require_admin(request)
    state = _state(request)
    if state.settings.demo_enabled:
        # Delete is only offered while demo mode is off; reset is the on-mode action.
        raise HTTPException(status_code=404)
    outcome = await confirm_only(request, current, purpose="demo_delete", password=confirm_password)
    if outcome.status != "confirmed":
        refused = refusal(request, outcome)
        page = await _settings_page(
            request, current, error=refused.message, status_code=refused.status_code
        )
        return _with_retry_after(page, refused)
    deleted = await run_in_threadpool(
        delete_demo_instance,
        state.session_factory,
        state.clock,
        actor_id=current.user_id,
        host=client_host(request),
        user_agent=request.headers.get("user-agent"),
    )
    if deleted:
        return await _settings_page(request, current, notice=_t(request, DEMO_DELETED))
    return await _settings_page(request, current, notice=_t(request, DEMO_NOTHING_TO_DELETE))
