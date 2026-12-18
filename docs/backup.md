# Backups and restore

AssetBoard keeps everything in one SQLite database. This page explains the automatic
backups, what they contain, how to restore one, and what a backup strategy for the rest of the
machine should look like.

> **A backup holds all your financial data.** Store copies encrypted, keep them off the machine
> and test a restore before you need one.

## What is backed up

The automatic job copies the database with SQLite's online backup API. The copy is consistent
even while the application is running and includes changes that are still in the write-ahead
log; only committed transactions are visible.

Two things are stored together:

- `<DATA_DIR>/backups/assetboard-<timestamp>.db` – the database.
- `<DATA_DIR>/backups/assetboard-<timestamp>.db.secret_key` – the instance secret key, when
  the key is stored in `<DATA_DIR>/secret_key`. The key decrypts two-factor secrets,
  notification URLs and price-provider credentials. Without it those values cannot be read
  after a restore.

The key has two possible homes, and a backup carries only the first one:

- **Stored key (`<DATA_DIR>/secret_key`)** – when neither `ASSETBOARD_SECRET_KEY` nor
  `ASSETBOARD_SECRET_KEY_FILE` supplies the key, AssetBoard generates it in `DATA_DIR` and each
  backup gets the matching `<backup>.secret_key` sidecar. Restore that sidecar with that
  database (and into the same scratch or live data directory as `secret_key`). A sidecar belongs
  to the encrypted values of the backup it sits beside; do not mix it with another backup.
- **External key (`ASSETBOARD_SECRET_KEY` or `ASSETBOARD_SECRET_KEY_FILE`)** – the key is read
  from the environment or a file kept outside `DATA_DIR` (`_FILE` is the file form; setting both
  is refused). The backup job does not copy the external key into a sidecar; it writes one only
  when `<DATA_DIR>/secret_key` holds the same key and is copied as a stored key. Keep the
  environment file or secret file in the same protected, off-host configuration backup; when
  restoring, provide the matching key through the same variable or `_FILE` form. A database
  restored without that key leaves two-factor secrets, notification URLs and provider
  credentials unreadable.

If an external key differs from a stale `<DATA_DIR>/secret_key`, the job does not copy the file:
keep the environment or secret file in your own configuration backup. A copy failure is recorded
as a failed backup rather than a success without a readable key.

Settings such as `BASE_URL`, SMTP credentials, OIDC client secrets and `TRUSTED_PROXIES` are
environment or configuration values, not database rows. Back them up separately.

## Schedule and retention

- One scheduled copy a day at **03:30 UTC**.
- The job starts the first time the application runs and then daily. A restart makes a backup
  if the last successful scheduled one is at least 24 hours old; the daily tick skips a copy
  made within the previous hour, so a restart around 03:30 does not make two backups.
- `ASSETBOARD_SCHEDULER_ENABLED=false` turns off every scheduled job, including backups.
  "Back up now" still works.
- Failures are recorded on Instance settings and sent to every enabled notification channel of
  active instance administrators. A failure with no such channel is only written to the log.

Retention is **grandfather-father-son**, counted by bucket rather than by age. Days, ISO weeks
and months are UTC, like the job:

| Setting | Default | Keeps |
| --- | ---: | --- |
| Daily backups | 7 | The newest scheduled copy of each of the 7 most recent days |
| Weekly backups | 4 | The newest scheduled copy of each of the 4 most recent ISO weeks |
| Monthly backups | 6 | The newest scheduled copy of each of the 6 most recent months |

One file can be the representative of a day, a week and a month at the same time, so the
defaults do not mean 17 separate files. After a few weeks a typical directory holds 7 daily
files, 3–4 older weekly files and up to 5 older monthly files.

Only **scheduled** copies are pruned. "Back up now" copies and the automatic pre-restore copy
are kept until you remove them yourself, which makes them reliable safety nets. Pruning
removes a database, its secret-key sidecar and its history row together.

Scheduled backups run in the application process, so the process (or the container) must be
running. The directory is created with mode 0700 and each file with mode 0600.

## Instance settings

Instance administrators open **User menu → Instance settings**:

