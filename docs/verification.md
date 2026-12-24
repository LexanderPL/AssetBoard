# Verifying financial changes and maintaining releases

Use this guide when changing financial behaviour, archive/import handling, authentication or
release tooling. It maps each area to focused checks, shows a worked synthetic regression, and
covers browser tests, dependency review and upgrade rehearsals. User-facing rules and
architecture constraints remain in the feature guides, [AGENTS.md](../AGENTS.md) and the
[specifications](specs/00-overview.md).

Tests run offline: provider HTTP, OIDC, mail, update checks and links use fakes or recorded
fixtures, and browser tests use temporary databases and loopback servers. Never point a test or
verification instance at a real data directory, real accounts or a live third-party service.
All pytest commands below run single-core with `-n 1` (or `PYTEST_WORKERS=1` for `make`); keep
iterations small, then run the full gate before requesting review.

If you edit a `.po` catalog, run `make i18n-compile` before invoking `pytest` directly; the test
session refuses to start with stale compiled catalogs. Fresh setups from `make setup` already
compile them.

## Focused test map

Run commands from the repository root. `--no-cov` only skips coverage for focused runs; the full
gate still enforces the repository checks. Each area names the existing fixtures and oracles that
keep the tests synthetic and independent.

### Loans

See [Loans](loans.md) and the [M7 specification](specs/M7-loans-and-mortgage.md).

- Pure schedule/domain calculations, including the independent oracle:

  ```bash
  uv run pytest tests/unit/test_loans_domain.py tests/unit/test_loans_schedule.py \
    tests/unit/test_loans_schedule_oracle.py -q -n 1 --no-cov
  ```

- Loan services, payments, reconciliation, links, scenarios and installment plans:

  ```bash
  uv run pytest tests/unit/test_loans_service.py tests/unit/test_loan_schedule_service.py \
    tests/unit/test_loan_payments_service.py tests/unit/test_loan_reconciliation.py \
    tests/unit/test_loan_links.py tests/unit/test_loan_portfolio.py \
    tests/unit/test_loan_rate_shift.py tests/unit/test_loan_scenarios_service.py \
    tests/unit/test_installment_plans.py -q -n 1 --no-cov
  ```

- Loan web routes:

  ```bash
  uv run pytest tests/web/test_loan_routes.py tests/web/test_loan_payments_routes.py \
    tests/web/test_loan_schedule_routes.py tests/web/test_loan_scenarios_routes.py \
    tests/web/test_loan_settings_routes.py tests/web/test_loan_tranches_routes.py \
    tests/web/test_loan_integrations_routes.py tests/web/test_installment_plans_routes.py \
    -q -n 1 --no-cov
  ```

