"""The ONLY QEMU launcher (CLAUDE.md). Do not add -icount flags without an ADR."""
from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import IO

# ADR-001: target machine is netduinoplus2 (Hopter's own runner uses it; FACT-QEMUV lists it).
MACHINE = "netduinoplus2"
QEMU = "qemu-system-arm"


@dataclass(frozen=True)
class Plugin:
    """A TCG plugin and its `key=value` arguments (QEMU 6.2 `-plugin file,k=v`, FACT-QEMU)."""

    path: Path
    args: tuple[str, ...]


@dataclass(frozen=True)
class Debug:
    """Start halted (-S) with a GDB-RSP and a QMP unix socket (blueprint §1.2)."""

    gdb_sock: Path
    qmp_sock: Path


@dataclass(frozen=True)
class RunResult:
    returncode: int | None  # None on timeout
    timed_out: bool
    stdout: str
    stderr: str
    cmdline: list[str]


def _no_comma(parts: list[str]) -> list[str]:
    if any("," in p for p in parts):
        raise ValueError(f"',' is an option separator and cannot appear in {parts}")
    return parts


def build_cmdline(elf: Path, plugin: Plugin | None = None, debug: Debug | None = None) -> list[str]:
    cmd = [QEMU, "-machine", MACHINE, "-nographic",
           "-icount", "shift=0,align=off,sleep=off",  # ADR-003
           "-semihosting-config", "enable=on,target=native",
           "-kernel", str(elf)]
    if plugin is not None:
        cmd += ["-plugin", ",".join(_no_comma([str(plugin.path), *plugin.args]))]
    if debug is not None:
        gdb, qmp = _no_comma([str(debug.gdb_sock), str(debug.qmp_sock)])
        cmd += ["-S", "-gdb", f"unix:{gdb},server,nowait", "-qmp", f"unix:{qmp},server,nowait"]
    return cmd


def start(cmd: list[str], log: IO[bytes]) -> subprocess.Popen[bytes]:
    """Start QEMU without waiting; stdout and stderr go to `log`."""
    return subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT)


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
