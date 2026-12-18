from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy import select

from assetboard.db.models.identity import AuditEvent
from assetboard.db.repositories import LoanRepository, NotFound
from assetboard.domain.loans import (
    OverpaymentMode,
    OverpaymentStrategy,
)
from assetboard.domain.money import Money
from assetboard.services import loan_payments, loan_scenarios, loan_schedule, loans
from assetboard.services.archive import _has_loan_scenarios, workspace_is_empty
from assetboard.services.context import PermissionDenied
from tests.tenant.workspace_db import WorkspaceDb, workspace_db


@pytest.fixture
def team(tmp_path):
    for db in workspace_db(tmp_path):
        db.add_member("owner", "owner")
        db.add_member("editor", "editor")
        db.add_member("viewer", "viewer")
        yield db


def _money(minor: int, currency: str = "EUR") -> Money:
    return Money(minor, currency)


def _create(team: WorkspaceDb, **overrides):
    values = {
        "entry_path": "original",
        "name": "Mortgage",
        "kind": "annuity",
        "principal_original": _money(30_000_000),
        "current_balance": None,
        "balance_date": None,
        "origination_date": date(2026, 1, 1),
        "first_payment_date": date(2026, 2, 1),
        "term_months": 360,
        "payment_day": 1,
        "rate_mode": "fixed",
        "fixed_rate_bp": 550,
        "reference_rate_id": None,
        "margin_bp": None,
        "high_rate_confirmed": False,
        "installment_override": None,
        "overpayment_mode": "none",
        "overpayment_amount": None,
        "overpayment_strategy": "reduce_term",
    }
    values.update(overrides)
    return loans.create_loan(team.factory, team.ctx("owner", "owner"), **values)


def _params(**overrides) -> loan_scenarios.ScenarioParameters:
    values: dict[str, object] = {
        "name": None,
        "overpayment_mode": None,
        "overpayment_amount": None,
        "strategy": None,
        "rate_shift_bp": None,
        "rate_shift_from": None,
        "one_off_date": None,
        "one_off_amount": None,
    }
    values.update(overrides)
    return loan_scenarios.ScenarioParameters(**values)  # type: ignore[arg-type]


def test_comparison_has_baseline_current_and_ephemeral_rows(team: WorkspaceDb) -> None:
    loan_id = _create(
        team,
        overpayment_mode="fixed_extra",
        overpayment_amount=_money(100_000),
        overpayment_strategy="reduce_term",
    )
    comparison = loan_scenarios.compare_loan_scenarios(
        team.factory,
        team.ctx("owner", "owner"),
        loan_id,
        [
            _params(
                one_off_date=date(2026, 6, 1),
                one_off_amount=_money(500_000),
                strategy=OverpaymentStrategy.REDUCE_TERM,
            )
        ],
    )
    assert comparison.error_code is None
    assert comparison.baseline is not None and comparison.current is not None
    assert comparison.baseline.label == "Baseline"
    assert comparison.current.label == "Current plan"
    assert [row.label for row in comparison.ephemeral] == ["What-if 1"]
    assert len(comparison.rows) == 3
    assert comparison.baseline.total_interest is not None
    assert comparison.current.total_interest is not None
    what_if = comparison.ephemeral[0]
    assert what_if.total_interest is not None and what_if.total_paid is not None
    assert what_if.schedule is not None
    assert comparison.baseline.schedule is not None
    assert what_if.months_saved is not None and what_if.months_saved > 0
    assert what_if.interest_saved == Money(
        comparison.baseline.total_interest.amount_minor - what_if.total_interest.amount_minor,
        "EUR",
    )
    assert what_if.interest_saved is not None and what_if.interest_saved.amount_minor > 0
    assert (
        comparison.current.total_interest.amount_minor
        < comparison.baseline.total_interest.amount_minor
    )


def test_identical_parameters_produce_identical_results(team: WorkspaceDb) -> None:
    loan_id = _create(team)
    parameters = _params(
        overpayment_mode=OverpaymentMode.FIXED_EXTRA,
        overpayment_amount=_money(75_000),
        strategy=OverpaymentStrategy.REDUCE_INSTALLMENT,
        rate_shift_bp=100,
        rate_shift_from=date(2026, 7, 1),
        one_off_date=date(2026, 9, 1),
        one_off_amount=_money(250_000),
    )
    first = loan_scenarios.compare_loan_scenarios(
        team.factory, team.ctx("owner", "owner"), loan_id, [parameters]
    )
    second = loan_scenarios.compare_loan_scenarios(
        team.factory, team.ctx("owner", "owner"), loan_id, [parameters]
    )
    assert first.ephemeral[0].schedule is not None
    assert second.ephemeral[0].schedule is not None
    assert first.ephemeral[0].schedule == second.ephemeral[0].schedule
    assert first.ephemeral[0].total_interest == second.ephemeral[0].total_interest
    assert first.ephemeral[0].payoff_date == second.ephemeral[0].payoff_date


