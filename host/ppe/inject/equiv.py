"""V2' injection-equivalence harness (proposal 6): natural trigger against injection, per site.

For one site of the `equiv` firmware the harness runs the same ELF twice under QEMU:
- natural: the trigger fires by itself (stack limit for P and Pd, `panic!` for X, an index out of
  range for E), and
- injected: the trigger is disarmed and the injector forces the same panic at the site's
  decision instruction `dec(s)` from the Rev 8 inventory (proposal 3.1), as 6.2 prescribes.
Both runs stop at the unwind boundary (`bl create_unwind_state` in `start_unwind_entry`, FACT-NATP)
and at the first `svc 253` landing-pad call, capture the state of proposal 6.1 and compare it.
"""
from __future__ import annotations

import re
import shutil
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from ppe.inject.equiv_params import (
    CLASS_E,
    CLASS_P,
    CLASS_PD,
    CLASS_X,
    EqParams,
    patch,
)
from ppe.inject.layout import (
    ARC_HEADER,
    CTXT_SYMBOL,
    MUTEX_OWNER_PTR,
    TASK_FROM_CTXT,
    TASK_SIZE,
    TaskView,
    decode_task,
)
from ppe.inject.qemu_replay import BL_SIZE, exit_breakpoint
from ppe.inject.qmp import Qmp
from ppe.inject.rsp import LR, PC, SP, Gdb
from ppe.qemu import launch
from ppe.qemu.memtrace import (
    EventKind,
    TraceRecord,
    plugin_for,
    read_trace,
    symbol_addrs,
    unwind_entry,
    write_sites,
)
from ppe.scanner.cfg import Binary, build_cfg, load_binary
from ppe.scanner.inventory import SiteRec, scan_inventory

TLS_ADDR = 0x2000_0000  # FACT-TLS
TLS_PENDING = TLS_ADDR + 8  # FACT-TLS: unwind_pending
UIC_SIZE = 112  # FACT-NATP: UnwindInitContext
UIC_FIELDS = ("r4", "r5", "r6", "r7", "r8", "r9", "r10", "r11", "lr", "sp",
              "before_bound", "unwinder_bound")  # FACT-NATP; d8..d15 follow as u64
SVC_LAND = 253  # FACT-P01B: TaskUnwindLand
SVC_OVERFLOW = {CLASS_P: 255, CLASS_PD: 254}  # FACT-P01, FACT-SVC254
LOCK_SYMBOL = "EQ_LOCK"  # firmware/src/equiv.rs
INIT_REF = 4096  # first stacklet size of the measuring run
E_FAIL_IDX = 100  # out of range for the 4-element arrays of the E sites
HORIZON_S = 60.0
CLASS_NAME = {CLASS_P: "P", CLASS_PD: "Pd", CLASS_X: "X", CLASS_E: "E"}
SITE_PATTERN = {CLASS_P: r"equiv_sites\d+eq_p_(\d\d)", CLASS_PD: r"drop_in_place.*equiv_sites..EqD(\d\d)",
                CLASS_X: r"equiv_sites\d+eq_x_(\d\d)", CLASS_E: r"equiv_sites\d+eq_e_(\d\d)"}
SITE_CLS = {CLASS_P: "P", CLASS_PD: "Pd", CLASS_X: "X", CLASS_E: "E"}


@dataclass(frozen=True)
class Capture:
    regs: dict[str, int]  # r0-r12, sp, lr, pc at the stop
    uic: bytes  # the UnwindInitContext (boundary stops only, else empty)
    tls: bytes  # 16 bytes at 0x20000000
    task: TaskView
    task_addr: int
    owner_is_task: bool  # EQ_LOCK is owned by the current task
    owner_raw: int
    extend_count: int | None  # STACK_EXTEND_COUNT


