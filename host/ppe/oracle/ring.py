"""O1 invariants and the read verdict (proposal 4.1 invariants, 5.3). Pure functions on bytes."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from ppe.oracle.spec import OracleSpec

U32 = 0xFFFFFFFF
# The CRC algorithm is not specified anywhere yet; the spec's owner supplies the predicate over
# the raw Rec bytes (True = crc field matches).
CrcOk = Callable[[bytes], bool]


@dataclass(frozen=True)
class ReadSample:
    """What Pass 2 read at one `o1_read_return` stop."""

    copyout: bytes  # rec_size bytes at SP + copyout_sp_off
    head: int
    tail: int


@dataclass(frozen=True)
class ReadVerdict:
    accepted: bool  # the copy-out buffer carries a valid crc, i.e. the reader returned it
    exposed: bool  # accepted and invariants over the buffer and counters do not hold


def u32(raw: bytes, off: int) -> int:
    return int.from_bytes(raw[off:off + 4], "little")


def count(head: int, tail: int) -> int:
    return (tail - head) & U32  # free-running u32 counters (proposal 4.1)


def ring_invariants_ok(ring: bytes, spec: OracleSpec, crc_ok: CrcOk) -> bool:
    """Invariants 1-3 over a whole ring image read at a checkpoint."""
    if len(ring) < spec.ring_len:
        raise ValueError(f"ring image is {len(ring)} bytes, need {spec.ring_len}")
    head, tail = u32(ring, spec.head_off), u32(ring, spec.tail_off)
    n = count(head, tail)
    if n > spec.n_slots:
        return False
    prev: int | None = None
    for i in range(n):
        idx = ((head + i) & U32) % spec.n_slots
        at = spec.slots_off + idx * spec.rec_size
        rec = ring[at:at + spec.rec_size]
        if not crc_ok(rec):
            return False
        seq = u32(rec, spec.seq_off)
        if prev is not None and seq != (prev + 1) & U32:
            return False
        prev = seq
    return True


def read_verdict(sample: ReadSample, prev_seq: int | None, spec: OracleSpec,
                 crc_ok: CrcOk) -> ReadVerdict:
    """Section 5.3: judge the values the reader returned, at the point of consumption.

    Not accepted (crc mismatch) => not exposed. Accepted => exposed iff Inv_o fails over the
    buffer V and the counters read at the same marker: count <= n_slots, and `seq` consecutive
    with the previous accepted read of the same run.
    """
    if len(sample.copyout) != spec.rec_size:
        raise ValueError(f"copy-out buffer is {len(sample.copyout)} bytes, need {spec.rec_size}")
    if not crc_ok(sample.copyout):
        return ReadVerdict(accepted=False, exposed=False)
    ok = count(sample.head, sample.tail) <= spec.n_slots
    if prev_seq is not None:
        ok = ok and u32(sample.copyout, spec.seq_off) == (prev_seq + 1) & U32
    return ReadVerdict(accepted=True, exposed=not ok)
