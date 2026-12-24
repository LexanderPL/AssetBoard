"""Workspace switcher, workspace settings and members pages (F1.2 part B1), creating a
workspace (pre-release A: ``/workspaces/new``, for any signed-in account while allowed), and
deleting the current one (``/workspace/delete``, owners, ADR-0020).

Every state-changing route is protected by the router-level ``require_csrf`` dependency.
Authorization happens in ``services.workspaces`` (owners only); routes only map outcomes to
pages. Successful writes redirect (303) back to the page they came from.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from functools import partial
from tempfile import SpooledTemporaryFile
from typing import Annotated, Any, Literal, cast
from urllib.parse import quote, urlencode
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from starlette.concurrency import run_in_threadpool
from starlette.responses import RedirectResponse, Response

from assetboard.db.engine import run_immediate
from assetboard.domain.identity import MAX_EMAIL_LENGTH
from assetboard.domain.import_csv import TEMPLATE_FILES
from assetboard.domain.instruments import TYPE_LABELS, InstrumentType
from assetboard.domain.workspace_appearance import WorkspaceAccent
from assetboard.i18n import gettext, ngettext
from assetboard.i18n.dates import format_day
from assetboard.services import taxes
from assetboard.services.archive import export_workspace, restore_available
from assetboard.services.archive_secrets import InvalidPassphrase
from assetboard.services.context import (
    DemoRestricted,
    Role,
    WorkspaceNotAvailable,
    require_role,
    select_workspace,
)
from assetboard.services.import_csv import mapping_category_options, mapping_instrument_options
from assetboard.services.imports import (
    ImportClosedMonths,
    ImportConfirmationRequired,
    ImportError,
    ImportMappingInvalid,
    ImportRefused,
    ImportRestoreRequiresArchive,
    ImportRestoreRollbackBlocked,
    ImportRestoreUnavailable,
    ImportRollbackOversell,
    ImportSecretsPassphraseInvalid,
    ImportSecretsPassphraseRequired,
    ImportUnavailable,
    apply_import,
    cancel_import,
    close_imported_months,
    get_import_batch,
    list_import_batches,
    plan_import,
    preview_rollback_import,
    report_errors_csv,
    report_message,
    rollback_import,
    update_import_preview,
    upload_import,
)
from assetboard.services.instance_settings import workspace_creation_allowed
from assetboard.services.workspaces import (
    DEFAULT_INVITATION_EXPIRY_DAYS,
    INVITATION_EXPIRY_DAYS,
    MAX_PENDING_INVITATIONS,
    MAX_WORKSPACE_NAME_LENGTH,
    CreatedInvitation,
    InvalidInvitation,
    InvalidWorkspaceSettings,
    MembersSummary,
    TooManyInvitations,
    WorkspaceChanged,
    WorkspaceCreationDisabled,
    WorkspaceError,
    WorkspaceNameMismatch,
    WorkspaceSettings,
    change_role,
    create_invitation,
    create_own_workspace,
    delete_workspace,
    deletion_preview,
    leave_workspace,
    list_invitations,
    list_members,
    members_summary,
    remove_member,
    revoke_invitation,
    transfer_ownership,
    update_settings,
    workspace_settings,
)
from assetboard.web.context import CurrentContext
from assetboard.web.exports import EXPORT_SPOOL_BYTES, SpoolResponse
from assetboard.web.rendering import render_template
from assetboard.web.security import require_csrf, web_session
from assetboard.web.workspace_forms import workspace_form_options

router = APIRouter(dependencies=[Depends(require_csrf)])

FormStr = Annotated[str, Form()]
UploadFileField = Annotated[UploadFile, File(...)]


def _(message: str) -> str:
    """Marks a message for extraction; it is translated when rendered."""
    return message


SETTINGS_ERRORS = {
    "invalid_workspace_name": _("Enter a workspace name of 1 to 120 characters."),
    "invalid_base_currency": _("Choose a supported currency."),
    "base_currency_locked": _("The base currency cannot change: amounts are already stored in it."),
    "invalid_country_code": _("Choose a country from the list."),
    "country_without_holidays": _(
        "Holiday data is not available for this country, and recurring items adjust dates to "
        "working days. Change those items to keep their dates, or choose another country."
    ),
    "invalid_timezone": _("Choose a time zone from the list."),
    "invalid_locale": _("Choose a supported language."),
    "own_two_factor_required": _(
        "Enable two-factor authentication for your own account and sign in with it before "
        "requiring it for this workspace; otherwise you would lock yourself out."
    ),
    "invalid_upcoming_days": _("Enter a number of days from 1 to 365, or leave it empty."),
    "invalid_cost_basis": _("Choose average cost or FIFO."),
    "invalid_workspace_accent": _("Choose a workspace accent from the list."),
}
WORKSPACE_ACCENT_LABELS = {
    WorkspaceAccent.DEFAULT: _("Blue (default)"),
    WorkspaceAccent.SLATE: _("Gray"),
    WorkspaceAccent.CORAL: _("Coral"),
    WorkspaceAccent.ORANGE: _("Orange"),
    WorkspaceAccent.AMBER: _("Gold"),
    WorkspaceAccent.LEAF: _("Leaf green"),
    WorkspaceAccent.SKY: _("Sky blue"),
    WorkspaceAccent.INDIGO: _("Lavender"),
    WorkspaceAccent.BERRY: _("Orchid"),
    WorkspaceAccent.TEAL: _("Aqua"),
}
MEMBER_ERRORS = {
    "last_owner": _("A workspace needs at least one owner. Make another member an owner first."),
    "invalid_ownership_recipient": _("Choose another active member."),
    "self_removal": _("You cannot remove yourself from the workspace."),
}
INVITATION_ERRORS = {
    "invalid_email": _("Enter a valid email address."),
    "email_required": _("Enter the email address of the person you invite."),
    "invalid_expiry": _("Choose how long the link stays valid."),
    "invalid_role": _("Choose a role."),
    "too_many_invitations": _(
        "This workspace has too many pending invitations. Revoke some before creating more."
    ),
}
MEMBER_ERROR_FALLBACK = _("The change could not be made. Reload the page and try again.")
UPLOAD_TOO_LARGE = _("The upload is too large.")
IMPORT_FAILED = _("The import could not be completed. Review the report and try again.")
NO_IMPORTED_MONTHS_TO_CLOSE = _("No past imported months needed closing.")
IMPORT_NOT_AVAILABLE = _("There is no import handler available for this file yet.")
IMPORT_REFUSED = _("This archive cannot be imported into this workspace.")
IMPORT_RESTORE_NOT_EMPTY = _(
    "Restore is available only in an empty workspace (the untouched suggested categories are fine)."
)
IMPORT_RESTORE_NOT_ARCHIVE = _("Restore needs a complete workspace archive (a ZIP file).")
EXPORT_SECRETS_PASSPHRASE = _(
    "Enter a passphrase of at least 12 characters to include secrets, and repeat it."
)
EXPORT_SECRETS_OWNER = _("Only a workspace owner can include secrets in an archive.")
IMPORT_SECRETS_PASSPHRASE_REQUIRED = _(
    "This archive contains encrypted secrets. Enter its passphrase to restore them."
)
IMPORT_SECRETS_PASSPHRASE_INVALID = _(
    "The passphrase does not open this archive's secrets. Check it and try again."
)
ROLLBACK_CLOSED_MONTH = _("Rollback was refused because these months are closed: %(months)s")
ROLLBACK_RESTORE_CHANGED = _(
    "Rollback was refused because the workspace changed after the restore: %(reasons)s"
)
ROLLBACK_OVERSELL = _(
    "Rollback was refused because the remaining history for %(instrument)s would oversell on "
    "%(date)s."
)
ROLLBACK_OVERSELL_UNDATED = _("an undated transaction")
IMPORT_SETTING_LABELS = {
    "name": _("Workspace name"),
    "base_currency": _("Base currency"),
    "country_code": _("Country"),
    "timezone": _("Time zone"),
    "locale": _("Language"),
    "auto_copy_plan": _("Automatic plan copy"),
    "taxes_enabled": _("Taxes"),
    "upcoming_days": _("Upcoming window"),
    "investment_cost_basis": _("Investment cost basis"),
    "risk_target_policy": _("Risk targets"),
}
ROLE_LABELS = {
    Role.OWNER: _("Owner"),
    Role.EDITOR: _("Editor"),
    Role.VIEWER: _("Viewer"),
}
MEMBER_NOTICES = {
    "role_changed": _("Member role changed."),
    "removed": _("Member removed."),
}


def _t(request: Request, message: str) -> str:
    return gettext(message, request.state.locale)


def _import_notice(request: Request) -> str | None:
    """The notice after closing an applied merge import's past months."""
    notice = request.query_params.get("notice", "")
    if notice == "months_closed":
        raw_count = request.query_params.get("count", "")
        valid_count = raw_count.isascii() and raw_count.isdigit() and len(raw_count) <= 6
        count = int(raw_count) if valid_count else 0
        if count < 1:
            return None
        return ngettext(
            "Closed %(num)d imported month.",
            "Closed %(num)d imported months.",
            count,
            request.state.locale,
        ) % {"num": count}
    if notice == "no_months_closed":
        return _t(request, NO_IMPORTED_MONTHS_TO_CLOSE)
    if notice == "rolled_back":
        return _t(request, _("Import rolled back."))
    return None


