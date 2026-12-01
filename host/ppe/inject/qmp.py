"""Minimal QMP client: capabilities handshake and synchronous commands."""
from __future__ import annotations

import json
import socket
from pathlib import Path


class QmpError(Exception):
    pass


class Qmp:
    def __init__(self, sock: socket.socket) -> None:
        self._sock = sock
        self._buf = b""

    @classmethod
    def connect(cls, path: Path, timeout_s: float) -> Qmp:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(timeout_s)
        sock.connect(str(path))
        qmp = cls(sock)
        qmp._read()  # greeting
        qmp.execute("qmp_capabilities")
        return qmp

    def _read(self) -> dict[str, object]:
        while b"\n" not in self._buf:
            chunk = self._sock.recv(4096)
            if not chunk:
                raise EOFError("QMP closed the connection")
            self._buf += chunk
        line, self._buf = self._buf.split(b"\n", 1)
        msg: object = json.loads(line)
        if not isinstance(msg, dict):
            raise QmpError(f"unexpected QMP message: {line!r}")
        return {str(k): v for k, v in msg.items()}

    def execute(self, command: str) -> object:
        self._sock.sendall(json.dumps({"execute": command}).encode() + b"\n")
        while True:
            msg = self._read()
            if "event" in msg:
                continue
            if "error" in msg:
                raise QmpError(f"{command}: {msg['error']}")
            return msg.get("return")

    def close(self) -> None:
        self._sock.close()
