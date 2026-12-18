"""Actual loan payments and balance checkpoints (F7.5).

Payments are user records in the loan currency. A payment entered as one total is split against
the projected schedule row by the pure domain helper; an explicit breakdown is accepted instead.
Checkpoints re-anchor the schedule (F7.3) and show the variance against a projection from the
previous anchor. Writes lock the workspace and re-check the role; audit data never contains
amounts.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from uuid import UUID

from sqlalchemy.orm import Session, sessionmaker

from assetboard.db.engine import run_immediate
from assetboard.db.models.ledger import Transaction
from assetboard.db.models.loans import Loan, LoanBalanceCheckpoint, LoanPayment
from assetboard.db.repositories import (
    AuditEventRepository,
    CurrentWorkspaceRepository,
    LoanBalanceCheckpointRepository,
    LoanOverpaymentRepository,
    LoanPaymentRepository,
    LoanRepository,
    NotFound,
    TransactionRepository,
)
from assetboard.domain.loans import (
    MAX_AMOUNT_MINOR,
    LoanPaymentKind,
    LoanPaymentSource,
    LoanPaymentSplit,
    LoanValidationError,
    Money,
    Schedule,
    ScheduleAnchor,
    ScheduleError,
    balance_on,
    clean_note,
    split_loan_payment,
    valid_date,
    validate_payment_breakdown,
)
from assetboard.services import loan_schedule, loans
from assetboard.services.context import Context, Role, require_role, require_role_now


@dataclass(frozen=True, slots=True)
class PaymentVariance:
    """An actual installment against the projected row on or after its date.

    The projection starts from the anchor in force on that date, which is the same rule the
    payment split uses. A positive variance means the actual amount was higher than projected.
    """

    projected_total: Money
    total_variance: Money
    projected_principal: Money
    principal_variance: Money
    matched_date: date

    @property
    def label(self) -> str:
        amount = self.total_variance.amount_minor
        if amount > 0:
            return "more"
        if amount < 0:
            return "less"
        return "equal"


@dataclass(frozen=True, slots=True)
class LoanPaymentView:
    id: UUID
    date: date
    kind: LoanPaymentKind
    total: Money
    principal: Money
    interest: Money
    costs: Money
    overpayment: Money
    note: str
    source: LoanPaymentSource
    transaction_id: UUID | None
    transaction_description: str | None
    transaction_date: date | None
    transaction_deleted: bool
    planned_overpayment_id: UUID | None = None
    variance: PaymentVariance | None = None
    variance_error: str | None = None


@dataclass(frozen=True, slots=True)
class TransactionOption:
    id: UUID
    date: date
    amount: Money
    description: str


@dataclass(frozen=True, slots=True)
class CheckpointDetailView:
    id: UUID
    as_of: date
    remaining_principal: Money
    note: str
    starting: bool
    projected: Money | None
    variance: Money | None
    error_code: str | None


@dataclass(frozen=True, slots=True)
class LoanPaymentsPage:
    loan: loans.LoanView
    payments: tuple[LoanPaymentView, ...]
    checkpoints: tuple[CheckpointDetailView, ...]
    transactions: tuple[TransactionOption, ...]


@dataclass(frozen=True, slots=True)
class LoanPlanStatus:
    """The last recorded payment and the latest checkpoint, summarised for the overview."""

    last_payment: LoanPaymentView | None
    latest_checkpoint: CheckpointDetailView | None
    status: str | None
    variance: Money | None


def _write[T](factory: sessionmaker[Session], operation: Callable[[Session], T]) -> T:
    return run_immediate(factory, operation)


def _locked_currency(session: Session, ctx: Context) -> str:
    repository = CurrentWorkspaceRepository(session, ctx)
    repository.lock(exclusive=True)
    return repository.get().base_currency


def _audit(
    session: Session,
    ctx: Context,
    action: str,
    loan_id: UUID,
    data: dict[str, str | int | bool],
) -> None:
    AuditEventRepository(session, ctx).record(
        actor_user_id=ctx.user.id,
        action=action,
        entity_type="loan",
        entity_id=str(loan_id),
        ts=ctx.clock.now(),
        data=data,
    )


def _refresh_loan_item(session: Session, ctx: Context, loan_id: UUID) -> None:
    from assetboard.services.loan_scheduled import refresh_loan_occurrences

    refresh_loan_occurrences(session, ctx, loan_id)


def _active_loan(session: Session, ctx: Context, loan_id: UUID) -> Loan:
    loan = LoanRepository(session, ctx).get_or_raise(loan_id)
    if loan.archived_at is not None:
        raise loans.LoanError("loan", "archived")
    return loan


def _require_money(value: Money, currency: str, field: str) -> int:
    if value.currency != currency:
        raise loans.LoanError(field, "invalid_currency")
    return value.amount_minor


def _payment_view(
    row: LoanPayment,
    currency: str,
    transaction: Transaction | None,
    variance: PaymentVariance | None = None,
    variance_error: str | None = None,
) -> LoanPaymentView:
    return LoanPaymentView(
        id=row.id,
        date=row.date,
        kind=LoanPaymentKind(row.kind),
        total=Money(row.total_minor, currency),
        principal=Money(row.principal_minor, currency),
        interest=Money(row.interest_minor, currency),
        costs=Money(row.costs_minor, currency),
        overpayment=Money(row.overpayment_minor, currency),
        note=row.note,
        source=LoanPaymentSource(row.source),
        transaction_id=row.transaction_id,
        transaction_description=transaction.description if transaction is not None else None,
        transaction_date=transaction.date if transaction is not None else None,
        transaction_deleted=transaction.deleted_at is not None
        if transaction is not None
        else False,
        planned_overpayment_id=row.planned_overpayment_id,
        variance=variance,
        variance_error=variance_error,
    )


def _payment_variances(
    factory: sessionmaker[Session],
    ctx: Context,
    view: loans.LoanView,
    payments: list[LoanPayment] | tuple[LoanPayment, ...],
) -> dict[UUID, tuple[PaymentVariance | None, str | None]]:
    """Projection variance for every installment payment; other kinds have none.

    The schedule is built from the anchor in force on the payment date (a checkpoint at or
    before it, otherwise the loan start), matching ``split_loan_payment``. One schedule per
    anchor is reused. A schedule problem is returned per payment, so the list still renders.
    """
    installments = [
        payment for payment in payments if payment.kind == LoanPaymentKind.INSTALLMENT.value
    ]
    if not installments:
        return {}
    try:
        inputs = loan_schedule.load_loan_schedule_inputs(factory, ctx, view.id)
    except (ScheduleError, LoanValidationError) as exc:
        return {payment.id: (None, exc.code) for payment in installments}
    schedules: dict[tuple[date, int, date | None], Schedule] = {}
    errors: dict[tuple[date, int, date | None], str] = {}
    result: dict[UUID, tuple[PaymentVariance | None, str | None]] = {}
    for payment in installments:
        try:
            anchor = loan_schedule.anchor_for_date(inputs, payment.date)
        except (ScheduleError, LoanValidationError) as exc:
            result[payment.id] = (None, exc.code)
            continue
        key = (
            anchor.date,
            anchor.balance.amount_minor,
            payment.date if view.reconciled_overpayments else None,
        )
        if key not in schedules and key not in errors:
            try:
                schedules[key] = loan_schedule.schedule_from_anchor(inputs, anchor, payment.date)
            except (ScheduleError, LoanValidationError) as exc:
                errors[key] = exc.code
        if key in errors:
            result[payment.id] = (None, errors[key])
            continue
        schedule = schedules[key]
        row = next((item for item in schedule.rows if item.date == payment.date), None)
        if row is None:
            row = next((item for item in schedule.rows if item.date >= payment.date), None)
        if row is None:
            result[payment.id] = (None, "no_scheduled_payment")
            continue
        total = Money(payment.total_minor, view.currency)
        principal = Money(payment.principal_minor, view.currency)
        result[payment.id] = (
            PaymentVariance(
                projected_total=row.installment_total,
                total_variance=Money(
                    total.amount_minor - row.installment_total.amount_minor, view.currency
                ),
                projected_principal=row.principal,
                principal_variance=Money(
                    principal.amount_minor - row.principal.amount_minor, view.currency
                ),
                matched_date=row.date,
            ),
            None,
        )
    return result


def list_loan_payments(
    factory: sessionmaker[Session], ctx: Context, loan_id: UUID
) -> tuple[LoanPaymentView, ...]:
    """Payments of one loan, newest first; viewers may read them."""
    require_role(ctx, Role.VIEWER)
    view = loans.get_loan(factory, ctx, loan_id)
    with factory() as session:
        rows = LoanPaymentRepository(session, ctx).for_loan(loan_id)
        repository = TransactionRepository(session, ctx)
        transaction_ids = {row.transaction_id for row in rows if row.transaction_id}
        by_id = {transaction.id: transaction for transaction in repository.by_ids(transaction_ids)}
    variances = _payment_variances(factory, ctx, view, rows)
    return tuple(
        _payment_view(
            row,
            view.currency,
            by_id.get(row.transaction_id) if row.transaction_id is not None else None,
            *variances.get(row.id, (None, None)),
        )
        for row in rows
    )


def _transaction_option(row: Transaction) -> TransactionOption:
    return TransactionOption(
        id=row.id,
        date=row.date,
        amount=Money(row.amount_minor, row.currency),
        description=row.description,
    )


def list_payment_transactions(
    factory: sessionmaker[Session], ctx: Context, loan_id: UUID
) -> tuple[TransactionOption, ...]:
    """Recent expense rows in the loan currency for the optional link select."""
    require_role(ctx, Role.VIEWER)
    view = loans.get_loan(factory, ctx, loan_id)
    with factory() as session:
        rows = TransactionRepository(session, ctx).recent_expenses(limit=50, currency=view.currency)
        return tuple(_transaction_option(row) for row in rows)


def _split_from_schedule(
    factory: sessionmaker[Session],
    ctx: Context,
    loan_id: UUID,
    day: date,
    kind: LoanPaymentKind,
    total: Money,
) -> LoanPaymentSplit:
    if kind is LoanPaymentKind.OVERPAYMENT:
        return split_loan_payment(total, kind, None)
    try:
        inputs = loan_schedule.load_loan_schedule_inputs(factory, ctx, loan_id)
        anchor = loan_schedule.anchor_for_date(inputs, day)
        schedule = loan_schedule.schedule_from_anchor(inputs, anchor, day)
    except (ScheduleError, LoanValidationError) as exc:
        raise loans.LoanError("date", exc.code) from None
    row = next((item for item in schedule.rows if item.date == day), None)
    if row is None:
        row = next((item for item in schedule.rows if item.date >= day), None)
    if row is None:
        raise loans.LoanError("date", "no_scheduled_payment")
    return split_loan_payment(total, kind, row)


def _split_from_schedule_in_session(
    session: Session,
    ctx: Context,
    loan_id: UUID,
    day: date,
    kind: LoanPaymentKind,
    total: Money,
) -> LoanPaymentSplit:
    if kind is LoanPaymentKind.OVERPAYMENT:
        return split_loan_payment(total, kind, None)
    try:
        inputs = loan_schedule.load_loan_schedule_inputs_in_session(session, ctx, loan_id, day)
        anchor = loan_schedule.anchor_for_date(inputs, day)
        schedule = loan_schedule.schedule_from_anchor(inputs, anchor, day)
    except (ScheduleError, LoanValidationError) as exc:
        raise loans.LoanError("date", exc.code) from None
    row = next((item for item in schedule.rows if item.date == day), None)
    if row is None:
        row = next((item for item in schedule.rows if item.date >= day), None)
    if row is None:
        raise loans.LoanError("date", "no_scheduled_payment")
    return split_loan_payment(total, kind, row)


def _explicit_split(
    total: Money,
    principal: Money | None,
    interest: Money | None,
    costs: Money | None,
    overpayment: Money | None,
) -> LoanPaymentSplit:
    values = (principal, interest, costs, overpayment)
    if any(value is None for value in values):
        raise loans.LoanError("total", "payment_breakdown_missing")
    return validate_payment_breakdown(
        total,
        principal,  # type: ignore[arg-type]
        interest,  # type: ignore[arg-type]
        costs,  # type: ignore[arg-type]
        overpayment,  # type: ignore[arg-type]
    )


def _validate_transaction(
    session: Session, ctx: Context, loan: Loan, total: Money, transaction_id: UUID | None
) -> None:
    if transaction_id is None:
        return
    transaction = TransactionRepository(session, ctx).get(transaction_id)
    if transaction is None:
        raise loans.LoanError("transaction_id", "transaction_not_found")
    if transaction.deleted_at is not None:
        raise loans.LoanError("transaction_id", "transaction_deleted")
    if transaction.direction != "expense":
        raise loans.LoanError("transaction_id", "transaction_not_expense")
    if transaction.currency != loan.currency:
        raise loans.LoanError("transaction_id", "transaction_currency")
    if transaction.amount_minor != total.amount_minor:
        raise loans.LoanError("transaction_id", "transaction_amount")


def _kind(value: LoanPaymentKind | str) -> LoanPaymentKind:
    try:
        return LoanPaymentKind(value)
    except ValueError:
        raise loans.LoanError("kind", "invalid_payment_kind") from None


def _total(total: Money, currency: str) -> Money:
    amount = _require_money(total, currency, "total")
    if amount <= 0 or amount > MAX_AMOUNT_MINOR:
        raise loans.LoanError("total", "invalid_payment_total")
    return total


def _validate_planned_overpayment(
    session: Session,
    ctx: Context,
    view: loans.LoanView,
    date_value: date,
    kind: LoanPaymentKind,
    planned_overpayment_id: UUID | None,
) -> None:
    if planned_overpayment_id is None:
        return
    plans = LoanOverpaymentRepository(session, ctx)
    if (
        kind is not LoanPaymentKind.OVERPAYMENT
        or plans.get_for_loan(view.id, planned_overpayment_id) is None
    ):
        raise loans.LoanError("planned_overpayment_id", "invalid_planned_overpayment")
    if not view.can_reconcile_on(date_value):
        raise loans.LoanError("date", "reconciled_payment_before_loan_start")


def record_loan_payment_in_session(
    session: Session,
    ctx: Context,
    loan_id: UUID,
    *,
    date_value: date,
    kind: LoanPaymentKind | str,
    total: Money,
    principal: Money | None = None,
    interest: Money | None = None,
    costs: Money | None = None,
    overpayment: Money | None = None,
    note: str = "",
    transaction_id: UUID | None = None,
    planned_overpayment_id: UUID | None = None,
    source: LoanPaymentSource | str = LoanPaymentSource.MANUAL,
) -> UUID:
    """Create one payment in the caller's transaction (used by posting and the factory API)."""
    view = loans.load_loan_view_in_session(
        session, ctx, loan_id, ctx.clock.today(ctx.workspace.timezone)
    )
    loan = _active_loan(session, ctx, loan_id)
    valid_date(date_value, "date")
    wanted_kind = _kind(kind)
    wanted_total = _total(total, view.currency)
    wanted_source = LoanPaymentSource(source)
    if wanted_kind is LoanPaymentKind.OVERPAYMENT:
        split = split_loan_payment(wanted_total, wanted_kind, None)
    elif any(value is not None for value in (principal, interest, costs, overpayment)):
        split = _explicit_split(wanted_total, principal, interest, costs, overpayment)
    else:
        split = _split_from_schedule_in_session(
            session, ctx, loan_id, date_value, wanted_kind, wanted_total
        )
    _validate_planned_overpayment(
        session, ctx, view, date_value, wanted_kind, planned_overpayment_id
    )
    _validate_transaction(session, ctx, loan, wanted_total, transaction_id)
    payment = LoanPaymentRepository(session, ctx).create(
        loan_id=loan.id,
        date=date_value,
        kind=wanted_kind.value,
        total_minor=wanted_total.amount_minor,
        principal_minor=split.principal.amount_minor,
        interest_minor=split.interest.amount_minor,
        costs_minor=split.costs.amount_minor,
        overpayment_minor=split.overpayment.amount_minor,
        note=clean_note(note),
        source=wanted_source.value,
        transaction_id=transaction_id,
        planned_overpayment_id=planned_overpayment_id,
    )
    _audit(
        session,
        ctx,
        "loan_payment.created",
        loan.id,
        {
            "payment_id": str(payment.id),
            "kind": wanted_kind.value,
            "date": date_value.isoformat(),
        },
    )
    if planned_overpayment_id is not None:
        _refresh_loan_item(session, ctx, loan_id)
    return payment.id