def test_overpayment_strategy_lump_sum_and_rate_shift_are_applied(team: WorkspaceDb) -> None:
    loan_id = _create(team)
    comparison = loan_scenarios.compare_loan_scenarios(
        team.factory,
        team.ctx("owner", "owner"),
        loan_id,
        [
            _params(
                overpayment_mode=OverpaymentMode.FIXED_EXTRA,
                overpayment_amount=_money(80_000),
                strategy=OverpaymentStrategy.REDUCE_INSTALLMENT,
                rate_shift_bp=150,
                rate_shift_from=date(2026, 7, 1),
                one_off_date=date(2026, 10, 1),
                one_off_amount=_money(300_000),
            )
        ],
    )
    row = comparison.ephemeral[0]
    assert row.error_code is None and row.schedule is not None
    assert row.parameters is not None
    assert row.parameters.overpayment_mode is OverpaymentMode.FIXED_EXTRA
    # The first row before the shift keeps 5.5%; the shift is effective from July.
    rows = row.schedule.rows
    assert rows[4].annual_rate_bp == 550
    assert rows[5].annual_rate_bp == 700
    assert any(item.overpayment.amount_minor for item in rows)
    # The lump sum is on top of the fixed extra, not a replacement.
    assert row.total_paid is not None and comparison.current is not None
    assert comparison.current.schedule is not None
    assert row.schedule.rows != comparison.current.schedule.rows


def test_a_scenario_error_becomes_a_row_error(team: WorkspaceDb) -> None:
    loan_id = _create(team)
    comparison = loan_scenarios.compare_loan_scenarios(
        team.factory,
        team.ctx("owner", "owner"),
        loan_id,
        [
            _params(rate_shift_bp=-600, rate_shift_from=date(2026, 7, 1)),
            _params(rate_shift_bp=500, rate_shift_from=date(2026, 7, 1)),
        ],
    )
    assert comparison.error_code is None
    first, second = comparison.ephemeral
    assert first.error_code == "invalid_rate_shift" and first.schedule is None
    assert second.error_code is None and second.schedule is not None
    assert first.months_saved is None and first.interest_saved is None


def test_a_broken_loan_is_a_page_level_error(team: WorkspaceDb) -> None:
    ctx = team.ctx("owner", "owner")
    with team.factory.begin() as session:
        LoanRepository(session, ctx).create(
            name="No rate loan",
            kind="annuity",
            currency="EUR",
            principal_original_minor=100_000,
            origination_date=date(2026, 1, 1),
            first_payment_date=date(2026, 2, 1),
            term_months=12,
            payment_day=1,
            rate_mode="fixed",
            day_count="monthly",
            margin_bp=None,
            reference_rate_id=None,
            installment_override_minor=None,
            overpayment_mode="none",
            overpayment_amount_minor=None,
            overpayment_strategy="reduce_term",
            archived_at=None,
        )
        loan_id = LoanRepository(session, ctx).ordered()[0].id
    comparison = loan_scenarios.compare_loan_scenarios(team.factory, ctx, loan_id, [])
    assert comparison.error_code == "missing_rate"
    assert comparison.rows == ()
    assert comparison.baseline is None and comparison.current is None


