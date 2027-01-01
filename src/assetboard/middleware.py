from __future__ import annotations

import logging
import re
import uuid
from collections.abc import Sequence
from time import perf_counter
from typing import Any, cast

from starlette.responses import Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from assetboard.i18n.locale import resolve_locale

_REQUEST_ID_PATTERN = re.compile(r"[A-Za-z0-9._:-]{1,128}\Z")
SECURITY_HEADERS = {
    "content-security-policy": (
        "default-src 'self'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'; "
        "object-src 'none'; script-src 'self'; worker-src 'self'; style-src 'self'; "
        "img-src 'self' data:; font-src 'self'; connect-src 'self'"
    ),
    "permissions-policy": "camera=(), geolocation=(), microphone=(), payment=(), usb=()",
    "x-content-type-options": "nosniff",
    "referrer-policy": "strict-origin-when-cross-origin",
    "x-frame-options": "DENY",
}
# HSTS is added only when BASE_URL says the public endpoint is HTTPS. Adding it on a plain-HTTP
# development instance would make the browser refuse later HTTP visits for a year.
HSTS_HEADER = "strict-transport-security"
HSTS_VALUE = "max-age=31536000"
_SECURITY_HEADER_NAMES = frozenset(
    name.encode("ascii") for name in (*SECURITY_HEADERS, HSTS_HEADER)
)
# Pages whose URL can carry a secret send no Referer to other sites (ADR-0013): invitation pages
# (``/invite/<token>``), and sign-in and registration, whose ``next`` may be ``/invite/<token>``.
# "same-origin", not "no-referrer": under "no-referrer" browsers send ``Origin: null`` on form
# POSTs, which the Origin check (rightly) refuses.
# Registration and password reset links (``/register/complete/<token>``,
# ``/password/reset/<token>``, ADR-0017) and notification email confirmation carry a secret
# the same way.
SAME_ORIGIN_REFERRER_PREFIXES = ("/invite/", "/register/complete/", "/password/reset/")
SAME_ORIGIN_REFERRER_PATHS = frozenset(
    {
        "/login",
        "/register",
        "/login/link",
        "/login/local",
        "/password/forgot",
        "/notifications/verify",
    }
)
# OIDC pages (ADR-0014) have no forms, so they can send no Referer at all: the callback URL
# carries an authorization code, and the start URL may carry ``next=/invite/<token>``. The
# same holds for proxy sign-in (``/auth/proxy?next=…`` and its pages, ADR-0015).
NO_REFERRER_PREFIXES = ("/auth/oidc/", "/auth/proxy")
_PATH_TOKEN = re.compile(r"(/invite/|/register/complete/|/password/reset/)[^/?#]+")
# C0 and C1 controls plus the Unicode line/paragraph separators. A decoded ``%0a`` or ESC
# sequence must never start a new physical line or drive a terminal (SEC-03).
_CONTROL_CHARACTERS = re.compile("[\x00-\x1f\x7f-\x9f\u2028\u2029]")
# The TCP peer's address (or None), recorded by ``PeerMiddleware`` before forwarded headers are
# applied. Proxy authentication trusts only this value (ADR-0015).
PEER_SCOPE_KEY = "assetboard.peer"