def create_loan_payment(
    factory: sessionmaker[Session],
    ctx: Context,
    loan_id: UUID,
    *,
    date_value: date,
    kind: LoanPaymentKind | str,
    total: Money,
    principal: Money | None = None,
    interest: Money | None = None,
    costs: Money | None = None,
    overpayment: Money | None = None,
    note: str = "",
    transaction_id: UUID | None = None,
    planned_overpayment_id: UUID | None = None,
) -> UUID:
    """Record one actual payment; a single total is split against the projected row."""
    require_role(ctx, Role.EDITOR)

    def write(session: Session) -> UUID:
        require_role_now(session, ctx, Role.EDITOR)
        _locked_currency(session, ctx)
        return record_loan_payment_in_session(
            session,
            ctx,
            loan_id,
            date_value=date_value,
            kind=kind,
            total=total,
            principal=principal,
            interest=interest,
            costs=costs,
            overpayment=overpayment,
            note=note,
            transaction_id=transaction_id,
            planned_overpayment_id=planned_overpayment_id,
        )

    return _write(factory, write)


def get_loan_payment(
    factory: sessionmaker[Session], ctx: Context, loan_id: UUID, payment_id: UUID
) -> LoanPaymentView:
    require_role(ctx, Role.VIEWER)
    view = loans.get_loan(factory, ctx, loan_id)
    with factory() as session:
        row = LoanPaymentRepository(session, ctx).get_for_loan(loan_id, payment_id)
        if row is None:
            raise NotFound
        transaction = (
            TransactionRepository(session, ctx).get(row.transaction_id)
            if row.transaction_id is not None
            else None
        )
    variance, variance_error = _payment_variances(factory, ctx, view, [row]).get(
        row.id, (None, None)
    )
    return _payment_view(row, view.currency, transaction, variance, variance_error)


