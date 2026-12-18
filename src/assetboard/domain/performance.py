"""Performance series and XIRR (F6.7). Pure: no I/O, no database and no clock.

``portfolio_series`` values the dated transaction history at chosen points. Prices and FX use
the latest observation at or before each point (carry-forward). On each point an instrument with
no price or FX is left out of both value and net invested, matching ``value_portfolio``; the
point is marked incomplete. Undated legacy lots are not part of the series.

XIRR uses daily-netted cash flows in an 80-digit Decimal context, actual/365 day count,
Newton iteration with a safeguarded bracket fallback, and root isolation for flows with
multiple sign changes. Rates are bounded, finite and above -1; a unique verified root is
returned and ambiguous or tangent roots are undefined. Callers showing periods shorter than a
year convert the annualised rate to a period return with ``period_return``.
"""

from __future__ import annotations

import calendar
from bisect import bisect_left, bisect_right
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, DecimalException, localcontext
from enum import StrEnum
from uuid import UUID

from assetboard.domain.holdings import (
    HoldingTransaction,
    InvestmentTransactionType,
    dividend_amounts,
    quantize_quantity,
    split_factor,
    transaction_total,
)
from assetboard.domain.money import Money
from assetboard.domain.portfolio import PortfolioAllocation, split_by_weights

_DECIMAL_PRECISION = 80
_DAYS_PER_YEAR = Decimal(365)
_XIRR_MAX_ITERATIONS = 200
_XIRR_FUNCTION_TOLERANCE = Decimal("1e-7")
_XIRR_MIN_RATE = Decimal("-0.999999")
_XIRR_MAX_RATE = Decimal("1000000")
_XIRR_X_TOLERANCE = Decimal("1e-40")
_XIRR_ZERO_RELATIVE_TOLERANCE = Decimal("1e-40")
_XIRR_ISOLATION_TERM_LIMIT = 30_000


class _XirrUnresolved(Exception):
    """Root isolation could not prove a single simple root inside the bounded domain."""


class Step(StrEnum):
    DAY = "day"
    WEEK = "week"
    MONTH = "month"


class XirrFailure(StrEnum):
    NO_CASHFLOWS = "no_cashflows"
    NO_SIGN_CHANGE = "no_sign_change"
    NO_SOLUTION = "no_solution"
    INCOMPLETE = "incomplete"


@dataclass(frozen=True, slots=True)
class PriceObservation:
    date: date
    price: Decimal


@dataclass(frozen=True, slots=True)
class RateObservation:
    date: date
    rate: Decimal


@dataclass(frozen=True, slots=True)
class SeriesPoint:
    date: date
    value: Money
    net_invested: Money
    incomplete: bool = False


@dataclass(frozen=True, slots=True)
class CashFlow:
    date: date
    amount: Money


@dataclass(frozen=True, slots=True)
class XirrResult:
    rate: Decimal | None
    reason: XirrFailure | None = None

    @property
    def defined(self) -> bool:
        return self.rate is not None


@dataclass(frozen=True, slots=True)
class Observations:
    dates: tuple[date, ...]
    values: tuple[Decimal, ...]

    def latest(self, on: date) -> Decimal | None:
        index = bisect_right(self.dates, on) - 1
        return self.values[index] if index >= 0 else None

    def latest_with_date(self, on: date) -> tuple[date, Decimal] | None:
        index = bisect_right(self.dates, on) - 1
        if index < 0:
            return None
        return self.dates[index], self.values[index]

    def earliest_with_date(self, on: date) -> tuple[date, Decimal] | None:
        """The first observation on or after ``on``; used to backfill a leading gap."""
        index = bisect_left(self.dates, on)
        if index >= len(self.dates):
            return None
        return self.dates[index], self.values[index]


