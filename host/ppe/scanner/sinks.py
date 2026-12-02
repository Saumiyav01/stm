"""Panic sinks and their site class (proposal 3.1, 7.1 items 2-3).

E: a compiler or library guard (bounds, arithmetic, `unwrap`/`expect` failure helpers).
X: an explicit panic (`panic`, `panic_fmt`, `panic_explicit`, `rust_begin_unwind`, `rust_panic*`).
Helpers reached only while unwinding (`panic_cannot_unwind`, `panic_in_cleanup`) are not sinks:
they have no guarding branch, only landing-pad entry (FACT-SINKS lists the helpers present).
"""
from __future__ import annotations

import re
from typing import Literal

from ppe.scanner.scan import segments

SinkClass = Literal["E", "X"]

_EXACT: dict[str, SinkClass] = {
    "core::panicking::panic": "X",
    "core::panicking::panic_fmt": "X",
    "core::panicking::panic_explicit": "X",
    "core::panicking::panic_nounwind": "X",
    "core::panicking::panic_nounwind_fmt": "X",
    "core::panicking::panic_nounwind_nobacktrace": "X",
    "core::panicking::assert_failed": "X",
    "rust_begin_unwind": "X",
    "core::option::unwrap_failed": "E",
    "core::result::unwrap_failed": "E",
    "core::option::expect_failed": "E",
    "core::panicking::panic_bounds_check": "E",
}
_RUST_PANIC = re.compile(r"^rust_panic")


def sink_class(mangled: str) -> SinkClass | None:
    path = "::".join(segments(mangled))
    if path in _EXACT:
        return _EXACT[path]
    if _RUST_PANIC.match(path):
        return "X"
    if path.startswith("core::panicking::panic_const::panic_const_"):
        return "E"
    if path.startswith("core::slice::index::slice_") and path.endswith("_fail"):
        return "E"
    return None