def _import_setting_labels(request: Request) -> dict[str, str]:
    return {field: _t(request, message) for field, message in IMPORT_SETTING_LABELS.items()}


def _parse_uuid(value: str) -> UUID:
    try:
        return UUID(value)
    except ValueError:
        raise WorkspaceNotAvailable from None


def _mapping_options_from_form(
    form: Mapping[str, object], report: dict[str, Any] | None
) -> dict[str, object]:
    """Read the mapping choices posted by the report form (indexed fields, no JavaScript).

    Returns an empty mapping when the form has no mapping controls (for example the compact
    Apply button in the recent-imports list), so those requests keep the stored choices.
    """
    result: dict[str, object] = {}
    entries = (report or {}).get("mapping")
    if isinstance(entries, list) and any(str(key).startswith("mapping_action_") for key in form):
        entries_by_key = {
            (
                str(entry.get("source_id", "")),
                str(entry.get("kind", "")),
                str(entry.get("source_name_key", "")),
            ): entry
            for entry in entries
            if isinstance(entry, dict)
        }
        mapping_prefix = "mapping_action_"
        indices = sorted(
            int(str(key)[len(mapping_prefix) :])
            for key in form
            if str(key).startswith(mapping_prefix) and str(key)[len(mapping_prefix) :].isdigit()
        )
        mappings: list[dict[str, str]] = []
        for index in indices:
            source_id = str(form.get(f"mapping_source_id_{index}", ""))
            kind = str(form.get(f"mapping_kind_{index}", ""))
            source_name_key = str(form.get(f"mapping_key_{index}", ""))
            # Match the posted choice to the current report by identity, not by row position: a
            # preview in another tab may have changed the report since this form was rendered.
            entry = entries_by_key.get((source_id, kind, source_name_key))
            if entry is None:
                continue
            action = str(form.get(f"mapping_action_{index}", entry.get("action", "ignore")))
            if action not in {"map", "create", "ignore"}:
                action = "ignore"
            mappings.append(
                {
                    "source_id": source_id,
                    "kind": kind,
                    "source_name_key": source_name_key,
                    "action": action,
                    "category_id": str(form.get(f"mapping_category_{index}", "") or ""),
                    "create_name": str(
                        form.get(f"mapping_name_{index}", entry.get("create_name", "")) or ""
                    ),
                    "create_treatment": str(
                        form.get(
                            f"mapping_treatment_{index}",
                            entry.get("create_treatment", "regular"),
                        )
                        or "regular"
                    ),
                    "create_color": str(
                        form.get(f"mapping_color_{index}", entry.get("create_color", "")) or ""
                    ),
                }
            )
        result["mappings"] = mappings
        result["remember_mappings"] = str(form.get("remember_mappings", "")) in {
            "1",
            "true",
            "on",
            "yes",
        }

    instrument_entries = (report or {}).get("instrument_mapping")
    if isinstance(instrument_entries, list) and any(
        str(key).startswith("instrument_action_") for key in form
    ):
        by_key = {
            str(entry.get("source_name_key", "")): entry
            for entry in instrument_entries
            if isinstance(entry, dict)
        }
        prefix = "instrument_action_"
        indices = sorted(
            int(str(key)[len(prefix) :])
            for key in form
            if str(key).startswith(prefix) and str(key)[len(prefix) :].isdigit()
        )
        instrument_mappings: list[dict[str, str]] = []
        for index in indices:
            key = str(form.get(f"instrument_key_{index}", ""))
            entry = by_key.get(key)
            if entry is None:
                continue
            action = str(form.get(f"instrument_action_{index}", entry.get("action", "ignore")))
            if action not in {"map", "create", "ignore"}:
                action = "ignore"
            instrument_mappings.append(
                {
                    "source_name_key": key,
                    "action": action,
                    "instrument_id": str(form.get(f"instrument_id_{index}", "") or ""),
                    "create_name": str(
                        form.get(f"instrument_name_{index}", entry.get("create_name", "")) or ""
                    ),
                    "create_type": str(
                        form.get(f"instrument_type_{index}", entry.get("create_type", "")) or ""
                    ),
                    "create_unit_label": str(
                        form.get(
                            f"instrument_unit_{index}",
                            entry.get("create_unit_label", ""),
                        )
                        or ""
                    ),
                    "quote_currency": str(
                        form.get(
                            f"instrument_currency_{index}",
                            entry.get("quote_currency", ""),
                        )
                        or ""
                    ).upper(),
                }
            )
        result["instrument_mappings"] = instrument_mappings
    return result


