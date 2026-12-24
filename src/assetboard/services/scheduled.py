"""Scheduled items (F3.1): rules, planned occurrences and the generator.

**Generation.** ``_generate`` makes the item's pending rows from today onward match the current
rule, holiday calendar and item state: stale pending rows are deleted and missing dates added,
so a country or holiday-data change never duplicates an occurrence. Posted and skipped rows,
past pending rows and every row in a closed month (F2.5) are never touched; nothing is created
in a closed month either. Items that are paused, archived or whose category is archived get no
new rows. Every caller holds the exclusive workspace lock (which also orders writes against
month close/reopen), so generation is serialised per workspace.

**History.** Only posted and skipped rows (and rows kept because their month is closed) are
history. Archiving or deleting removes every other pending row; deleting with no history left
removes the item itself.

**One-time items** (frequency ``once``) have a single occurrence on their date, created when
the date enters the generation horizon like any other. Their repeat fields are stored
normalised (interval 1, no end date or count). Once that occurrence is history, overdue or in
a closed month, a date edit adds no second one; with a posted or skipped occurrence the item is
"done".
"""

from __future__ import annotations

import logging
from calendar import monthrange
from dataclasses import dataclass
from datetime import date, timedelta
from typing import TYPE_CHECKING
from uuid import UUID

import holidays as holiday_calendars
from sqlalchemy.orm import Session, sessionmaker

from assetboard.clock import Clock
from assetboard.config import Settings
from assetboard.db.engine import run_immediate
from assetboard.db.models.ledger import Category
from assetboard.db.models.scheduled import ScheduledItem, ScheduledOccurrence
from assetboard.db.repositories.audit import AuditEventRepository
from assetboard.db.repositories.base import NotFound, WorkspaceScope
from assetboard.db.repositories.category import CategoryRepository
from assetboard.db.repositories.loans import LoanRepository
from assetboard.db.repositories.month_state import MonthStateRepository
from assetboard.db.repositories.scheduled import (
    ScheduledItemRepository,
    ScheduledOccurrenceRepository,
)
from assetboard.db.repositories.transaction import TransactionRepository
from assetboard.db.repositories.workspace import CurrentWorkspaceRepository
from assetboard.domain.loans import LoanKind, LoanValidationError, ScheduleError
from assetboard.domain.money import Money
from assetboard.domain.months import MAX_YEAR, YearMonth
from assetboard.domain.notifications import MAX_LEAD_DAYS
from assetboard.domain.recurrence import (
    Frequency,
    MonthDay,
    RecurrenceRule,
    WeekendPolicy,
    normalised,
    occurrences,
    occurrences_with_nominal,
)
from assetboard.domain.scheduled import AmountMode, AmountState, ItemAction, OccurrenceStatus
from assetboard.domain.transactions import (
    MAX_AMOUNT_MINOR,
    EntryMode,
    Source,
    TransactionDirection,
    clean_description,
    description_key,
)
from assetboard.services.category_usage import CategoryUsage
from assetboard.services.context import Context, Role, require_role, require_role_now
from assetboard.services.income import generate_workspace_in_session
from assetboard.services.months import ensure_date_open

if TYPE_CHECKING:
    from assetboard.services.transactions import TransactionView

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class ScheduledInput:
    name: str
    direction: TransactionDirection
    category_id: UUID
    amount: Money
    rule: RecurrenceRule
    amount_mode: AmountMode = AmountMode.FIXED
    notes: str = ""
    auto_post: bool = False
    # Days before the due date for reminders (F3.6); None: each channel's default.
    reminder_lead_days: int | None = None
    # Only a ``from_loan`` item carries this; its amount comes from the loan schedule.
    loan_id: UUID | None = None


@dataclass(frozen=True, slots=True)
class ScheduledView:
    id: UUID
    values: ScheduledInput
    paused: bool
    archived: bool
    # A one-time item whose occurrence is posted or skipped: nothing more will come.
    done: bool = False
    # The earliest pending date from today onward (None when paused, archived or finished).
    next_due: date | None = None
    category_name: str = ""
    category_color: str = ""


def _rule(item: ScheduledItem) -> RecurrenceRule:
    choice = item.month_day
    return RecurrenceRule(
        start_date=item.start_date,
        end_date=item.end_date,
        max_count=item.max_count,
        freq=Frequency(item.freq),
        interval=item.interval,
        weekdays=tuple(item.weekdays),
        month_day=int(choice) if choice.lstrip("-").isdigit() else MonthDay(choice),
        month=item.month,
        weekend_policy=WeekendPolicy(item.weekend_policy),
    )


