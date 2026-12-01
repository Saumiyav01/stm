"""Gate V2 (Phase P2): scanner determinism and basic coverage over all 4 ELF variants."""
from __future__ import annotations

import hashlib
import subprocess
from collections import Counter
from pathlib import Path

import pytest

from ppe.scanner.scan import scan_elf, write_catalog

ROOT = Path(__file__).resolve().parent.parent
CONFIGS = ["B0", "B1r", "B1c", "B2c"]
TOOL_VERSION = subprocess.run(
    ["git", "-C", str(ROOT), "describe", "--always", "--dirty"],
    capture_output=True, text=True, check=True,
).stdout.strip()


def elf_path(cfg: str) -> Path:
    return ROOT / "build" / "thumbv7em-none-eabihf" / cfg / "f10.elf"


@pytest.fixture(scope="session", autouse=True)
def built() -> None:
    r = subprocess.run(["make", "-C", str(ROOT), "elfs"], check=False, capture_output=True, text=True)
    assert r.returncode == 0, f"make elfs failed:\n{r.stdout}\n{r.stderr}"


@pytest.mark.parametrize("cfg", CONFIGS)
def test_deterministic_unique_and_covering(cfg: str, tmp_path: Path) -> None:
    elf = elf_path(cfg)
    first = scan_elf(elf, TOOL_VERSION)
    second = scan_elf(elf, TOOL_VERSION)
    assert first == second

    build_id = hashlib.sha256(elf.read_bytes()).hexdigest()
    assert {s.build_id for s in first} == {build_id}
    pairs = [(s.build_id, s.addr) for s in first]
    assert len(pairs) == len(set(pairs)), "duplicate (build_id, pc)"
    assert [s.addr for s in first] == sorted(s.addr for s in first)

    classes = Counter(s.cls for s in first)
    assert classes["S1"] > 0 and classes["S2"] > 0, classes

    # Independent oracle: objdump's own count of `svc 255` equals the S2 sites.
    dis = subprocess.run(
        ["arm-none-eabi-objdump", "-d", "--no-show-raw-insn", str(elf)],
        capture_output=True, text=True, check=True,
    ).stdout
    assert classes["S2"] == sum(1 for ln in dis.splitlines() if "\tsvc\t255\t" in ln)

    a, b = tmp_path / "a", tmp_path / "b"
    write_catalog(first, a)
    write_catalog(second, b)
    for name in ("sites.jsonl", "sites.parquet"):
        assert (a / name).read_bytes() == (b / name).read_bytes()