def update_loan_payment(
    factory: sessionmaker[Session],
    ctx: Context,
    loan_id: UUID,
    payment_id: UUID,
    *,
    date_value: date,
    kind: LoanPaymentKind | str,
    total: Money,
    principal: Money | None = None,
    interest: Money | None = None,
    costs: Money | None = None,
    overpayment: Money | None = None,
    note: str = "",
    transaction_id: UUID | None = None,
    planned_overpayment_id: UUID | None = None,
) -> None:
    """Edit a payment; re-split when the total or kind changes without an explicit breakdown."""
    require_role(ctx, Role.EDITOR)
    view = loans.get_loan(factory, ctx, loan_id)
    valid_date(date_value, "date")
    wanted_kind = _kind(kind)
    wanted_total = _total(total, view.currency)

    def write(session: Session) -> None:
        require_role_now(session, ctx, Role.EDITOR)
        _locked_currency(session, ctx)
        loan = _active_loan(session, ctx, loan_id)
        repository = LoanPaymentRepository(session, ctx)
        row = repository.get_for_loan(loan.id, payment_id)
        if row is None:
            raise NotFound
        if wanted_kind is LoanPaymentKind.OVERPAYMENT:
            split = split_loan_payment(wanted_total, wanted_kind, None)
        elif any(value is not None for value in (principal, interest, costs, overpayment)):
            split = _explicit_split(wanted_total, principal, interest, costs, overpayment)
        elif wanted_total.amount_minor != row.total_minor or wanted_kind.value != row.kind:
            split = _split_from_schedule(
                factory, ctx, loan_id, date_value, wanted_kind, wanted_total
            )
        else:
            split = LoanPaymentSplit(
                principal=Money(row.principal_minor, loan.currency),
                interest=Money(row.interest_minor, loan.currency),
                costs=Money(row.costs_minor, loan.currency),
                overpayment=Money(row.overpayment_minor, loan.currency),
            )
        if planned_overpayment_id is not None:
            current_view = loans.load_loan_view_in_session(
                session, ctx, loan_id, ctx.clock.today(ctx.workspace.timezone)
            )
            _validate_planned_overpayment(
                session, ctx, current_view, date_value, wanted_kind, planned_overpayment_id
            )
        _validate_transaction(session, ctx, loan, wanted_total, transaction_id)
        was_reconciled = row.planned_overpayment_id is not None
        repository.update(
            row.id,
            date=date_value,
            kind=wanted_kind.value,
            total_minor=wanted_total.amount_minor,
            principal_minor=split.principal.amount_minor,
            interest_minor=split.interest.amount_minor,
            costs_minor=split.costs.amount_minor,
            overpayment_minor=split.overpayment.amount_minor,
            note=clean_note(note),
            transaction_id=transaction_id,
            planned_overpayment_id=planned_overpayment_id,
        )
        _audit(
            session,
            ctx,
            "loan_payment.updated",
            loan.id,
            {"payment_id": str(row.id), "kind": wanted_kind.value, "date": date_value.isoformat()},
        )

        if was_reconciled or planned_overpayment_id is not None:
            _refresh_loan_item(session, ctx, loan_id)

    _write(factory, write)


