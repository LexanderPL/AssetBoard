"""Member email settings, reminder scheduling and durable SMTP deliveries."""

from __future__ import annotations

import hashlib
import logging
import secrets
from collections import Counter
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session, sessionmaker

from assetboard.clock import Clock
from assetboard.config import Settings
from assetboard.db.engine import immediate_transaction
from assetboard.db.models.identity import InstanceSettings, User
from assetboard.db.models.notifications import EmailDelivery, NotificationPreference, ReminderSlot
from assetboard.db.repositories.base import WorkspaceScope
from assetboard.db.repositories.income import IncomeSourceRepository, WorkLogRepository
from assetboard.db.repositories.membership import MembershipRepository
from assetboard.db.repositories.notifications import (
    EmailDeliveryRepository,
    NotificationPreferenceRepository,
    ReminderSlotRepository,
)
from assetboard.db.repositories.scheduled import (
    RecurringWorkspaceReader,
    ScheduledOccurrenceRepository,
)
from assetboard.db.repositories.user_memberships import UserMembershipReader
from assetboard.db.repositories.workspace import CurrentWorkspaceRepository
from assetboard.domain.money import Money
from assetboard.domain.notifications import (
    DEFAULT_DIGEST_TIME,
    DEFAULT_LEAD_DAYS,
    MAX_LEAD_DAYS,
    ChannelRules,
    DeliveryMode,
    LogStatus,
    PendingOccurrence,
    WorkSource,
    batches,
    channel_is_due,
    plan_reminders,
)
from assetboard.i18n import gettext
from assetboard.i18n.dates import format_day
from assetboard.i18n.locale import normalize_locale
from assetboard.i18n.numbers import format_quantity_input
from assetboard.services.auth import count_limited_attempt, record_auth_event
from assetboard.services.context import (
    Context,
    DemoRestricted,
    Role,
    require_not_demo,
    require_role,
    require_role_now,
)
from assetboard.services.mail import Mailer, MailJob, is_deliverable, send_now, send_tracked
from assetboard.services.notification_messages import backup_failure_message, reminder_message
from assetboard.services.secret_box import decrypt_secret, encrypt_secret

logger = logging.getLogger(__name__)

VERIFY_TTL = timedelta(hours=1)
RATE_WINDOW = timedelta(minutes=10)
RATE_LIMIT = 5
STALE_CLAIM = timedelta(minutes=10)
RETENTION_DAYS = 60
VERIFY_PURPOSE = "notification-verify"
RETRY_DELAYS = (timedelta(minutes=1), timedelta(minutes=5), timedelta(minutes=30))
MAX_JOBS_PER_TICK = 100


def _(message: str) -> str:
    """Marks a message for extraction."""
    return message


class NotificationError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True, slots=True)
class PreferencesInput:
    enabled: bool = False
    mode: str = "digest"
    digest_time: time = DEFAULT_DIGEST_TIME
    default_lead_days: int = DEFAULT_LEAD_DAYS
    notify_due_soon: bool = True
    notify_overdue: bool = True
    notify_work_logs: bool = True
    include_amounts: bool = False


@dataclass(frozen=True, slots=True)
class LogView:
    kind: str
    status: str
    created_at: datetime
    error: str | None


@dataclass(frozen=True, slots=True)
class NotificationsPage:
    email_address: str
    email_verified: bool
    delivery_available: bool
    preferences: PreferencesInput
    needs_review: bool
    log: list[LogView]
    preferences_prefilled: bool
    smtp_available: bool
    operator_allowed: bool
    instance_enabled: bool


@dataclass(frozen=True, slots=True)
class AdminEmailStatus:
    enabled: bool
    smtp_available: bool
    email_address: str
    operator_allowed: bool


@dataclass(frozen=True, slots=True)
class _Workspace:
    id: UUID


@dataclass(frozen=True, slots=True)
class _Scope:
    workspace: _Workspace


def _instance_enabled(session: Session) -> bool:
    row = session.get(InstanceSettings, 1)
    return bool(row and row.email_notifications_enabled)


def _mail_available(session: Session, settings: Settings) -> bool:
    return settings.notifications_enabled and settings.mail_enabled and _instance_enabled(session)


def _check_available(session: Session, settings: Settings) -> None:
    if not settings.notifications_enabled or not _instance_enabled(session):
        raise NotificationError("disabled")
    if not settings.mail_enabled:
        raise NotificationError("smtp_unavailable")