def test_saved_scenarios_upsert_list_and_delete_with_audit(team: WorkspaceDb) -> None:
    loan_id = _create(team)
    editor = team.ctx("editor", "editor")
    scenario_id = loan_scenarios.create_or_update_loan_scenario(
        team.factory,
        editor,
        loan_id,
        _params(
            name="  Overpay  ",
            overpayment_mode=OverpaymentMode.FIXED_EXTRA,
            overpayment_amount=_money(50_000),
        ),
    )
    saved = loan_scenarios.list_loan_scenarios(team.factory, team.ctx("viewer", "viewer"), loan_id)
    assert len(saved) == 1
    assert saved[0].id == scenario_id
    assert saved[0].name == "Overpay"
    assert saved[0].parameters.overpayment_amount == _money(50_000)

    same = loan_scenarios.create_or_update_loan_scenario(
        team.factory,
        editor,
        loan_id,
        _params(
            name="overpay",
            overpayment_mode=OverpaymentMode.FIXED_EXTRA,
            overpayment_amount=_money(60_000),
            one_off_date=date(2026, 8, 1),
            one_off_amount=_money(10_000),
        ),
    )
    assert same == scenario_id
    saved = loan_scenarios.list_loan_scenarios(team.factory, editor, loan_id)
    assert len(saved) == 1
    assert saved[0].parameters.overpayment_amount == _money(60_000)
    assert saved[0].parameters.one_off_amount == _money(10_000)

    comparison = loan_scenarios.compare_loan_scenarios(team.factory, editor, loan_id, [])
    assert [row.name for row in comparison.saved] == ["overpay"]
    assert comparison.saved[0].scenario_id == scenario_id

    with team.factory() as session:
        actions = list(session.scalars(select(AuditEvent.action).order_by(AuditEvent.ts)))
    assert "loan_scenario.created" in actions
    assert "loan_scenario.updated" in actions
    with team.factory() as session:
        data = list(session.scalars(select(AuditEvent.data)))
    assert all("amount" not in str(item) for item in data)

    loan_scenarios.delete_loan_scenario(team.factory, editor, loan_id, scenario_id)
    assert loan_scenarios.list_loan_scenarios(team.factory, editor, loan_id) == ()
    with team.factory() as session:
        assert "loan_scenario.deleted" in set(session.scalars(select(AuditEvent.action)))


def test_viewers_read_but_cannot_write(team: WorkspaceDb) -> None:
    loan_id = _create(team)
    viewer = team.ctx("viewer", "viewer")
    assert loan_scenarios.list_loan_scenarios(team.factory, viewer, loan_id) == ()
    assert (
        loan_scenarios.compare_loan_scenarios(team.factory, viewer, loan_id, []).error_code is None
    )
    with pytest.raises(PermissionDenied):
        loan_scenarios.create_or_update_loan_scenario(
            team.factory, viewer, loan_id, _params(name="Mine")
        )
    editor = team.ctx("editor", "editor")
    scenario_id = loan_scenarios.create_or_update_loan_scenario(
        team.factory, editor, loan_id, _params(name="Ours")
    )
    with pytest.raises(PermissionDenied):
        loan_scenarios.delete_loan_scenario(team.factory, viewer, loan_id, scenario_id)


def test_an_archived_loan_refuses_scenario_writes(team: WorkspaceDb) -> None:
    loan_id = _create(team)
    editor = team.ctx("editor", "editor")
    scenario_id = loan_scenarios.create_or_update_loan_scenario(
        team.factory, editor, loan_id, _params(name="Before archive")
    )
    loans.archive_loan(team.factory, team.ctx("owner", "owner"), loan_id)
    with pytest.raises(loans.LoanError) as raised:
        loan_scenarios.create_or_update_loan_scenario(
            team.factory, editor, loan_id, _params(name="After archive")
        )
    assert raised.value.code == "archived"
    with pytest.raises(loans.LoanError) as deleted:
        loan_scenarios.delete_loan_scenario(team.factory, editor, loan_id, scenario_id)
    assert deleted.value.code == "archived"


def test_too_many_ephemeral_scenarios_are_refused(team: WorkspaceDb) -> None:
    loan_id = _create(team)
    with pytest.raises(loans.LoanError) as raised:
        loan_scenarios.compare_loan_scenarios(
            team.factory,
            team.ctx("owner", "owner"),
            loan_id,
            [_params() for _ in range(4)],
        )
    assert raised.value.code == "too_many_scenarios"


def test_comparison_labels_follow_the_request_locale(team: WorkspaceDb) -> None:
    loan_id = _create(team)
    comparison = loan_scenarios.compare_loan_scenarios(
        team.factory, team.ctx("owner", "owner"), loan_id, [], locale="pl"
    )
    assert comparison.baseline is not None and comparison.current is not None
    assert comparison.baseline.label == "Scenariusz bazowy"
    assert comparison.current.label == "Bieżący plan"