def _observations(
    values: Iterable[PriceObservation | RateObservation],
) -> Observations:
    rows = sorted(
        (
            (row.date, row.price if isinstance(row, PriceObservation) else row.rate)
            for row in values
        ),
        key=lambda row: row[0],
    )
    return Observations(dates=tuple(row[0] for row in rows), values=tuple(row[1] for row in rows))


def step_dates(start: date, end: date, step: Step) -> list[date]:
    if start > end:
        return []
    dates = [start]
    index = 1
    while True:
        if step is Step.DAY:
            candidate = start + timedelta(days=index)
        elif step is Step.WEEK:
            candidate = start + timedelta(days=7 * index)
        else:
            candidate = add_months(start, index)
        if candidate >= end:
            if dates[-1] != end:
                dates.append(end)
            return dates
        dates.append(candidate)
        index += 1


def add_months(day: date, months: int) -> date:
    month_index = day.year * 12 + day.month - 1 + months
    year, month = divmod(month_index, 12)
    month += 1
    day_number = min(day.day, calendar.monthrange(year, month)[1])
    return date(year, month, day_number)


def years_before(day: date, years: int) -> date:
    """The same calendar day ``years`` earlier; 29 February falls on 28 February."""
    try:
        return day.replace(year=day.year - years)
    except ValueError:
        return date(day.year - years, 2, 28)


def _split_signed(amount_minor: int, allocations: Sequence[PortfolioAllocation]) -> dict[UUID, int]:
    if amount_minor == 0:
        return {}
    if amount_minor > 0:
        return split_by_weights(amount_minor, allocations)
    return {key: -value for key, value in split_by_weights(-amount_minor, allocations).items()}


def _class_amount(
    amount_minor: int,
    allocations: Sequence[PortfolioAllocation],
    asset_class_id: UUID | None,
) -> int:
    if asset_class_id is None:
        return amount_minor
    if not allocations:
        return 0
    return _split_signed(amount_minor, allocations).get(asset_class_id, 0)


def _value_minor(quantity: Decimal, price: Decimal, rate: Decimal, currency: str) -> int:
    with localcontext() as context:
        context.prec = max(context.prec, _DECIMAL_PRECISION)
        exact = quantity * price * rate
    return Money.from_decimal(exact, currency).amount_minor


def dated_quantity_after(quantity: Decimal | None, row: HoldingTransaction) -> Decimal | None:
    """Apply one dated transaction. A sale requiring undated units invalidates later balances.

    Even a subsequent purchase cannot reveal how many units were held before the sale.
    """
    if quantity is None:
        return None
    kind = InvestmentTransactionType(row.type)
    if kind is InvestmentTransactionType.BUY:
        return quantity + row.quantity
    if kind is InvestmentTransactionType.SELL:
        return quantity - row.quantity if quantity >= row.quantity else None
    if kind is InvestmentTransactionType.SPLIT:
        with localcontext() as context:
            context.prec = max(context.prec, _DECIMAL_PRECISION)
            return quantize_quantity(quantity * (row.quantity / row.unit_price))
    return quantity