def delete_loan_payment(
    factory: sessionmaker[Session], ctx: Context, loan_id: UUID, payment_id: UUID
) -> None:
    require_role(ctx, Role.EDITOR)

    def write(session: Session) -> None:
        require_role_now(session, ctx, Role.EDITOR)
        _locked_currency(session, ctx)
        loan = _active_loan(session, ctx, loan_id)
        repository = LoanPaymentRepository(session, ctx)
        row = repository.get_for_loan(loan.id, payment_id)
        if row is None:
            raise NotFound
        was_reconciled = row.planned_overpayment_id is not None
        repository.delete(row)
        _audit(
            session,
            ctx,
            "loan_payment.deleted",
            loan.id,
            {"payment_id": str(row.id), "kind": row.kind, "date": row.date.isoformat()},
        )

        if was_reconciled:
            _refresh_loan_item(session, ctx, loan_id)

    _write(factory, write)


def _checkpoint_detail(
    row: LoanBalanceCheckpoint,
    checkpoints: list[LoanBalanceCheckpoint],
    view: loans.LoanView,
    inputs: loan_schedule.LoanScheduleInputs | None,
    load_error: str | None,
) -> CheckpointDetailView:
    previous = max(
        (item for item in checkpoints if item.as_of < row.as_of),
        key=lambda item: (item.as_of, item.id),
        default=None,
    )
    anchor: ScheduleAnchor | None = None
    if previous is not None:
        anchor = ScheduleAnchor(
            date=previous.as_of,
            balance=Money(previous.remaining_principal_minor, view.currency),
        )
    elif view.origination_date is not None and view.principal_original is not None:
        anchor = ScheduleAnchor(date=view.origination_date, balance=view.principal_original)
    if anchor is None:
        return CheckpointDetailView(
            id=row.id,
            as_of=row.as_of,
            remaining_principal=Money(row.remaining_principal_minor, view.currency),
            note=row.note,
            starting=True,
            projected=None,
            variance=None,
            error_code=None,
        )
    if inputs is None:
        return CheckpointDetailView(
            id=row.id,
            as_of=row.as_of,
            remaining_principal=Money(row.remaining_principal_minor, view.currency),
            note=row.note,
            starting=False,
            projected=None,
            variance=None,
            error_code=load_error or "schedule_unavailable",
        )
    try:
        schedule = loan_schedule.schedule_from_anchor(inputs, anchor, row.as_of)
    except (ScheduleError, LoanValidationError) as exc:
        return CheckpointDetailView(
            id=row.id,
            as_of=row.as_of,
            remaining_principal=Money(row.remaining_principal_minor, view.currency),
            note=row.note,
            starting=False,
            projected=None,
            variance=None,
            error_code=exc.code,
        )
    projected = balance_on(schedule, row.as_of)
    balance = Money(row.remaining_principal_minor, view.currency)
    return CheckpointDetailView(
        id=row.id,
        as_of=row.as_of,
        remaining_principal=balance,
        note=row.note,
        starting=False,
        projected=projected,
        variance=Money(balance.amount_minor - projected.amount_minor, view.currency),
        error_code=None,
    )


