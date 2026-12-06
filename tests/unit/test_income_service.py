from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import select

from assetboard.clock import FixedClock
from assetboard.config import Settings
from assetboard.db.models.identity import AuditEvent
from assetboard.db.models.ledger import Transaction
from assetboard.db.models.scheduled import ScheduledOccurrence
from assetboard.db.repositories import (
    CategoryRepository,
    CurrentWorkspaceRepository,
    ScheduledOccurrenceRepository,
)
from assetboard.domain.money import Money
from assetboard.domain.percent_or_fixed import PercentOrFixed
from assetboard.services import income, occurrences, taxes
from assetboard.services.context import PermissionDenied
from tests.tenant.workspace_db import WorkspaceDb, workspace_db


@pytest.fixture
def team(tmp_path):
    for db in workspace_db(tmp_path):
        db.add_member("owner", "owner")
        db.add_member("viewer", "viewer")
        yield db


def categories(team: WorkspaceDb, ctx):
    with team.factory.begin() as session:
        if ctx.workspace.base_currency != "PLN":
            CurrentWorkspaceRepository(session, ctx).update(base_currency="PLN")
        repository = CategoryRepository(session, ctx)
        income_category = repository.create(
            name="Salary",
            name_key="salary",
            kind="income",
            treatment="regular",
            color="#16a34a",
            sort_order=0,
        )
        expense_category = repository.create(
            name="Tax",
            name_key="tax",
            kind="expense",
            treatment="regular",
            color="#dc2626",
            sort_order=1,
        )
        return income_category.id, expense_category.id


def test_income_source_golden_example_generates_tax_payment(team: WorkspaceDb) -> None:
    ctx = team.ctx("owner", "owner")
    income_category, expense_category = categories(team, ctx)
    rule_id = taxes.create_rule(
        team.factory,
        ctx,
        name="VAT",
        kind="added",
        payment_category_id=expense_category,
        base="net",
        notes="",
        effective_from=date(2026, 1, 1),
        value=PercentOrFixed.percent(2300),
    )
    source_id = income.create_source(
        team.factory,
        ctx,
        name="Contract work",
        kind="variable",
        category_id=income_category,
        fixed_minor=None,
        rate_minor=123_000,
        unit_label="day",
        pay_day_value=10,
        pay_lag_months=1,
        expected_mode="manual",
        expected_units_value=None,
        average_months=3,
        active_from=date(2026, 1, 1),
        active_to=None,
    )
    income.attach_tax_rule(
        team.factory,
        ctx,
        source_id,
        tax_rule_id=rule_id,
        payment_category_id=expense_category,
        due_day=20,
        due_month_offset=0,
        generate_payment=True,
    )
    income.log_work(team.factory, ctx, source_id, date(2026, 8, 1), Decimal("19"))

    with team.factory() as session:
        parent = ScheduledOccurrenceRepository(session, ctx).for_income_work_month(
            source_id, date(2026, 8, 1)
        )
        assert parent is not None
        assert parent.due_date == date(2026, 9, 10)
        assert parent.expected_minor == 2_874_510
        assert parent.amount_state == "confirmed"
        children = ScheduledOccurrenceRepository(session, ctx).children(parent.id)
        assert len(children) == 1
        assert children[0].generated_by == "tax"
        assert children[0].due_date == date(2026, 9, 20)
        assert children[0].expected_minor == 537_510
        assert children[0].category_id == expense_category
        assert children[0].label == "VAT: Contract work"

    # The label is in the workspace language; a recalculation renames pending payments.
    with team.factory.begin() as session:
        CurrentWorkspaceRepository(session, ctx).update(locale="pl")
    income.log_work(team.factory, ctx, source_id, date(2026, 8, 1), Decimal("19"))
    with team.factory() as session:
        repository = ScheduledOccurrenceRepository(session, ctx)
        parent = repository.for_income_work_month(source_id, date(2026, 8, 1))
        assert parent is not None
        assert [child.label for child in repository.children(parent.id)] == ["VAT: Contract work"]

    listed = income.list_sources(team.factory, ctx)
    source = next(row for row in listed if row.id == source_id)
    assert source.work_logs[0].units == Decimal("19")


