"""Pure demo plan tests (F9.11a): determinism, ordering and the amount conversion table."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from assetboard.domain.demo import (
    CURRENCY_FACTORS,
    DEMO_DATASET_VERSION,
    DEMO_EXCLUDED_MODELS,
    build_plan,
    convert_amount,
    convert_signed_amount,
)


def _plan(reference: date = date(2026, 11, 20), *, locale: str = "en", currency: str = "EUR"):
    return build_plan(
        reference_date=reference,
        locale=locale,
        base_currency=currency,
        translate=lambda message: message,
    )


def test_same_reference_locale_and_currency_produce_an_equal_plan() -> None:
    first = _plan()
    second = _plan()
    assert first == second
    assert first.version == DEMO_DATASET_VERSION


def test_a_different_reference_date_shifts_every_month_and_changes_the_sample() -> None:
    first = _plan(date(2026, 11, 20))
    second = _plan(date(2026, 12, 20))
    assert first.months != second.months
    assert first.closed_month != second.closed_month
    assert first.transactions != second.transactions
    assert first.transactions[0].day != second.transactions[0].day


def test_the_plan_is_stably_sorted() -> None:
    plan = _plan()
    assert list(plan.transactions) == sorted(
        plan.transactions,
        key=lambda row: (row.day, row.direction, row.description, row.category),
    )
    assert list(plan.planned_values) == sorted(
        plan.planned_values, key=lambda row: (row.month, row.category)
    )
    assert list(plan.price_points) == sorted(
        plan.price_points, key=lambda row: (row.instrument, row.day)
    )
    assert list(plan.fx_points) == sorted(
        plan.fx_points, key=lambda row: (row.quote_currency, row.day)
    )
    assert list(plan.investment_transactions) == sorted(
        plan.investment_transactions,
        key=lambda row: (row.day, row.type, row.instrument, row.quantity),
    )


@pytest.mark.parametrize(
    ("amount", "currency", "expected_minor"),
    [
        (Decimal("10"), "EUR", 1000),
        (Decimal("10"), "PLN", 4300),
        (Decimal("10"), "USD", 1100),
        (Decimal("10"), "GBP", 850),
        (Decimal("10"), "CHF", 950),
        (Decimal("10"), "SEK", 1000),  # unknown currencies keep the EUR amount
        (Decimal("12.34"), "PLN", 5306),  # 12.34 * 4.3 = 53.062, half up
    ],
)
def test_amount_conversion_table(amount: Decimal, currency: str, expected_minor: int) -> None:
    money = convert_amount(amount, currency)
    assert (money.amount_minor, money.currency) == (expected_minor, currency)


def test_bill_amounts_round_to_whole_currency_units() -> None:
    assert convert_amount(Decimal("12.34"), "PLN", whole=True).amount_minor == 5300
    assert convert_amount(Decimal("12.50"), "EUR", whole=True).amount_minor == 1300
    assert convert_amount(Decimal("12.50"), "JPY").amount_minor == 13  # 0 minor units


def test_conversion_refuses_negative_or_non_finite_amounts() -> None:
    with pytest.raises(ValueError):
        convert_amount(Decimal("-1"), "EUR")
    with pytest.raises(ValueError):
        convert_amount(Decimal("NaN"), "EUR")


def test_currency_factors_are_the_documented_table() -> None:
    assert dict(CURRENCY_FACTORS) == {
        "EUR": Decimal("1"),
        "PLN": Decimal("4.3"),
        "USD": Decimal("1.1"),
        "GBP": Decimal("0.85"),
        "CHF": Decimal("0.95"),
    }


def test_excluded_models_are_operational_tables_and_user_what_ifs_with_reasons() -> None:
    assert set(DEMO_EXCLUDED_MODELS) == {
        "ApiToken",
        "ApiTransactionKey",
        "Invitation",
        "NotificationPreference",
        "EmailDelivery",
        "ReminderSlot",
        "PriceAlert",
        "LatestAlertQuote",
        "PriceSourceConfig",
        "ProviderError",
        "LoanScenario",
        "LoanPayment",
        "InstallmentPlan",
        "NetWorthSnapshot",
        "DashboardPreference",
    }
    assert all(reason.strip() for reason in DEMO_EXCLUDED_MODELS.values())
    assert DEMO_EXCLUDED_MODELS["LoanScenario"] == "scenarios are user what-ifs, not sample data"
    assert (
        DEMO_EXCLUDED_MODELS["LoanPayment"] == "actual payments are user records, not sample data"
    )
    assert DEMO_EXCLUDED_MODELS["NetWorthSnapshot"] == (
        "snapshots are legacy data; net-worth history is derived from valuations"
    )


def test_plan_amounts_use_the_base_currency_and_expected_shapes() -> None:
    plan = _plan(currency="PLN")
    assert all(row.amount.currency == "PLN" for row in plan.transactions)
    assert all(row.amount.currency == "PLN" for row in plan.planned_values)
    assert all(
        value.value.currency == "PLN" for item in plan.networth_items for value in item.values
    )
    assert len(plan.months) == 4
    assert len(plan.planned_values) == 21 * 4
    assert {row.type for row in plan.investment_transactions} >= {
        "buy",
        "sell",
        "dividend",
        "split",
    }
    assert {row.freq for row in plan.recurring} == {"once", "weekly", "monthly", "yearly"}


def test_nothing_is_dated_after_t_except_planned_future_rows() -> None:
    reference = date(2026, 11, 20)
    plan = _plan(reference)
    assert all(row.day <= reference for row in plan.transactions)
    assert all(row.day <= reference for row in plan.investment_transactions)
    assert all(row.day <= reference for row in plan.price_points)
    assert all(row.day <= reference for row in plan.fx_points)
    assert all(point.as_of <= reference for item in plan.networth_items for point in item.values)
    future_items = [row for row in plan.recurring if row.start_date > reference]
    assert {row.key for row in future_items} == {"insurance", "one-time"}


def test_the_plan_contains_both_loan_entry_paths_and_a_reference_rate() -> None:
    plan = _plan(currency="PLN")
    assert len(plan.reference_rates) == 1
    assert plan.reference_rates[0].values[0][0] < plan.reference_rates[0].values[-1][0]
    assert len(plan.loans) == 3
    assert {row.entry_path for row in plan.loans} == {"original", "current"}
    assert {row.rate_mode for row in plan.loans} == {"fixed", "variable"}
    tranched = next(row for row in plan.loans if row.drawdown_mode == "tranches")
    assert len(tranched.transfers) == 2
    assert tranched.principal_original is not None
    assert (
        0
        < sum(amount.amount_minor for _day, amount, _note in tranched.transfers)
        < (tranched.principal_original.amount_minor)
    )
    assert all(
        row.principal_original and row.principal_original.currency == "PLN" for row in plan.loans
    )


def test_demo_fixed_loans_seed_one_starting_rate() -> None:
    reference = date(2026, 11, 20)
    plan = _plan(reference)
    by_name = {row.name: row for row in plan.loans}
    mortgage = by_name["Mortgage"]
    car = by_name["Car loan"]
    renovation = by_name["Renovation loan"]

    assert mortgage.rate_changes == (
        (date(2023, 11, 1), 550),
        (date(2025, 11, 1), 600),
    )
    assert renovation.origination_date == date(2025, 5, 1)
    assert renovation.rate_changes == ((date(2025, 5, 1), 650),)
    assert renovation.fixed_rate_bp == 650
    assert renovation.principal_original is not None
    assert renovation.principal_original.amount_minor == 12_000_000
    assert [(day, amount.amount_minor) for day, amount, _note in renovation.transfers] == [
        (date(2025, 5, 1), 8_000_000),
        (date(2025, 11, 1), 2_000_000),
    ]

    assert car.rate_mode == "variable"
    assert car.fixed_rate_bp is None
    assert car.reference_rate_name == "Sample reference rate"
    assert car.margin_bp == 150
    assert car.rate_changes == ()

    for loan in plan.loans:
        effective_dates = [day for day, _rate_bp in loan.rate_changes]
        assert len(effective_dates) == len(set(effective_dates))


def test_the_plan_has_a_live_fire_plan_with_events_and_a_loan_choice() -> None:
    reference = date(2026, 11, 20)
    plan = _plan(reference, currency="PLN")
    fire = plan.fire
    assert fire.reference_year == reference.year
    assert fire.birth_year == reference.year - 38
    assert fire.birth_year + fire.horizon_age > reference.year + 30
    assert fire.rule == "swr" and fire.swr_bp == 400
    assert {event.kind for event in fire.events} == {
        "cash",
        "expense_change",
        "income_change",
        "saving_override",
    }
    assert [event.year_offset for event in fire.events] == sorted(
        event.year_offset for event in fire.events
    )
    assert list(fire.events) == sorted(
        fire.events, key=lambda event: (event.year_offset, event.kind, event.label)
    )
    assert any(event.amount.amount_minor < 0 for event in fire.events)
    assert any(event.year_offset < 0 for event in fire.events)  # archived history
    assert fire.income.currency == "PLN"
    assert fire.ignored_loan == "Car loan"


def test_signed_conversion_keeps_the_sign() -> None:
    positive = convert_signed_amount(Decimal("25"), "PLN", whole=True)
    negative = convert_signed_amount(Decimal("-25"), "PLN", whole=True)
    assert (positive.amount_minor, positive.currency) == (10800, "PLN")
    assert (negative.amount_minor, negative.currency) == (-10800, "PLN")
