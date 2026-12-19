# Dependency updates

This runbook covers Dependabot pull requests and manual dependency changes, including the
release-hold period tracked in [#83](https://github.com/LexanderPL/AssetBoard/issues/83)
(open release PRs [#397](https://github.com/LexanderPL/AssetBoard/pull/397) and
[#508](https://github.com/LexanderPL/AssetBoard/pull/508) stay untouched). Keep package changes
in their own dependency PR; this runbook does not change versions or weaken any gate.

## Reproducible update

Prerequisites: Python 3.13+, `uv`, and `make setup` once on the checkout.

1. Start from the dependency PR or a branch with the intended `pyproject.toml` change. Keep
   package updates separate from maintenance or documentation changes.
2. Refresh the generated dependency artifacts from the repository root:

   ```bash
   make deps-refresh
   ```

   This runs `uv lock`, regenerates `THIRD_PARTY_LICENSES` with `make licenses`, then runs
   `make lock-check` (`uv lock --check`) and `make licenses-check`. To move a single package
   within its declared range, use `uv lock --upgrade-package <name>` first, then
   `make deps-refresh`.
3. Review the complete generated diff before committing:

   ```bash
   git diff -- pyproject.toml uv.lock THIRD_PARTY_LICENSES
   ```

   Confirm the lockfile change matches the intended update(s), the notices cover every changed
   runtime distribution, and any license metadata or expression change is compatible with
   AGPL-3.0-or-later (including the allow-list in `tests/unit/test_third_party_licenses.py`).
   Commit `uv.lock` and `THIRD_PARTY_LICENSES` together with any `pyproject.toml` change.
4. Run the local gate:

   ```bash
   TMPDIR=$(mktemp -d) PYTEST_WORKERS=2 make check
   ```

   `make check` depends on `lock-check` and runs `licenses-check`, so a stale lockfile or stale
   notices fail locally before CI. `lock-check` only checks consistency; it does not refresh or
   download packages.
5. Push and confirm all required PR checks: CI `check`, Security (`pip-audit` and the notice
   freshness check), and Docker (`smoke` on amd64, `arm64-native-smoke` when build inputs
   change, and the blocking Trivy gates). Do not merge with skipped, cancelled or failing gates.

## Review requirements

- **Lockfile and generated notices are paired artifacts.** `uv.lock` is produced by `uv`, and
  `THIRD_PARTY_LICENSES` is produced by `scripts/generate_third_party_licenses.py` from the
  locked runtime closure. Never hand-edit the generated notices and do not commit a lockfile
  update without regenerating and reviewing the notices (or confirming a dev-only change leaves
  them unchanged).
- **Runtime versus dev/test-only notices.** `THIRD_PARTY_LICENSES` covers only the locked
  runtime closure (`uv export --frozen --no-default-groups --no-emit-project`). Updates to
  dev/test-only tools (for example `types-pyyaml` in #470, or `ruff` and `pytest`) still
  change `uv.lock` and must pass `lock-check`, but normally leave the notices unchanged. A
  package declared in a dev/test group still appears in the runtime notices when a runtime
  dependency pulls it in transitively (for example `python-dateutil` via `holidays` and
  `PyYAML` via `apprise`, as seen in #472 and #480). Any runtime or transitive dependency
  change needs notice regeneration and license review. New runtime dependencies still need
  justification in the PR description.
- **Never hand-edit or skip gates.** Do not bypass `make check`, `make lock-check`,
  `make licenses-check`, `pip-audit`, Trivy or the Docker smoke tests; do not add
  `continue-on-error`, weaken severity thresholds or remove `ignore-unfixed` protections.
  Keep the release hold in #83 and its draft release PRs intact.
- **Docker base-image digests.** Dependabot updates the digest-pinned `python` and `uv` base
  images in `Dockerfile`. Base-image updates change Debian packages even when no Python package
  changed, so rebuild and let the Docker workflow run the amd64 smoke test and, for build-input
  changes, the native arm64 build and smoke test. Both must pass `scripts/smoke_container.sh`
  and the blocking Trivy fixed HIGH/CRITICAL gate; `ignore-unfixed: true` exempts only
  advisories with no fixed version. The Security workflow's scheduled/dispatched image job
  also rebuilds and scans the current image. When Trivy reports a fixed HIGH/CRITICAL CVE in a
  Debian package, refresh the Python base-image digest and rerun rather than suppressing it.

## Diagnosing CI failures

Distinguish the failure class before changing dependencies:

- **Notice drift.** Security `dependencies` or CI `check` reports `THIRD_PARTY_LICENSES is
  stale`. This is generated-artifact drift, not a code incompatibility: run `make deps-refresh`,
  review and commit the lockfile plus notices.
- **Docker smoke pipe failure.** `curl: Failed writing body` with exit status 23 while checking
  `/setup` is the shell pipeline bug fixed by #467: under `set -o pipefail`, `curl | grep -q`
  lets `grep` exit on the first match and `curl` fails with SIGPIPE. The assertion now drains
  the response with `grep -F ... >/dev/null`; it is not a dependency or application failure.
- **Fixed base-image CVEs.** Trivy reports fixed HIGH/CRITICAL Debian package advisories on
  both images. Refresh the digest-pinned base image and rerun; do not silence the gate.
- **Real incompatibility.** A reproducible Pyright, pytest, import or runtime failure is an
  actual incompatibility; fix the code or pin the package in the dependency PR with review.

## Recorded causes for #470, #472 and #480

These causes come from the failing logs behind the check outcomes listed in
[#505](https://github.com/LexanderPL/AssetBoard/issues/505), not just check names. The v0.8.11
runtime audit found no known Python advisories across 53 packages; none of these failures was a
Python vulnerability.

### #470 — fixed Debian base-image CVEs (dev-only lock update was unrelated)

- PR: [#470](https://github.com/LexanderPL/AssetBoard/pull/470) (`types-pyyaml` dev dependency
  only, changing `uv.lock`). Failing head:
  [`49c839d7dd`](https://github.com/LexanderPL/AssetBoard/commit/49c839d7dd0ba14cd0fa337ac0fd2957305d1bd3).
- Check outcomes: `check` and `dependencies` passed. In
  [run 46107597988](https://github.com/LexanderPL/AssetBoard/actions/runs/46107597988),
  [smoke job 140863724087](https://github.com/LexanderPL/AssetBoard/actions/runs/46107597988/job/140863724087)
  and
  [arm64-native-smoke job 140863763040](https://github.com/LexanderPL/AssetBoard/actions/runs/46107597988/job/140863763040)
  failed their blocking Trivy steps.
- Cause: Trivy found fixed HIGH CVEs in the digest-pinned Python base image's Debian packages:
  `libpam-modules`/`libpam-modules-bin`/`libpam-runtime`/`libpam0g` CVE-2025-6020 (fixed
  `1.5.2-6+deb12u3`, installed `1.5.2-6+deb12u2`) and `libzstd1` CVE-2026-124851 (fixed
  `1.5.4+dfsg2-5+deb12u1`, installed `1.5.4+dfsg2-5`).
- Resolution: [#467](https://github.com/LexanderPL/AssetBoard/pull/467) bumped the Python base
  digest from `96599df…` to `498829c…`, squashed as
  [`f05fa3ab`](https://github.com/LexanderPL/AssetBoard/commit/f05fa3aba04a7f96b712389346e3b8dd210112a9).
  After syncing main at head
  [`1539813b51`](https://github.com/LexanderPL/AssetBoard/commit/1539813b517092c590d642f85d474454a9f3a6c2),
  all checks passed ([run 50175426840](https://github.com/LexanderPL/AssetBoard/actions/runs/50175426840),
  [dependencies 50175427036](https://github.com/LexanderPL/AssetBoard/actions/runs/50175427036),
  [check 50175426795](https://github.com/LexanderPL/AssetBoard/actions/runs/50175426795)); merged
  as [`8d7b90af`](https://github.com/LexanderPL/AssetBoard/commit/8d7b90afbdfcd3f83deca6b5655022ab58156865).

### #472 — runtime notice drift plus Docker smoke pipe failure

- PR: [#472](https://github.com/LexanderPL/AssetBoard/pull/472) (`cryptography` 50.0.2 →
  51.0.1, `python-dateutil` 2.9.0.post0 → 4.0.0). Failing head:
  [`e51473bc8b`](https://github.com/LexanderPL/AssetBoard/commit/e51473bc8b859744a36fce819a1621f8b1895bfe).
- Failing notice checks: Security
  [dependencies run 48930417444](https://github.com/LexanderPL/AssetBoard/actions/runs/48930417444)
  and CI [check run 48930417377](https://github.com/LexanderPL/AssetBoard/actions/runs/48930417377)
  both failed `generate_third_party_licenses.py --check`.
- Failing smoke check: Docker
  [run 48930417419](https://github.com/LexanderPL/AssetBoard/actions/runs/48930417419),
  [job 150491046427](https://github.com/LexanderPL/AssetBoard/actions/runs/48930417419/job/150491046427),
  failed `Verify Compose deployment with the built image` with `curl: Failed writing body`
  (exit 23) from `curl ... | grep -Fq 'name="setup_token"'`.
- Cause: two independent issues. (1) Runtime-closure bumps (including `cryptography` 51.0.1,
  `holidays` 0.110 and `python-dateutil` 4.0.0; the last changed its license metadata from
  `Dual License` to `BSD-3-Clause` and dropped `six`) made `THIRD_PARTY_LICENSES` stale; this
  was generated-artifact drift. (2) The smoke assertion's `grep -q` closed the pipe early
  under `pipefail`, making `curl` exit 23 even though `/setup` returned 200.
- Resolution:
  [`a22dd86c`](https://github.com/LexanderPL/AssetBoard/commit/a22dd86c6d72c41d6d47e0232e0ed7ead7fbef93)
  regenerated the notices and changed the assertion to `grep -F ... >/dev/null` (the same fix
  was squashed through #467). The synced head
  [`3404d859a5`](https://github.com/LexanderPL/AssetBoard/commit/3404d859a59b99c4ba4cda8d482d70e332498bb9)
  passed [dependencies 50170107907](https://github.com/LexanderPL/AssetBoard/actions/runs/50170107907),
  [check 50170107932](https://github.com/LexanderPL/AssetBoard/actions/runs/50170107932) and
  [smoke/arm64 50170107860](https://github.com/LexanderPL/AssetBoard/actions/runs/50170107860);
  merged as [`74873640`](https://github.com/LexanderPL/AssetBoard/commit/74873640774ab18cdaafc9db34a0647295709ecd).

### #480 — runtime notice drift

- PR: [#480](https://github.com/LexanderPL/AssetBoard/pull/480) (13-package minor/patch group).
  Failing head:
  [`7286a1068c`](https://github.com/LexanderPL/AssetBoard/commit/7286a1068c4e641f11b852a994626edc62d86f90).
- Failing checks: Security
  [dependencies run 48930493276](https://github.com/LexanderPL/AssetBoard/actions/runs/48930493276)
  and CI [check run 48930493324](https://github.com/LexanderPL/AssetBoard/actions/runs/48930493324)
  both failed the freshness check (`THIRD_PARTY_LICENSES is stale`); smoke passed.
- Cause: runtime-closure bumps in the group (`apprise`, `authlib`, `fastapi`,
  `pydantic-settings`, `pyotp`, `PyYAML`, `sqlalchemy`, `typer`, `uvicorn`) changed the
  generated runtime notices; the Dependabot commit updated `uv.lock` without regenerating
  `THIRD_PARTY_LICENSES`. `PyYAML` is listed in the test group but is also a runtime
  transitive dependency of `apprise`. The strictly dev/test-only bumps in the same group
  (`ruff`, `hypothesis`, `httpx`, `playwright`) do not appear in the runtime notices.
- Resolution:
  [`352299ff8c`](https://github.com/LexanderPL/AssetBoard/commit/352299ff8c43177315e8134880d3cd8aab9faf52)
  regenerated the notices. All checks passed ([dependencies 50155768995](https://github.com/LexanderPL/AssetBoard/actions/runs/50155768995),
  [check 50155769059](https://github.com/LexanderPL/AssetBoard/actions/runs/50155769059),
  [smoke/arm64 50155768978](https://github.com/LexanderPL/AssetBoard/actions/runs/50155768978));
  merged as [`a2f8d2d4`](https://github.com/LexanderPL/AssetBoard/commit/a2f8d2d4299712d1dcb00676f192e4aa352988fc).

### #467 — base-image digest bump and smoke assertion fix

[#467](https://github.com/LexanderPL/AssetBoard/pull/467) carried both fixes used above. Its
intermediate smoke failure at
[`8b70755691`](https://github.com/LexanderPL/AssetBoard/commit/8b70755691939b3e5b941462adb52e000ff98b98)
([run 50159495113, job 154678236728](https://github.com/LexanderPL/AssetBoard/actions/runs/50159495113/job/154678236728))
was the same `curl` exit 23 pipe failure; commit
[`0b2d2ef94b`](https://github.com/LexanderPL/AssetBoard/commit/0b2d2ef94b6dbdfac96baa8faf532d4a6fbf541b)
fixed it. That head passed
([smoke/arm64 50164170311](https://github.com/LexanderPL/AssetBoard/actions/runs/50164170311),
[dependencies 50164170257](https://github.com/LexanderPL/AssetBoard/actions/runs/50164170257),
[check 50164170628](https://github.com/LexanderPL/AssetBoard/actions/runs/50164170628)) and was
squashed as
[`f05fa3ab`](https://github.com/LexanderPL/AssetBoard/commit/f05fa3aba04a7f96b712389346e3b8dd210112a9).