class RequestBodyLimitMiddleware:
    """Reject oversized request bodies without accumulating their contents."""

    def __init__(
        self,
        app: ASGIApp,
        *,
        max_request_bytes: int,
        import_max_upload_bytes: int,
        import_path: str = "/workspace/data/import",
    ) -> None:
        self.app = app
        self.max_request_bytes = max_request_bytes
        self.import_max_upload_bytes = import_max_upload_bytes
        self.import_path = import_path

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        limit = self.max_request_bytes
        path = route_path(scope)
        if scope.get("method") == "POST" and path == self.import_path:
            limit = self.import_max_upload_bytes

        for name, value in scope.get("headers", []):
            if name.lower() == b"content-length":
                try:
                    declared_size = int(value)
                except ValueError:
                    continue
                if declared_size > limit:
                    await self._too_large(send, json_api=path.startswith("/api/"))
                    return

        received = 0
        oversized = False
        response_started = False

        async def limited_receive() -> Message:
            nonlocal received, oversized
            if oversized:
                return {"type": "http.request", "body": b"", "more_body": False}
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > limit:
                    oversized = True
                    return {"type": "http.disconnect"}
            return message

        async def limited_send(message: Message) -> None:
            nonlocal response_started
            if oversized:
                return
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, limited_receive, limited_send)
        except Exception:
            if not oversized:
                raise
        if oversized and not response_started:
            await self._too_large(send, json_api=path.startswith("/api/"))

    @staticmethod
    async def _too_large(send: Send, *, json_api: bool) -> None:
        body = (
            b'{"detail":"body_too_large"}'
            if json_api
            else b"Request body exceeds the allowed size."
        )
        content_type = b"application/json" if json_api else b"text/plain; charset=utf-8"
        await send(
            {
                "type": "http.response.start",
                "status": 413,
                "headers": [
                    (b"content-type", content_type),
                    (b"content-length", str(len(body)).encode("ascii")),
                    (b"cache-control", b"no-store"),
                    (b"x-content-type-options", b"nosniff"),
                    (b"content-security-policy", b"default-src 'none'"),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body})


def redact_path(path: str) -> str:
    """The request path as logged: invitation, registration and reset tokens are replaced
    with ``[redacted]``, and control characters (including a decoded newline or ESC) become
    printable ``\\xNN``/``\\uNNNN`` escapes so one request stays on one log line."""
    redacted = _PATH_TOKEN.sub(r"\1[redacted]", path)
    return _CONTROL_CHARACTERS.sub(
        lambda match: (
            f"\\x{ord(match.group()):02x}"
            if ord(match.group()) <= 0xFF
            else f"\\u{ord(match.group()):04x}"
        ),
        redacted,
    )


def route_path(scope: Scope) -> str:
    """The request path without the ASGI ``root_path`` (for matching app routes)."""
    path: str = scope.get("path", "")
    root_path: str = scope.get("root_path", "")
    if root_path and path.startswith(root_path):
        path = path[len(root_path) :] or "/"
    return path


class RequestIdMiddleware:
    def __init__(self, app: ASGIApp, logger: logging.Logger) -> None:
        self.app = app
        self.logger = logger

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request_id = self._request_id(scope)
        scope.setdefault("state", {})["request_id"] = request_id
        started_at = perf_counter()
        status_code = 500
        logged = False

        def log_request() -> None:
            nonlocal logged
            if logged:
                return
            logged = True
            if scope.get("path") == "/healthz":
                if status_code == 200:
                    return
                log_level = logging.WARNING
            else:
                log_level = logging.INFO
            duration_ms = (perf_counter() - started_at) * 1000
            # Only the path is logged, never the query string (it may carry ``next=/invite/…``).
            logged_path = redact_path(scope.get("path", ""))
            self.logger.log(
                log_level,
                "request_complete method=%s path=%s status_code=%d duration_ms=%.3f",
                scope.get("method", ""),
                logged_path,
                status_code,
                duration_ms,
                extra={
                    "request_id": request_id,
                    "method": scope.get("method", ""),
                    "path": logged_path,
                    "status_code": status_code,
                    "duration_ms": duration_ms,
                },
            )

        async def send_with_request_id(message: Message) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = message["status"]
                headers = [
                    (name, value)
                    for name, value in message.get("headers", [])
                    if name.lower() != b"x-request-id"
                ]
                headers.append((b"x-request-id", request_id.encode("ascii")))
                message = {**message, "headers": headers}

            await send(message)
            if message["type"] == "http.response.body" and not message.get("more_body", False):
                log_request()

        try:
            await self.app(scope, receive, send_with_request_id)
        except Exception:
            log_request()
            raise

    @staticmethod
    def _request_id(scope: Scope) -> str:
        for name, value in scope.get("headers", []):
            if name.lower() == b"x-request-id":
                try:
                    candidate = value.decode("ascii")
                except UnicodeDecodeError:
                    break
                if _REQUEST_ID_PATTERN.fullmatch(candidate):
                    return candidate
                break
        return str(uuid.uuid4())


class LocaleMiddleware:
    def __init__(self, app: ASGIApp, default_locale: str) -> None:
        self.app = app
        self.default_locale = default_locale

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            headers = dict(scope.get("headers", []))
            accept_language = headers.get(b"accept-language", b"").decode("latin-1")
            state = scope.setdefault("state", {})
            state["locale"] = resolve_locale(
                user_locale=state.get("user_locale"),
                workspace_locale=state.get("workspace_locale"),
                accept_language=accept_language,
                default_locale=self.default_locale,
            )
        await self.app(scope, receive, send)


class SecurityHeadersMiddleware:
    def __init__(self, app: ASGIApp, *, https: bool = False) -> None:
        self.app = app
        self.https = https

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = dict(SECURITY_HEADERS)
        if self.https:
            headers[HSTS_HEADER] = HSTS_VALUE

        async def send_with_security_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                response_headers = [
                    (name, value)
                    for name, value in message.get("headers", [])
                    if name.lower() not in _SECURITY_HEADER_NAMES
                ]
                response_headers.extend(
                    (key.encode("ascii"), value.encode("ascii")) for key, value in headers.items()
                )
                path = route_path(scope)
                policy: bytes | None = None
                if path.startswith(NO_REFERRER_PREFIXES):
                    policy = b"no-referrer"
                elif path in SAME_ORIGIN_REFERRER_PATHS or path.startswith(
                    SAME_ORIGIN_REFERRER_PREFIXES
                ):
                    policy = b"same-origin"
                if policy is not None:
                    response_headers = [
                        (name, policy if name == b"referrer-policy" else value)
                        for name, value in response_headers
                    ]
                if not scope.get("path", "").startswith("/static/"):
                    response_headers = [
                        (name, value)
                        for name, value in response_headers
                        if name.lower() != b"cache-control"
                    ]
                    response_headers.append((b"cache-control", b"no-store"))
                    vary = next(
                        (value for name, value in response_headers if name.lower() == b"vary"),
                        b"",
                    )
                    vary_values = [value.strip() for value in vary.split(b",") if value.strip()]
                    if b"accept-language" not in {value.lower() for value in vary_values}:
                        vary_values.append(b"Accept-Language")
                    response_headers = [
                        (name, value) for name, value in response_headers if name.lower() != b"vary"
                    ]
                    response_headers.append((b"vary", b", ".join(vary_values)))
                message = {**message, "headers": response_headers}
            await send(message)

        await self.app(scope, receive, send_with_security_headers)


def add_security_headers(response: Response) -> None:
    headers = response.headers
    for name, value in SECURITY_HEADERS.items():
        headers[name] = value


class PeerMiddleware:
    """Outermost wrapper used by ``serve``: record the TCP peer, then apply forwarded headers.

    Forwarded headers are handled by uvicorn's own ``ProxyHeadersMiddleware`` with the same
    ``TRUSTED_PROXIES`` string ``serve`` used to pass to uvicorn, so ``request.client`` and the
    scheme behave as before (ADR-0012). The difference is that the peer survives the rewrite
    under ``PEER_SCOPE_KEY``; uvicorn itself then runs with ``proxy_headers=False``.
    """

    def __init__(self, app: ASGIApp, trusted_proxies: Sequence[str]) -> None:
        self.app = app
        self._forwarded = app
        if trusted_proxies:
            # uvicorn and Starlette spell the same ASGI types differently.
            wrapped = ProxyHeadersMiddleware(
                cast(Any, app), trusted_hosts=",".join(trusted_proxies)
            )
            self._forwarded = cast(ASGIApp, wrapped)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] in {"http", "websocket"}:
            client = scope.get("client")
            scope[PEER_SCOPE_KEY] = client[0] if client else None
        await self._forwarded(scope, receive, send)
