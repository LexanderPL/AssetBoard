"""Workspace-scoped notification queries."""

from __future__ import annotations

from datetime import date, datetime
from uuid import UUID

from sqlalchemy import create_engine, select, update
from sqlalchemy.orm import Session

from assetboard.db.models.identity import Membership, User
from assetboard.db.models.notifications import EmailDelivery, NotificationPreference, ReminderSlot
from assetboard.db.repositories.base import ScopedRepository


def hold_restored_notifications(database_url: str, *, now: datetime) -> bool:
    """Make queued deliveries safe on an offline instance restore copy before publication."""
    engine = create_engine(database_url)
    try:
        with engine.begin() as connection:
            queued = EmailDelivery.status.in_(("pending", "sending"))
            connection.execute(
                update(EmailDelivery)
                .where(queued, EmailDelivery.kind == "verification")
                .values(
                    status="cancelled", error="restored", updated_at=now, claimed_at=None, params={}
                )
            )
            connection.execute(
                update(User)
                .where(User.notification_challenge_id.is_not(None))
                .values(
                    notification_challenge_id=None,
                    notification_challenge_hash=None,
                    notification_challenge_address=None,
                    notification_challenge_expires=None,
                )
            )
            pending = connection.execute(
                update(EmailDelivery)
                .where(queued)
                .values(status="uncertain", error="restored", updated_at=now, claimed_at=None)
                .returning(EmailDelivery.id)
            )
            return bool(pending.first())
    finally:
        engine.dispose()


