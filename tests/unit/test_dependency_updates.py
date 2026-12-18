"""Dependency update runbook and Makefile gates stay reproducible (#505)."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MAKEFILE = ROOT / "Makefile"
RUNBOOK = ROOT / "docs" / "dependency-updates.md"
CONTRIBUTING = ROOT / "CONTRIBUTING.md"
CHECKLIST = ROOT / "docs" / "security-checklist.md"
LINK = re.compile(r"\]\(([^)]+)\)")


def _target_rule(name: str) -> tuple[list[str], list[str]]:
    lines = MAKEFILE.read_text(encoding="utf-8").splitlines()
    for index, line in enumerate(lines):
        if line.startswith(f"{name}:"):
            prerequisites = line.split(":", 1)[1].split()
            recipe: list[str] = []
            for candidate in lines[index + 1 :]:
                if not candidate.startswith("\t"):
                    break
                recipe.append(candidate.strip())
            return prerequisites, recipe
    raise AssertionError(f"Makefile target {name!r} not found")


def _local_links(path: Path) -> list[str]:
    """Relative Markdown links only; external URLs are never fetched or validated."""
    found: list[str] = []
    for raw in LINK.findall(path.read_text(encoding="utf-8")):
        target = raw.split(maxsplit=1)[0].strip("<>")
        if target.startswith(("http://", "https://", "mailto:", "#")):
            continue
        local = target.split("#", 1)[0]
        if local:
            found.append(local)
    return found


def test_makefile_exposes_lock_check_and_deps_refresh_targets() -> None:
    text = MAKEFILE.read_text(encoding="utf-8")
    phony = next(line for line in text.splitlines() if line.startswith(".PHONY:"))
    assert "lock-check" in phony.split()
    assert "deps-refresh" in phony.split()

    lock_prereqs, lock_recipe = _target_rule("lock-check")
    assert lock_prereqs == []
    assert lock_recipe == ["$(UV) lock --check"]

    prereqs, recipe = _target_rule("deps-refresh")
    assert prereqs == []
    assert recipe == [
        "$(UV) lock",
        "$(MAKE) licenses",
        "$(MAKE) lock-check",
        "$(MAKE) licenses-check",
    ]


def test_check_depends_on_lock_check_without_refreshing_the_lockfile() -> None:
    prerequisites, recipe = _target_rule("check")
    assert "lock-check" in prerequisites
    joined = "\n".join(recipe)
    assert "$(UV) lock" not in joined
    assert "$(MAKE) licenses-check" in recipe
    assert "$(MAKE) i18n-check" in recipe


def test_runbook_documents_reproducible_refresh_and_review_commands() -> None:
    text = RUNBOOK.read_text(encoding="utf-8")
    for command in (
        "make deps-refresh",
        "make lock-check",
        "make licenses",
        "make licenses-check",
        "uv lock --check",
        "git diff -- pyproject.toml uv.lock THIRD_PARTY_LICENSES",
        "make check",
    ):
        assert command in text, command
    for required in (
        "THIRD_PARTY_LICENSES",
        "uv.lock",
        "Never hand-edit",
        "runtime closure",
        "dev/test-only",
        "Dockerfile",
        "amd64",
        "arm64",
        "Trivy",
        "pip-audit",
        "AGPL-3.0-or-later",
        "release hold",
    ):
        assert required in text, required


def test_runbook_records_evidence_for_470_472_and_480() -> None:
    text = RUNBOOK.read_text(encoding="utf-8")
    for link in (
        "https://github.com/LexanderPL/AssetBoard/issues/505",
        "https://github.com/LexanderPL/AssetBoard/pull/470",
        "https://github.com/LexanderPL/AssetBoard/pull/472",
        "https://github.com/LexanderPL/AssetBoard/pull/480",
        "https://github.com/LexanderPL/AssetBoard/pull/467",
        "https://github.com/LexanderPL/AssetBoard/actions/runs/46107597988",
        "https://github.com/LexanderPL/AssetBoard/actions/runs/48930417444",
        "https://github.com/LexanderPL/AssetBoard/actions/runs/48930417377",
        "https://github.com/LexanderPL/AssetBoard/actions/runs/48930417419",
        "https://github.com/LexanderPL/AssetBoard/actions/runs/48930493276",
        "https://github.com/LexanderPL/AssetBoard/actions/runs/48930493324",
        "https://github.com/LexanderPL/AssetBoard/actions/runs/50159495113",
        "https://github.com/LexanderPL/AssetBoard/actions/runs/50164170311",
        "https://github.com/LexanderPL/AssetBoard/actions/runs/50175426840",
        "https://github.com/LexanderPL/AssetBoard/actions/runs/50170107860",
        "https://github.com/LexanderPL/AssetBoard/actions/runs/50155768978",
        "https://github.com/LexanderPL/AssetBoard/commit/352299ff8c43177315e8134880d3cd8aab9faf52",
        "https://github.com/LexanderPL/AssetBoard/commit/a22dd86c6d72c41d6d47e0232e0ed7ead7fbef93",
        "https://github.com/LexanderPL/AssetBoard/commit/f05fa3aba04a7f96b712389346e3b8dd210112a9",
        "https://github.com/LexanderPL/AssetBoard/commit/0b2d2ef94b6dbdfac96baa8faf532d4a6fbf541b",
    ):
        assert link in text, link
    for evidence in (
        "CVE-2025-6020",
        "CVE-2026-124851",
        "libpam",
        "libzstd1",
        "Failed writing body",
        "exit 23",
        "THIRD_PARTY_LICENSES is stale",
        "cryptography",
        "python-dateutil",
        "types-pyyaml",
    ):
        assert evidence in text, evidence


def test_dependency_runbook_is_linked_and_checklist_wording_is_current() -> None:
    contributing = CONTRIBUTING.read_text(encoding="utf-8")
    checklist = CHECKLIST.read_text(encoding="utf-8")
    assert "[docs/dependency-updates.md](docs/dependency-updates.md)" in contributing
    assert "[dependency-updates.md](dependency-updates.md)" in checklist
    assert "Dependabot-style upgrades are handled by release-please" not in checklist
    assert "Dependabot proposes uv, Docker and Actions updates" in checklist
    assert "`make deps-refresh`" in checklist


def test_local_markdown_links_in_dependency_docs_exist() -> None:
    for document in (RUNBOOK, CONTRIBUTING, CHECKLIST):
        for local in _local_links(document):
            assert (document.parent / local).resolve().exists(), (document.name, local)