def test_a_future_income_payment_date_does_not_move_or_create_tax_payments(
    team: WorkspaceDb,
) -> None:
    ctx = team.ctx("owner", "owner")
    income_category, expense_category = categories(team, ctx)
    rule_id = taxes.create_rule(
        team.factory,
        ctx,
        name="VAT",
        kind="added",
        payment_category_id=expense_category,
        base="net",
        notes="",
        effective_from=date(2026, 1, 1),
        value=PercentOrFixed.percent(2300),
    )
    source_id = income.create_source(
        team.factory,
        ctx,
        name="Contract work",
        kind="variable",
        category_id=income_category,
        fixed_minor=None,
        rate_minor=123_000,
        unit_label="day",
        pay_day_value=10,
        pay_lag_months=1,
        expected_mode="manual",
        expected_units_value=None,
        average_months=3,
        active_from=date(2026, 1, 1),
        active_to=None,
    )
    income.attach_tax_rule(
        team.factory,
        ctx,
        source_id,
        tax_rule_id=rule_id,
        payment_category_id=expense_category,
        due_day=20,
        due_month_offset=0,
        generate_payment=True,
    )
    income.log_work(team.factory, ctx, source_id, date(2026, 8, 1), Decimal("19"))
    with team.factory() as session:
        parent = ScheduledOccurrenceRepository(session, ctx).for_income_work_month(
            source_id, date(2026, 8, 1)
        )
        assert parent is not None
        child = ScheduledOccurrenceRepository(session, ctx).children(parent.id)[0]
        parent_id, child_id, amount = parent.id, child.id, parent.expected_minor
        child_due = child.due_date

    with pytest.raises(occurrences.OccurrenceError) as caught:
        occurrences.post_occurrence(
            team.factory,
            ctx,
            parent_id,
            amount_minor=amount,
            day=date(2026, 9, 11),
        )
    assert caught.value.code == "future_date"
    with team.factory() as session:
        stored_parent = session.get(ScheduledOccurrence, parent_id)
        stored_child = session.get(ScheduledOccurrence, child_id)
        assert stored_parent is not None and stored_parent.status == "pending"
        assert stored_child is not None and stored_child.status == "pending"
        assert stored_child.due_date == child_due == date(2026, 9, 20)
        assert session.scalars(select(Transaction)).all() == []


def test_posted_income_occurrence_is_not_recalculated(team: WorkspaceDb) -> None:
    ctx = team.ctx("owner", "owner")
    income_category, _expense_category = categories(team, ctx)
    source_id = income.create_source(
        team.factory,
        ctx,
        name="Work",
        kind="variable",
        category_id=income_category,
        fixed_minor=None,
        rate_minor=10_000,
        unit_label="day",
        pay_day_value=10,
        pay_lag_months=1,
        expected_mode="manual",
        expected_units_value=None,
        average_months=3,
        active_from=date(2026, 1, 1),
        active_to=None,
    )
    income.log_work(team.factory, ctx, source_id, date(2026, 8, 1), Decimal("2"))
    with team.factory() as session:
        occurrence = ScheduledOccurrenceRepository(session, ctx).for_income_work_month(
            source_id, date(2026, 8, 1)
        )
        assert occurrence is not None
        occurrence_id, amount = occurrence.id, occurrence.expected_minor
    from assetboard.services.occurrences import post_occurrence

    clock = FixedClock("2026-09-10T12:00:00+00:00")
    team.clock = clock
    team.factory.configure(info={"clock": clock})
    ctx = team.ctx("owner", "owner")
    post_occurrence(
        team.factory,
        ctx,
        occurrence_id,
        amount_minor=amount,
        day=date(2026, 9, 10),
    )
    # The month's income is received: its log is locked, nothing changes.
    with pytest.raises(income.WorkLogLocked) as locked:
        income.log_work(team.factory, ctx, source_id, date(2026, 8, 1), Decimal("7"))
    assert locked.value.code == "posted_locked"
    assert locked.value.transaction_date == date(2026, 9, 10)
    with team.factory() as session:
        stored = session.scalar(
            select(ScheduledOccurrence).where(ScheduledOccurrence.id == occurrence_id)
        )
        assert stored is not None and stored.expected_minor == amount
        assert stored.status == "posted"
        assert locked.value.transaction_id == stored.transaction_id
        audit = session.scalars(
            select(AuditEvent.action).where(AuditEvent.action.like("work_log.%"))
        ).all()
        assert "work_log.updated_after_posting" not in audit
    listed = next(row for row in income.list_sources(team.factory, ctx) if row.id == source_id)
    assert listed.locked_months == frozenset({date(2026, 8, 1)})
    assert [log.units for log in listed.work_logs] == [Decimal("2")]

    # Other months stay editable, and a changed log recalculates the pending occurrence.
    income.log_work(team.factory, ctx, source_id, date(2026, 9, 1), Decimal("3"))
    income.log_work(team.factory, ctx, source_id, date(2026, 9, 1), Decimal("4"))
    with team.factory() as session:
        september = ScheduledOccurrenceRepository(session, ctx).for_income_work_month(
            source_id, date(2026, 9, 1)
        )
        assert september is not None and september.expected_minor == 40_000


def test_missing_work_log_tracks_pay_month_and_disappears_after_logging(
    team: WorkspaceDb,
) -> None:
    ctx = team.ctx("owner", "owner")
    income_category, _expense_category = categories(team, ctx)
    source_id = income.create_source(
        team.factory,
        ctx,
        name="Contract work",
        kind="variable",
        category_id=income_category,
        fixed_minor=None,
        rate_minor=10_000,
        unit_label="day",
        pay_day_value=10,
        pay_lag_months=1,
        expected_mode="manual",
        expected_units_value=None,
        average_months=3,
        active_from=date(2026, 1, 1),
        active_to=None,
    )

    assert income.missing_work_logs(team.factory, ctx, date(2026, 3, 1)) == [
        (source_id, "Contract work", date(2026, 2, 1))
    ]
    income.log_work(team.factory, ctx, source_id, date(2026, 2, 1), Decimal("7.5"))
    assert income.missing_work_logs(team.factory, ctx, date(2026, 3, 1)) == []


