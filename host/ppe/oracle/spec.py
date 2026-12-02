"""Oracle spec for O1 and the markers (proposal 4.1, 5.1). Every value comes from the spec
file of the firmware under test (calibration firmware or f10m); this module has no defaults,
so a missing value fails validation instead of being guessed."""
from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class OracleSpec(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)

    # O1 object: address of Ring = address of `o1_symbol` (.symtab) + `ring_off`
    o1_symbol: str = Field(min_length=1)
    ring_off: int = Field(ge=0)
    head_off: int = Field(ge=0)  # byte offsets inside Ring; Rust may reorder fields, so measured
    tail_off: int = Field(ge=0)
    slots_off: int = Field(ge=0)
    n_slots: int = Field(gt=0)  # 16 in proposal 4.1
    rec_size: int = Field(gt=0)  # sizeof(Rec)
    seq_off: int = Field(ge=0)  # offsets inside Rec
    crc_off: int = Field(ge=0)
    # copy-out buffer address at o1_read_return = SP + copyout_sp_off, rec_size bytes
    copyout_sp_off: int = Field(ge=0)
    # marker symbols (.symtab names)
    entry_marker: str = Field(min_length=1)
    return_marker: str = Field(min_length=1)
    checkpoint_markers: tuple[str, ...]  # O1 is read at the first of these after t3
    # slack on the SysTick shift bound, measured in V3' (no default: not yet measured)
    shift_eps: int = Field(ge=0)

    @property
    def ring_len(self) -> int:
        return max(self.head_off + 4, self.tail_off + 4,
                   self.slots_off + self.n_slots * self.rec_size)