@dataclass(frozen=True)
class RunOut:
    boundary: Capture | None
    landing: Capture | None
    sinkblock_regs: dict[str, int] | None  # natural E: r0-r3, r12 at the sink block
    exit_owner: int | None  # EQ_LOCK owner word at the exit breakpoint
    svc: tuple[tuple[int, int], ...]  # (svc number, pc) in execution order
    site_hit: bool  # the natural trigger executed the site's diverting instruction
    timed_out: bool
    returncode: int | None
    init_size: int
    measured_remaining: int | None


@dataclass(frozen=True)
class SitePlan:
    cls: int
    index: int
    site: SiteRec
    frame_n: int | None  # P and Pd: the prologue's `cmp.w ip, #N`


@dataclass(frozen=True)
class Tools:
    """Everything derived once from the ELF."""

    elf: Path
    so: Path
    entry: int  # start_unwind_entry, Thumb bit clear
    boundary: int  # the `bl create_unwind_state`
    landing: tuple[int, ...]  # every `svc 253`
    syms: dict[str, int]
    extend_sym: int | None
    exit_pc: int


def find_tools(elf: Path, so: Path) -> Tools:
    b = load_binary(elf)
    syms = symbol_addrs(elf)
    entry = unwind_entry(syms, elf) & ~1
    fn = b.func_at(entry)
    create = {f.lo for f in b.funcs if "create_unwind_state" in f.name}
    if fn is None:
        raise ValueError(f"{elf}: start_unwind_entry is not a sized function")
    calls = [i.addr for i in b.function_insns(fn) if i.kind == "call" and i.target in create]
    if len(calls) != 1:
        raise ValueError(f"{elf}: expected one bl create_unwind_state, found {calls}")
    landing = tuple(sorted(a for a, i in b.insns.items() if i.kind == "svc" and i.target == SVC_LAND))
    ext = next((a for n, a in syms.items() if n.endswith("STACK_EXTEND_COUNT17" + n[-19:])
                or re.search(r"STACK_EXTEND_COUNT", n)), None)
    return Tools(elf, so, entry, calls[0], landing, syms, ext, exit_breakpoint(elf))


def plans(elf: Path, b: Binary | None = None) -> dict[int, list[SitePlan]]:
    """The Rev 8 inventory's sites of each equiv class, ordered by site index."""
    binary = b or load_binary(elf)
    inv = scan_inventory(elf)
    out: dict[int, list[SitePlan]] = {c: [] for c in SITE_PATTERN}
    for cls, pat in SITE_PATTERN.items():
        rx = re.compile(pat)
        found: dict[int, SiteRec] = {}
        for s in inv.sites:
            m = rx.search(s.func)
            if m and s.cls == SITE_CLS[cls] and s.dec is not None:
                found.setdefault(int(m.group(1)), s)
        for idx in sorted(found):
            s = found[idx]
            n = _frame_n(binary, s) if cls in SVC_OVERFLOW else None
            out[cls].append(SitePlan(cls, idx, s, n))
    return out


def _frame_n(b: Binary, s: SiteRec) -> int:
    """FACT-P01: the compare before the `bge.n` is `cmp.w ip, #N`; dec is the `bge.n`."""
    assert s.dec is not None
    prev = max(a for a in b.insns if a < s.dec)
    m = re.search(r"#(0x[0-9a-f]+|\d+)", b.insns[prev].op_str)
    if not b.insns[prev].mnemonic.startswith("cmp") or m is None:
        raise ValueError(f"{s.func}: no `cmp ip, #N` before the decision branch")
    return int(m.group(1), 0)


# ---- running one QEMU instance -------------------------------------------------------------

Action = Literal["go", "kill"]
Handler = Callable[[Gdb, int], Action]