def _source(team: WorkspaceDb, ctx, category_id, **overrides):
    values = {
        "name": "Contract work",
        "kind": "variable",
        "category_id": category_id,
        "fixed_minor": None,
        "rate_minor": 10_000,
        "unit_label": "day",
        "pay_day_value": 10,
        "pay_lag_months": 1,
        "expected_mode": "manual",
        "expected_units_value": None,
        "average_months": 3,
        "active_from": date(2026, 1, 1),
        "active_to": None,
    } | overrides
    return income.create_source(team.factory, ctx, **values)


def test_work_year_summary_groups_actual_logs_by_unit_and_source(team: WorkspaceDb) -> None:
    ctx = team.ctx("owner", "owner")
    income_category, _expense = categories(team, ctx)
    days = _source(team, ctx, income_category, name="Day work", unit_label="day")
    hours = _source(team, ctx, income_category, name="Hour work", unit_label="hour")
    sessions = _source(team, ctx, income_category, name="Sessions", unit_label="session")
    _source(
        team,
        ctx,
        income_category,
        name="Estimate only",
        expected_mode="fixed",
        expected_units_value=Decimal("20"),
    )
    income.log_work(team.factory, ctx, days, date(2025, 12, 1), Decimal("2"))
    income.log_work(team.factory, ctx, days, date(2026, 1, 1), Decimal("10"))
    income.log_work(team.factory, ctx, days, date(2026, 2, 1), Decimal("5.5"))
    income.log_work(team.factory, ctx, hours, date(2026, 3, 1), Decimal("8"))
    income.log_work(team.factory, ctx, sessions, date(2026, 1, 1), Decimal("3"))
    income.archive_source(team.factory, ctx, sessions)

    summary = income.work_year_summary(income.list_sources(team.factory, ctx), 2026)

    assert summary.year == 2026
    assert [(item.unit_label, item.units) for item in summary.unit_totals] == [
        ("day", Decimal("15.5")),
        ("hour", Decimal("8")),
        ("session", Decimal("3")),
    ]
    by_name = {item.source_name: item for item in summary.sources}
    assert set(by_name) == {"Day work", "Hour work", "Sessions"}
    assert (by_name["Day work"].months, by_name["Day work"].archived) == (2, False)
    assert (by_name["Hour work"].months, by_name["Hour work"].archived) == (1, False)
    assert (by_name["Sessions"].months, by_name["Sessions"].archived) == (1, True)
    assert summary.available_years == (2026, 2025)

    older = income.work_year_summary(income.list_sources(team.factory, ctx), 2025)
    assert [(item.unit_label, item.units) for item in older.unit_totals] == [("day", Decimal("2"))]
    assert [item.source_name for item in older.sources] == ["Day work"]

    empty = income.work_year_summary(income.list_sources(team.factory, ctx), 2024)
    assert empty.unit_totals == () and empty.sources == ()
    assert empty.available_years == (2026, 2025)
    with pytest.raises(income.IncomeError) as error:
        income.work_year_summary([], 1899)
    assert error.value.code == "invalid_date"


def test_work_year_summary_normalises_day_and_hour_labels(team: WorkspaceDb) -> None:
    ctx = team.ctx("owner", "owner")
    income_category, _expense = categories(team, ctx)
    first = _source(team, ctx, income_category, name="Days A", unit_label="days")
    second = _source(team, ctx, income_category, name="Days B", unit_label="DAY")
    hours = _source(team, ctx, income_category, name="Hours", unit_label="hours")
    income.log_work(team.factory, ctx, first, date(2026, 1, 1), Decimal("1"))
    income.log_work(team.factory, ctx, second, date(2026, 2, 1), Decimal("2"))
    income.log_work(team.factory, ctx, hours, date(2026, 3, 1), Decimal("8"))
    summary = income.work_year_summary(income.list_sources(team.factory, ctx), 2026)
    assert [(item.unit_label, item.units) for item in summary.unit_totals] == [
        ("day", Decimal("3")),
        ("hour", Decimal("8")),
    ]


def _occurrence(team: WorkspaceDb, ctx, source_id, work_month: date):
    with team.factory() as session:
        return ScheduledOccurrenceRepository(session, ctx).for_income_work_month(
            source_id, work_month
        )


def _income_months(team: WorkspaceDb, ctx, source_id) -> list[date]:
    with team.factory() as session:
        rows = ScheduledOccurrenceRepository(session, ctx).for_income_source(source_id)
        return sorted(row.work_month for row in rows if row.work_month is not None)


