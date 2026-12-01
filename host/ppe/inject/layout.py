"""Live Task/Mutex layout of the F10 builds and decoding of a snapshot (FACT-OFF)."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path

from ppe.inject.rsp import LR, PC, SP, Gdb

TASK_SIZE = 180  # FACT-OFF
# CUR_TASK_CTXT_PTR points at the TaskCtxt inside `Task.ctxt` (offset 12, spin-lock data at +4).
TASK_FROM_CTXT = 16  # FACT-OFF
ARC_HEADER = 8  # FACT-OFF: ArcInner<Task> = strong, weak, then the Task
OFF_PRIORITY = 156  # FACT-OFF: AtomicCell<TaskPriority>, 4 bytes
OFF_STATE = 174  # FACT-OFF
OFF_IS_UNWINDING = 175  # FACT-OFF
OFF_HAS_RESTARTED = 176  # FACT-OFF
OFF_CONCURRENT_RESTARTABLE = 177  # FACT-OFF
# GenericMutex<u32, (), ()> (the F10 `SHARED`): `owner` is a SpinSchedSafe<Option<Arc<Task>>>
# at 0 (lock byte, then the pointer at +4); null pointer = unowned.
MUTEX_OWNER_PTR = 4  # FACT-OFF
MUTEX_SYMBOL = "SHARED"  # firmware/src/main.rs
CTXT_SYMBOL = "CUR_TASK_CTXT_PTR"  # FACT-P05

PRIO_INTRINSIC, PRIO_INHERITED = 0, 1  # FACT-OFF: PriorityVariant discriminants
STATE_RUNNING = 3  # FACT-OFF: TaskState Initializing=0 Blocked=1 Ready=2 Running=3 Destructing=4
CALLEE_SAVED = tuple(f"r{i}" for i in range(4, 12))
_REG_NUMBERS = {**{f"r{i}": i for i in range(13)}, "sp": SP, "lr": LR, "pc": PC}


@dataclass(frozen=True)
class TaskView:
    intrinsic_priority: int
    inherited_priority: int | None
    state: int
    is_unwinding: bool
    has_restarted: bool
    concurrent_restartable: bool


@dataclass(frozen=True)
class Snapshot:
    regs: dict[str, int]  # r4-r11, sp, lr, pc
    task_addr: int
    task: TaskView
    mutex_owner_addr: int | None  # address of the Task owning SHARED, if any


@dataclass(frozen=True)
class FinalState:
    """RAM read at the end of a run: at the exit breakpoint, or at the horizon after a hang."""

    shared_owner: int  # SHARED.owner pointer (FACT-OFF); 0 = unowned
    at_exit: bool


def read_final(path: Path) -> FinalState:
    raw: object = json.loads(path.read_text())
    if not isinstance(raw, dict):
        raise TypeError(f"{path}: not a JSON object")
    return FinalState(shared_owner=int(raw["shared_owner"]), at_exit=bool(raw["at_exit"]))


def write_final(path: Path, final: FinalState) -> None:
    path.write_text(json.dumps(asdict(final)))


def decode_task(raw: bytes) -> TaskView:
    if len(raw) != TASK_SIZE:
        raise ValueError(f"Task is {TASK_SIZE} bytes, got {len(raw)}")
    tag = raw[OFF_PRIORITY]
    if tag == PRIO_INTRINSIC:
        intrinsic, inherited = raw[OFF_PRIORITY + 1], None
    elif tag == PRIO_INHERITED:
        inherited, intrinsic = raw[OFF_PRIORITY + 1], raw[OFF_PRIORITY + 2]
    else:
        raise ValueError(f"unknown priority discriminant {tag}")
    return TaskView(
        intrinsic_priority=intrinsic,
        inherited_priority=inherited,
        state=raw[OFF_STATE],
        is_unwinding=bool(raw[OFF_IS_UNWINDING]),
        has_restarted=bool(raw[OFF_HAS_RESTARTED]),
        concurrent_restartable=bool(raw[OFF_CONCURRENT_RESTARTABLE]),
    )


def _word(gdb: Gdb, addr: int) -> int:
    return int.from_bytes(gdb.read_mem(addr, 4), "little")


def take_snapshot(gdb: Gdb, syms: dict[str, int]) -> Snapshot:
    task_addr = _word(gdb, syms[CTXT_SYMBOL]) - TASK_FROM_CTXT
    owner_arc = _word(gdb, syms[MUTEX_SYMBOL] + MUTEX_OWNER_PTR)
    return Snapshot(
        regs={n: gdb.read_reg(_REG_NUMBERS[n]) for n in (*CALLEE_SAVED, "sp", "lr", "pc")},
        task_addr=task_addr,
        task=decode_task(gdb.read_mem(task_addr, TASK_SIZE)),
        mutex_owner_addr=owner_arc + ARC_HEADER if owner_arc else None,
    )


def take_final(gdb: Gdb, syms: dict[str, int], at_exit: bool) -> FinalState:
    return FinalState(_word(gdb, syms[MUTEX_SYMBOL] + MUTEX_OWNER_PTR), at_exit)