def _mask(email: str) -> str:
    if not is_deliverable(email):
        return ""
    local, _, domain = email.rpartition("@")
    return f"{local[:1]}•••@{domain}"


def _verified(user: User) -> UUID | None:
    if user.notification_verified_address == user.email:
        return user.notification_verified_id
    return None


def _active_user(session: Session, actor_id: UUID, *, lock: bool = False) -> User:
    user = session.get(User, actor_id, with_for_update=lock or None)
    if user is None or not user.is_active:
        raise NotificationError("permission_denied")
    if user.is_demo:
        raise DemoRestricted
    return user


def _admin_user(session: Session, actor_id: UUID, *, lock: bool = False) -> User:
    user = _active_user(session, actor_id, lock=lock)
    if not user.is_instance_admin:
        raise NotificationError("permission_denied")
    return user


def _preferences(row: NotificationPreference | None) -> PreferencesInput:
    if row is None:
        return PreferencesInput()
    return PreferencesInput(
        row.enabled,
        row.mode,
        row.digest_time,
        row.default_lead_days,
        row.notify_due_soon,
        row.notify_overdue,
        row.notify_work_logs,
        row.include_amounts,
    )


def page(factory: sessionmaker[Session], ctx: Context, settings: Settings) -> NotificationsPage:
    require_role(ctx, Role.VIEWER)
    with factory() as session:
        require_role_now(session, ctx, Role.VIEWER)
        user = session.get(User, ctx.user.id)
        assert user is not None
        row = NotificationPreferenceRepository(session, ctx).for_user(user.id)
        logs = EmailDeliveryRepository(session, ctx).recent(user.id, 20)
        return NotificationsPage(
            _mask(user.email),
            _verified(user) is not None,
            _mail_available(session, settings) and not (ctx.workspace.is_demo or user.is_demo),
            _preferences(row),
            bool(row and row.migration_notice),
            [LogView(entry.kind, entry.status, entry.created_at, entry.error) for entry in logs],
            bool(row and row.migration_notice == "prefilled"),
            settings.mail_enabled,
            settings.notifications_enabled,
            _instance_enabled(session),
        )


def _save(
    factory: sessionmaker[Session],
    ctx: Context,
    settings: Settings,
    *,
    preferences: PreferencesInput | None,
    consent: bool | None,
) -> None:
    require_role(ctx, Role.VIEWER)
    require_not_demo(ctx)
    if preferences is not None:
        if preferences.mode not in (DeliveryMode.DIGEST, DeliveryMode.PER_ITEM) or not (
            0 <= preferences.default_lead_days <= MAX_LEAD_DAYS
        ):
            raise NotificationError("invalid_preferences")
        if preferences.digest_time.tzinfo is not None:
            raise NotificationError("invalid_preferences")

    with immediate_transaction(factory) as session:
        CurrentWorkspaceRepository(session, ctx).lock(exclusive=True)
        require_role_now(session, ctx, Role.VIEWER)
        user = _active_user(session, ctx.user.id)
        repository = NotificationPreferenceRepository(session, ctx)
        row = repository.for_user(user.id)
        old = _preferences(row)
        values = asdict(preferences if preferences is not None else old)
        values["enabled"] = old.enabled if consent is None else consent
        jobs = EmailDeliveryRepository(session, ctx)
        if values["enabled"] != old.enabled:
            if values["enabled"] and not settings.notifications_enabled:
                raise NotificationError("disabled")
            # Imported lazily to keep the price-alert quote pipeline free of import cycles.
            from assetboard.services.price_alerts import reset_user_baselines

            reset_user_baselines(session, ctx, user.id)
            if not values["enabled"]:
                jobs.cancel_pending(user_id=user.id)
        elif preferences is not None and values != asdict(old):
            jobs.cancel_pending(user_id=user.id, kind="reminder")
        if row is None:
            repository.add(NotificationPreference(user_id=user.id, **values))
        else:
            if preferences is not None:
                values["migration_notice"] = None
            repository.update(row.id, **values)


def save_preferences(
    factory: sessionmaker[Session],
    ctx: Context,
    settings: Settings,
    preferences: PreferencesInput,
    *,
    update_enabled: bool = True,
) -> None:
    _save(
        factory,
        ctx,
        settings,
        preferences=preferences,
        consent=preferences.enabled if update_enabled else None,
    )