def test_missing_work_log_ignores_months_before_the_source_starts(team: WorkspaceDb) -> None:
    ctx = team.ctx("owner", "owner")
    income_category, _expense = categories(team, ctx)
    _source(team, ctx, income_category, active_from=date(2026, 3, 1))
    assert income.missing_work_logs(team.factory, ctx, date(2026, 3, 1)) == []


@pytest.mark.parametrize(
    ("lag", "due"),
    [(0, date(2026, 8, 10)), (1, date(2026, 9, 10)), (2, date(2026, 10, 10))],
)
def test_pay_lag_moves_the_occurrence_to_the_pay_month(
    team: WorkspaceDb, lag: int, due: date
) -> None:
    ctx = team.ctx("owner", "owner")
    income_category, _expense = categories(team, ctx)
    source_id = _source(team, ctx, income_category, pay_lag_months=lag)
    income.log_work(team.factory, ctx, source_id, date(2026, 8, 1), Decimal("7.5"))
    occurrence = _occurrence(team, ctx, source_id, date(2026, 8, 1))
    assert occurrence is not None
    assert occurrence.due_date == due
    assert occurrence.expected_minor == 75_000


def test_occurrence_is_estimated_until_logged_then_confirmed(team: WorkspaceDb) -> None:
    ctx = team.ctx("owner", "owner")
    income_category, _expense = categories(team, ctx)
    # Clock: 2026-03-01. Lag 1: February's work is paid on 2026-03-10, still ahead.
    source_id = _source(
        team, ctx, income_category, expected_mode="fixed", expected_units_value=Decimal("10")
    )
    income.generate_workspace(team.factory, ctx, team.clock, Settings(_env_file=None))
    february = _occurrence(team, ctx, source_id, date(2026, 2, 1))
    assert february is not None
    assert (february.due_date, february.amount_state) == (date(2026, 3, 10), "estimated")
    assert february.expected_minor == 100_000

    income.log_work(team.factory, ctx, source_id, date(2026, 2, 1), Decimal("12"))
    february = _occurrence(team, ctx, source_id, date(2026, 2, 1))
    assert february is not None
    assert (february.amount_state, february.expected_minor) == ("confirmed", 120_000)


def test_manual_mode_generates_estimated_zero(team: WorkspaceDb) -> None:
    ctx = team.ctx("owner", "owner")
    income_category, _expense = categories(team, ctx)
    source_id = _source(team, ctx, income_category, pay_lag_months=0)
    income.generate_workspace(team.factory, ctx, team.clock, Settings(_env_file=None))
    march = _occurrence(team, ctx, source_id, date(2026, 3, 1))
    assert march is not None
    assert (march.amount_state, march.expected_minor) == ("estimated", 0)


def test_active_to_ends_generation(team: WorkspaceDb) -> None:
    ctx = team.ctx("owner", "owner")
    income_category, _expense = categories(team, ctx)
    source_id = _source(team, ctx, income_category, pay_lag_months=0, active_to=date(2026, 5, 1))
    income.generate_workspace(team.factory, ctx, team.clock, Settings(_env_file=None))
    assert _income_months(team, ctx, source_id) == [
        date(2026, 3, 1),
        date(2026, 4, 1),
        date(2026, 5, 1),
    ]


def test_skipping_the_parent_removes_its_pending_tax_payments(team: WorkspaceDb) -> None:
    ctx = team.ctx("owner", "owner")
    income_category, expense_category = categories(team, ctx)
    rule_id = taxes.create_rule(
        team.factory,
        ctx,
        name="Income tax",
        kind="self_paid",
        payment_category_id=expense_category,
        base="net",
        notes="",
        effective_from=date(2026, 1, 1),
        value=PercentOrFixed.percent(1200),
    )
    source_id = _source(team, ctx, income_category)
    income.attach_tax_rule(
        team.factory,
        ctx,
        source_id,
        tax_rule_id=rule_id,
        payment_category_id=expense_category,
        due_day=20,
        due_month_offset=1,
        generate_payment=True,
    )
    income.log_work(team.factory, ctx, source_id, date(2026, 8, 1), Decimal("10"))
    parent = _occurrence(team, ctx, source_id, date(2026, 8, 1))
    assert parent is not None
    with team.factory() as session:
        children = ScheduledOccurrenceRepository(session, ctx).children(parent.id)
        assert [(c.due_date, c.expected_minor) for c in children] == [(date(2026, 10, 20), 12_000)]

    from assetboard.services.occurrences import skip_occurrence

    skip_occurrence(team.factory, ctx, parent.id)
    with team.factory() as session:
        assert ScheduledOccurrenceRepository(session, ctx).children(parent.id) == []


def test_relogging_keeps_a_rescheduled_due_date(team: WorkspaceDb) -> None:
    ctx = team.ctx("owner", "owner")
    income_category, _expense = categories(team, ctx)
    source_id = _source(team, ctx, income_category)
    income.log_work(team.factory, ctx, source_id, date(2026, 8, 1), Decimal("2"))
    occurrence = _occurrence(team, ctx, source_id, date(2026, 8, 1))
    assert occurrence is not None
    from assetboard.services.occurrences import reschedule_occurrence

    reschedule_occurrence(team.factory, ctx, occurrence.id, date(2026, 9, 14))
    income.log_work(team.factory, ctx, source_id, date(2026, 8, 1), Decimal("3"))
    occurrence = _occurrence(team, ctx, source_id, date(2026, 8, 1))
    assert occurrence is not None
    assert (occurrence.due_date, occurrence.expected_minor) == (date(2026, 9, 14), 30_000)