def portfolio_series(
    transactions: Sequence[HoldingTransaction],
    prices: Mapping[UUID, Sequence[PriceObservation]],
    fx: Mapping[str, Sequence[RateObservation]],
    start: date,
    end: date,
    step: Step | str,
    *,
    dates: Sequence[date] | None = None,
    base_currency: str,
    allocations: Mapping[UUID, Sequence[PortfolioAllocation]] | None = None,
    asset_class_id: UUID | None = None,
    backfill_leading: bool = False,
) -> tuple[SeriesPoint, ...]:
    """Value the dated transaction history at the step dates in ``[start, end]``.

    Transactions before ``start`` still establish the opening quantity and net invested.
    ``asset_class_id`` selects a look-through class; values and transaction totals are split
    with the same largest-remainder rule as the portfolio page. A point is incomplete when a
    held instrument lacks a price, FX rate or reconstructable quantity. Both lines omit it.
    ``backfill_leading`` values a leading gap (no observation on or before the point) from the
    earliest later observation. Carry-forward stays the primary rule; genuinely missing data
    stays incomplete. ``dates`` overrides the step dates for callers that need exact period
    ends; dates outside ``[start, end]`` are ignored.
    """
    if start > end:
        raise ValueError("start must not be after end")
    if not base_currency:
        raise ValueError("base currency is required")
    wanted_step = Step(step)
    price_series = {instrument_id: _observations(rows) for instrument_id, rows in prices.items()}
    fx_series = {currency: _observations(rows) for currency, rows in fx.items()}
    allocation_map = {key: tuple(value) for key, value in (allocations or {}).items()}

    dated = sorted(
        (row for row in transactions if row.date is not None and row.date <= end),
        key=lambda row: (row.date, row.created_at, str(row.id)),
    )
    by_instrument: dict[UUID, list[HoldingTransaction]] = {}
    for row in dated:
        by_instrument.setdefault(row.instrument_id, []).append(row)
    splits_by_instrument: dict[UUID, list[HoldingTransaction]] = {}
    for row in dated:
        if InvestmentTransactionType(row.type) is InvestmentTransactionType.SPLIT:
            splits_by_instrument.setdefault(row.instrument_id, []).append(row)
    quantities: dict[UUID, Decimal | None] = {}
    net_invested: dict[UUID, int] = {}
    class_invested: dict[UUID, int] = {}
    pointer = 0

    points: list[SeriesPoint] = []
    point_dates = (
        tuple(day for day in sorted(set(dates)) if start <= day <= end)
        if dates is not None
        else step_dates(start, end, wanted_step)
    )
    for point in point_dates:
        while pointer < len(dated):
            row = dated[pointer]
            row_date = row.date
            assert row_date is not None
            if row_date > point:
                break
            pointer += 1
            kind = InvestmentTransactionType(row.type)
            quantities[row.instrument_id] = dated_quantity_after(
                quantities.get(row.instrument_id, Decimal(0)), row
            )
            if kind is InvestmentTransactionType.DIVIDEND:
                signed_total = -dividend_amounts(row, base_currency).net.amount_minor
            elif kind in (InvestmentTransactionType.BUY, InvestmentTransactionType.SELL):
                total = transaction_total(row, base_currency).amount_minor
                signed_total = total if kind is InvestmentTransactionType.BUY else -total
            else:
                continue
            net_invested[row.instrument_id] = net_invested.get(row.instrument_id, 0) + signed_total
            if asset_class_id is not None:
                class_invested[row.instrument_id] = class_invested.get(
                    row.instrument_id, 0
                ) + _class_amount(
                    signed_total,
                    allocation_map.get(row.instrument_id, ()),
                    asset_class_id,
                )

        value_total = 0
        invested_total = 0
        incomplete = False
        for instrument_id, rows in by_instrument.items():
            quantity = quantities.get(instrument_id, Decimal(0))
            invested = (
                class_invested.get(instrument_id, 0)
                if asset_class_id is not None
                else net_invested.get(instrument_id, 0)
            )
            parts = allocation_map.get(instrument_id, ())
            weight_bp = (
                10_000
                if asset_class_id is None
                else next(
                    (part.weight_bp for part in parts if part.asset_class_id == asset_class_id),
                    0,
                )
            )
            if weight_bp == 0:
                continue
            if quantity is None:
                incomplete = True
                continue
            if quantity == 0 and invested == 0:
                continue
            price = price_series.get(instrument_id)
            currency = rows[0].quote_currency
            rate: Decimal | None
            if currency == base_currency:
                rate = Decimal(1)
            else:
                rate_series = fx_series.get(currency)
                rate_observation = (
                    rate_series.latest_with_date(point) if rate_series is not None else None
                )
                if rate_observation is None and backfill_leading and rate_series is not None:
                    rate_observation = rate_series.earliest_with_date(point)
                rate = rate_observation[1] if rate_observation is not None else None
            observation = price.latest_with_date(point) if price is not None else None
            if observation is None and backfill_leading and price is not None:
                observation = price.earliest_with_date(point)
            price_value: Decimal | None = None
            if observation is not None:
                splits = splits_by_instrument.get(instrument_id, ())
                if observation[0] > point:
                    # A backfilled observation is dated after the point. The split factor is
                    # old/new for (from, to]; walking backwards needs its inverse, so a
                    # post-split price is turned back into a pre-split price.
                    with localcontext() as context:
                        context.prec = max(context.prec, _DECIMAL_PRECISION)
                        price_value = observation[1] / split_factor(splits, point, observation[0])
                else:
                    price_value = observation[1] * split_factor(splits, observation[0], point)
            if quantity > 0 and (price_value is None or rate is None):
                incomplete = True
                continue
            if quantity != 0:
                assert price_value is not None and rate is not None
                value_total += _class_amount(
                    _value_minor(quantity, price_value, rate, base_currency),
                    parts,
                    asset_class_id,
                )
            invested_total += invested

        points.append(
            SeriesPoint(
                date=point,
                value=Money(value_total, base_currency),
                net_invested=Money(invested_total, base_currency),
                incomplete=incomplete,
            )
        )
    return tuple(points)


