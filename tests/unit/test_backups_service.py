"""Database backup, retention, notification and restore services (F9.4)."""

from __future__ import annotations

import os
import shutil
import sqlite3
import threading
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import time as day_time
from datetime import timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from assetboard.clock import FixedClock
from assetboard.config import Settings
from assetboard.db.base import WorkspaceScopedMixin
from assetboard.db.engine import create_database_engine
from assetboard.db.migrate import alembic_config, schema_state, upgrade_database
from assetboard.db.models.backups import BackupRun
from assetboard.db.models.identity import (
    ExternalIdentity,
    InstanceSettings,
    Membership,
    User,
    Workspace,
)
from assetboard.db.models.notifications import EmailDelivery, NotificationPreference
from assetboard.domain.backups import RetentionPolicy
from assetboard.services import backups
from assetboard.services.backups import (
    ERROR_COPY_FAILED,
    ERROR_DATABASE_MISSING,
    ERROR_NOT_ASSETBOARD,
    ERROR_SECRET_KEY,
    BackupError,
    BackupUnavailable,
    RestoreError,
    build_panel,
    create_backup,
    download_path,
    inspect_backup,
    prune_scheduled_backups,
    restore_backup,
    run_scheduled_backup,
    scheduled_backup_due,
    sqlite_database_path,
    verify_database,
)


@dataclass
class Env:
    settings: Settings
    engine: Engine
    factory: sessionmaker[Session]
    clock: FixedClock
    database: Path


@pytest.fixture
def env(tmp_path: Path, migrated_database_template: Path) -> Iterator[Env]:
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    database = data_dir / "assetboard.db"
    shutil.copyfile(migrated_database_template, database)
    settings = Settings(
        _env_file=None,
        data_dir=data_dir,
        database_url=f"sqlite:///{database}",
    )
    engine = create_database_engine(settings.database_url or "")
    clock = FixedClock("2026-03-01T12:00:00+00:00")
    factory = sessionmaker(engine, class_=Session, info={"clock": clock}, expire_on_commit=False)
    try:
        yield Env(settings, engine, factory, clock, database)
    finally:
        engine.dispose()


def _user(session: Session, email: str) -> User:
    user = User(email=email, display_name="Test", is_active=True)
    session.add(user)
    session.flush()
    return user


def _workspace(session: Session) -> Workspace:
    workspace = Workspace(name="Home", base_currency="EUR", locale="en", timezone="UTC")
    session.add(workspace)
    session.flush()
    return workspace


def _email_member(session: Session, user: User, workspace: Workspace) -> None:
    user.notification_verified_id = uuid4()
    user.notification_verified_address = user.email
    session.add(Membership(workspace_id=workspace.id, user_id=user.id, role="viewer"))
    session.flush()
    session.add(
        NotificationPreference(
            workspace_id=workspace.id,
            user_id=user.id,
            enabled=True,
            mode="digest",
            digest_time=day_time(9),
            default_lead_days=3,
            notify_due_soon=True,
            notify_overdue=True,
            notify_work_logs=True,
            include_amounts=False,
        )
    )


def _sqlite_header(path: Path) -> bytes:
    with path.open("rb") as stream:
        return stream.read(16)


def test_backup_runs_are_instance_level_not_workspace_data() -> None:
    assert not hasattr(BackupRun, "workspace_id")
    assert not issubclass(BackupRun, WorkspaceScopedMixin)


def test_sqlite_path_and_postgres_refusal(env: Env, tmp_path: Path) -> None:
    assert sqlite_database_path(env.settings) == env.database
    postgres = Settings.model_construct(data_dir=tmp_path, database_url="postgresql://user@host/db")
    assert sqlite_database_path(postgres) is None
    with pytest.raises(BackupUnavailable):
        create_backup(env.factory, postgres, env.clock)
    with env.factory() as session:
        assert session.scalars(select(BackupRun)).all() == []