def set_member_email_enabled(
    factory: sessionmaker[Session], ctx: Context, settings: Settings, enabled: bool
) -> None:
    _save(factory, ctx, settings, preferences=None, consent=enabled)


def _throttle(session: Session, user: User, clock: Clock, settings: Settings, purpose: str) -> None:
    if not count_limited_attempt(
        session,
        "notify_test",
        f"{purpose}:{user.id}",
        limit=RATE_LIMIT,
        window=RATE_WINDOW,
        now=clock.now(),
        settings=settings,
    ):
        raise NotificationError("throttled")


def request_verification(factory: sessionmaker[Session], ctx: Context, settings: Settings) -> None:
    require_role(ctx, Role.VIEWER)
    require_not_demo(ctx)
    with immediate_transaction(factory) as session:
        CurrentWorkspaceRepository(session, ctx).lock(exclusive=True)
        require_role_now(session, ctx, Role.VIEWER)
        user = _active_user(session, ctx.user.id, lock=True)
        _check_available(session, settings)
        if _verified(user) is not None:
            return
        if not is_deliverable(user.email):
            raise NotificationError("invalid_address")
        _throttle(session, user, ctx.clock, settings, "verification")
        challenge_id = uuid4()
        token = secrets.token_urlsafe(32)
        now = ctx.clock.now()
        user.notification_challenge_id = challenge_id
        user.notification_challenge_address = user.email
        user.notification_challenge_hash = _token_hash(token)
        user.notification_challenge_expires = now + VERIFY_TTL
        jobs = EmailDeliveryRepository(session, ctx)
        jobs.cancel_pending(user_id=user.id, kind="verification")
        jobs.add(
            EmailDelivery(
                user_id=user.id,
                verification_id=challenge_id,
                kind="verification",
                dedupe_key=f"verification:{challenge_id}",
                status="pending",
                attempts=0,
                available_at=now,
                params={
                    "token": encrypt_secret(
                        settings,
                        purpose=VERIFY_PURPOSE,
                        binding=str(challenge_id),
                        plaintext=token,
                        now=now,
                    )
                },
            )
        )


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _challenge_current(user: User, now: datetime) -> bool:
    expires = user.notification_challenge_expires
    return (
        user.notification_challenge_id is not None
        and user.notification_challenge_address == user.email
        and user.notification_challenge_hash is not None
        and expires is not None
        and now < expires
    )


def _token_matches(user: User, clock: Clock, token: str) -> bool:
    return (
        len(token) == 43
        and _challenge_current(user, clock.now())
        and secrets.compare_digest(user.notification_challenge_hash or "", _token_hash(token))
    )


def verification_valid(
    factory: sessionmaker[Session], actor_id: UUID, clock: Clock, token: str
) -> bool:
    with factory() as session:
        return _token_matches(_active_user(session, actor_id), clock, token)


def confirm_verification(
    factory: sessionmaker[Session], actor_id: UUID, clock: Clock, token: str
) -> None:
    from assetboard.services.price_alerts import reset_user_baselines

    with immediate_transaction(factory) as session:
        memberships = UserMembershipReader(session, actor_id).memberships()
        scopes = [_Scope(_Workspace(row.workspace_id)) for row in memberships if not row.is_demo]
        for scope in sorted(scopes, key=lambda value: value.workspace.id):
            CurrentWorkspaceRepository(session, scope).lock(exclusive=True)
        user = _active_user(session, actor_id, lock=True)
        if not _token_matches(user, clock, token):
            raise NotificationError("invalid_token")
        user.notification_verified_address = user.email
        user.notification_verified_id = user.notification_challenge_id
        user.notification_challenge_id = None
        user.notification_challenge_address = None
        user.notification_challenge_hash = None
        user.notification_challenge_expires = None
        for scope in scopes:
            reset_user_baselines(session, scope, user.id)
            EmailDeliveryRepository(session, scope).cancel_pending(user_id=user.id)


def admin_email_status(
    factory: sessionmaker[Session], actor_id: UUID, settings: Settings
) -> AdminEmailStatus:
    with factory() as session:
        user = _admin_user(session, actor_id)
        return AdminEmailStatus(
            _instance_enabled(session),
            settings.mail_enabled,
            _mask(user.email),
            settings.notifications_enabled,
        )