def list_loan_checkpoints(
    factory: sessionmaker[Session], ctx: Context, loan_id: UUID
) -> tuple[CheckpointDetailView, ...]:
    """Checkpoints with their projected balance and signed variance; viewers may read."""
    require_role(ctx, Role.VIEWER)
    view = loans.get_loan(factory, ctx, loan_id)
    with factory() as session:
        rows = LoanBalanceCheckpointRepository(session, ctx).for_loan(loan_id)
    inputs: loan_schedule.LoanScheduleInputs | None = None
    load_error: str | None = None
    try:
        inputs = loan_schedule.load_loan_schedule_inputs(factory, ctx, loan_id)
    except (ScheduleError, LoanValidationError) as exc:
        load_error = exc.code
    return tuple(_checkpoint_detail(row, rows, view, inputs, load_error) for row in rows)


def _validate_checkpoint(
    view: loans.LoanView,
    day: date,
    balance: Money,
    today: date,
    *,
    exclude_id: UUID | None = None,
) -> int:
    valid_date(day, "as_of")
    if day > today:
        raise loans.LoanError("as_of", "checkpoint_future")
    if view.origination_date is not None and day < view.origination_date:
        raise loans.LoanError("as_of", "checkpoint_before_start")
    if view.entry_path == "current":
        ordered = sorted(view.checkpoints, key=lambda row: (row.as_of, row.id))
        earlier = [checkpoint.as_of for checkpoint in ordered if checkpoint.id != exclude_id]
        if earlier and day < min(earlier):
            raise loans.LoanError("as_of", "checkpoint_before_start")
        if len(ordered) > 1 and ordered[0].id == exclude_id and day >= ordered[1].as_of:
            raise loans.LoanError("as_of", "checkpoint_order")
    amount = _require_money(balance, view.currency, "remaining_principal")
    if amount < 0 or amount > MAX_AMOUNT_MINOR:
        raise loans.LoanError("remaining_principal", "invalid_balance")
    return amount


