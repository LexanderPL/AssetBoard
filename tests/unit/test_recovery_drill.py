"""Synthetic recovery-drill tests for the read-only verification command (#497)."""

from __future__ import annotations

import hashlib
import os
import sqlite3
import subprocess
import sys
from dataclasses import replace
from datetime import UTC, date, datetime, time
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from assetboard.clock import FixedClock
from assetboard.config import Settings
from assetboard.db.backup_sqlite import copy_database
from assetboard.db.engine import create_database_engine
from assetboard.db.models.identity import User, Workspace
from assetboard.db.models.notifications import NotificationChannel
from assetboard.db.models.prices import PriceSourceConfig
from assetboard.db.models.totp import TotpFactor
from assetboard.services.backups import create_backup, restore_backup
from assetboard.services.demo import build_demo_workspace, plan_for_workspace
from assetboard.services.notifications import encrypt_url
from assetboard.services.price_sources import encrypt_provider_settings
from assetboard.services.totp import encrypt_secret as encrypt_totp_secret
from tests.tenant.workspace_db import workspace_db

ROOT = Path(__file__).resolve().parents[2]
BACKUP_DOC = ROOT / "docs" / "backup.md"
REFERENCE = date(2026, 11, 20)
NOW = datetime(2026, 11, 20, 12, 0, tzinfo=UTC)

SIDECAR_KEY = "sidecar-drill-secret-key-0123456789abcdef"
EXTERNAL_KEY = "external-drill-secret-key-0123456789abcdef"
NOTIFICATION_URL = "ntfy://ntfy.example.test/drill-secret-topic"
PROVIDER_SECRET = "drill-provider-api-key-5531"
TOTP_SECRET = "JBSWY3DPEHPK3PXP"


def _verification_code() -> str:
    text = BACKUP_DOC.read_text(encoding="utf-8")
    marker = "uv run python - \"$SCRATCH\" <<'PY'\n"
    start = text.index(marker) + len(marker)
    end = text.index("\nPY\n```", start)
    return text[start:end]


