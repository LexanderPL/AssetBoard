"""Notification consent, verification and durable delivery through fake SMTP."""

from __future__ import annotations

import smtplib
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import date
from email.message import EmailMessage
from threading import Event
from urllib.parse import parse_qs, urlsplit
from uuid import UUID

import pytest

from assetboard.clock import FixedClock
from assetboard.config import Settings
from assetboard.db.models.identity import User, Workspace
from assetboard.db.models.scheduled import ScheduledItem, ScheduledOccurrence
from assetboard.db.repositories.notifications import EmailDeliveryRepository
from assetboard.services import notifications
from assetboard.services.context import Context, DemoRestricted, PermissionDenied
from assetboard.services.notifications import NotificationError, PreferencesInput
from assetboard.services.workspaces import remove_member
from tests.conftest import FakeMailer, mail_body
from tests.tenant.factories import make_category
from tests.tenant.workspace_db import WorkspaceDb, workspace_db


@pytest.fixture
def db(tmp_path):
    yield from workspace_db(tmp_path)


@pytest.fixture
def settings(tmp_path) -> Settings:
    return Settings(
        _env_file=None,
        data_dir=tmp_path,
        secret_key="test-key-50c1d54e276b55a994c9751",
        base_url="https://assetboard.example.test",
        smtp_host="smtp.example.test",
        smtp_from="assetboard@example.test",
    )


@pytest.fixture
def actors(db: WorkspaceDb, settings: Settings) -> tuple[Context, Context]:
    db.add_member("admin", "owner")
    db.add_member("member", "viewer")
    admin, member = db.ctx("admin", "owner"), db.ctx("member", "viewer")
    with db.factory.begin() as session:
        user = session.get(User, admin.user.id)
        assert user is not None
        user.is_instance_admin = True
    notifications.set_email_enabled(db.factory, admin.user.id, db.clock, settings, True)
    return admin, member


def run(
    db: WorkspaceDb,
    settings: Settings,
    context: Context,
    mailer: FakeMailer,
    at: str | None = None,
) -> notifications.RunStats:
    return notifications.run_workspace(
        db.factory,
        context,
        FixedClock(at) if at else db.clock,
        settings,
        mailer,
    )


def confirmation_token(
    db: WorkspaceDb,
    settings: Settings,
    ctx: Context,
    mailer: FakeMailer,
) -> str:
    notifications.request_verification(db.factory, ctx, settings)
    assert run(db, settings, ctx, mailer).sent == 1
    link = next(
        line.strip()
        for line in mail_body(mailer.sent[-1]).splitlines()
        if line.startswith(f"{settings.base_url}/notifications/verify?")
    )
    return parse_qs(urlsplit(link).query)["token"][0]


def verify_and_enable(db: WorkspaceDb, settings: Settings, ctx: Context) -> None:
    token = confirmation_token(db, settings, ctx, FakeMailer())
    notifications.confirm_verification(db.factory, ctx.user.id, ctx.clock, token)
    notifications.set_member_email_enabled(db.factory, ctx, settings, True)


def delivery_statuses(db: WorkspaceDb, ctx: Context, kind: str) -> list[str]:
    with db.factory() as session:
        return [
            row.status
            for row in EmailDeliveryRepository(session, ctx).recent(ctx.user.id, 100)
            if row.kind == kind
        ]


def add_occurrence(db: WorkspaceDb, due: date, *, lead: int | None = None, label="Rent") -> UUID:
    with db.factory.begin() as session:
        category = make_category(session, db.workspace_id)
        category.kind = "expense"
        session.add(category)
        session.flush()
        item = ScheduledItem(
            workspace_id=db.workspace_id,
            name=label,
            direction="expense",
            category_id=category.id,
            amount_mode="fixed",
            amount_minor=123456,
            currency="EUR",
            start_date=date(2026, 1, 1),
            freq="monthly",
            interval=1,
            weekdays=[],
            month_day="1",
            month=1,
            weekend_policy="none",
            notes="",
            reminder_lead_days=lead,
        )
        session.add(item)
        session.flush()
        occurrence = ScheduledOccurrence(
            workspace_id=db.workspace_id,
            scheduled_item_id=item.id,
            category_id=category.id,
            direction="expense",
            nominal_date=due,
            due_date=due,
            expected_minor=123456,
            currency="EUR",
            amount_state="confirmed",
            status="pending",
            label=label,
        )
        session.add(occurrence)
        session.flush()
        return occurrence.id


