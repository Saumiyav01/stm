"""Gate V1 (Phase P1 subset): all 4 configs build, hash, boot, run a baseline cycle."""
from __future__ import annotations

import hashlib
import subprocess
from pathlib import Path

import pytest

from ppe.qemu import launch

ROOT = Path(__file__).resolve().parent.parent
CONFIGS = ["B0", "B1r", "B1c", "B2c"]


def elf_path(cfg: str) -> Path:
    return ROOT / "build" / "thumbv7em-none-eabihf" / cfg / "f10.elf"


@pytest.fixture(scope="session", autouse=True)
def built() -> None:
    r = subprocess.run(["make", "-C", str(ROOT), "elfs"], check=False, capture_output=True, text=True)
    assert r.returncode == 0, f"make elfs failed:\n{r.stdout}\n{r.stderr}"


@pytest.mark.parametrize("cfg", CONFIGS)
def test_build_id_and_baseline(cfg: str) -> None:
    elf = elf_path(cfg)
    assert elf.is_file(), f"missing {elf}"
    build_id = hashlib.sha256(elf.read_bytes()).hexdigest()
    assert len(build_id) == 64
    res = launch.run(elf, timeout_s=20.0)
    assert not res.timed_out, "baseline hung"
    assert res.returncode == 0, f"baseline exit {res.returncode}\n{res.stdout}\n{res.stderr}"
