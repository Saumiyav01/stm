"""E1 record run (proposal 8, 9 phase P8d): every reachable point of the twelve f10m builds, the
dry-run protocol without a point limit, after the preregistration freeze.

Refuses to start (8, "Reproducibility") when the work tree has uncommitted changes to tracked
files, when the freeze tag is missing, or when a frozen path differs from the tag. Writes
points.jsonl, meta.json and manifest.json (sha256 of the dataset and of every ELF) to --out.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path

from ppe.campaign import dryrun

FREEZE_TAG = "prereg-E1-v1"
FROZEN = ("docs/preregistration_E1.md", "firmware", "plugins", "host/ppe/campaign",
          "host/ppe/oracle", "host/ppe/qemu", "host/ppe/inject", "host/ppe/scanner",
          "host/ppe/abstraction", "host/ppe/analysis", "host/ppe/schemas")


class NotFrozen(Exception):
    pass


def _git(*args: str) -> str:
    return subprocess.run(["git", *args], check=True, capture_output=True, text=True).stdout


def check_tree(tag: str = FREEZE_TAG) -> str:
    """The `git describe` of a clean tree whose frozen paths equal the freeze tag."""
    if _git("status", "--porcelain", "--untracked-files=no").strip():
        raise NotFrozen("uncommitted changes to tracked files")
    if subprocess.run(["git", "rev-parse", "-q", "--verify", f"refs/tags/{tag}"],
                      capture_output=True, check=False).returncode != 0:
        raise NotFrozen(f"freeze tag {tag} missing")
    changed = _git("diff", "--name-only", tag, "HEAD", "--", *FROZEN).split()
    if changed:
        raise NotFrozen(f"frozen paths changed since {tag}: {changed}")
    return _git("describe", "--tags", "--always").strip()


def sha256(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--build-root", type=Path, default=Path("build/thumbv7em-none-eabihf"))
    ap.add_argument("--out", type=Path, default=Path("results/E1"))
    ap.add_argument("--workers", type=int, default=8)
    args = ap.parse_args(argv)
    try:
        version = check_tree()
    except NotFrozen as e:
        sys.exit(f"E1 refused: {e}")
    work = Path("scratch/E1_work")
    dryrun.main(["--build-root", str(args.build_root), "--tool-version", version,
                 "--out", str(work), "--workers", str(args.workers)])
    args.out.mkdir(parents=True, exist_ok=True)
    for name in ("points.jsonl", "meta.json"):
        (args.out / name).write_bytes((work / name).read_bytes())
    manifest = {"tool_version": version, "freeze_tag": FREEZE_TAG,
                "points.jsonl": sha256(args.out / "points.jsonl"),
                "elfs": {d.name: sha256(d / "f10m.elf") for d in dryrun.builds(args.build_root)}}
    (args.out / "manifest.json").write_text(json.dumps(manifest, indent=1) + "\n")
    print(f"E1 -> {args.out}")


if __name__ == "__main__":
    main()