@router.get("/workspace/data", name="workspace_data")
async def workspace_data(request: Request, ctx: CurrentContext) -> Response:
    require_role(ctx, Role.EDITOR)
    batches = await run_in_threadpool(list_import_batches, request.app.state.session_factory, ctx)
    batch_id = request.query_params.get("batch", "")
    selected = None
    if batch_id:
        try:
            selected = await run_in_threadpool(
                get_import_batch,
                request.app.state.session_factory,
                ctx,
                _parse_uuid(batch_id),
            )
        except WorkspaceNotAvailable:
            selected = None
    return render_template(
        request,
        "workspace/data.html",
        context={
            "import_batches": batches,
            "selected_batch": selected,
            "notice": _import_notice(request),
            "export_error": _t(request, EXPORT_SECRETS_PASSPHRASE)
            if request.query_params.get("export_error") == "passphrase"
            else None,
            "available_import_sources": request.app.state.import_adapters.sources,
            "import_message": partial(report_message, locale=request.state.locale),
            "mapping_categories": await run_in_threadpool(
                mapping_category_options, request.app.state.session_factory, ctx
            ),
            "mapping_instruments": await run_in_threadpool(
                mapping_instrument_options, request.app.state.session_factory, ctx
            ),
            "instrument_types": [(kind.value, TYPE_LABELS[kind]) for kind in InstrumentType],
            "can_restore": await run_in_threadpool(
                restore_available, request.app.state.session_factory, ctx
            ),
            "is_owner": ctx.role is Role.OWNER,
            "import_setting_labels": _import_setting_labels(request),
        },
    )


@router.post("/workspace/data/import", name="workspace_data_import")
async def workspace_data_import(
    request: Request,
    ctx: CurrentContext,
    upload: UploadFileField,
    delimiter: Annotated[str, Form()] = "detect",
    decimal: Annotated[str, Form()] = "dot",
    mode: Annotated[str, Form()] = "merge",
) -> Response:
    require_role(ctx, Role.EDITOR)
    max_bytes = request.app.state.settings.import_max_upload_bytes
    content = await upload.read(max_bytes + 1)
    filename = upload.filename or "upload.csv"
    await upload.close()
    if len(content) > max_bytes:
        raise HTTPException(status_code=413, detail=_t(request, UPLOAD_TOO_LARGE))
    if mode not in {"merge", "restore"}:
        raise HTTPException(status_code=422, detail=_t(request, IMPORT_FAILED))
    if delimiter not in {"detect", "comma", "semicolon"} or decimal not in {"dot", "comma"}:
        raise HTTPException(status_code=422, detail=_t(request, IMPORT_FAILED))
    if decimal == "comma" and delimiter != "semicolon":
        raise HTTPException(status_code=422, detail=_t(request, IMPORT_FAILED))
    try:
        batch_id = await run_in_threadpool(
            upload_import,
            request.app.state.session_factory,
            ctx,
            data_dir=request.app.state.settings.data_dir,
            filename=filename,
            content=content,
            options={"delimiter": delimiter, "decimal": decimal},
            mode=cast("Literal['merge', 'restore']", mode),
        )
    except ImportRestoreUnavailable:
        raise HTTPException(status_code=409, detail=_t(request, IMPORT_RESTORE_NOT_EMPTY)) from None
    except ImportRestoreRequiresArchive:
        raise HTTPException(
            status_code=409, detail=_t(request, IMPORT_RESTORE_NOT_ARCHIVE)
        ) from None
    try:
        await run_in_threadpool(
            plan_import,
            request.app.state.session_factory,
            ctx,
            request.app.state.settings.data_dir,
            batch_id,
            request.app.state.import_adapters,
        )
    except ImportError as error:
        message = IMPORT_NOT_AVAILABLE if isinstance(error, ImportUnavailable) else IMPORT_FAILED
        raise HTTPException(status_code=409, detail=_t(request, message)) from None
    return RedirectResponse(
        f"{request.url_for('workspace_data').path}?batch={batch_id}", status_code=303
    )


