"""The Reports page's view model (F10.1–F10.5): formatted rows, chart JSON and notes.

Amounts, rates and labels are formatted here by the server's locale helpers; the browser only
draws the integers it receives. Chart colours are CSS token names (read by
``static/js/charts.js``) or a category's ``#rrggbb`` colour, so both themes keep their contrast.
The data block is the same JSON shape every chart uses (``<script type="application/json">``
read by the static module); each table carries the same figures for assistive technology and
for visitors without JavaScript.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from typing import Any
from urllib.parse import urlencode
from uuid import UUID

from fastapi import Request

from assetboard.domain.money import Money
from assetboard.domain.months import YearMonth
from assetboard.domain.reports import (
    REPORT_ROLLING_MONTHS,
    CategorySeries,
    CategorySpend,
    PeriodKey,
    PeriodTotals,
    ReportStep,
    ReportTotals,
    SavingsRate,
    rolling_savings_rates,
    savings_rate,
)
from assetboard.domain.shading import large_gates, maxima, shade
from assetboard.i18n import gettext, ngettext
from assetboard.i18n.dates import format_month, short_month_names
from assetboard.i18n.numbers import format_money, format_rate_tenths
from assetboard.services.networth_history import NetWorthHistoryData
from assetboard.services.performance import PerformancePage
from assetboard.services.reports import CategoryOption, FilterError, ReportFilters, ReportsData
from assetboard.web.chart_axis import money_axis, rate_axis
from assetboard.web.charts import build_performance_chart
from assetboard.web.networth_history import build_trend_view
from assetboard.web.rendering import scoped_url


def _(message: str) -> str:
    """Marks a message for extraction; it is translated when rendered."""
    return message


FILTER_ERRORS: dict[FilterError, str] = {
    FilterError.INVALID_YEAR: _("Enter a year between 1900 and 2199."),
    FilterError.FROM_AFTER_TO: _("The first year must be the same as or before the last year."),
    FilterError.TOO_MANY_YEARS: _("Choose at most 30 years."),
}
CHART_TITLE = _("Income vs expenses")
SO_FAR = _("so far")
TOTAL = _("Total")
TABLE_CAPTION = _("Income, expenses and savings by period")
RANGE_END_NOTE = _("The range ends with the current month.")
BASE_CURRENCY_NOTE = _("Net worth and portfolio are shown in the workspace base currency only.")
EARNED = _("Earned")
SPENT = _("Spent")
SAVED = _("Saved")
NET = _("Net")
SAVINGS_RATE = _("Savings rate")
ROLLING_RATE = _("12-month rolling rate")
NOT_AVAILABLE = _("Not available: nothing earned")
NOT_ENOUGH_HISTORY = _("Not available: fewer than 12 months of data.")
CATEGORY_CHART_TITLE = _("Expenses by category over time")
CATEGORY_TABLE_CAPTION = _("Spending by category and period")
CATEGORY_EMPTY = _("No expenses in this range.")
CATEGORY_EMPTY_SAVINGS = _("No expenses or savings in this range.")
CATEGORY_EMPTY_SELECTED = _("No spending for the selected categories.")
CATEGORY_FILTER_ACTIVE = _("Showing the selected categories only.")
CATEGORY_TOP_NOTE = _(
    "The 8 largest categories are shown; the rest are combined as Other (combined)."
)
INCLUDE_SAVINGS = _("Include saved / invested")
INCLUDE_SAVINGS_HELP = _("Saved and invested amounts get their own category series.")
OTHER = _("Other (combined)")
ARCHIVED = _("archived")
CATEGORY_TRENDS_NOT_ENOUGH = _("Not available: fewer than %(num)d months of data.")
YEAR_OVER_YEAR_NO_INCOME = _("Not available: no income in the previous year.")
YEAR_OVER_YEAR_NO_EXPENSES = _("Not available: no expenses in the previous year.")
YEAR_OVER_YEAR_NO_SAVINGS = _("Not available: no savings in the previous year.")
YEAR_OVER_YEAR_NO_DATA = _("No data for %(year)s.")
YEAR_OVER_YEAR_IN_PROGRESS = _("The current year is still in progress; no projection is added.")
NOT_AVAILABLE_SCORE = _("Not available: no planned amount.")
CATEGORY_SUMMARY_ALL = _("All categories")
CATEGORY_SUMMARY_ONE = _("1 category selected")
CATEGORY_SUMMARY_MANY = _("%(num)d categories selected")
NET_WORTH_TITLE = _("Net worth over time")
NET_WORTH_DESCRIPTION = _(
    "Assets, liabilities and net worth at the end of each period, from your saved values."
)
NET_WORTH_CAPTION = _("Net worth by period")
PORTFOLIO_TITLE = _("Portfolio value over time")
PORTFOLIO_DESCRIPTION = _("Portfolio value and invested capital at the end of each period.")
PORTFOLIO_CAPTION = _("Portfolio value by period")
PERIOD = _("Period")


@dataclass(frozen=True, slots=True)
class ReportRow:
    label: str
    href: str | None
    so_far: bool
    earned: str
    spent: str
    saved: str
    net: str
    net_minor: int


@dataclass(frozen=True, slots=True)
class ReportTotal:
    label: str
    earned: str
    spent: str
    saved: str
    net: str
    net_minor: int


@dataclass(frozen=True, slots=True)
class RateRow:
    """One period's savings rate and (for monthly steps) its rolling 12-month rate.

    ``rate``/``rolling`` are ``None`` when the figure is undefined; ``rolling_note`` says why
    for screen readers ("nothing earned" or "fewer than 12 months of data").
    """

    label: str
    href: str | None
    so_far: bool
    rate: str | None
    rate_tenths: int | None
    rolling: str | None
    rolling_note: str | None


@dataclass(frozen=True, slots=True)
class RateTotal:
    label: str
    rate: str | None
    rate_tenths: int | None


@dataclass(frozen=True, slots=True)
class CategoryColumn:
    """One period column of the category table."""

    label: str
    href: str | None
    so_far: bool


@dataclass(frozen=True, slots=True)
class CategoryRow:
    """One category row: formatted cells, a row total and its swatch colour."""

    label: str
    color: str | None
    cells: tuple[str, ...]
    total: str


@dataclass(frozen=True, slots=True)
class CategoryTable:
    columns: tuple[CategoryColumn, ...]
    rows: tuple[CategoryRow, ...]
    totals: tuple[str, ...]
    total: str


@dataclass(frozen=True, slots=True)
class CategoryOptionView:
    id: UUID
    name: str
    selected: bool
    archived: bool = False


@dataclass(frozen=True, slots=True)
class YearGridCell:
    """One year-grid cell: its formatted amount and a heat class (empty for zero)."""

    text: str
    heat_class: str


@dataclass(frozen=True, slots=True)
class YearGridRow:
    label: str
    color: str | None
    cells: tuple[YearGridCell, ...]
    total: str


@dataclass(frozen=True, slots=True)
class YearOverviewColumn:
    label: str
    href: str


@dataclass(frozen=True, slots=True)
class YearOverview:
    columns: tuple[YearOverviewColumn, ...]
    rows: tuple[YearGridRow, ...]
    totals: tuple[str, ...]
    total: str
    empty: bool
    so_far_month: int | None = None


@dataclass(frozen=True, slots=True)
class TrendCell:
    """One rolling-average cell; ``None`` means the window is not full yet."""

    text: str | None
    note: str | None


@dataclass(frozen=True, slots=True)
class TrendRow:
    label: str
    color: str | None
    cells: tuple[TrendCell, ...]


@dataclass(frozen=True, slots=True)
class CategoryTrendsView:
    columns: tuple[CategoryColumn, ...]
    rows: tuple[TrendRow, ...]
    months: int
    year_step: bool
    empty: bool
    has_values: bool


@dataclass(frozen=True, slots=True)
class YearOverYearRowView:
    year: int
    href: str
    earned: str
    spent: str
    saved: str
    earned_change: str | None
    earned_change_minor: int
    earned_percent: str | None
    earned_percent_note: str | None
    spent_change: str | None
    spent_change_minor: int
    spent_percent: str | None
    spent_percent_note: str | None
    saved_change: str | None
    saved_change_minor: int
    saved_percent: str | None
    saved_percent_note: str | None
    has_previous: bool
    no_previous_note: str | None


@dataclass(frozen=True, slots=True)
class YearOverYearView:
    rows: tuple[YearOverYearRowView, ...]
    earned: str
    spent: str
    saved: str
    in_progress_note: str | None
    empty: bool


@dataclass(frozen=True, slots=True)
class AccuracyRowView:
    label: str
    color: str | None
    months_planned: int
    months_over: int
    percent: str


@dataclass(frozen=True, slots=True)
class PlanAccuracyView:
    rows: tuple[AccuracyRowView, ...]
    months_planned: int
    months_over: int
    percent: str
    score: str | None
    score_tenths: int | None
    score_note: str | None
    empty: bool


@dataclass(frozen=True, slots=True)
class ReportSeriesRow:
    label: str
    href: str | None
    cells: tuple[str, ...]
    notes: tuple[str, ...] = ()
    so_far: bool = False
    # One tone per cell: "positive" or "negative" for a gain/loss cell, empty otherwise.
    tones: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ReportSeriesView:
    title: str
    description: str
    caption: str
    chart_type: str
    columns: tuple[str, ...]
    rows: tuple[ReportSeriesRow, ...]
    chart: dict[str, Any] | None
    notes: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ReportsView:
    data: ReportsData
    errors: dict[str, str]
    rows: tuple[ReportRow, ...]
    total: ReportTotal
    chart: dict[str, Any] | None
    rate_rows: tuple[RateRow, ...]
    rate_total: RateTotal
    rate_chart: dict[str, Any] | None
    show_rolling: bool
    category_chart: dict[str, Any] | None
    category_table: CategoryTable
    category_options: tuple[CategoryOptionView, ...]
    category_notes: tuple[str, ...]
    category_empty: str
    year_overview: YearOverview
    category_trends: CategoryTrendsView
    trend_chart: dict[str, Any] | None
    year_over_year: YearOverYearView
    plan_accuracy: PlanAccuracyView
    category_summary: str
    category_many_label: str
    notes: tuple[str, ...]
    range_years: str
    net_worth: ReportSeriesView | None
    portfolio: ReportSeriesView | None

    @property
    def valid(self) -> bool:
        return not self.errors

    @property
    def has_data(self) -> bool:
        return self.data.has_data

    @property
    def active_filter_count(self) -> int:
        return self.data.active_filter_count

    @property
    def show_currency_selector(self) -> bool:
        return self.data.show_currency_selector

    @property
    def include_savings(self) -> bool:
        return self.data.filters.savings

    @property
    def category_has_data(self) -> bool:
        # A selected category without spending still has a zero table row; the chart itself is
        # empty (no bars), as for any range with nothing to draw.
        return bool(self.category_table.rows)

    @property
    def category_filter_active(self) -> bool:
        return self.data.category_filter_active


def _period_label(period: PeriodKey, step: ReportStep, locale: str) -> str:
    if step is ReportStep.MONTH:
        assert isinstance(period, YearMonth)
        return format_month(period, locale)
    return str(period)


def _is_so_far(period: PeriodKey, step: ReportStep, today: date) -> bool:
    if step is ReportStep.MONTH:
        return period == YearMonth.from_date(today)
    return period == today.year


def _report_year_url(request: Request, filters: ReportFilters, year: int) -> str:
    """A Reports URL focused on one year overview, preserving every other filter."""
    params: list[tuple[str, str]] = [
        ("from", str(filters.start_year)),
        ("to", str(filters.end_year)),
        ("step", filters.step.value),
        ("currency", filters.currency),
        ("trend", str(filters.trend_months)),
        ("year", str(year)),
    ]
    if filters.savings:
        params.append(("savings", "1"))
    params.extend(("category", str(category_id)) for category_id in filters.category_ids)
    return f"{scoped_url(request, 'reports')}?{urlencode(params)}#year-overview"


def _period_href(
    request: Request, filters: ReportFilters, period: YearMonth | int, step: ReportStep
) -> str:
    """The month page for a monthly period, or the focused Year overview for a year."""
    if step is ReportStep.MONTH:
        month = period if isinstance(period, YearMonth) else YearMonth(period, 1)
        return scoped_url(request, "month", month=str(month))
    year = period.year if isinstance(period, YearMonth) else period
    return _report_year_url(request, filters, year)


def _format_totals(totals: ReportTotals, locale: str) -> tuple[str, str, str, str, int]:
    return (
        format_money(totals.earned, locale),
        format_money(totals.spent, locale),
        format_money(totals.saved, locale),
        format_money(totals.net, locale),
        totals.net.amount_minor,
    )


def _period_row(
    period: PeriodTotals,
    step: ReportStep,
    today: date,
    locale: str,
    request: Request,
    filters: ReportFilters,
) -> ReportRow:
    earned, spent, saved, net, net_minor = _format_totals(
        ReportTotals(period.earned, period.spent, period.saved, period.net), locale
    )
    href = _period_href(request, filters, period.period, step)
    return ReportRow(
        label=_period_label(period.period, step, locale),
        href=href,
        so_far=_is_so_far(period.period, step, today),
        earned=earned,
        spent=spent,
        saved=saved,
        net=net,
        net_minor=net_minor,
    )


def _signed_money(amount: Money, locale: str) -> str:
    text = format_money(amount, locale)
    return f"+{text}" if amount.amount_minor > 0 else text


def _signed_rate(tenths: int | None, locale: str) -> str | None:
    if tenths is None:
        return None
    text = format_rate_tenths(tenths, locale)
    return f"+{text}" if tenths > 0 else text


def _rate_text(rate: SavingsRate | None, locale: str) -> str | None:
    if rate is None or rate.tenths is None:
        return None
    return format_rate_tenths(rate.tenths, locale)


def _rolling_rates(data: ReportsData) -> tuple[SavingsRate | None, ...]:
    if data.filters.step is not ReportStep.MONTH or not data.series:
        return (None,) * len(data.series)
    return rolling_savings_rates(data.series)


def _rate_rows(
    data: ReportsData,
    rolling: tuple[SavingsRate | None, ...],
    *,
    show_rolling: bool,
    locale: str,
    request: Request,
) -> tuple[RateRow, ...]:
    rows: list[RateRow] = []
    for index, period in enumerate(data.series):
        rate = period.savings_rate
        rolling_rate = rolling[index] if show_rolling else None
        rolling_text: str | None = None
        rolling_note: str | None = None
        if show_rolling:
            rolling_text = _rate_text(rolling_rate, locale)
            if rolling_text is None:
                rolling_note = gettext(
                    NOT_ENOUGH_HISTORY if index < REPORT_ROLLING_MONTHS - 1 else NOT_AVAILABLE,
                    locale,
                )
        href = _period_href(request, data.filters, period.period, data.filters.step)
        rows.append(
            RateRow(
                label=_period_label(period.period, data.filters.step, locale),
                href=href,
                so_far=_is_so_far(period.period, data.filters.step, data.today),
                rate=_rate_text(rate, locale),
                rate_tenths=rate.tenths,
                rolling=rolling_text,
                rolling_note=rolling_note,
            )
        )
    return tuple(rows)


def _rate_total(data: ReportsData, locale: str) -> RateTotal:
    rate = savings_rate(data.totals.earned.amount_minor, data.totals.saved.amount_minor)
    return RateTotal(TOTAL, _rate_text(rate, locale), rate.tenths)


def _rate_chart(
    data: ReportsData,
    rolling: tuple[SavingsRate | None, ...],
    *,
    show_rolling: bool,
    locale: str,
    request: Request,
) -> dict[str, Any] | None:
    if not data.has_data or not data.series:
        return None
    rates = [period.savings_rate for period in data.series]
    values = [rate.tenths for rate in rates if rate.tenths is not None]
    rolling_values = (
        [rate.tenths for rate in rolling if rate is not None and rate.tenths is not None]
        if show_rolling
        else []
    )
    available = [*values, *rolling_values]
    if not available:
        return None
    low, high, step, axis_labels = rate_axis(available, locale)
    labels = [_period_label(period.period, data.filters.step, locale) for period in data.series]
    tooltips: list[list[str]] = []
    for period, rate in zip(data.series, rates, strict=True):
        lines: list[str] = []
        if rate.tenths is None:
            lines.append(gettext(NOT_AVAILABLE, locale))
        if _is_so_far(period.period, data.filters.step, data.today):
            lines.append(gettext(SO_FAR, locale))
        tooltips.append(lines)

    def text(rate: SavingsRate | None) -> str:
        return _rate_text(rate, locale) or ""

    series: list[dict[str, Any]] = [
        {
            "key": "rate",
            "name": gettext(SAVINGS_RATE, locale),
            "color": "primary-ink",
            "values": [rate.tenths for rate in rates],
            "amounts": [text(rate) for rate in rates],
        }
    ]
    if show_rolling:
        series.append(
            {
                "key": "rolling",
                "name": gettext(ROLLING_RATE, locale),
                "color": "muted",
                "values": [rate.tenths if rate is not None else None for rate in rolling],
                "amounts": [text(rate) for rate in rolling],
            }
        )
    return {
        "labels": labels,
        "links": [
            _period_href(request, data.filters, period.period, data.filters.step)
            for period in data.series
        ],
        "y_min": low,
        "y_max": high,
        "y_interval": step,
        "y_labels": axis_labels,
        "series": series,
        "tooltips": tooltips,
    }


def _chart(data: ReportsData, locale: str, request: Request) -> dict[str, Any] | None:
    if not data.has_data or not data.series:
        return None
    currency = data.filters.currency
    labels = [_period_label(period.period, data.filters.step, locale) for period in data.series]
    earned = [period.earned.amount_minor for period in data.series]
    spent = [period.spent.amount_minor for period in data.series]
    saved = [period.saved.amount_minor for period in data.series]
    low, high, step, axis_labels = money_axis((*earned, *spent, *saved), currency, locale)

    def money(minor: int) -> str:
        return format_money(Money(minor, currency), locale)

    tooltips: list[list[str]] = []
    for period in data.series:
        lines = [
            f"{gettext(EARNED, locale)}: {money(period.earned.amount_minor)}",
            f"{gettext(SPENT, locale)}: {money(period.spent.amount_minor)}",
            f"{gettext(SAVED, locale)}: {money(period.saved.amount_minor)}",
            f"{gettext(NET, locale)}: {money(period.net.amount_minor)}",
        ]
        if _is_so_far(period.period, data.filters.step, data.today):
            lines.append(gettext(SO_FAR, locale))
        tooltips.append(lines)
    return {
        "labels": labels,
        "links": [
            _period_href(request, data.filters, period.period, data.filters.step)
            for period in data.series
        ],
        "y_min": low,
        "y_max": high,
        "y_interval": step,
        "y_labels": axis_labels,
        "series": [
            {
                "key": "earned",
                "name": gettext(EARNED, locale),
                "color": "success",
                "values": earned,
            },
            {
                "key": "spent",
                "name": gettext(SPENT, locale),
                "color": "danger",
                "values": spent,
            },
            {
                "key": "saved",
                "name": gettext(SAVED, locale),
                "color": "primary-ink",
                "values": saved,
            },
        ],
        "tooltips": tooltips,
    }


def _display_category_name(name: str, archived: bool, locale: str) -> str:
    if archived:
        return f"{name} ({gettext(ARCHIVED, locale)})"
    return name


def _category_name(row: CategorySpend, locale: str) -> str:
    if row.other:
        return gettext(OTHER, locale)
    return _display_category_name(row.name, row.archived, locale)


def _category_columns(
    series: CategorySeries,
    data: ReportsData,
    locale: str,
    request: Request,
) -> tuple[CategoryColumn, ...]:
    columns: list[CategoryColumn] = []
    for period in series.periods:
        href = _period_href(request, data.filters, period, data.filters.step)
        columns.append(
            CategoryColumn(
                label=_period_label(period, data.filters.step, locale),
                href=href,
                so_far=_is_so_far(period, data.filters.step, data.today),
            )
        )
    return tuple(columns)


def _category_table(data: ReportsData, locale: str, request: Request) -> CategoryTable:
    series = data.category_series
    rows = tuple(
        CategoryRow(
            label=_category_name(row, locale),
            color=row.color or None,
            cells=tuple(format_money(amount, locale) for amount in row.amounts),
            total=format_money(row.total, locale),
        )
        for row in series.rows
    )
    return CategoryTable(
        columns=_category_columns(series, data, locale, request),
        rows=rows,
        totals=tuple(format_money(total, locale) for total in series.totals),
        total=format_money(series.total, locale),
    )


def _category_chart(data: ReportsData, locale: str, request: Request) -> dict[str, Any] | None:
    series = data.category_series
    if not series.rows or series.total.amount_minor <= 0:
        return None
    currency = data.filters.currency
    labels = [_period_label(period, data.filters.step, locale) for period in series.periods]
    low, high, step, axis_labels = money_axis(
        (total.amount_minor for total in series.totals), currency, locale
    )
    tooltips: list[list[str]] = []
    for index, period in enumerate(series.periods):
        lines = [
            f"{_category_name(row, locale)}: {format_money(row.amounts[index], locale)}"
            for row in series.rows
            if row.amounts[index].amount_minor != 0
        ]
        lines.append(f"{gettext(TOTAL, locale)}: {format_money(series.totals[index], locale)}")
        if _is_so_far(period, data.filters.step, data.today):
            lines.append(gettext(SO_FAR, locale))
        tooltips.append(lines)
    return {
        "labels": labels,
        "links": [
            _period_href(request, data.filters, period, data.filters.step)
            for period in series.periods
        ],
        "y_min": low,
        "y_max": high,
        "y_interval": step,
        "y_labels": axis_labels,
        "stack": "spending",
        "series": [
            {
                "key": str(row.category_id) if row.category_id is not None else "other",
                "name": _category_name(row, locale),
                "color": row.color or "line-strong",
                "values": [amount.amount_minor for amount in row.amounts],
                "amounts": [format_money(amount, locale) for amount in row.amounts],
            }
            for row in series.rows
        ],
        "tooltips": tooltips,
    }


def _category_options(data: ReportsData) -> tuple[CategoryOptionView, ...]:
    selected = set(data.filters.category_ids)
    options: tuple[CategoryOption, ...] = data.category_options
    return tuple(
        CategoryOptionView(
            id=option.id,
            name=option.name,
            selected=option.id in selected,
            archived=option.archived,
        )
        for option in options
    )


def _category_notes(data: ReportsData, locale: str) -> tuple[str, ...]:
    if data.category_filter_active:
        return (gettext(CATEGORY_FILTER_ACTIVE, locale),)
    if any(row.other for row in data.category_series.rows):
        return (gettext(CATEGORY_TOP_NOTE, locale),)
    return ()


HEAT_STEP_CLASSES = (
    "bg-danger-shade-1",
    "bg-danger-shade-2",
    "bg-danger-shade-3",
    "bg-danger-tint",
)


def _heat_steps(amounts: tuple[Money, ...]) -> tuple[int, ...]:
    """One category row's shade steps, compared only over its non-zero months.

    This is the Transactions rule (T-1) per category row: ``large_gates`` needs at least three
    amounts and gates them at twice their exact median, so a row with fewer than three non-zero
    months stays neutral. Zero or negative months stay neutral and never enter the comparison
    group; the four steps are then relative to the row's largest non-zero month.
    """
    compared = tuple(amount for amount in amounts if amount.amount_minor > 0)
    top = maxima(compared)
    gates = large_gates(compared)
    return tuple(shade(amount, top, gates) if amount.amount_minor > 0 else 0 for amount in amounts)


def _year_overview(data: ReportsData, locale: str, request: Request) -> YearOverview:
    series = data.year_grid
    month_names = short_month_names(locale)
    columns = tuple(
        YearOverviewColumn(
            label=month_names[period.month - 1] if isinstance(period, YearMonth) else str(period),
            href=(
                scoped_url(request, "month", month=str(period))
                if isinstance(period, YearMonth)
                else _report_year_url(request, data.filters, int(period))
            ),
        )
        for period in series.periods
    )
    rows: list[YearGridRow] = []
    for row in series.rows:
        steps = _heat_steps(row.amounts)
        rows.append(
            YearGridRow(
                label=_category_name(row, locale),
                color=row.color or None,
                cells=tuple(
                    YearGridCell(
                        text=format_money(amount, locale),
                        heat_class=HEAT_STEP_CLASSES[steps[index] - 1] if steps[index] else "",
                    )
                    for index, amount in enumerate(row.amounts)
                ),
                total=format_money(row.total, locale),
            )
        )
    return YearOverview(
        columns=columns,
        rows=tuple(rows),
        totals=tuple(format_money(total, locale) for total in series.totals),
        total=format_money(series.total, locale),
        empty=not rows,
        so_far_month=data.today.month if data.filters.year == data.today.year else None,
    )


def _trend_note(months: int, locale: str) -> str:
    return gettext(CATEGORY_TRENDS_NOT_ENOUGH, locale) % {"num": months}


def _category_trends_view(data: ReportsData, locale: str, request: Request) -> CategoryTrendsView:
    trends = data.category_trends
    if data.filters.step is not ReportStep.MONTH:
        return CategoryTrendsView(
            columns=(),
            rows=(),
            months=data.filters.trend_months,
            year_step=True,
            empty=True,
            has_values=False,
        )
    columns: list[CategoryColumn] = []
    for period in trends.periods:
        columns.append(
            CategoryColumn(
                label=_period_label(period, ReportStep.MONTH, locale),
                href=scoped_url(request, "month", month=str(period)),
                so_far=_is_so_far(period, ReportStep.MONTH, data.today),
            )
        )
    note = _trend_note(trends.months, locale)
    rows = tuple(
        TrendRow(
            label=(
                gettext(OTHER, locale)
                if row.other
                else _display_category_name(row.name, row.archived, locale)
            ),
            color=row.color or None,
            cells=tuple(
                TrendCell(
                    text=format_money(amount, locale) if amount is not None else None,
                    note=None if amount is not None else note,
                )
                for amount in row.averages
            ),
        )
        for row in trends.rows
    )
    return CategoryTrendsView(
        columns=tuple(columns),
        rows=rows,
        months=trends.months,
        year_step=False,
        empty=not rows,
        has_values=trends.has_values,
    )


def _trend_chart(data: ReportsData, locale: str, request: Request) -> dict[str, Any] | None:
    trends = data.category_trends
    if data.filters.step is not ReportStep.MONTH or not trends.has_values:
        return None
    values = [
        amount.amount_minor for row in trends.rows for amount in row.averages if amount is not None
    ]
    if not values:
        return None
    currency = data.filters.currency
    labels = [format_month(period, locale) for period in trends.periods]
    low, high, step, axis_labels = money_axis(values, currency, locale)
    tooltips: list[list[str]] = []
    for period in trends.periods:
        lines = (
            [gettext(SO_FAR, locale)] if _is_so_far(period, ReportStep.MONTH, data.today) else []
        )
        tooltips.append(lines)

    def text(amount: Money | None) -> str:
        return format_money(amount, locale) if amount is not None else ""

    return {
        "labels": labels,
        "links": [
            _period_href(request, data.filters, period, data.filters.step)
            for period in trends.periods
        ],
        "y_min": low,
        "y_max": high,
        "y_interval": step,
        "y_labels": axis_labels,
        "series": [
            {
                "key": str(row.category_id) if row.category_id is not None else "other",
                "name": (
                    gettext(OTHER, locale)
                    if row.other
                    else _display_category_name(row.name, row.archived, locale)
                ),
                "color": row.color or "line-strong",
                "values": [
                    amount.amount_minor if amount is not None else None for amount in row.averages
                ],
                "amounts": [text(amount) for amount in row.averages],
            }
            for row in trends.rows
        ],
        "tooltips": tooltips,
    }


def _year_over_year_view(data: ReportsData, locale: str, request: Request) -> YearOverYearView:
    rows: list[YearOverYearRowView] = []
    for row in data.yoy.rows:
        if row.has_previous:
            earned_change = _signed_money(row.earned_change, locale)
            spent_change = _signed_money(row.spent_change, locale)
            saved_change = _signed_money(row.saved_change, locale)
            earned_percent = _signed_rate(row.earned_change_tenths, locale)
            spent_percent = _signed_rate(row.spent_change_tenths, locale)
            saved_percent = _signed_rate(row.saved_change_tenths, locale)
            earned_percent_note = (
                None if earned_percent is not None else gettext(YEAR_OVER_YEAR_NO_INCOME, locale)
            )
            spent_percent_note = (
                None if spent_percent is not None else gettext(YEAR_OVER_YEAR_NO_EXPENSES, locale)
            )
            saved_percent_note = (
                None if saved_percent is not None else gettext(YEAR_OVER_YEAR_NO_SAVINGS, locale)
            )
            no_previous_note = None
        else:
            earned_change = None
            spent_change = None
            saved_change = None
            earned_percent = None
            spent_percent = None
            saved_percent = None
            earned_percent_note = None
            spent_percent_note = None
            saved_percent_note = None
            no_previous_note = gettext(YEAR_OVER_YEAR_NO_DATA, locale) % {"year": row.year - 1}
        rows.append(
            YearOverYearRowView(
                year=row.year,
                href=_report_year_url(request, data.filters, row.year),
                earned=format_money(row.earned, locale),
                spent=format_money(row.spent, locale),
                saved=format_money(row.saved, locale),
                earned_change=earned_change,
                earned_change_minor=row.earned_change.amount_minor,
                earned_percent=earned_percent,
                earned_percent_note=earned_percent_note,
                spent_change=spent_change,
                spent_change_minor=row.spent_change.amount_minor,
                spent_percent=spent_percent,
                spent_percent_note=spent_percent_note,
                saved_change=saved_change,
                saved_change_minor=row.saved_change.amount_minor,
                saved_percent=saved_percent,
                saved_percent_note=saved_percent_note,
                has_previous=row.has_previous,
                no_previous_note=no_previous_note,
            )
        )
    in_progress_note = (
        gettext(YEAR_OVER_YEAR_IN_PROGRESS, locale)
        if any(row.year == data.today.year for row in data.yoy.rows)
        else None
    )
    return YearOverYearView(
        rows=tuple(rows),
        earned=format_money(data.yoy.earned, locale),
        spent=format_money(data.yoy.spent, locale),
        saved=format_money(data.yoy.saved, locale),
        in_progress_note=in_progress_note,
        empty=data.yoy.empty,
    )


def _category_summary(data: ReportsData, locale: str) -> str:
    count = len(data.filters.category_ids)
    if count == 0:
        return gettext(CATEGORY_SUMMARY_ALL, locale)
    if count == 1:
        return gettext(CATEGORY_SUMMARY_ONE, locale)
    return gettext(CATEGORY_SUMMARY_MANY, locale) % {"num": count}


def _plan_accuracy_view(data: ReportsData, locale: str) -> PlanAccuracyView:
    accuracy = data.plan_accuracy
    rows = tuple(
        AccuracyRowView(
            label=_display_category_name(row.name, row.archived, locale),
            color=row.color or None,
            months_planned=row.months_planned,
            months_over=row.months_over,
            percent=(
                format_rate_tenths(row.over_tenths, locale) if row.over_tenths is not None else "—"
            ),
        )
        for row in accuracy.rows
    )
    score = (
        format_rate_tenths(accuracy.score_tenths, locale)
        if accuracy.score_tenths is not None
        else None
    )
    return PlanAccuracyView(
        rows=rows,
        months_planned=accuracy.months_planned,
        months_over=accuracy.months_over,
        percent=(
            format_rate_tenths(accuracy.over_tenths, locale)
            if accuracy.over_tenths is not None
            else "—"
        ),
        score=score,
        score_tenths=accuracy.score_tenths,
        score_note=(
            gettext(NOT_AVAILABLE_SCORE, locale)
            if not accuracy.empty and accuracy.score_tenths is None
            else None
        ),
        empty=accuracy.empty,
    )


def _notes(data: ReportsData, locale: str) -> tuple[str, ...]:
    notes: list[str] = []
    if data.future_count:
        notes.append(
            ngettext(
                "%(num)d entry is dated after today and is not charted.",
                "%(num)d entries are dated after today and are not charted.",
                data.future_count,
                locale,
            )
            % {"num": data.future_count}
        )
    if data.other_currency_count:
        notes.append(
            ngettext(
                "%(num)d entry in another currency is left out; reports do not convert.",
                "%(num)d entries in another currency are left out; reports do not convert.",
                data.other_currency_count,
                locale,
            )
            % {"num": data.other_currency_count}
        )
    if data.filters.end_year > data.today.year:
        notes.append(gettext(RANGE_END_NOTE, locale))
    if data.filters.currency != data.base_currency:
        notes.append(gettext(BASE_CURRENCY_NOTE, locale))
    return tuple(notes)


def _series_label(day: date, step: ReportStep, locale: str) -> str:
    if step is ReportStep.MONTH:
        return format_month(YearMonth.from_date(day), locale)
    return str(day.year)


def _series_is_partial(day: date, step: ReportStep, today: date) -> bool:
    if step is ReportStep.MONTH:
        return YearMonth.from_date(day) == YearMonth.from_date(today)
    return day.year == today.year


def _net_worth_series(
    data: NetWorthHistoryData | None,
    step: ReportStep,
    locale: str,
    today: date,
    href_for: Callable[[date], str] | None = None,
) -> ReportSeriesView | None:
    if data is None:
        return None
    labels = [_series_label(point.as_of, step, locale) for point in data.points]
    trend = build_trend_view(data, locale, labels=labels, include_notes=True)
    # The section shows figures only: the per-point "not counted" and estimated-value detail
    # stays in the chart tooltips, and the Net worth Summary page keeps its warning. A chartless
    # series (for example one whose only items are in another currency) has no section at all.
    links = [href_for(point.as_of) if href_for is not None else "" for point in data.points]
    chart = None
    if trend.chart is not None:
        chart = dict(trend.chart)
        if any(links):
            chart["links"] = links
    rows = (
        tuple(
            ReportSeriesRow(
                label=label,
                href=href or None,
                cells=(row.net, row.assets, row.liabilities),
                notes=(),
                so_far=_series_is_partial(point.as_of, step, today),
            )
            for point, row, label, href in zip(data.points, trend.rows, labels, links, strict=True)
        )
        if chart is not None
        else ()
    )
    if chart is None:
        return None
    return ReportSeriesView(
        title=gettext(NET_WORTH_TITLE, locale),
        description=gettext(NET_WORTH_DESCRIPTION, locale),
        caption=gettext(NET_WORTH_CAPTION, locale),
        chart_type="line",
        columns=(
            gettext(PERIOD, locale),
            gettext("Net worth", locale),
            gettext("Assets", locale),
            gettext("Liabilities", locale),
        ),
        rows=rows,
        chart=chart,
        notes=(),
    )


def _portfolio_series(
    page: PerformancePage | None,
    step: ReportStep,
    locale: str,
    today: date,
    href_for: Callable[[date], str] | None = None,
) -> ReportSeriesView | None:
    if page is None:
        return None
    labels = [_series_label(point.date, step, locale) for point in page.chart]
    chart = build_performance_chart(page, locale, labels=labels)
    links = [href_for(point.date) if href_for is not None else "" for point in page.chart]
    if chart is not None and any(links):
        chart["links"] = links
    incomplete_note = gettext("Missing price, FX rate or transaction history.", locale)
    rows = tuple(
        ReportSeriesRow(
            label=label,
            href=href or None,
            cells=(
                (
                    "—",
                    "—",
                    "—",
                )
                if point.incomplete
                else (
                    format_money(point.value, locale),
                    format_money(point.net_invested, locale),
                    format_money(point.value - point.net_invested, locale),
                )
            ),
            notes=(incomplete_note,) if point.incomplete else (),
            so_far=_series_is_partial(point.date, step, today),
            tones=(
                "",
                "",
                (
                    "positive"
                    if (point.value - point.net_invested).amount_minor > 0
                    else "negative"
                    if (point.value - point.net_invested).amount_minor < 0
                    else ""
                ),
            )
            if not point.incomplete
            else (),
        )
        for point, label, href in zip(page.chart, labels, links, strict=True)
    )
    notes: list[str] = []
    if page.undated_count:
        notes.append(
            ngettext(
                "%(count)s undated legacy transaction is not included in the series.",
                "%(count)s undated legacy transactions are not included in the series.",
                page.undated_count,
                locale,
            )
            % {"count": page.undated_count}
        )
    if page.incomplete_points:
        notes.append(
            ngettext(
                "%(num)d chart point is incomplete due to missing prices, FX rates "
                "or transaction history.",
                "%(num)d chart points are incomplete due to missing prices, FX rates "
                "or transaction history.",
                page.incomplete_points,
                locale,
            )
            % {"num": page.incomplete_points}
        )
    return ReportSeriesView(
        title=gettext(PORTFOLIO_TITLE, locale),
        description=gettext(PORTFOLIO_DESCRIPTION, locale),
        caption=gettext(PORTFOLIO_CAPTION, locale),
        chart_type="performance",
        columns=(
            gettext(PERIOD, locale),
            gettext("Value", locale),
            gettext("Invested capital", locale),
            gettext("Gain", locale),
        ),
        rows=rows,
        chart=chart,
        notes=tuple(notes),
    )


def build_reports_view(request: Request, data: ReportsData, locale: str) -> ReportsView:
    """The formatted page from the service's data."""
    step = data.filters.step
    rows = tuple(
        _period_row(period, step, data.today, locale, request, data.filters)
        for period in data.series
    )
    earned, spent, saved, net, net_minor = _format_totals(data.totals, locale)
    total = ReportTotal(TOTAL, earned, spent, saved, net, net_minor)
    errors = {
        field: gettext(FILTER_ERRORS[error], locale) for field, error in data.filters.errors.items()
    }
    range_years = (
        f"{data.filters.start_year} – {data.filters.end_year}"
        if data.filters.start_year != data.filters.end_year
        else str(data.filters.start_year)
    )

    def series_href(day: date) -> str:
        period = YearMonth.from_date(day) if step is ReportStep.MONTH else day.year
        return _period_href(request, data.filters, period, step)

    rolling = _rolling_rates(data)
    show_rolling = step is ReportStep.MONTH and len(data.series) >= REPORT_ROLLING_MONTHS
    if data.filters.category_ids:
        category_empty = CATEGORY_EMPTY_SELECTED
    elif data.filters.savings:
        category_empty = CATEGORY_EMPTY_SAVINGS
    else:
        category_empty = CATEGORY_EMPTY
    return ReportsView(
        data=data,
        errors=errors,
        rows=rows,
        total=total,
        chart=_chart(data, locale, request),
        rate_rows=_rate_rows(
            data, rolling, show_rolling=show_rolling, locale=locale, request=request
        ),
        rate_total=_rate_total(data, locale),
        rate_chart=_rate_chart(
            data, rolling, show_rolling=show_rolling, locale=locale, request=request
        ),
        show_rolling=show_rolling,
        category_chart=_category_chart(data, locale, request),
        category_table=_category_table(data, locale, request),
        category_options=_category_options(data),
        category_notes=_category_notes(data, locale),
        category_empty=gettext(category_empty, locale),
        year_overview=_year_overview(data, locale, request),
        category_trends=_category_trends_view(data, locale, request),
        trend_chart=_trend_chart(data, locale, request),
        year_over_year=_year_over_year_view(data, locale, request),
        plan_accuracy=_plan_accuracy_view(data, locale),
        category_summary=_category_summary(data, locale),
        category_many_label=gettext(CATEGORY_SUMMARY_MANY, locale),
        notes=_notes(data, locale),
        range_years=range_years,
        net_worth=_net_worth_series(data.net_worth, step, locale, data.today, href_for=series_href),
        portfolio=_portfolio_series(data.portfolio, step, locale, data.today, href_for=series_href),
    )
