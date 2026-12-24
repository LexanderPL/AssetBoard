# Release checklist — v1.0.0

**Status: v1.0.0 published and verified on 2026-12-24 (UTC).** This document and the scripts it names do not create a
tag, publish an image, merge a release PR or upload release assets. Those are operator steps,
marked **operator** below. Do not tick a box until the command has been run against the image
and tag named in that step; record the command and result in the
[execution record](#execution-record).

Tracking: [#83 — F9.8 Release v1.0](https://github.com/LexanderPL/AssetBoard/issues/83).

**Release authorization (2026-12-23).** The owner lifted the v1.0 hold. Prepare the
Release Please candidate from current `main` and run this checklist against that candidate.

Target: `v1.0.0`, with the image `ghcr.io/lexanderpl/assetboard` for `linux/amd64` and
`linux/arm64`. Use `v0.9.4`, the latest public beta at preparation time, for the populated
upgrade rehearsal. Use `v0.8.2` for the separate older-schema rehearsal.

F9.7 (documentation, screenshots and the i18n completeness report) is a required pre-tag step
but is delivered by a separate change. If F9.7 is not merged, stop at step 1. This checklist
does not replace it and does not claim its checks ran.

## 0. Before the release PR

- [x] F9.9 (phone layout pass) and F9.10 (installable web app) are merged on `main`.
- [x] F9.7 is merged: user docs, demo-data screenshots and the translation completeness report
      are present. Record the reported Polish coverage; v1.0 requires at least 95% for
      user-facing strings.
- [x] The working tree is clean and `main` is at the commit to release.
- [x] `TMPDIR=$(mktemp -d) PYTEST_WORKERS=2 make check` passes.
- [x] `ASSETBOARD_RUN_BROWSER_TESTS=1 TMPDIR=$(mktemp -d) \
      uv run pytest tests/browser -q -n 1 --no-cov` passes.
- [x] The Security workflow is green: the pip-audit high/critical gate, the third-party notice
      freshness check and the weekly image scan have no unresolved finding. A known,
      unfixed base-image advisory may stay visible without blocking; record it in the release
      notes if it is still present.
- [x] `CHANGELOG.md` has been read. The release PR's notes are user-facing: remove internal
      churn, keep breaking changes and required actions, and link the upgrade section.

## 1. Release PR and the 1.0 version

Release Please is configured with `bump-patch-for-minor-pre-major`, so ordinary `feat` commits
on the pre-1.0 series produce a 0.x patch release. To make the milestone release:

- [x] The Release Please PR says **1.0.0** in `pyproject.toml`, `.release-please-manifest.json`,
      `uv.lock`, `docs/deployment.md` and `deploy/podman/assetboard.container`.
- [x] If it proposes 0.8.x instead, land a conventional commit on `main` with the footer
      `Release-As: 1.0.0` (for example `chore: release 1.0.0` plus that footer). Let Release
      Please rebuild the PR; do not hand-edit its generated version files.
- [x] Review the generated `CHANGELOG.md` entry and the release-please PR diff.
- [x] Confirm `release-please-config.json` still updates all five version locations
      (`pyproject.toml`, `.release-please-manifest.json`, `uv.lock`, `docs/deployment.md`,
      `deploy/podman/assetboard.container`) and that `deploy/build-release.sh` still builds the
      wheel, requirements, CycloneDX SBOM, `THIRD_PARTY_LICENSES`, systemd unit, env example,
      install script and a `SHA256SUMS` that lists exactly those files.

## 2. Candidate checks before the tag

For Release Please PRs, the required Docker `smoke` job checks out the exact PR head,
builds a local image, and runs the fresh-install, previous-stable upgrade, backup/restore,
and older-schema upgrade rehearsals before the merge. The commands below reproduce the
rehearsals locally and record how the 1.0.0 release was verified.

Build the exact release-PR commit locally; this is the safe rehearsal and never pulls a real
data directory into the test.

```bash
export VERSION=1.0.0
export IMAGE=ghcr.io/lexanderpl/assetboard
# Latest published version before 1.0. Update if another 0.x release ships first.
export PREVIOUS_TAG=v0.9.4
# Intentionally older tag for the separate forward-only migration rehearsal.
export OLDER_SCHEMA_TAG=v0.8.2
git checkout <release-please-pr-head-commit>
docker build --build-arg VERSION=v${VERSION} -t assetboard:release-candidate .
```

- [x] Fresh install from the candidate through Compose:

  ```bash
  scripts/release_checks.sh fresh-install assetboard:release-candidate
  ```

  The script starts the image with `compose.example.yaml`, completes first-run setup over HTTP,
  checks `/healthz`, `/readyz`, `/setup`, the signed-in home page and the F9.10 manifest,
  service worker and icons, then removes its disposable project and volume.

- [x] Upgrade a populated database from the previous release:

  ```bash
  scripts/release_checks.sh upgrade "$IMAGE:${PREVIOUS_TAG#v}" assetboard:release-candidate
  ```

  The previous image creates an administrator and the deterministic demo workspace, then the
  candidate opens the same disposable volume. The script signs in, compares key business-table
  row counts, a content digest of the financial tables and the Alembic revision.

- [x] Backup/restore round trip:

  ```bash
  scripts/release_checks.sh backup-restore assetboard:release-candidate
  ```

  It takes a consistent online SQLite backup plus `secret_key`, restores them with
  `assetboard restore` into a clean volume, signs in with the original account and compares the
  data and key hash. Also rehearse the isolated [recovery drill](backup.md#recovery-drill) (this
  synthetic check, or a scratch copy of a real backup) and record the result in the
  [recovery drill record](#recovery-drill-record) below; it is maintenance evidence for
  [#83](https://github.com/LexanderPL/AssetBoard/issues/83), not a substitute for these v1.0
  rows.

- [x] Forward-only migrations on a copy of demo data. Keep this older-schema rehearsal separate
      from the previous-release upgrade above: use `OLDER_SCHEMA_TAG`, whose schema predates the
      newest migration, not the immediately previous tag when both already share a revision:

  ```bash
  scripts/release_checks.sh upgrade "$IMAGE:${OLDER_SCHEMA_TAG#v}" assetboard:release-candidate \
    --require-migration
  ```

  `--require-migration` fails if the revisions are equal. When they differ, the script also
  starts the older image against the upgraded copy, requires `schema_newer` and verifies the
  revision and the financial row counts and contents did not change.

- [x] The Docker metadata tag policy is unchanged and produces the expected tags for
      `v1.0.0`:

  ```bash
  scripts/verify_release_tags.py --tag v1.0.0 --print-expected
  # 1.0.0
  # 1.0
  # 1
  # latest
  ```

  The tag step in `.github/workflows/docker.yml` checks the actual
  `docker/metadata-action` output with the same helper before it pushes, so a dropped or extra
  tag fails the build. Stable 0.x tags still omit the major-only tag.

- [x] **Operator:** decide the GitHub release notes now: upgrade notes, required actions,
      backup reminder, known advisories, digest and the statement that downgrading requires a
      restored backup.

## 3. Tag and publish (operator only)

This is the only step that creates the release. It is deliberately outside this change.

- [x] **Operator:** merge the Release Please PR.
- [x] **Operator:** Release Please creates tag `v1.0.0` and the GitHub release.
- [x] **Operator:** the Docker workflow publishes the multi-arch image and the Release Please
      workflow attaches the native-install files. If either job fails, do not announce the
      release; fix forward with a patch release (or, only with release-manager approval, delete
      the broken release and tag and retry).

## 4. Fresh install from the published image

Run after the tag publishes. The automatic `release-checks` job in `docker.yml` runs a fresh
install, the previous-release upgrade, the older-tag migration check, the backup/restore round
trip and the tag/manifest checks; the commands are also here so an operator can repeat and
record them.

- [x] Pull the exact version tag and run the same fresh-install check:

  ```bash
  docker pull "$IMAGE:$VERSION"
  scripts/release_checks.sh fresh-install "$IMAGE:$VERSION"
  ```

- [x] Confirm the published image carries the version label, not a local build:

  ```bash
  docker image inspect --format '{{index .Config.Labels "org.opencontainers.image.version"}}' \
    "$IMAGE:$VERSION"
  ```

  It reports `1.0.0`.

## 5. Upgrade from the previous tag with a populated database

- [x] Upgrade the previous release's published image with its real tag:

  ```bash
  scripts/release_checks.sh upgrade "$IMAGE:${PREVIOUS_TAG#v}" "$IMAGE:$VERSION"
  ```

- [x] Record the before/after Alembic revisions printed by the script. If they are equal,
      record that no migration was pending between `${PREVIOUS_TAG#v}` and `$VERSION`; the
      forward-only check in step 6 still exercises the migration path with the older tag
      (`OLDER_SCHEMA_TAG`).
- [x] The script signs in with the original account after the upgrade and compares the data
      rows; it removes the container on exit. To click through the pages yourself, rerun with
      `--keep`:

  ```bash
  scripts/release_checks.sh upgrade "$IMAGE:${PREVIOUS_TAG#v}" "$IMAGE:$VERSION" --keep
  ```

  Open the URL and sign in as the account the first command created; confirm the demo
  workspace and the Home, reports, loans and FIRE pages. Remove the printed container,
  volume and Compose project afterwards — they contain disposable test data.

## 6. Migrations forward-only on a copy of demo data

- [x] Run the separate migration rehearsal with `OLDER_SCHEMA_TAG`, an older tag that predates
      the newest migration:

  ```bash
  scripts/release_checks.sh upgrade "$IMAGE:${OLDER_SCHEMA_TAG#v}" "$IMAGE:$VERSION" \
    --require-migration
  ```

- [x] The script must print the applied revision range, `schema_newer` from the older image,
      and unchanged financial rows/contents and revision after the older image is stopped.
- [x] No command in this checklist runs `alembic downgrade` against a real database. A
      downgrade is not a supported release path; roll back by restoring the backup taken before
      the upgrade.

## 7. Multi-arch image and tag verification

- [x] Verify that `1.0.0`, `1.0`, `1`, and `latest` exist, resolve to the same manifest digest
      and both carry `linux/amd64` and `linux/arm64`:

  ```bash
  scripts/release_checks.sh verify-tags "$IMAGE" v1.0.0
  ```

- [x] Inspect the manifest list once by hand and record the digest in the release notes:

  ```bash
  docker buildx imagetools inspect "$IMAGE:$VERSION"
  ```

- [x] The prerelease rule is unchanged: `v1.0.0-rc.1` would publish only `1.0.0-rc.1` and must
      not move `latest`. Stable 0.x tags never publish a major-only tag.

## 8. Security scan, SBOM and release assets

- [x] The tag's Docker workflow passed the fixed HIGH/CRITICAL Trivy gate on both the amd64 and
      native arm64 images. The non-blocking full report may still show unfixed advisories;
      record them in the release notes if they affect users.
- [x] The Security workflow passed the pip-audit high/critical gate and
      `make licenses-check` on the release commit.
- [x] The published manifest carries the BuildKit attestation. This command must find at least
      one `attestation-manifest` entry:

  ```bash
  docker buildx imagetools inspect "$IMAGE:$VERSION" --format '{{json .}}' \
    | python3 -c 'import json,sys; d=json.load(sys.stdin); ms=d["manifest"]["manifests"]; assert any((m.get("annotations") or {}).get("vnd.docker.reference.type") == "attestation-manifest" for m in ms), "no SBOM/provenance attestation"'
  ```

- [x] The GitHub release has every file produced by `deploy/build-release.sh`, including the
      wheel, hash-locked requirements, CycloneDX `*-sbom.cdx.json`, `THIRD_PARTY_LICENSES`,
      `SHA256SUMS`, the systemd unit, env example and install script. The release workflow
      verifies the upload; confirm it in the job log.
- [x] Download the assets to a scratch directory and verify them independently:

  ```bash
  ASSETBOARD_ASSET_DIR=$(mktemp -d)
  gh release download "v$VERSION" --dir "$ASSETBOARD_ASSET_DIR" --clobber
  (cd "$ASSETBOARD_ASSET_DIR" && sha256sum --check --strict SHA256SUMS)
  python3 -c 'import json,glob,sys; [json.load(open(p, encoding="utf-8")) for p in glob.glob(sys.argv[1] + "/*-sbom.cdx.json")]' "$ASSETBOARD_ASSET_DIR"
  ```

- [x] The release files are attached to the release for `v1.0.0`, not to an older tag.

## 9. Notes, documentation, screenshots and i18n

- [x] The GitHub release body contains upgrade notes: back up the database and `secret_key`
      before upgrading. Migrations run at startup, and `/readyz` reports when they finish.
      An older image cannot read a database after it migrates to a schema revision that image
      does not recognize. AssetBoard 0.8.2 and earlier predate the rehearsal schema revision.
      Check the revisions printed by the release checks. Roll back by restoring the backup.
- [x] `docs/deployment.md` has the 1.0 upgrade notes and the image-tag rule. `README.md` and the
      install pages point at the current release.
- [x] F9.7's screenshot script has been run against the demo data in light/dark and
      desktop/mobile, and the committed images match the script output.
- [x] F9.7's translation report shows Polish at or above 95% for user-facing strings, with no
      empty or fuzzy entries for strings that ship in v1.0. The catalogs compile
      (`make i18n-compile`) and the CI freshness check passes.
- [x] The demo builder still seeds every module (including loans and FIRE) and
      `assetboard demo-seed` remains runnable in the release image.

## 10. Final record and hand-off

- [x] Fill the execution record below with the exact commands, image digest, tag and date.
- [x] **Operator:** confirm the GitHub release is published, the package visibility allows the
      intended users to pull it, and the release notes link to this checklist.
- [x] **Operator:** announce the release. If any post-publish check failed, do not announce;
      record the failure and fix forward.

## Execution record

Do not mark a row passed unless the command was run against the named image/tag. "N/A" needs a
reason.

| # | Check | Command or evidence | Result | Date / operator |
| --- | --- | --- | --- | --- |
| 0 | Unit, browser and security checks | [Candidate CI](https://github.com/LexanderPL/AssetBoard/actions/runs/51470683682), [release Security](https://github.com/LexanderPL/AssetBoard/actions/runs/51474747842). Local `PYTEST_WORKERS=2 make check`, 6,971 passed, 72 skipped, and Alembic clean. | Passed | 2026-12-24, UTC |
| 1 | Release PR is 1.0.0 | [#554](https://github.com/LexanderPL/AssetBoard/pull/554), candidate `ff474b1`. Tagged tree identical to the candidate. | Passed | 2026-12-24, UTC |
| 2 | Candidate fresh install | `scripts/release_checks.sh fresh-install assetboard:release-candidate-1-0` | Passed | 2026-12-24, UTC |
| 2 | Candidate upgrade from v0.9.4 | `scripts/release_checks.sh upgrade ghcr.io/lexanderpl/assetboard:0.9.4 assetboard:release-candidate-1-0`. Same revision, `0077_accent_reference_palette`. | Passed | 2026-12-24, UTC |
| 2 | Candidate backup/restore | `scripts/release_checks.sh backup-restore assetboard:release-candidate-1-0`. Database contents and key match. | Passed | 2026-12-24, UTC |
| 2 | Candidate forward-only migration | `scripts/release_checks.sh upgrade ghcr.io/lexanderpl/assetboard:0.8.2 assetboard:release-candidate-1-0 --require-migration`. Upgraded from `0070_f91_home_preferences` to `0077_accent_reference_palette`. The old image refused the upgraded database. | Passed | 2026-12-24, UTC |
| 3 | Tag and publish | [Release Please and Docker](https://github.com/LexanderPL/AssetBoard/actions/runs/51474748004) | Passed | 2026-12-24, UTC |
| 4 | Published fresh install | [Published-image checks](https://github.com/LexanderPL/AssetBoard/actions/runs/51474748004/job/159074636722). Repeated independently from the public image; OCI version label is `1.0.0`. | Passed | 2026-12-24, UTC |
| 5 | Published upgrade from v0.9.4 | [Published-image checks](https://github.com/LexanderPL/AssetBoard/actions/runs/51474748004/job/159074636722) | Passed | 2026-12-24, UTC |
| 6 | Published forward-only migration from v0.8.2 | [Published-image checks](https://github.com/LexanderPL/AssetBoard/actions/runs/51474748004/job/159074636722) | Passed | 2026-12-24, UTC |
| 7 | Tags and multi-arch manifests | `scripts/release_checks.sh verify-tags ghcr.io/lexanderpl/assetboard v1.0.0` and independent `docker buildx imagetools inspect` of each tag. | Passed | 2026-12-24, UTC |
| 8 | Trivy, pip-audit, SBOM, assets | [Release workflow](https://github.com/LexanderPL/AssetBoard/actions/runs/51474748004), [Security](https://github.com/LexanderPL/AssetBoard/actions/runs/51474747842), public OCI attestations, `gh release download v1.0.0` and `sha256sum --check --strict SHA256SUMS`. All seven checksums pass. CycloneDX SBOM has 53 components. | Passed | 2026-12-24, UTC |
| 9 | Notes, docs, screenshots, i18n | [#553](https://github.com/LexanderPL/AssetBoard/pull/553) refreshed 40 screenshots from synthetic demo data. `make i18n-check`: Polish 3,895/3,895, zero missing or fuzzy. [Release notes](https://github.com/LexanderPL/AssetBoard/releases/tag/v1.0.0) link upgrade instructions. | Passed | 2026-12-24, UTC |
| 10 | Operator release hand-off | GitHub release public, GHCR pull verified, upgrade notes and OCI digest published. | Passed | 2026-12-24, UTC |

Manifest digest: `sha256:dc0b009987bbaff7d3a47e692706993b44c45124ad6d404e5125c873f103b43a`

Release URL: [AssetBoard v1.0.0](https://github.com/LexanderPL/AssetBoard/releases/tag/v1.0.0)

## Recovery drill record

Maintenance record for the repeatable [recovery drill](backup.md#recovery-drill), tracked in
[#83 — F9.8 Release v1.0](https://github.com/LexanderPL/AssetBoard/issues/83). This is **not** a
v1.0 release checklist row and does not tick or replace any step above.

| Date / operator | Source (synthetic or scratch backup) | Command(s) | Result | Notes |
| --- | --- | --- | --- | --- |
|  |  | Synthetic: `scripts/release_checks.sh backup-restore <image>`; real backup: scratch `assetboard restore` and the read-only verification block |  |  |

## Failure handling

- **A pre-tag check fails.** Fix on `main` and rebuild the release PR; do not tag.
- **The tag build fails before publishing.** Fix forward with a patch release. Do not hand-push
  an image with different contents under `1.0.0`.
- **A post-publish check fails.** Stop the announcement, record the failure here and in the
  release notes, and fix forward. Replacing a published tagged image is not the release
  process.
- **A user needs to roll back.** Stop the app, restore the pre-upgrade database and
  `secret_key`, and run the older release against that restored copy. Never point an older
  release at a database already migrated by 1.0.
