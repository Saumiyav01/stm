"""EQ_PARAMS of the V2' equivalence firmware (firmware/src/equiv.rs): pack and patch."""
from __future__ import annotations

import struct
from dataclasses import dataclass
from pathlib import Path

from ppe.oracle.calib_params import patch_symbol

PARAMS_SYMBOL = "EQ_PARAMS"
_FMT = struct.Struct("<6I")  # EqParams in firmware/src/equiv.rs: six u32, repr(C)
CLASS_P, CLASS_PD, CLASS_X, CLASS_E = 1, 2, 3, 4


@dataclass(frozen=True)
class EqParams:
    cls: int
    site: int
    arm: int = 0  # 1 = the natural trigger fires (X panics, E indexes out of range)
    init_size: int = 0  # first stacklet size, 0 = default
    limit: int = 0  # stack limit, 0 = none
    idx: int = 0  # E: the index the site uses

    def pack(self) -> bytes:
        return _FMT.pack(self.cls, self.site, self.arm, self.init_size, self.limit, self.idx)


def patch(src: Path, dst: Path, params: EqParams) -> Path:
    return patch_symbol(src, dst, PARAMS_SYMBOL, params.pack())
