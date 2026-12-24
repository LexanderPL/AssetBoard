from __future__ import annotations

import ipaddress
import mimetypes
import os
from collections.abc import AsyncIterator, Callable, Mapping
from contextlib import asynccontextmanager
from functools import partial
from importlib.metadata import version
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, Request
from fastapi.exception_handlers import http_exception_handler
from fastapi.staticfiles import StaticFiles
from sqlalchemy.orm import Session, sessionmaker
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.responses import JSONResponse, PlainTextResponse, Response

from assetboard.branding import APP_NAME, CLI_NAME
from assetboard.clock import Clock
from assetboard.config import Settings
from assetboard.db.engine import create_database_engine, database_is_ready
from assetboard.db.migrate import current_revisions, schema_state, upgrade_database
from assetboard.db.repositories import NotFound
from assetboard.i18n import gettext
from assetboard.logging import configure_logging
from assetboard.middleware import (
    LocaleMiddleware,
    RequestBodyLimitMiddleware,
    RequestIdMiddleware,
    SecurityHeadersMiddleware,
    add_security_headers,
    route_path,
)
from assetboard.notify_apprise import AppriseNotifier
from assetboard.recurring_jobs import RecurringJobs
from assetboard.services.account_email import (
    prune_email_tokens_with_factory,
    resolve_mail_request,
)
from assetboard.services.admin_users import NotInstanceAdmin
from assetboard.services.auth import (
    derive_subkey,
    prepare_dummy_hash,
    setup_is_open,
    setup_token_at_startup,
)
from assetboard.services.backups import sqlite_database_path
from assetboard.services.context import (
    DemoRestricted,
    NoWorkspace,
    PermissionDenied,
    TwoFactorRequired,
    WorkspaceNotAvailable,
)
from assetboard.services.demo_mode import (
    disable_demo_instance,
    ensure_demo_instance,
    record_demo_error,
    reset_demo_instance,
)
from assetboard.services.hash_gate import HashGate, HashGateBusy
from assetboard.services.import_csv import default_import_adapters
from assetboard.services.imports import ImportAdapter, ImportAdapterRegistry
from assetboard.services.instance_settings import workspace_creation_allowed
from assetboard.services.loan_links import register_loan_resolvers
from assetboard.services.mail import Mailer, MailOutbox, SmtpMailer
from assetboard.services.months import MonthClosed
from assetboard.services.notify import Notifier
from assetboard.services.oidc import OidcClient, UrllibTransport
from assetboard.services.oidc_flow import ConsumedStates
from assetboard.services.portfolio_links import register_portfolio_resolvers
from assetboard.services.providers.registry import build_provider_runtime
from assetboard.services.proxy_auth import RecentKeys
from assetboard.services.update_check import GitHubReleaseSource
from assetboard.web.account_routes import router as account_router
from assetboard.web.admin_routes import router as admin_router
from assetboard.web.api_routes import api_router
from assetboard.web.api_token_routes import router as api_token_router
from assetboard.web.audit_routes import router as audit_router
from assetboard.web.auth_routes import router as auth_router
from assetboard.web.backup_routes import router as backup_router
from assetboard.web.category_routes import router as category_router
from assetboard.web.context import load_workspace_nav
from assetboard.web.dashboard_routes import router as dashboard_router
from assetboard.web.email_routes import router as email_router
from assetboard.web.errors import BUSY_RETRY_AFTER, add_error_response_headers, error_response
from assetboard.web.errors import is_htmx_fragment_request as _is_htmx_fragment_request
from assetboard.web.fire_routes import router as fire_router
from assetboard.web.gate import AccessGateMiddleware, OriginCheckMiddleware
from assetboard.web.income_routes import router as income_router
from assetboard.web.investment_routes import router as investment_router
from assetboard.web.investment_transaction_routes import (
    router as investment_transaction_router,
)
from assetboard.web.invite_routes import router as invite_router
from assetboard.web.loan_routes import router as loan_router
from assetboard.web.month_routes import MONTH_CLOSED_MESSAGE, MONTH_CLOSED_TITLE
from assetboard.web.month_routes import router as month_router
from assetboard.web.networth_history_routes import router as networth_history_router
from assetboard.web.networth_routes import router as networth_router
from assetboard.web.notification_routes import router as notification_router
from assetboard.web.oidc_routes import router as oidc_router
from assetboard.web.performance_routes import router as performance_router
from assetboard.web.plan_routes import router as plan_router
from assetboard.web.portfolio_routes import router as portfolio_router
from assetboard.web.provider_routes import router as provider_router
from assetboard.web.proxy_routes import router as proxy_router
from assetboard.web.pwa_routes import router as pwa_router
from assetboard.web.rendering import render_template
from assetboard.web.report_routes import router as report_router
from assetboard.web.routes import router as web_router
from assetboard.web.scheduled_routes import router as scheduled_router
from assetboard.web.security import CsrfFailed, web_session
from assetboard.web.tax_routes import router as tax_router
from assetboard.web.totp_routes import router as totp_router
from assetboard.web.transaction_list_routes import router as transaction_list_router
from assetboard.web.transaction_routes import router as transaction_router
from assetboard.web.transactions_page_routes import router as transactions_page_router
from assetboard.web.upcoming_routes import router as upcoming_router
from assetboard.web.workspace_routes import router as workspace_router