def _values(item: ScheduledItem) -> ScheduledInput:
    return ScheduledInput(
        item.name,
        TransactionDirection(item.direction),
        item.category_id,
        Money(item.amount_minor, item.currency),
        _rule(item),
        AmountMode(item.amount_mode),
        item.notes,
        item.auto_post,
        item.reminder_lead_days,
        item.loan_id,
    )


def _holidays(
    country: str | None, rule: RecurrenceRule
) -> holiday_calendars.HolidayBase | frozenset[date]:
    if country is None or not rule.uses_working_days:
        return frozenset()
    try:
        return holiday_calendars.country_holidays(country, language="en")
    except NotImplementedError:
        raise ValueError("unsupported_holidays") from None


def holidays_supported(country: str | None) -> bool:
    """Whether working-day rules can be computed for ``country`` (no country: weekends only)."""
    if country is None:
        return True
    try:
        holiday_calendars.country_holidays(country)
    except NotImplementedError:
        return False
    return True


def _horizon(today: date, months: int) -> date:
    year, month = divmod(today.year * 12 + today.month - 1 + months, 12)
    if year > MAX_YEAR:
        return date(MAX_YEAR, 12, 31)
    return date(year, month + 1, min(today.day, monthrange(year, month + 1)[1]))


def preview(factory: sessionmaker[Session], ctx: Context, rule: RecurrenceRule) -> list[date]:
    require_role(ctx, Role.VIEWER)
    with factory() as session:
        workspace = CurrentWorkspaceRepository(session, ctx).get()
        return occurrences(
            rule,
            ctx.clock.today(workspace.timezone),
            date(MAX_YEAR, 12, 31),
            _holidays(workspace.country_code, rule),
            limit=6,
        )


def _has_history(rows: list[ScheduledOccurrence]) -> bool:
    return any(row.status != OccurrenceStatus.PENDING for row in rows)


def _next_due(
    rows: list[ScheduledOccurrence],
    item: ScheduledItem,
    today: date,
    country: str | None,
    *,
    generates: bool,
) -> date | None:
    """The next pending date; beyond the generation horizon, the rule's next date."""
    upcoming = [
        row.due_date
        for row in rows
        if row.status == OccurrenceStatus.PENDING and row.due_date >= today
    ]
    if upcoming:
        return min(upcoming)
    if not generates:
        return None
    rule = _rule(item)
    try:
        dates = occurrences(rule, today, date(MAX_YEAR, 12, 31), _holidays(country, rule), limit=1)
    except ValueError:
        return None
    # A date the generator would already have created was posted or skipped: not "next".
    known = {row.nominal_date for row in rows} | {row.due_date for row in rows}
    return next((day for day in dates if day not in known), None)


def list_items(factory: sessionmaker[Session], ctx: Context) -> list[ScheduledView]:
    require_role(ctx, Role.VIEWER)
    with factory() as session:
        workspace = CurrentWorkspaceRepository(session, ctx).get()
        today = ctx.clock.today(workspace.timezone)
        occurrences_repository = ScheduledOccurrenceRepository(session, ctx)
        categories = CategoryRepository(session, ctx)
        result: list[ScheduledView] = []
        for row in ScheduledItemRepository(session, ctx).ordered():
            rows = occurrences_repository.for_item(row.id)
            category = categories.get(row.category_id)
            result.append(
                ScheduledView(
                    row.id,
                    _values(row),
                    row.paused_at is not None,
                    row.archived_at is not None,
                    row.freq == Frequency.ONCE and _has_history(rows),
                    _next_due(
                        rows,
                        row,
                        today,
                        workspace.country_code,
                        # Paused, archived or in an archived category: no new dates.
                        generates=row.paused_at is None
                        and row.archived_at is None
                        and category is not None
                        and category.archived_at is None,
                    ),
                    category.name if category is not None else "",
                    category.color if category is not None else "",
                )
            )
        return result


@dataclass(frozen=True, slots=True)
class OtherTaxView:
    """An active recurring item marked as a tax, for the Taxes page."""

    id: UUID
    name: str
    amount: Money
    freq: Frequency
    interval: int
    category_name: str
    next_due: date | None