def set_email_enabled(
    factory: sessionmaker[Session], actor_id: UUID, clock: Clock, settings: Settings, enabled: bool
) -> None:
    with immediate_transaction(factory) as session:
        _admin_user(session, actor_id)
        if enabled and not settings.notifications_enabled:
            raise NotificationError("disabled")
        if enabled and not settings.mail_enabled:
            raise NotificationError("smtp_unavailable")
        row = session.get(InstanceSettings, 1, with_for_update=True)
        if row is None:
            row = InstanceSettings(id=1, email_notifications_enabled=False)
            session.add(row)
        if row.email_notifications_enabled == enabled:
            return
        _reset_workspaces(session)
        row.notification_transport_available = (
            settings.notifications_enabled and settings.mail_enabled
        )
        row.email_notifications_enabled = enabled
        row.updated_at = clock.now()
        row.updated_by_user_id = actor_id
        record_auth_event(
            session,
            clock,
            action="instance.email_notifications_updated",
            entity_id="1",
            entity_type="instance",
            actor_user_id=actor_id,
            data={"enabled": enabled},
        )


def _reset_workspaces(session: Session) -> None:
    from assetboard.services.price_alerts import reset_workspace_baselines

    workspace_ids = sorted(
        workspace_id for workspace_id, _ in RecurringWorkspaceReader(session).workspaces()
    )
    for workspace_id in workspace_ids:
        scope = _Scope(_Workspace(workspace_id))
        CurrentWorkspaceRepository(session, scope).lock(exclusive=True)
        reset_workspace_baselines(session, scope)
        EmailDeliveryRepository(session, scope).cancel_pending()


def reconcile_transport(factory: sessionmaker[Session], settings: Settings) -> None:
    """Forget baselines and unsent events after an operator changes delivery availability."""
    available = settings.notifications_enabled and settings.mail_enabled
    with factory() as session:
        row = session.get(InstanceSettings, 1)
        if row is None or not row.email_notifications_enabled:
            return
        if row.notification_transport_available == available:
            return
    with immediate_transaction(factory) as session:
        row = session.get(InstanceSettings, 1, with_for_update=True)
        if (
            row is not None
            and row.email_notifications_enabled
            and row.notification_transport_available != available
        ):
            _reset_workspaces(session)
            row.notification_transport_available = available


def _test_job(user: User, fallback: str) -> MailJob:
    if not is_deliverable(user.email):
        raise NotificationError("invalid_address")
    return MailJob("test", user.email, normalize_locale(user.locale or fallback))


def _send_test(job: MailJob, mailer: Mailer | None, settings: Settings, clock: Clock) -> None:
    if mailer is None:
        raise NotificationError("smtp_unavailable")
    error = send_now(job, mailer=mailer, settings=settings, clock=clock)
    if error is not None:
        logger.warning("notification_test_failed exception_type=%s", error)
        raise NotificationError("delivery_failed")


def send_admin_test(
    factory: sessionmaker[Session],
    actor_id: UUID,
    clock: Clock,
    settings: Settings,
    mailer: Mailer | None,
) -> None:
    if not settings.notifications_enabled:
        raise NotificationError("disabled")
    if not settings.mail_enabled:
        raise NotificationError("smtp_unavailable")
    with immediate_transaction(factory) as session:
        user = _admin_user(session, actor_id, lock=True)
        job = _test_job(user, settings.default_locale)
        _throttle(session, user, clock, settings, "admin")
    _send_test(job, mailer, settings, clock)


def send_self_test(
    factory: sessionmaker[Session], ctx: Context, settings: Settings, mailer: Mailer | None
) -> None:
    require_role(ctx, Role.VIEWER)
    require_not_demo(ctx)
    with immediate_transaction(factory) as session:
        require_role_now(session, ctx, Role.VIEWER)
        user = _active_user(session, ctx.user.id, lock=True)
        _check_available(session, settings)
        if _verified(user) is None:
            raise NotificationError("unverified")
        if not email_eligible(session, ctx, user.id, settings):
            raise NotificationError("disabled")
        job = _test_job(user, ctx.workspace.locale)
        _throttle(session, user, ctx.clock, settings, "member")
    _send_test(job, mailer, settings, ctx.clock)


def _recipient(session: Session, scope: WorkspaceScope, user_id: UUID) -> User | None:
    user = session.get(User, user_id)
    if user is None or not user.is_active or user.is_demo:
        return None
    if MembershipRepository(session, scope).for_user(user_id) is None:
        return None
    return user