def test_backup_is_a_verified_standalone_sqlite_file_and_records_the_run(env: Env) -> None:
    with env.factory.begin() as session:
        _user(session, "backup@example.com")
    result = create_backup(env.factory, env.settings, env.clock, origin="manual")
    assert result.path.is_file()
    assert _sqlite_header(result.path) == b"SQLite format 3\x00"
    assert os.stat(result.path).st_mode & 0o777 == 0o600
    assert not result.path.with_name(result.path.name + "-wal").exists()
    verify_database(result.path)
    with env.factory() as session:
        run = session.get(BackupRun, result.id)
        assert run is not None
        assert (run.status, run.origin, run.path, run.size_bytes) == (
            "ok",
            "manual",
            result.path.name,
            result.path.stat().st_size,
        )
        assert run.finished_at is not None
        assert run.error is None
    panel = build_panel(env.factory, env.settings, env.clock)
    assert panel.available is True
    assert panel.last_success is not None and panel.last_success.downloadable is True


def test_backup_copies_the_stored_secret_key_beside_it(env: Env) -> None:
    key_file = env.settings.data_dir / "secret_key"
    key_file.write_text("stored-key-0123456789abcdefghijklmn", encoding="utf-8")
    result = create_backup(env.factory, env.settings, env.clock, origin="manual")
    sidecar = result.path.with_name(result.path.name + ".secret_key")
    assert sidecar.read_text(encoding="utf-8") == "stored-key-0123456789abcdefghijklmn"
    assert os.stat(sidecar).st_mode & 0o777 == 0o600


def test_a_configured_secret_key_is_not_written_to_the_backup_directory(
    tmp_path: Path, migrated_database_template: Path
) -> None:
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    database = data_dir / "assetboard.db"
    shutil.copyfile(migrated_database_template, database)
    settings = Settings(
        _env_file=None,
        data_dir=data_dir,
        database_url=f"sqlite:///{database}",
        secret_key="test-key-62c8ae2b244d92b6e809309",
    )
    engine = create_database_engine(settings.database_url or "")
    clock = FixedClock("2026-03-01T12:00:00+00:00")
    factory = sessionmaker(engine, class_=Session, info={"clock": clock}, expire_on_commit=False)
    try:
        result = create_backup(factory, settings, clock, origin="manual")
        assert not result.path.with_name(result.path.name + ".secret_key").exists()
    finally:
        engine.dispose()


def test_backup_is_consistent_under_concurrent_writes(env: Env) -> None:
    stop = threading.Event()
    errors: list[BaseException] = []

    def writer() -> None:
        engine = create_database_engine(env.settings.database_url or "")
        clock = env.clock
        factory = sessionmaker(
            engine, class_=Session, info={"clock": clock}, expire_on_commit=False
        )
        try:
            for index in range(60):
                if stop.is_set():
                    break
                with factory.begin() as session:
                    user = _user(session, f"concurrent-{index}@example.com")
                    session.add(
                        ExternalIdentity(
                            user_id=user.id,
                            provider="https://idp.example",
                            subject=f"subject-{index}",
                        )
                    )
                time.sleep(0.002)
        except BaseException as exc:  # noqa: BLE001 - the assertion below reports it
            errors.append(exc)
        finally:
            engine.dispose()

    thread = threading.Thread(target=writer, daemon=True)
    thread.start()
    try:
        for _ in range(6):
            result = create_backup(env.factory, env.settings, env.clock, origin="manual")
            verify_database(result.path)
            with sqlite3.connect(result.path) as connection:
                users, identities = connection.execute(
                    "SELECT (SELECT count(*) FROM users), "
                    "(SELECT count(*) FROM external_identities)"
                ).fetchone()
            assert users == identities
            assert users >= 0
            time.sleep(0.01)
    finally:
        stop.set()
        thread.join(timeout=30)
    assert not thread.is_alive()
    assert errors == []


def test_scheduled_due_uses_the_fixed_clock(env: Env) -> None:
    assert scheduled_backup_due(env.factory, env.clock) is True
    now = env.clock.now()
    with env.factory.begin() as session:
        session.add(
            BackupRun(
                id=uuid4(),
                started_at=now - timedelta(hours=23),
                finished_at=now - timedelta(hours=23),
                status="ok",
                origin="scheduled",
                path="recent.db",
                size_bytes=1,
            )
        )
    assert scheduled_backup_due(env.factory, env.clock) is False
    with env.factory.begin() as session:
        session.scalars(
            select(BackupRun).where(BackupRun.origin == "scheduled")
        ).one().started_at = now - timedelta(hours=25)
    assert scheduled_backup_due(env.factory, env.clock) is True