def list_tax_items(factory: sessionmaker[Session], ctx: Context) -> list[OtherTaxView]:
    require_role(ctx, Role.VIEWER)
    with factory() as session:
        today = ctx.clock.today(ctx.workspace.timezone)
        occurrences_repository = ScheduledOccurrenceRepository(session, ctx)
        categories = CategoryRepository(session, ctx)
        result: list[OtherTaxView] = []
        for row in ScheduledItemRepository(session, ctx).tax_items():
            upcoming = [
                occurrence.due_date
                for occurrence in occurrences_repository.for_item(row.id)
                if occurrence.status == OccurrenceStatus.PENDING and occurrence.due_date >= today
            ]
            category = categories.get(row.category_id)
            result.append(
                OtherTaxView(
                    id=row.id,
                    name=row.name,
                    amount=Money(row.amount_minor, row.currency),
                    freq=Frequency(row.freq),
                    interval=row.interval,
                    category_name=category.name if category is not None else "",
                    next_due=min(upcoming) if upcoming else None,
                )
            )
        return result


def get_item(factory: sessionmaker[Session], ctx: Context, item_id: UUID) -> ScheduledInput:
    require_role(ctx, Role.VIEWER)
    with factory() as session:
        return _values(ScheduledItemRepository(session, ctx).get_or_raise(item_id))


def _open(day: date, closed: frozenset[YearMonth]) -> bool:
    return YearMonth.from_date(day) not in closed


def _remove_pending(
    session: Session, scope: WorkspaceScope, item_id: UUID, *, since: date | None
) -> list[ScheduledOccurrence]:
    """Delete the item's pending rows due on/after ``since`` (all when ``None``), except in
    closed months. Returns the rows that remain."""
    closed = MonthStateRepository(session, scope).closed_months()
    repository = ScheduledOccurrenceRepository(session, scope)
    remaining: list[ScheduledOccurrence] = []
    for row in repository.for_item(item_id):
        if (
            row.status == OccurrenceStatus.PENDING
            and (since is None or row.due_date >= since)
            and _open(row.due_date, closed)
        ):
            repository.delete(row)
        else:
            remaining.append(row)
    return remaining


def _loan_amounts(
    session: Session, scope: WorkspaceScope, loan_id: UUID, today: date
) -> tuple[list[tuple[date, int]] | None, int | None]:
    """Loan amounts as schedule rows, or one fixed amount for an installment plan."""
    try:
        from assetboard.services import loan_schedule, loans

        view = loans.load_loan_view_in_session(session, scope, loan_id, today)
        if view.kind is LoanKind.INSTALLMENT_PLAN:
            from assetboard.services.installment_plans import plan_installment_in_session

            return None, plan_installment_in_session(session, scope, loan_id)
        inputs = loan_schedule.schedule_inputs_from_view(view, today)
        schedule = loan_schedule.build_inputs_schedule(inputs)
    except (LoanValidationError, ScheduleError, NotFound):
        return None, None
    return [(row.date, row.installment_total.amount_minor) for row in schedule.rows], None


def _loan_amount(rows: list[tuple[date, int]] | None, fixed: int | None, due: date) -> int | None:
    if fixed is not None:
        return fixed
    if rows is None:
        return None
    for day, amount in rows:
        if day >= due:
            return amount
    return None


def refresh_loan_item_in_session(session: Session, ctx: Context, loan_id: UUID) -> int:
    """Update pending future amounts of the loan-linked item without pruning its horizon.

    Automatic refreshes must not delete occurrences a caller generated with a longer recurrence
    horizon; explicit Generate/Refresh does the full reconcile through ``save_item_in_session``.
    """
    items = [
        item
        for item in ScheduledItemRepository(session, ctx).ordered(active_only=True)
        if item.loan_id == loan_id
    ]
    if not items:
        return 0
    today = ctx.clock.today(ctx.workspace.timezone)
    rows, fixed = _loan_amounts(session, ctx, loan_id, today)
    occurrences = ScheduledOccurrenceRepository(session, ctx)
    updated = 0
    for item in items:
        for row in occurrences.for_item(item.id):
            if (
                row.status != OccurrenceStatus.PENDING
                or row.due_date < today
                or row.amount_overridden
            ):
                continue
            amount = _loan_amount(rows, fixed, row.due_date)
            if amount is None:
                continue
            occurrences.update(row.id, expected_minor=amount, amount_state=AmountState.ESTIMATED)
            updated += 1
    return updated