def test_viewers_cannot_change_income(team: WorkspaceDb) -> None:
    owner = team.ctx("owner", "owner")
    income_category, _expense = categories(team, owner)
    source_id = _source(team, owner, income_category)
    viewer = team.ctx("viewer", "viewer")
    assert [row.id for row in income.list_sources(team.factory, viewer)] == [source_id]
    with pytest.raises(PermissionDenied):
        _source(team, viewer, income_category)
    with pytest.raises(PermissionDenied):
        income.log_work(team.factory, viewer, source_id, date(2026, 8, 1), Decimal("1"))
    with pytest.raises(PermissionDenied):
        income.archive_source(team.factory, viewer, source_id)


def test_working_days_need_a_supported_holiday_country(team: WorkspaceDb) -> None:
    ctx = team.ctx("owner", "owner")
    income_category, _expense = categories(team, ctx)
    with team.factory.begin() as session:
        CurrentWorkspaceRepository(session, ctx).update(country_code="ZZ")
    with pytest.raises(income.IncomeError) as error:
        _source(team, ctx, income_category, expected_mode="working_days")
    assert error.value.code == "unsupported_holidays"


# F3.3 golden example fed by the F3.4 rate x units: 1 230.00 x 19 days = 23 370.00 net
# (ADR-0022 kinds). VAT 23% added = 5 375.10; income tax 12% = 2 804.40; levy 1 000.00.
GOLDEN_PAYMENTS = {
    # Both paid by the user: received 23 370.00 + 5 375.10 = 28 745.10.
    "self_paid": (2_874_510, [537_510, 280_440, 100_000]),
    # Both withheld by the payer: 28 745.10 - 2 804.40 - 1 000.00 = 24 940.70; VAT paid.
    "payer_withheld": (2_494_070, [537_510]),
}


@pytest.mark.parametrize("deducted_kind", sorted(GOLDEN_PAYMENTS))
def test_golden_tax_rules_through_an_income_source(team: WorkspaceDb, deducted_kind: str) -> None:
    ctx = team.ctx("owner", "owner")
    income_category, expense_category = categories(team, ctx)
    rules = [
        ("VAT", "added", PercentOrFixed.percent(2300)),
        ("Income tax", deducted_kind, PercentOrFixed.percent(1200)),
        ("Levy", deducted_kind, PercentOrFixed.fixed_amount(Money(100_000, "PLN"))),
    ]
    source_id = _source(team, ctx, income_category, rate_minor=123_000)
    for name, kind, value in rules:
        rule_id = taxes.create_rule(
            team.factory,
            ctx,
            name=name,
            kind=kind,
            value=value,
            payment_day=20,
            payment_timing="next_month",
            payment_category_id=expense_category,
        )
        income.attach_tax_rule(team.factory, ctx, source_id, tax_rule_id=rule_id)
    income.log_work(team.factory, ctx, source_id, date(2026, 8, 1), Decimal("19"))
    parent = _occurrence(team, ctx, source_id, date(2026, 8, 1))
    assert parent is not None
    received, payments = GOLDEN_PAYMENTS[deducted_kind]
    assert (parent.due_date, parent.expected_minor) == (date(2026, 9, 10), received)
    with team.factory() as session:
        children = ScheduledOccurrenceRepository(session, ctx).children(parent.id)
        assert sorted((c.expected_minor for c in children), reverse=True) == payments
        # The rule's schedule: the 20th of the month after the pay date (2026-09-10).
        assert all(c.due_date == date(2026, 10, 20) for c in children)
        assert all(c.generated_by == "tax" and c.direction == "expense" for c in children)
        assert all(c.category_id == expense_category for c in children)


@pytest.mark.parametrize(
    ("pay_day", "month", "shown"),
    [
        (11, date(2026, 3, 1), True),  # pays 2026-03-11: exactly 10 days after today (03-01)
        (12, date(2026, 3, 1), False),  # pays 2026-03-12: 11 days ahead, too early to ask
        (12, date(2026, 2, 1), True),  # pays 2026-02-12: past, still missing
        (1, date(2026, 3, 1), True),  # pays today
    ],
)
def test_missing_work_log_banner_window_is_ten_days_or_past(
    team: WorkspaceDb, pay_day: int, month: date, shown: bool
) -> None:
    # F3.5: the banner asks for a missing log once its pay date is within 10 days or past.
    ctx = team.ctx("owner", "owner")
    income_category, _expense = categories(team, ctx)
    source_id = _source(team, ctx, income_category, pay_day_value=pay_day)
    expected = [(source_id, "Contract work", _month_before(month))] if shown else []
    assert income.missing_work_logs(team.factory, ctx, month) == expected