def email_eligible(
    session: Session, scope: WorkspaceScope, user_id: UUID, settings: Settings
) -> bool:
    if not _mail_available(session, settings) or RecurringWorkspaceReader(session).is_demo(
        scope.workspace.id
    ):
        return False
    user = _recipient(session, scope, user_id)
    if user is None or _verified(user) is None:
        return False
    preferences = NotificationPreferenceRepository(session, scope).for_user(user_id)
    return bool(preferences and preferences.enabled)


def eligible_users(session: Session, scope: WorkspaceScope, settings: Settings) -> set[UUID]:
    if not _mail_available(session, settings) or RecurringWorkspaceReader(session).is_demo(
        scope.workspace.id
    ):
        return set()
    return NotificationPreferenceRepository(session, scope).verified_users()


def queue_email(
    session: Session,
    scope: WorkspaceScope,
    user_id: UUID,
    *,
    kind: str,
    dedupe_key: str,
    params: dict[str, str],
    now: datetime,
    alert_id: UUID | None = None,
    settings: Settings,
) -> EmailDelivery | None:
    """Join the originating transaction. The caller serializes its event within the workspace."""
    if not email_eligible(session, scope, user_id, settings):
        return None
    user = session.get(User, user_id)
    assert user is not None
    verification_id = _verified(user)
    assert verification_id is not None
    jobs = EmailDeliveryRepository(session, scope)
    if jobs.for_event(user_id, dedupe_key) is not None:
        return None
    return jobs.add(
        EmailDelivery(
            user_id=user_id,
            verification_id=verification_id,
            kind=kind,
            dedupe_key=dedupe_key,
            params=params,
            status="pending",
            alert_id=alert_id,
            available_at=now,
            attempts=0,
        )
    )


def _pending(session: Session, scope: WorkspaceScope, today: date) -> list[PendingOccurrence]:
    rows = ScheduledOccurrenceRepository(session, scope).upcoming(
        today + timedelta(days=MAX_LEAD_DAYS)
    )
    return [
        PendingOccurrence(
            id=occurrence.id,
            label=occurrence.label,
            due_date=occurrence.due_date,
            amount=Money(occurrence.expected_minor, occurrence.currency),
            lead_days=item.reminder_lead_days if item is not None else None,
            income_source_id=occurrence.income_source_id,
            work_month=occurrence.work_month,
            estimated=occurrence.amount_state == "estimated"
            and occurrence.income_source_id is not None,
        )
        for occurrence, item, _category in rows
    ]


def _work_sources(session: Session, scope: WorkspaceScope) -> list[WorkSource]:
    sources = [
        source
        for source in IncomeSourceRepository(session, scope).ordered(active_only=True)
        if source.kind == "variable"
    ]
    logged = WorkLogRepository(session, scope).work_months_for_sources(
        [source.id for source in sources]
    )
    return [
        WorkSource(
            id=source.id,
            name=source.name,
            active_from=source.active_from,
            active_to=source.active_to,
            logged_months=frozenset(logged.get(source.id, set())),
        )
        for source in sources
    ]