- **Last backup**, **Last failure**, **Next scheduled backup** and the backup directory.
- **Back up now** opens a confirmation page; after your password (or a recent external
  sign-in) it makes a manual copy and records a `backup.created` audit event.
- **Download** next to a successful copy opens the same confirmation page; after confirmation
  it serves the database file and records a `backup.downloaded` audit event. The secret key is
  not included in the download; copy the `.secret_key` file from `<DATA_DIR>/backups/` as well
  when you need a complete standalone copy.
- **Backup retention** changes the three counts (0–365). Saving asks for your password, like
  the other instance settings.

The page lists the ten most recent attempts. A failed attempt shows its short error code; the
log has the exception class and stack trace.

Instance administrators can download every successful copy, and that file contains **all
workspaces** on the instance. Instance administration is therefore a whole-database privilege,
not a per-workspace one; give it only to people who may see every workspace's financial data.

## Restore a backup

A restore replaces the whole database. **Stop the application first**; a running instance has
the database, `-wal` and `-shm` files open and its writes would be lost or mixed with the
restored file.

### Native install

Run the command with the service's environment and data directory, not from a shell whose
working directory happens to contain a `data/` folder:

```bash
sudo systemctl stop assetboard
sudo systemd-run --quiet --wait --pty --collect \
  -p User=assetboard -p Group=assetboard \
  -p EnvironmentFile=/etc/assetboard/assetboard.env \
  -E ASSETBOARD_ENV=prod -E ASSETBOARD_DATA_DIR=/var/lib/assetboard \
  /opt/assetboard/current/bin/assetboard restore \
    --data-dir /var/lib/assetboard \
    /var/lib/assetboard/backups/assetboard-20261117T033000Z.db
sudo systemctl start assetboard
```

`assetboard restore` refuses to run against the default relative `./data` directory when
neither `--data-dir`/`--database-url` nor `ASSETBOARD_DATA_DIR` is given, so a forgotten
environment cannot silently create and "restore" into a new database beside your shell.

### Container

The file must be reachable inside the container. Either use a backup in the mounted data
directory, or copy one in temporarily:

```bash
docker compose -f compose.example.yaml stop assetboard
docker compose -f compose.example.yaml cp ./assetboard-20261117T033000Z.db \
    assetboard:/data/restore.db
docker compose -f compose.example.yaml run --rm assetboard \
    python -m assetboard restore /data/restore.db
docker compose -f compose.example.yaml start assetboard
```

(`run` builds a one-off container with the same volume; adjust the service name to yours.)

### What the command checks

Before touching the live database, `assetboard restore`:

1. refuses a non-SQLite configuration (PostgreSQL deployments use `pg_restore`, see below);
2. refuses a missing file, the live database itself, a backup with a non-empty `-wal` file
   beside it (copy a live database with the SQLite backup API instead) and a live database
   with a `-wal` file (stop the application first; a stale zero-length file left by a crash may
   be removed after you are sure no process is using the database);
3. runs `PRAGMA integrity_check` and `PRAGMA foreign_key_check`;
4. requires the `users`, `workspaces` and `alembic_version` tables and compares the schema
   revision with the migrations shipped in this version:
   - **older** – the backup is accepted and migrated to the current schema after the copy;
   - **current** – accepted as is;
   - **newer or unknown** – refused, because an older application cannot safely read a newer
     schema;
5. makes an automatic **pre-restore backup** in `<DATA_DIR>/backups/` (origin
   “pre-restore”), with the secret key sidecar, before replacing anything. If the current
   database is too damaged for SQLite's online copy or its integrity check, a raw file copy is
   kept instead and the command warns that the copy is unverified; a damaged database
   therefore never blocks its own recovery.

If the schema migration fails after the copy, the pre-restore backup is put back and the
command exits with an error. The pre-restore copy is recorded on Instance settings after a
successful restore, or after the original database is put back when migrations fail (when the
history can still be written); it is never pruned automatically.

If `<backup>.secret_key` exists and the instance key comes from `<DATA_DIR>/secret_key`, the
key is restored too. If the key comes from the environment, the existing environment value is
kept and the command warns you to check that it is the key the backup was made with.

Finally, start the application and sign in. A backup from an older release is migrated at
startup as usual; the restore command already applies the migrations, so it starts current.