def test_verification_is_single_use_and_shared_but_consent_is_workspace_scoped(
    db, settings, actors
) -> None:
    admin, member = actors
    second = db.add_workspace("Another workspace")
    db.add_member("member", "viewer", workspace_id=second)
    other_workspace = db.ctx("member", "viewer", second)
    notifications.set_member_email_enabled(db.factory, member, settings, True)
    before = notifications.page(db.factory, member, settings)
    assert before.preferences.enabled and before.email_address == "m•••@example.com"
    assert not before.email_verified

    mailer = FakeMailer()
    token = confirmation_token(db, settings, member, mailer)
    assert mailer.recipients == [member.user.email]
    assert not notifications.verification_valid(db.factory, admin.user.id, db.clock, token)
    assert not notifications.verification_valid(
        db.factory, member.user.id, FixedClock("2026-03-01T13:00:00+00:00"), token
    )
    notifications.confirm_verification(db.factory, member.user.id, db.clock, token)
    assert not notifications.verification_valid(db.factory, member.user.id, db.clock, token)
    with pytest.raises(NotificationError, match="invalid_token"):
        notifications.confirm_verification(db.factory, member.user.id, db.clock, token)
    after = notifications.page(db.factory, other_workspace, settings)
    assert after.email_verified and not after.preferences.enabled
    assert notifications.page(db.factory, member, settings).preferences.enabled

    # Changing away and back still requires a new proof of ownership.
    with db.factory.begin() as session:
        user = session.get(User, member.user.id)
        user.email = "next@example.com"
        session.flush()
        user.email = member.user.email
    assert not notifications.page(db.factory, member, settings).email_verified


def test_transport_override_and_demo_apply_to_tests_and_verification(db, settings, actors) -> None:
    admin, member = actors
    disabled = settings.model_copy(update={"notifications_enabled": False})
    mailer = FakeMailer()
    with pytest.raises(NotificationError, match="disabled"):
        notifications.send_admin_test(db.factory, admin.user.id, db.clock, disabled, mailer)
    with pytest.raises(NotificationError, match="disabled"):
        notifications.request_verification(db.factory, member, disabled)
    demo = replace(member, workspace=replace(member.workspace, is_demo=True))
    with pytest.raises(DemoRestricted):
        notifications.request_verification(db.factory, demo, settings)
    with pytest.raises(DemoRestricted):
        notifications.set_member_email_enabled(db.factory, demo, settings, True)
    with pytest.raises(NotificationError, match="permission_denied"):
        notifications.send_admin_test(db.factory, member.user.id, db.clock, settings, mailer)
    assert mailer.sent == []


def test_admin_test_requires_smtp_acceptance_and_is_throttled(db, settings, actors, caplog) -> None:
    admin, _ = actors
    mailer = FakeMailer()
    notifications.set_email_enabled(db.factory, admin.user.id, db.clock, settings, False)
    notifications.send_admin_test(db.factory, admin.user.id, db.clock, settings, mailer)
    assert mailer.recipients == [admin.user.email]
    mailer.fail = True
    for _ in range(notifications.RATE_LIMIT - 1):
        with pytest.raises(NotificationError, match="delivery_failed"):
            notifications.send_admin_test(db.factory, admin.user.id, db.clock, settings, mailer)
    with pytest.raises(NotificationError, match="throttled"):
        notifications.send_admin_test(db.factory, admin.user.id, db.clock, settings, mailer)
    assert "secret-reply" not in caplog.text
    assert admin.user.email not in caplog.text


def test_reminders_keep_local_digest_slots_and_amounts_opt_in(db, settings, actors) -> None:
    _, member = actors
    verify_and_enable(db, settings, member)
    notifications.save_preferences(
        db.factory,
        member,
        settings,
        PreferencesInput(include_amounts=False),
        update_enabled=False,
    )
    due = date(2026, 3, 5)
    add_occurrence(db, due, lead=4, label="Rent")
    add_occurrence(db, due, lead=4, label="Power")
    with db.factory.begin() as session:
        workspace = session.get(Workspace, db.workspace_id)
        workspace.timezone = "Europe/Warsaw"
    mailer = FakeMailer()
    assert run(db, settings, member, mailer, "2026-03-01T06:59:00+00:00").sent == 0
    assert run(db, settings, member, mailer, "2026-03-01T07:00:00+00:00").sent == 1
    body = mail_body(mailer.sent[0])
    assert "Rent" in body and "Power" in body
    assert "1,234.56" not in body
    assert run(db, settings, member, mailer, "2026-03-02T07:00:00+00:00").sent == 0