def _schedule_reminders(
    factory: sessionmaker[Session],
    scope: WorkspaceScope,
    clock: Clock,
    settings: Settings,
    out_of_time: Callable[[], bool],
) -> int:
    with immediate_transaction(factory) as session:
        workspace_repository = CurrentWorkspaceRepository(session, scope)
        workspace_repository.lock(exclusive=True)
        workspace = workspace_repository.get()
        owners = eligible_users(session, scope, settings)
        if not owners:
            return 0
        local_now = clock.now().astimezone(ZoneInfo(workspace.timezone))
        today = local_now.date()
        due = [
            pref
            for pref in NotificationPreferenceRepository(session, scope).list()
            if pref.user_id in owners
            and channel_is_due(local_now, pref.digest_time, pref.last_run_on)
        ]
        if not due:
            return 0
        occurrences = _pending(session, scope, today)
        sources = _work_sources(session, scope)
        slots = ReminderSlotRepository(session, scope)
        slots.prune(today - timedelta(days=RETENTION_DAYS), {str(row.id) for row in occurrences})
        EmailDeliveryRepository(session, scope).prune(clock.now() - timedelta(days=RETENTION_DAYS))

        queued = 0
        for pref in due:
            if out_of_time():
                break
            user = session.get(User, pref.user_id)
            assert user is not None
            pref.last_run_on = today
            by_key = {
                (slot.kind, slot.subject_key, slot.sent_on): (slot, status)
                for slot, status in slots.for_user(user.id)
            }
            logged: dict[tuple[str, str, date], LogStatus] = {}
            overdue_sent: Counter[str] = Counter()
            for key, (_slot, status) in by_key.items():
                if status in (None, "sent", "uncertain"):
                    logged[key] = LogStatus.SENT
                    if key[0] == "overdue":
                        overdue_sent[key[1]] += 1
                else:
                    # A queued retry still owns the slot. Definitive failures can be
                    # replanned after a later daily run, as before.
                    logged[key] = (
                        LogStatus.SENDING if status in ("pending", "sending") else LogStatus.FAILED
                    )
            reminders = plan_reminders(
                today,
                occurrences,
                sources,
                ChannelRules(
                    default_lead_days=pref.default_lead_days,
                    due_soon=pref.notify_due_soon,
                    overdue=pref.notify_overdue,
                    work_logs=pref.notify_work_logs,
                ),
                logged,
                overdue_sent,
            )
            link = f"{settings.base_url.rstrip('/')}/upcoming"
            locale = normalize_locale(user.locale or workspace.locale)
            for batch in batches(reminders, DeliveryMode(pref.mode)):
                subject, body = reminder_message(
                    batch,
                    today=today,
                    locale=locale,
                    workspace_name=workspace.name,
                    include_amounts=pref.include_amounts,
                    link=link,
                )
                delivery = queue_email(
                    session,
                    scope,
                    user.id,
                    kind="reminder",
                    dedupe_key=f"reminder:{uuid4()}",
                    params={"subject": subject, "body": body},
                    now=clock.now(),
                    settings=settings,
                )
                if delivery is None:
                    continue
                for reminder in batch:
                    previous = by_key.get(reminder.key)
                    if previous is None:
                        slots.add(
                            ReminderSlot(
                                user_id=user.id,
                                delivery_id=delivery.id,
                                kind=reminder.kind.value,
                                subject_key=reminder.subject_key,
                                sent_on=reminder.slot,
                            )
                        )
                    else:
                        previous[0].delivery_id = delivery.id
                queued += 1
        return queued


def _render_job(
    session: Session,
    scope: WorkspaceScope,
    row: EmailDelivery,
    user: User,
    settings: Settings,
) -> MailJob | None:
    workspace = CurrentWorkspaceRepository(session, scope).get()
    locale = normalize_locale(user.locale or workspace.locale)
    message_key = f"notification.{row.id}"
    base_url = settings.base_url.rstrip("/")
    match row.kind:
        case "verification":
            token = decrypt_secret(
                settings,
                purpose=VERIFY_PURPOSE,
                binding=str(row.verification_id),
                token=row.params.get("token", ""),
            )
            if token is None:
                return None
            return MailJob(
                "notification_verify",
                user.email,
                locale,
                {"link": f"{base_url}/notifications/verify?token={token}"},
                message_key,
            )
        case "price_alert":
            params = row.params
            direction = (
                gettext(_("at or above"), locale)
                if params["direction"] == "above"
                else gettext(_("at or below"), locale)
            )
            currency = params["currency"]
            threshold = format_quantity_input(Decimal(params["threshold"]), locale)
            price = format_quantity_input(Decimal(params["price"]), locale)
            return MailJob(
                "price_alert",
                user.email,
                locale,
                {
                    "instrument": params["instrument"],
                    "direction": direction,
                    "threshold": f"{threshold} {currency}",
                    "price": f"{price} {currency}",
                    "provider": params["provider"],
                    "quote_date": format_day(date.fromisoformat(params["quote_date"]), locale),
                    "link": (
                        f"{base_url}/notifications/open-instrument"
                        f"?workspace_id={scope.workspace.id}&instrument_id={params['instrument_id']}"
                    ),
                },
                message_key,
            )
        case "backup_failure" | "reminder":
            if row.kind == "backup_failure":
                title, body = backup_failure_message(locale=locale, code=row.params["code"])
            else:
                title, body = row.params["subject"], row.params["body"]
            return MailJob(
                "notification_message",
                user.email,
                locale,
                {"body": body},
                message_key,
                " ".join(title.splitlines()),
            )
        case _:
            raise ValueError("Invalid notification kind")