def portfolio_value_at(
    transactions: Sequence[HoldingTransaction],
    prices: Mapping[UUID, Sequence[PriceObservation]],
    fx: Mapping[str, Sequence[RateObservation]],
    on: date,
    *,
    base_currency: str,
    allocations: Mapping[UUID, Sequence[PortfolioAllocation]] | None = None,
    asset_class_id: UUID | None = None,
) -> SeriesPoint:
    """The series point at one date, using the same valuation rules as ``portfolio_series``."""
    return portfolio_series(
        transactions,
        prices,
        fx,
        on,
        on,
        Step.DAY,
        base_currency=base_currency,
        allocations=allocations,
        asset_class_id=asset_class_id,
    )[0]


def cashflows_for_period(
    transactions: Sequence[HoldingTransaction],
    start: date,
    end: date,
    *,
    start_value: Money,
    end_value: Money,
    base_currency: str,
    allocations: Mapping[UUID, Sequence[PortfolioAllocation]] | None = None,
    asset_class_id: UUID | None = None,
) -> tuple[CashFlow, ...]:
    """XIRR cashflows: opening value, external trades after the start, closing value.

    The opening value is measured after the start date's trades, so those trades are not
    counted twice. The opening/ending Money and every flow must use ``base_currency``.
    """
    if start > end:
        raise ValueError("start must not be after end")
    if start_value.currency != base_currency or end_value.currency != base_currency:
        raise ValueError("cashflows must use the base currency")
    allocation_map = {key: tuple(value) for key, value in (allocations or {}).items()}
    flows: list[CashFlow] = []
    if start_value.amount_minor:
        flows.append(CashFlow(start, Money(-start_value.amount_minor, base_currency)))
    for row in transactions:
        if row.date is None or not (start < row.date <= end):
            continue
        kind = InvestmentTransactionType(row.type)
        if kind is InvestmentTransactionType.SPLIT:
            continue
        if kind is InvestmentTransactionType.DIVIDEND:
            amount = _class_amount(
                dividend_amounts(row, base_currency).net.amount_minor,
                allocation_map.get(row.instrument_id, ()),
                asset_class_id,
            )
            if amount != 0:
                flows.append(CashFlow(row.date, Money(amount, base_currency)))
            continue
        if kind not in (InvestmentTransactionType.BUY, InvestmentTransactionType.SELL):
            continue
        total = transaction_total(row, base_currency)
        amount = _class_amount(
            total.amount_minor,
            allocation_map.get(row.instrument_id, ()),
            asset_class_id,
        )
        if amount == 0:
            continue
        flows.append(
            CashFlow(
                row.date,
                Money(-amount if kind is InvestmentTransactionType.BUY else amount, base_currency),
            )
        )
    if end_value.amount_minor:
        flows.append(CashFlow(end, end_value))
    return tuple(flows)