# Short lock wait for the best-effort session activity write; a busy database skips it.
TOUCH_BUSY_TIMEOUT_MS = 250
SCHEMA_READINESS = {"behind": "schema_outdated", "ahead": "schema_newer"}

DatabaseChecker = Callable[[], bool]


def _is_loopback(host: str | None) -> bool:
    if host is None or host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host.strip("[]")).is_loopback
    except ValueError:
        return False


def _worker_count() -> int:
    """Uvicorn's ``WEB_CONCURRENCY`` default for ``--workers``; the only cheap signal."""
    try:
        return int(os.environ.get("WEB_CONCURRENCY", "1"))
    except ValueError:
        return 1


def create_app(
    settings: Settings | None = None,
    *,
    database_checker: DatabaseChecker | None = None,
    mailer: Mailer | None = None,
    mail_delay: Callable[[], float] | None = None,
    notifier: Notifier | None = None,
    import_adapters: Mapping[str, ImportAdapter] | None = None,
) -> FastAPI:
    settings = settings or Settings()
    register_portfolio_resolvers()
    register_loan_resolvers()
    logger = configure_logging(settings.log_level, settings.log_format)
    settings.ensure_data_dir_writable()
    if settings.allow_registration is False:
        logger.warning(
            "ALLOW_REGISTRATION is no longer used and is ignored: open registration is an "
            "instance setting (Instance settings); remove the variable"
        )
    if settings.proxy_auth_enabled:
        # Accepted by validation (at most /24 or /64), but every address in it can sign in as
        # anyone through the identity headers (ADR-0015).
        for network in settings.wide_trusted_proxies():
            logger.warning(
                "TRUSTED_PROXIES entry %s covers more than one address; with proxy "
                "authentication every host in it can sign in as anyone. Prefer the proxy's own "
                "address.",
                network,
            )
    else:
        # No identity headers involved, but forwarded addresses are still trusted from every
        # host in the range: one reachable host there can bypass per-address throttles and
        # poison audit address prefixes (SEC-06).
        for network in settings.broad_trusted_proxies():
            logger.warning(
                "TRUSTED_PROXIES entry %s is wider than IPv4 /24 or IPv6 /64; every host in it "
                "can spoof its forwarded address and bypass per-address throttles. List only "
                "the reverse proxy's own address.",
                network,
            )
    # SECRET_KEY, or the key generated once and persisted under DATA_DIR. Only purpose-specific
    # subkeys leave this function; a restart reads the same file, so tokens stay valid.
    secret_key = settings.ensure_secret_key()
    database_url = settings.database_url
    if database_url is None:
        raise ValueError("DATABASE_URL was not configured")
    clock = Clock()
    engine = create_database_engine(database_url)
    touch_engine = create_database_engine(database_url, busy_timeout_ms=TOUCH_BUSY_TIMEOUT_MS)
    session_factory = sessionmaker(
        engine, class_=Session, info={"clock": clock}, expire_on_commit=False
    )
    touch_factory = sessionmaker(
        touch_engine, class_=Session, info={"clock": clock}, expire_on_commit=False
    )
    checker = database_checker or (lambda: database_is_ready(engine))
    # Keys the address hashes in mail logs (ADR-0017), from the ensured secret key.
    mail_log_key = derive_subkey(secret_key, "mail-address-log")
    # Outgoing mail (ADR-0017): None without SMTP_HOST; tests pass a fake mailer.
    # Requests hand registration and reset work to the outbox; ``mail_delay`` replaces the
    # random 0.5-3 s wait in tests.
    outbox = (
        MailOutbox(
            mailer or SmtpMailer(settings),
            settings,
            clock,
            logger,
            resolver=partial(
                resolve_mail_request, session_factory, settings, clock, log_key=mail_log_key
            ),
            delay=mail_delay,
        )
        if settings.mail_enabled
        else None
    )
    if (
        settings.mail_enabled
        and settings.smtp_security == "none"
        and not _is_loopback(settings.smtp_host)
    ):
        logger.warning(
            "SMTP_SECURITY=none sends email unencrypted to %s; use starttls or tls unless the "
            "server is on this host or a trusted network",
            settings.smtp_host,
        )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if settings.demo_enabled:
            logger.warning(
                "DEMO_ENABLED is on: anyone who can reach this instance can sign in to the "
                "shared %s demo workspace without a password; turn it off before exposing "
                "real data",
                APP_NAME,
            )
        provider_runtime = build_provider_runtime(
            settings,
            app.state.clock,
            http=getattr(app.state, "provider_http", None),
        )
        app.state.provider_runtime = provider_runtime
        recurring_jobs = RecurringJobs(
            session_factory,
            settings,
            lambda: app.state.clock,
            logger,
            notifier=lambda: app.state.notifier,
            release_source=lambda: app.state.release_source,
            provider_runtime=provider_runtime,
            backup_enabled=sqlite_database_path(settings) is not None,
        )
        app.state.recurring_jobs = recurring_jobs
        try:
            if outbox is not None:
                outbox.start()
            # Decided once per process start; a restart picks up an upgraded database.
            state = schema_state(settings)
            if state == "behind" and settings.auto_migrate:
                before = current_revisions(settings)
                upgrade_database(settings)
                state = "current"
                # One line, so an operator can see that the upgrade happened (and from where).
                logger.info(
                    "database migrations applied at startup: %s -> %s",
                    ",".join(before) or "empty",
                    ",".join(current_revisions(settings)),
                )
            app.state.schema_state = state
            if state == "current":
                with session_factory() as session:
                    setup_open = setup_is_open(session)
                app.state.setup_token = setup_token_at_startup(
                    settings, setup_open=setup_open, logger=logger
                )
                await run_in_threadpool(prune_email_tokens_with_factory, session_factory, clock)
                if settings.demo_enabled:
                    try:
                        status = await run_in_threadpool(
                            ensure_demo_instance,
                            session_factory,
                            settings,
                            app.state.clock,
                            settings.data_dir,
                        )
                        if status.reset_due:
                            reset = await run_in_threadpool(
                                reset_demo_instance,
                                session_factory,
                                settings,
                                app.state.clock,
                                settings.data_dir,
                                reason="startup",
                            )
                            app.state.demo_ready = reset.ok
                        else:
                            app.state.demo_ready = True
                    except Exception as exc:  # noqa: BLE001 - demo mode never blocks startup
                        logger.error(
                            "demo_bootstrap_failed exception_type=%s",
                            type(exc).__name__,
                        )
                        await run_in_threadpool(record_demo_error, session_factory, exc)
                        app.state.demo_ready = False
                else:
                    try:
                        await run_in_threadpool(disable_demo_instance, session_factory)
                    except Exception as exc:  # noqa: BLE001 - only a stale demo state
                        logger.warning(
                            "demo_disable_failed exception_type=%s",
                            type(exc).__name__,
                        )
            elif state == "behind":
                logger.warning(
                    "database schema is behind this version and AUTO_MIGRATE is off; "
                    "run '%s migrate', then restart",
                    CLI_NAME,
                )
            else:
                logger.error("database schema is newer than this version of %s", APP_NAME)
            # Unknown-user logins verify against this; compute it once, before any request.
            await run_in_threadpool(prepare_dummy_hash)
            if state == "current" and settings.scheduler_enabled:
                if _worker_count() > 1:
                    logger.warning(
                        "WEB_CONCURRENCY is above 1: run a single worker; scheduled jobs and "
                        "some caches live in the process"
                    )
                recurring_jobs.start()
            yield
        finally:
            if outbox is not None:
                await run_in_threadpool(outbox.stop)
            await run_in_threadpool(recurring_jobs.stop)
            engine.dispose()
            touch_engine.dispose()

    app = FastAPI(
        title=APP_NAME,
        version=version("assetboard"),
        lifespan=lifespan,
        # The API router exposes its own schema, without HTML routes or external assets.
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        # Every signed-in page gets the workspace nav in its sidebar (base.html).
        dependencies=[Depends(load_workspace_nav)],
    )
    app.state.settings = settings
    app.state.app_name = APP_NAME
    app.state.logger = logger
    app.state.database_engine = engine
    app.state.clock = clock
    app.state.provider_http = None
    app.state.session_factory = session_factory
    app.state.touch_factory = touch_factory
    app.state.schema_state = None  # decided in the lifespan
    app.state.demo_ready = False  # set by the lifespan after the demo bootstrap
    app.state.csrf_key = derive_subkey(secret_key, "csrf")
    app.state.hash_gate = HashGate(settings.auth_max_concurrent_hashes)
    # OIDC (ADR-0014): None when not configured; tests replace the transport with a fake.
    app.state.oidc = (
        OidcClient(settings, UrllibTransport(), clock) if settings.oidc_enabled else None
    )
    app.state.oidc_flow_key = derive_subkey(secret_key, "oidc-flow")
    app.state.oidc_link_key = derive_subkey(secret_key, "oidc-link")
    app.state.oidc_consumed_states = ConsumedStates()
    # Proxy authentication (ADR-0015): repeated warnings and audited refusals are limited.
    app.state.proxy_spoof_warnings = RecentKeys()
    app.state.proxy_audits = RecentKeys()
    app.state.setup_token = None
    app.state.import_adapters = ImportAdapterRegistry(
        import_adapters if import_adapters is not None else default_import_adapters()
    )
    app.state.mail_outbox = outbox
    # Reminder delivery (ADR-0021); tests replace it with a fake that never uses the network.
    app.state.notifier = notifier or AppriseNotifier(settings.notification_timeout_seconds)
    # Opt-in update check (ADR-0023); tests replace it with a fake that never uses the network.
    app.state.release_source = GitHubReleaseSource()
    app.state.mail_log_key = mail_log_key
    app.state.database_checker = checker
    # Added innermost first; see ADR-0012 for the resulting order. The body limit sits inside
    # the request-id, locale and security-header layers so its own 413 response carries the
    # same headers (and request id) as every other response.
    app.add_middleware(AccessGateMiddleware)
    app.add_middleware(
        RequestBodyLimitMiddleware,
        max_request_bytes=settings.max_request_bytes,
        import_max_upload_bytes=settings.import_max_upload_bytes,
    )
    app.add_middleware(OriginCheckMiddleware)
    app.add_middleware(RequestIdMiddleware, logger=logger)
    app.add_middleware(LocaleMiddleware, default_locale=settings.default_locale)
    app.add_middleware(
        SecurityHeadersMiddleware, https=settings.base_url.lower().startswith("https://")
    )
    static_directory = Path(__file__).parent / "static"
    # The favicon is an SVG; do not depend on the host's mime.types knowing the extension.
    mimetypes.add_type("image/svg+xml", ".svg")
    app.mount("/static", StaticFiles(directory=static_directory), name="static")
    app.include_router(api_router)
    app.include_router(api_token_router)
    app.include_router(pwa_router)
    app.include_router(web_router)
    app.include_router(dashboard_router)
    app.include_router(scheduled_router)
    app.include_router(upcoming_router)
    app.include_router(tax_router)
    app.include_router(income_router)
    app.include_router(loan_router)
    app.include_router(fire_router)
    app.include_router(notification_router)
    app.include_router(auth_router)
    app.include_router(backup_router)
    app.include_router(email_router)
    app.include_router(totp_router)
    app.include_router(account_router)
    app.include_router(admin_router)
    app.include_router(audit_router)
    app.include_router(workspace_router)
    app.include_router(category_router)
    app.include_router(investment_router)
    app.include_router(portfolio_router)
    app.include_router(performance_router)
    app.include_router(provider_router)
    app.include_router(investment_transaction_router)
    app.include_router(networth_router)
    app.include_router(networth_history_router)
    app.include_router(month_router)
    app.include_router(plan_router)
    app.include_router(transaction_router)
    app.include_router(transaction_list_router)
    app.include_router(transactions_page_router)
    app.include_router(report_router)
    app.include_router(invite_router)
    app.include_router(oidc_router)
    app.include_router(proxy_router)

    @app.exception_handler(CsrfFailed)
    async def handle_csrf_failure(request: Request, _exc: CsrfFailed) -> Response:
        locale = request.state.locale
        return error_response(
            request,
            403,
            gettext("Form expired", locale),
            gettext("This form has expired. Reload the page and try again.", locale),
        )

    @app.exception_handler(HashGateBusy)
    async def handle_busy(request: Request, _exc: HashGateBusy) -> Response:
        locale = request.state.locale
        return error_response(
            request,
            503,
            gettext("Busy", locale),
            gettext("The server is busy. Try again in a few seconds.", locale),
            headers={"Retry-After": BUSY_RETRY_AFTER},
        )

    @app.exception_handler(NoWorkspace)
    async def handle_no_workspace(request: Request, _exc: NoWorkspace) -> Response:
        locale = request.state.locale
        title = gettext("No workspace", locale)
        message = gettext(
            "Your account is not a member of any workspace. Ask a workspace owner to invite you.",
            locale,
        )
        if _is_htmx_fragment_request(request):
            return error_response(request, 403, title, message)
        # The page offers "Create workspace" when this account may create one (pre-release A).
        signed_in = web_session(request)

        def allowed() -> bool:
            if signed_in is None or signed_in.is_demo:
                return False
            with app.state.session_factory() as session:
                return workspace_creation_allowed(
                    session, is_instance_admin=signed_in.is_instance_admin
                )

        response = render_template(
            request,
            "errors/no_workspace.html",
            context={
                "app_name": APP_NAME,
                "title": title,
                "message": message,
                "status_code": 403,
                "can_create_workspace": await run_in_threadpool(allowed),
            },
            status_code=403,
        )
        add_error_response_headers(response, is_fragment=False)
        return response

    @app.exception_handler(TwoFactorRequired)
    async def handle_two_factor_required(request: Request, _exc: Exception) -> Response:
        target = request.url_for("account_totp").path
        if _is_htmx_fragment_request(request):
            return Response(status_code=204, headers={"HX-Redirect": target})
        return Response(status_code=303, headers={"Location": target})

    @app.exception_handler(DemoRestricted)
    async def handle_demo_restricted(request: Request, _exc: DemoRestricted) -> Response:
        locale = request.state.locale
        return error_response(
            request,
            403,
            gettext("Demo workspace", locale),
            gettext("This action is not available in the demo workspace.", locale),
        )

    @app.exception_handler(PermissionDenied)
    @app.exception_handler(NotInstanceAdmin)
    async def handle_permission_denied(request: Request, _exc: Exception) -> Response:
        locale = request.state.locale
        return error_response(
            request,
            403,
            gettext("Access denied", locale),
            gettext("You do not have permission to view this page.", locale),
        )

    # Safety net (F2.5): a write refused because its month is closed, when the route did not
    # handle it itself.
    @app.exception_handler(MonthClosed)
    async def handle_month_closed(request: Request, _exc: MonthClosed) -> Response:
        locale = request.state.locale
        return error_response(
            request,
            409,
            gettext(MONTH_CLOSED_TITLE, locale),
            gettext(MONTH_CLOSED_MESSAGE, locale),
        )

    # A row of another workspace looks exactly like a missing one: same 404, no workspace hint.
    @app.exception_handler(NotFound)
    @app.exception_handler(WorkspaceNotAvailable)
    async def handle_not_found(request: Request, _exc: Exception) -> Response:
        locale = request.state.locale
        return error_response(
            request,
            404,
            gettext("Page not found", locale),
            gettext("The page you requested could not be found.", locale),
        )

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_error(request: Request, exc: StarletteHTTPException) -> Any:
        if route_path(request.scope).startswith("/api/") or exc.status_code not in {403, 404}:
            return await http_exception_handler(request, exc)
        locale = getattr(request.state, "locale", settings.default_locale)
        if exc.status_code == 403:
            title = gettext("Access denied", locale)
            message = gettext("You do not have permission to view this page.", locale)
        else:
            title = gettext("Page not found", locale)
            message = gettext("The page you requested could not be found.", locale)
        return error_response(request, exc.status_code, title, message, headers=exc.headers)

    @app.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, exc: Exception) -> Any:
        request_id = getattr(request.state, "request_id", "unknown")
        if route_path(request.scope).startswith("/api/"):
            logger.error(
                "unhandled_api_error request_id=%s exception_type=%s",
                request_id,
                type(exc).__name__,
            )
            response = JSONResponse(
                {"detail": "internal_error"},
                status_code=500,
                headers={"x-request-id": request_id, "Cache-Control": "no-store"},
            )
            add_security_headers(response)
            return response
        logger.error(
            "unhandled_request_error request_id=%s exception_type=%s",
            request_id,
            type(exc).__name__,
            exc_info=True,
        )
        locale = getattr(request.state, "locale", settings.default_locale)
        title = gettext("Something went wrong", locale)
        message = gettext("An unexpected error occurred. Please try again.", locale)
        is_fragment = _is_htmx_fragment_request(request)
        try:
            template_name = "errors/fragment.html" if is_fragment else "errors/page.html"
            response = render_template(
                request,
                template_name,
                context={
                    "app_name": APP_NAME,
                    "title": title,
                    "message": message,
                    "status_code": 500,
                },
                status_code=500,
            )
        except Exception:
            response = PlainTextResponse(
                "An unexpected error occurred.",
                status_code=500,
                headers={"x-request-id": request_id},
            )
        add_error_response_headers(response, is_fragment=is_fragment)
        response.headers["x-request-id"] = request_id
        add_security_headers(response)
        return response

    @app.get("/healthz")
    async def healthz(request: Request) -> Any:
        return {"status": "ok", "request_id": request.state.request_id}

    @app.get("/readyz")
    async def readyz() -> JSONResponse:
        state = app.state.schema_state
        if state != "current":
            database = SCHEMA_READINESS.get(state, "starting")
            return JSONResponse({"status": "unavailable", "database": database}, status_code=503)
        if await run_in_threadpool(checker):
            return JSONResponse({"status": "ok", "database": "ready"})
        return JSONResponse(
            {"status": "unavailable", "database": "unavailable"},
            status_code=503,
        )

    return app