def _month_before(month: date) -> date:
    return date(month.year - (month.month == 1), (month.month - 2) % 12 + 1, 1)


def test_missing_work_log_banner_skips_fixed_sources(team: WorkspaceDb) -> None:
    ctx = team.ctx("owner", "owner")
    income_category, _expense = categories(team, ctx)
    _source(team, ctx, income_category, kind="fixed", fixed_minor=500_000, rate_minor=None)
    assert income.missing_work_logs(team.factory, ctx, date(2026, 3, 1)) == []


def _attached(team: WorkspaceDb, ctx):
    """A source with a 12 % withheld rule attached (due day 20, one month later) and a log."""
    income_category, expense_category = categories(team, ctx)
    rule_id = taxes.create_rule(
        team.factory,
        ctx,
        name="Income tax",
        kind="self_paid",
        payment_category_id=expense_category,
        base="net",
        notes="",
        effective_from=date(2026, 1, 1),
        value=PercentOrFixed.percent(1200),
    )
    source_id = _source(team, ctx, income_category)
    attachment_id = income.attach_tax_rule(
        team.factory,
        ctx,
        source_id,
        tax_rule_id=rule_id,
        payment_category_id=expense_category,
        due_day=20,
        due_month_offset=1,
        generate_payment=True,
    )
    income.log_work(team.factory, ctx, source_id, date(2026, 8, 1), Decimal("10"))
    with team.factory.begin() as session:
        other = CategoryRepository(session, ctx).create(
            name="Social security",
            name_key="social_security",
            kind="expense",
            treatment="regular",
            color="#2563eb",
            sort_order=2,
        )
        other_id = other.id
    return source_id, attachment_id, rule_id, other_id, income_category


def _tax_children(team: WorkspaceDb, ctx, source_id):
    parent = _occurrence(team, ctx, source_id, date(2026, 8, 1))
    assert parent is not None
    with team.factory() as session:
        return [
            (child.due_date, child.category_id, child.expected_minor)
            for child in ScheduledOccurrenceRepository(session, ctx).children(parent.id)
        ]


def test_updating_a_tax_attachment_resyncs_the_pending_payment(team: WorkspaceDb) -> None:
    ctx = team.ctx("owner", "owner")
    source_id, attachment_id, rule_id, other_id, _salary = _attached(team, ctx)
    assert [(due, amount) for due, _c, amount in _tax_children(team, ctx, source_id)] == [
        (date(2026, 10, 20), 12_000)
    ]
    # A changed rate shows that the amount is recalculated on the update, too.
    taxes.add_version(
        team.factory,
        ctx,
        rule_id,
        effective_from=date(2026, 9, 1),
        value=PercentOrFixed.percent(1900),
    )

    income.update_tax_attachment(
        team.factory,
        ctx,
        source_id,
        attachment_id,
        payment_category_id=other_id,
        due_day=5,
        due_month_offset=2,
        generate_payment=True,
    )

    assert _tax_children(team, ctx, source_id) == [(date(2026, 11, 5), other_id, 19_000)]
    listed = next(row for row in income.list_sources(team.factory, ctx) if row.id == source_id)
    attachment = listed.attachments[0]
    assert (attachment.due_day, attachment.due_month_offset) == (5, 2)
    with team.factory() as session:
        event = session.scalars(
            select(AuditEvent).where(AuditEvent.action == "income_source_tax_rule.updated")
        ).one()
        assert event.data == {"attachment_id": str(attachment_id), "tax_rule_id": str(rule_id)}

    # Switching the payment off removes the pending payment; switching it on brings it back.
    for generate, expected in ((False, 0), (True, 1)):
        income.update_tax_attachment(
            team.factory,
            ctx,
            source_id,
            attachment_id,
            payment_category_id=other_id,
            due_day=5,
            due_month_offset=2,
            generate_payment=generate,
        )
        assert len(_tax_children(team, ctx, source_id)) == expected


@pytest.mark.parametrize(
    ("due_day", "offset", "code"),
    [(0, 1, "invalid_tax_attachment"), (32, 1, "invalid_tax_attachment"),
     (10, -1, "invalid_tax_attachment"), (10, 25, "invalid_tax_attachment")],
)  # fmt: skip
def test_updating_a_tax_attachment_validates_day_and_offset(
    team: WorkspaceDb, due_day: int, offset: int, code: str
) -> None:
    ctx = team.ctx("owner", "owner")
    source_id, attachment_id, _rule, other_id, _salary = _attached(team, ctx)
    with pytest.raises(income.IncomeError) as caught:
        income.update_tax_attachment(
            team.factory,
            ctx,
            source_id,
            attachment_id,
            payment_category_id=other_id,
            due_day=due_day,
            due_month_offset=offset,
            generate_payment=True,
        )
    assert caught.value.code == code