## Volume snapshots

A filesystem snapshot is a good second layer, but it is not automatically an
application-consistent SQLite backup while the app is running:

- **Stop the application, then snapshot.** This is the simplest reliable method. All data is
  in the volume and SQLite closes cleanly.
- **Snapshot a running container only if the snapshot is atomic for the whole volume.** SQLite
  recovers a database after a crash, but copying only `assetboard.db` while the app is running
  can miss commits that are still in `assetboard.db-wal`. If you snapshot live, include the
  `-wal` and `-shm` files and restore them together; the backup API job above is safer.
- **Docker/Podman volume snapshots** depend on the storage driver. Stop the container first,
  or use the built-in backup and copy `<DATA_DIR>/backups` out of the volume.
- **Proxmox LXC / VM backups** are reliable in **stop** mode. Snapshot mode captures the disk
  consistently at the block level but the app is still running; treat it as crash-consistent
  and keep the in-app backups as well. See the
  [Proxmox guide](install/proxmox-lxc.md#backups).
- **ZFS/Btrfs/LVM snapshots** are atomic for the filesystem and therefore consistent at the
  block level. Take them with the app stopped when you can, and keep the secret key in the same
  snapshot.

A volume snapshot protects against a bad upgrade or a deleted volume; it does not protect
against a lost disk, a lost host or ransomware. That is what off-site copies are for.

## Off-site copies

Follow the 3-2-1 rule: at least three copies, on two kinds of media, with one off-site.

- Copy `<DATA_DIR>/backups/` (database and `.secret_key` sidecars together) to another machine,
  a NAS or object storage on a schedule. `restic`, `borg`, `rclone` or your NAS's snapshot
  replication all work; nothing in AssetBoard is tied to one tool.
- If the instance uses an external key (`ASSETBOARD_SECRET_KEY` or
  `ASSETBOARD_SECRET_KEY_FILE`), copy that key with the same encrypted backup set or keep it in
  a separate encrypted secret store; the database copy has no sidecar unless
  `<DATA_DIR>/secret_key` holds the same key, and a copy without its matching key cannot read
  encrypted values.
- Encrypt the destination. The database contains all financial records and the key sidecar
  decrypts other secrets stored in it.
- Do not sync the live database file with a file-sync client while the app runs. Sync the
  finished files in `<DATA_DIR>/backups`, or stop the app and sync the whole data directory.
- Keep at least one copy offline or on write-once storage, so a compromised host cannot delete
  every backup, and keep at least one copy on another host.
- Run the [recovery drill](#recovery-drill) regularly, for example once a quarter, from a
  scratch copy of an off-host backup. A backup that has never been restored is only a hope.
- Keep the configuration (Compose file, environment file, systemd unit, reverse-proxy config)
  and the secret key outside the data disk too, including the external key file if you use
  `ASSETBOARD_SECRET_KEY_FILE`.

The application makes no network connections for the backup copies themselves. Backup failure
notifications use the notification channels you configured (Apprise), and copying backups off
the machine is your responsibility and is never automated.

## Workspace archive and its omissions

A workspace archive (**Export and import** → **Download archive**) is a portable copy of one
workspace's financial data, not a full-instance backup. It omits users, memberships,
invitations, sessions and their sign-in data; the audit log; import batches and remembered
category mappings; notification delivery logs and provider error logs; per-user profile fields
(`birth_year`, `life_expectancy`, `sidebar_items`) and dashboard layouts (`DashboardPreference`);
instance settings and backup history; and the instance secret key. Notification channels travel
only in the owner's optional passphrase-encrypted `secrets.json.enc` member, and provider API
keys need that member too (otherwise key-requiring providers restore disabled). Loan schedules,
FIRE projections, sensitivity grids and derived net-worth history are recomputed from the
archived inputs, not stored. See
[Not in the archive](archive-format.md#not-in-the-archive-format-26) and
[Import and export](import-export.md#restoring-an-archive). A full-instance recovery therefore
needs a SQLite backup and its matching secret key, not only a workspace archive.

## Recovery drill

Run this drill before an upgrade and at least once a quarter. It proves that a backup is
readable and that the encrypted values in it decrypt with the key you actually keep. It never
writes to the live `DATA_DIR`. Record the date, source, commands and result in the
[recovery drill record](release-checklist.md#recovery-drill-record) (tracked in
[#83](https://github.com/LexanderPL/AssetBoard/issues/83)); the record is maintenance evidence,
not a v1.0 release row.

### Rollback

- **Upgrade or schema rollback:** stop the application and restore the pre-upgrade database
  together with its matching secret key — the `.secret_key` sidecar when the key lived in
  `<DATA_DIR>/secret_key`, or the same external `ASSETBOARD_SECRET_KEY`/
  `ASSETBOARD_SECRET_KEY_FILE` when the key lives outside the data directory — then start the
  older release. Never run `alembic downgrade` against a real database and never point an older
  release at a database already migrated by a newer one; schema rollback is a database restore,
  not an in-place downgrade. Anything entered after the backup is lost with the rollback.
- **Workspace archive rollback:** rolling back a workspace archive restore or merge (and CSV
  imports) is available only as **Roll back import** in **Recent imports** on **Export and
  import**, with the limits in [Rolling back an import](import-export.md#rolling-back-an-import).
  It is not a schema or instance rollback and cannot bring back data omitted from the archive
  (see [Workspace archive and its omissions](#workspace-archive-and-its-omissions)). Use the
  pre-upgrade database backup for that.

### Isolated dry run

**Stop writers before copying.** Stop the service or container before making a raw copy of a
live data directory, and never copy `assetboard.db` alone from a running app (recent commits can
sit in `assetboard.db-wal`). Prefer the in-app backup, the SQLite backup API shown under
[Backups](deployment.md#backups), or a stopped copy. Work in a private scratch directory from
`mktemp -d`, never in the live `DATA_DIR`, and remove the scratch copy afterwards because it
contains your data and key.

Synthetic rehearsal (no live data; works from a clean checkout):

```bash
docker build --build-arg VERSION=v0.0.0-drill -t assetboard:recovery-drill .
scripts/release_checks.sh backup-restore assetboard:recovery-drill
```

The script creates a disposable container and volume, seeds an administrator and the
deterministic [demo workspace](demo-mode.md), takes an online SQLite backup with its
`secret_key`, restores both into a clean volume with `assetboard restore`, signs in with the
original account and compares the data and key hash. For the upgrade path use
`scripts/release_checks.sh upgrade <previous-image> assetboard:recovery-drill` (add
`--require-migration` with an older tag); use the `IMAGE`, `PREVIOUS_TAG` and
`OLDER_SCHEMA_TAG` parameters from
[Release checklist — candidate checks](release-checklist.md#2-candidate-checks-before-the-tag).
Both commands use disposable volumes and clean up their containers and temporary directories.

Real backup rehearsal:

```bash
SCRATCH=$(mktemp -d)
chmod 700 "$SCRATCH"
# Stop the app first (for example systemctl stop assetboard, or
# docker compose -f compose.example.yaml stop assetboard).
# Restore the backup into the scratch directory only, never into live DATA_DIR:
uv run assetboard restore --data-dir "$SCRATCH" /path/to/assetboard-20261117T033000Z.db
```

`assetboard restore` checks the backup, applies pending migrations to the scratch copy and
copies the `.secret_key` sidecar when one sits beside the backup. With an external key and no
`<DATA_DIR>/secret_key`, there is no sidecar and the restore warns `secret_key_missing`; if a
sidecar exists while the key is set externally it warns `secret_key_env`. Provide the matching
key through `ASSETBOARD_SECRET_KEY` or `ASSETBOARD_SECRET_KEY_FILE` for the verification step.
Then run the read-only verification command:

```bash
uv run python - "$SCRATCH" <<'PY'
from __future__ import annotations

import logging
import os
import sqlite3
import sys
from pathlib import Path
from urllib.parse import quote

logging.disable(logging.CRITICAL)

from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from assetboard.clock import Clock
from assetboard.config import Settings
from assetboard.db.migrate import alembic_config
from assetboard.db.models.identity import Membership, User, Workspace
from assetboard.db.models.notifications import NotificationChannel
from assetboard.db.models.prices import PriceSourceConfig
from assetboard.db.models.totp import TotpFactor
from assetboard.db.repositories import InstallmentPlanRepository, LoanRepository
from assetboard.services import loan_schedule, totp
from assetboard.services.context import Context, Role, UserRef, WorkspaceRef
from assetboard.services.networth import load_item_histories
from assetboard.services.notifications import decrypt_url
from assetboard.services.portfolio import portfolio_page
from assetboard.services.price_sources import provider_settings


def load_key(scratch: Path) -> tuple[str | None, str]:
    env_secret = os.environ.get("ASSETBOARD_SECRET_KEY")
    env_file = os.environ.get("ASSETBOARD_SECRET_KEY_FILE")
    if env_secret and env_file:
        return None, "both ASSETBOARD_SECRET_KEY and ASSETBOARD_SECRET_KEY_FILE are set"
    if env_file:
        try:
            key = Path(env_file).read_text(encoding="utf-8").rstrip("\r\n").strip()
        except OSError:
            return None, "ASSETBOARD_SECRET_KEY_FILE cannot be read"
        source = "ASSETBOARD_SECRET_KEY_FILE"
    elif env_secret:
        key = env_secret.strip()
        source = "ASSETBOARD_SECRET_KEY"
    else:
        sidecar = scratch / "secret_key"
        if not sidecar.is_file():
            return None, "no sidecar secret_key in the scratch data directory and no external key"
        try:
            key = sidecar.read_text(encoding="utf-8").strip()
        except OSError:
            return None, "the sidecar secret_key cannot be read"
        source = "sidecar secret_key file"
    if len(key) < 32:
        return None, f"{source} is shorter than 32 characters"
    return key, source


def main() -> int:
    if len(sys.argv) != 2:
        print("FAIL usage: python - SCRATCH_DATA_DIR")
        return 2
    scratch = Path(sys.argv[1]).expanduser().resolve()
    database = scratch / "assetboard.db"
    problems: list[str] = []
    if not database.is_file():
        print(f"FAIL database file not found in {scratch}")
        print("Recovery check FAILED: 1 check(s) failed")
        return 1

    try:
        connection = sqlite3.connect(
            f"file:{quote(str(database), safe='/')}?mode=ro", uri=True, timeout=30
        )
        try:
            connection.execute("PRAGMA busy_timeout=30000")
            integrity = connection.execute("PRAGMA integrity_check").fetchall()
            foreign_keys = connection.execute("PRAGMA foreign_key_check").fetchall()
            revisions = tuple(
                sorted(
                    str(row[0])
                    for row in connection.execute(
                        "SELECT version_num FROM alembic_version"
                    ).fetchall()
                )
            )
        finally:
            connection.close()
    except sqlite3.DatabaseError as exc:
        print(f"FAIL sqlite read: {type(exc).__name__}")
        print("Recovery check FAILED: 1 check(s) failed")
        return 1

    if integrity == [("ok",)]:
        print("PASS sqlite integrity_check: ok")
    else:
        print(f"FAIL sqlite integrity_check: {len(integrity)} problem(s)")
        problems.append("integrity_check")
    if not foreign_keys:
        print("PASS sqlite foreign_key_check: 0 violations")
    else:
        print(f"FAIL sqlite foreign_key_check: {len(foreign_keys)} violation(s)")
        problems.append("foreign_key_check")

    database_url = f"sqlite:///file:{quote(str(database), safe='/')}?mode=ro&uri=true"
    settings_for_alembic = Settings.model_construct(
        data_dir=scratch, database_url=database_url
    )
    heads = tuple(
        sorted(ScriptDirectory.from_config(alembic_config(settings_for_alembic)).get_heads())
    )
    if revisions and set(revisions) == set(heads):
        print(f"PASS alembic revision: {', '.join(revisions)} (matches shipped head)")
    else:
        print(
            "FAIL alembic revision: database="
            f"{','.join(revisions) or 'none'} head={','.join(heads) or 'none'}"
        )
        problems.append("alembic_revision")

    engine = create_engine(database_url)
    factory = sessionmaker(engine, class_=Session, expire_on_commit=False)
    try:
        with factory() as session:
            channels = list(
                session.scalars(select(NotificationChannel).order_by(NotificationChannel.id))
            )
            providers = list(
                session.scalars(
                    select(PriceSourceConfig)
                    .where(PriceSourceConfig.settings_encrypted.is_not(None))
                    .order_by(PriceSourceConfig.id)
                )
            )
            factors = list(session.scalars(select(TotpFactor).order_by(TotpFactor.user_id)))
            workspace_count = len(session.scalars(select(Workspace)).all())
            owner_rows = session.execute(
                select(Workspace, User)
                .join(Membership, Membership.workspace_id == Workspace.id)
                .join(User, User.id == Membership.user_id)
                .where(Membership.role == "owner")
                .order_by(Workspace.created_at, Workspace.id, User.created_at, User.id)
            ).all()
            contexts: list[Context] = []
            seen: set[object] = set()
            for workspace, user in owner_rows:
                if workspace.id in seen:
                    continue
                seen.add(workspace.id)
                contexts.append(
                    Context(
                        user=UserRef(
                            id=user.id,
                            email=user.email,
                            display_name=user.display_name,
                            locale=user.locale,
                            is_instance_admin=user.is_instance_admin,
                            is_demo=user.is_demo,
                        ),
                        workspace=WorkspaceRef(
                            id=workspace.id,
                            name=workspace.name,
                            base_currency=workspace.base_currency,
                            locale=workspace.locale,
                            timezone=workspace.timezone,
                            country_code=workspace.country_code,
                            require_two_factor=workspace.require_two_factor,
                            taxes_enabled=workspace.taxes_enabled,
                            upcoming_days=workspace.upcoming_days,
                            is_demo=workspace.is_demo,
                        ),
                        role=Role.OWNER,
                        clock=Clock(),
                        second_factor_verified=True,
                    )
                )

            total_encrypted = len(channels) + len(providers) + len(factors)
            if total_encrypted == 0:
                print(
                    "PASS encrypted settings: 0 rows "
                    "(no encrypted values present; nothing to decrypt)"
                )
            else:
                key, key_source = load_key(scratch)
                if key is None:
                    print(
                        f"FAIL encrypted settings: {total_encrypted} row(s) present but "
                        f"{key_source}"
                    )
                    problems.append("encrypted_settings")
                else:
                    settings = Settings.model_construct(
                        data_dir=scratch, database_url=database_url, secret_key=key
                    )
                    bad_channels = bad_providers = bad_factors = 0
                    for row in channels:
                        try:
                            readable = decrypt_url(settings, row.id, row.url_encrypted) is not None
                        except Exception:
                            readable = False
                        if not readable:
                            bad_channels += 1
                    for row in providers:
                        try:
                            readable = provider_settings(settings, row) is not None
                        except Exception:
                            readable = False
                        if not readable:
                            bad_providers += 1
                    for row in factors:
                        try:
                            readable = (
                                totp.decrypt_secret(settings, row.user_id, row.encrypted_secret)
                                is not None
                            )
                        except Exception:
                            readable = False
                        if not readable:
                            bad_factors += 1
                    bad = bad_channels + bad_providers + bad_factors
                    if bad == 0:
                        print(
                            f"PASS encrypted settings: {total_encrypted} rows decrypted "
                            f"(notification={len(channels)}, provider={len(providers)}, "
                            f"totp={len(factors)}; key source: {key_source})"
                        )
                    else:
                        print(
                            f"FAIL encrypted settings: {bad} of {total_encrypted} rows "
                            f"unreadable (notification={bad_channels}/{len(channels)}, "
                            f"provider={bad_providers}/{len(providers)}, "
                            f"totp={bad_factors}/{len(factors)}; key source: {key_source})"
                        )
                        problems.append("encrypted_settings")

        print(f"Workspaces checked: {workspace_count}")
        manual_items = manual_opened = linked_items = 0
        schedule_loans = opening_ok = installment_plans = installment_ok = 0
        portfolio_rows = 0
        portfolio_failed = loans_failed = False
        for ctx in contexts:
            with factory() as session:
                histories = load_item_histories(session, ctx)
            for history in histories:
                if history.valuation_mode == "manual":
                    manual_items += 1
                    if history.valuations:
                        manual_opened += 1
                else:
                    linked_items += 1

            try:
                with factory() as session:
                    loan_rows = LoanRepository(session, ctx).ordered()
                for loan in loan_rows:
                    if loan.kind == "installment_plan":
                        installment_plans += 1
                        with factory() as session:
                            plan = InstallmentPlanRepository(session, ctx).for_loan(loan.id)
                        if (
                            plan is not None
                            and plan.installment_minor >= 0
                            and plan.remaining_count >= 0
                        ):
                            installment_ok += 1
                        continue
                    schedule_loans += 1
                    data = loan_schedule.loan_schedule(factory, ctx, loan.id)
                    if (
                        data.error_code is None
                        and data.schedule is not None
                        and data.summary is not None
                        and data.schedule.starting_balance.amount_minor >= 0
                        and (
                            not data.schedule.rows
                            or data.schedule.rows[0].opening == data.schedule.starting_balance
                        )
                    ):
                        opening_ok += 1
            except Exception:
                loans_failed = True

            try:
                page = portfolio_page(factory, ctx)
                portfolio_rows += len(page.valuation.rows)
            except Exception:
                portfolio_failed = True

        print(
            "Opening-balance assumption: AssetBoard has no account-opening-balance table; "
            "using earliest recorded net-worth valuations and loan opening balances."
        )
        if manual_items == manual_opened:
            print(
                f"PASS net-worth opening valuations: {manual_opened}/{manual_items} manual "
                f"items have an earliest valuation ({linked_items} linked items follow their "
                "target)"
            )
        else:
            print(
                f"FAIL net-worth opening valuations: {manual_opened}/{manual_items} manual "
                f"items have an earliest valuation ({linked_items} linked items follow their "
                "target)"
            )
            problems.append("net_worth_opening")
        if (
            not loans_failed
            and opening_ok == schedule_loans
            and installment_ok == installment_plans
        ):
            print(
                f"PASS loan opening balances and schedules: {opening_ok}/{schedule_loans} "
                f"schedule loans via loan_schedule; {installment_ok}/{installment_plans} "
                "installment plans"
            )
        else:
            print(
                f"FAIL loan opening balances and schedules: {opening_ok}/{schedule_loans} "
                f"schedule loans via loan_schedule; {installment_ok}/{installment_plans} "
                "installment plans"
            )
            problems.append("loan_opening_schedules")
        if portfolio_failed:
            print("FAIL sample holdings: portfolio service raised an error")
            problems.append("sample_holdings")
        else:
            print(
                f"PASS sample holdings: portfolio service loaded {portfolio_rows} "
                "holding row(s)"
            )
    finally:
        engine.dispose()

    if problems:
        print(f"Recovery check FAILED: {len(problems)} check(s) failed")
        return 1
    print("Recovery check PASSED")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception as exc:
        print(f"FAIL recovery check raised {type(exc).__name__}")
        print("Recovery check FAILED: 1 check(s) failed")
        raise SystemExit(1) from None
PY
```

The command opens the scratch database read-only, prints only counts and pass/fail lines (never
amounts, secrets, tokens or URLs), and exits non-zero on an integrity, schema, opening-balance,
sample portfolio/loan-schedule or encrypted-settings failure. It reports
`encrypted settings: 0 rows` explicitly when there is nothing encrypted to decrypt.

**No account-opening-balance assumption.** AssetBoard has no account-opening-balance table: the
drill verifies opening balances through the earliest recorded net-worth valuation of each manual
item plus each loan's opening balance from its schedule or terms; linked net-worth items follow
their target. Finally delete the scratch copy (`rm -rf "$SCRATCH"`).

## PostgreSQL

The built-in job, the download button and `assetboard restore` are SQLite-only. When a
PostgreSQL database is configured (not yet supported by the configuration layer), the Instance
settings page explains that backups are managed by PostgreSQL and disables the controls. Use
the standard tools instead:

```bash
pg_dump --format=custom --file=assetboard-$(date -u +%Y%m%dT%H%M%SZ).dump assetboard
pg_restore --clean --if-exists --dbname=assetboard assetboard-20261117T033000Z.dump
```

Store the dump and the database credentials together; `pg_dump` does not contain the
application secret key either.