def create_loan_checkpoint(
    factory: sessionmaker[Session],
    ctx: Context,
    loan_id: UUID,
    *,
    as_of: date,
    remaining_principal: Money,
    note: str = "",
) -> UUID:
    require_role(ctx, Role.EDITOR)
    view = loans.get_loan(factory, ctx, loan_id)
    today = ctx.clock.today(ctx.workspace.timezone)
    amount = _validate_checkpoint(view, as_of, remaining_principal, today)

    def write(session: Session) -> UUID:
        require_role_now(session, ctx, Role.EDITOR)
        _locked_currency(session, ctx)
        loan = _active_loan(session, ctx, loan_id)
        repository = LoanBalanceCheckpointRepository(session, ctx)
        if repository.exists_on(loan.id, as_of):
            raise loans.LoanError("as_of", "checkpoint_exists")
        checkpoint = repository.create(
            loan_id=loan.id,
            as_of=as_of,
            remaining_principal_minor=amount,
            note=clean_note(note),
        )
        _audit(
            session,
            ctx,
            "loan_checkpoint.created",
            loan.id,
            {"checkpoint_id": str(checkpoint.id), "as_of": as_of.isoformat()},
        )
        _refresh_loan_item(session, ctx, loan.id)
        return checkpoint.id

    return _write(factory, write)


