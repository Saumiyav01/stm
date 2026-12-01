"""The six record types exchanged between modules (blueprint, "Shared data schemas")."""
from __future__ import annotations

from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ppe.schemas.base import Record

Config = Literal["B0", "B1r", "B1c", "B2c"]
SiteClass = Literal["S1", "S2", "S3", "S4"]
Terminal = Literal["none", "T0a", "T0b", "hang", "reset"]

NonNegInt = Annotated[int, Field(ge=0)]


class Env(BaseModel):
    """Environment factors of experiment E1."""

    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)

    hog: bool
    depth: Literal["shallow", "deep"]


class Site(Record):
    """Module 3a output (sites.jsonl)."""

    site_id: Annotated[str, Field(pattern=r"^S[1-4]:0x[0-9a-fA-F_]+$")]  # "S3:0x0800_1a3c"
    cls: SiteClass
    addr: NonNegInt  # address of the branch/call that diverts to panic
    panic_target: Annotated[str, Field(min_length=1)]
    func: Annotated[str, Field(min_length=1)]
    src: str | None  # file:line from DWARF
    in_drop: bool
    region: Annotated[str, Field(min_length=1)]  # region id from regions.yaml

    @model_validator(mode="after")
    def _id_matches_class(self) -> Self:
        if self.site_id.split(":")[0] != self.cls:
            raise ValueError(f"site_id {self.site_id!r} does not match cls {self.cls!r}")
        return self


class StateClass(Record):
    """sigma(p): scheduler/lock state at a point, read from RAM symbols.

    None = not measured: no verified RAM location for it yet (FACT-P05 covers Task/Mutex only).
    """

    held_locks: list[str]  # multiset of lock symbols held by S
    guard_depth: NonNegInt | None
    unwind_depth: NonNegInt | None
    in_drop: bool
    runnable_prios: list[NonNegInt] | None


class Point(Record):
    """Module 3b output (points.parquet)."""

    site_id: Annotated[str, Field(pattern=r"^S[1-4]:0x[0-9a-fA-F_]+$")]
    k: Annotated[int, Field(ge=1)]  # k-th occurrence in window
    n: NonNegInt  # icount at the site instruction
    config: Config
    env: Env
    sigma: StateClass

    @model_validator(mode="after")
    def _provenance_consistent(self) -> Self:
        if (self.sigma.build_id, self.sigma.tool_version) != (self.build_id, self.tool_version):
            raise ValueError("sigma provenance differs from point provenance")
        return self


class VVector(Record):
    """Module 4: unwinder-visible state (items 1-8)."""

    regs: dict[str, int]  # r4-r11, sp (+ s16-s31 if FP context live)
    frames: list[tuple[str, int]]  # (function, CFA), top -> entry
    landing_pads: list[int]
    live_drops: list[str]
    locks: list[str]
    task_flags: dict[str, int]  # IN_DROP, OVERFLOWED, stack boundary
    task: dict[str, object]  # prio, state, stacklets
    sched_effects: dict[str, object]  # demotion, replacement clone, refcounts


class Outcome(Record):
    """Module 5 output, one per run.

    Predicate fields are None until the oracle (Module 5) has evaluated the run; the injector
    alone fills only `terminal` and `t`.
    """

    s_state: bool | None
    s_read: bool | None
    s_isolation: bool | None
    l_others: bool | None
    l_replacement: bool | None
    max_blocked_icount: NonNegInt | None
    d_out: NonNegInt | None
    missed_deadlines: NonNegInt | None
    recovered: bool | None  # None for B0 and for runs the oracle has not evaluated
    terminal: Terminal
    detected: bool | None
    t: dict[str, int | None]  # t0..t4 in icount (QEMU) or cycles (HW)
    label: str  # derived, never primary


class RunRecord(Record):
    """Module 6: results/<campaign>/*.parquet."""

    run_id: Annotated[str, Field(min_length=1)]
    point: Point
    outcome: Outcome
    signature: Annotated[str, Field(min_length=1)]  # hash(outcome tuple, site, progress, sigma)
    seed: int | None
    wall_s: Annotated[float, Field(ge=0)]
    qemu_cmdline: str

    @model_validator(mode="after")
    def _provenance_consistent(self) -> Self:
        for name, rec in (("point", self.point), ("outcome", self.outcome)):
            if (rec.build_id, rec.tool_version) != (self.build_id, self.tool_version):
                raise ValueError(f"{name} provenance differs from run provenance")
        return self