def _generate(
    session: Session,
    scope: WorkspaceScope,
    clock: Clock,
    item: ScheduledItem,
    horizon_months: int,
    *,
    include_past: bool = False,
) -> int:
    """Reconcile the item's rows with its rule (module docstring); returns rows created."""
    workspace = CurrentWorkspaceRepository(session, scope).get()
    today = clock.today(workspace.timezone)
    closed = MonthStateRepository(session, scope).closed_months()
    category = CategoryRepository(session, scope).get_or_raise(item.category_id)
    from_loan = item.amount_mode == AmountMode.FROM_LOAN.value
    loan_rows, loan_fixed = (
        _loan_amounts(session, scope, item.loan_id, today)
        if from_loan and item.loan_id is not None
        else (None, None)
    )
    repository = ScheduledOccurrenceRepository(session, scope)
    rows = repository.for_item(item.id)
    wanted: dict[date, date] = {}
    known: set[date] = set()
    if item.paused_at is None and item.archived_at is None and category.archived_at is None:
        rule = _rule(item)
        start = date(1900, 1, 1) if include_past else today
        # A pending row moved forward from an earlier nominal date (an overdue bill rescheduled
        # to next week) stays valid although that nominal date is outside today's window.
        moved = [
            row.nominal_date
            for row in rows
            if row.status == OccurrenceStatus.PENDING and row.rescheduled_at is not None
        ]
        lookback = max(date(1900, 1, 1), min([start, *moved]) - timedelta(days=31))
        horizon_end = _horizon(today, horizon_months)
        if item.freq == Frequency.ONCE:
            # A one-time item has exactly one date, which may be farther ahead than the regular
            # recurrence horizon (a planned payment). Include it, or every generation run would
            # prune its pending occurrence as "not wanted".
            horizon_end = max(horizon_end, rule.start_date)
        pairs = occurrences_with_nominal(
            rule,
            lookback,
            horizon_end,
            _holidays(workspace.country_code, rule),
        )
        known = {nominal for nominal, _ in pairs}
        wanted = {nominal: due for nominal, due in pairs if due >= start and _open(due, closed)}
    kept: set[date] = set()
    for row in rows:
        if (
            row.status != OccurrenceStatus.PENDING
            or row.due_date < today
            or not _open(row.due_date, closed)
        ):
            kept.add(row.nominal_date)
            continue
        due = wanted.get(row.nominal_date)
        if due is None and (row.rescheduled_at is None or row.nominal_date not in known):
            repository.delete(row)
            continue
        if due is not None and row.rescheduled_at is None:
            row.due_date = due
        row.direction = item.direction
        row.category_id = item.category_id
        row.currency = item.currency
        row.label = item.name
        if not row.amount_overridden:
            if from_loan:
                amount = _loan_amount(loan_rows, loan_fixed, row.due_date)
                row.expected_minor = amount or 0
                row.amount_state = AmountState.ESTIMATED
            else:
                row.expected_minor = item.amount_minor
                row.amount_state = (
                    AmountState.CONFIRMED
                    if item.amount_mode == AmountMode.FIXED
                    else AmountState.ESTIMATED
                )
        kept.add(row.nominal_date)
    missing = sorted(set(wanted) - kept)
    if item.freq == Frequency.ONCE and kept:
        # A one-time item never has more than one occurrence: once its row is history (or
        # overdue, or in a closed month), a date edit does not add another.
        missing = []
    for nominal in missing:
        due = wanted[nominal]
        if from_loan:
            expected = _loan_amount(loan_rows, loan_fixed, due) or 0
            amount_state = AmountState.ESTIMATED
        else:
            expected = item.amount_minor
            amount_state = (
                AmountState.CONFIRMED
                if item.amount_mode == AmountMode.FIXED
                else AmountState.ESTIMATED
            )
        repository.create(
            scheduled_item_id=item.id,
            direction=item.direction,
            category_id=item.category_id,
            nominal_date=nominal,
            due_date=due,
            expected_minor=expected,
            currency=item.currency,
            amount_state=amount_state,
            status=OccurrenceStatus.PENDING,
            generated_by="rule",
            label=item.name,
        )
    return len(missing)


