"""Token management uses the signed-in browser session and form CSRF protection."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Form, Request
from starlette.concurrency import run_in_threadpool
from starlette.responses import RedirectResponse, Response

from assetboard.services.api_tokens import (
    InvalidTokenSettings,
    create_token,
    list_tokens,
    revoke_token,
)
from assetboard.services.context import Context
from assetboard.web.context import CurrentContext
from assetboard.web.rendering import render_template, scoped_url
from assetboard.web.security import require_csrf

FormStr = Annotated[str, Form()]

router = APIRouter(dependencies=[Depends(require_csrf)], include_in_schema=False)


def _page(
    request: Request, ctx: Context, *, token: str | None = None, invalid: bool = False
) -> Response:
    response = render_template(
        request,
        "workspace/api_tokens.html",
        context={
            "tokens": list_tokens(request.app.state.session_factory, ctx),
            "token": token,
            "invalid": invalid,
            "can_write": ctx.role != "viewer",
        },
        status_code=422 if invalid else 200,
    )
    response.headers["Cache-Control"] = "no-store"
    return response


@router.get("/workspace/api-tokens", name="workspace_api_tokens")
async def tokens_page(request: Request, ctx: CurrentContext) -> Response:
    return await run_in_threadpool(_page, request, ctx)


@router.post("/workspace/api-tokens")
async def tokens_create(
    request: Request,
    ctx: CurrentContext,
    name: FormStr = "",
    scope: FormStr = "",
    days: FormStr = "",
) -> Response:
    if scope not in ("read", "write"):
        return await run_in_threadpool(_page, request, ctx, invalid=True)
    try:
        expires_in_days = int(days) if days else None
        token = await run_in_threadpool(
            create_token,
            request.app.state.session_factory,
            ctx,
            name=name,
            scope=scope,
            expires_in_days=expires_in_days,
        )
    except (ValueError, InvalidTokenSettings):
        return await run_in_threadpool(_page, request, ctx, invalid=True)
    return await run_in_threadpool(_page, request, ctx, token=token.value)


@router.post("/workspace/api-tokens/{token_id}/revoke", name="workspace_api_token_revoke")
async def tokens_revoke(request: Request, ctx: CurrentContext, token_id: UUID) -> Response:
    await run_in_threadpool(revoke_token, request.app.state.session_factory, ctx, token_id)
    return RedirectResponse(scoped_url(request, "workspace_api_tokens"), status_code=303)
