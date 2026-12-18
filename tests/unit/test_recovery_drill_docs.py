"""Docs regression tests for the repeatable recovery drill (#497)."""

from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import unquote

from typer.core import TyperGroup
from typer.main import get_command

from assetboard import cli

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"
BACKUP = DOCS / "backup.md"
DEPLOYMENT = DOCS / "deployment.md"
CHECKLIST = DOCS / "release-checklist.md"
TOUCHED_DOCS = (
    BACKUP,
    DEPLOYMENT,
    CHECKLIST,
    DOCS / "install" / "README.md",
    DOCS / "install" / "docker.md",
    DOCS / "install" / "native.md",
    DOCS / "install" / "podman.md",
    DOCS / "install" / "proxmox-lxc.md",
)


def _compact(text: str) -> str:
    return " ".join(text.split())


def _fenced_blocks(text: str) -> list[str]:
    blocks: list[str] = []
    current: list[str] | None = None
    for line in text.splitlines():
        if line.startswith("```"):
            if current is None:
                current = []
            else:
                blocks.append("\n".join(current))
                current = None
        elif current is not None:
            current.append(line)
    return blocks


def _verification_python() -> str:
    blocks = _fenced_blocks(BACKUP.read_text(encoding="utf-8"))
    wrappers = [block for block in blocks if "<<'PY'" in block]
    assert len(wrappers) == 1
    match = re.search(r"^uv run python - \"\$SCRATCH\" <<'PY'\n(.*)\nPY$", wrappers[0], re.DOTALL)
    assert match is not None
    return match.group(1)


def _without_fences(text: str) -> str:
    result: list[str] = []
    in_fence = False
    for line in text.splitlines():
        if line.startswith("```"):
            in_fence = not in_fence
            continue
        if not in_fence:
            result.append(line)
    return "\n".join(result)


def _slug(heading: str) -> str:
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", heading)
    text = text.replace("`", "").strip().lower()
    text = re.sub(r"[^\w\s-]", "", text)
    return re.sub(r"\s+", "-", text)


def _anchors(markdown: str) -> set[str]:
    anchors: set[str] = set()
    counts: dict[str, int] = {}
    for line in _without_fences(markdown).splitlines():
        match = re.match(r"^(#{1,6})\s+(.*?)\s*#*\s*$", line)
        if match is None:
            continue
        slug = _slug(match.group(2))
        count = counts.get(slug, 0)
        counts[slug] = count + 1
        anchors.add(slug if count == 0 else f"{slug}-{count}")
    return anchors


def test_backup_guide_has_the_recovery_drill_and_its_guidance() -> None:
    text = BACKUP.read_text(encoding="utf-8")
    assert "## Recovery drill" in text
    section = text.split("## Recovery drill", maxsplit=1)[1].split("\n## ", maxsplit=1)[0]
    compact = _compact(section)
    for phrase in (
        "Stop writers before copying",
        "mktemp -d",
        "never in the live `DATA_DIR`",
        "scripts/release_checks.sh backup-restore assetboard:recovery-drill",
        "scripts/release_checks.sh upgrade",
        "--require-migration",
        "PREVIOUS_TAG",
        "OLDER_SCHEMA_TAG",
        'assetboard restore --data-dir "$SCRATCH"',
        'uv run python - "$SCRATCH"',
        "ASSETBOARD_SECRET_KEY",
        "ASSETBOARD_SECRET_KEY_FILE",
        "secret_key_missing",
        "secret_key_env",
        "no account-opening-balance table",
        "Roll back import",
        "Recent imports",
        "Never run `alembic downgrade`",
        "pre-upgrade database",
        "matching secret key",
        "issues/83",
    ):
        assert phrase in compact, phrase

    whole = _compact(text)
    for phrase in (
        "<DATA_DIR>/secret_key",
        "ASSETBOARD_SECRET_KEY_FILE",
        "sidecar",
        "external key",
        "3-2-1 rule",
        "another host",
        "## Workspace archive and its omissions",
        "not a full-instance backup",
        "DashboardPreference",
        "secrets.json.enc",
        "archive-format.md#not-in-the-archive-format-26",
        "import-export.md#restoring-an-archive",
        "import-export.md#rolling-back-an-import",
    ):
        assert phrase in whole, phrase

    archive_section = text.split("## Workspace archive and its omissions", maxsplit=1)[1]
    archive_section = archive_section.split("\n## ", maxsplit=1)[0]
    archive_compact = _compact(archive_section)
    for omitted in (
        "users",
        "memberships",
        "invitations",
        "sessions",
        "audit log",
        "import batches",
        "notification delivery logs",
        "provider error logs",
        "DashboardPreference",
        "instance secret key",
        "recomputed",
    ):
        assert omitted in archive_compact, omitted