def _generate_items(
    session: Session,
    scope: WorkspaceScope,
    clock: Clock,
    horizon_months: int,
    items: list[ScheduledItem],
) -> int:
    """Generate each item in its own savepoint: one failing item does not stop the others."""
    created = 0
    for item in items:
        item_id = item.id
        try:
            with session.begin_nested():
                created += _generate(session, scope, clock, item, horizon_months)
        except Exception as exc:
            # Identifiers and the exception type only in the message (no amounts), as the
            # app's unhandled-error log does.
            logger.error(
                "recurring_generation_failed workspace=%s item=%s exception_type=%s",
                scope.workspace.id,
                item_id,
                type(exc).__name__,
                exc_info=True,
            )
    return created


def generate_workspace(
    factory: sessionmaker[Session],
    scope: WorkspaceScope,
    clock: Clock,
    settings: Settings,
) -> int:
    """Trusted scheduler entry point; it has an explicit tenant scope, not an impersonated user."""

    def write(session: Session) -> int:
        CurrentWorkspaceRepository(session, scope).lock(exclusive=True)
        items = ScheduledItemRepository(session, scope).ordered(active_only=True)
        scheduled_created = _generate_items(
            session, scope, clock, settings.recurrence_horizon_months, items
        )
        income_created = generate_workspace_in_session(session, scope, clock, settings)
        return scheduled_created + income_created

    return run_immediate(factory, write)


def has_working_day_items(session: Session, scope: WorkspaceScope) -> bool:
    """Whether a non-archived item (paused ones too: they can resume) uses working days."""
    return any(
        item.archived_at is None and _rule(item).uses_working_days
        for item in ScheduledItemRepository(session, scope).ordered()
    )


def regenerate_working_day_items(
    session: Session, scope: WorkspaceScope, clock: Clock, horizon_months: int
) -> int:
    """After a workspace country change, inside the caller's exclusive-locked transaction."""
    items = [
        item
        for item in ScheduledItemRepository(session, scope).ordered(active_only=True)
        if _rule(item).uses_working_days
    ]
    return _generate_items(session, scope, clock, horizon_months, items)


def save_item(
    factory: sessionmaker[Session],
    ctx: Context,
    values: ScheduledInput,
    settings: Settings,
    *,
    item_id: UUID | None = None,
    include_past: bool = False,
    require_open: date | None = None,
    require_kind: str | None = None,
    is_tax: bool | None = None,
) -> UUID:
    """Create or update an item. ``is_tax`` marks an "other tax" (ADR-0022); ``None`` keeps
    the stored flag on an update (off on creation)."""
    require_role(ctx, Role.EDITOR)

    def write(session: Session) -> UUID:
        return save_item_in_session(
            session,
            ctx,
            values,
            settings,
            item_id=item_id,
            include_past=include_past,
            require_open=require_open,
            require_kind=require_kind,
            is_tax=is_tax,
        )

    return run_immediate(factory, write)


