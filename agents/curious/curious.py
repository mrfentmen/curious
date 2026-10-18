"""Curious's lockwork: find what's unknown, then go get it.

A curious agent doesn't wait to be asked. It scans its environment (repo, files, recent
work) for knowledge gaps — things it should know but doesn't — and seeks the information
proactively. Unlike contextink (which acquires context when asked), curious finds gaps
on its own and goes and gets the answer.

Parsing is rules, not vibes: a gap is a missing piece of knowledge (no README, no tests,
unfamiliar file types, undocumented functions). Seeking is deterministic: scan the
filesystem, read the file, extract the fact. Nothing here reads a model's mind.
"""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

GAP_KINDS = ("missing_doc", "missing_tests", "unfamiliar", "undocumented", "stale", "unknown_dep")


def scan_gaps(cwd: str) -> list[dict]:
    """Scan a repo for knowledge gaps. Returns list of gap dicts."""
    root = Path(cwd or ".")
    gaps = []
    # No README
    has_readme = any((root / n).is_file() for n in ("README.md", "README.rst", "README.txt", "README"))
    if not has_readme:
        gaps.append({"kind": "missing_doc", "target": str(root),
                     "question": "what does this project do? (no README found)",
                     "priority": 3})
    # No tests
    has_tests = any(p.name.startswith("test") or p.name.endswith("_test.py")
                    for p in root.rglob("*.py")) or (root / "tests").is_dir() or (root / "test").is_dir()
    if not has_tests and any(p.suffix == ".py" for p in root.rglob("*")):
        gaps.append({"kind": "missing_tests", "target": str(root),
                     "question": "how is this tested? (no test files found)",
                     "priority": 2})
    # Unfamiliar file types
    known_exts = {".py", ".js", ".ts", ".md", ".json", ".yaml", ".yml", ".toml",
                  ".cfg", ".txt", ".html", ".css", ".sh", ".rs", ".go", ".java"}
    unfamiliar = set()
    try:
        for p in root.rglob("*"):
            if p.is_file() and p.suffix and p.suffix not in known_exts:
                unfamiliar.add(p.suffix)
    except OSError:
        pass
    for ext in sorted(unfamiliar)[:5]:
        gaps.append({"kind": "unfamiliar", "target": ext,
                     "question": f"what is a {ext} file and how is it used here?",
                     "priority": 1})
    # Undocumented Python modules (no docstring)
    try:
        for p in sorted(root.rglob("*.py")):
            if p.name.startswith("test"):
                continue
            try:
                text = p.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            lines = text.splitlines()
            # check if first non-empty line is a docstring
            first_code = next((l.strip() for l in lines if l.strip()), "")
            if first_code and not first_code.startswith('"""') and not first_code.startswith("'''"):
                if "def " in text or "class " in text:
                    gaps.append({"kind": "undocumented", "target": str(p.relative_to(root)),
                                 "question": f"what does {p.name} do? (no module docstring)",
                                 "priority": 1})
    except OSError:
        pass
    # Unknown dependencies (from package.json or requirements.txt)
    pj = root / "package.json"
    if pj.is_file():
        try:
            data = json.loads(pj.read_text())
            deps = list((data.get("dependencies") or {}).keys())
            if len(deps) > 10:
                gaps.append({"kind": "unknown_dep", "target": "package.json",
                             "question": f"what do these {len(deps)} dependencies do? "
                                         f"({', '.join(deps[:5])}...)",
                             "priority": 1})
        except (ValueError, OSError):
            pass
    # Sort by priority desc
    gaps.sort(key=lambda g: -g["priority"])
    return gaps


def seek_file(path: str) -> dict | None:
    """Try to answer a gap by reading the file. Returns {fact, source} or None."""
    p = Path(path)
    if not p.is_file():
        return None
    try:
        text = p.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    # Extract first docstring or first meaningful line
    fact = ""
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith('"""') or stripped.startswith("'''"):
            fact = stripped.strip("\"'").strip()
            break
        if stripped and not stripped.startswith("#") and not stripped.startswith("import"):
            fact = stripped[:120]
            break
    if not fact:
        fact = f"({p.name}: {len(text.splitlines())} lines, no docstring)"
    return {"fact": fact, "source": str(p)}


def render_gaps(gaps: list[dict]) -> str:
    if not gaps:
        return "no gaps found — I know everything about this repo (or it's empty)."
    lines = [f"found {len(gaps)} knowledge gap(s), ranked by priority:"]
    for i, g in enumerate(gaps):
        lines.append(f"  [{i+1}] ({g['kind']}) {g['question']}")
        lines.append(f"      target: {g['target']}")
    return "\n".join(lines)


def render_known(learned: list[dict]) -> str:
    if not learned:
        return "nothing learned yet. run 'scan' to find gaps, then 'seek' to fill them."
    lines = [f"learned {len(learned)} fact(s):"]
    for entry in learned:
        lines.append(f"  - {entry['fact']}  (source: {entry['source']})")
    return "\n".join(lines)