def test_saved_scenarios_compare_against_the_current_plan(team: WorkspaceDb) -> None:
    loan_id = _create(
        team,
        overpayment_mode="fixed_extra",
        overpayment_amount=_money(100_000),
        overpayment_strategy="reduce_term",
    )
    editor = team.ctx("editor", "editor")
    loan_scenarios.create_or_update_loan_scenario(
        team.factory,
        editor,
        loan_id,
        _params(
            name="More",
            overpayment_mode=OverpaymentMode.FIXED_EXTRA,
            overpayment_amount=_money(200_000),
        ),
    )
    loan_scenarios.create_or_update_loan_scenario(
        team.factory,
        editor,
        loan_id,
        _params(name="None", overpayment_mode=OverpaymentMode.NONE),
    )
    comparison = loan_scenarios.compare_loan_scenarios(team.factory, editor, loan_id, [])
    assert comparison.current is not None
    assert comparison.current.total_interest is not None
    saved = {row.name: row for row in comparison.saved}
    more = saved["More"]
    assert more.interest_saved_vs_current is not None
    assert more.interest_saved_vs_current.amount_minor > 0
    assert more.months_saved_vs_current is not None and more.months_saved_vs_current > 0
    assert more.interest_saved_vs_current_abs == more.interest_saved_vs_current
    assert more.months_saved_vs_current_abs == more.months_saved_vs_current
    none = saved["None"]
    assert none.interest_saved_vs_current is not None
    assert none.interest_saved_vs_current.amount_minor < 0
    assert none.months_saved_vs_current is not None and none.months_saved_vs_current < 0
    assert none.interest_saved_vs_current_abs is not None
    assert none.interest_saved_vs_current_abs.amount_minor > 0
    assert none.months_saved_vs_current_abs is not None
    assert none.months_saved_vs_current_abs > 0


def test_a_scenario_from_another_workspace_is_not_visible(team: WorkspaceDb) -> None:
    other_workspace = team.add_workspace("Other")
    team.add_member("other", "owner", other_workspace)
    other_ctx = team.ctx("other", "owner", other_workspace)
    other_loan = _create(team, name="Other mortgage")
    # The owner's workspace has a loan; the other workspace context cannot see it.
    with pytest.raises(NotFound):
        loan_scenarios.list_loan_scenarios(team.factory, other_ctx, other_loan)
    with pytest.raises(NotFound):
        loan_scenarios.compare_loan_scenarios(team.factory, other_ctx, other_loan, [])


def test_the_archive_emptiness_check_sees_scenarios(team: WorkspaceDb) -> None:
    loan_id = _create(team)
    loan_scenarios.create_or_update_loan_scenario(
        team.factory,
        team.ctx("owner", "owner"),
        loan_id,
        _params(name="Saved"),
    )
    with team.factory() as session:
        assert _has_loan_scenarios(session, team.ctx("owner", "owner"))
        assert not workspace_is_empty(session, team.ctx("owner", "owner"))


def test_parameters_from_a_saved_model_keep_the_loan_currency(team: WorkspaceDb) -> None:
    loan_id = _create(team)
    loan_scenarios.create_or_update_loan_scenario(
        team.factory,
        team.ctx("owner", "owner"),
        loan_id,
        _params(
            name="Saved",
            overpayment_mode=OverpaymentMode.TARGET_TOTAL,
            overpayment_amount=_money(120_000),
        ),
    )
    saved = loan_scenarios.list_loan_scenarios(team.factory, team.ctx("owner", "owner"), loan_id)[0]
    assert saved.parameters.overpayment_amount == _money(120_000)
    assert saved.parameters.overpayment_mode is OverpaymentMode.TARGET_TOTAL