def save_item_in_session(
    session: Session,
    ctx: Context,
    values: ScheduledInput,
    settings: Settings,
    *,
    item_id: UUID | None = None,
    include_past: bool = False,
    require_open: date | None = None,
    require_kind: str | None = None,
    is_tax: bool | None = None,
) -> UUID:
    """``save_item`` inside the caller's write transaction.

    The ledger's future-date branch (issue #164) plans an edited entry while its own write is
    still open, and a second ``run_immediate`` would deadlock on SQLite, so the item is
    created through this seam instead. The checks and the audit are ``save_item``'s; the
    caller has checked the editor role and holds the write, and the exclusive workspace lock
    is taken again (harmless in the same transaction).
    """
    name = clean_description(values.name)
    notes = clean_description(values.notes)
    if not name:
        raise ValueError("invalid_item")
    if values.amount_mode is AmountMode.FROM_LOAN:
        if values.loan_id is None or values.amount.amount_minor != 0:
            raise ValueError("invalid_item")
    elif not 0 < values.amount.amount_minor <= MAX_AMOUNT_MINOR:
        raise ValueError("invalid_item")
    if values.amount_mode is not AmountMode.FROM_LOAN and values.loan_id is not None:
        raise ValueError("invalid_item")
    if values.reminder_lead_days is not None and not (
        0 <= values.reminder_lead_days <= MAX_LEAD_DAYS
    ):
        raise ValueError("invalid_reminder")
    require_role_now(session, ctx, Role.EDITOR)
    CurrentWorkspaceRepository(session, ctx).lock(exclusive=True)
    if require_open is not None:
        ensure_date_open(session, ctx, require_open)
    workspace = CurrentWorkspaceRepository(session, ctx).get()
    if values.amount.currency != workspace.base_currency:
        raise ValueError("invalid_currency")
    category = CategoryRepository(session, ctx).get_or_raise(values.category_id)
    if category.archived_at is not None:
        raise ValueError("invalid_category")
    if require_kind is not None and category.kind != require_kind:
        raise ValueError("category_kind_mismatch")
    # The category decides the direction: the form has no separate field, and an edit that
    # moves an item to a category of the other kind changes its direction with it.
    direction = category.kind
    if values.amount_mode is AmountMode.FROM_LOAN:
        if direction != "expense":
            raise ValueError("invalid_direction")
        loan_id = values.loan_id
        assert loan_id is not None
        loan = LoanRepository(session, ctx).get(loan_id)
        if loan is None or loan.archived_at is not None:
            raise ValueError("invalid_loan")
        if values.amount.currency != loan.currency:
            raise ValueError("invalid_currency")
    repository = ScheduledItemRepository(session, ctx)
    rule = normalised(values.rule)
    fields = {
        "name": name,
        "notes": notes,
        "direction": direction,
        "category_id": values.category_id,
        "amount_minor": values.amount.amount_minor,
        "currency": values.amount.currency,
        "amount_mode": values.amount_mode,
        "loan_id": values.loan_id,
        "start_date": rule.start_date,
        "end_date": rule.end_date,
        "max_count": rule.max_count,
        "freq": rule.freq,
        "interval": rule.interval,
        "weekdays": list(rule.weekdays),
        "month_day": str(rule.month_day),
        "month": rule.month,
        "weekend_policy": rule.weekend_policy,
        "auto_post": values.auto_post,
        "reminder_lead_days": values.reminder_lead_days,
    }
    if is_tax is not None:
        fields["is_tax"] = is_tax
    if item_id is None:
        item = repository.create(**fields)
    else:
        item = repository.get_or_raise(item_id)
        if item.archived_at is not None:
            raise ValueError("archived_item")
        item = repository.update(item_id, **fields)
    _generate(
        session,
        ctx,
        ctx.clock,
        item,
        settings.recurrence_horizon_months,
        include_past=include_past if item_id is None else False,
    )
    AuditEventRepository(session, ctx).record(
        actor_user_id=ctx.user.id,
        action="scheduled.updated" if item_id else "scheduled.created",
        entity_type="scheduled_item",
        entity_id=str(item.id),
        ts=ctx.clock.now(),
    )
    return item.id


def change_state(
    factory: sessionmaker[Session],
    ctx: Context,
    item_id: UUID,
    action: ItemAction,
    settings: Settings,
) -> None:
    require_role(ctx, Role.EDITOR)

    def write(session: Session) -> None:
        require_role_now(session, ctx, Role.EDITOR)
        CurrentWorkspaceRepository(session, ctx).lock(exclusive=True)
        repository = ScheduledItemRepository(session, ctx)
        item = repository.get_or_raise(item_id)
        if item.archived_at is not None:
            raise ValueError("archived_item")
        workspace = CurrentWorkspaceRepository(session, ctx).get()
        today = ctx.clock.today(workspace.timezone)
        audit_action = f"scheduled.{action}"
        if action == ItemAction.RESUME:
            item = repository.update(item.id, paused_at=None)
            _generate(session, ctx, ctx.clock, item, settings.recurrence_horizon_months)
        elif action == ItemAction.PAUSE:
            _remove_pending(session, ctx, item.id, since=today)
            repository.update(item.id, paused_at=ctx.clock.now())
        else:
            # Past pending rows mean nothing once the item is gone; only history remains.
            remaining = _remove_pending(session, ctx, item.id, since=None)
            if action == ItemAction.DELETE and not remaining:
                repository.delete(item.id)
            else:
                if action == ItemAction.DELETE:
                    audit_action = "scheduled.archive"
                repository.update(item.id, archived_at=ctx.clock.now())
        AuditEventRepository(session, ctx).record(
            actor_user_id=ctx.user.id,
            action=audit_action,
            entity_type="scheduled_item",
            entity_id=str(item_id),
            ts=ctx.clock.now(),
        )

    run_immediate(factory, write)


