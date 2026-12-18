"""Helpers for checking local documentation links, settings and commands."""

from __future__ import annotations

import re
from functools import cache
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[2]
_FENCE = "```"
_INLINE_LINK = re.compile(r"!?\[[^\]]*\]\(([^)]+)\)")
_REFERENCE_DEF = re.compile(r"^\[[^\]]+\]:\s*(\S+)\s*$", re.MULTILINE)
_ENV_NAME = re.compile(r"\bASSETBOARD_[A-Z0-9_]+\b")
_ROOT_DOC_LINK = re.compile(r"(?<![\w/])docs/[\w./-]+\.md(?:#[\w-]+)?")


def without_code_fences(text: str) -> str:
    """Drop fenced code blocks so example syntax is not parsed as Markdown."""
    lines: list[str] = []
    in_fence = False
    for line in text.splitlines():
        if line.lstrip().startswith(_FENCE):
            in_fence = not in_fence
            continue
        if not in_fence:
            lines.append(line)
    return "\n".join(lines)


def github_slug(heading: str) -> str:
    heading = re.sub(r"`([^`]*)`", r"\1", heading)
    heading = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", heading)
    heading = re.sub(r"<[^>]+>", "", heading)
    heading = heading.strip().lower()
    heading = re.sub(r"[^\w\s-]", "", heading)
    return re.sub(r"\s+", "-", heading)


@cache
def anchors(path: Path) -> frozenset[str]:
    text = without_code_fences(path.read_text(encoding="utf-8"))
    seen: dict[str, int] = {}
    result: set[str] = set()
    for line in text.splitlines():
        match = re.match(r"^#{1,6}\s+(.*?)\s*$", line)
        if match is None:
            continue
        heading = re.sub(r"\s+#+\s*$", "", match.group(1))
        base = github_slug(heading)
        count = seen.get(base, 0)
        seen[base] = count + 1
        result.add(base if count == 0 else f"{base}-{count}")
    for match in re.finditer(r'<a\s+(?:id|name)="([^"]+)"', text):
        result.add(match.group(1))
    return frozenset(result)


def _normalize_target(raw: str) -> str:
    target = raw.strip()
    if target.startswith("<") and target.endswith(">"):
        target = target[1:-1]
    return re.sub(r"""\s+["'][^"']*["']$""", "", target).strip()


def _resolve(source: Path, raw: str) -> tuple[Path, str] | str:
    target = _normalize_target(raw)
    if not target or target.startswith(("http://", "https://", "mailto:", "tel:")):
        return ""
    if target.startswith("#"):
        return source, unquote(target[1:])
    path_part, _, fragment = target.partition("#")
    path = (source.parent / unquote(path_part)).resolve()
    if not path.exists():
        return f"{source.relative_to(ROOT)} links to missing {target}"
    if fragment and path.suffix == ".md" and unquote(fragment) not in anchors(path):
        return f"{source.relative_to(ROOT)} links to missing anchor {target}"
    return path, unquote(fragment)


def link_errors(source: Path) -> list[str]:
    text = without_code_fences(source.read_text(encoding="utf-8"))
    raw_targets = _INLINE_LINK.findall(text) + _REFERENCE_DEF.findall(text)
    errors: list[str] = []
    for raw in raw_targets:
        resolved = _resolve(source, raw)
        if isinstance(resolved, str) and resolved:
            errors.append(resolved)
    return errors


def root_doc_link_errors(source: Path) -> list[str]:
    """Check ``docs/...md#anchor`` references in comments of non-Markdown files."""
    text = source.read_text(encoding="utf-8")
    errors: list[str] = []
    for raw in _ROOT_DOC_LINK.findall(text):
        resolved = _resolve(ROOT / "README.md", raw)
        if isinstance(resolved, str) and resolved:
            errors.append(f"{source.relative_to(ROOT)} references missing {raw}")
    return errors


def documented_env_names(text: str) -> set[str]:
    names = set(_ENV_NAME.findall(text))
    return {name for name in names if name != "ASSETBOARD_" and not name.endswith("_")}


def documented_commands(text: str) -> set[str]:
    commands: set[str] = set()
    for line in text.splitlines():
        line = re.sub(
            r"\b(?:docker(?:\s+compose)?|podman)[^\n]*?\bexec\s+(?:-\S+\s+)*assetboard\s+",
            "",
            line,
        )
        line = re.sub(r"\bassetboard\s+assetboard\s+", "assetboard ", line)
        for match in re.finditer(r"(?<![\w.-])assetboard\s+(--help|[a-z][a-z0-9-]*)", line):
            commands.add(match.group(1))
    return commands
