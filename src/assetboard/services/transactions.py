"""Transactions (F2.2 part A): create, edit, soft delete, undo, month lists and autocomplete.

Every member may read; writes need ``editor``. Each write runs in one ``BEGIN IMMEDIATE``
transaction (``run_immediate``) that re-reads the actor's role (``require_role_now``) and then
follows the closed-month guard of F2.5 before changing anything:

* create: ``ensure_date_open`` for the new date;
* edit: ``lock_month_writes`` **before** reading the stored row, then ``ensure_date_open`` for
  its old date and, when the month changes, for the new one;
* soft delete and undo: ``lock_month_writes``, read the row, ``ensure_date_open`` for its date.

Deleting a transaction posted from a scheduled occurrence (F3.2) returns that occurrence to
pending in the same write (its due month must be open too); restoring it re-links the
occurrence only if it is still pending and unlinked (``services.occurrences``).

**A future date is a plan on every path (issue #164, owner decision of 2026-11-04).** An
entry dated after today (workspace time zone) is never an actual transaction: ``create_entry``
plans it, and ``update_transaction`` does the same, replacing the edited row with the one-time
recurring item the create path produces (the transaction no longer exists; the row is
soft-deleted with the edited values) and returning ``PlannedView``. A payment posted from a
recurring item (``source`` ``recurring``/``recurring_auto``) cannot be moved into the future:
its date belongs to its occurrence, so the edit is refused (``future_date_recurring``). The
reverse holds on the Upcoming page (``services.scheduled.update_one_time``): a one-time plan
moved to today or a past date becomes a manual transaction. Undo never brings a future-dated
row back as a posted entry (``UndoFutureDated``; ``pending_undo`` returns ``None``).

Edit, delete and undo read the stored row with ``get_for_update`` (``FOR UPDATE`` on
PostgreSQL, after the workspace lock), so concurrent writes to the same row are serialised.

Amounts are positive minor units in the workspace's base currency, read from the workspace row
inside the write (after the lock), not from the possibly stale ``Context``. Once any
transaction exists (soft-deleted ones included) the base currency cannot change
(``workspace_has_transactions`` is one of ``services.workspaces.BASE_CURRENCY_LOCKS``).

A soft-deleted row can be restored by any editor or owner within ``UNDO_WINDOW`` (10 s) of its
deletion, measured with the injected clock. Writes are audited (``transaction.*``) with the
date, direction, category name and amount, never the description: audit rows are append-only,
so free text written there could never be erased.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy.orm import Session, sessionmaker

from assetboard.db.engine import run_immediate
from assetboard.db.models.api import ApiTransactionKey
from assetboard.db.models.ledger import Category, Transaction
from assetboard.db.repositories import (
    ApiTokenRepository,
    ApiTransactionKeyRepository,
    AuditEventRepository,
    CategoryRepository,
    CurrentWorkspaceRepository,
    DescriptionMatch,
    InvestmentTransactionRepository,
    NotFound,
    TransactionRepository,
)
from assetboard.domain.money import Money
from assetboard.domain.months import YearMonth
from assetboard.domain.transactions import (
    MAX_AMOUNT_MINOR,
    UNDO_WINDOW,
    EntryError,
    Source,
    TransactionDirection,
    amount_minor,
    clean_description,
    description_key,
    parse_entry_date,
)
from assetboard.i18n.numbers import parse_amount
from assetboard.services import occurrences
from assetboard.services.api_tokens import ApiAccess, InvalidApiToken
from assetboard.services.category_usage import CategoryUsage
from assetboard.services.context import Context, Role, require_role, require_role_now
from assetboard.services.months import ensure_date_open, lock_month_writes

if TYPE_CHECKING:
    from assetboard.config import Settings

SUGGESTION_LIMIT = 8


class TransactionError(Exception):
    code = "invalid"


class InvalidTransaction(TransactionError):
    """One or more fields are invalid; ``errors`` maps field to error code.

    Fields: ``direction``, ``day``, ``amount``, ``description``, ``category``.
    """

    def __init__(self, errors: Mapping[str, str]) -> None:
        super().__init__(", ".join(f"{field}={code}" for field, code in errors.items()))
        self.errors = dict(errors)


class UndoExpired(TransactionError):
    """The undo window (10 seconds after the deletion) has passed."""

    code = "undo_expired"


class UndoFutureDated(TransactionError):
    """A future-dated row was never a posted entry: it became a plan (issue #164).

    Undoing would restore a transaction for a date the ledger only ever plans, so the real
    undo is editing the plan's date back to today or earlier (the reverse conversion).
    """

    code = "undo_future_dated"


class InvestmentIncomeLinked(TransactionError):
    """A ledger row created by a dividend is managed only through that dividend."""

    code = "investment_income_linked"

    def __init__(self, investment_transaction_id: UUID) -> None:
        super().__init__("investment income is linked to a dividend")
        self.investment_transaction_id = investment_transaction_id


@dataclass(frozen=True, slots=True)
class TransactionView:
    id: UUID
    direction: str
    date: date
    amount: Money
    description: str
    category_id: UUID
    category_name: str
    category_color: str
    category_archived: bool
    source: str
    investment_transaction_id: UUID | None = None

    @property
    def month(self) -> YearMonth:
        return YearMonth.from_date(self.date)


@dataclass(frozen=True, slots=True)
class PlannedView:
    """An entry with a future date, planned as a one-time recurring item instead of a
    transaction. The route shows it as a pending occurrence of its month."""

    item_id: UUID
    direction: str
    date: date
    amount: Money
    description: str
    category_id: UUID

    @property
    def month(self) -> YearMonth:
        return YearMonth.from_date(self.date)


@dataclass(frozen=True, slots=True)
class MonthTransactions:
    month: YearMonth
    expense: tuple[TransactionView, ...]
    income: tuple[TransactionView, ...]


@dataclass(frozen=True, slots=True)
class DeletedTransaction:
    id: UUID
    month: YearMonth
    undo_until: datetime  # UTC; undo is refused after this
    can_undo: bool  # a future-dated tombstone has no undo


@dataclass(frozen=True, slots=True)
class Suggestion:
    description: str
    category_id: UUID | None  # None: every category it was used with is archived


@dataclass(frozen=True, slots=True)
class _Entry:
    day: date
    amount: Decimal
    description: str
    key: str


# Validation (before any database work)


def _direction(value: str) -> TransactionDirection:
    try:
        return TransactionDirection(value)
    except ValueError:
        raise InvalidTransaction({"direction": "invalid_direction"}) from None


def _entry(
    *,
    month: YearMonth,
    day: str,
    amount: str,
    description: str,
    category_id: UUID | None,
    locale: str,
    currency: str,
) -> _Entry:
    """Parse every field, collecting all errors (the form shows them together)."""
    errors: dict[str, str] = {}
    parsed_day: date | None = None
    parsed_amount: Decimal | None = None
    cleaned = ""
    try:
        parsed_day = parse_entry_date(day, month)
    except EntryError as exc:
        errors["day"] = exc.code
    try:
        parsed_amount = parse_amount(amount, locale)
    except ValueError:
        errors["amount"] = "invalid_amount"
    else:
        try:
            amount_minor(parsed_amount, currency)
        except EntryError as exc:
            errors["amount"] = exc.code
    try:
        cleaned = clean_description(description)
    except EntryError as exc:
        errors["description"] = exc.code
    if category_id is None:
        errors["category"] = "category_required"
    if errors or parsed_day is None or parsed_amount is None:
        raise InvalidTransaction(errors)
    return _Entry(parsed_day, parsed_amount, cleaned, description_key(cleaned))


def _minor(amount: Decimal, currency: str) -> int:
    try:
        return amount_minor(amount, currency)
    except EntryError as exc:
        raise InvalidTransaction({"amount": exc.code}) from None


def _category(
    session: Session,
    ctx: Context,
    category_id: UUID,
    direction: str,
    *,
    keep: UUID | None = None,
) -> Category:
    """The category for an entry: same workspace, kind = direction, active (unless kept)."""
    category = CategoryRepository(session, ctx).get(category_id)
    if category is None:
        raise InvalidTransaction({"category": "invalid_category"})
    if category.kind != direction:
        raise InvalidTransaction({"category": "category_kind_mismatch"})
    if category.archived_at is not None and category.id != keep:
        raise InvalidTransaction({"category": "category_archived"})
    return category


# Views and audit


def _forbid_linked_income(session: Session, ctx: Context, row: Transaction) -> None:
    if row.source != Source.INVESTMENT.value:
        return
    linked = InvestmentTransactionRepository(session, ctx).for_income_transaction(row.id)
    if linked is not None:
        raise InvestmentIncomeLinked(linked.id)


def _view(
    row: Transaction,
    category: Category,
    investment_transaction_id: UUID | None = None,
) -> TransactionView:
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
        investment_transaction_id=investment_transaction_id,
    )


def _amount_text(minor: int, currency: str) -> str:
    """The amount as a plain decimal (``12.50``), as stored in audit data."""
    return str(Money(minor, currency).to_decimal())


def _audit(
    session: Session,
    ctx: Context,
    action: str,
    row: Transaction,
    category: Category,
    extra: Mapping[str, str] | None = None,
) -> None:
    data: dict[str, str | int | bool] = {
        "date": row.date.isoformat(),
        "direction": row.direction,
        "category": category.name,
        "amount": _amount_text(row.amount_minor, row.currency),
        "currency": row.currency,
    }
    data |= dict(extra or {})
    AuditEventRepository(session, ctx).record(
        actor_user_id=ctx.user.id,
        action=action,
        entity_type="transaction",
        entity_id=str(row.id),
        ts=ctx.clock.now(),
        data=data,
    )


def _live_row(
    repository: TransactionRepository, transaction_id: UUID, *, lock: bool = False
) -> Transaction:
    """A non-deleted row of this workspace; ``NotFound`` otherwise."""
    row = repository.get_for_update(transaction_id) if lock else repository.get(transaction_id)
    if row is None or row.deleted_at is not None:
        raise NotFound
    return row


# Reads (every member)


def list_month(factory: sessionmaker[Session], ctx: Context, month: YearMonth) -> MonthTransactions:
    """The month's non-deleted transactions, by date and then entry order."""
    require_role(ctx, Role.VIEWER)
    with factory() as session:
        rows = TransactionRepository(session, ctx).for_month(month)
        categories = {c.id: c for c in CategoryRepository(session, ctx).ordered()}
        links = InvestmentTransactionRepository(session, ctx).income_links([row.id for row in rows])
        views = [_view(row, categories[row.category_id], links.get(row.id)) for row in rows]
    return MonthTransactions(
        month=month,
        expense=tuple(v for v in views if v.direction == TransactionDirection.EXPENSE),
        income=tuple(v for v in views if v.direction == TransactionDirection.INCOME),
    )


def get_transaction(
    factory: sessionmaker[Session], ctx: Context, transaction_id: UUID
) -> TransactionView:
    """One non-deleted transaction; ``NotFound`` otherwise (also for another workspace's)."""
    require_role(ctx, Role.VIEWER)
    with factory() as session:
        row = _live_row(TransactionRepository(session, ctx), transaction_id)
        category = CategoryRepository(session, ctx).get_or_raise(row.category_id)
        linked = InvestmentTransactionRepository(session, ctx).for_income_transaction(row.id)
        return _view(row, category, linked.id if linked is not None else None)


def suggest_descriptions(
    factory: sessionmaker[Session],
    ctx: Context,
    *,
    direction: str,
    prefix: str,
    limit: int = SUGGESTION_LIMIT,
) -> list[Suggestion]:
    """Earlier descriptions of ``direction`` starting with ``prefix`` (any case), most used first.

    Each suggestion carries the active category it was used with most often (ties: the most
    recently used, then the category order). Deleted transactions do not count; archived
    categories are never suggested.
    """
    require_role(ctx, Role.VIEWER)
    wanted = _direction(direction)
    key = description_key(prefix)
    if not key or limit <= 0:
        return []
    with factory() as session:
        repository = TransactionRepository(session, ctx)
        keys = repository.description_keys(direction=wanted.value, key_prefix=key, limit=limit)
        details = repository.description_details(direction=wanted.value, keys=keys)
        order = {
            c.id: c.sort_order
            for c in CategoryRepository(session, ctx).ordered(wanted.value)
            if c.archived_at is None
        }
    return _suggestions(keys, details, order)


def _rank(uses: int, last: date) -> tuple[int, int]:
    """Sort key: most used first, then most recently used."""
    return (-uses, -last.toordinal())


def _suggestions(
    keys: list[str], details: list[DescriptionMatch], order: Mapping[UUID, int]
) -> list[Suggestion]:
    """One suggestion per key, in the ranked order of ``keys``."""
    spellings: dict[str, dict[str, tuple[int, date]]] = {key: {} for key in keys}
    categories: dict[str, dict[UUID, tuple[int, date]]] = {key: {} for key in keys}
    for match in details:
        uses, last = spellings[match.description_key].get(match.description, (0, date.min))
        spellings[match.description_key][match.description] = (
            uses + match.uses,
            max(last, match.last_date),
        )
        if match.category_id in order:  # active categories of the direction only
            used = categories[match.description_key]
            uses, last = used.get(match.category_id, (0, date.min))
            used[match.category_id] = (uses + match.uses, max(last, match.last_date))
    suggestions: list[Suggestion] = []
    for key in keys:
        texts, used = spellings[key], categories[key]
        if not texts:
            continue
        spelling = min(texts, key=lambda text: (_rank(*texts[text]), text))
        category = min(used, key=lambda cid: (_rank(*used[cid]), order[cid])) if used else None
        suggestions.append(Suggestion(spelling, category))
    return suggestions


# Writes (editors and owners)


def create_transaction(
    factory: sessionmaker[Session],
    ctx: Context,
    *,
    month: YearMonth,
    direction: str,
    day: str,
    amount: str,
    description: str,
    category_id: UUID | None,
    locale: str,
) -> TransactionView:
    """Add a transaction. ``day`` is a day of ``month`` or a full date (any month)."""
    require_role(ctx, Role.EDITOR)
    wanted = _direction(direction)
    entry = _entry(
        month=month,
        day=day,
        amount=amount,
        description=description,
        category_id=category_id,
        locale=locale,
        currency=ctx.workspace.base_currency,
    )
    assert category_id is not None  # checked by _entry
    return _create_transaction(factory, ctx, entry=entry, wanted=wanted, category_id=category_id)


class IdempotencyConflict(Exception):
    pass


def create_api_transaction(
    factory: sessionmaker[Session],
    access: ApiAccess,
    *,
    day: date,
    direction: str,
    amount: Money,
    description: str,
    category_id: UUID,
    key: str | None,
) -> UUID:
    """Create an actual transaction and remember its response in the same transaction."""
    access.require_write()
    ctx = access.context
    wanted = _direction(direction)
    if day > ctx.clock.today(ctx.workspace.timezone):
        raise InvalidTransaction({"day": "future_date"})
    entry = _entry(
        month=YearMonth.from_date(day),
        day=day.isoformat(),
        amount=format(amount.to_decimal(), "f"),
        description=description,
        category_id=category_id,
        locale="en",
        currency=amount.currency,
    )
    request_hash = hashlib.sha256(
        json.dumps(
            [
                day.isoformat(),
                direction,
                amount.amount_minor,
                amount.currency,
                description,
                str(category_id),
            ]
        ).encode()
    ).hexdigest()

    def write(session: Session) -> UUID:
        workspace = CurrentWorkspaceRepository(session, ctx)
        workspace.lock(exclusive=False)
        require_role_now(session, ctx, Role.EDITOR)
        token = ApiTokenRepository(session, ctx).lock(access.token_id)
        if (
            token is None
            or token.revoked_at is not None
            or token.expires_at is not None
            and token.expires_at <= ctx.clock.now()
        ):
            raise InvalidApiToken
        keys = ApiTransactionKeyRepository(session, ctx)
        prior = keys.find(access.token_id, key) if key is not None else None
        if prior is not None:
            if prior.request_hash != request_hash:
                raise IdempotencyConflict
            return prior.transaction_id
        if workspace.get().base_currency != amount.currency:
            raise InvalidTransaction({"amount": "currency_mismatch"})
        result = _create_transaction_in_session(
            session, ctx, entry=entry, wanted=wanted, category_id=category_id
        )
        if key is not None:
            keys.add(
                ApiTransactionKey(
                    token_id=access.token_id,
                    key=key,
                    request_hash=request_hash,
                    transaction_id=result.id,
                )
            )
        return result.id

    return run_immediate(factory, write)


def create_entry(
    factory: sessionmaker[Session],
    ctx: Context,
    *,
    settings: Settings,
    month: YearMonth,
    direction: str,
    day: str,
    amount: str,
    description: str,
    category_id: UUID | None,
    locale: str,
) -> TransactionView | PlannedView:
    """Add an entry, or plan it as a one-time recurring item when its date is in the future.

    The form has one button; the date decides. A planned entry gets a pending occurrence, so it
    shows in the target month and in Upcoming, where it is edited or deleted (the Recurring page
    does not list one-time items).
    """
    require_role(ctx, Role.EDITOR)
    wanted = _direction(direction)
    entry = _entry(
        month=month,
        day=day,
        amount=amount,
        description=description,
        category_id=category_id,
        locale=locale,
        currency=ctx.workspace.base_currency,
    )
    assert category_id is not None  # checked by _entry
    if entry.day <= ctx.clock.today(ctx.workspace.timezone):
        return _create_transaction(
            factory, ctx, entry=entry, wanted=wanted, category_id=category_id
        )
    if not entry.description:
        # A one-time recurring item needs a name; an ordinary past transaction may be blank.
        raise InvalidTransaction({"description": "description_required_for_plan"})
    return _plan_entry(factory, ctx, settings, entry=entry, wanted=wanted, category_id=category_id)


def _create_transaction(
    factory: sessionmaker[Session],
    ctx: Context,
    *,
    entry: _Entry,
    wanted: TransactionDirection,
    category_id: UUID,
) -> TransactionView:
    def write(session: Session) -> TransactionView:
        return _create_transaction_in_session(
            session, ctx, entry=entry, wanted=wanted, category_id=category_id
        )

    return run_immediate(factory, write)


def _create_transaction_in_session(
    session: Session,
    ctx: Context,
    *,
    entry: _Entry,
    wanted: TransactionDirection,
    category_id: UUID,
) -> TransactionView:
    """``_create_transaction`` inside the caller's write transaction.

    Parse-level validation already happened in ``_entry``; the role, month guard, category
    check and audit are this function's, exactly as the public write runs them.
    """
    require_role_now(session, ctx, Role.EDITOR)
    ensure_date_open(session, ctx, entry.day)  # takes the month-write lock first
    currency = CurrentWorkspaceRepository(session, ctx).get().base_currency
    minor = _minor(entry.amount, currency)
    category = _category(session, ctx, category_id, wanted.value)
    row = TransactionRepository(session, ctx).create(
        direction=wanted.value,
        day=entry.day,
        amount_minor=minor,
        currency=currency,
        category_id=category.id,
        description=entry.description,
        description_key=entry.key,
        source=Source.MANUAL.value,
        created_by_user_id=ctx.user.id,
    )
    _audit(session, ctx, "transaction.created", row, category)
    return _view(row, category)


def _plan_entry(
    factory: sessionmaker[Session],
    ctx: Context,
    settings: Settings,
    *,
    entry: _Entry,
    wanted: TransactionDirection,
    category_id: UUID,
) -> PlannedView:
    """Create the one-time recurring item and its pending occurrence (in one write)."""

    def write(session: Session) -> PlannedView:
        return _plan_entry_in_session(
            session,
            ctx,
            settings,
            entry=entry,
            wanted=wanted,
            category_id=category_id,
            require_open=entry.day,
        )

    return run_immediate(factory, write)


def _plan_entry_in_session(
    session: Session,
    ctx: Context,
    settings: Settings,
    *,
    entry: _Entry,
    wanted: TransactionDirection,
    category_id: UUID,
    require_open: date | None,
) -> PlannedView:
    """``_plan_entry`` inside the caller's write transaction (the ledger's future-date branch)."""
    from assetboard.domain.recurrence import Frequency, RecurrenceRule, WeekendPolicy
    from assetboard.services.scheduled import ScheduledInput, save_item_in_session

    currency = CurrentWorkspaceRepository(session, ctx).get().base_currency
    try:
        minor = amount_minor(entry.amount, currency)
    except EntryError as exc:
        raise InvalidTransaction({"amount": exc.code}) from None
    try:
        item_id = save_item_in_session(
            session,
            ctx,
            ScheduledInput(
                name=entry.description,
                # Kept for the input contract; save_item takes the direction from the category.
                direction=wanted,
                category_id=category_id,
                amount=Money(minor, currency),
                rule=RecurrenceRule(
                    start_date=entry.day,
                    freq=Frequency.ONCE,
                    weekend_policy=WeekendPolicy.NONE,
                ),
                auto_post=False,
            ),
            settings,
            require_open=require_open,
            require_kind=wanted.value,
        )
    except ValueError as exc:
        if str(exc) in {"invalid_category", "category_kind_mismatch"}:
            raise InvalidTransaction({"category": str(exc)}) from None
        raise InvalidTransaction({"amount": "invalid_amount"}) from None
    return PlannedView(
        item_id=item_id,
        direction=wanted.value,
        date=entry.day,
        amount=Money(minor, currency),
        description=entry.description,
        category_id=category_id,
    )


def update_transaction(
    factory: sessionmaker[Session],
    ctx: Context,
    transaction_id: UUID,
    *,
    settings: Settings,
    month: YearMonth,
    day: str,
    amount: str,
    description: str,
    category_id: UUID | None,
    locale: str,
) -> TransactionView | PlannedView:
    """Change a transaction's date, amount, description or category (not its direction).

    Both the stored month and, when the date moves, the new month must be open. An archived
    category may stay on the row but cannot be chosen anew.

    A new date after today (workspace time zone) makes the edit the plan ``create_entry`` would
    create: the edited row is soft-deleted and replaced by the one-time item and its pending
    occurrence, in the same write (issue #164). A payment posted from a recurring item cannot
    be moved there — its date belongs to its occurrence — so it is refused with
    ``future_date_recurring`` and the row stays unchanged.
    """
    require_role(ctx, Role.EDITOR)
    entry = _entry(
        month=month,
        day=day,
        amount=amount,
        description=description,
        category_id=category_id,
        locale=locale,
        currency=ctx.workspace.base_currency,
    )
    assert category_id is not None  # checked by _entry

    def write(session: Session) -> TransactionView | PlannedView:
        require_role_now(session, ctx, Role.EDITOR)
        # The lock comes before reading the row whose date the guard checks (F2.5).
        lock_month_writes(session, ctx)
        repository = TransactionRepository(session, ctx)
        row = _live_row(repository, transaction_id, lock=True)
        _forbid_linked_income(session, ctx, row)
        ensure_date_open(session, ctx, row.date)
        if YearMonth.from_date(entry.day) != YearMonth.from_date(row.date):
            ensure_date_open(session, ctx, entry.day)
        workspace = CurrentWorkspaceRepository(session, ctx).get()
        today = ctx.clock.today(workspace.timezone)
        future = entry.day > today
        if future and row.source in (Source.RECURRING.value, Source.RECURRING_AUTO.value):
            raise InvalidTransaction({"day": "future_date_recurring"})
        minor = _minor(entry.amount, row.currency)
        category = _category(session, ctx, category_id, row.direction, keep=row.category_id)
        if future:
            if not entry.description:
                # The same rule as the create path: a planned entry needs a name.
                raise InvalidTransaction({"description": "description_required_for_plan"})
            if category.archived_at is not None:
                raise InvalidTransaction({"category": "category_archived"})
            return _replace_with_plan(
                session,
                ctx,
                settings,
                row=row,
                repository=repository,
                entry=entry,
                wanted=TransactionDirection(row.direction),
                category=category,
            )
        previous_date, previous_minor = row.date, row.amount_minor
        changes: dict[str, object] = {
            name: value
            for name, value in (
                ("date", entry.day),
                ("amount_minor", minor),
                ("description", entry.description),
                ("category_id", category.id),
            )
            if getattr(row, name) != value
        }
        if not changes:
            return _view(row, category)
        if "description" in changes:
            changes["description_key"] = entry.key
        repository.update(row.id, **changes)
        extra = {
            "fields": ",".join(
                sorted(
                    {"amount_minor": "amount", "category_id": "category"}.get(name, name)
                    for name in changes
                    if name != "description_key"
                )
            )
        }
        if "date" in changes:
            extra["previous_date"] = previous_date.isoformat()
        if "amount_minor" in changes:
            extra["previous_amount"] = _amount_text(previous_minor, row.currency)
        _audit(session, ctx, "transaction.updated", row, category, extra)
        return _view(row, category)

    return run_immediate(factory, write)


def _replace_with_plan(
    session: Session,
    ctx: Context,
    settings: Settings,
    *,
    row: Transaction,
    repository: TransactionRepository,
    entry: _Entry,
    wanted: TransactionDirection,
    category: Category,
) -> PlannedView:
    """Soft-delete the edited row and plan its future date instead (issue #164).

    The row keeps the values the edit submitted, so the tombstone records what the user meant
    to save; the audits are the pair the create path and a deletion produce
    (``transaction.deleted`` and ``scheduled.created``). The description never enters audit
    data.
    """
    repository.update(
        row.id,
        date=entry.day,
        amount_minor=_minor(entry.amount, row.currency),
        description=entry.description,
        description_key=entry.key,
        category_id=category.id,
        deleted_at=ctx.clock.now(),
    )
    _audit(session, ctx, "transaction.deleted", row, category)
    return _plan_entry_in_session(
        session,
        ctx,
        settings,
        entry=entry,
        wanted=wanted,
        category_id=category.id,
        require_open=None,  # the edit already guarded the old and the new date
    )


def set_amount_in_session(
    session: Session, ctx: Context, transaction_id: UUID, amount_minor: int
) -> None:
    """Change only a live transaction's amount inside the caller's ``run_immediate`` write.

    For services that recalculate a posted amount (F3.4 "Update the transaction"). The caller
    has checked the editor role with ``require_role_now``; the closed-month guard and the
    ``transaction.updated`` audit are the same as ``update_transaction``'s.
    """
    require_role(ctx, Role.EDITOR)
    if not 0 < amount_minor <= MAX_AMOUNT_MINOR:
        raise InvalidTransaction({"amount": "invalid_amount"})
    lock_month_writes(session, ctx)
    repository = TransactionRepository(session, ctx)
    row = _live_row(repository, transaction_id, lock=True)
    ensure_date_open(session, ctx, row.date)
    if row.amount_minor == amount_minor:
        return
    previous_minor = row.amount_minor
    repository.update(row.id, amount_minor=amount_minor)
    category = CategoryRepository(session, ctx).get_or_raise(row.category_id)
    _audit(
        session,
        ctx,
        "transaction.updated",
        row,
        category,
        {"fields": "amount", "previous_amount": _amount_text(previous_minor, row.currency)},
    )


def delete_transaction(
    factory: sessionmaker[Session], ctx: Context, transaction_id: UUID
) -> DeletedTransaction:
    """Soft-delete a transaction; it can be restored within ``UNDO_WINDOW``.

    Deleting an already deleted row changes nothing and records nothing.
    """
    require_role(ctx, Role.EDITOR)

    def write(session: Session) -> DeletedTransaction:
        require_role_now(session, ctx, Role.EDITOR)
        lock_month_writes(session, ctx)
        repository = TransactionRepository(session, ctx)
        row = repository.get_for_update(transaction_id)  # serialises writes to this row
        if row is None:
            raise NotFound
        _forbid_linked_income(session, ctx, row)
        if row.deleted_at is None:
            ensure_date_open(session, ctx, row.date)
            occurrences.unlink_deleted_transaction(session, ctx, row.id)
            repository.update(row.id, deleted_at=ctx.clock.now())
            category = CategoryRepository(session, ctx).get_or_raise(row.category_id)
            _audit(session, ctx, "transaction.deleted", row, category)
        assert row.deleted_at is not None
        today = ctx.clock.today(ctx.workspace.timezone)
        return DeletedTransaction(
            id=row.id,
            month=YearMonth.from_date(row.date),
            undo_until=row.deleted_at + UNDO_WINDOW,
            can_undo=row.date <= today,
        )

    return run_immediate(factory, write)


def undo_delete(
    factory: sessionmaker[Session], ctx: Context, transaction_id: UUID
) -> TransactionView:
    """Restore a soft-deleted transaction within ``UNDO_WINDOW`` of its deletion.

    Any editor or owner may undo. After the window: ``UndoExpired``. If the month was closed
    meanwhile: ``MonthClosed`` (the row stays deleted). Undoing a live row changes nothing.

    A future-dated deletion is a plan's tombstone: the row was replaced by a one-time item
    (issue #164), so undoing it would post an entry for a date that is only ever planned.
    ``UndoFutureDated`` is raised; editing the plan's date back to today or earlier is the
    real undo (it posts a manual transaction through the reverse conversion).
    """
    require_role(ctx, Role.EDITOR)

    def write(session: Session) -> TransactionView:
        require_role_now(session, ctx, Role.EDITOR)
        lock_month_writes(session, ctx)
        repository = TransactionRepository(session, ctx)
        row = repository.get_for_update(transaction_id)  # serialises writes to this row
        if row is None:
            raise NotFound
        _forbid_linked_income(session, ctx, row)
        category = CategoryRepository(session, ctx).get_or_raise(row.category_id)
        if row.deleted_at is None:
            return _view(row, category)
        if ctx.clock.now() - row.deleted_at > UNDO_WINDOW:
            raise UndoExpired
        today = ctx.clock.today(CurrentWorkspaceRepository(session, ctx).get().timezone)
        if row.date > today:
            raise UndoFutureDated
        ensure_date_open(session, ctx, row.date)
        repository.update(row.id, deleted_at=None)
        _audit(session, ctx, "transaction.restored", row, category)
        occurrences.relink_restored_transaction(session, ctx, row.id)
        return _view(row, category)

    return run_immediate(factory, write)


def pending_undo(
    factory: sessionmaker[Session], ctx: Context, transaction_id: UUID
) -> DeletedTransaction | None:
    """The deletion of ``transaction_id`` while it can still be undone, else ``None``.

    ``None`` for a live row, a deletion older than ``UNDO_WINDOW``, an unknown id, another
    workspace's row or a row dated in the future (``undo_delete`` would refuse it: a future
    date is a plan, issue #164). The month page offers Undo (without JavaScript) only for these.
    """
    require_role(ctx, Role.VIEWER)
    with factory() as session:
        row = TransactionRepository(session, ctx).get(transaction_id)
        if row is None or row.deleted_at is None:
            return None
        if ctx.clock.now() - row.deleted_at > UNDO_WINDOW:
            return None
        today = ctx.clock.today(CurrentWorkspaceRepository(session, ctx).get().timezone)
        if row.date > today:
            return None
        return DeletedTransaction(
            id=row.id,
            month=YearMonth.from_date(row.date),
            undo_until=row.deleted_at + UNDO_WINDOW,
            can_undo=True,
        )


# Seams used by other services


def category_usage(session: Session, ctx: Context) -> dict[UUID, CategoryUsage]:
    """The transactions' part of ``services.categories.USAGE_SOURCES``."""
    repository = TransactionRepository(session, ctx)
    months = repository.active_months_by_category()
    return {
        category_id: CategoryUsage(
            references=counts.references,
            active_transactions=counts.active,
            active_months=months.get(category_id, frozenset()),
        )
        for category_id, counts in repository.counts_by_category().items()
    }


def active_category_usage(session: Session, ctx: Context) -> dict[UUID, CategoryUsage]:
    """Like ``category_usage`` but ignores soft-deleted rows.

    Restore emptiness treats tombstones as empty; the suggested-category check must use the same
    view, or a deleted test entry would keep the untouched seed non-removable.
    """
    repository = TransactionRepository(session, ctx)
    months = repository.active_months_by_category()
    usage: dict[UUID, CategoryUsage] = {}
    for category_id, counts in repository.counts_by_category().items():
        if not counts.active:
            continue
        usage[category_id] = CategoryUsage(
            references=counts.active,
            active_transactions=counts.active,
            active_months=months.get(category_id, frozenset()),
        )
    return usage


def workspace_has_transactions(session: Session, ctx: Context) -> bool:
    """Part of ``services.workspaces.BASE_CURRENCY_LOCKS``: deleted rows count too."""
    return TransactionRepository(session, ctx).any_exists()