@router.get("/workspace/data/import/{batch_id}/errors.csv", name="workspace_data_import_errors")
async def workspace_data_import_errors(
    request: Request, ctx: CurrentContext, batch_id: str
) -> Response:
    try:
        identifier = _parse_uuid(batch_id)
    except WorkspaceNotAvailable:
        raise HTTPException(status_code=404) from None
    batch = await run_in_threadpool(
        get_import_batch, request.app.state.session_factory, ctx, identifier
    )
    if batch is None:
        raise HTTPException(status_code=404)
    return Response(
        report_errors_csv(batch.report, request.state.locale),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="import-errors.csv"'},
    )


@router.post("/workspace/data/import/{batch_id}/cancel")
async def workspace_data_import_cancel(
    request: Request, ctx: CurrentContext, batch_id: str
) -> Response:
    try:
        identifier = _parse_uuid(batch_id)
    except WorkspaceNotAvailable:
        raise HTTPException(status_code=404) from None
    try:
        await run_in_threadpool(
            cancel_import,
            request.app.state.session_factory,
            ctx,
            request.app.state.settings.data_dir,
            identifier,
        )
    except ImportError as error:
        message = IMPORT_NOT_AVAILABLE if isinstance(error, ImportUnavailable) else IMPORT_FAILED
        raise HTTPException(status_code=409, detail=_t(request, message)) from None
    return RedirectResponse(request.url_for("workspace_data").path, status_code=303)


@router.post("/workspace/data/import/{batch_id}/apply")
async def workspace_data_import_apply(
    request: Request,
    ctx: CurrentContext,
    batch_id: str,
    skip_invalid: Annotated[bool, Form()] = False,
) -> Response:
    try:
        identifier = _parse_uuid(batch_id)
    except WorkspaceNotAvailable:
        raise HTTPException(status_code=404) from None
    batch = await run_in_threadpool(
        get_import_batch, request.app.state.session_factory, ctx, identifier
    )
    form = await request.form()
    secrets_passphrase = str(form.get("secrets_passphrase", ""))
    options = _mapping_options_from_form(form, batch.report if batch else None)
    try:
        await run_in_threadpool(
            apply_import,
            request.app.state.session_factory,
            ctx,
            request.app.state.settings.data_dir,
            identifier,
            request.app.state.import_adapters,
            skip_invalid=skip_invalid,
            options=options or None,
            secrets_passphrase=secrets_passphrase or None,
            instance_settings=request.app.state.settings,
        )
    except ImportMappingInvalid:
        return RedirectResponse(
            f"{request.url_for('workspace_data').path}?batch={identifier}", status_code=303
        )
    except ImportConfirmationRequired:
        return RedirectResponse(
            f"{request.url_for('workspace_data').path}?batch={identifier}", status_code=303
        )
    except ImportRefused:
        raise HTTPException(status_code=409, detail=_t(request, IMPORT_REFUSED)) from None
    except ImportRestoreUnavailable:
        raise HTTPException(status_code=409, detail=_t(request, IMPORT_RESTORE_NOT_EMPTY)) from None
    except ImportSecretsPassphraseRequired:
        raise HTTPException(
            status_code=409, detail=_t(request, IMPORT_SECRETS_PASSPHRASE_REQUIRED)
        ) from None
    except ImportSecretsPassphraseInvalid:
        raise HTTPException(
            status_code=409, detail=_t(request, IMPORT_SECRETS_PASSPHRASE_INVALID)
        ) from None
    except ImportError as error:
        message = IMPORT_NOT_AVAILABLE if isinstance(error, ImportUnavailable) else IMPORT_FAILED
        raise HTTPException(status_code=409, detail=_t(request, message)) from None
    return RedirectResponse(request.url_for("workspace_data").path, status_code=303)


@router.post(
    "/workspace/data/import/{batch_id}/close-months",
    name="workspace_data_import_close_months",
)
async def workspace_data_import_close_months(
    request: Request, ctx: CurrentContext, batch_id: str
) -> Response:
    """Close the past months an applied merge import filled (editors and owners)."""
    require_role(ctx, Role.EDITOR)
    try:
        identifier = _parse_uuid(batch_id)
    except WorkspaceNotAvailable:
        raise HTTPException(status_code=404) from None
    try:
        closed = await run_in_threadpool(
            close_imported_months, request.app.state.session_factory, ctx, identifier
        )
    except ImportError as error:
        message = IMPORT_NOT_AVAILABLE if isinstance(error, ImportUnavailable) else IMPORT_FAILED
        raise HTTPException(status_code=409, detail=_t(request, message)) from None
    page = request.url_for("workspace_data").path
    notice = f"notice=months_closed&count={len(closed)}" if closed else "notice=no_months_closed"
    return RedirectResponse(f"{page}?batch={identifier}&{notice}", status_code=303)


@router.post("/workspace/data/import/{batch_id}/preview")
async def workspace_data_import_preview(
    request: Request, ctx: CurrentContext, batch_id: str
) -> Response:
    """Save the posted mapping choices and re-run the dry-run without writing any rows."""
    try:
        identifier = _parse_uuid(batch_id)
    except WorkspaceNotAvailable:
        raise HTTPException(status_code=404) from None
    batch = await run_in_threadpool(
        get_import_batch, request.app.state.session_factory, ctx, identifier
    )
    options = _mapping_options_from_form(await request.form(), batch.report if batch else None)
    try:
        await run_in_threadpool(
            update_import_preview,
            request.app.state.session_factory,
            ctx,
            request.app.state.settings.data_dir,
            identifier,
            request.app.state.import_adapters,
            options=options,
        )
    except ImportError as error:
        message = IMPORT_NOT_AVAILABLE if isinstance(error, ImportUnavailable) else IMPORT_FAILED
        raise HTTPException(status_code=409, detail=_t(request, message)) from None
    return RedirectResponse(
        f"{request.url_for('workspace_data').path}?batch={identifier}", status_code=303
    )