def test_scenarios_share_recorded_history_and_apply_variations_forward(
    team: WorkspaceDb,
) -> None:
    loan_id = _create(
        team,
        name="Regression mortgage",
        principal_original=_money(12_000_000),
        fixed_rate_bp=600,
        term_months=24,
    )
    owner = team.ctx("owner", "owner")
    before = loan_schedule.loan_schedule(team.factory, owner, loan_id)
    assert before.schedule is not None
    balance = next(row.closing for row in before.schedule.rows if row.date == date(2026, 3, 1))
    loan_payments.create_loan_checkpoint(
        team.factory, owner, loan_id, as_of=date(2026, 3, 1), remaining_principal=balance
    )
    loan_payments.create_loan_payment(
        team.factory,
        owner,
        loan_id,
        date_value=date(2026, 2, 1),
        kind="installment",
        total=_money(531_000),
        principal=_money(470_000),
        interest=_money(60_000),
        costs=_money(1_000),
        overpayment=_money(0),
    )
    loan_scenarios.create_or_update_loan_scenario(
        team.factory,
        owner,
        loan_id,
        _params(
            name="Extra",
            overpayment_mode=OverpaymentMode.FIXED_EXTRA,
            overpayment_amount=_money(50_000),
        ),
    )
    comparison = loan_scenarios.compare_loan_scenarios(
        team.factory,
        owner,
        loan_id,
        [_params(rate_shift_bp=200, rate_shift_from=date(2026, 1, 15))],
    )
    assert comparison.error_code is None
    assert comparison.coverage_start == date(2026, 1, 1)
    assert comparison.prior_unknown is False
    assert comparison.recorded_count == 1
    assert comparison.recorded_start == date(2026, 2, 1)
    assert comparison.recorded_end == date(2026, 2, 1)
    assert comparison.baseline is not None and comparison.current is not None
    assert comparison.baseline.total_interest is not None
    assert comparison.current.total_interest is not None
    assert len(comparison.saved) == 1 and len(comparison.ephemeral) == 1
    saved = comparison.saved[0]
    what_if = comparison.ephemeral[0]
    rows = [comparison.baseline, comparison.current, saved, what_if]
    for row in rows:
        assert row.error_code is None and row.schedule is not None and row.lifetime is not None
        lifetime = row.lifetime
        assert lifetime.coverage_start == date(2026, 1, 1)
        assert lifetime.recorded_count == 1
        assert lifetime.recorded_interest == _money(60_000)
        assert lifetime.recorded_costs == _money(1_000)
        assert lifetime.recorded_total == _money(531_000)
        assert lifetime.recorded_principal == _money(470_000)
        # The fixed history row Mar 1 remains estimated at its original projected interest (576.41)
        # in every row, even when a what-if shifts the rate from a date before the checkpoint.
        forward_interest = sum(item.interest.amount_minor for item in row.schedule.rows)
        assert lifetime.estimated_interest.amount_minor - forward_interest == 57_641
        assert row.total_interest == lifetime.lifetime_interest
        assert row.total_paid == lifetime.lifetime_paid
        assert lifetime.lifetime_paid == _money(
            lifetime.recorded_total.amount_minor + lifetime.estimated_total.amount_minor
        )
    assert comparison.current.total_interest == _money(60_000 + 57_641 + 646_695)
    assert comparison.baseline.total_interest == comparison.current.total_interest
    assert comparison.baseline.total_paid == comparison.current.total_paid
    assert saved.total_interest is not None and comparison.baseline.total_interest is not None
    assert saved.total_interest.amount_minor < comparison.current.total_interest.amount_minor
    assert saved.interest_saved == Money(
        comparison.baseline.total_interest.amount_minor - saved.total_interest.amount_minor,
        "EUR",
    )
    assert saved.interest_saved_vs_current == Money(
        comparison.current.total_interest.amount_minor - saved.total_interest.amount_minor,
        "EUR",
    )
    assert saved.interest_saved_vs_current is not None
    assert saved.interest_saved_vs_current.amount_minor > 0
    assert what_if.total_interest is not None
    assert what_if.interest_saved == Money(
        comparison.baseline.total_interest.amount_minor - what_if.total_interest.amount_minor,
        "EUR",
    )
    # A +2pp shift increases lifetime interest while history stays fixed.
    assert what_if.total_interest.amount_minor > comparison.current.total_interest.amount_minor