def test_retention_prunes_only_scheduled_files_and_records(env: Env) -> None:
    directory = env.settings.data_dir / "backups"
    directory.mkdir()
    now = env.clock.now()
    with env.factory.begin() as session:
        for index in range(6):
            name = f"daily-{index}.db"
            (directory / name).write_bytes(b"database")
            origin = "scheduled" if index < 4 else "manual"
            session.add(
                BackupRun(
                    id=uuid4(),
                    started_at=now - timedelta(days=index),
                    finished_at=now - timedelta(days=index),
                    status="ok",
                    origin=origin,
                    path=name,
                    size_bytes=8,
                )
            )
        pre = "pre-restore.db"
        (directory / pre).write_bytes(b"database")
        session.add(
            BackupRun(
                id=uuid4(),
                started_at=now - timedelta(days=100),
                finished_at=now - timedelta(days=100),
                status="ok",
                origin="pre_restore",
                path=pre,
                size_bytes=8,
            )
        )
    removed = prune_scheduled_backups(
        env.factory, env.settings, now, RetentionPolicy(daily=2, weekly=1, monthly=1)
    )
    assert set(removed) == {"daily-2.db", "daily-3.db"}
    assert (directory / "daily-0.db").is_file()
    assert (directory / "daily-1.db").is_file()
    assert (directory / pre).is_file()
    assert (directory / "daily-4.db").is_file()
    assert (directory / "daily-5.db").is_file()
    with env.factory() as session:
        paths = {run.path for run in session.scalars(select(BackupRun))}
    assert paths == {"daily-0.db", "daily-1.db", "daily-4.db", "daily-5.db", pre}


def test_retention_closes_interrupted_running_rows(env: Env) -> None:
    now = env.clock.now()
    with env.factory.begin() as session:
        session.add(
            BackupRun(
                id=uuid4(),
                started_at=now - timedelta(hours=5),
                status="running",
                origin="scheduled",
            )
        )
    prune_scheduled_backups(env.factory, env.settings, now, RetentionPolicy())
    with env.factory() as session:
        run = session.scalars(select(BackupRun)).one()
        assert (run.status, run.error) == ("failed", "interrupted")
        assert run.finished_at == now