@router.get("/workspace/data/import/templates/{filename}", name="workspace_data_import_template")
async def workspace_data_import_template(
    request: Request, ctx: CurrentContext, filename: str
) -> Response:
    require_role(ctx, Role.EDITOR)
    content = TEMPLATE_FILES.get(filename)
    if content is None:
        raise HTTPException(status_code=404)
    return Response(
        content,
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get(
    "/workspace/data/import/{batch_id}/rollback",
    name="workspace_data_import_rollback_confirm",
)
async def workspace_data_import_rollback_confirm(
    request: Request, ctx: CurrentContext, batch_id: str
) -> Response:
    try:
        identifier = _parse_uuid(batch_id)
    except WorkspaceNotAvailable:
        raise HTTPException(status_code=404) from None
    try:
        preview = await run_in_threadpool(
            preview_rollback_import,
            request.app.state.session_factory,
            ctx,
            identifier,
        )
    except ImportError as error:
        message = IMPORT_NOT_AVAILABLE if isinstance(error, ImportUnavailable) else IMPORT_FAILED
        raise HTTPException(status_code=409, detail=_t(request, message)) from None
    blocked_reasons = [
        report_message({"code": reason, "message": reason}, request.state.locale)
        for reason in preview.blocked_reasons
    ]
    return render_template(
        request,
        "workspace/import_rollback.html",
        context={
            "preview": preview,
            "blocked_reasons": blocked_reasons,
            "format_day": format_day,
            "import_setting_labels": _import_setting_labels(request),
        },
    )


@router.post("/workspace/data/import/{batch_id}/rollback")
async def workspace_data_import_rollback(
    request: Request, ctx: CurrentContext, batch_id: str
) -> Response:
    try:
        identifier = _parse_uuid(batch_id)
    except WorkspaceNotAvailable:
        raise HTTPException(status_code=404) from None
    try:
        await run_in_threadpool(
            rollback_import,
            request.app.state.session_factory,
            ctx,
            identifier,
        )
    except ImportClosedMonths as error:
        detail = _t(request, ROLLBACK_CLOSED_MONTH) % {"months": ", ".join(error.months)}
        raise HTTPException(status_code=409, detail=detail) from None
    except ImportRestoreRollbackBlocked as error:
        reasons = ", ".join(
            report_message({"code": reason, "message": reason}, request.state.locale)
            for reason in error.reasons
        )
        detail = _t(request, ROLLBACK_RESTORE_CHANGED) % {"reasons": reasons}
        raise HTTPException(status_code=409, detail=detail) from None
    except ImportRollbackOversell as error:
        instrument, day = error.oversells[0]
        detail = _t(request, ROLLBACK_OVERSELL) % {
            "instrument": instrument,
            "date": format_day(day, request.state.locale)
            if day is not None
            else _t(request, ROLLBACK_OVERSELL_UNDATED),
        }
        raise HTTPException(status_code=409, detail=detail) from None
    except (ImportError, ImportUnavailable) as error:
        message = IMPORT_NOT_AVAILABLE if isinstance(error, ImportUnavailable) else IMPORT_FAILED
        raise HTTPException(status_code=409, detail=_t(request, message)) from None
    return RedirectResponse(
        request.url_for("workspace_data").path + "?notice=rolled_back", status_code=303
    )


@router.post("/workspace/data/export", name="workspace_data_export")
async def workspace_data_export(
    request: Request,
    ctx: CurrentContext,
    include_secrets: Annotated[str, Form()] = "",
    passphrase: Annotated[str, Form()] = "",
    passphrase_confirm: Annotated[str, Form()] = "",
) -> Response:
    wants_secrets = include_secrets == "true"
    if wants_secrets and ctx.role is not Role.OWNER:
        raise HTTPException(status_code=403, detail=_t(request, EXPORT_SECRETS_OWNER))
    if wants_secrets and (not passphrase.strip() or passphrase != passphrase_confirm):
        return RedirectResponse(
            f"{request.url_for('workspace_data').path}?export_error=passphrase", status_code=303
        )
    try:
        archive = await run_in_threadpool(
            export_workspace,
            request.app.state.session_factory,
            ctx,
            include_secrets=wants_secrets,
            passphrase=passphrase if wants_secrets else None,
            settings=request.app.state.settings if wants_secrets else None,
        )
    except InvalidPassphrase:
        return RedirectResponse(
            f"{request.url_for('workspace_data').path}?export_error=passphrase", status_code=303
        )
    spool = SpooledTemporaryFile(max_size=EXPORT_SPOOL_BYTES)  # noqa: SIM115
    try:
        await run_in_threadpool(spool.write, archive.content)
        spool.seek(0)
        return SpoolResponse(
            spool,
            media_type="application/zip",
            headers={
                "Content-Disposition": f"attachment; filename*=UTF-8''{quote(archive.filename)}",
                "Cache-Control": "no-store",
            },
        )
    except BaseException:
        spool.close()
        raise


# Switcher


@router.post("/workspace/switch", name="workspace_switch")
async def switch(request: Request, workspace_id: FormStr = "") -> Response:
    signed_in = web_session(request)
    if signed_in is None:  # the gate redirects first; this guards direct use
        raise WorkspaceNotAvailable
    target = _parse_uuid(workspace_id)
    state = request.app.state
    await run_in_threadpool(
        run_immediate,
        state.session_factory,
        lambda session: select_workspace(
            session,
            session_hash=signed_in.session_hash,
            user_id=signed_in.user_id,
            workspace_id=target,
        ),
    )
    return RedirectResponse(request.url_for("home").path, status_code=303)


# Settings


def _settings_page(
    request: Request,
    values: WorkspaceSettings,
    members: MembersSummary,
    *,
    errors: dict[str, str] | None = None,
    notice: str | None = None,
    status_code: int = 200,
    taxes_in_use: tuple[str, ...] = (),
    upcoming_days_text: str | None = None,
) -> Response:
    return render_template(
        request,
        "workspace/settings.html",
        context={
            "values": values,
            "members_summary": members,
            "taxes_in_use": taxes_in_use,
            "errors": {field: _t(request, message) for field, message in (errors or {}).items()},
            "notice": notice,
            "accent_options": tuple(
                (preset, _t(request, label)) for preset, label in WORKSPACE_ACCENT_LABELS.items()
            ),
            **workspace_form_options(request.state.locale),
            "max_name_length": MAX_WORKSPACE_NAME_LENGTH,
            "instance_upcoming_days": request.app.state.settings.upcoming_days,
            "upcoming_days_text": upcoming_days_text
            if upcoming_days_text is not None
            else ("" if values.upcoming_days is None else str(values.upcoming_days)),
        },
        status_code=status_code,
    )


@router.get("/workspace/settings", name="workspace_settings")
async def settings_form(request: Request, ctx: CurrentContext, saved: str = "") -> Response:
    state = request.app.state

    def load() -> tuple[WorkspaceSettings, MembersSummary]:
        return (
            workspace_settings(state.session_factory, ctx),
            members_summary(state.session_factory, ctx),
        )

    values, members = await run_in_threadpool(load)
    notice = _t(request, _("Workspace settings saved.")) if saved else None
    return _settings_page(request, values, members, notice=notice)


@router.post("/workspace/settings")
async def settings_submit(
    request: Request,
    ctx: CurrentContext,
    name: FormStr = "",
    base_currency: FormStr = "",
    country_code: FormStr = "",
    timezone: FormStr = "",
    locale: FormStr = "",
    auto_copy_plan: FormStr = "",
    require_two_factor: FormStr = "",
    upcoming_days: FormStr = "",
    investment_cost_basis: FormStr = "average",
    auto_link_portfolio: FormStr = "",
    accent: Annotated[str | None, Form()] = None,
) -> Response:
    copy_plan = auto_copy_plan == "1"  # an unchecked box sends nothing
    days_text = upcoming_days.strip()
    # Empty: the instance default applies. Anything but a plain whole number of up to three
    # digits becomes 0, which the service refuses like any value outside 1-365.
    days: int | None = None
    if days_text:
        days = int(days_text) if days_text.isascii() and days_text.isdigit() else 0
        days = days if len(days_text) <= 3 else 0
    submitted = WorkspaceSettings(
        name=name,
        base_currency=base_currency,
        country_code=country_code or None,
        timezone=timezone,
        locale=locale,
        auto_copy_plan=copy_plan,
        require_two_factor=require_two_factor == "1",
        investment_cost_basis=investment_cost_basis,
        auto_link_portfolio=auto_link_portfolio == "1",
        accent=ctx.workspace.accent if accent is None else accent,
    )
    try:
        await run_in_threadpool(
            lambda: update_settings(
                request.app.state.session_factory,
                ctx,
                name=name,
                base_currency=base_currency,
                country_code=country_code or None,
                timezone=timezone,
                locale=locale,
                auto_copy_plan=copy_plan,
                require_two_factor=require_two_factor == "1",
                recurrence_horizon_months=request.app.state.settings.recurrence_horizon_months,
                upcoming_days=days,
                investment_cost_basis=investment_cost_basis,
                auto_link_portfolio=auto_link_portfolio == "1",
                accent=accent,
            )
        )
    except InvalidWorkspaceSettings as exc:
        factory = request.app.state.session_factory
        current, members = await run_in_threadpool(
            lambda: (workspace_settings(factory, ctx), members_summary(factory, ctx))
        )
        if current.base_currency_locked:
            # The locked field shows the stored currency, whatever was submitted.
            submitted = replace(
                submitted, base_currency=current.base_currency, base_currency_locked=True
            )
        if exc.field == "accent":
            submitted = replace(submitted, accent=current.accent)
        return _settings_page(
            request,
            submitted,
            members,
            errors={exc.field: SETTINGS_ERRORS[exc.code]},
            status_code=400,
            upcoming_days_text=days_text,
        )
    return RedirectResponse(
        request.url_for("workspace_settings").path + "?saved=1", status_code=303
    )


@router.post("/workspace/settings/menu", name="workspace_menu")
async def menu_submit(
    request: Request, ctx: CurrentContext, taxes_enabled: FormStr = ""
) -> Response:
    """The Menu section: show or hide Taxes (ADR-0022)."""
    try:
        await run_in_threadpool(
            taxes.set_taxes_enabled,
            request.app.state.session_factory,
            ctx,
            taxes_enabled == "1",
        )
    except taxes.TaxesInUse as exc:
        factory = request.app.state.session_factory
        values, members = await run_in_threadpool(
            lambda: (workspace_settings(factory, ctx), members_summary(factory, ctx))
        )
        return _settings_page(request, values, members, taxes_in_use=exc.sources, status_code=400)
    return RedirectResponse(
        request.url_for("workspace_settings").path + "?saved=1", status_code=303
    )


# Members


def _members_page(
    request: Request,
    ctx: CurrentContext,
    *,
    error: str | None = None,
    notice: str | None = None,
    created: CreatedInvitation | None = None,
    invite_values: dict[str, str] | None = None,
    invite_errors: dict[str, str] | None = None,
    status_code: int = 200,
) -> Response:
    factory = request.app.state.session_factory
    members = list_members(factory, ctx)
    invitations = list_invitations(factory, ctx)
    base_url = request.app.state.settings.base_url.rstrip("/")
    return render_template(
        request,
        "workspace/members.html",
        context={
            "members": members,
            "invitations": invitations,
            "current_user_id": ctx.user.id,
            "roles": [(role.value, _t(request, ROLE_LABELS[role])) for role in Role],
            "role_labels": {role.value: _t(request, label) for role, label in ROLE_LABELS.items()},
            "error": _t(request, error) if error else None,
            "notice": _t(request, MEMBER_NOTICES[notice]) if notice in MEMBER_NOTICES else None,
            "created": created,
            # Shown once, in this response only: the token is not stored.
            "created_link": f"{base_url}/invite/{created.token}" if created else None,
            "expiry_choices": INVITATION_EXPIRY_DAYS,
            "invite_values": {
                "role": Role.VIEWER.value,
                "email": "",
                "expires_in_days": str(DEFAULT_INVITATION_EXPIRY_DAYS),
            }
            | (invite_values or {}),
            "invite_errors": {
                field: _t(request, message) for field, message in (invite_errors or {}).items()
            },
            "max_pending": MAX_PENDING_INVITATIONS,
        },
        status_code=status_code,
    )


@router.get("/workspace/members", name="workspace_members")
async def members_page(request: Request, ctx: CurrentContext, notice: str = "") -> Response:
    return await run_in_threadpool(lambda: _members_page(request, ctx, notice=notice or None))


def _members_redirect(request: Request, notice: str | None = None) -> Response:
    path = request.url_for("workspace_members").path
    if notice is not None:
        path += "?" + urlencode({"notice": notice})
    return RedirectResponse(path, status_code=303)


async def _member_error(request: Request, ctx: CurrentContext, exc: WorkspaceError) -> Response:
    message = MEMBER_ERRORS.get(exc.code, MEMBER_ERROR_FALLBACK)
    return await run_in_threadpool(
        lambda: _members_page(request, ctx, error=message, status_code=409)
    )


@router.post("/workspace/members/{membership_id}/role", name="workspace_member_role")
async def member_role(
    request: Request, ctx: CurrentContext, membership_id: str, role: FormStr = ""
) -> Response:
    target = _parse_uuid(membership_id)
    try:
        new_role = Role(role)
    except ValueError:
        return await run_in_threadpool(
            lambda: _members_page(request, ctx, error=_("Choose a role."), status_code=400)
        )
    try:
        await run_in_threadpool(
            lambda: change_role(
                request.app.state.session_factory, ctx, membership_id=target, role=new_role
            )
        )
    except WorkspaceError as exc:
        return await _member_error(request, ctx, exc)
    return _members_redirect(request, "role_changed")


@router.post("/workspace/members/{membership_id}/remove", name="workspace_member_remove")
async def member_remove(request: Request, ctx: CurrentContext, membership_id: str) -> Response:
    target = _parse_uuid(membership_id)
    try:
        await run_in_threadpool(
            lambda: remove_member(request.app.state.session_factory, ctx, membership_id=target)
        )
    except WorkspaceError as exc:
        return await _member_error(request, ctx, exc)
    return _members_redirect(request, "removed")


@router.get("/workspace/members/{membership_id}/transfer", name="workspace_member_transfer")
async def transfer_form(request: Request, ctx: CurrentContext, membership_id: str) -> Response:
    target = _parse_uuid(membership_id)
    members = await run_in_threadpool(list_members, request.app.state.session_factory, ctx)
    member = next((row for row in members if row.membership_id == target), None)
    if member is None:
        raise HTTPException(status_code=404)
    return render_template(
        request, "workspace/membership_confirm.html", context={"recipient": member}
    )


@router.post("/workspace/members/{membership_id}/transfer")
async def transfer_submit(request: Request, ctx: CurrentContext, membership_id: str) -> Response:
    target = _parse_uuid(membership_id)
    try:
        await run_in_threadpool(
            lambda: transfer_ownership(request.app.state.session_factory, ctx, membership_id=target)
        )
    except WorkspaceError as exc:
        return await _member_error(request, ctx, exc)
    return RedirectResponse(request.url_for("home").path, status_code=303)


@router.get("/workspace/leave", name="workspace_leave")
async def leave_form(request: Request, ctx: CurrentContext) -> Response:
    return render_template(
        request, "workspace/membership_confirm.html", context={"workspace": ctx.workspace}
    )


@router.post("/workspace/leave")
async def leave_submit(
    request: Request, ctx: CurrentContext, workspace_id: FormStr = ""
) -> Response:
    try:
        expected: UUID | None = UUID(workspace_id)
    except ValueError:
        expected = None
    try:
        await run_in_threadpool(
            lambda: leave_workspace(
                request.app.state.session_factory, ctx, expected_workspace_id=expected
            )
        )
    except WorkspaceError as exc:
        return render_template(
            request,
            "workspace/membership_confirm.html",
            context={
                "workspace": ctx.workspace,
                "error": _t(request, MEMBER_ERRORS.get(exc.code, WORKSPACE_CHANGED)),
            },
            status_code=409,
        )
    return RedirectResponse(request.url_for("home").path, status_code=303)


# Invitations


@router.post("/workspace/invitations", name="workspace_invitations")
async def invitation_create(
    request: Request,
    ctx: CurrentContext,
    role: FormStr = "",
    email: FormStr = "",
    expires_in_days: FormStr = "",
) -> Response:
    values = {"role": role, "email": email, "expires_in_days": expires_in_days}
    factory = request.app.state.session_factory
    field, code, status_code = "", "", 400
    created: CreatedInvitation | None = None
    if len(email) > MAX_EMAIL_LENGTH:
        field, code = "email", "invalid_email"
    elif role not in {r.value for r in Role}:
        field, code = "role", "invalid_role"
    else:
        try:
            days = int(expires_in_days)
        except ValueError:  # includes "²" and strings longer than int()'s digit limit
            days = 0
        try:
            created = await run_in_threadpool(
                lambda: create_invitation(
                    factory, ctx, role=role, email=email, expires_in_days=days
                )
            )
        except InvalidInvitation as exc:
            field, code = exc.field, exc.code
        except TooManyInvitations:
            field, code, status_code = "role", "too_many_invitations", 409
    if created is not None:
        shown = created
        return await run_in_threadpool(lambda: _members_page(request, ctx, created=shown))
    errors = {field: INVITATION_ERRORS[code]}
    return await run_in_threadpool(
        lambda: _members_page(
            request, ctx, invite_values=values, invite_errors=errors, status_code=status_code
        )
    )


@router.post("/workspace/invitations/{invitation_id}/revoke", name="workspace_invitation_revoke")
async def invitation_revoke(request: Request, ctx: CurrentContext, invitation_id: str) -> Response:
    target = _parse_uuid(invitation_id)
    await run_in_threadpool(
        lambda: revoke_invitation(request.app.state.session_factory, ctx, invitation_id=target)
    )
    return _members_redirect(request)


# Deleting the current workspace (ADR-0020)

NAME_MISMATCH = _("Type the workspace name exactly as shown to confirm.")
WORKSPACE_CHANGED = _(
    "Your current workspace changed since this page was opened (in another tab, or it was "
    "already deleted). Nothing was deleted. Check the workspace named below and confirm again."
)


def _delete_page(
    request: Request,
    ctx: CurrentContext,
    *,
    error: str | None = None,
    notice: str | None = None,
    status_code: int = 200,
) -> Response:
    preview = deletion_preview(request.app.state.session_factory, ctx)
    return render_template(
        request,
        "workspace/delete.html",
        context={
            "preview": preview,
            "error": _t(request, error) if error else None,
            "changed": _t(request, notice) if notice else None,
            # The page is for this workspace only; the POST is refused for any other.
            "workspace_id": ctx.workspace.id,
            "max_name_length": MAX_WORKSPACE_NAME_LENGTH,
        },
        status_code=status_code,
    )


@router.get("/workspace/delete", name="workspace_delete")
async def delete_form(request: Request, ctx: CurrentContext) -> Response:
    return await run_in_threadpool(_delete_page, request, ctx)


@router.post("/workspace/delete")
async def delete_submit(
    request: Request, ctx: CurrentContext, confirm_name: FormStr = "", workspace_id: FormStr = ""
) -> Response:
    try:
        expected: UUID | None = UUID(workspace_id)
    except ValueError:
        expected = None
    try:
        await run_in_threadpool(
            lambda: delete_workspace(
                request.app.state.session_factory,
                ctx,
                confirm_name=confirm_name,
                expected_workspace_id=expected,
            )
        )
    except WorkspaceChanged:
        return await run_in_threadpool(
            lambda: _delete_page(request, ctx, notice=WORKSPACE_CHANGED, status_code=409)
        )
    except WorkspaceNameMismatch:
        return await run_in_threadpool(
            lambda: _delete_page(request, ctx, error=NAME_MISMATCH, status_code=400)
        )
    # The session's selection was cleared: home shows the oldest remaining membership, or the
    # "No workspace" page.
    return RedirectResponse(request.url_for("home").path, status_code=303)


# Creating a workspace (pre-release A)

NEW_WORKSPACE_FIELDS = {
    "name": "workspace_name",
    "base_currency": "base_currency",
    "country_code": "country_code",
    "timezone": "timezone",
    "locale": "workspace_locale",
}


async def _creation_allowed(request: Request) -> bool:
    signed_in = web_session(request)
    if signed_in is None:  # the gate redirects first; this guards direct use
        return False
    if signed_in.is_demo:
        # The demo account cannot create a workspace (F9.11b); the service refuses too.
        return False
    factory = request.app.state.session_factory

    def check() -> bool:
        with factory() as session:
            return workspace_creation_allowed(
                session, is_instance_admin=signed_in.is_instance_admin
            )

    return await run_in_threadpool(check)


def _new_workspace_page(
    request: Request,
    values: dict[str, str],
    *,
    errors: dict[str, str] | None = None,
    status_code: int = 200,
    seed_timezone: bool = False,
) -> Response:
    return render_template(
        request,
        "workspace/new.html",
        context={
            "values": values,
            "errors": {field: _t(request, message) for field, message in (errors or {}).items()},
            "options": workspace_form_options(request.state.locale),
            "seed_timezone": seed_timezone,
        },
        status_code=status_code,
    )


@router.get("/workspaces/new", name="workspace_new")
async def new_workspace_form(request: Request) -> Response:
    signed_in = web_session(request)
    if signed_in is not None and signed_in.is_demo:
        raise DemoRestricted
    if not await _creation_allowed(request):
        raise HTTPException(status_code=404)
    settings = request.app.state.settings
    values = {
        "workspace_name": signed_in.display_name if signed_in else "",
        "base_currency": settings.default_currency,
        "country_code": "",
        "timezone": "UTC",
        "workspace_locale": request.state.locale,
    }
    return _new_workspace_page(request, values, seed_timezone=True)


@router.post("/workspaces/new")
async def new_workspace_submit(
    request: Request,
    workspace_name: FormStr = "",
    base_currency: FormStr = "",
    country_code: FormStr = "",
    timezone: FormStr = "",
    workspace_locale: FormStr = "",
) -> Response:
    signed_in = web_session(request)
    if signed_in is not None and signed_in.is_demo:
        raise DemoRestricted
    if signed_in is None or not await _creation_allowed(request):
        raise HTTPException(status_code=404)
    values = {
        "workspace_name": workspace_name,
        "base_currency": base_currency,
        "country_code": country_code,
        "timezone": timezone,
        "workspace_locale": workspace_locale,
    }
    state = request.app.state
    try:
        await run_in_threadpool(
            lambda: create_own_workspace(
                state.session_factory,
                user_id=signed_in.user_id,
                session_hash=signed_in.session_hash,
                name=workspace_name,
                base_currency=base_currency,
                country_code=country_code or None,
                timezone=timezone,
                locale=workspace_locale,
                seed_locale=request.state.locale,
                clock=state.clock,
            )
        )
    except InvalidWorkspaceSettings as exc:
        errors = {NEW_WORKSPACE_FIELDS[exc.field]: SETTINGS_ERRORS[exc.code]}
        return _new_workspace_page(request, values, errors=errors, status_code=400)
    except WorkspaceCreationDisabled as exc:
        raise HTTPException(status_code=404) from exc
    return RedirectResponse(request.url_for("home").path, status_code=303)