def test_updating_a_tax_attachment_rejects_bad_categories_and_sources(team: WorkspaceDb) -> None:
    ctx = team.ctx("owner", "owner")
    source_id, attachment_id, _rule, other_id, salary = _attached(team, ctx)
    other_source = _source(team, ctx, salary, name="Other")

    def update(source, category):
        income.update_tax_attachment(
            team.factory,
            ctx,
            source,
            attachment_id,
            payment_category_id=category,
            due_day=10,
            due_month_offset=1,
            generate_payment=True,
        )

    with pytest.raises(income.IncomeError) as caught:
        update(source_id, salary)  # an income category
    assert caught.value.code == "invalid_tax_category"
    with pytest.raises(income.IncomeError) as caught:
        update(other_source, other_id)  # the attachment belongs to another source
    assert caught.value.code == "invalid_tax_attachment"
    income.archive_source(team.factory, ctx, source_id)
    with pytest.raises(income.IncomeError) as caught:
        update(source_id, other_id)
    assert caught.value.code == "archived"


def test_updating_a_tax_attachment_needs_an_editor(team: WorkspaceDb) -> None:
    owner = team.ctx("owner", "owner")
    source_id, attachment_id, _rule, other_id, _salary = _attached(team, owner)

    def update(ctx):
        income.update_tax_attachment(
            team.factory,
            ctx,
            source_id,
            attachment_id,
            payment_category_id=other_id,
            due_day=5,
            due_month_offset=2,
            generate_payment=True,
        )

    with pytest.raises(PermissionDenied):
        update(team.ctx("viewer", "viewer"))
    team.add_member("dee", "viewer")  # demoted: the Context still says editor
    with pytest.raises(PermissionDenied):
        update(team.ctx("dee", "editor"))
    assert _tax_children(team, owner, source_id)[0][0] == date(2026, 10, 20)


def test_rule_defaults_overrides_and_the_taxes_checklist(team: WorkspaceDb) -> None:
    """ADR-0022: NULL attachment values use the rule's schedule; set_source_taxes ticks taxes
    with an optional payment-day override and unticks the others."""
    ctx = team.ctx("owner", "owner")
    income_category, expense_category = categories(team, ctx)
    quarterly = taxes.create_rule(
        team.factory,
        ctx,
        name="Quarterly",
        kind="self_paid",
        value=PercentOrFixed.percent(1000),
        payment_day=25,
        payment_timing="after_quarter",
        payment_category_id=expense_category,
    )
    withheld = taxes.create_rule(
        team.factory, ctx, name="Withheld", kind="payer_withheld", value=PercentOrFixed.percent(500)
    )
    source_id = _source(team, ctx, income_category)
    income.set_source_taxes(team.factory, ctx, source_id, {quarterly: None, withheld: None})
    income.log_work(team.factory, ctx, source_id, date(2026, 8, 1), Decimal("10"))
    parent = _occurrence(team, ctx, source_id, date(2026, 8, 1))
    assert parent is not None
    # 10 x 100.00 = 1 000.00 net; received 1 000.00 - 5% withheld = 950.00.
    assert parent.expected_minor == 95_000
    # Paid 2026-09-10 (Q3) -> the 25th of October; the withheld tax plans nothing.
    assert [(due, amount) for due, _c, amount in _tax_children(team, ctx, source_id)] == [
        (date(2026, 10, 25), 10_000)
    ]
    income.set_source_taxes(team.factory, ctx, source_id, {quarterly: 3})
    assert [(due, amount) for due, _c, amount in _tax_children(team, ctx, source_id)] == [
        (date(2026, 10, 3), 10_000)
    ]
    resynced = _occurrence(team, ctx, source_id, date(2026, 8, 1))
    assert resynced is not None and resynced.expected_minor == 100_000
    [view] = income.list_sources(team.factory, ctx)
    assert [(a.tax_rule_id, a.due_day, a.due_month_offset) for a in view.attachments] == [
        (quarterly, 3, None)
    ]
    with pytest.raises(income.IncomeError, match="invalid_tax_attachment"):
        income.set_source_taxes(team.factory, ctx, source_id, {quarterly: 32})


def test_attaching_a_payable_tax_without_any_category_is_refused(team: WorkspaceDb) -> None:
    ctx = team.ctx("owner", "owner")
    income_category, _expense = categories(team, ctx)
    with team.factory.begin() as session:
        from assetboard.db.repositories import TaxRuleRepository

        rule = TaxRuleRepository(session, ctx).create(
            name="Legacy", kind="self_paid", base="net", notes="", payment_category_id=None
        )
        rule_id = rule.id
    source_id = _source(team, ctx, income_category)
    with pytest.raises(income.IncomeError, match="tax_without_category"):
        income.set_source_taxes(team.factory, ctx, source_id, {rule_id: None})