def test_failure_queues_one_email_per_eligible_administrator_and_records_run(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = env.settings.model_copy(update={"smtp_host": "smtp.example.test"})
    with env.factory.begin() as session:
        schedules = session.get(InstanceSettings, 1)
        assert schedules is not None
        schedules.email_notifications_enabled = True
        admin = _user(session, "admin@example.com")
        admin.is_instance_admin = True
        workspace = _workspace(session)
        _email_member(session, admin, workspace)
        _email_member(session, admin, _workspace(session))
        for email, is_admin, is_active in (
            ("member@example.com", False, True),
            ("inactive-admin@example.com", True, False),
        ):
            user = _user(session, email)
            user.is_instance_admin = is_admin
            user.is_active = is_active
            _email_member(session, user, workspace)
        unverified = _user(session, "unverified-admin@example.com")
        unverified.is_instance_admin = True
        _email_member(session, unverified, workspace)
        unverified.notification_verified_id = None
        admin_id = admin.id

    def fail(_source: Path, _destination: Path) -> None:
        raise BackupError(ERROR_COPY_FAILED)

    monkeypatch.setattr("assetboard.services.backups._copy_database", fail)
    with pytest.raises(BackupError):
        create_backup(env.factory, settings, env.clock)
    with env.factory() as session:
        run = session.scalars(select(BackupRun)).one()
        assert (run.status, run.error, run.path) == ("failed", ERROR_COPY_FAILED, None)
        delivery = session.scalars(select(EmailDelivery)).one()
        assert (delivery.kind, delivery.params, delivery.user_id) == (
            "backup_failure",
            {"code": ERROR_COPY_FAILED},
            admin_id,
        )


def test_failure_without_email_setup_only_logs(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(_source: Path, _destination: Path) -> None:
        raise BackupError(ERROR_COPY_FAILED)

    monkeypatch.setattr("assetboard.services.backups._copy_database", fail)
    with pytest.raises(BackupError):
        create_backup(env.factory, env.settings, env.clock)
    with env.factory() as session:
        assert session.scalars(select(EmailDelivery)).all() == []


def test_download_path_refuses_rows_outside_the_backup_directory(env: Env) -> None:
    with env.factory.begin() as session:
        run = BackupRun(
            id=uuid4(),
            started_at=env.clock.now(),
            finished_at=env.clock.now(),
            status="ok",
            origin="manual",
            path="../outside.db",
            size_bytes=1,
        )
        session.add(run)
    assert download_path(env.factory, env.settings, run.id) is None


def test_restore_round_trip_saves_a_pre_restore_copy(env: Env) -> None:
    with env.factory.begin() as session:
        user = _user(session, "restored@example.com")
        original_id = user.id
    backup = create_backup(env.factory, env.settings, env.clock, origin="manual")
    with env.factory.begin() as session:
        session.delete(session.get(User, original_id))
        _user(session, "changed@example.com")
    env.engine.dispose()
    result = restore_backup(env.settings, backup.path, env.clock)
    assert result.migrated is False
    assert result.pre_restore is not None and result.pre_restore.is_file()
    with env.factory() as session:
        emails = set(session.scalars(select(User.email)))
        assert emails == {"restored@example.com"}
        pre_run = session.scalars(select(BackupRun).where(BackupRun.origin == "pre_restore")).one()
        assert pre_run.path == result.pre_restore.name
    with sqlite3.connect(result.pre_restore) as connection:
        emails = {row[0] for row in connection.execute("SELECT email FROM users")}
    assert emails == {"changed@example.com"}


def test_restore_restores_the_secret_key_sidecar(env: Env) -> None:
    key_file = env.settings.data_dir / "secret_key"
    key_file.write_text("backup-key-0123456789abcdefghijklmn", encoding="utf-8")
    backup = create_backup(env.factory, env.settings, env.clock, origin="manual")
    env.engine.dispose()
    key_file.write_text("replacement-key-0123456789abcdefghijklmn", encoding="utf-8")
    result = restore_backup(env.settings, backup.path, env.clock)
    assert "secret_key_restored" in result.warnings
    assert key_file.read_text(encoding="utf-8") == "backup-key-0123456789abcdefghijklmn"


def test_restore_refuses_postgres_corrupt_and_newer_backups(env: Env, tmp_path: Path) -> None:
    postgres = Settings.model_construct(data_dir=tmp_path, database_url="postgresql://user@host/db")
    with pytest.raises(RestoreError) as postgres_error:
        restore_backup(postgres, env.database, env.clock)
    assert postgres_error.value.code == "not_sqlite"

    corrupt = tmp_path / "corrupt.db"
    corrupt.write_bytes(b"not a database")
    with pytest.raises(RestoreError) as corrupt_error:
        restore_backup(env.settings, corrupt, env.clock)
    assert corrupt_error.value.code == "integrity_failed"

    future = tmp_path / "future.db"
    with sqlite3.connect(future) as connection:
        connection.executescript(
            "CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL);"
            "CREATE TABLE users (id TEXT);"
            "CREATE TABLE workspaces (id TEXT);"
            "INSERT INTO alembic_version VALUES ('9999_future_revision');"
        )
    with pytest.raises(RestoreError) as future_error:
        restore_backup(env.settings, future, env.clock)
    assert future_error.value.code == "schema_newer"


def test_restore_refuses_while_the_live_database_has_a_write_ahead_log(env: Env) -> None:
    backup = create_backup(env.factory, env.settings, env.clock, origin="manual")
    live_wal = env.database.with_name(env.database.name + "-wal")
    live_wal.write_bytes(b"pending")
    try:
        with pytest.raises(RestoreError) as error:
            restore_backup(env.settings, backup.path, env.clock)
        assert error.value.code == "database_in_use"
    finally:
        live_wal.unlink(missing_ok=True)


def test_restore_migrates_an_older_schema(env: Env) -> None:
    env.engine.dispose()
    previous = "0079_email_notifications"
    command.downgrade(alembic_config(env.settings), previous)
    with env.factory.begin() as session:
        _user(session, "older@example.com")
    backup = create_backup(env.factory, env.settings, env.clock, origin="manual")
    assert inspect_backup(backup.path, env.settings).state == "older"
    env.engine.dispose()
    upgrade_database(env.settings)
    assert schema_state(env.settings) == "current"
    result = restore_backup(env.settings, backup.path, env.clock)
    assert result.migrated is True
    assert schema_state(env.settings) == "current"
    with env.factory() as session:
        assert session.scalars(select(User.email)).one() == "older@example.com"


def test_restore_refuses_a_backup_with_a_live_write_ahead_log(env: Env) -> None:
    backup = create_backup(env.factory, env.settings, env.clock, origin="manual")
    env.engine.dispose()
    sidecar = backup.path.with_name(backup.path.name + "-wal")
    sidecar.write_bytes(b"pending")
    try:
        with pytest.raises(RestoreError) as error:
            restore_backup(env.settings, backup.path, env.clock)
        assert error.value.code == "has_wal"
    finally:
        sidecar.unlink(missing_ok=True)


def test_inspection_rejects_a_file_without_alembic_metadata(env: Env, tmp_path: Path) -> None:
    empty = tmp_path / "empty.db"
    with sqlite3.connect(empty) as connection:
        connection.execute("CREATE TABLE users (id TEXT)")
    assert inspect_backup(empty, env.settings).state == "unknown"


def test_backup_copies_the_key_generated_at_startup(env: Env) -> None:
    assert env.settings.secret_key is None
    key = env.settings.ensure_secret_key()
    # ensure_secret_key() assigns the generated key, so model_fields_set claims the key is
    # configured; the sidecar decision must look at the file instead.
    assert "secret_key" in env.settings.model_fields_set
    result = create_backup(env.factory, env.settings, env.clock, origin="manual")
    sidecar = result.path.with_name(result.path.name + ".secret_key")
    assert sidecar.read_text(encoding="utf-8") == key


def test_a_stale_key_file_does_not_replace_a_configured_key(env: Env) -> None:
    (env.settings.data_dir / "secret_key").write_text(
        "stale-key-0123456789abcdefghijklmn", encoding="utf-8"
    )
    env.settings.secret_key = "configured-key-0123456789abcdefghijklmn"
    result = create_backup(env.factory, env.settings, env.clock, origin="manual")
    assert not result.path.with_name(result.path.name + ".secret_key").exists()


def test_backup_refuses_missing_empty_and_schema_less_sources(env: Env, tmp_path: Path) -> None:
    missing = tmp_path / "missing.db"
    empty = tmp_path / "empty.db"
    empty.write_bytes(b"")
    schema_less = tmp_path / "schema-less.db"
    with sqlite3.connect(schema_less) as connection:
        connection.execute("CREATE TABLE unrelated (id TEXT)")
    for path, code in (
        (missing, ERROR_DATABASE_MISSING),
        (empty, ERROR_DATABASE_MISSING),
        (schema_less, ERROR_NOT_ASSETBOARD),
    ):
        settings = Settings(
            _env_file=None,
            data_dir=env.settings.data_dir,
            database_url=f"sqlite:///{path}",
        )
        with pytest.raises(BackupError) as error:
            create_backup(env.factory, settings, env.clock, origin="manual")
        assert error.value.code == code
    assert not missing.exists()
    assert empty.stat().st_size == 0
    with env.factory() as session:
        assert session.scalars(select(BackupRun)).all() == []
    assert not list((env.settings.data_dir / "backups").glob("assetboard-*.db"))


def test_secret_key_copy_failure_fails_the_backup(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    (env.settings.data_dir / "secret_key").write_text(
        "stored-key-0123456789abcdefghijklmn", encoding="utf-8"
    )

    def fail(*_args: object, **_kwargs: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr("assetboard.services.backups.shutil.copyfile", fail)
    with pytest.raises(BackupError) as error:
        create_backup(env.factory, env.settings, env.clock, origin="manual")
    assert error.value.code == ERROR_SECRET_KEY
    with env.factory() as session:
        run = session.scalars(select(BackupRun)).one()
        assert (run.status, run.error, run.path) == ("failed", ERROR_SECRET_KEY, None)
    assert not list((env.settings.data_dir / "backups").glob("assetboard-manual-*.db"))


def test_concurrent_backups_do_not_collide(env: Env) -> None:
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(
            pool.map(
                lambda _index: create_backup(env.factory, env.settings, env.clock, origin="manual"),
                range(4),
            )
        )
    names = {result.path.name for result in results}
    assert len(names) == 4
    assert all(result.path.is_file() for result in results)
    with env.factory() as session:
        assert {run.path for run in session.scalars(select(BackupRun))} == names


def test_stale_temporary_files_are_removed(env: Env) -> None:
    directory = env.settings.data_dir / "backups"
    directory.mkdir()
    old = directory / ".backup-crashed.db.tmp"
    old.write_bytes(b"leftover")
    long_ago = (env.clock.now() - timedelta(days=2)).timestamp()
    os.utime(old, (long_ago, long_ago))
    fresh = directory / ".backup-running.db.tmp"
    fresh.write_bytes(b"another process")
    create_backup(env.factory, env.settings, env.clock, origin="manual")
    assert not old.exists()
    assert fresh.exists()


def test_panel_finds_last_success_and_failure_beyond_the_recent_rows(env: Env) -> None:
    now = env.clock.now()
    with env.factory.begin() as session:
        session.add(
            BackupRun(
                id=uuid4(),
                started_at=now - timedelta(days=30),
                finished_at=now - timedelta(days=30),
                status="ok",
                origin="scheduled",
                path="old-success.db",
                size_bytes=8,
            )
        )
        for index in range(12):
            session.add(
                BackupRun(
                    id=uuid4(),
                    started_at=now - timedelta(minutes=index),
                    finished_at=now - timedelta(minutes=index),
                    status="failed",
                    origin="scheduled",
                    error="copy_failed",
                )
            )
    panel = build_panel(env.factory, env.settings, env.clock)
    assert panel.last_success is not None
    assert panel.last_success.started_at == now - timedelta(days=30)
    assert panel.last_failure is not None
    assert panel.last_failure.started_at == now
    assert len(panel.runs) == 10


def test_all_zero_retention_is_replaced_by_the_defaults(env: Env) -> None:
    directory = env.settings.data_dir / "backups"
    directory.mkdir()
    (directory / "only.db").write_bytes(b"database")
    now = env.clock.now()
    with env.factory.begin() as session:
        session.add(
            BackupRun(
                id=uuid4(),
                started_at=now,
                finished_at=now,
                status="ok",
                origin="scheduled",
                path="only.db",
                size_bytes=8,
            )
        )
    removed = prune_scheduled_backups(env.factory, env.settings, now, RetentionPolicy(0, 0, 0))
    assert removed == ()
    assert (directory / "only.db").is_file()


def test_force_skips_a_scheduled_copy_from_the_last_hour(env: Env) -> None:
    first = run_scheduled_backup(env.factory, env.settings, env.clock, force=True)
    assert first is not None
    soon = FixedClock("2026-03-01T12:30:00+00:00")
    assert run_scheduled_backup(env.factory, env.settings, soon, force=True) is None
    later = FixedClock("2026-03-01T13:01:00+00:00")
    assert run_scheduled_backup(env.factory, env.settings, later, force=True) is not None


def test_restore_holds_queued_mail_and_cancels_verification(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    with env.factory.begin() as session:
        user = _user(session, "backup@example.com")
        workspace = _workspace(session)
        _email_member(session, user, workspace)
        user.notification_challenge_id = uuid4()
        for kind, status in (
            ("price_alert", "pending"),
            ("backup_failure", "sending"),
            ("verification", "pending"),
            ("reminder", "sent"),
        ):
            session.add(
                EmailDelivery(
                    workspace_id=workspace.id,
                    user_id=user.id,
                    kind=kind,
                    dedupe_key=kind,
                    status=status,
                    verification_id=user.notification_verified_id,
                    params={},
                    attempts=0,
                    available_at=env.clock.now(),
                )
            )
        user_id = user.id

    backup = create_backup(env.factory, env.settings, env.clock, origin="manual")
    env.engine.dispose()
    publish = backups._publish_database_file
    publish_checked = False
    expected_statuses = {
        "price_alert": "uncertain",
        "backup_failure": "uncertain",
        "verification": "cancelled",
        "reminder": "sent",
    }

    def check_before_publish(prepared: Path, target: Path) -> None:
        nonlocal publish_checked
        assert target == env.database
        with sqlite3.connect(prepared) as connection:
            assert dict(connection.execute("SELECT kind, status FROM email_deliveries")) == (
                expected_statuses
            )
        publish_checked = True
        publish(prepared, target)

    monkeypatch.setattr(backups, "_publish_database_file", check_before_publish)
    restored = restore_backup(env.settings, backup.path, env.clock)
    assert publish_checked
    assert "notification_deliveries_held" in restored.warnings
    with env.factory() as session:
        assert {job.kind: job.status for job in session.scalars(select(EmailDelivery))} == (
            expected_statuses
        )
        assert (user := session.get(User, user_id)) is not None
        assert user.notification_verified_id is not None
        assert user.notification_challenge_id is None


def test_restore_recovers_a_corrupt_live_database(env: Env) -> None:
    with env.factory.begin() as session:
        _user(session, "backup-source@example.com")
    backup = create_backup(env.factory, env.settings, env.clock, origin="manual")
    env.engine.dispose()
    corrupt = b"this is not a SQLite database"
    env.database.write_bytes(corrupt)
    result = restore_backup(env.settings, backup.path, env.clock)
    assert result.pre_restore is not None
    assert result.pre_restore.read_bytes() == corrupt
    assert "pre_restore_unverified" in result.warnings
    with sqlite3.connect(env.database) as connection:
        assert connection.execute("SELECT email FROM users").fetchone()[0] == (
            "backup-source@example.com"
        )


def test_restore_migration_failure_leaves_the_live_database_in_place(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    env.engine.dispose()
    command.downgrade(alembic_config(env.settings), "0079_email_notifications")
    with env.factory.begin() as session:
        _user(session, "older@example.com")
    backup = create_backup(env.factory, env.settings, env.clock, origin="manual")
    assert inspect_backup(backup.path, env.settings).state == "older"
    env.engine.dispose()
    upgrade_database(env.settings)
    with env.factory.begin() as session:
        for existing in session.scalars(select(User)):
            session.delete(existing)
        session.flush()
        _user(session, "current@example.com")
    env.engine.dispose()

    def fail(_settings: Settings) -> None:
        raise RuntimeError("migration failed")

    monkeypatch.setattr("assetboard.services.backups.upgrade_database", fail)
    with pytest.raises(RestoreError) as error:
        restore_backup(env.settings, backup.path, env.clock)
    assert error.value.code == "migration_failed"
    with env.factory() as session:
        assert set(session.scalars(select(User.email))) == {"current@example.com"}
        pre = session.scalars(select(BackupRun).where(BackupRun.origin == "pre_restore")).one()
        assert (env.settings.data_dir / "backups" / (pre.path or "")).is_file()


def test_a_deleted_scheduled_file_does_not_suppress_the_next_backup(env: Env) -> None:
    directory = env.settings.data_dir / "backups"
    directory.mkdir()
    path = directory / "recent.db"
    path.write_bytes(b"database")
    now = env.clock.now()
    with env.factory.begin() as session:
        session.add(
            BackupRun(
                id=uuid4(),
                started_at=now - timedelta(hours=1),
                finished_at=now - timedelta(hours=1),
                status="ok",
                origin="scheduled",
                path=path.name,
                size_bytes=8,
            )
        )
    assert scheduled_backup_due(env.factory, env.clock) is False
    path.unlink()
    assert scheduled_backup_due(env.factory, env.clock, settings=env.settings) is True