def test_recovery_drill_is_linked_from_every_upgrade_entry_point() -> None:
    deployment = DEPLOYMENT.read_text(encoding="utf-8")
    assert "backup.md#recovery-drill" in deployment.split("## Upgrading", maxsplit=1)[1]

    for relative, heading in (
        ("install/docker.md", "## Upgrade"),
        ("install/native.md", "## Upgrade"),
        ("install/podman.md", "## Upgrade"),
        ("install/proxmox-lxc.md", "## Upgrading"),
    ):
        text = (DOCS / relative).read_text(encoding="utf-8")
        assert "backup.md#recovery-drill" in text.split(heading, maxsplit=1)[1], relative
    install_index = (DOCS / "install" / "README.md").read_text(encoding="utf-8")
    assert "backup.md#recovery-drill" in install_index

    checklist = CHECKLIST.read_text(encoding="utf-8")
    backup_step = checklist.split("Backup/restore round trip:", maxsplit=1)[1].split(
        "Forward-only migrations", maxsplit=1
    )[0]
    assert "backup.md#recovery-drill" in backup_step
    assert "issues/83" in backup_step
    assert "## Recovery drill record" in checklist
    record = checklist.split("## Recovery drill record", maxsplit=1)[1].split("\n## ", maxsplit=1)[
        0
    ]
    record_compact = _compact(record)
    assert "This is **not** a v1.0 release checklist row" in record_compact
    assert "issues/83" in record
    assert "scripts/release_checks.sh backup-restore" in record_compact


def test_release_checklist_keeps_hold_parameters_and_unchecked_boxes() -> None:
    checklist = CHECKLIST.read_text(encoding="utf-8")
    assert "**Release hold (2026-11-20).**" in checklist
    assert "Do not merge #397" in checklist
    assert "#397 is based on an older `main`" in checklist
    assert "`PREVIOUS_TAG`, currently `v0.8.11`" in checklist
    assert "export PREVIOUS_TAG=v0.8.11" in checklist
    assert "export OLDER_SCHEMA_TAG=v0.8.2" in checklist
    assert "- [x]" not in checklist.lower()
    assert checklist.count("- [ ]") >= 30


def test_the_drill_has_one_canonical_read_only_verification_block() -> None:
    code = _verification_python()
    for required in (
        "PRAGMA integrity_check",
        "PRAGMA foreign_key_check",
        "alembic_version",
        "ScriptDirectory.from_config",
        "load_item_histories",
        "loan_schedule.loan_schedule",
        "portfolio_page",
        "decrypt_url",
        "provider_settings",
        "totp.decrypt_secret",
        "no account-opening-balance table",
        "0 rows",
        "nothing to decrypt",
        "mode=ro",
        "ASSETBOARD_SECRET_KEY",
        "ASSETBOARD_SECRET_KEY_FILE",
    ):
        assert required in code, required
    for forbidden in (
        "commit(",
        "INSERT ",
        "UPDATE ",
        "DELETE ",
        "restore_backup",
        "upgrade_database",
        "create_backup",
    ):
        assert forbidden not in code, forbidden


def test_documented_cli_and_release_check_flags_exist() -> None:
    backup_text = BACKUP.read_text(encoding="utf-8")
    recovery = backup_text.split("## Recovery drill", maxsplit=1)[1].split("\n## ", maxsplit=1)[0]
    click_command = get_command(cli.app)
    assert isinstance(click_command, TyperGroup)
    commands = click_command.commands

    for block in _fenced_blocks(recovery):
        for line in block.splitlines():
            for match in re.finditer(r"assetboard\s+([a-z][a-z0-9-]*)(.*)", line):
                name, tail = match.group(1), match.group(2)
                assert name in commands, name
                options = {
                    option
                    for param in commands[name].params
                    for option in (
                        *getattr(param, "opts", ()),
                        *getattr(param, "secondary_opts", ()),
                    )
                }
                for flag in re.findall(r"--[a-z][a-z-]*", tail):
                    assert flag in options, (name, flag)

    script = (ROOT / "scripts" / "release_checks.sh").read_text(encoding="utf-8")
    modes = {"fresh-install", "upgrade", "backup-restore", "all", "verify-tags"}
    documented = backup_text + "\n" + CHECKLIST.read_text(encoding="utf-8")
    invocations = list(
        re.finditer(r"scripts/release_checks\.sh\s+([a-z][a-z-]*)([^\n`]*)", documented)
    )
    assert {match.group(1) for match in invocations} >= {"backup-restore", "upgrade"}
    for match in invocations:
        mode = match.group(1)
        assert mode in modes, mode
        assert f"{mode})" in script, mode
        for flag in re.findall(r"--[a-z][a-z-]*", match.group(2)):
            assert flag in script, flag


def test_every_local_markdown_link_and_anchor_resolves() -> None:
    for document in TOUCHED_DOCS:
        text = _without_fences(document.read_text(encoding="utf-8"))
        text = re.sub(r"`[^`]*`", "", text)
        for match in re.finditer(r"!?\[[^\]]*\]\(([^)]+)\)", text):
            raw = match.group(1).strip()
            if raw.startswith(("http://", "https://", "mailto:")):
                continue
            if raw.startswith("#"):
                target = document
                anchor = raw[1:]
            else:
                link = raw.split()[0]
                path_part, _, anchor = link.partition("#")
                target = (document.parent / unquote(path_part)).resolve()
                assert target.exists(), f"{document}: missing link target {raw}"
            if anchor:
                assert target.suffix == ".md", f"{document}: anchor on non-markdown {raw}"
                assert unquote(anchor) in _anchors(target.read_text(encoding="utf-8")), (
                    f"{document}: missing anchor {raw}"
                )
