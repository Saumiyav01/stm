"""The ONLY QEMU launcher (CLAUDE.md). Do not add -icount flags without an ADR."""
from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path

# ADR-001: target machine is netduinoplus2 (Hopter's own runner uses it; FACT-QEMUV lists it).
MACHINE = "netduinoplus2"
QEMU = "qemu-system-arm"


@dataclass(frozen=True)
class Plugin:
    """A TCG plugin and its `key=value` arguments (QEMU 6.2 `-plugin file,k=v`, FACT-QEMU)."""

    path: Path
    args: tuple[str, ...]


@dataclass(frozen=True)
class RunResult:
    returncode: int | None  # None on timeout
    timed_out: bool
    stdout: str
    stderr: str
    cmdline: list[str]


def _plugin_option(plugin: Plugin) -> str:
    parts = [str(plugin.path), *plugin.args]
    if any("," in p for p in parts):
        raise ValueError(f"',' is a separator in -plugin and cannot appear in {parts}")
    return ",".join(parts)


def build_cmdline(elf: Path, plugin: Plugin | None = None) -> list[str]:
    cmd = [QEMU, "-machine", MACHINE, "-nographic",
           "-icount", "shift=0,align=off,sleep=off",  # ADR-003
           "-semihosting-config", "enable=on,target=native",
           "-kernel", str(elf)]
    if plugin is not None:
        cmd += ["-plugin", _plugin_option(plugin)]
    return cmd


def run(elf: Path, timeout_s: float = 20.0, plugin: Plugin | None = None) -> RunResult:
    """Run `elf` to completion or `timeout_s` wall seconds (timeout => hang)."""
    cmd = build_cmdline(elf, plugin)
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_s, check=False)
    except subprocess.TimeoutExpired as e:
        out = e.stdout.decode(errors="replace") if isinstance(e.stdout, bytes) else (e.stdout or "")
        err = e.stderr.decode(errors="replace") if isinstance(e.stderr, bytes) else (e.stderr or "")
        return RunResult(None, True, out, err, cmd)
    return RunResult(p.returncode, False, p.stdout, p.stderr, cmd)