def delete_planned_occurrence(
    factory: sessionmaker[Session], ctx: Context, occurrence_id: UUID
) -> None:
    """Delete a one-time planned entry: its pending occurrence and the item itself.

    The Transactions page's Plan button creates a one-time item, so its expected row can be
    removed instead of confirmed or skipped. Recurring items are refused: a single expected row
    of a repeating rule is skipped, never used to delete the rule.
    """
    require_role(ctx, Role.EDITOR)

    def write(session: Session) -> None:
        require_role_now(session, ctx, Role.EDITOR)
        CurrentWorkspaceRepository(session, ctx).lock(exclusive=True)
        occurrences = ScheduledOccurrenceRepository(session, ctx)
        occurrence = occurrences.get_for_update(occurrence_id)
        if occurrence is None or occurrence.status != OccurrenceStatus.PENDING:
            raise ValueError("not_pending")
        item_id = occurrence.scheduled_item_id
        items = ScheduledItemRepository(session, ctx)
        item = items.get(item_id) if item_id is not None else None
        if item is None or item.freq != Frequency.ONCE:
            raise ValueError("not_planned")
        ensure_date_open(session, ctx, occurrence.due_date)
        remaining = _remove_pending(session, ctx, item.id, since=None)
        if remaining:
            items.update(item.id, archived_at=ctx.clock.now())
            action = "scheduled.archive"
        else:
            items.delete(item.id)
            action = "scheduled.delete"
        AuditEventRepository(session, ctx).record(
            actor_user_id=ctx.user.id,
            action=action,
            entity_type="scheduled_item",
            entity_id=str(item.id),
            ts=ctx.clock.now(),
        )

    run_immediate(factory, write)


@dataclass(frozen=True, slots=True)
class OneTimeInput:
    """A one-time payment as the Upcoming page enters it (no repeat fields)."""

    name: str
    direction: TransactionDirection
    category_id: UUID
    amount: Money
    day: date


def create_one_time(
    factory: sessionmaker[Session], ctx: Context, values: OneTimeInput, settings: Settings
) -> UUID:
    """Create a one-time item and its pending occurrence (the Upcoming page's "Add one-time
    payment"). The category must match the chosen direction; a past date gives an overdue
    occurrence, a date in a closed month is refused (``MonthClosed``)."""
    return save_item(
        factory,
        ctx,
        ScheduledInput(
            name=values.name,
            direction=values.direction,
            category_id=values.category_id,
            amount=values.amount,
            rule=RecurrenceRule(
                start_date=values.day, freq=Frequency.ONCE, weekend_policy=WeekendPolicy.NONE
            ),
        ),
        settings,
        include_past=True,
        require_open=values.day,
        require_kind=values.direction.value,
    )


def update_one_time(
    factory: sessionmaker[Session],
    ctx: Context,
    occurrence_id: UUID,
    values: OneTimeInput,
    *,
    mode: EntryMode = EntryMode.AUTO,
) -> TransactionView | None:
    """Change a pending one-time payment from its Upcoming row: description, amount, date and
    category, on the item and its occurrence together (an overdue one moves too). Recurring
    items are refused (``not_planned``); the old and the new date must be in open months.

    A date today or in the past **posts** a payment that was still dated in the future
    (issue #164): the future date that made it a plan is gone, so the plan is replaced by the
    transaction entering that date directly would create, and that transaction is returned
    (``None`` when the payment stays a plan). An overdue one-time payment is already dated
    today or earlier, so it keeps its "not confirmed yet" meaning and stays a plan however
    it is edited.
    """
    require_role(ctx, Role.EDITOR)
    name = clean_description(values.name)
    if not name or not 0 < values.amount.amount_minor <= MAX_AMOUNT_MINOR:
        raise ValueError("invalid_item")

    def write(session: Session) -> TransactionView | None:
        require_role_now(session, ctx, Role.EDITOR)
        CurrentWorkspaceRepository(session, ctx).lock(exclusive=True)
        occurrences_repository = ScheduledOccurrenceRepository(session, ctx)
        occurrence = occurrences_repository.get_for_update(occurrence_id)
        if occurrence is None:
            raise NotFound
        items = ScheduledItemRepository(session, ctx)
        item = (
            items.get(occurrence.scheduled_item_id)
            if occurrence.scheduled_item_id is not None
            else None
        )
        if item is None or item.freq != Frequency.ONCE or item.archived_at is not None:
            raise ValueError("not_planned")
        if occurrence.status != OccurrenceStatus.PENDING:
            raise ValueError("not_pending")
        ensure_date_open(session, ctx, occurrence.due_date)
        ensure_date_open(session, ctx, values.day)
        workspace = CurrentWorkspaceRepository(session, ctx).get()
        if values.amount.currency != workspace.base_currency:
            raise ValueError("invalid_currency")
        category = CategoryRepository(session, ctx).get_or_raise(values.category_id)
        if category.archived_at is not None:
            raise ValueError("invalid_category")
        if category.kind != values.direction.value:
            raise ValueError("category_kind_mismatch")
        today = ctx.clock.today(workspace.timezone)
        auto_record = mode is EntryMode.AUTO and occurrence.due_date > today >= values.day
        if mode is EntryMode.RECORD or auto_record:
            return _post_one_time_in_session(session, ctx, item, values, name, category)
        items.update(
            item.id,
            name=name,
            direction=category.kind,
            category_id=category.id,
            amount_minor=values.amount.amount_minor,
            currency=values.amount.currency,
            start_date=values.day,
        )
        occurrences_repository.update(
            occurrence.id,
            label=name,
            direction=category.kind,
            category_id=category.id,
            expected_minor=values.amount.amount_minor,
            currency=values.amount.currency,
            amount_state=AmountState.CONFIRMED
            if item.amount_mode == AmountMode.FIXED
            else AmountState.ESTIMATED,
            amount_overridden=False,
            nominal_date=values.day,
            due_date=values.day,
            rescheduled_at=None,
        )
        AuditEventRepository(session, ctx).record(
            actor_user_id=ctx.user.id,
            action="scheduled.updated",
            entity_type="scheduled_item",
            entity_id=str(item.id),
            ts=ctx.clock.now(),
        )
        return None

    return run_immediate(factory, write)