def test_resync_pending_income_applies_the_current_tax_model(team: WorkspaceDb) -> None:
    ctx = team.ctx("owner", "owner")
    source_id, _attachment, _rule, _other, _salary = _attached(team, ctx)
    with team.factory.begin() as session:
        parent = ScheduledOccurrenceRepository(session, ctx).for_income_work_month(
            source_id, date(2026, 8, 1)
        )
        assert parent is not None
        parent.expected_minor = 1  # as if computed by the old model
    assert income.resync_pending_income(team.factory, ctx, team.clock) >= 1
    resynced = _occurrence(team, ctx, source_id, date(2026, 8, 1))
    assert resynced is not None and resynced.expected_minor == 100_000


def test_undoing_a_skipped_income_month_brings_back_its_tax_payment(team: WorkspaceDb) -> None:
    ctx = team.ctx("owner", "owner")
    income_category, expense_category = categories(team, ctx)
    rule_id = taxes.create_rule(
        team.factory,
        ctx,
        name="VAT",
        kind="added",
        payment_category_id=expense_category,
        base="net",
        notes="",
        effective_from=date(2026, 1, 1),
        value=PercentOrFixed.percent(2300),
    )
    source_id = income.create_source(
        team.factory,
        ctx,
        name="Contract work",
        kind="variable",
        category_id=income_category,
        fixed_minor=None,
        rate_minor=123_000,
        unit_label="day",
        pay_day_value=10,
        pay_lag_months=1,
        expected_mode="manual",
        expected_units_value=None,
        average_months=3,
        active_from=date(2026, 1, 1),
        active_to=None,
    )
    income.attach_tax_rule(
        team.factory,
        ctx,
        source_id,
        tax_rule_id=rule_id,
        payment_category_id=expense_category,
        due_day=20,
        due_month_offset=0,
        generate_payment=True,
    )
    income.log_work(team.factory, ctx, source_id, date(2026, 8, 1), Decimal("19"))

    def parent_and_children():
        with team.factory() as session:
            repository = ScheduledOccurrenceRepository(session, ctx)
            parent = repository.for_income_work_month(source_id, date(2026, 8, 1))
            assert parent is not None
            return parent, repository.children(parent.id)

    parent, children = parent_and_children()
    assert len(children) == 1
    occurrences.skip_occurrence(team.factory, ctx, parent.id)
    parent, children = parent_and_children()
    assert (parent.status, children) == ("skipped", [])

    occurrences.unskip_occurrence(team.factory, ctx, parent.id)
    parent, children = parent_and_children()
    assert (parent.status, parent.expected_minor) == ("pending", 2_874_510)
    assert [(child.status, child.expected_minor) for child in children] == [("pending", 537_510)]


def test_resync_pending_income_relabels_pending_tax_payments(team: WorkspaceDb) -> None:
    """The startup resync gives pending tax payments the "<tax>: <source>" label, also when
    their income was already received (not recalculated); posted payments keep theirs."""
    ctx = team.ctx("owner", "owner")
    source_id, _attachment, _rule, _other, _salary = _attached(team, ctx)
    with team.factory.begin() as session:
        repository = ScheduledOccurrenceRepository(session, ctx)
        parent = repository.for_income_work_month(source_id, date(2026, 8, 1))
        assert parent is not None
        parent.status = "posted"  # the income arrived; its tax payment is still pending
        [child] = repository.children(parent.id)
        child.label = "Contract work tax payment"  # the label before the upgrade
        parent_id = parent.id
    income.resync_pending_income(team.factory, ctx, team.clock)
    with team.factory() as session:
        [child] = ScheduledOccurrenceRepository(session, ctx).children(parent_id)
        assert child.label == "Income tax: Contract work"
    # Posted payments keep their stored label; pending ones follow the workspace language.
    with team.factory.begin() as session:
        CurrentWorkspaceRepository(session, ctx).update(locale="pl")
        [child] = ScheduledOccurrenceRepository(session, ctx).children(parent_id)
        child.status = "posted"
        child.label = "Old label"
    income.resync_pending_income(team.factory, ctx, team.clock)
    with team.factory() as session:
        [child] = ScheduledOccurrenceRepository(session, ctx).children(parent_id)
        assert child.label == "Old label"


def test_renaming_a_tax_rule_relabels_its_pending_payments(team: WorkspaceDb) -> None:
    ctx = team.ctx("owner", "owner")
    source_id, _attachment, rule_id, _other, _salary = _attached(team, ctx)
    with team.factory.begin() as session:
        CurrentWorkspaceRepository(session, ctx).update(locale="pl")
    with team.factory() as session:
        from assetboard.db.repositories import TaxRuleRepository

        rule = TaxRuleRepository(session, ctx).get_or_raise(rule_id)
        fields = {
            "kind": rule.kind,
            "base": rule.base,
            "payment_day": rule.payment_day,
            "payment_timing": rule.payment_timing,
            "payment_category_id": rule.payment_category_id,
        }
    taxes.update_rule(team.factory, ctx, rule_id, name="PIT", **fields)
    parent = _occurrence(team, ctx, source_id, date(2026, 8, 1))
    assert parent is not None
    with team.factory() as session:
        labels = [c.label for c in ScheduledOccurrenceRepository(session, ctx).children(parent.id)]
    assert labels == ["PIT: Contract work"]