@dataclass(frozen=True, slots=True)
class _ExpRoot:
    x: Decimal
    multiple: bool = False


@dataclass(slots=True)
class _IsolationBudget:
    remaining: int

    def consume(self, terms: int) -> None:
        self.remaining -= terms
        if self.remaining < 0:
            raise _XirrUnresolved


def _normalise_coefficients(coeffs: Sequence[Decimal]) -> tuple[Decimal, ...]:
    peak = max(abs(coeff) for coeff in coeffs)
    if peak == 0:
        raise _XirrUnresolved
    return tuple(coeff / peak for coeff in coeffs)


def _sign_changes(coeffs: Sequence[Decimal]) -> int:
    changes = 0
    previous = coeffs[0] > 0
    for coeff in coeffs[1:]:
        current = coeff > 0
        if current != previous:
            changes += 1
            previous = current
    return changes


def _exp_evaluate(
    coeffs: Sequence[Decimal],
    days: Sequence[int],
    x: Decimal,
    budget: _IsolationBudget | None = None,
) -> tuple[Decimal, Decimal, Decimal]:
    """Evaluate sum(c_i * e^(d_i x)), its derivative and sum(abs(terms)) in one pass."""
    if budget is not None:
        budget.consume(len(coeffs))
    z = x.exp()
    value = Decimal(0)
    slope = Decimal(0)
    scale = Decimal(0)
    for coeff, day in zip(coeffs, days, strict=True):
        term = coeff if day == 0 else coeff * (z**day)
        value += term
        slope += term * day
        scale += abs(term)
    return value, slope, scale


def _is_zero_value(value: Decimal, scale: Decimal) -> bool:
    return value == 0 or (scale > 0 and abs(value) <= scale * _XIRR_ZERO_RELATIVE_TOLERANCE)


def _solve_bracket(
    coeffs: Sequence[Decimal],
    days: Sequence[int],
    low: Decimal,
    high: Decimal,
    low_value: Decimal,
    high_value: Decimal,
    budget: _IsolationBudget | None,
) -> Decimal:
    """Deterministic Newton with a bracket fallback; never returns an unverified seed."""
    if low_value == 0:
        return low
    if high_value == 0:
        return high
    if (low_value > 0) == (high_value > 0):
        raise _XirrUnresolved
    x = Decimal(0) if low < 0 < high else (low + high) / 2
    for _ in range(_XIRR_MAX_ITERATIONS):
        value, slope, scale = _exp_evaluate(coeffs, days, x, budget)
        if _is_zero_value(value, scale):
            return x
        if (value > 0) == (low_value > 0):
            low, low_value = x, value
        else:
            high, high_value = x, value
        if high - low <= _XIRR_X_TOLERANCE:
            return (low + high) / 2
        candidate = x - value / slope if slope != 0 else None
        if candidate is None or not candidate.is_finite() or not (low < candidate < high):
            candidate = (low + high) / 2
        if abs(candidate - x) <= _XIRR_X_TOLERANCE:
            candidate_value, _, candidate_scale = _exp_evaluate(coeffs, days, candidate, budget)
            if _is_zero_value(candidate_value, candidate_scale):
                return candidate
            candidate = (low + high) / 2
        x = candidate
    raise _XirrUnresolved


def _simple_roots_in_interval(
    coeffs: Sequence[Decimal],
    days: Sequence[int],
    low: Decimal,
    high: Decimal,
    budget: _IsolationBudget | None,
) -> tuple[_ExpRoot, ...]:
    low_value, _, low_scale = _exp_evaluate(coeffs, days, low, budget)
    high_value, _, high_scale = _exp_evaluate(coeffs, days, high, budget)
    low_zero = _is_zero_value(low_value, low_scale)
    high_zero = _is_zero_value(high_value, high_scale)
    if low_zero and high_zero:
        raise _XirrUnresolved
    if low_zero:
        return (_ExpRoot(low),)
    if high_zero:
        return (_ExpRoot(high),)
    if (low_value > 0) == (high_value > 0):
        return ()
    root = _solve_bracket(coeffs, days, low, high, low_value, high_value, budget)
    return (_ExpRoot(root),)