- Browser checks (after [Playwright setup](#reproducible-browser-setup)):

  ```bash
  ASSETBOARD_RUN_BROWSER_TESTS=1 uv run pytest tests/browser/test_loans_ui.py \
    tests/browser/test_fire_loans_ui.py -q -n 1 --no-cov
  ```

Fixtures and oracles:

- `tests/unit/test_loans_schedule_oracle.py` checks the engine row by row against
  `numpy-financial` for an annuity and a separate literal spreadsheet loop for a complex
  equal-principal loan. Add or extend the literal oracle for schedule-math changes rather than
  reproducing the engine's own helpers.
- `tests/unit/test_loans_schedule.py` adds edge cases and Hypothesis property tests.
- Service tests use `WorkspaceDb` and the `workspace_db` fixture from
  [tests/tenant/workspace_db.py](../tests/tenant/workspace_db.py), wrapped by each module's
  `team` or `db` fixture; web tests use `owner` and `OwnerApp` from
  [tests/conftest.py](../tests/conftest.py). The loans browser test builds loans through the
  real wizard, and both browser files use a loopback `live_server` with `tmp_path` SQLite
  storage.
- `tests/fire_loan_helpers.py` provides synthetic loan and include/ignore helpers for the FIRE
  web tests.

### FIRE

See the [FIRE plan](fire.md) and the [M8 v2 specification](specs/M8-fire-planner-v2.md).

- Projection, sensitivity, properties, charts and domain rules:

  ```bash
  uv run pytest tests/unit/test_fire_domain.py tests/unit/test_fire_projection.py \
    tests/unit/test_fire_projection_properties.py tests/unit/test_fire_sensitivity.py \
    tests/unit/test_fire_sensitivity_properties.py tests/unit/test_fire_charts.py \
    -q -n 1 --no-cov
  ```

- Live loans, linked values, adjustments, archive and services:

  ```bash
  uv run pytest tests/unit/test_fire_loans.py tests/unit/test_fire_linked.py \
    tests/unit/test_fire_adjustments.py tests/unit/test_fire_archive.py \
    tests/unit/test_fire_projection_service.py tests/unit/test_fire_scenarios_service.py \
    tests/unit/test_fire_sensitivity_view.py -q -n 1 --no-cov
  ```

- FIRE web routes:

  ```bash
  uv run pytest tests/web/test_fire_routes.py tests/web/test_fire_wizard_routes.py \
    tests/web/test_fire_edit_routes.py tests/web/test_fire_results_routes.py \
    tests/web/test_fire_sensitivity_routes.py tests/web/test_fire_reset_routes.py \
    -q -n 1 --no-cov
  ```

- Browser checks:

  ```bash
  ASSETBOARD_RUN_BROWSER_TESTS=1 uv run pytest tests/browser/test_fire_wizard_ui.py \
    tests/browser/test_fire_edit_ui.py tests/browser/test_fire_adjustments_ui.py \
    tests/browser/test_fire_loans_ui.py -q -n 1 --no-cov
  ```

Fixtures and oracles:

- `tests/unit/test_fire_projection.py` contains a literal `Fraction` oracle transcribed from the
  specification and hand-checkable golden cases; `test_fire_projection_properties.py` and
  `test_fire_sensitivity_properties.py` hold the Hypothesis invariants.
- `tests/fire_helpers.py` drives the setup wizard with synthetic hidden fields and review
  signatures; `tests/fire_loan_helpers.py` supplies synthetic loans and include/ignore toggles
  to the FIRE web route tests.
- FIRE archive tests read the golden archives in `tests/fixtures/workspace-archive-v*.zip`; keep
  those fixtures read-only and synthetic (see [archive format](archive-format.md)).

### Investments

See [Investments](investments.md) and the [M6 specification](specs/M6-investments.md).

- Instrument, holding, portfolio, performance, bond and settlement domain tests:

  ```bash
  uv run pytest tests/unit/test_instruments_domain.py tests/unit/test_holdings_domain.py \
    tests/unit/test_holding_rows.py tests/unit/test_portfolio_domain.py \
    tests/unit/test_portfolio_changes.py tests/unit/test_settlement_domain.py \
    tests/unit/test_bonds_domain.py tests/unit/test_performance_domain.py \
    -q -n 1 --no-cov
  ```

- Investment services, prices, providers and links:

  ```bash
  uv run pytest tests/unit/test_investments_service.py tests/unit/test_investment_bulk_domain.py \
    tests/unit/test_investment_bulk_service.py tests/unit/test_investment_provider_fields.py \
    tests/unit/test_investment_settlement_service.py \
    tests/unit/test_investment_transactions_service.py tests/unit/test_portfolio_service.py \
    tests/unit/test_portfolio_links_service.py tests/unit/test_performance_service.py \
    tests/unit/test_bonds_service.py tests/unit/test_prices_domain.py \
    tests/unit/test_prices_service.py tests/unit/test_price_sources_service.py \
    tests/unit/test_price_refresh_service.py tests/unit/test_providers_domain.py \
    tests/unit/test_provider_coingecko.py tests/unit/test_provider_ecb.py \
    tests/unit/test_provider_eodhd.py tests/unit/test_provider_goldapi.py \
    tests/unit/test_provider_nbp.py tests/unit/test_provider_transport.py \
    -q -n 1 --no-cov
  ```

- Investment, portfolio, performance and provider web routes:

  ```bash
  uv run pytest tests/web/test_investment_routes.py tests/web/test_investment_price_routes.py \
    tests/web/test_investment_settlement_routes.py \
    tests/web/test_investment_transaction_routes.py tests/web/test_investment_ui_fixes.py \
    tests/web/test_portfolio_routes.py tests/web/test_performance_routes.py \
    tests/web/test_provider_routes.py -q -n 1 --no-cov
  ```

- Browser checks:

  ```bash
  ASSETBOARD_RUN_BROWSER_TESTS=1 uv run pytest tests/browser/test_investments_ui.py \
    -q -n 1 --no-cov
  ```

Fixtures and oracles:

- Recorded provider responses live in `tests/fixtures/providers/` (CoinGecko, ECB, EODHD,
  GoldAPI and NBP JSON/XML fixtures). `tests/fake_provider_http.py` provides
  `FakeProviderHttpClient` for scripted responses and `FailingProviderHttpClient` to prove a code
  path never opens the network; `tests/conftest.py` also installs a failing provider transport
  for every test app.
- Service-level provider and investment tests use `WorkspaceDb` from
  [tests/tenant/workspace_db.py](../tests/tenant/workspace_db.py) and synthetic portfolio/price
  data; `tests/unit/test_performance_domain.py`, `tests/unit/test_settlement_domain.py` and
  `tests/unit/test_holding_rows.py` exercise the XIRR, settlement and holding edge cases
  without any external price source.

### Imports and archives

See [Import and export](import-export.md), the [archive format reference](archive-format.md),
[Backups and restore](backup.md) and the [M4 specification](specs/M4-ledger-export-import.md).

- CSV import, archive export/import, restore, dedupe and upload tests:

  ```bash
  uv run pytest tests/unit/test_import_csv_domain.py tests/unit/test_import_csv_service.py \
    tests/unit/test_import_archive_service.py tests/unit/test_import_investments.py \
    tests/unit/test_import_keys.py tests/unit/test_import_networth.py \
    tests/unit/test_import_upload.py tests/unit/test_archive.py \
    tests/unit/test_archive_coverage.py tests/unit/test_archive_format_docs.py \
    tests/unit/test_archive_secrets.py tests/unit/test_archive_service.py \
    tests/unit/test_cli_restore.py tests/unit/test_backups_domain.py \
    tests/unit/test_backups_service.py -q -n 1 --no-cov
  ```

- Import/archive web routes and integration tests:

  ```bash
  uv run pytest tests/web/test_workspace_archive.py tests/web/test_workspace_archive_restore.py \
    tests/web/test_workspace_csv_import.py tests/web/test_backup_routes.py \
    tests/integration/test_import_dedupe.py -q -n 1 --no-cov
  ```

Fixtures and oracles:

- `tests/fixtures/workspace-archive-v*.zip` are synthetic golden archives for every released
  format from v1.0 through v2.7. `tests/unit/test_archive.py` parses them (and compares the
  current writer with the newest golden); `tests/unit/test_import_archive_service.py` uploads,
  plans and applies them through the restore path; do not overwrite old fixtures when adding a
  format: add a new versioned fixture alongside them.
- `tests/unit/test_archive_format_docs.py` checks the documented examples and CSV templates
  against the real parser/writer; `tests/unit/test_archive_coverage.py` fails until every
  workspace-owned model is archived, held secret, or explicitly excluded with a reason.
- CSV service tests use `WorkspaceDb` plus a temporary `data_dir` fixture; web tests use
  `OwnerApp`/`owner` from `tests/conftest.py`. All files and workspaces are synthetic.

### Authentication

See [Accounts](accounts.md), [OIDC sign-in](auth/oidc.md),
[proxy authentication](auth/proxy-auth.md) and [ADR-0012](adr/0012-local-authentication.md).

- Auth domain, sessions, TOTP, CSRF, hashing gate, OIDC, proxy and mail unit tests:

  ```bash
  uv run pytest tests/unit/test_auth.py tests/unit/test_login_enumeration.py \
    tests/unit/test_csrf.py tests/unit/test_hash_gate.py tests/unit/test_middleware.py \
    tests/unit/test_totp.py tests/unit/test_invitations_service.py \
    tests/unit/test_admin_users_service.py tests/unit/test_profile_service.py \
    tests/unit/test_mail.py tests/unit/test_oidc_accounts.py tests/unit/test_oidc_client.py \
    tests/unit/test_oidc_flow.py tests/unit/test_proxy_auth.py -q -n 1 --no-cov
  ```

- Auth web, concurrency and live-loopback integration tests:

  ```bash
  uv run pytest tests/web/test_account_pages.py tests/web/test_admin_routes.py \
    tests/web/test_authorization_matrix.py tests/web/test_csrf_origin.py \
    tests/web/test_email_flows.py tests/web/test_gate.py tests/web/test_invitations.py \
    tests/web/test_oidc_routes.py tests/web/test_profile_routes.py \
    tests/web/test_proxy_routes.py tests/web/test_security_hardening.py \
    tests/web/test_sessions_page.py tests/web/test_setup_page.py \
    tests/web/test_totp_routes.py tests/integration/test_auth_concurrency.py \
    tests/integration/test_invitation_concurrency.py tests/integration/test_invite_logging.py \
    tests/integration/test_proxy_auth_live.py -q -n 1 --no-cov
  ```

- Browser checks:

  ```bash
  ASSETBOARD_RUN_BROWSER_TESTS=1 uv run pytest tests/browser/test_f04_smoke.py \
    tests/browser/test_f13_oidc.py tests/browser/test_registration_email.py \
    tests/browser/test_two_step_sign_in.py -q -n 1 --no-cov
  ```

Fixtures and oracles:

- `tests/oidc/fake_idp.py` is an in-process OIDC provider implementing the client's HTTP
  transport; `tests/oidc/fake_idp.py` and the OIDC route tests never open a provider socket (the
  OIDC browser test only serves the fake provider on loopback).
- `tests/conftest.py` supplies `WebHarness`, `owner`, `signed_in`, `live_server`, `FakeMailer`
  and the `no_update_check_network`/`no_provider_network` autouse guards. Auth tests make no
  external network calls; mail is sent only to the in-process fake mailer.
- `tests/unit/test_hash_gate.py` uses a deterministic blocker instead of real concurrency; auth
  service tests use `FixedClock` and `db_session`/`web` fixtures with synthetic accounts.

### Cross-cutting safety nets

For changes to workspace-owned models, repositories, archive coverage or tenant scoping, also
run:

```bash
uv run pytest tests/unit/test_tenant_static_scan.py tests/integration/test_tenant_isolation.py \
  -q -n 1 --no-cov
```

`test_tenant_isolation.py` discovers every workspace-owned model and requires repository and
factory coverage; `test_tenant_static_scan.py` rejects unscoped ORM queries outside
repositories. `test_archive_coverage.py` in the imports list enforces the archive decision for
every model. See [Architecture](architecture.md) for the model checklist.

## Worked synthetic regression

Worked example: verify a change to loan overpayment reconciliation or its effect on FIRE. The
same pattern applies to any financial change; use only synthetic values and temporary storage.

1. Start with the focused automated checks and add a regression at the lowest layer that can
   express the bug:

   ```bash
   uv run pytest tests/unit/test_loans_schedule_oracle.py \
     tests/unit/test_loan_payments_service.py tests/unit/test_loan_reconciliation.py \
     tests/unit/test_fire_loans.py -q -n 1 --no-cov
   ```

   Add a deterministic case to the nearest existing test file: a literal-oracle row for pure
   schedule math (`test_loans_schedule_oracle.py`), a `WorkspaceDb`/`team` service test
   (`test_loan_payments_service.py` or `test_loan_reconciliation.py`), an `owner` web test
   (`tests/web/test_loan_payments_routes.py`), or a loopback `live_server` browser test with
   `tmp_path` storage. Assert the financial invariant and, where possible, an independently
   calculated expected amount; never copy a production database or real account.

2. Reproduce the same case manually in a disposable synthetic instance. This uses a fresh
   temporary data directory, the `.invalid` email domain, no SMTP/OIDC/provider configuration
   and the scheduler off:

   ```bash
   export ASSETBOARD_DATA_DIR="$(mktemp -d)"
   export ASSETBOARD_DATABASE_URL="sqlite:///$ASSETBOARD_DATA_DIR/assetboard.db"
   export ASSETBOARD_BASE_URL="http://127.0.0.1:8765"
   export ASSETBOARD_SCHEDULER_ENABLED=false
   uv run assetboard migrate
   printf '%s\n' 'Correct Horse Battery!' | uv run assetboard create-admin \
     --email verification@example.invalid --display-name "Verification Admin" \
     --workspace-name "Verification" --password-stdin
   workspace=$(python3 - "$ASSETBOARD_DATA_DIR/assetboard.db" <<'PY'
   import sqlite3, sys
   with sqlite3.connect(sys.argv[1]) as db:
       print(db.execute("select id from workspaces").fetchone()[0])
   PY
   )
   uv run assetboard demo-seed --workspace "$workspace" --date 2026-11-20
   uv run assetboard serve --host 127.0.0.1 --port 8765
   ```

   Open `http://127.0.0.1:8765/login`, sign in as `verification@example.invalid` with
   `Correct Horse Battery!`, then check **Loans** (the deterministic demo mortgages, car loan
   and overpayments), **FIRE** (the demo plan and its loan choices) and the workspace menu's
   **Export and import** page (the demo import). Stop the server with Ctrl-C and
   remove the temporary directory; do not reuse these credentials or the temp database:

   ```bash
   rm -rf "$ASSETBOARD_DATA_DIR"
   unset ASSETBOARD_DATA_DIR ASSETBOARD_DATABASE_URL ASSETBOARD_BASE_URL \
     ASSETBOARD_SCHEDULER_ENABLED
   ```

   The disposable demo builder and its options are documented in [Demo workspace](demo-mode.md);
   `scripts/capture_screenshots.py` uses the same dataset for [screenshots](screenshots.md).

3. Re-run the affected focused tests, then run the [full gate](#full-gate).

## Reproducible browser setup

Browser tests are opt-in and create their own temporary app databases and loopback servers.
Install the matching Chromium once, compile catalogs if needed, then run single-core:

```bash
uv run playwright install chromium
make i18n-compile
ASSETBOARD_RUN_BROWSER_TESTS=1 uv run pytest tests/browser -q -n 1 --no-cov
```

Without `ASSETBOARD_RUN_BROWSER_TESTS=1`, the browser tests are collected as skipped by their
module-level marker. CI runs the same opt-in browser suite (after installing Chromium without
`--with-deps` on the runner image). For a focused browser file, pass its path to the same
command, for example:

```bash
ASSETBOARD_RUN_BROWSER_TESTS=1 uv run pytest tests/browser/test_fire_wizard_ui.py \
  -q -n 1 --no-cov
```

The browser fixtures use `tmp_path` SQLite databases, synthetic accounts/passwords and
`tests.conftest.live_server` on `127.0.0.1`; the OIDC browser test adds a fake provider on a
second loopback port. No browser test contacts an external host or uses a real personal data
directory. To regenerate screenshots after a layout change, follow
[Screenshots](screenshots.md) and [Demo workspace](demo-mode.md) instead of editing committed
images by hand.

## Demo generation benchmark

The `Demo generation benchmark` workflow checks the 10-second writer budget for en/EUR and
pl/PLN in a serial run on a dedicated runner. It runs after relevant changes reach `main`
and supports manual runs. Run it locally on an idle machine:

```bash
make i18n-compile
ASSETBOARD_RUN_DEMO_BENCHMARK=1 uv run pytest --no-cov -n 0 -rP \
  tests/unit/test_demo_service.py::test_build_is_under_ten_seconds
```

The regular suite still checks the generated dataset, tenant coverage, determinism and archive
round trips.

## Full gate

The required pre-review gate is `make check`; run it single-core from the repository root:

```bash
PYTEST_WORKERS=1 make check
```

The Make targets put transient SQLite data under `.cache/test-tmp`. Pytest removes
per-test directories after successful tests and retains failure artifacts from the latest
retained run. Direct pytest uses the system temporary directory or the configured `TMPDIR`.
To run the full gate with scratch data on another disk:

```bash
TMPDIR=/path/to/scratch PYTEST_WORKERS=1 make check
```

The gate compiles catalogs, runs Ruff lint/format, Pyright, the Polish translation completeness
check, the third-party notice check, the full pytest suite with one worker, a fresh migration
plus `check-migrations` on a temporary database, and pre-commit on all files. Browser tests are
skipped in this gate unless you run the separate browser command above. For schema changes,
the integration migration tests are already part of the suite; to focus them while iterating:

```bash
uv run pytest tests/integration/test_migrations.py -q -n 1 --no-cov
```

## Dependencies and release maintenance

### Dependency review and Dependabot

[`.github/dependabot.yml`](../.github/dependabot.yml) configures weekly Dependabot updates for
the `uv` Python environment, GitHub Actions and Docker:
`python-minor-patch` (minor and patch grouped), `python-major`, `github-actions`,
`docker-minor-patch` and `docker-major`. Review open Dependabot pull requests at least weekly
(aligning with the config's weekly schedule and the Monday Security workflow) and again before
a release rehearsal or tag. Treat a failing scheduled Security workflow (`pip-audit`,
`THIRD_PARTY_LICENSES` freshness, Trivy high/critical image gate) as the priority signal for an
urgent review. Follow [ADR-0008](adr/0008-digest-pinned-base-images.md) for digest-pinned base
images and [ADR-0010](adr/0010-release-automation.md) for how Conventional Commit dependency
updates flow into Release Please; the [security checklist](security-checklist.md) records the
supply-chain controls.

Before opening your own dependency change or merging a Dependabot PR, check existing open
Dependabot PRs for overlap (these are maintainer GitHub CLI commands and need network; they are
not test commands):

```bash
gh pr list --repo LexanderPL/AssetBoard --state open --search 'author:app/dependabot' \
  --json number,title,headRefName,updatedAt
gh pr list --repo LexanderPL/AssetBoard --state open --search 'author:app/dependabot' \
  --json number,title,files --jq '.[] | {number, title, files: [.files[].path]}'
```

Overlap is file- and lockfile-based: `uv` PRs touch the same `pyproject.toml`/`uv.lock`, Actions
PRs touch `.github/workflows/`, and Docker PRs touch `Dockerfile` image digests. Merge
overlapping PRs one at a time, rebase/recreate stale ones through Dependabot, and keep the
newest compatible or security-fixing version. For a dependency added in your own change,
justify it in the PR description (purpose, license, maintenance, why the standard library or
existing dependencies are insufficient), update the lockfile, and run `make licenses` if the
locked runtime dependency set changed so `THIRD_PARTY_LICENSES` stays fresh. New vendored assets
follow [the vendor README](../src/assetboard/static/vendor/README.md).

### Stable releases

The first stable release is [v1.0.0](https://github.com/LexanderPL/AssetBoard/releases/tag/v1.0.0).
See [issue #83](https://github.com/LexanderPL/AssetBoard/issues/83) and the
[release checklist](release-checklist.md#execution-record) for its execution record. Rehearse
future releases with the checks below and review the generated Release Please PR before tagging.

### Upgrade and migration rehearsal

Rehearse upgrades with the scripted checks in
[`scripts/release_checks.sh`](../scripts/release_checks.sh), described in
[Deployment: rehearsing a release image](deployment.md#rehearsing-a-release-image),
[release checks on a tag](deployment.md#release-checks-on-a-tag) and the
[release checklist](release-checklist.md). The script uses disposable Docker volumes and
synthetic demo data; it never mounts a real data directory. Use tags resolved at rehearsal
time—pass the previous release image for the ordinary upgrade and an older image whose schema
predates the newest migration for the forward-only check:

```bash
IMAGE=ghcr.io/lexanderpl/assetboard
CANDIDATE=assetboard:release-candidate
scripts/release_checks.sh fresh-install "$CANDIDATE"
scripts/release_checks.sh upgrade "$IMAGE:<previous-release-tag>" "$CANDIDATE"
scripts/release_checks.sh upgrade "$IMAGE:<older-schema-tag>" "$CANDIDATE" --require-migration
scripts/release_checks.sh backup-restore "$CANDIDATE"
```

`--require-migration` fails closed if both images already share the same Alembic revision, so
choose an older tag whose schema predates the newest migration. Record the revisions, row
counts, digest and results in the checklist's execution record. The release checklist names the
concrete current values and operator-only tag/publish steps; do not copy stale tag facts into
this guide.

Migrations are forward-only and rollback is restore from backup: an older release refuses a
database written by a newer schema (`schema_newer`), and there is no downgrade command in the
release path. To roll back, stop the app, restore the pre-upgrade database and matching
`secret_key` as described in [Backups and restore](backup.md#restore-a-backup), then run the
older release against that restored copy. Never run an Alembic downgrade against a real
database. The checklist's failure handling repeats this rule for post-publish failures.

## Related

- [Contributing guide](../CONTRIBUTING.md) and [AGENTS.md](../AGENTS.md)
- User guides: [Loans](loans.md), [FIRE plan](fire.md), [Investments](investments.md),
  [Import and export](import-export.md), [Archive format](archive-format.md),
  [Backups and restore](backup.md), [Demo workspace](demo-mode.md),
  [Screenshots](screenshots.md)
- Release and operations: [Release checklist](release-checklist.md),
  [Deployment guide](deployment.md), [Security checklist](security-checklist.md),
  [Troubleshooting](troubleshooting.md)
