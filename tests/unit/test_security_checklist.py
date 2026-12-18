"""The security checklist must stay complete and honest (F9.6)."""

from __future__ import annotations

import re
from pathlib import Path

from tests.unit.doc_helpers import link_errors

CHECKLIST = Path(__file__).resolve().parents[2] / "docs" / "security-checklist.md"
MATRIX_HEADING = "### Decision matrix for the 15 gaps"
ROW = re.compile(
    r"^\| (?P<id>\d+\.\d+\.\d+) \| (?P<requirement>.*?) \| "
    r"(?P<status>Done|N/A|Gap) \| (?P<evidence>.*?) \|$"
)


def rows() -> list[re.Match[str]]:
    return [
        match
        for line in CHECKLIST.read_text(encoding="utf-8").splitlines()
        if (match := ROW.match(line))
    ]


def decision_rows() -> list[list[str]]:
    text = CHECKLIST.read_text(encoding="utf-8")
    section = text.split(MATRIX_HEADING, maxsplit=1)[1]
    section = section.split("\n### ", maxsplit=1)[0].split("\n## ", maxsplit=1)[0]
    result: list[list[str]] = []
    for line in section.splitlines():
        if not re.match(r"^\| \d+\.\d+\.\d+ \|", line):
            continue
        result.append([cell.strip() for cell in line.strip().strip("|").split("|")])
    return result


def test_checklist_covers_every_asvs_40_level_1_requirement_once() -> None:
    found = [match["id"] for match in rows()]
    # ASVS 4.0.3 Level 1 has 127 requirements across V2-V14; V1 has none.
    assert len(found) == 127
    assert len(set(found)) == len(found)
    assert found[0] == "2.1.1" and found[-1] == "14.5.3"


def test_every_row_has_a_status_and_a_link_or_an_na_reason() -> None:
    for match in rows():
        assert match["status"] in {"Done", "N/A", "Gap"}
        evidence = match["evidence"].strip()
        assert evidence, match["id"]
        if match["status"] in {"Done", "Gap"}:
            assert "](" in evidence, f"{match['id']} has no code or test link"


def test_every_gap_is_repeated_in_the_summary() -> None:
    text = CHECKLIST.read_text(encoding="utf-8")
    summary = text.split("### Genuine gaps and follow-ups", 1)[1].split("\n## ", 1)[0]
    gap_ids = [match["id"] for match in rows() if match["status"] == "Gap"]
    for gap_id in gap_ids:
        assert f"**{gap_id}**" in summary, gap_id


def test_checklist_names_the_ci_and_license_artefacts() -> None:
    text = CHECKLIST.read_text(encoding="utf-8")
    for required in (
        "security.yml",
        "docker.yml",
        "THIRD_PARTY_LICENSES",
        "Trivy",
        "pip-audit",
        "SBOM",
    ):
        assert required in text, required


def test_summary_counts_match_the_rows() -> None:
    text = CHECKLIST.read_text(encoding="utf-8")
    counts = {
        status: sum(1 for row in rows() if row["status"] == status)
        for status in ("Done", "N/A", "Gap")
    }
    for status, count in counts.items():
        assert re.search(rf"\| {re.escape(status)} \| {count} \|", text), (status, count)


def test_every_local_link_target_exists() -> None:
    text = CHECKLIST.read_text(encoding="utf-8")
    for target in re.findall(r"\]\((\.\./[^)#]+)", text):
        assert (CHECKLIST.parent / target).resolve().exists(), target


def test_every_local_link_and_anchor_resolves() -> None:
    assert link_errors(CHECKLIST) == []


def test_gap_summary_lists_every_gap_once() -> None:
    text = CHECKLIST.read_text(encoding="utf-8")
    summary = text.split("### Genuine gaps and follow-ups", 1)[1].split("\n## ", 1)[0]
    bullets = re.findall(r"^- \*\*(\d+\.\d+\.\d+)\*\*", summary, re.MULTILINE)
    assert bullets == [match["id"] for match in rows() if match["status"] == "Gap"]


def test_decision_matrix_covers_every_gap_with_profile_rationale_and_follow_up() -> None:
    matrix = decision_rows()
    gap_ids = [match["id"] for match in rows() if match["status"] == "Gap"]
    assert len(matrix) == 15
    assert [row[0] for row in matrix] == gap_ids
    for row in matrix:
        gap_id, _risk, local_only, internet_facing, priority, follow_up = row
        assert local_only and "Accept" in local_only, gap_id
        assert internet_facing and "Harden" in internet_facing, gap_id
        assert local_only != internet_facing, gap_id
        assert priority in {"P1", "P2", "P3"}, gap_id
        assert re.search(r"\]\(specs/backlog-post-1\.0\.md#[^)]+\)", follow_up), gap_id


def test_core_controls_cover_public_self_hosting_without_lockout_or_new_services() -> None:
    text = CHECKLIST.read_text(encoding="utf-8")
    section = text.split("### Core controls", maxsplit=1)[1].split("\n### ", maxsplit=1)[0]
    compact = " ".join(section.split()).lower()
    for required in (
        "https",
        "assetboard_base_url",
        "assetboard_trusted_proxies",
        "administrator mfa and recovery",
        "totp",
        "reset-mfa",
        "reset-password",
        "create-admin",
        "public demo separation",
        "assetboard_demo_enabled",
        "not forced",
        "not locked out",
        "optional",
        "smtp",
        "oidc",
        "hibp",
        "clamav",
        "no forced changes on upgrade",
    ):
        assert required in compact, required