def _isolate_exp_roots(
    coeffs: Sequence[Decimal],
    days: Sequence[int],
    low: Decimal,
    high: Decimal,
    budget: _IsolationBudget | None,
) -> tuple[_ExpRoot, ...]:
    """Isolate all roots of sum(c_i e^(d_i x)) in [low, high] by derivative recursion.

    Coefficients are ordered by strictly increasing integer day exponents starting at zero.
    Generalized Descartes bounds the roots by coefficient sign changes. Sign changes <= 1
    have at most one simple root, so recursion stops there; otherwise roots of the derivative
    partition the domain into monotonic intervals. Critical points where the function is
    within relative tolerance of zero are marked multiple/tangent instead of accepted.

    Charge each level for its coefficient work as well as each evaluation. The number of
    coefficients falls by one per level, so the fixed budget bounds recursion depth and
    total work even when the intervals contain no roots.
    """
    if budget is not None:
        budget.consume(len(coeffs))
    if len(coeffs) == 1:
        return ()
    normalised = _normalise_coefficients(coeffs)
    if len(normalised) == 2:
        first, second = normalised
        if (first > 0) == (second > 0):
            return ()
        ratio = -first / second
        if ratio <= 0:
            return ()
        root = ratio.ln() / Decimal(days[1])
        if low <= root <= high:
            return (_ExpRoot(root),)
        return ()
    changes = _sign_changes(normalised)
    if changes == 0:
        return ()
    if changes == 1:
        return _simple_roots_in_interval(normalised, days, low, high, budget)

    derivative_coeffs = tuple(
        normalised[index] * days[index] for index in range(1, len(normalised))
    )
    derivative_days = tuple(days[index] - days[1] for index in range(1, len(days)))
    critical = _isolate_exp_roots(derivative_coeffs, derivative_days, low, high, budget)

    points = [low]
    for root in critical:
        if root.x <= low or root.x >= high:
            continue
        if root.x - points[-1] <= _XIRR_X_TOLERANCE:
            continue
        points.append(root.x)
    points.append(high)
    evaluations = [_exp_evaluate(normalised, days, point, budget) for point in points]
    zeros = [_is_zero_value(value, scale) for value, _, scale in evaluations]
    roots: list[_ExpRoot] = []
    for index, is_zero in enumerate(zeros):
        if not is_zero:
            continue
        _, slope, scale = evaluations[index]
        multiple = index not in (0, len(points) - 1) or (
            slope == 0 or (scale > 0 and abs(slope) <= scale * _XIRR_ZERO_RELATIVE_TOLERANCE)
        )
        roots.append(_ExpRoot(points[index], multiple=multiple))
    for index in range(len(points) - 1):
        if zeros[index] or zeros[index + 1]:
            continue
        left_value = evaluations[index][0]
        right_value = evaluations[index + 1][0]
        if (left_value > 0) == (right_value > 0):
            continue
        root = _solve_bracket(
            normalised,
            days,
            points[index],
            points[index + 1],
            left_value,
            right_value,
            budget,
        )
        roots.append(_ExpRoot(root))
    roots.sort(key=lambda root: root.x)
    merged: list[_ExpRoot] = []
    for root in roots:
        if merged and root.x - merged[-1].x <= _XIRR_X_TOLERANCE:
            merged[-1] = _ExpRoot(root.x, merged[-1].multiple or root.multiple)
        else:
            merged.append(root)
    return tuple(merged)