def _post_one_time_in_session(
    session: Session,
    ctx: Context,
    item: ScheduledItem,
    values: OneTimeInput,
    name: str,
    category: Category,
) -> TransactionView:
    """Replace a future one-time plan with the transaction its new date means (issue #164).

    The mirror of the ledger's future-date branch: entering that date on the Transactions
    page would create a manual transaction, so the edit does. The item and its occurrence
    are removed exactly as ``delete_planned_occurrence`` removes them; the audits are the
    standard pair (``transaction.created`` and ``scheduled.delete``/``scheduled.archive``).
    """
    from assetboard.services.transactions import TransactionView

    transactions = TransactionRepository(session, ctx)
    row = transactions.create(
        direction=category.kind,
        day=values.day,
        amount_minor=values.amount.amount_minor,
        currency=values.amount.currency,
        category_id=category.id,
        description=name,
        description_key=description_key(name),
        source=Source.MANUAL.value,
        created_by_user_id=ctx.user.id,
    )
    items = ScheduledItemRepository(session, ctx)
    remaining = _remove_pending(session, ctx, item.id, since=None)
    if remaining:
        items.update(item.id, archived_at=ctx.clock.now())
        action = "scheduled.archive"
    else:
        items.delete(item.id)
        action = "scheduled.delete"
    audit = AuditEventRepository(session, ctx)
    audit.record(
        actor_user_id=ctx.user.id,
        action="transaction.created",
        entity_type="transaction",
        entity_id=str(row.id),
        ts=ctx.clock.now(),
        data={
            "date": row.date.isoformat(),
            "direction": row.direction,
            "category": category.name,
            "amount": str(Money(row.amount_minor, row.currency).to_decimal()),
            "currency": row.currency,
        },
    )
    audit.record(
        actor_user_id=ctx.user.id,
        action=action,
        entity_type="scheduled_item",
        entity_id=str(item.id),
        ts=ctx.clock.now(),
    )
    return TransactionView(
        id=row.id,
        direction=row.direction,
        date=row.date,
        amount=Money(row.amount_minor, row.currency),
        description=row.description,
        category_id=row.category_id,
        category_name=category.name,
        category_color=category.color,
        category_archived=category.archived_at is not None,
        source=row.source,
    )


def category_usage(session: Session, ctx: Context) -> dict[UUID, CategoryUsage]:
    counts: dict[UUID, int] = {}
    for repository in (
        ScheduledItemRepository(session, ctx),
        ScheduledOccurrenceRepository(session, ctx),
    ):
        for key, count in repository.category_counts().items():
            counts[key] = counts.get(key, 0) + count
    return {key: CategoryUsage(references=count) for key, count in counts.items()}


def workspace_has_scheduled_amounts(session: Session, ctx: Context) -> bool:
    return ScheduledItemRepository(session, ctx).any_exists()
