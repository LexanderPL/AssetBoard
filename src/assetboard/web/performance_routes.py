"""Performance page (F6.7): chart and contribution-adjusted period returns.

The view formats money, percentages and dates with the locale helpers; the server sends minor
units and pre-formatted labels to the chart module. The page is read-only, so there is no CSRF
dependency. Range and class are GET parameters.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, localcontext
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Request
from starlette.concurrency import run_in_threadpool
from starlette.responses import Response

from assetboard.domain.performance import XirrFailure
from assetboard.i18n import gettext
from assetboard.i18n.dates import format_day
from assetboard.i18n.numbers import (
    format_money,
    format_rate_basis_points,
    format_rate_tenths,
)
from assetboard.services.context import Context, Role, has_role
from assetboard.services.performance import (
    RANGES,
    PerformancePage,
    normalize_range,
    performance_page,
)
from assetboard.web.charts import build_performance_chart
from assetboard.web.context import CurrentContext
from assetboard.web.errors import is_htmx_fragment_request
from assetboard.web.rendering import render_template

router = APIRouter()


def _(message: str) -> str:
    """Marks a message for extraction; it is translated where it is rendered."""
    return message


RANGE_LABELS = {
    "ytd": _("Year to date"),
    "1y": _("1 year"),
    "3y": _("3 years"),
    "5y": _("5 years"),
    "all": _("All time"),
}
PERIOD_LABELS = {
    "1m": _("1 month"),
    "3m": _("3 months"),
    "ytd": _("Year to date"),
    "1y": _("1 year"),
    "all": _("All time"),
}
WHOLE_PORTFOLIO = _("Whole portfolio")
RETURN_NOTES = {
    XirrFailure.NO_CASHFLOWS: _("Return is undefined: there are no net cash flows in this period."),
    XirrFailure.NO_SIGN_CHANGE: _("Return is undefined: the cash flows all have the same sign."),
    XirrFailure.NO_SOLUTION: _(
        "Return is undefined: the cash flows do not have a single unique rate."
    ),
}


@dataclass(frozen=True, slots=True)
class RangeOptionView:
    code: str
    label: str
    active: bool


@dataclass(frozen=True, slots=True)
class ClassOptionView:
    value: str
    label: str
    selected: bool


@dataclass(frozen=True, slots=True)
class ChartPointView:
    date: str
    value: str
    invested: str
    incomplete: bool


@dataclass(frozen=True, slots=True)
class PeriodRowView:
    code: str
    label: str
    start: str
    end: str
    start_value: str
    end_value: str
    change: str
    change_pct: str | None
    net_flows: str
    change_excluding_flows: str
    return_value: str | None
    return_label: str
    return_note: str | None
    incomplete: bool


@dataclass(frozen=True, slots=True)
class PerformanceView:
    currency: str
    today: str
    range_code: str
    range_options: tuple[RangeOptionView, ...]
    class_options: tuple[ClassOptionView, ...]
    periods: tuple[PeriodRowView, ...]
    chart: dict[str, Any] | None
    points: tuple[ChartPointView, ...]
    undated_count: int
    incomplete_points: int
    has_data: bool

    @property
    def has_chart(self) -> bool:
        return self.chart is not None


def _rate_text(rate: Decimal | None, locale: str) -> str | None:
    if rate is None:
        return None
    with localcontext() as context:
        context.prec = max(context.prec, 80)
        basis_points = int((rate * Decimal(10_000)).to_integral_value(rounding=ROUND_HALF_UP))
    return format_rate_basis_points(basis_points, locale)


def build_view(request: Request, page: PerformancePage, locale: str) -> PerformanceView:
    periods: list[PeriodRowView] = []
    for row in page.periods:
        reason = None if row.incomplete else row.xirr.reason
        note_template = RETURN_NOTES.get(reason) if reason is not None else None
        periods.append(
            PeriodRowView(
                code=row.code,
                label=gettext(PERIOD_LABELS[row.code], locale),
                start=format_day(row.start, locale),
                end=format_day(row.end, locale),
                start_value=format_money(row.start_value, locale),
                end_value=format_money(row.end_value, locale),
                change=format_money(row.change, locale),
                change_pct=(
                    format_rate_tenths(row.change_tenths, locale)
                    if row.change_tenths is not None
                    else None
                ),
                net_flows=format_money(row.net_flows, locale),
                change_excluding_flows=format_money(row.change_excluding_flows, locale),
                return_value=_rate_text(row.display_rate, locale),
                return_label=(
                    gettext("Annualised XIRR", locale)
                    if row.annualized
                    else gettext("Period return", locale)
                ),
                return_note=(gettext(note_template, locale) if note_template is not None else None),
                incomplete=row.incomplete,
            )
        )
    range_options = tuple(
        RangeOptionView(
            code=code, label=gettext(RANGE_LABELS[code], locale), active=code == page.range_code
        )
        for code in RANGES
    )
    class_options = [
        ClassOptionView("", gettext(WHOLE_PORTFOLIO, locale), page.class_scope is None)
    ]
    class_options.extend(
        ClassOptionView(
            str(row.id), row.name, page.class_scope is not None and row.id == page.class_scope.id
        )
        for row in page.class_options
    )
    points = tuple(
        ChartPointView(
            date=format_day(point.date, locale),
            value="—" if point.incomplete else format_money(point.value, locale),
            invested="—" if point.incomplete else format_money(point.net_invested, locale),
            incomplete=point.incomplete,
        )
        for point in page.chart
    )
    return PerformanceView(
        currency=page.currency,
        today=format_day(page.today, locale),
        range_code=normalize_range(page.range_code),
        range_options=range_options,
        class_options=tuple(class_options),
        periods=tuple(periods),
        chart=build_performance_chart(page, locale),
        points=points,
        undated_count=page.undated_count,
        incomplete_points=page.incomplete_points,
        has_data=page.first_date is not None,
    )


def _render(request: Request, ctx: Context, range_code: str, class_id: str) -> Response:
    try:
        parsed_class = UUID(class_id) if class_id else None
    except ValueError:
        parsed_class = None
    page = performance_page(
        request.app.state.session_factory,
        ctx,
        range_code=range_code,
        asset_class_id=parsed_class,
    )
    view = build_view(request, page, request.state.locale)
    context = {
        "view": view,
        "can_edit": has_role(ctx, Role.EDITOR),
        "can_manage_providers": has_role(ctx, Role.OWNER),
    }
    template = (
        "investments/_performance_body.html"
        if is_htmx_fragment_request(request)
        else "investments/performance.html"
    )
    response = render_template(request, template, context=context)
    response.headers["Vary"] = "HX-Request"
    return response


@router.get("/investments/performance", name="investments_performance")
async def performance(
    request: Request, ctx: CurrentContext, range: str = "", class_id: str = ""
) -> Response:
    return await run_in_threadpool(lambda: _render(request, ctx, range.strip(), class_id.strip()))
