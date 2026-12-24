"""Bearer-only JSON endpoints for external clients."""

from __future__ import annotations

from collections.abc import Callable, Coroutine
from datetime import date as Date
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.openapi.utils import get_openapi
from fastapi.routing import APIRoute
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy.exc import OperationalError
from starlette.responses import JSONResponse, Response

from assetboard.db.engine import is_database_locked
from assetboard.db.repositories import NotFound
from assetboard.domain.fire import Projection
from assetboard.domain.money import Money, minor_unit_for
from assetboard.domain.months import MAX_MONTH, MIN_MONTH, YearMonth
from assetboard.domain.portfolio import PortfolioValuation
from assetboard.domain.transaction_search import PageWindow, SortOrder, TransactionFilter
from assetboard.domain.transactions import MAX_AMOUNT_MINOR, MAX_DESCRIPTION_LENGTH
from assetboard.services import categories, fire_projection, loans, occurrences, portfolio
from assetboard.services.api_tokens import (
    ApiAccess,
    ApiRateLimited,
    ApiWriteDenied,
    InvalidApiToken,
    authenticate_token,
)
from assetboard.services.categories import CategoryList
from assetboard.services.context import PermissionDenied, TwoFactorRequired
from assetboard.services.fire_projection import ResultsBlock
from assetboard.services.fire_scenarios import FireError
from assetboard.services.loans import LoanPortfolioSummary
from assetboard.services.months import MonthClosed
from assetboard.services.networth_summary import NetWorthSummaryData, networth_summary
from assetboard.services.occurrences import OccurrenceError, UpcomingWeek
from assetboard.services.summary import SummaryData, month_summary
from assetboard.services.transaction_search import search_transactions
from assetboard.services.transactions import (
    IdempotencyConflict,
    InvalidTransaction,
    create_api_transaction,
    get_transaction,
)

bearer = HTTPBearer(auto_error=False)


class JsonApiRoute(APIRoute):
    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        handle = super().get_route_handler()

        async def json_errors(request: Request) -> Response:
            try:
                response = await handle(request)
                response.headers.setdefault("Cache-Control", "no-store")
                return response
            except OperationalError as exc:
                if not is_database_locked(exc):
                    raise
                return JSONResponse({"detail": "busy"}, 503, {"Retry-After": "2"})
            except InvalidApiToken:
                return JSONResponse(
                    {"detail": "invalid_token"}, 401, {"WWW-Authenticate": "Bearer"}
                )
            except (ApiWriteDenied, PermissionDenied, TwoFactorRequired):
                return JSONResponse({"detail": "forbidden"}, 403)
            except ApiRateLimited as exc:
                return JSONResponse(
                    {"detail": "rate_limited"}, 429, {"Retry-After": str(exc.retry_after)}
                )
            except NotFound:
                return JSONResponse({"detail": "not_found"}, 404)
            except MonthClosed:
                return JSONResponse({"detail": "month_closed"}, 409)
            except IdempotencyConflict:
                return JSONResponse({"detail": "idempotency_conflict"}, 409)
            except InvalidTransaction as exc:
                return JSONResponse({"detail": "invalid_transaction", "fields": exc.errors}, 422)
            except OccurrenceError as exc:
                return JSONResponse({"detail": exc.code}, 409)
            except FireError as exc:
                return JSONResponse({"detail": exc.code}, 409)

        return json_errors


api_router = APIRouter(prefix="/api", route_class=JsonApiRoute)


def access_token(
    request: Request, credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]
) -> ApiAccess:
    if credentials is None:
        raise InvalidApiToken
    state = request.app.state
    return authenticate_token(state.session_factory, state.clock, credentials.credentials)


Access = Annotated[ApiAccess, Depends(access_token)]
MinorAmount = Annotated[int, Field(strict=True, gt=0, le=MAX_AMOUNT_MINOR)]
EntryDate = Annotated[Date, Field(ge=MIN_MONTH.first_day, le=MAX_MONTH.last_day)]


class TransactionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    date: EntryDate
    direction: Literal["income", "expense"]
    amount_minor: MinorAmount
    currency: Annotated[str, Field(pattern=r"^[A-Z]{3}$")]
    category_id: UUID
    description: Annotated[str, Field(max_length=MAX_DESCRIPTION_LENGTH)] = ""

    @field_validator("currency")
    @classmethod
    def supported_currency(cls, value: str) -> str:
        minor_unit_for(value)
        return value


class OccurrenceInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    date: EntryDate
    amount_minor: MinorAmount


class TransactionId(BaseModel):
    id: UUID