def update_loan_checkpoint(
    factory: sessionmaker[Session],
    ctx: Context,
    loan_id: UUID,
    checkpoint_id: UUID,
    *,
    as_of: date,
    remaining_principal: Money,
    note: str = "",
) -> None:
    require_role(ctx, Role.EDITOR)
    view = loans.get_loan(factory, ctx, loan_id)
    today = ctx.clock.today(ctx.workspace.timezone)
    amount = _validate_checkpoint(view, as_of, remaining_principal, today, exclude_id=checkpoint_id)

    def write(session: Session) -> None:
        require_role_now(session, ctx, Role.EDITOR)
        _locked_currency(session, ctx)
        loan = _active_loan(session, ctx, loan_id)
        repository = LoanBalanceCheckpointRepository(session, ctx)
        row = repository.get_for_loan(loan.id, checkpoint_id)
        if row is None:
            raise NotFound
        if repository.exists_on(loan.id, as_of, exclude_id=row.id):
            raise loans.LoanError("as_of", "checkpoint_exists")
        repository.update(
            row.id,
            as_of=as_of,
            remaining_principal_minor=amount,
            note=clean_note(note),
        )
        _audit(
            session,
            ctx,
            "loan_checkpoint.updated",
            loan.id,
            {"checkpoint_id": str(row.id), "as_of": as_of.isoformat()},
        )
        _refresh_loan_item(session, ctx, loan.id)

    _write(factory, write)


