"""Minimal GDB remote serial protocol client for QEMU's gdbstub (unix socket)."""
from __future__ import annotations

import socket
from dataclasses import dataclass
from pathlib import Path

# FACT-RSP: register numbers in QEMU 6.2's Arm gdbstub: p0..pf = r0..r15.
SP, LR, PC = 13, 14, 15


class RspError(Exception):
    pass


@dataclass(frozen=True)
class Stop:
    """Reply to a resume: `exited` when the target ended (W/X reply or closed socket)."""

    exited: bool
    reply: str


def _checksum(payload: str) -> int:
    return sum(payload.encode("ascii")) % 256


class Gdb:
    def __init__(self, sock: socket.socket) -> None:
        self._sock = sock

    @classmethod
    def connect(cls, path: Path, timeout_s: float) -> Gdb:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(timeout_s)
        sock.connect(str(path))
        gdb = cls(sock)
        # FACT-RSP: `p`/`P` answer "" until the client has read the target description.
        gdb.command("qSupported:xmlRegisters=arm")
        gdb.command("qXfer:features:read:target.xml:0,fff")
        return gdb

    def close(self) -> None:
        self._sock.close()

    def _byte(self) -> bytes:
        b = self._sock.recv(1)
        if not b:
            raise EOFError("gdbstub closed the connection")
        return b

    def _send(self, payload: str) -> None:
        self._sock.sendall(f"${payload}#{_checksum(payload):02x}".encode("ascii"))
        ack = self._byte()
        if ack != b"+":
            raise RspError(f"packet {payload!r} not acknowledged: {ack!r}")

    def _recv(self, timeout_s: float | None) -> str:
        self._sock.settimeout(timeout_s)
        while self._byte() != b"$":
            pass
        body = bytearray()
        while (b := self._byte()) != b"#":
            body += b
        sent = int(self._byte() + self._byte(), 16)
        payload = body.decode("ascii")
        if sent != _checksum(payload):
            raise RspError(f"bad checksum on {payload!r}")
        try:
            self._sock.sendall(b"+")
        except BrokenPipeError:
            if payload[:1] not in ("W", "X"):  # QEMU closes right after an exit reply
                raise
        return payload

    def command(self, payload: str, timeout_s: float = 10.0) -> str:
        self._send(payload)
        return self._recv(timeout_s)

    def _ok(self, payload: str) -> None:
        reply = self.command(payload)
        if reply != "OK":
            raise RspError(f"{payload!r} -> {reply!r}")

    def read_reg(self, n: int) -> int:
        reply = self.command(f"p{n:x}")
        if len(reply) != 8:
            raise RspError(f"register {n}: bad reply {reply!r}")
        return int.from_bytes(bytes.fromhex(reply), "little")

    def write_reg(self, n: int, value: int) -> None:
        self._ok(f"P{n:x}={value.to_bytes(4, 'little').hex()}")

    def read_mem(self, addr: int, length: int) -> bytes:
        data = bytes.fromhex(self.command(f"m{addr:x},{length:x}"))
        if len(data) != length:
            raise RspError(f"short read at {addr:#x}: {len(data)} of {length}")
        return data

    def write_mem(self, addr: int, data: bytes) -> None:
        self._ok(f"M{addr:x},{len(data):x}:{data.hex()}")

    def set_breakpoint(self, addr: int) -> None:
        self._ok(f"Z0,{addr:x},2")

    def clear_breakpoint(self, addr: int) -> None:
        self._ok(f"z0,{addr:x},2")

    def interrupt(self, timeout_s: float) -> str:
        """Halt a running target (after `cont` timed out) and return the stop reply."""
        self._sock.sendall(b"\x03")
        return self._recv(timeout_s)

    def resume(self) -> None:
        """Send `c` without waiting; pair with `wait_stop`."""
        self._send("c")

    def wait_stop(self, timeout_s: float) -> Stop:
        """Wait up to `timeout_s` for the stop reply of a `resume`. On TimeoutError the target is
        still running and nothing of the reply has been read, so the wait can be repeated."""
        try:
            reply = self._recv(timeout_s)
        except EOFError:
            return Stop(True, "")
        return Stop(reply[:1] in ("W", "X"), reply)

    def cont(self, timeout_s: float) -> Stop:
        """Resume and wait up to `timeout_s` wall seconds; raises TimeoutError on a hang."""
        self._send("c")
        try:
            reply = self._recv(timeout_s)
        except EOFError:
            return Stop(True, "")
        return Stop(reply[:1] in ("W", "X"), reply)
