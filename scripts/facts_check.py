#!/usr/bin/env python3
"""Verify FACT-xxx references in code against docs/facts.md.

Rules:
  * every FACT-xxx referenced in code must exist in the ledger;
  * every FACT used in non-test code must be `verified`, except on lines
    that fail loudly (compile_error!("needs FACT-..") / NeedsFact("FACT-.."));
  * every such fail-loud reference must map to an *unverified* entry
    (a stale guard on a verified fact must be removed).
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LEDGER = ROOT / "docs" / "facts.md"
EXTS = {".rs", ".py", ".c", ".h", ".toml", ".yaml", ".yml", ".sh", ".mk"}
SKIP_DIRS = {".git", "third_party", "results", "build", "target", "scratch",
             "docs", "__pycache__", ".venv", "node_modules", "pilot"}
SKIP_FILES = {Path("scripts/facts_check.py")}
FACT_RE = re.compile(r"\bFACT-[A-Z0-9]+\b")
LOUD_RE = re.compile(r"compile_error!\s*\(\s*\"needs\s+FACT-|NeedsFact\s*\(")
ROW_RE = re.compile(r"^\|\s*(FACT-[A-Z0-9]+)\s*\|(.*)\|\s*$")


def load_ledger() -> dict[str, str]:
    facts: dict[str, str] = {}
    for line in LEDGER.read_text().splitlines():
        m = ROW_RE.match(line)
        if not m:
            continue
        cols = [c.strip() for c in m.group(2).split("|")]
        # cols: claim, status, evidence, commit
        facts[m.group(1)] = cols[1].lower() if len(cols) > 1 else ""
    return facts


def is_test(rel: Path) -> bool:
    return ("tests" in rel.parts or "validation" in rel.parts
            or rel.name.startswith("test_") or rel.name.endswith("_test.py"))


def source_files():
    for p in ROOT.rglob("*"):
        if not p.is_file() or p.suffix not in EXTS:
            continue
        rel = p.relative_to(ROOT)
        if rel in SKIP_FILES or SKIP_DIRS & set(rel.parts):
            continue
        yield p, rel


def main() -> int:
    if not LEDGER.exists():
        print(f"facts-check: missing {LEDGER}")
        return 1
    facts = load_ledger()
    errors: list[str] = []
    refs = 0
    for p, rel in source_files():
        for no, line in enumerate(p.read_text(errors="replace").splitlines(), 1):
            ids = FACT_RE.findall(line)
            if not ids:
                continue
            loud = bool(LOUD_RE.search(line))
            for fid in ids:
                refs += 1
                status = facts.get(fid)
                where = f"{rel}:{no}"
                if status is None:
                    errors.append(f"{where}: {fid} not in docs/facts.md")
                elif loud and status == "verified":
                    errors.append(f"{where}: stale fail-loud guard, {fid} is verified")
                elif not loud and status != "verified" and not is_test(rel):
                    errors.append(f"{where}: {fid} is '{status}', not verified")
    if errors:
        print("facts-check FAILED")
        print("\n".join(errors))
        return 1
    print(f"facts-check OK: {refs} reference(s), {len(facts)} ledger entries")
    return 0


if __name__ == "__main__":
    sys.exit(main())