class _TemporaryMailer(FakeMailer):
    def __init__(self) -> None:
        super().__init__()
        self.message_ids: list[str] = []

    def send(self, message: EmailMessage, recipient: str) -> None:
        self.message_ids.append(str(message["Message-ID"]))
        if len(self.message_ids) == 1:
            raise smtplib.SMTPDataError(451, b"private reply")
        super().send(message, recipient)


def test_transient_rejection_retries_same_job_with_stable_message_id(
    db, settings, actors, caplog
) -> None:
    _, member = actors
    verify_and_enable(db, settings, member)
    add_occurrence(db, date(2026, 3, 1))
    mailer = _TemporaryMailer()
    assert run(db, settings, member, mailer).failed == 1
    assert delivery_statuses(db, member, "reminder") == ["pending"]
    assert run(db, settings, member, mailer).sent == 0
    assert run(db, settings, member, mailer, "2026-03-01T12:01:00+00:00").sent == 1
    assert delivery_statuses(db, member, "reminder") == ["sent"]
    assert len(set(mailer.message_ids)) == 1
    assert "private reply" not in caplog.text and member.user.email not in caplog.text


def test_simultaneous_workers_only_send_one_copy(db, settings, actors) -> None:
    _, member = actors
    verify_and_enable(db, settings, member)
    add_occurrence(db, date(2026, 3, 1))
    entered = Event()
    release = Event()

    class BlockingMailer(FakeMailer):
        def send(self, message: EmailMessage, recipient: str) -> None:
            entered.set()
            assert release.wait(5)
            super().send(message, recipient)

    first, second = BlockingMailer(), FakeMailer()
    with ThreadPoolExecutor() as pool:
        future = pool.submit(run, db, settings, member, first)
        try:
            assert entered.wait(5)
            assert run(db, settings, member, second).sent == 0
        finally:
            release.set()
        assert future.result(timeout=5).sent == 1


def test_stale_claim_becomes_uncertain_and_is_not_resent(db, settings, actors) -> None:
    _, member = actors
    verify_and_enable(db, settings, member)
    add_occurrence(db, date(2026, 3, 2))
    notifications.run_workspace(
        db.factory,
        member,
        db.clock,
        settings,
        _TemporaryMailer(),
    )
    with db.factory.begin() as session:
        row = next(
            row for row in EmailDeliveryRepository(session, member).list() if row.kind == "reminder"
        )
        row.status = "sending"
        row.claimed_at = db.clock.now()
    mailer = FakeMailer()
    assert run(db, settings, member, mailer, "2026-03-01T12:11:00+00:00").sent == 0
    assert run(db, settings, member, mailer, "2026-03-02T12:00:00+00:00").sent == 0
    assert delivery_statuses(db, member, "reminder") == ["uncertain"]


def test_consent_off_and_member_removal_cancel_queued_mail(db, settings, actors) -> None:
    admin, member = actors
    verify_and_enable(db, settings, member)
    add_occurrence(db, date(2026, 3, 1))
    run(db, settings, member, _TemporaryMailer())
    notifications.set_member_email_enabled(db.factory, member, settings, False)
    assert delivery_statuses(db, member, "reminder") == ["cancelled"]
    mailer = FakeMailer()
    assert run(db, settings, member, mailer, "2026-03-01T12:15:00+00:00").sent == 0
    remove_member(db.factory, admin, membership_id=db.memberships["member"])
    assert delivery_statuses(db, member, "reminder") == []
    with pytest.raises(PermissionDenied):
        notifications.request_verification(db.factory, member, settings)


def test_operator_restore_cancels_pending_delivery_before_smtp_recovers(
    db, settings, actors
) -> None:
    _, member = actors
    verify_and_enable(db, settings, member)
    add_occurrence(db, date(2026, 3, 1))
    run(db, settings, member, _TemporaryMailer())
    assert delivery_statuses(db, member, "reminder") == ["pending"]
    disabled = settings.model_copy(update={"notifications_enabled": False})
    notifications.reconcile_transport(db.factory, disabled)
    notifications.reconcile_transport(db.factory, settings)
    assert delivery_statuses(db, member, "reminder") == ["cancelled"]
    assert run(db, settings, member, FakeMailer(), "2026-03-01T12:02:00+00:00").sent == 0