def xirr(cashflows: Sequence[CashFlow], *, day_count: int = 365) -> XirrResult:
    """Annualised internal rate of return, or a clear reason when it is undefined."""
    if day_count <= 0:
        raise ValueError("day_count must be positive")
    if not cashflows:
        return XirrResult(None, XirrFailure.NO_CASHFLOWS)
    currency = cashflows[0].amount.currency
    if any(flow.amount.currency != currency for flow in cashflows):
        raise ValueError("cashflows must use one currency")
    net_by_date: dict[date, int] = {}
    for flow in cashflows:
        net_by_date[flow.date] = net_by_date.get(flow.date, 0) + flow.amount.amount_minor
    rows = sorted((flow_date, total) for flow_date, total in net_by_date.items() if total != 0)
    if not rows:
        return XirrResult(None, XirrFailure.NO_CASHFLOWS)
    if not any(total < 0 for _, total in rows) or not any(total > 0 for _, total in rows):
        return XirrResult(None, XirrFailure.NO_SIGN_CHANGE)
    if len(rows) == 1:
        return XirrResult(None, XirrFailure.NO_SOLUTION)
    first = rows[0][0]
    days = tuple((flow_date - first).days for flow_date, _ in rows)
    coefficients = tuple(Decimal(total) for _, total in rows)
    sign_changes = _sign_changes(coefficients)
    total_sum = sum(total for _, total in rows)
    if total_sum == 0 and sign_changes == 1:
        return XirrResult(Decimal(0))
    try:
        with localcontext() as context:
            context.prec = max(context.prec, _DECIMAL_PRECISION)
            x_low = -((Decimal(1) + _XIRR_MAX_RATE).ln()) / Decimal(day_count)
            x_high = -((Decimal(1) + _XIRR_MIN_RATE).ln()) / Decimal(day_count)
            budget = _IsolationBudget(_XIRR_ISOLATION_TERM_LIMIT) if sign_changes > 1 else None
            roots = _isolate_exp_roots(coefficients, days, x_low, x_high, budget)
            if len(roots) != 1:
                return XirrResult(None, XirrFailure.NO_SOLUTION)
            root = roots[0]
            if root.multiple:
                return XirrResult(None, XirrFailure.NO_SOLUTION)
            if total_sum == 0:
                if abs(root.x) > _XIRR_ZERO_RELATIVE_TOLERANCE:
                    return XirrResult(None, XirrFailure.NO_SOLUTION)
                value, slope, scale = _exp_evaluate(coefficients, days, Decimal(0))
                if (
                    not _is_zero_value(value, scale)
                    or slope == 0
                    or abs(slope) <= scale * _XIRR_ZERO_RELATIVE_TOLERANCE
                ):
                    return XirrResult(None, XirrFailure.NO_SOLUTION)
                return XirrResult(Decimal(0))
            value, slope, scale = _exp_evaluate(coefficients, days, root.x)
            if (
                abs(value) > _XIRR_FUNCTION_TOLERANCE
                or slope == 0
                or abs(slope) <= scale * _XIRR_ZERO_RELATIVE_TOLERANCE
            ):
                return XirrResult(None, XirrFailure.NO_SOLUTION)
            rate = (-Decimal(day_count) * root.x).exp() - Decimal(1)
            if (
                not rate.is_finite()
                or rate <= Decimal(-1)
                or not (_XIRR_MIN_RATE <= rate <= _XIRR_MAX_RATE)
            ):
                return XirrResult(None, XirrFailure.NO_SOLUTION)
            return XirrResult(rate)
    except (DecimalException, _XirrUnresolved):
        return XirrResult(None, XirrFailure.NO_SOLUTION)


def period_return(annualized_rate: Decimal, days: int) -> Decimal:
    """Convert an annualised rate to the return over ``days`` (actual/365)."""
    if days < 0:
        raise ValueError("days must not be negative")
    with localcontext() as context:
        context.prec = max(context.prec, _DECIMAL_PRECISION)
        return (Decimal(1) + annualized_rate) ** (Decimal(days) / _DAYS_PER_YEAR) - 1