def _drive(t: Tools, elf: Path, workdir: Path, trace_sites: list[int],
           handlers: dict[int, Handler]) -> tuple[list[TraceRecord], bool, int | None]:
    """Run `elf` with one-shot breakpoints. Each stop runs its handler, then the breakpoint is
    removed and execution resumes (a `c` at a breakpoint would re-report it, FACT-RSP)."""
    workdir.mkdir(parents=True, exist_ok=True)
    sites, out = workdir / "run.sites", workdir / "run.trace"
    write_sites(sites, trace_sites)
    plugin = plugin_for(t.so, elf, out, sites)
    sockdir = Path(tempfile.mkdtemp(prefix="ppe"))
    debug = launch.Debug(sockdir / "gdb", sockdir / "qmp")
    proc = None
    timed_out = False
    gdb: Gdb | None = None
    qmp: Qmp | None = None
    try:
        with (workdir / "qemu.log").open("wb") as log:
            proc = launch.start(launch.build_cmdline(elf, plugin, debug), log)
            _wait_sockets([debug.gdb_sock, debug.qmp_sock], proc.poll)
            gdb = Gdb.connect(debug.gdb_sock, 10.0)
            qmp = Qmp.connect(debug.qmp_sock, 10.0)
            for pc in handlers:
                gdb.set_breakpoint(pc)
            try:
                while handlers:
                    if gdb.cont(HORIZON_S).exited:
                        break
                    pc = gdb.read_reg(PC) & ~1
                    handler = handlers.pop(pc, None)
                    if handler is None:
                        raise RuntimeError(f"stopped at unexpected pc {pc:#x}")
                    action = handler(gdb, pc)
                    gdb.clear_breakpoint(pc)
                    if action == "kill":
                        qmp.execute("quit")
                        break
                else:
                    gdb.cont(HORIZON_S)
            except TimeoutError:
                timed_out = True
                qmp.execute("quit")
            proc.wait(timeout=30)
    finally:
        if proc is not None and proc.poll() is None:
            proc.kill()
            proc.wait()
        for c in (gdb, qmp):
            if c is not None:
                c.close()
        shutil.rmtree(sockdir)
    trace = read_trace(out) if out.exists() else []
    return trace, timed_out, None if proc is None else proc.returncode


def _wait_sockets(paths: list[Path], poll: Callable[[], int | None]) -> None:
    import time
    deadline = time.monotonic() + 10.0
    while not all(p.exists() for p in paths):
        if poll() is not None or time.monotonic() > deadline:
            raise RuntimeError("QEMU did not open its debug sockets")
        time.sleep(0.02)


def _word(gdb: Gdb, addr: int) -> int:
    return int.from_bytes(gdb.read_mem(addr, 4), "little")


def _capture(t: Tools, gdb: Gdb, boundary: bool) -> Capture:
    regs = {f"r{i}": gdb.read_reg(i) for i in range(13)}
    regs.update(sp=gdb.read_reg(SP), lr=gdb.read_reg(LR), pc=gdb.read_reg(PC))
    uic = gdb.read_mem(regs["r0"], UIC_SIZE) if boundary else b""
    task_addr = _word(gdb, t.syms[CTXT_SYMBOL]) - TASK_FROM_CTXT
    owner_arc = _word(gdb, t.syms[LOCK_SYMBOL] + MUTEX_OWNER_PTR)
    ext = _word(gdb, t.extend_sym) if t.extend_sym is not None else None
    return Capture(regs, uic, gdb.read_mem(TLS_ADDR, 16), decode_task(gdb.read_mem(task_addr, TASK_SIZE)),
                   task_addr, owner_arc != 0 and owner_arc + ARC_HEADER == task_addr, owner_arc, ext)


def _svc_events(trace: list[TraceRecord]) -> tuple[tuple[int, int], ...]:
    return tuple((r.addr, r.pc) for r in trace
                 if r.kind is EventKind.SVC and r.addr in (252, 253, 254, 255))


@dataclass
class _Collect:
    boundary: Capture | None = None
    landing: Capture | None = None
    sinkblock: dict[str, int] | None = None
    exit_owner: int | None = None
    measured: int | None = None


