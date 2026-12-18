# Release checklist — v1.0.0

**Status: prepared, not executed.** This document and the scripts it names do not create a
tag, publish an image, merge a release PR or upload release assets. Those are operator steps,
marked **operator** below. Do not tick a box until the command has been run against the image
and tag named in that step; record the command and result in the
[execution record](#execution-record).

Tracking: [#83 — F9.8 Release v1.0](https://github.com/LexanderPL/AssetBoard/issues/83).

**Release hold (2026-11-20).** The owner's v1.0 hold remains in place: `main` keeps the
pre-alpha README status, the draft release PR #397 is based on an older `main`, and no v1.0
tag or image has been published. Do not merge #397, change the README status, tag or publish while the
hold is in place. When the owner lifts it, merge current `main` into #397 (keeping the 1.0
README/changelog), resolve the version files, then run this checklist.

Target: `v1.0.0`, from the previous stable release tag (`PREVIOUS_TAG`, currently `v0.8.11`), with
the image `ghcr.io/lexanderpl/assetboard` for `linux/amd64` and `linux/arm64`.

F9.7 (documentation, screenshots and the i18n completeness report) is a required pre-tag step
but is delivered by a separate change. If F9.7 is not merged, stop at step 1. This checklist
does not replace it and does not claim its checks ran.

## 0. Before the release PR

- [ ] F9.9 (phone layout pass) and F9.10 (installable web app) are merged on `main`.
- [ ] F9.7 is merged: user docs, demo-data screenshots and the translation completeness report
      are present. Record the reported Polish coverage; v1.0 requires at least 95% for
      user-facing strings.
- [ ] The working tree is clean and `main` is at the commit to release.
- [ ] `TMPDIR=$(mktemp -d) PYTEST_WORKERS=2 make check` passes.
- [ ] `ASSETBOARD_RUN_BROWSER_TESTS=1 TMPDIR=$(mktemp -d) \
      uv run pytest tests/browser -q -n 1 --no-cov` passes.
- [ ] The Security workflow is green: the pip-audit high/critical gate, the third-party notice
      freshness check and the weekly image scan have no unresolved finding. A known,
      unfixed base-image advisory may stay visible without blocking; record it in the release
      notes if it is still present.
- [ ] `CHANGELOG.md` has been read. The release PR's notes are user-facing: remove internal
      churn, keep breaking changes and required actions, and link the upgrade section.

## 1. Release PR and the 1.0 version

Release Please is configured with `bump-patch-for-minor-pre-major`, so ordinary `feat` commits
after 0.8.3 produce a 0.8.x release. To make the milestone release:

- [ ] The Release Please PR says **1.0.0** in `pyproject.toml`, `.release-please-manifest.json`,
      `uv.lock`, `docs/deployment.md` and `deploy/podman/assetboard.container`.
- [ ] If it proposes 0.8.x instead, land a conventional commit on `main` with the footer
      `Release-As: 1.0.0` (for example `chore: release 1.0.0` plus that footer). Let Release
      Please rebuild the PR; do not hand-edit its generated version files.
- [ ] Review the generated `CHANGELOG.md` entry and the release-please PR diff.
- [ ] Confirm `release-please-config.json` still updates all five version locations
      (`pyproject.toml`, `.release-please-manifest.json`, `uv.lock`, `docs/deployment.md`,
      `deploy/podman/assetboard.container`) and that `deploy/build-release.sh` still builds the
      wheel, requirements, CycloneDX SBOM, `THIRD_PARTY_LICENSES`, systemd unit, env example,
      install script and a `SHA256SUMS` that lists exactly those files.

## 2. Candidate checks before the tag

Build the exact release-PR commit locally; this is the safe rehearsal and never pulls a real
data directory into the test.

```bash
export VERSION=1.0.0
export IMAGE=ghcr.io/lexanderpl/assetboard
# Previous stable release before 1.0; update if another 0.8.x ships first.
export PREVIOUS_TAG=v0.8.11
# Intentionally older tag for the separate forward-only migration rehearsal.
export OLDER_SCHEMA_TAG=v0.8.2
git checkout <release-pr-merge-commit>
docker build --build-arg VERSION=v${VERSION} -t assetboard:release-candidate .
```

- [ ] Fresh install from the candidate through Compose:

  ```bash
  scripts/release_checks.sh fresh-install assetboard:release-candidate
  ```

  The script starts the image with `compose.example.yaml`, completes first-run setup over HTTP,
  checks `/healthz`, `/readyz`, `/setup`, the signed-in home page and the F9.10 manifest,
  service worker and icons, then removes its disposable project and volume.

- [ ] Upgrade a populated database from the previous release:

  ```bash
  scripts/release_checks.sh upgrade "$IMAGE:${PREVIOUS_TAG#v}" assetboard:release-candidate
  ```

  The previous image creates an administrator and the deterministic demo workspace, then the
  candidate opens the same disposable volume. The script signs in, compares key business-table
  row counts, a content digest of the financial tables and the Alembic revision.

- [ ] Backup/restore round trip:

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

- [ ] Forward-only migrations on a copy of demo data. Keep this older-schema rehearsal separate
      from the previous-release upgrade above: use `OLDER_SCHEMA_TAG`, whose schema predates the
      newest migration, not the immediately previous tag when both already share a revision:

  ```bash
  scripts/release_checks.sh upgrade "$IMAGE:${OLDER_SCHEMA_TAG#v}" assetboard:release-candidate \
    --require-migration
  ```

  `--require-migration` fails if the revisions are equal. When they differ, the script also
  starts the older image against the upgraded copy, requires `schema_newer` and verifies the
  revision and the financial row counts and contents did not change.

- [ ] The Docker metadata tag policy is unchanged and produces the expected tags for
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

- [ ] **Operator:** decide the GitHub release notes now: upgrade notes, required actions,
      backup reminder, known advisories, digest and the statement that downgrading requires a
      restored backup.

## 3. Tag and publish (operator only)

This is the only step that creates the release. It is deliberately outside this change.

- [ ] **Operator:** merge the Release Please PR.
- [ ] **Operator:** Release Please creates tag `v1.0.0` and the GitHub release.
- [ ] **Operator:** the Docker workflow publishes the multi-arch image and the Release Please
      workflow attaches the native-install files. If either job fails, do not announce the
      release; fix forward with a patch release (or, only with release-manager approval, delete
      the broken release and tag and retry).

## 4. Fresh install from the published image

Run after the tag publishes. The automatic `release-checks` job in `docker.yml` runs a fresh
install, the previous-release upgrade, the older-tag migration check, the backup/restore round
trip and the tag/manifest checks; the commands are also here so an operator can repeat and
record them.

- [ ] Pull the exact version tag and run the same fresh-install check:

  ```bash
  docker pull "$IMAGE:$VERSION"
  scripts/release_checks.sh fresh-install "$IMAGE:$VERSION"
  ```

- [ ] Confirm the published image carries the version label, not a local build:

  ```bash
  docker image inspect --format '{{index .Config.Labels "org.opencontainers.image.version"}}' \
    "$IMAGE:$VERSION"
  ```

  It reports `1.0.0`.

## 5. Upgrade from the previous tag with a populated database

- [ ] Upgrade the previous release's published image with its real tag:

  ```bash
  scripts/release_checks.sh upgrade "$IMAGE:${PREVIOUS_TAG#v}" "$IMAGE:$VERSION"
  ```

- [ ] Record the before/after Alembic revisions printed by the script. If they are equal,
      record that no migration was pending between `${PREVIOUS_TAG#v}` and `$VERSION`; the
      forward-only check in step 6 still exercises the migration path with the older tag
      (`OLDER_SCHEMA_TAG`).
- [ ] The script signs in with the original account after the upgrade and compares the data
      rows; it removes the container on exit. To click through the pages yourself, rerun with
      `--keep`:

  ```bash
  scripts/release_checks.sh upgrade "$IMAGE:${PREVIOUS_TAG#v}" "$IMAGE:$VERSION" --keep
  ```

  Open the URL and sign in as the account the first command created; confirm the demo
  workspace and the Home, reports, loans and FIRE pages. Remove the printed container,
  volume and Compose project afterwards — they contain disposable test data.

## 6. Migrations forward-only on a copy of demo data

- [ ] Run the separate migration rehearsal with `OLDER_SCHEMA_TAG`, an older tag that predates
      the newest migration:

  ```bash
  scripts/release_checks.sh upgrade "$IMAGE:${OLDER_SCHEMA_TAG#v}" "$IMAGE:$VERSION" \
    --require-migration
  ```

- [ ] The script must print the applied revision range, `schema_newer` from the older image,
      and unchanged financial rows/contents and revision after the older image is stopped.
- [ ] No command in this checklist runs `alembic downgrade` against a real database. A
      downgrade is not a supported release path; roll back by restoring the backup taken before
      the upgrade.

## 7. Multi-arch image and tag verification

- [ ] Verify that `1.0.0`, `1.0`, `1`, and `latest` exist, resolve to the same manifest digest
      and both carry `linux/amd64` and `linux/arm64`:

  ```bash
  scripts/release_checks.sh verify-tags "$IMAGE" v1.0.0
  ```

- [ ] Inspect the manifest list once by hand and record the digest in the release notes:

  ```bash
  docker buildx imagetools inspect "$IMAGE:$VERSION"
  ```

- [ ] The prerelease rule is unchanged: `v1.0.0-rc.1` would publish only `1.0.0-rc.1` and must
      not move `latest`. Stable 0.x tags never publish a major-only tag.

## 8. Security scan, SBOM and release assets

- [ ] The tag's Docker workflow passed the fixed HIGH/CRITICAL Trivy gate on both the amd64 and
      native arm64 images. The non-blocking full report may still show unfixed advisories;
      record them in the release notes if they affect users.
- [ ] The Security workflow passed the pip-audit high/critical gate and
      `make licenses-check` on the release commit.
- [ ] The published manifest carries the BuildKit attestation. This command must find at least
      one `attestation-manifest` entry:

  ```bash
  docker buildx imagetools inspect "$IMAGE:$VERSION" --format '{{json .}}' \
    | python3 -c 'import json,sys; d=json.load(sys.stdin); ms=d["manifest"]["manifests"]; assert any((m.get("annotations") or {}).get("vnd.docker.reference.type") == "attestation-manifest" for m in ms), "no SBOM/provenance attestation"'
  ```

- [ ] The GitHub release has every file produced by `deploy/build-release.sh`, including the
      wheel, hash-locked requirements, CycloneDX `*-sbom.cdx.json`, `THIRD_PARTY_LICENSES`,
      `SHA256SUMS`, the systemd unit, env example and install script. The release workflow
      verifies the upload; confirm it in the job log.
- [ ] Download the assets to a scratch directory and verify them independently:

  ```bash
  ASSETBOARD_ASSET_DIR=$(mktemp -d)
  gh release download "v$VERSION" --dir "$ASSETBOARD_ASSET_DIR" --clobber
  (cd "$ASSETBOARD_ASSET_DIR" && sha256sum --check --strict SHA256SUMS)
  python3 -c 'import json,glob,sys; [json.load(open(p, encoding="utf-8")) for p in glob.glob(sys.argv[1] + "/*-sbom.cdx.json")]' "$ASSETBOARD_ASSET_DIR"
  ```

- [ ] The release files are attached to the release for `v1.0.0`, not to an older tag.

## 9. Notes, documentation, screenshots and i18n

- [ ] The GitHub release body contains upgrade notes: back up the database and `secret_key`
      before upgrading. Migrations run at startup, and `/readyz` reports when they finish.
      An older image cannot read a database after it migrates to a schema revision that image
      does not recognize. AssetBoard 0.8.2 and earlier predate the rehearsal schema revision.
      Check the revisions printed by the release checks. Roll back by restoring the backup.
- [ ] `docs/deployment.md` has the 1.0 upgrade notes and the image-tag rule. `README.md` and the
      install pages point at the current release.
- [ ] F9.7's screenshot script has been run against the demo data in light/dark and
      desktop/mobile, and the committed images match the script output.
- [ ] F9.7's translation report shows Polish at or above 95% for user-facing strings, with no
      empty or fuzzy entries for strings that ship in v1.0. The catalogs compile
      (`make i18n-compile`) and the CI freshness check passes.
- [ ] The demo builder still seeds every module (including loans and FIRE) and
      `assetboard demo-seed` remains runnable in the release image.

## 10. Final record and hand-off

- [ ] Fill the execution record below with the exact commands, image digest, tag and date.
- [ ] **Operator:** confirm the GitHub release is published, the package visibility allows the
      intended users to pull it, and the release notes link to this checklist.
- [ ] **Operator:** announce the release. If any post-publish check failed, do not announce;
      record the failure and fix forward.

## Execution record

Do not mark a row passed unless the command was run against the named image/tag. "N/A" needs a
reason.

| # | Check | Command or evidence | Result | Date / operator |
| --- | --- | --- | --- | --- |
| 0 | Unit, browser and security checks | `make check`, browser pytest, Security workflow |  |  |
| 1 | Release PR is 1.0.0 | PR link, version files diff |  |  |
| 2 | Candidate fresh install | `release_checks.sh fresh-install assetboard:release-candidate` |  |  |
| 2 | Candidate upgrade from previous stable release (`PREVIOUS_TAG`) | `release_checks.sh upgrade …` |  |  |
| 2 | Candidate backup/restore | `release_checks.sh backup-restore …` |  |  |
| 2 | Candidate forward-only migration | `release_checks.sh upgrade … --require-migration` |  |  |
| 3 | Tag and publish | Release Please run, Docker workflow run |  |  |
| 4 | Published fresh install | `release_checks.sh fresh-install "$IMAGE:$VERSION"` |  |  |
| 5 | Published upgrade from previous tag | `release_checks.sh upgrade …` |  |  |
| 6 | Published forward-only migration from `OLDER_SCHEMA_TAG` | `release_checks.sh upgrade "${OLDER_SCHEMA_TAG#v}" … --require-migration` |  |  |
| 7 | Tags and multi-arch manifests | `release_checks.sh verify-tags …`, digest |  |  |
| 8 | Trivy, pip-audit, SBOM, assets | Workflow runs, `sha256sum --check` |  |  |
| 9 | Notes, docs, screenshots, i18n | Links and F9.7 report |  |  |
| 10 | Operator release hand-off | Release URL, package visibility |  |  |

Manifest digest: `sha256:________________`

Release URL: `________________`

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