class InstanceNotificationReader:
    """Read candidate memberships for instance-level backup failure emails."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def admin_memberships(self) -> list[tuple[UUID, UUID]]:
        query = (
            select(User.id, Membership.workspace_id)
            .join(Membership, Membership.user_id == User.id)
            .where(User.is_instance_admin.is_(True), User.is_active.is_(True))
            .order_by(User.id, Membership.workspace_id)
        )
        return [(user_id, workspace_id) for user_id, workspace_id in self._session.execute(query)]


class NotificationPreferenceRepository(ScopedRepository[NotificationPreference]):
    model = NotificationPreference

    def create(self, **values: object) -> NotificationPreference:
        return self.add(NotificationPreference(**values))

    def for_user(self, user_id: UUID) -> NotificationPreference | None:
        return self._session.scalars(
            self._scoped_select().where(NotificationPreference.user_id == user_id)
        ).one_or_none()

    def verified_users(self) -> set[UUID]:
        return set(
            self._session.scalars(
                self._scoped_select()
                .join(User, User.id == NotificationPreference.user_id)
                .where(
                    NotificationPreference.enabled.is_(True),
                    User.is_active.is_(True),
                    User.is_demo.is_(False),
                    User.notification_verified_id.is_not(None),
                    User.notification_verified_address == User.email,
                )
                .with_only_columns(User.id)
            )
        )


class EmailDeliveryRepository(ScopedRepository[EmailDelivery]):
    model = EmailDelivery

    def create(self, **values: object) -> EmailDelivery:
        return self.add(EmailDelivery(**values))

    def for_event(self, user_id: UUID, dedupe_key: str) -> EmailDelivery | None:
        return self._session.scalars(
            self._scoped_select().where(
                EmailDelivery.user_id == user_id,
                EmailDelivery.dedupe_key == dedupe_key,
            )
        ).one_or_none()

    def for_alerts(self, user_id: UUID, alert_ids: list[UUID]) -> list[EmailDelivery]:
        return list(
            self._session.scalars(
                self._scoped_select()
                .where(EmailDelivery.user_id == user_id, EmailDelivery.alert_id.in_(alert_ids))
                .order_by(EmailDelivery.created_at.desc(), EmailDelivery.id.desc())
            )
        )

    def recent(self, user_id: UUID, limit: int) -> list[EmailDelivery]:
        return list(
            self._session.scalars(
                self._scoped_select()
                .where(EmailDelivery.user_id == user_id)
                .order_by(EmailDelivery.created_at.desc(), EmailDelivery.id.desc())
                .limit(limit)
            )
        )

    def next_due(self, now: datetime) -> EmailDelivery | None:
        return self._session.scalars(
            self._scoped_select()
            .where(EmailDelivery.status == "pending", EmailDelivery.available_at <= now)
            .order_by(EmailDelivery.available_at, EmailDelivery.id)
            .limit(1)
            .with_for_update(skip_locked=True)
        ).one_or_none()

    def stale_claims(self, cutoff: datetime) -> list[EmailDelivery]:
        return list(
            self._session.scalars(
                self._scoped_select()
                .where(EmailDelivery.status == "sending", EmailDelivery.claimed_at <= cutoff)
                .order_by(EmailDelivery.id)
                .with_for_update(skip_locked=True)
            )
        )

    def for_result(self, delivery_id: UUID) -> EmailDelivery | None:
        return self._session.scalars(
            self._scoped_select().where(EmailDelivery.id == delivery_id).with_for_update()
        ).one_or_none()

    def cancel_pending(self, *, user_id: UUID | None = None, kind: str | None = None) -> None:
        query = self._scoped_select().where(EmailDelivery.status.in_(("pending", "sending")))
        if user_id is not None:
            query = query.where(EmailDelivery.user_id == user_id)
        if kind is not None:
            query = query.where(EmailDelivery.kind == kind)
        for row in self._session.scalars(query.order_by(EmailDelivery.id).with_for_update()):
            row.status = "cancelled"
            if row.kind == "verification":
                row.params = {}

    def cancel_for_alert(self, user_id: UUID, alert_id: UUID) -> None:
        rows = self._session.scalars(
            self._scoped_select()
            .where(
                EmailDelivery.user_id == user_id,
                EmailDelivery.alert_id == alert_id,
                EmailDelivery.status.in_(("pending", "sending", "failed", "uncertain")),
            )
            .order_by(EmailDelivery.id)
            .with_for_update()
        )
        for row in rows:
            row.status = "cancelled"

    def retry(
        self,
        user_id: UUID,
        alert_id: UUID,
        delivery_id: UUID,
        now: datetime,
        *,
        expected_status: str,
    ) -> bool:
        if expected_status not in ("failed", "uncertain"):
            return False
        current_verification = (
            select(User.notification_verified_id)
            .where(User.id == user_id, User.notification_verified_address == User.email)
            .scalar_subquery()
        )
        row = self._session.scalars(
            self._scoped_select()
            .where(
                EmailDelivery.id == delivery_id,
                EmailDelivery.user_id == user_id,
                EmailDelivery.alert_id == alert_id,
                EmailDelivery.kind == "price_alert",
                EmailDelivery.verification_id == current_verification,
                EmailDelivery.status == expected_status,
            )
            .with_for_update()
        ).one_or_none()
        if row is None:
            return False
        row.status = "pending"
        row.attempts = 0
        row.error = None
        row.available_at = now
        row.claimed_at = None
        return True

    def prune(self, before: datetime) -> None:
        rows = self._session.scalars(
            self._scoped_select()
            .where(
                EmailDelivery.kind != "price_alert",
                EmailDelivery.status.in_(("sent", "failed", "cancelled", "uncertain")),
                EmailDelivery.created_at < before,
                ~select(ReminderSlot.id)
                .where(
                    ReminderSlot.workspace_id == self._workspace_id,
                    ReminderSlot.delivery_id == EmailDelivery.id,
                )
                .exists(),
            )
            .with_for_update(skip_locked=True)
        )
        for row in rows:
            self._session.delete(row)


class ReminderSlotRepository(ScopedRepository[ReminderSlot]):
    model = ReminderSlot

    def create(self, **values: object) -> ReminderSlot:
        return self.add(ReminderSlot(**values))

    def for_user(self, user_id: UUID) -> list[tuple[ReminderSlot, str | None]]:
        query = (
            select(ReminderSlot, EmailDelivery.status)
            .outerjoin(
                EmailDelivery,
                (EmailDelivery.workspace_id == self._workspace_id)
                & (EmailDelivery.id == ReminderSlot.delivery_id),
            )
            .where(
                ReminderSlot.workspace_id == self._workspace_id,
                ReminderSlot.user_id == user_id,
            )
        )
        return [(slot, status) for slot, status in self._session.execute(query)]

    def prune(self, before: date, keep_overdue_keys: set[str]) -> None:
        query = self._scoped_select().where(
            ReminderSlot.sent_on < before,
            ~((ReminderSlot.kind == "overdue") & ReminderSlot.subject_key.in_(keep_overdue_keys)),
        )
        for row in self._session.scalars(query):
            self._session.delete(row)
