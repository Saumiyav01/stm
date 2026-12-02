"""The six record types exchanged between modules (blueprint, "Shared data schemas")."""
from __future__ import annotations

from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ppe.schemas.base import Record

Config = Literal["B0", "B1r", "B1c", "B2c"]
SiteClass = Literal["S1", "S2", "S3", "S4"]
Terminal = Literal["none", "T0a", "T0b", "hang", "reset"]
Validity = Literal["valid", "oracle-invalid"]
# proposal 5.1 integrity rule + 5.2 bit-band rule
InvalidReason = Literal["marker-count", "marker-order", "non-repeatable", "bitband-access",
                        "determinism"]
Label = Literal["recovered-clean", "recovered-with-exposure", "safe-but-stuck",
                "unsafe-but-running"]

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


class Omega(Record):
    """Revision 8 outcome tuple (proposal 2.2), one per run, plus the run's validity.

    None = n/a (`l_repl` for B0, `r` for B0) or not evaluated yet (`s_iso`, `d_out`, `m_dl`).
    A run with validity "oracle-invalid" carries no verdict: every predicate is None and it
    never yields a label, so it cannot be counted as a recovery failure.
    """

    s_state: bool | None
    s_read: bool | None
    s_iso: bool | None
    l_others: bool | None
    l_repl: bool | None
    d_out: NonNegInt | None  # t4 - t0, instructions (QEMU) or cycles (HW)
    m_dl: NonNegInt | None
    r: bool | None
    t: Terminal
    validity: Validity
    invalid_reasons: list[InvalidReason]

    @model_validator(mode="after")
    def _validity_consistent(self) -> Self:
        if (self.validity == "valid") != (not self.invalid_reasons):
            raise ValueError("invalid_reasons must be non-empty exactly when oracle-invalid")
        if self.validity == "oracle-invalid" and any(
                v is not None for v in (self.s_state, self.s_read, self.s_iso, self.l_others,
                                        self.l_repl, self.d_out, self.m_dl, self.r)):
            raise ValueError("an oracle-invalid run carries no predicate values")
        return self


def derive_labels(o: Omega) -> frozenset[Label]:
    """Derived labels (proposal 2.2), never stored as the primary result.

    A label is asserted only when the predicates it needs are known; an invalid run has none.
    `l_repl` n/a (None) is neutral in the conjunction L_others and L_repl.
    """
    if o.validity != "valid":
        return frozenset()
    out: set[Label] = set()
    if o.r is True and o.s_state is True and o.s_read is True and o.s_iso is True:
        out.add("recovered-clean")
    if o.r is True and o.s_read is False:
        out.add("recovered-with-exposure")
    if o.s_state is True and o.s_read is True and (
            o.l_others is False or o.l_repl is False):
        out.add("safe-but-stuck")
    if o.s_state is False and o.l_others is True:
        out.add("unsafe-but-running")
    return frozenset(out)