class TransactionRow(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    date: Date
    direction: str
    amount: Money
    description: str
    category_id: UUID


class TransactionPage(BaseModel):
    rows: list[TransactionRow]
    page: PageWindow


@api_router.get("/docs", include_in_schema=False, name="api_openapi")
def openapi_document(request: Request) -> JSONResponse:
    if not request.app.state.settings.api_docs_enabled:
        raise HTTPException(status_code=404, detail="not_found")
    root_path = request.scope.get("root_path", "")
    return JSONResponse(
        get_openapi(
            title=f"{request.app.title} API",
            version="1",
            routes=api_router.routes,
            servers=[{"url": root_path}] if root_path else None,
        )
    )


@api_router.get("/v1/transactions")
def transaction_list(
    request: Request, access: Access, page: Annotated[int, Query(ge=1)] = 1
) -> TransactionPage:
    result = search_transactions(
        request.app.state.session_factory,
        access.context,
        TransactionFilter(),
        sort=SortOrder.DATE_DESC,
        page=page,
    )
    return TransactionPage(
        rows=[TransactionRow.model_validate(row) for row in result.rows], page=result.window
    )


@api_router.get("/v1/transactions/{transaction_id}")
def transaction_detail(request: Request, access: Access, transaction_id: UUID) -> TransactionRow:
    row = get_transaction(request.app.state.session_factory, access.context, transaction_id)
    return TransactionRow.model_validate(row)


@api_router.post("/v1/transactions", status_code=201)
def transaction_create(
    request: Request,
    access: Access,
    entry: TransactionInput,
    key: Annotated[str | None, Header(alias="Idempotency-Key", pattern=r"^[!-~]{1,128}$")] = None,
) -> TransactionId:
    transaction_id = create_api_transaction(
        request.app.state.session_factory,
        access,
        day=entry.date,
        direction=entry.direction,
        amount=Money(entry.amount_minor, entry.currency),
        description=entry.description,
        category_id=entry.category_id,
        key=key,
    )
    return TransactionId(id=transaction_id)


@api_router.get("/v1/categories")
def category_list(request: Request, access: Access) -> CategoryList:
    return categories.list_categories(request.app.state.session_factory, access.context)


@api_router.get("/v1/months/{month}/summary")
def monthly_summary(request: Request, access: Access, month: str) -> SummaryData:
    try:
        year_month = YearMonth.parse(month)
    except ValueError:
        raise HTTPException(status_code=422, detail="invalid_month") from None
    return month_summary(request.app.state.session_factory, access.context, year_month)


@api_router.get("/v1/occurrences")
def occurrence_list(
    request: Request, access: Access, days: Annotated[int, Query(ge=1, le=366)] = 30
) -> list[UpcomingWeek]:
    return occurrences.upcoming(request.app.state.session_factory, access.context, days=days)


@api_router.post("/v1/occurrences/{occurrence_id}/confirm")
def occurrence_confirm(
    request: Request, access: Access, occurrence_id: UUID, entry: OccurrenceInput
) -> TransactionId:
    access.require_write()
    transaction_id = occurrences.post_occurrence(
        request.app.state.session_factory,
        access.context,
        occurrence_id,
        amount_minor=entry.amount_minor,
        day=entry.date,
    )
    return TransactionId(id=transaction_id)


@api_router.post("/v1/occurrences/{occurrence_id}/skip", status_code=204)
def occurrence_skip(request: Request, access: Access, occurrence_id: UUID) -> Response:
    access.require_write()
    occurrences.skip_occurrence(request.app.state.session_factory, access.context, occurrence_id)
    return Response(status_code=204)


@api_router.get("/v1/net-worth/summary")
def net_worth(request: Request, access: Access) -> NetWorthSummaryData:
    return networth_summary(request.app.state.session_factory, access.context)


@api_router.get("/v1/portfolio/summary")
def portfolio_summary(request: Request, access: Access) -> PortfolioValuation:
    return portfolio.portfolio_page(
        request.app.state.session_factory, access.context, scope="all"
    ).valuation


@api_router.get("/v1/loans/summary")
def loans_summary(request: Request, access: Access) -> LoanPortfolioSummary:
    return loans.list_loans(
        request.app.state.session_factory, access.context, include_archived=False
    ).summary


class FireResults(BaseModel):
    projection: Projection | None
    blocks: tuple[ResultsBlock, ...]


@api_router.get("/v1/fire/results")
def fire_results(request: Request, access: Access) -> FireResults:
    result = fire_projection.scenario_results(request.app.state.session_factory, access.context)
    return FireResults(projection=result.projection, blocks=result.blocks)