def _run_verifier(
    scratch: Path, extra_env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    env = {name: value for name, value in os.environ.items() if not name.startswith("ASSETBOARD_")}
    existing_pythonpath = env.get("PYTHONPATH")
    env["PYTHONPATH"] = str(ROOT / "src") + (
        os.pathsep + existing_pythonpath if existing_pythonpath else ""
    )
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    if extra_env:
        env.update(extra_env)
    return subprocess.run(
        [sys.executable, "-c", _verification_code(), str(scratch)],
        capture_output=True,
        text=True,
        env=env,
        check=False,
        timeout=120,
    )


def _assert_no_secrets(result: subprocess.CompletedProcess[str], *secrets: str) -> None:
    combined = result.stdout + result.stderr
    for secret in secrets:
        assert secret not in combined, secret
    assert "ntfy://" not in combined
    assert "api_key" not in combined
    assert "JBSWY" not in combined
    assert "EUR" not in combined
    for amount in ("310000", "3100.00", "3,100.00", "26000000", "260000.00", "30000000"):
        assert amount not in combined, amount


@pytest.fixture(scope="module")
def demo_database(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("recovery-demo")
    uploads = root / "uploads"
    uploads.mkdir()
    target = root / "demo.db"
    for db in workspace_db(root):
        db.add_member("owner", "owner")
        base = db.ctx("owner", "owner")
        ctx = replace(base, clock=FixedClock("2026-11-20T12:00:00+00:00"))
        plan = plan_for_workspace(ctx, REFERENCE)
        build_demo_workspace(db.factory, ctx, plan, data_dir=uploads)
        copy_database(root / "workspaces.db", target)
    return target


def _add_encrypted_settings(factory: sessionmaker[Session], settings: Settings) -> None:
    with factory.begin() as session:
        workspace = session.scalars(select(Workspace)).one()
        owner = session.scalars(select(User).where(User.email == "owner@example.com")).one()
        channel_id = uuid4()
        session.add(
            NotificationChannel(
                id=channel_id,
                workspace_id=workspace.id,
                user_id=owner.id,
                name="Drill notification",
                url_encrypted=encrypt_url(settings, channel_id, NOTIFICATION_URL, NOW),
                scheme="ntfy",
                service_name="ntfy",
                enabled=True,
                mode="digest",
                digest_time=time(8, 0),
                default_lead_days=3,
            )
        )
        config_id = uuid4()
        session.add(
            PriceSourceConfig(
                id=config_id,
                workspace_id=workspace.id,
                provider_key="eodhd",
                enabled=True,
                settings_encrypted=encrypt_provider_settings(
                    settings, config_id, "eodhd", {"api_key": PROVIDER_SECRET}, NOW
                ),
                daily_call_budget=20,
            )
        )
        session.add(
            TotpFactor(
                user_id=owner.id,
                encrypted_secret=encrypt_totp_secret(settings, owner.id, TOTP_SECRET, NOW),
                enabled_at=NOW,
                last_step=-1,
            )
        )


def _make_backup_case(
    tmp_path: Path,
    demo_database: Path,
    key: str,
    *,
    sidecar: bool,
    with_secrets: bool = True,
) -> tuple[Path, Path, Path, tuple[str, ...]]:
    source_data = tmp_path / "source-data"
    source_data.mkdir()
    database = source_data / "assetboard.db"
    copy_database(demo_database, database)
    if sidecar:
        key_file = source_data / "secret_key"
        key_file.write_text(key, encoding="utf-8")
        key_file.chmod(0o600)
    database_url = f"sqlite:///{database}"
    encrypt_settings = Settings(
        _env_file=None,
        data_dir=source_data,
        database_url=database_url,
        secret_key=key,
    )
    clock = FixedClock("2026-11-20T12:00:00+00:00")
    engine = create_database_engine(database_url)
    factory = sessionmaker(engine, class_=Session, info={"clock": clock}, expire_on_commit=False)
    try:
        if with_secrets:
            _add_encrypted_settings(factory, encrypt_settings)
        backup_settings = Settings(
            _env_file=None,
            data_dir=source_data,
            database_url=database_url,
            secret_key=None if sidecar else key,
        )
        backup = create_backup(factory, backup_settings, clock, origin="manual")
    finally:
        engine.dispose()
    scratch = tmp_path / "scratch"
    restore_settings = Settings(
        _env_file=None,
        data_dir=scratch,
        database_url=f"sqlite:///{scratch / 'assetboard.db'}",
    )
    restored = restore_backup(restore_settings, backup.path, clock)
    return source_data, backup.path, scratch, restored.warnings


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_sidecar_backup_restore_passes_read_only_without_leaking_secrets(
    tmp_path: Path, demo_database: Path
) -> None:
    _source, backup, scratch, warnings = _make_backup_case(
        tmp_path, demo_database, SIDECAR_KEY, sidecar=True
    )
    assert backup.with_name(backup.name + ".secret_key").is_file()
    assert (scratch / "secret_key").read_text(encoding="utf-8").strip() == SIDECAR_KEY
    assert "secret_key_restored" in warnings
    database = scratch / "assetboard.db"
    before_digest = _digest(database)
    before_files = sorted(path.name for path in scratch.iterdir())

    result = _run_verifier(scratch)

    assert result.returncode == 0, result.stdout + result.stderr
    assert "Recovery check PASSED" in result.stdout
    for expected in (
        "PASS sqlite integrity_check: ok",
        "PASS sqlite foreign_key_check: 0 violations",
        "PASS alembic revision:",
        "PASS encrypted settings: 3 rows decrypted",
        "key source: sidecar secret_key file",
        "Opening-balance assumption: AssetBoard has no account-opening-balance table",
        "PASS net-worth opening valuations:",
        "PASS loan opening balances and schedules:",
        "PASS sample holdings: portfolio service loaded",
    ):
        assert expected in result.stdout, expected
    _assert_no_secrets(result, SIDECAR_KEY, NOTIFICATION_URL, PROVIDER_SECRET, TOTP_SECRET)
    assert _digest(database) == before_digest
    assert sorted(path.name for path in scratch.iterdir()) == before_files


def test_external_key_by_env_or_file_and_missing_key_fails(
    tmp_path: Path, demo_database: Path
) -> None:
    _source, backup, scratch, warnings = _make_backup_case(
        tmp_path, demo_database, EXTERNAL_KEY, sidecar=False
    )
    assert not backup.with_name(backup.name + ".secret_key").exists()
    assert not (scratch / "secret_key").exists()
    assert "secret_key_missing" in warnings

    by_env = _run_verifier(scratch, {"ASSETBOARD_SECRET_KEY": EXTERNAL_KEY})
    assert by_env.returncode == 0, by_env.stdout + by_env.stderr
    assert "key source: ASSETBOARD_SECRET_KEY" in by_env.stdout
    _assert_no_secrets(by_env, EXTERNAL_KEY, NOTIFICATION_URL, PROVIDER_SECRET, TOTP_SECRET)

    key_file = tmp_path / "external-drill-key.txt"
    key_file.write_text(EXTERNAL_KEY + "\n", encoding="utf-8")
    key_file.chmod(0o600)
    by_file = _run_verifier(scratch, {"ASSETBOARD_SECRET_KEY_FILE": str(key_file)})
    assert by_file.returncode == 0, by_file.stdout + by_file.stderr
    assert "key source: ASSETBOARD_SECRET_KEY_FILE" in by_file.stdout
    _assert_no_secrets(by_file, EXTERNAL_KEY, NOTIFICATION_URL, PROVIDER_SECRET, TOTP_SECRET)

    missing = _run_verifier(scratch)
    assert missing.returncode != 0
    assert "FAIL encrypted settings:" in missing.stdout
    assert "no sidecar secret_key" in missing.stdout
    assert "Recovery check FAILED" in missing.stdout
    _assert_no_secrets(missing, EXTERNAL_KEY, NOTIFICATION_URL, PROVIDER_SECRET, TOTP_SECRET)

    both = _run_verifier(
        scratch,
        {
            "ASSETBOARD_SECRET_KEY": EXTERNAL_KEY,
            "ASSETBOARD_SECRET_KEY_FILE": str(key_file),
        },
    )
    assert both.returncode != 0
    assert "both ASSETBOARD_SECRET_KEY and ASSETBOARD_SECRET_KEY_FILE are set" in both.stdout
    _assert_no_secrets(both, EXTERNAL_KEY, NOTIFICATION_URL, PROVIDER_SECRET, TOTP_SECRET)


def test_unreadable_encrypted_values_fail_nonzero_without_leaking_secrets(
    tmp_path: Path, demo_database: Path
) -> None:
    _source, _backup, scratch, _warnings = _make_backup_case(
        tmp_path, demo_database, SIDECAR_KEY, sidecar=True
    )
    database = scratch / "assetboard.db"
    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE notification_channels SET url_encrypted = ?",
            ("unreadable-token-111",),
        )
        connection.execute(
            "UPDATE price_source_configs SET settings_encrypted = ?",
            ("unreadable-token-222",),
        )
        connection.execute(
            "UPDATE totp_factors SET encrypted_secret = ?",
            ("unreadable-token-333",),
        )
        connection.commit()

    result = _run_verifier(scratch)

    assert result.returncode != 0
    assert "PASS sqlite integrity_check: ok" in result.stdout
    assert "FAIL encrypted settings: 3 of 3 rows unreadable" in result.stdout
    assert "Recovery check FAILED" in result.stdout
    combined = result.stdout + result.stderr
    assert "unreadable-token-" not in combined
    _assert_no_secrets(result, SIDECAR_KEY, NOTIFICATION_URL, PROVIDER_SECRET, TOTP_SECRET)


def test_zero_encrypted_rows_is_explicit_and_needs_no_key(
    tmp_path: Path, demo_database: Path
) -> None:
    _source, backup, scratch, warnings = _make_backup_case(
        tmp_path, demo_database, EXTERNAL_KEY, sidecar=False, with_secrets=False
    )
    assert not backup.with_name(backup.name + ".secret_key").exists()
    assert "secret_key_missing" in warnings
    database = scratch / "assetboard.db"
    before_digest = _digest(database)
    before_files = sorted(path.name for path in scratch.iterdir())

    result = _run_verifier(scratch)

    assert result.returncode == 0, result.stdout + result.stderr
    assert "PASS encrypted settings: 0 rows" in result.stdout
    assert "nothing to decrypt" in result.stdout
    assert "Recovery check PASSED" in result.stdout
    assert not (scratch / "secret_key").exists()
    assert _digest(database) == before_digest
    assert sorted(path.name for path in scratch.iterdir()) == before_files


def test_missing_manual_opening_valuation_fails_nonzero(
    tmp_path: Path, demo_database: Path
) -> None:
    _source, _backup, scratch, _warnings = _make_backup_case(
        tmp_path, demo_database, SIDECAR_KEY, sidecar=True
    )
    database = scratch / "assetboard.db"
    with sqlite3.connect(database) as connection:
        item_id = connection.execute(
            "SELECT id FROM networth_items WHERE valuation_mode = 'manual' ORDER BY id LIMIT 1"
        ).fetchone()[0]
        connection.execute("DELETE FROM item_valuations WHERE item_id = ?", (item_id,))
        connection.commit()

    result = _run_verifier(scratch)

    assert result.returncode != 0
    assert "FAIL net-worth opening valuations:" in result.stdout
    assert "Recovery check FAILED" in result.stdout
    _assert_no_secrets(result, SIDECAR_KEY, NOTIFICATION_URL, PROVIDER_SECRET, TOTP_SECRET)
