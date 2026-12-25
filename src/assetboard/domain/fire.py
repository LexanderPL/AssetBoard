"""FIRE scenarios and the pure projection engine (F8.1-F8.2).

The FIRE planner stores rates in integer basis points, ages in whole years and every amount in
integer minor units of the scenario's currency. Nothing here reads the database, the clock or
the environment.

Signed amounts (an explicit exception to overview §3.2, which stores income and expense amounts
positive): a contribution override is the net saving (positive) or dissaving (negative) of that
year, and an event is a cash withdrawal/addition or an increase/reduction of the annual expense
or income series. The sign is the meaning, so the model keeps it.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal
from enum import StrEnum

from assetboard.domain.money import Money, minor_unit_for
from assetboard.domain.months import YearMonth
from assetboard.domain.text import collapse_whitespace, has_rejected_characters, text_key
from assetboard.domain.transactions import MAX_AMOUNT_MINOR, EntryError, amount_minor

MIN_YEAR = 1900
MAX_YEAR = 2199
MAX_NAME_LENGTH = 200
MAX_NAME_KEY_LENGTH = 255
MAX_LABEL_LENGTH = 200
MAX_EVENT_ROWS = 200
MIN_HORIZON_AGE = 1
MAX_HORIZON_AGE = 120
MAX_STOP_WORKING_AGE = 120
DEFAULT_LIFE_EXPECTANCY = 90

# Hard bounds accepted by the service and the database.
RATE_HARD_MIN_BP = -2000
RATE_HARD_MAX_BP = 5000
SWR_HARD_MIN_BP = 50
SWR_HARD_MAX_BP = 2000

# Ranges treated as ordinary; a rate outside them needs one explicit confirmation.
INFLATION_SANE_BP = (0, 1000)
REAL_RETURN_SANE_BP = (-200, 800)
INCOME_GROWTH_SANE_BP = (0, 1000)
SWR_SANE_BP = (200, 600)

# Illustrative starting values (owner decision 2026-11-13): clearly editable, not advice.
ILLUSTRATIVE_INFLATION_BP = 250
ILLUSTRATIVE_REAL_RETURN_BP = 500
ILLUSTRATIVE_INCOME_GROWTH_BP = 300
ILLUSTRATIVE_SWR_BP = 400

# F8.5 sensitivity: the default axes are real return -2..+2 pp and expenses -20..+20% of the
# saved plan, in one-step increments. A caller may pass other axes within these caps.
MAX_SENSITIVITY_RETURN_DELTAS = 9
MAX_SENSITIVITY_EXPENSE_FACTORS = 9
MAX_SENSITIVITY_CELLS = 81
DEFAULT_RETURN_DELTAS_BP = (-200, -100, 0, 100, 200)
DEFAULT_EXPENSE_FACTORS_BP = (8000, 9000, 10000, 11000, 12000)


class Rule(StrEnum):
    """How the projection decides that the portfolio covers the plan."""

    RETURNS_COVER_EXPENSES = "returns_cover_expenses"
    SWR = "swr"
    LASTS_TO_HORIZON = "lasts_to_horizon"


class IncomeMode(StrEnum):
    MANUAL = "manual"
    TRAILING_12M = "trailing_12m"


class ExpensesMode(StrEnum):
    MANUAL = "manual"
    TRAILING_12M = "trailing_12m"


class PortfolioMode(StrEnum):
    MANUAL = "manual"
    LINKED_INVESTABLE = "linked_investable"


class EventKind(StrEnum):
    """A one-off cash flow, a permanent change or a whole-year saving override."""

    CASH = "cash"
    EXPENSE_CHANGE = "expense_change"
    INCOME_CHANGE = "income_change"
    SAVING_OVERRIDE = "saving_override"


def age_at_start(start_year: int, birth_year: int) -> int:
    """The age used by validation: the scenario's start year minus the birth year."""
    return start_year - birth_year


def saving_override_years(start_year: int, birth_year: int, horizon_age: int) -> range:
    """Allowed saving-override years: the first full plan year through the horizon year."""
    return range(start_year + 1, birth_year + horizon_age + 1)


def event_years(start_year: int, birth_year: int, horizon_age: int) -> range:
    """Allowed event years: the start year itself through the horizon year."""
    return range(start_year, birth_year + horizon_age + 1)


def year_in_window(year: int, window: range) -> bool:
    return year in window


@dataclass(frozen=True, slots=True)
class TrailingWindow:
    """Twelve complete calendar months ending before ``today``'s month.

    The current, partial month is always excluded: ``end`` is the month before today and
    ``start`` is eleven months before ``end``. ``first_day`` and ``last_day`` bound the window
    inclusively.
    """

    start: YearMonth
    end: YearMonth

    @property
    def months(self) -> int:
        return 12

    @property
    def first_day(self) -> date:
        return self.start.first_day

    @property
    def last_day(self) -> date:
        return self.end.last_day

    def contains(self, day: date) -> bool:
        """Whether ``day`` falls inside the window (both bounds inclusive)."""
        return self.first_day <= day <= self.last_day


def trailing_window(today: date) -> TrailingWindow:
    """The last twelve **full** calendar months before ``today``'s month."""
    end = YearMonth.from_date(today).prev()
    if end is None:
        raise ValueError("today is before the first supported month")
    start = end
    for _ in range(11):
        previous = start.prev()
        if previous is None:
            raise ValueError("the trailing window starts before the first supported month")
        start = previous
    return TrailingWindow(start=start, end=end)