def _site_params(plan: SitePlan, natural: bool, init_size: int) -> EqParams:
    cls = plan.cls
    return EqParams(cls, plan.index, arm=1 if natural else 0, init_size=init_size,
                    limit=1 if natural and cls in SVC_OVERFLOW else 0,
                    idx=E_FAIL_IDX if natural and cls == CLASS_E else 0)


def measure(t: Tools, plan: SitePlan, workdir: Path) -> int:
    """Free stacklet bytes (sp - bound) at the site's overflow check, with the reference stack."""
    got = _Collect()

    def at_dec(gdb: Gdb, _: int) -> Action:
        got.measured = gdb.read_reg(SP) - _word(gdb, TLS_ADDR)
        return "kill"

    assert plan.site.dec is not None
    elf = patch(t.elf, workdir / "measure.elf", _site_params(plan, False, INIT_REF))
    _drive(t, elf, workdir / "measure", [plan.site.dec], {plan.site.dec: at_dec})
    if got.measured is None or plan.frame_n is None:
        raise RuntimeError(f"{plan.site.func}: the site was not reached in the measuring run")
    return got.measured


def init_size_for(remaining: int, n: int) -> int:
    """First stacklet size that leaves fewer than `n` free bytes at the check (so the prologue
    overflows), starting from the reference size that left `remaining`."""
    if remaining < n:
        return INIT_REF
    delta = 8 * (-(-(remaining - n + 1) // 8))
    return INIT_REF - delta


def run_site(t: Tools, plan: SitePlan, natural: bool, init_size: int, nat: RunOut | None,
             workdir: Path) -> RunOut:
    """One run of the site, natural or injected (`nat` supplies the natural sink-block operands
    for E). Stops: the decision instruction (injected), the E sink block (natural), the unwind
    boundary, every `svc 253` (first one counts) and the exit breakpoint."""
    got = _Collect()
    s = plan.site
    assert s.dec is not None
    block = _block_start(load_binary(t.elf), s) if plan.cls == CLASS_E else None

    def at_boundary(gdb: Gdb, _: int) -> Action:
        got.boundary = _capture(t, gdb, True)
        return "go"

    def at_exit(gdb: Gdb, _: int) -> Action:
        got.exit_owner = _word(gdb, t.syms[LOCK_SYMBOL] + MUTEX_OWNER_PTR)
        return "go"

    def at_sinkblock(gdb: Gdb, _: int) -> Action:
        got.sinkblock = {r: gdb.read_reg(i) for i, r in ((0, "r0"), (1, "r1"), (2, "r2"), (3, "r3"), (12, "r12"))}
        return "go"

    def inject(gdb: Gdb, _: int) -> Action:
        if plan.cls == CLASS_P:  # 6.2: PC := start_unwind_entry at the bge
            gdb.write_reg(PC, t.entry | 1)
        elif plan.cls == CLASS_PD:  # 6.2: unwind_pending := 1, the drop epilogue does the rest
            gdb.write_mem(TLS_PENDING, (1).to_bytes(4, "little"))
        elif plan.cls == CLASS_X:  # 6.2: PC := entry, LR := return address of the sink call
            gdb.write_reg(LR, (s.addr + BL_SIZE) | 1)
            gdb.write_reg(PC, t.entry | 1)
        else:  # E: PC := sink block with the operands of the failing comparison
            assert nat is not None and nat.sinkblock_regs is not None and block is not None
            for i, r in ((0, "r0"), (1, "r1"), (2, "r2"), (3, "r3"), (12, "r12")):
                gdb.write_reg(i, nat.sinkblock_regs[r])
            gdb.write_reg(PC, block | 1)
        return "go"

    handlers: dict[int, Handler] = {t.boundary: at_boundary, t.exit_pc: at_exit}
    if natural and block is not None:
        handlers[block] = at_sinkblock
    if not natural:
        handlers[s.dec] = inject
    # any svc 253 may come first: the first stop wins and removes the other landing breakpoints
    elf = patch(t.elf, workdir / "run.elf", _site_params(plan, natural, init_size))
    first_landing: dict[int, Handler] = {}

    def make_landing(addr: int) -> Handler:
        def h(gdb: Gdb, pc: int) -> Action:
            if got.landing is None:
                got.landing = _capture(t, gdb, False)
            for other in t.landing:
                if other != addr and other in handlers:
                    gdb.clear_breakpoint(other)
                    handlers.pop(other, None)
            return "go"
        return h

    for a in t.landing:
        first_landing[a] = make_landing(a)
    handlers.update(first_landing)
    sites = [s.addr, s.dec]
    trace, timed_out, rc = _drive(t, elf, workdir / "run", sites, handlers)
    svc = _svc_events(trace)
    hit = _site_hit(plan, trace)
    return RunOut(got.boundary, got.landing, got.sinkblock, got.exit_owner, svc, hit, timed_out, rc,
                  init_size, None)


def _site_hit(plan: SitePlan, trace: list[TraceRecord]) -> bool:
    """The traced site address (the sink call or the `svc`) executed, as a SITE or SVC event."""
    pc = plan.site.addr
    return any(r.pc == pc and r.kind in (EventKind.SITE, EventKind.SVC) for r in trace)


def _block_start(b: Binary, s: SiteRec) -> int:
    f = b.func_at(s.addr)
    assert f is not None
    cfg = build_cfg(b, f)
    for blk in cfg.blocks:
        if blk.insns[0].addr <= s.addr <= blk.insns[-1].addr:
            return blk.start
    raise ValueError(f"{s.func}: no block holds {s.addr:#x}")


# ---- comparison ---------------------------------------------------------------------------

@dataclass(frozen=True)
class FieldResult:
    name: str  # proposal 6.1 field
    equal: bool
    allowed: str  # justification when `equal` is False and the difference is allowed (6.2)
    detail: str

    @property
    def ok(self) -> bool:
        return self.equal or bool(self.allowed)


@dataclass(frozen=True)
class SiteResult:
    cls: int
    index: int
    func: str
    natural_ok: bool  # the natural run reached the very site, and unwound
    fields: tuple[FieldResult, ...]
    triage: str  # "" = pass; else benign / injector bug / semantic gap
    note: str = ""
    errors: tuple[str, ...] = field(default=())

    @property
    def passed(self) -> bool:
        return self.natural_ok and all(f.ok for f in self.fields) and not self.errors


def _uic_fields(uic: bytes) -> dict[str, int]:
    words = [int.from_bytes(uic[i:i + 4], "little") for i in range(0, 48, 4)]
    return dict(zip(UIC_FIELDS, words, strict=True))


def _cmp(name: str, a: object, b: object, allowed: str = "") -> FieldResult:
    eq = a == b
    return FieldResult(name, eq, "" if eq else allowed, "equal" if eq else f"natural {a} vs injected {b}")


def compare(plan: SitePlan, nat: RunOut, inj: RunOut) -> SiteResult:
    """Fields 1-7 of proposal 6.1 (field 8, the outcome, is reported next to them)."""
    cls = plan.cls
    errors: list[str] = []
    ok_nat = nat.site_hit and nat.boundary is not None and not nat.timed_out
    if inj.boundary is None or inj.landing is None or nat.landing is None or nat.boundary is None:
        return SiteResult(cls, plan.index, plan.site.func, ok_nat, (), "injector bug",
                          errors=("a run did not reach the boundary or the first landing pad",))
    fr: list[FieldResult] = []
    runtime = cls in (CLASS_X, CLASS_E)
    nb, ib = nat.boundary, inj.boundary
    ref_nat, ref_inj = (nat.landing, inj.landing) if runtime else (nb, ib)
    where = "first landing pad" if runtime else "boundary"
    nu, iu = _uic_fields(nb.uic), _uic_fields(ib.uic)
    callee = ("r4", "r5", "r6", "r7", "r8", "r9", "r10", "r11")
    if runtime:
        fr.append(_cmp(f"1 r4-r11 ({where})", [ref_nat.regs[r] for r in callee], [ref_inj.regs[r] for r in callee]))
        fr.append(_cmp(f"2 SP, LR ({where})", (ref_nat.regs["sp"], ref_nat.regs["lr"]),
                       (ref_inj.regs["sp"], ref_inj.regs["lr"])))
        fr.append(_cmp("6 UnwindInitContext (entry; absent runtime frames)", nb.uic, ib.uic,
                       allowed="frames of the panic runtime are absent on the injected path; the "
                               "boundary moves to the first landing pad (6.2)"))
    else:
        fr.append(_cmp("1 r4-r11, d8-d15", nb.uic[:32] + nb.uic[48:], ib.uic[:32] + ib.uic[48:]))
        fr.append(_cmp("2 SP, LR as captured", (nu["sp"], nu["lr"]), (iu["sp"], iu["lr"])))
        extra = ""
        diff = {k: (nu[k], iu[k]) for k in nu if nu[k] != iu[k]}
        if cls == CLASS_P and set(diff) <= {"unwinder_bound"}:
            extra = "unwinder stacklet is a heap address (6.2: compared relative to the allocator base)"
        fr.append(_cmp("6 full UnwindInitContext", nb.uic, ib.uic, allowed=extra))
    fr.append(_cmp(f"3 Task state, priority, is_unwinding ({where})", ref_nat.task, ref_inj.task))
    fr.append(_cmp(f"4 TLS words +0/+4/+8 ({where})", ref_nat.tls[:12], ref_inj.tls[:12]))
    fr.append(_cmp(f"5 mutex owner is the current task ({where})", ref_nat.owner_is_task, ref_inj.owner_is_task))
    fr.append(_cmp("7 landing-pad sequence (svc 253 pcs, in order)",
                   [p for n, p in nat.svc if n == SVC_LAND], [p for n, p in inj.svc if n == SVC_LAND]))
    fr.append(_cmp("8 outcome proxy (return code, lock free at exit, svc 253 count)",
                   (nat.returncode, nat.exit_owner == 0, sum(1 for n, _ in nat.svc if n == SVC_LAND)),
                   (inj.returncode, inj.exit_owner == 0, sum(1 for n, _ in inj.svc if n == SVC_LAND))))
    if cls == CLASS_P and nb.extend_count is not None and ib.extend_count is not None:
        fr.append(FieldResult("allowed: STACK_EXTEND_COUNT natural = injected + 1",
                              nb.extend_count == ib.extend_count + 1, "",
                              f"natural {nb.extend_count}, injected {ib.extend_count}"))
    failed = [f for f in fr if not f.ok]
    triage = "" if ok_nat and not failed else ("semantic gap" if ok_nat else "injector bug")
    return SiteResult(cls, plan.index, plan.site.func, ok_nat, tuple(fr), triage, errors=tuple(errors))


def run_pair(t: Tools, plan: SitePlan, workdir: Path) -> SiteResult:
    """Natural run, injected run, comparison; the work directory holds both runs' artifacts."""
    try:
        init = INIT_REF
        if plan.cls in SVC_OVERFLOW:
            assert plan.frame_n is not None
            init = init_size_for(measure(t, plan, workdir), plan.frame_n)
        nat = run_site(t, plan, True, init, None, workdir / "nat")
        inj = run_site(t, plan, False, init, nat, workdir / "inj")
        return compare(plan, nat, inj)
    except (RuntimeError, ValueError, TimeoutError, AssertionError) as e:
        return SiteResult(plan.cls, plan.index, plan.site.func, False, (), "injector bug",
                          errors=(f"{type(e).__name__}: {e}",))