def _may_send(
    session: Session,
    scope: WorkspaceScope,
    row: EmailDelivery,
    user: User,
    settings: Settings,
    now: datetime,
) -> bool:
    if row.kind == "verification":
        return row.verification_id == user.notification_challenge_id and _challenge_current(
            user, now
        )
    if row.verification_id != _verified(user) or not email_eligible(
        session, scope, row.user_id, settings
    ):
        return False
    if row.kind == "backup_failure":
        return user.is_instance_admin
    if row.alert_id is None:
        return row.kind == "reminder"
    from assetboard.services.price_alerts import delivery_allowed

    return delivery_allowed(session, scope, row.user_id, row.alert_id, row.id)


@dataclass(frozen=True, slots=True)
class _Claim:
    id: UUID
    claimed_at: datetime
    job: MailJob


def _claim_email(
    factory: sessionmaker[Session],
    scope: WorkspaceScope,
    clock: Clock,
    settings: Settings,
) -> _Claim | bool:
    """A committed claim or whether an ineligible job was consumed."""
    with immediate_transaction(factory) as session:
        CurrentWorkspaceRepository(session, scope).lock(exclusive=False)
        if not _mail_available(session, settings):
            return False
        jobs = EmailDeliveryRepository(session, scope)
        now = clock.now()
        row = jobs.next_due(now)
        if row is None:
            return False
        user = _recipient(session, scope, row.user_id)
        if user is None or not _may_send(session, scope, row, user, settings, now):
            row.status = "cancelled"
            if row.kind == "verification":
                row.params = {}
            return True
        try:
            job = _render_job(session, scope, row, user, settings)
        except (KeyError, ValueError, ArithmeticError):
            job = None
        if job is None:
            row.status, row.error = "failed", "delivery_failed"
            if row.kind == "verification":
                row.params = {}
            return True
        row.status = "sending"
        row.claimed_at = now
        row.attempts += 1
        return _Claim(row.id, now, job)


def _finish_email(
    factory: sessionmaker[Session],
    scope: WorkspaceScope,
    clock: Clock,
    claim: _Claim,
    status: str,
    error: str | None,
) -> None:
    from assetboard.services.price_alerts import delivery_sent

    with immediate_transaction(factory) as session:
        # Price-rule writes take the workspace's shared lock before acquiring rule locks.
        CurrentWorkspaceRepository(session, scope).lock(exclusive=True)
        row = EmailDeliveryRepository(session, scope).for_result(claim.id)
        if row is None or row.claimed_at != claim.claimed_at:
            return
        if row.status == "cancelled" and status == "sent":
            # The change happened after SMTP started. Record acceptance without restoring a rule.
            row.status, row.error = "sent", None
            return
        if row.status != "sending":
            return
        if status == "pending" and row.attempts <= len(RETRY_DELAYS):
            row.available_at = clock.now() + RETRY_DELAYS[row.attempts - 1]
        elif status == "pending":
            status = "failed"
        row.status = status
        row.error = error
        if row.kind == "verification" and status != "pending":
            row.params = {}
        if status == "sent" and row.alert_id is not None:
            delivery_sent(session, scope, row.user_id, row.alert_id, row.id)


@dataclass(slots=True)
class RunStats:
    queued: int = 0
    sent: int = 0
    failed: int = 0


def run_workspace(
    factory: sessionmaker[Session],
    scope: WorkspaceScope,
    clock: Clock,
    settings: Settings,
    mailer: Mailer,
    *,
    out_of_time: Callable[[], bool] = lambda: False,
) -> RunStats:
    """Schedule due reminders and deliver committed notification jobs."""
    stats = RunStats()
    with immediate_transaction(factory) as session:
        if RecurringWorkspaceReader(session).is_demo(scope.workspace.id):
            return stats
        if not _mail_available(session, settings):
            return stats
        for row in EmailDeliveryRepository(session, scope).stale_claims(clock.now() - STALE_CLAIM):
            row.status, row.error = "uncertain", "interrupted"
            if row.kind == "verification":
                row.params = {}
    stats.queued = _schedule_reminders(factory, scope, clock, settings, out_of_time)
    for _ in range(MAX_JOBS_PER_TICK):
        if out_of_time():
            break
        claim = _claim_email(factory, scope, clock, settings)
        if claim is False:
            break
        if claim is True:
            continue
        status, error = send_tracked(claim.job, mailer=mailer, settings=settings, clock=clock)
        _finish_email(factory, scope, clock, claim, status, error)
        if error is not None:
            logger.warning("notification_delivery outcome=%s error=%s", status, error)
            stats.failed += 1
        else:
            stats.sent += 1
    return stats