def round_ratio(numerator: int, denominator: int) -> int:
    """``numerator / denominator`` rounded half away from zero, exactly and once."""
    if denominator <= 0:
        raise ValueError("denominator must be positive")
    if numerator >= 0:
        return (2 * numerator + denominator) // (2 * denominator)
    return -((-2 * numerator + denominator) // (2 * denominator))


def annualize_minor(total_minor: int, months: int) -> int:
    """Scale a window total to a year from the months that have data.

    ``total_minor * 12 / months`` is rounded half away from zero exactly once. Zero months is an
    error: the caller must block instead of inventing a zero annual amount.
    """
    if months <= 0:
        raise ValueError("at least one month with data is needed")
    return round_ratio(total_minor * 12, months)


def default_horizon_age(life_expectancy: int | None) -> int:
    """The profile's life expectancy, or 90 when the profile has none."""
    if life_expectancy is None:
        return DEFAULT_LIFE_EXPECTANCY
    return life_expectancy


def in_range(value: int, bounds: tuple[int, int]) -> bool:
    low, high = bounds
    return low <= value <= high


def extreme_rate_change(
    *,
    inflation_bp: int,
    real_return_bp: int,
    income_growth_bp: int,
    swr_bp: int | None,
    previous: tuple[int, int, int, int | None] | None,
) -> bool:
    """Whether a **changed** rate falls outside its ordinary range.

    ``previous`` is the saved ``(inflation, real return, income growth, withdrawal)`` tuple, or
    ``None`` for a new scenario. Only a field whose value changed asks for confirmation again,
    so editing another field of a plan with an unusual rate does not nag on every save.
    """
    current = (inflation_bp, real_return_bp, income_growth_bp, swr_bp)
    bounds = (INFLATION_SANE_BP, REAL_RETURN_SANE_BP, INCOME_GROWTH_SANE_BP, SWR_SANE_BP)
    for value, sane, saved in zip(
        current, bounds, previous or (None, None, None, None), strict=True
    ):
        if value is not None and not in_range(value, sane) and (saved is None or value != saved):
            return True
    return False


def clean_scenario_name(value: str) -> str:
    """Trimmed, whitespace-collapsed, no control/invisible characters, within its column."""
    if has_rejected_characters(value.strip()):
        raise ValueError("invalid_name")
    cleaned = collapse_whitespace(value)
    if not cleaned or len(cleaned) > MAX_NAME_LENGTH:
        raise ValueError("invalid_name")
    if len(text_key(cleaned)) > MAX_NAME_KEY_LENGTH:
        raise ValueError("invalid_name")
    return cleaned


def clean_event_label(value: str) -> str:
    """Trimmed, whitespace-collapsed, non-empty and free of control/invisible characters."""
    if has_rejected_characters(value.strip()):
        raise ValueError("invalid_label")
    cleaned = collapse_whitespace(value)
    if not cleaned or len(cleaned) > MAX_LABEL_LENGTH:
        raise ValueError("invalid_label")
    return cleaned


def signed_amount_minor(amount: Decimal, currency: str) -> int:
    """Signed minor units of ``amount`` without rounding; zero is allowed.

    ``amount_minor`` refuses zero and negatives (ledger rows are positive); a FIRE contribution
    or event keeps its sign, so the magnitude goes through the shared check and the sign is
    applied afterwards. Error codes are the ledger's: ``too_many_decimals``,
    ``amount_too_large``, ``invalid_amount``.
    """
    if type(amount) is not Decimal or not amount.is_finite():
        raise EntryError("invalid_amount")
    if amount == 0:
        return 0
    magnitude = amount_minor(abs(amount), currency)
    return magnitude if amount > 0 else -magnitude


class FireProjectionError(ValueError):
    """Invalid projection input; ``field`` and ``code`` name the problem for the caller.

    ``year`` names the projection row that triggered a row-level error (for example a negative
    effective expense line), so the page can show where the plan became impossible.
    """

    def __init__(self, field: str, code: str, *, year: int | None = None) -> None:
        super().__init__(code)
        self.field = field
        self.code = code
        self.year = year


class SensitivityError(ValueError):
    """Invalid sensitivity axes, or a scaled cell that cannot be projected.

    ``field`` and ``code`` name the problem for the caller. ``year`` names the projected row that
    failed in a scaled cell, when there is one.
    """

    def __init__(self, field: str, code: str, *, year: int | None = None) -> None:
        super().__init__(code)
        self.field = field
        self.code = code
        self.year = year


@dataclass(frozen=True, slots=True)
class ProjectionEvent:
    """A one-off cash flow or a permanent change to one annual series.

    ``CASH`` amounts are nominal minor units in their event year. ``INCOME_CHANGE`` and
    ``EXPENSE_CHANGE`` amounts are annual amounts in the plan's first year's money and stay
    active from the event year onward.
    """

    year: int
    kind: EventKind
    amount: Money


@dataclass(frozen=True, slots=True)
class ProjectionLoan:
    """One live loan's recurring payment and projected payoff year.

    ``annual_payment`` is the next scheduled monthly payment times twelve, including its
    regular overpayment and costs. Future one-off overpayments change only ``payoff_year``.
    An included loan adds this fixed nominal payment to expenses through the year before
    ``payoff_year``. An ignored loan stays in the inflating expenses baseline through the
    horizon and has no separate fixed component. Nonempty ``scheduled_payments`` represent a
    separate expense by calendar year outside the baseline. For these loans, ``annual_payment``
    describes the first projected payment year, and ignoring them removes the expense.
    """

    annual_payment: Money
    payoff_year: int
    included: bool = True
    scheduled_payments: tuple[tuple[int, Money], ...] = ()


@dataclass(frozen=True, slots=True)
class ProjectionInputs:
    """Everything the pure projection needs; every amount is in ``currency``.

    An omitted ``valuation_date`` represents January 1 of ``start_year``.
    """

    currency: str
    birth_year: int
    start_year: int
    horizon_age: int
    stop_working_age: int
    inflation_bp: int
    real_return_bp: int
    income_growth_bp: int
    rule: Rule
    swr_bp: int | None
    start_income: Money
    start_expenses: Money
    start_portfolio: Money
    events: tuple[ProjectionEvent, ...] = ()
    loans: tuple[ProjectionLoan, ...] = ()
    valuation_date: date | None = None


@dataclass(frozen=True, slots=True)
class ProjectionRow:
    """One plan year in nominal money.

    ``expenses`` combines three components: the signed living baseline (entered annual expenses
    minus every included loan's annual payment, inflated from the start year), the unchanged
    inflated expense-change events, and the fixed nominal annual payment of every included loan
    whose payoff year is still ahead. Ignored loans stay entirely in the inflated baseline. It is
    never negative: a row that would be negative is a projection error.
    ``loan_payment`` reports the loans currently in the plan: included loans before their payoff
    and ignored loans for the whole horizon; it is part of ``expenses``, not subtracted twice.
    ``gain`` is the nominal investment gain on the opening net worth, using exact compounding of
    the annual inflation and real-return rates. In the first row, the recurring income,
    expenses, reported baseline loan payments and gain are prorated to the days remaining in
    the year. Scheduled payments already cover only the remaining dates and are added in full.
    Every row adds ``net`` (income minus expenses, or a saving override), ``gain`` and
    ``cash`` to its opening net worth. ``income_stopped`` indicates that base salary has stopped.
    """

    year: int
    age: int
    income: Money
    expenses: Money
    loan_payment: Money
    net: Money
    gain: Money
    cash: Money
    net_worth: Money
    is_fire: bool
    income_stopped: bool


@dataclass(frozen=True, slots=True)
class Projection:
    """A complete projection plus the nominal metrics the plan page shows.

    ``inputs`` is the validated input with its currency canonicalized to uppercase, so it
    matches the currency of every row's ``Money`` values. ``fire_number`` is the portfolio
    needed at the FIRE row: that row's annual nominal expenses divided by the rule's rate (the
    withdrawal rate, or the return above inflation under returns-cover-expenses). It is
    ``None`` when FIRE is never reached, the rate is not positive, or the rule has no
    rate-based target (``lasts_to_horizon``). ``plan_progress_bp`` is the starting portfolio
    divided by the rate-based FIRE-number threshold at the FIRE row (that row's annual nominal
    expenses divided by the rule's rate), rounded once. It is ``None`` when FIRE is never reached,
    the threshold is not positive, or the rule has no rate-based threshold (``lasts_to_horizon``).
    """

    inputs: ProjectionInputs
    rows: tuple[ProjectionRow, ...]
    fire_index: int | None
    fire_year: int | None
    fire_age: int | None
    years_to_fire: int | None
    networth_at_fire: Money | None
    fire_number: Money | None
    plan_progress_bp: int | None
    depletion_age: int | None
    min_networth_after_stop: Money | None


@dataclass(frozen=True, slots=True)
class SensitivityCell:
    """One return/expense combination and the FIRE age it reaches, if any."""

    return_delta_bp: int
    expense_factor_bp: int
    effective_return_bp: int
    fire_age: int | None
    fire_year: int | None
    is_base: bool


@dataclass(frozen=True, slots=True)
class SensitivityRow:
    """One expense level across every return delta, in the axes' order."""

    expense_factor_bp: int
    cells: tuple[SensitivityCell, ...]


@dataclass(frozen=True, slots=True)
class SensitivityGrid:
    """A complete sensitivity table; never-fire cells keep ``None`` instead of an age.

    ``min_fire_age`` and ``max_fire_age`` cover the reached cells only (``None`` when no cell
    reaches FIRE). ``base_cell`` is the saved plan itself (delta 0, factor 10000).
    """

    return_deltas_bp: tuple[int, ...]
    expense_factors_bp: tuple[int, ...]
    rows: tuple[SensitivityRow, ...]
    base_cell: SensitivityCell
    min_fire_age: int | None
    max_fire_age: int | None


@dataclass(frozen=True, slots=True)
class _ProjectionLoan:
    annual_payment_minor: int
    payoff_year: int
    included: bool


@dataclass(frozen=True, slots=True)
class _ProjectionPlan:
    currency: str
    birth_year: int
    start_year: int
    valuation_date: date
    horizon_age: int
    stop_working_age: int
    inflation_bp: int
    real_return_bp: int
    income_growth_bp: int
    rule: Rule
    swr_bp: int | None
    start_income_minor: int
    living_baseline_minor: int
    start_portfolio_minor: int
    overrides: dict[int, int]
    cash_by_year: dict[int, int]
    income_changes: dict[int, int]
    expense_changes: dict[int, int]
    loans: tuple[_ProjectionLoan, ...]
    scheduled_loan_payments: dict[int, int]


def _integer(value: object, field: str, code: str) -> int:
    if type(value) is not int:
        raise FireProjectionError(field, code)
    return value


def _currency(value: object, field: str) -> str:
    if not isinstance(value, str):
        raise FireProjectionError(field, "invalid_currency")
    try:
        minor_unit_for(value)
    except ValueError:
        raise FireProjectionError(field, "invalid_currency") from None
    return value.upper()


def _rate(value: object, field: str) -> int:
    rate = _integer(value, field, "invalid_rate")
    if not RATE_HARD_MIN_BP <= rate <= RATE_HARD_MAX_BP:
        raise FireProjectionError(field, "invalid_rate")
    return rate


def _money_minor(money: Money, field: str, currency: str, *, signed: bool) -> int:
    if money.currency != currency:
        raise FireProjectionError(field, "invalid_currency")
    amount = money.amount_minor
    if abs(amount) > MAX_AMOUNT_MINOR or (not signed and amount < 0):
        raise FireProjectionError(field, "invalid_amount")
    return amount


def _validate(inputs: ProjectionInputs) -> _ProjectionPlan:
    currency = _currency(inputs.currency, "currency")

    birth_year = _integer(inputs.birth_year, "birth_year", "invalid_birth_year")
    start_year = _integer(inputs.start_year, "start_year", "invalid_start_year")
    if not MIN_YEAR <= birth_year <= MAX_YEAR:
        raise FireProjectionError("birth_year", "invalid_birth_year")
    if not MIN_YEAR <= start_year <= MAX_YEAR:
        raise FireProjectionError("start_year", "invalid_start_year")
    valuation_date = inputs.valuation_date
    if valuation_date is None:
        valuation_date = date(start_year, 1, 1)
    if type(valuation_date) is not date or valuation_date.year != start_year:
        raise FireProjectionError("valuation_date", "invalid_valuation_date")
    if birth_year > start_year:
        raise FireProjectionError("birth_year", "invalid_birth_year")
    age = age_at_start(start_year, birth_year)

    horizon_age = _integer(inputs.horizon_age, "horizon_age", "invalid_horizon")
    if not MIN_HORIZON_AGE <= horizon_age <= MAX_HORIZON_AGE:
        raise FireProjectionError("horizon_age", "invalid_horizon")
    if horizon_age <= age:
        raise FireProjectionError("horizon_age", "horizon_not_after_age")
    last_year = birth_year + horizon_age
    if last_year > MAX_YEAR:
        raise FireProjectionError("horizon_age", "invalid_horizon")

    stop_working_age = _integer(inputs.stop_working_age, "stop_working_age", "invalid_stop_age")
    if not 0 <= stop_working_age <= MAX_STOP_WORKING_AGE:
        raise FireProjectionError("stop_working_age", "invalid_stop_age")

    inflation_bp = _rate(inputs.inflation_bp, "inflation_bp")
    real_return_bp = _rate(inputs.real_return_bp, "real_return_bp")
    income_growth_bp = _rate(inputs.income_growth_bp, "income_growth_bp")

    try:
        rule = Rule(inputs.rule)
    except (TypeError, ValueError):
        raise FireProjectionError("rule", "invalid_rule") from None
    swr_bp: int | None
    if rule is Rule.SWR:
        if inputs.swr_bp is None:
            raise FireProjectionError("swr_bp", "invalid_swr")
        swr_bp = _integer(inputs.swr_bp, "swr_bp", "invalid_swr")
        if not SWR_HARD_MIN_BP <= swr_bp <= SWR_HARD_MAX_BP:
            raise FireProjectionError("swr_bp", "invalid_swr")
    else:
        if inputs.swr_bp is not None:
            raise FireProjectionError("swr_bp", "invalid_swr")
        swr_bp = None

    start_income_minor = _money_minor(inputs.start_income, "start_income", currency, signed=False)
    start_expenses_minor = _money_minor(
        inputs.start_expenses, "start_expenses", currency, signed=False
    )
    start_portfolio_minor = _money_minor(
        inputs.start_portfolio, "start_portfolio", currency, signed=False
    )

    overrides: dict[int, int] = {}
    cash_by_year: dict[int, int] = {}
    income_changes: dict[int, int] = {}
    expense_changes: dict[int, int] = {}
    for event in inputs.events:
        year = _integer(event.year, "events", "rows_outside_window")
        if not start_year <= year <= last_year:
            raise FireProjectionError("events", "rows_outside_window")
        try:
            kind = EventKind(event.kind)
        except (TypeError, ValueError):
            raise FireProjectionError("events", "invalid_event_kind") from None
        amount = _money_minor(event.amount, "events", currency, signed=True)
        if kind is EventKind.CASH:
            cash_by_year[year] = cash_by_year.get(year, 0) + amount
        elif kind is EventKind.INCOME_CHANGE:
            income_changes[year] = income_changes.get(year, 0) + amount
        elif kind is EventKind.EXPENSE_CHANGE:
            expense_changes[year] = expense_changes.get(year, 0) + amount
        else:
            if year <= start_year:
                raise FireProjectionError("events", "saving_override_current_year")
            if year in overrides:
                raise FireProjectionError("events", "duplicate_saving_override")
            overrides[year] = amount

    loans: list[_ProjectionLoan] = []
    included_total = 0
    scheduled_loan_payments: dict[int, int] = {}
    for loan in inputs.loans:
        annual = _money_minor(loan.annual_payment, "loans", currency, signed=False)
        if annual <= 0:
            raise FireProjectionError("loans", "invalid_amount")
        payoff_year = _integer(loan.payoff_year, "loans", "invalid_payoff_year")
        if not start_year <= payoff_year <= MAX_YEAR:
            raise FireProjectionError("loans", "invalid_payoff_year")
        if type(loan.included) is not bool:
            raise FireProjectionError("loans", "invalid_loan")
        if loan.scheduled_payments:
            years: set[int] = set()
            for year, payment in loan.scheduled_payments:
                year = _integer(year, "loans", "invalid_payoff_year")
                if not start_year <= year <= payoff_year or year in years:
                    raise FireProjectionError("loans", "invalid_payoff_year")
                years.add(year)
                minor = _money_minor(payment, "loans", currency, signed=False)
                if loan.included:
                    total = scheduled_loan_payments.get(year, 0) + minor
                    if total > MAX_AMOUNT_MINOR:
                        raise FireProjectionError("loans", "invalid_amount")
                    scheduled_loan_payments[year] = total
            continue
        if loan.included:
            included_total += annual
        loans.append(
            _ProjectionLoan(
                annual_payment_minor=annual,
                payoff_year=payoff_year,
                included=loan.included,
            )
        )
    if included_total > MAX_AMOUNT_MINOR:
        raise FireProjectionError("loans", "invalid_amount")

    # The living baseline is the entered expenses minus every included loan's annual payment,
    # unclamped: it may be negative when the scheduled payments exceed the entered expenses, and
    # the fixed active loan payments are added back separately each year until payoff.
    living_baseline_minor = start_expenses_minor - included_total
    return _ProjectionPlan(
        currency=currency,
        birth_year=birth_year,
        start_year=start_year,
        valuation_date=valuation_date,
        horizon_age=horizon_age,
        stop_working_age=stop_working_age,
        inflation_bp=inflation_bp,
        real_return_bp=real_return_bp,
        income_growth_bp=income_growth_bp,
        rule=rule,
        swr_bp=swr_bp,
        start_income_minor=start_income_minor,
        living_baseline_minor=living_baseline_minor,
        start_portfolio_minor=start_portfolio_minor,
        overrides=overrides,
        cash_by_year=cash_by_year,
        income_changes=income_changes,
        expense_changes=expense_changes,
        loans=tuple(loans),
        scheduled_loan_payments=scheduled_loan_payments,
    )


def _inflate(value: int, rate_bp: int, years: int) -> int:
    """``value * (1 + rate) ** years`` with one half-up rounding at the end."""
    return round_ratio(value * (10_000 + rate_bp) ** years, 10_000**years)


def _active_changes(changes: dict[int, int], rate_bp: int, years: int, year: int) -> int:
    """Inflate every active event group from the start year; one rounding per group."""
    total = 0
    for change_year, amount in changes.items():
        if change_year <= year:
            total += _inflate(amount, rate_bp, years)
    return total


def _annual_expenses(plan: _ProjectionPlan, year: int, offset: int) -> int:
    living = _inflate(plan.living_baseline_minor, plan.inflation_bp, offset)
    fixed_loans = sum(
        loan.annual_payment_minor
        for loan in plan.loans
        if loan.included and year < loan.payoff_year
    )
    base_expenses = living + fixed_loans
    expenses = base_expenses + _active_changes(
        plan.expense_changes, plan.inflation_bp, offset, year
    )
    if expenses < 0:
        field = "loans" if base_expenses < 0 else "events"
        raise FireProjectionError(field, "expenses_negative", year=year)
    return expenses


def _build_rows(
    plan: _ProjectionPlan, currency: str, *, stop_working_age: int
) -> list[ProjectionRow]:
    """Build the nominal row series for one stop-working age; no FIRE row is marked."""
    last_year = plan.birth_year + plan.horizon_age
    # Exact nominal compounding in basis points: ((1 + inflation) * (1 + real return) - 1).
    # The numerator is over 100,000,000 so one opening * numerator / denominator rounds once.
    gain_numerator = (
        plan.inflation_bp * 10_000
        + plan.real_return_bp * 10_000
        + plan.inflation_bp * plan.real_return_bp
    )
    next_january = date(plan.start_year + 1, 1, 1)
    days_remaining = (next_january - plan.valuation_date).days
    days_in_year = (next_january - date(plan.start_year, 1, 1)).days
    rows: list[ProjectionRow] = []
    opening = plan.start_portfolio_minor
    for offset in range(last_year - plan.start_year + 1):
        year = plan.start_year + offset
        row_age = year - plan.birth_year
        income_stopped = row_age >= stop_working_age
        base_income = (
            0
            if income_stopped
            else _inflate(plan.start_income_minor, plan.income_growth_bp, offset)
        )
        income = base_income + _active_changes(
            plan.income_changes, plan.income_growth_bp, offset, year
        )
        expenses = _annual_expenses(plan, year, offset)
        loan_payment = sum(
            loan.annual_payment_minor
            for loan in plan.loans
            if not loan.included or year < loan.payoff_year
        )
        days = days_remaining if offset == 0 else days_in_year
        if offset == 0:
            income = round_ratio(income * days, days_in_year)
            expenses = round_ratio(expenses * days, days_in_year)
            loan_payment = round_ratio(loan_payment * days, days_in_year)
        scheduled = plan.scheduled_loan_payments.get(year, 0)
        expenses += scheduled
        loan_payment += scheduled
        net = plan.overrides.get(year, income - expenses)
        cash = plan.cash_by_year.get(year, 0)
        gain = round_ratio(opening * gain_numerator * days, 100_000_000 * days_in_year)
        net_worth = opening + net + gain + cash
        rows.append(
            ProjectionRow(
                year=year,
                age=row_age,
                income=Money(income, currency),
                expenses=Money(expenses, currency),
                loan_payment=Money(loan_payment, currency),
                net=Money(net, currency),
                gain=Money(gain, currency),
                cash=Money(cash, currency),
                net_worth=Money(net_worth, currency),
                is_fire=False,
                income_stopped=income_stopped,
            )
        )
        opening = net_worth
    return rows


def _rate_fire_index(
    plan: _ProjectionPlan, rows: list[ProjectionRow], *, first_annual_expenses: int
) -> int | None:
    """The first row where the rate-based rule fires; opening balances index the previous row."""
    for offset, row in enumerate(rows):
        opening = (
            plan.start_portfolio_minor if offset == 0 else rows[offset - 1].net_worth.amount_minor
        )
        if opening < 0:
            continue
        expenses = first_annual_expenses if offset == 0 else row.expenses.amount_minor
        if plan.rule is Rule.SWR:
            assert plan.swr_bp is not None
            if opening * plan.swr_bp >= expenses * 10_000:
                return offset
        elif opening * plan.real_return_bp > expenses * 10_000:
            return offset
    return None


def _horizon_fire_index(plan: _ProjectionPlan, currency: str, *, age: int) -> int | None:
    """The earliest age where stopping base income still lasts through the horizon.

    Candidate ages stop at the earlier of the configured income-stop age and the year before the
    horizon: the rule cannot choose a retirement age later than base income is configured to stop,
    or after the last projected year. If base income has already stopped, today is the only
    candidate. The check starts at the candidate's opening balance and requires every later net
    worth to be non-negative; zero at the horizon counts as lasting.
    """
    last_candidate = max(age, min(plan.stop_working_age, plan.horizon_age - 1))
    for stop_age in range(age, last_candidate + 1):
        rows = _build_rows(plan, currency, stop_working_age=stop_age)
        fire_offset = stop_age - age
        opening = (
            plan.start_portfolio_minor
            if fire_offset == 0
            else rows[fire_offset - 1].net_worth.amount_minor
        )
        if opening < 0:
            continue
        if all(row.net_worth.amount_minor >= 0 for row in rows[fire_offset:]):
            return fire_offset
    return None


def project(inputs: ProjectionInputs) -> Projection:
    """Project one FIRE plan year by year from ``start_year`` through ``horizon_age``.

    The first opening balance is the portfolio as of the valuation date. The first row
    includes that date through December 31. Multiply its recurring income, expenses and
    annual nominal gain by the fraction of calendar days remaining, rounding each line
    once. The closing balance adds net saving, gain and the whole one-time cash flow to the
    opening balance. Following rows are full calendar years. The annual nominal gain
    compounds inflation and the return above inflation exactly:
    ``(1 + inflation) * (1 + real return) - 1``. Base income grows with income growth while the
    row's age is below the stop age. The entered expenses already include loan payments; the
    projection subtracts every included loan's annual payment to form the signed living baseline
    ``B0 = E0 - included_loan_total`` (unclamped), inflates that baseline once per year with
    inflation, adds expense-change events unchanged (separate components inflated from the start
    year and active from their event year), and adds each included loan's fixed nominal annual
    payment only while ``year < payoff_year``. Saving overrides replace the net line for their
    year but leave the shown income, expenses and cash untouched. All series continue to the
    horizon after FIRE and after income stops.

    Loans outside the baseline add scheduled payments by calendar year after proration.
    For the partial first year, rate-based FIRE compares against the ordinary annual run rate
    plus the remaining scheduled payments for that year. For baseline loans, a future one-off
    overpayment moves the payoff year and leaves the annual payment unchanged. An
    included loan's payment is fixed in nominal money, disappears from the first row when its
    payoff is in the current year, and never inflates. Ignored loans stay entirely in the
    inflating baseline (no subtraction, fixed component or drop). ``loan_payment`` reports the
    part of the expense line still attributable to loans (included loans before their payoff and
    ignored loans throughout); it is not an additional subtraction. A negative effective expense
    line raises :class:`FireProjectionError` with ``expenses_negative`` and the row's ``year``:
    ``field`` is ``loans`` when the loan-adjusted base before expense changes is negative and
    ``events`` when an expense change drives the line below zero; a plan can never declare FIRE
    on a negative expense line.

    Under ``returns_cover_expenses`` the first row whose non-negative opening net worth earns a
    return above inflation that covers the year's annual nominal expenses is the FIRE row:
    ``opening * real_return_bp > expenses * 10_000``. That preserves real capital; the strict
    comparison and the opening balance mean the crossing is marked in the first row where the
    previous year's balance already earns enough. Under ``swr`` the first row with
    ``opening net worth * swr >= expenses`` wins. Both rules use the annual expense run rate
    in the partial first year. Cash does not enter either predicate in its own event year.

    Under ``lasts_to_horizon`` the FIRE row is the earliest age from the current age through the
    earlier of the configured income-stop age and the year before the horizon where a candidate
    retirement survives. The candidate simulation stops **base income at that candidate age** and
    keeps every other series and event as entered; the displayed rows still follow the configured
    income-stop age. Every net worth from the candidate row through the horizon, and the opening
    balance at the candidate age, must be non-negative; zero at the horizon counts as lasting.
    The rule cannot choose an age later than the configured income-stop age or the last projected
    year; if base income has already stopped, the current age is the only candidate.

    ``fire_number`` is the FIRE row's annual nominal expenses divided by the rule's rate (the
    withdrawal rate, or the return above inflation when returns must cover expenses), rounded
    once. It is ``None`` when FIRE is never reached or that rate is not positive.
    ``plan_progress_bp`` is the starting portfolio divided by the rate-based FIRE-number
    threshold at the FIRE row (that row's annual nominal expenses divided by the same rate), rounded
    once; it is ``None`` when FIRE is never reached or that threshold is not positive.
    ``lasts_to_horizon`` has no rate-based FIRE number or threshold, so both are ``None`` even
    when FIRE is reached; ``networth_at_fire`` remains the projected closing net worth.

    ``depletion_age`` and ``min_networth_after_stop`` look at rows from
    ``max(0, stop_working_age - age_at_start)`` onward, inclusive. Invalid inputs raise
    :class:`FireProjectionError` with a form-friendly ``field`` and ``code``.
    """
    plan = _validate(inputs)
    currency = plan.currency
    projection_inputs = (
        inputs if inputs.currency == currency else replace(inputs, currency=currency)
    )
    age = age_at_start(plan.start_year, plan.birth_year)
    rows = _build_rows(plan, currency, stop_working_age=plan.stop_working_age)
    first_annual_expenses = _annual_expenses(
        plan, plan.start_year, 0
    ) + plan.scheduled_loan_payments.get(plan.start_year, 0)
    fire_index = (
        _horizon_fire_index(plan, currency, age=age)
        if plan.rule is Rule.LASTS_TO_HORIZON
        else _rate_fire_index(plan, rows, first_annual_expenses=first_annual_expenses)
    )
    if fire_index is not None:
        rows[fire_index] = replace(rows[fire_index], is_fire=True)

    fire_row = rows[fire_index] if fire_index is not None else None
    fire_year = plan.start_year + fire_index if fire_index is not None else None
    fire_age = age + fire_index if fire_index is not None else None

    fire_expenses = None
    if fire_row is not None:
        fire_expenses = first_annual_expenses if fire_index == 0 else fire_row.expenses.amount_minor
    rate_bp = plan.swr_bp if plan.rule is Rule.SWR else plan.real_return_bp
    fire_number: Money | None = None
    plan_progress_bp: int | None = None
    if (
        plan.rule is not Rule.LASTS_TO_HORIZON
        and fire_expenses is not None
        and rate_bp is not None
        and rate_bp > 0
    ):
        fire_number = Money(round_ratio(fire_expenses * 10_000, rate_bp), currency)
        if fire_expenses > 0:
            plan_progress_bp = round_ratio(plan.start_portfolio_minor * rate_bp, fire_expenses)

    retirement_start = max(0, plan.stop_working_age - age)
    retirement_rows = rows[retirement_start:]
    depletion_age = next(
        (row.age for row in retirement_rows if row.net_worth.amount_minor < 0), None
    )
    min_after_stop = min((row.net_worth.amount_minor for row in retirement_rows), default=None)

    return Projection(
        inputs=projection_inputs,
        rows=tuple(rows),
        fire_index=fire_index,
        fire_year=fire_year,
        fire_age=fire_age,
        years_to_fire=fire_index,
        networth_at_fire=fire_row.net_worth if fire_row is not None else None,
        fire_number=fire_number,
        plan_progress_bp=plan_progress_bp,
        depletion_age=depletion_age,
        min_networth_after_stop=(
            Money(min_after_stop, currency) if min_after_stop is not None else None
        ),
    )


def _sensitivity_axis(values: Iterable[int], field: str, limit: int) -> tuple[int, ...]:
    """Validate one axis: a non-empty, unique tuple of exact integers within ``limit``."""
    try:
        items = tuple(values)
    except TypeError:
        raise SensitivityError(field, "invalid_value") from None
    if not items:
        raise SensitivityError(field, "empty_axis")
    if len(items) > limit:
        raise SensitivityError(field, "too_many_values")
    seen: set[int] = set()
    for value in items:
        if type(value) is not int:
            raise SensitivityError(field, "invalid_value")
        if value in seen:
            raise SensitivityError(field, "duplicate_value")
        seen.add(value)
    return items


def sensitivity(
    inputs: ProjectionInputs,
    return_deltas_bp: Iterable[int],
    expense_factors_bp: Iterable[int],
) -> SensitivityGrid:
    """Project the plan across return deltas and expense multipliers (F8.5).

    Each cell changes only the real return (``base + delta``) and scales the signed living
    baseline, every ``expense_change`` event and each loan's recurring annual payment by
    ``factor / 10000``. Each component is rounded half away from zero once. The starting
    expenses are reconstructed from the scaled baseline and the scaled included payments.
    Cash, income and saving overrides keep their saved values. A loan's payoff year and included
    flag stay as projected. The axes must include the base cell (delta 0 and factor
    10000), are otherwise free, and are validated before any projection: exact integers, unique,
    non-empty, at most nine values each and 81 cells, with every effective return inside the
    projection's hard rate bounds and every scaled expense component inside the projection
    amount limit. Invalid axes raise :class:`SensitivityError`; an invalid plan raises the
    projection's own :class:`FireProjectionError` before any scaled cell is projected, and a
    scaled cell whose effective expenses would be negative raises :class:`SensitivityError` with
    ``expenses_negative`` and the row's ``year``. The function only reads its arguments: it has
    no I/O, clock, database or mutation.
    A cell that never reaches FIRE keeps ``None`` for its age and year.

    A higher return cannot delay FIRE while the net-worth path stays non-negative (a negative
    opening balance can be pushed further down); a higher expense level never accelerates it.
    """
    deltas = _sensitivity_axis(return_deltas_bp, "return_deltas_bp", MAX_SENSITIVITY_RETURN_DELTAS)
    factors = _sensitivity_axis(
        expense_factors_bp, "expense_factors_bp", MAX_SENSITIVITY_EXPENSE_FACTORS
    )
    if len(deltas) * len(factors) > MAX_SENSITIVITY_CELLS:
        raise SensitivityError("expense_factors_bp", "too_many_cells")
    if 0 not in deltas or 10_000 not in factors:
        raise SensitivityError("return_deltas_bp", "missing_base")

    base_return = inputs.real_return_bp
    living_baseline = inputs.start_expenses.amount_minor - sum(
        loan.annual_payment.amount_minor
        for loan in inputs.loans
        if loan.included and not loan.scheduled_payments
    )
    currency = inputs.start_expenses.currency
    scaled_expenses: dict[int, int] = {}
    scaled_events: dict[int, tuple[ProjectionEvent, ...]] = {}
    scaled_loans: dict[int, tuple[ProjectionLoan, ...]] = {}
    for factor in factors:
        if not 0 <= factor <= 100_000:
            raise SensitivityError("expense_factors_bp", "expense_factor_out_of_range")
        events: list[ProjectionEvent] = []
        for event in inputs.events:
            if event.kind == EventKind.EXPENSE_CHANGE:
                amount = round_ratio(event.amount.amount_minor * factor, 10_000)
                if abs(amount) > MAX_AMOUNT_MINOR:
                    raise SensitivityError("expense_factors_bp", "expense_too_large")
                events.append(replace(event, amount=Money(amount, event.amount.currency)))
            else:
                events.append(event)
        scaled_events[factor] = tuple(events)
        loans: list[ProjectionLoan] = []
        included_total = 0
        for loan in inputs.loans:
            if loan.scheduled_payments:
                payments = tuple(
                    (year, Money(amount, currency))
                    for year, payment in loan.scheduled_payments
                    if (amount := round_ratio(payment.amount_minor * factor, 10_000)) > 0
                )
                if any(payment.amount_minor > MAX_AMOUNT_MINOR for _, payment in payments):
                    raise SensitivityError("expense_factors_bp", "expense_too_large")
                if payments:
                    loans.append(
                        replace(loan, annual_payment=payments[0][1], scheduled_payments=payments)
                    )
                continue
            annual = round_ratio(loan.annual_payment.amount_minor * factor, 10_000)
            if annual > MAX_AMOUNT_MINOR:
                raise SensitivityError("expense_factors_bp", "expense_too_large")
            if annual <= 0:
                # A zero factor (or an extremely small one) leaves no payment to add or report;
                # the projection's own validation requires a positive loan payment.
                continue
            if loan.included:
                included_total += annual
            loans.append(
                replace(
                    loan,
                    annual_payment=Money(annual, loan.annual_payment.currency),
                )
            )
        # Recombine rounded components so a zero living baseline stays zero even when
        # individual fixed loan amounts round differently from their sum.
        expenses = round_ratio(living_baseline * factor, 10_000) + included_total
        if max(expenses, included_total) > MAX_AMOUNT_MINOR:
            raise SensitivityError("expense_factors_bp", "expense_too_large")
        scaled_expenses[factor] = expenses
        scaled_loans[factor] = tuple(loans)
    for delta in deltas:
        if not RATE_HARD_MIN_BP <= base_return + delta <= RATE_HARD_MAX_BP:
            raise SensitivityError("return_deltas_bp", "return_out_of_range")

    # Validate and project the saved plan before any scaled cell. An invalid plan keeps its own
    # projection error instead of being reported as a scaled grid failure; the base cell reuses
    # this exact projection.
    base_projection = project(inputs)

    rows: list[SensitivityRow] = []
    base_cell: SensitivityCell | None = None
    ages: list[int] = []
    for factor in factors:
        cells: list[SensitivityCell] = []
        for delta in deltas:
            effective_return = base_return + delta
            is_base = delta == 0 and factor == 10_000
            if is_base:
                projection = base_projection
            else:
                try:
                    projection = project(
                        replace(
                            inputs,
                            real_return_bp=effective_return,
                            start_expenses=Money(scaled_expenses[factor], currency),
                            events=scaled_events[factor],
                            loans=scaled_loans[factor],
                        )
                    )
                except FireProjectionError as exc:
                    if exc.code == "expenses_negative":
                        raise SensitivityError(
                            "expense_factors_bp", "expenses_negative", year=exc.year
                        ) from None
                    raise
            cell = SensitivityCell(
                return_delta_bp=delta,
                expense_factor_bp=factor,
                effective_return_bp=effective_return,
                fire_age=projection.fire_age,
                fire_year=projection.fire_year,
                is_base=is_base,
            )
            cells.append(cell)
            if is_base:
                base_cell = cell
            if cell.fire_age is not None:
                ages.append(cell.fire_age)
        rows.append(SensitivityRow(expense_factor_bp=factor, cells=tuple(cells)))

    assert base_cell is not None  # the axes were checked to contain the base cell
    return SensitivityGrid(
        return_deltas_bp=deltas,
        expense_factors_bp=factors,
        rows=tuple(rows),
        base_cell=base_cell,
        min_fire_age=min(ages) if ages else None,
        max_fire_age=max(ages) if ages else None,
    )