def test_scenarios_share_linked_recorded_overpayments_including_the_baseline(
    team: WorkspaceDb,
) -> None:
    loan_id = _create(
        team,
        name="Recorded overpayment mortgage",
        principal_original=_money(12_000_000),
        fixed_rate_bp=600,
        term_months=24,
    )
    owner = team.ctx("owner", "owner")
    loans.add_overpayment(
        team.factory,
        owner,
        loan_id,
        date_value=date(2026, 2, 1),
        amount=_money(1_200_000),
        note="Bonus",
    )
    plan = loans.get_loan(team.factory, owner, loan_id).overpayments[0]
    loan_payments.create_loan_payment(
        team.factory,
        owner,
        loan_id,
        date_value=date(2026, 2, 1),
        kind="overpayment",
        total=_money(1_200_000),
        planned_overpayment_id=plan.id,
    )
    loan_scenarios.create_or_update_loan_scenario(
        team.factory,
        owner,
        loan_id,
        _params(
            name="Extra",
            overpayment_mode=OverpaymentMode.FIXED_EXTRA,
            overpayment_amount=_money(25_000),
        ),
    )
    comparison = loan_scenarios.compare_loan_scenarios(
        team.factory,
        owner,
        loan_id,
        [_params(rate_shift_bp=100, rate_shift_from=date(2026, 4, 1))],
    )
    assert comparison.error_code is None
    assert comparison.baseline is not None and comparison.current is not None
    saved = comparison.saved[0]
    what_if = comparison.ephemeral[0]
    rows = [comparison.baseline, comparison.current, saved, what_if]
    for row in rows:
        assert row.error_code is None and row.lifetime is not None and row.total_paid is not None
        lifetime = row.lifetime
        assert lifetime.recorded_count == 1
        assert lifetime.recorded_overpayment == _money(1_200_000)
        assert lifetime.recorded_total == _money(1_200_000)
        assert lifetime.recorded_principal == _money(0)
        assert lifetime.recorded_interest == _money(0)
        assert lifetime.recorded_costs == _money(0)
        assert row.total_paid == lifetime.lifetime_paid
        assert row.total_interest is not None
        # The recorded overpayment is shared history, not double-counted or ignored by baseline.
        assert row.total_paid.amount_minor == 12_000_000 + row.total_interest.amount_minor
    baseline = comparison.baseline
    current = comparison.current
    assert baseline.lifetime is not None
    assert baseline.total_interest is not None and baseline.total_paid is not None
    assert current.total_paid is not None
    assert baseline.schedule == current.schedule
    assert baseline.payoff_date == current.payoff_date
    assert baseline.total_interest == current.total_interest
    assert baseline.total_paid == current.total_paid
    assert baseline.total_paid.amount_minor == (
        baseline.lifetime.recorded_total.amount_minor
        + baseline.lifetime.estimated_total.amount_minor
    )
    assert baseline.total_paid.amount_minor < 13_200_000


def test_scenarios_share_history_when_the_current_plan_has_regular_overpayments(
    team: WorkspaceDb,
) -> None:
    loan_id = _create(
        team,
        name="Overpaying mortgage",
        principal_original=_money(12_000_000),
        fixed_rate_bp=600,
        term_months=24,
        overpayment_mode="fixed_extra",
        overpayment_amount=_money(50_000),
    )
    owner = team.ctx("owner", "owner")
    before = loan_schedule.loan_schedule(team.factory, owner, loan_id)
    assert before.schedule is not None
    balance = next(row.closing for row in before.schedule.rows if row.date == date(2026, 3, 1))
    loan_payments.create_loan_checkpoint(
        team.factory, owner, loan_id, as_of=date(2026, 3, 1), remaining_principal=balance
    )
    loan_scenarios.create_or_update_loan_scenario(
        team.factory,
        owner,
        loan_id,
        _params(
            name="More",
            overpayment_mode=OverpaymentMode.FIXED_EXTRA,
            overpayment_amount=_money(100_000),
        ),
    )
    comparison = loan_scenarios.compare_loan_scenarios(
        team.factory,
        owner,
        loan_id,
        [_params(rate_shift_bp=-100, rate_shift_from=date(2026, 4, 1))],
    )
    assert comparison.error_code is None
    assert comparison.baseline is not None and comparison.current is not None
    saved = comparison.saved[0]
    what_if = comparison.ephemeral[0]
    assert comparison.baseline.total_interest is not None
    assert comparison.current.total_interest is not None
    assert saved.total_interest is not None and what_if.total_interest is not None
    assert (
        comparison.baseline.total_interest.amount_minor
        > comparison.current.total_interest.amount_minor
    )
    assert comparison.current.total_interest.amount_minor > saved.total_interest.amount_minor
    assert what_if.total_interest.amount_minor < comparison.current.total_interest.amount_minor
    history_estimates = set()
    for row, label in (
        (comparison.baseline, "baseline"),
        (comparison.current, "current"),
        (saved, "saved"),
        (what_if, "what-if"),
    ):
        assert row.error_code is None and row.schedule is not None and row.lifetime is not None
        lifetime = row.lifetime
        assert lifetime.coverage_start == date(2026, 1, 1)
        assert lifetime.prior_unknown is False
        assert lifetime.recorded_count == 0
        forward_interest = sum(item.interest.amount_minor for item in row.schedule.rows)
        history_estimates.add(lifetime.estimated_interest.amount_minor - forward_interest)
        assert row.total_interest == lifetime.lifetime_interest
        assert row.total_paid == lifetime.lifetime_paid
        expected_saved = (
            comparison.baseline.total_interest.amount_minor
            - lifetime.lifetime_interest.amount_minor
        )
        assert row.interest_saved == (None if label == "baseline" else Money(expected_saved, "EUR"))
    assert len(history_estimates) == 1 and next(iter(history_estimates)) > 0
