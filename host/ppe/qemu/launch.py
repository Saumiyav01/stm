"""The ONLY QEMU launcher (CLAUDE.md). Do not add -icount flags without an ADR."""
from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path

# ADR-001: target machine is netduinoplus2 (Hopter's own runner uses it; FACT-QEMUV lists it).
MACHINE = "netduinoplus2"
QEMU = "qemu-system-arm"


@dataclass(frozen=True)
class RunResult:
    returncode: int | None  # None on timeout
    timed_out: bool
    stdout: str
    stderr: str
    cmdline: list[str]


def build_cmdline(elf: Path) -> list[str]:
    return [QEMU, "-machine", MACHINE, "-nographic",
            "-semihosting-config", "enable=on,target=native",
            "-kernel", str(elf)]


def run(elf: Path, timeout_s: float = 20.0) -> RunResult:
    """Run `elf` to completion or `timeout_s` wall seconds (timeout => hang)."""
    cmd = build_cmdline(elf)
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_s, check=False)
    except subprocess.TimeoutExpired as e:
        out = e.stdout.decode(errors="replace") if isinstance(e.stdout, bytes) else (e.stdout or "")
        err = e.stderr.decode(errors="replace") if isinstance(e.stderr, bytes) else (e.stderr or "")
        return RunResult(None, True, out, err, cmd)
    return RunResult(p.returncode, False, p.stdout, p.stderr, cmd)