def delete_loan_checkpoint(
    factory: sessionmaker[Session], ctx: Context, loan_id: UUID, checkpoint_id: UUID
) -> None:
    require_role(ctx, Role.EDITOR)

    def write(session: Session) -> None:
        require_role_now(session, ctx, Role.EDITOR)
        _locked_currency(session, ctx)
        loan = _active_loan(session, ctx, loan_id)
        repository = LoanBalanceCheckpointRepository(session, ctx)
        row = repository.get_for_loan(loan.id, checkpoint_id)
        if row is None:
            raise NotFound
        rows = repository.for_loan(loan.id)
        earliest = min(rows, key=lambda item: (item.as_of, item.id))
        if loan.origination_date is None and earliest.id == row.id:
            raise loans.LoanError("checkpoint", "starting_checkpoint_required")
        repository.delete(row)
        _audit(
            session,
            ctx,
            "loan_checkpoint.deleted",
            loan.id,
            {"checkpoint_id": str(row.id), "as_of": row.as_of.isoformat()},
        )
        _refresh_loan_item(session, ctx, loan.id)

    _write(factory, write)


def payments_page(factory: sessionmaker[Session], ctx: Context, loan_id: UUID) -> LoanPaymentsPage:
    require_role(ctx, Role.VIEWER)
    view = loans.get_loan(factory, ctx, loan_id)
    return LoanPaymentsPage(
        loan=view,
        payments=list_loan_payments(factory, ctx, loan_id),
        checkpoints=list_loan_checkpoints(factory, ctx, loan_id),
        transactions=list_payment_transactions(factory, ctx, loan_id),
    )


def plan_status(factory: sessionmaker[Session], ctx: Context, loan_id: UUID) -> LoanPlanStatus:
    """Last actual payment, latest checkpoint and whether the loan is ahead or behind.

    A positive checkpoint variance means the real balance is higher than projected, so the loan
    is behind; a negative variance means it is ahead. The status needs a checkpoint with a
    variance, so a starting checkpoint alone leaves it undecided.
    """
    require_role(ctx, Role.VIEWER)
    payments = list_loan_payments(factory, ctx, loan_id)
    checkpoints = list_loan_checkpoints(factory, ctx, loan_id)
    last_payment = payments[0] if payments else None
    latest_checkpoint = max(checkpoints, key=lambda row: (row.as_of, str(row.id)), default=None)
    status: str | None = None
    variance: Money | None = None
    if latest_checkpoint is not None and latest_checkpoint.variance is not None:
        amount = latest_checkpoint.variance.amount_minor
        if amount < 0:
            status = "ahead"
        elif amount > 0:
            status = "behind"
        else:
            status = "on_track"
        variance = Money(abs(amount), latest_checkpoint.variance.currency)
    return LoanPlanStatus(
        last_payment=last_payment,
        latest_checkpoint=latest_checkpoint,
        status=status,
        variance=variance,
    )


__all__ = [
    "CheckpointDetailView",
    "LoanPaymentView",
    "LoanPaymentsPage",
    "LoanPlanStatus",
    "PaymentVariance",
    "TransactionOption",
    "create_loan_checkpoint",
    "create_loan_payment",
    "delete_loan_checkpoint",
    "delete_loan_payment",
    "get_loan_payment",
    "list_loan_checkpoints",
    "list_loan_payments",
    "list_payment_transactions",
    "payments_page",
    "plan_status",
    "record_loan_payment_in_session",
    "update_loan_checkpoint",
    "update_loan_payment",
]
