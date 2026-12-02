"""Calibration cell parameters and their patching into the `calib` ELF image (proposal 5.5).

The cell is data in the ELF (`CAL_PARAMS`, firmware/src/calib.rs): patching the file bytes before
launch needs no breakpoint and no gdb write, so a no-stop run and a stopped run of one cell
execute identical code from reset.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass
from pathlib import Path

from elftools.elf.elffile import ELFFile
from elftools.elf.sections import SymbolTableSection

PARAMS_SYMBOL = "CAL_PARAMS"
_FMT = struct.Struct("<5I")  # CalParams in firmware/src/calib.rs: five u32, repr(C)

# firmware/src/calib.rs constants
MODE_GOLDEN, MODE_CONSUMER, MODE_REPLACEMENT, MODE_NONE, MODE_DOUBLE = 0, 1, 2, 3, 4
FIELD_TAIL, FIELD_SEQ, FIELD_PAYLOAD, FIELD_CRC = 0, 1, 2, 3
MODES = {"golden": MODE_GOLDEN, "consumer": MODE_CONSUMER, "replacement": MODE_REPLACEMENT,
         "none": MODE_NONE, "double": MODE_DOUBLE}
FIELDS = {"tail": FIELD_TAIL, "seq": FIELD_SEQ, "payload": FIELD_PAYLOAD, "crc": FIELD_CRC}


@dataclass(frozen=True)
class CalParams:
    mode: int
    field: int
    width: int  # bytes written torn: 1, 2 or 4
    long_window: bool
    corrupt_after: int = 1  # consumer periods completed before the word is torn

    def pack(self) -> bytes:
        return _FMT.pack(self.mode, self.field, self.width, int(self.long_window),
                         self.corrupt_after)


def _file_offset(elf: Path, addr: int, length: int) -> int:
    """File offset of the initial image of `length` bytes at run address `addr`. The file holds
    the image of .data at its flash load address, and `-kernel` loads exactly those bytes."""
    with elf.open("rb") as f:
        for seg in ELFFile(f).iter_segments():
            if seg["p_type"] != "PT_LOAD":
                continue
            lo = int(seg["p_vaddr"])
            if lo <= addr and addr + length <= lo + int(seg["p_filesz"]):
                return int(seg["p_offset"]) + addr - lo
    raise ValueError(f"{elf}: {addr:#x}+{length} is not file-backed")


def symbol(elf: Path, name: str) -> tuple[int, int]:
    """(address, size) of a .symtab symbol."""
    with elf.open("rb") as f:
        symtab = ELFFile(f).get_section_by_name(".symtab")
        if not isinstance(symtab, SymbolTableSection):
            raise TypeError(f"{elf}: no .symtab")
        found = symtab.get_symbol_by_name(name)
        if not found:
            raise ValueError(f"{elf}: no symbol {name}")
        sym = found[0]
        return int(sym["st_value"]), int(sym["st_size"])


def image_bytes(elf: Path, addr: int, length: int) -> bytes:
    """The initial image (as loaded by `-kernel`) of `length` bytes at `addr`."""
    at = _file_offset(elf, addr, length)
    with elf.open("rb") as f:
        f.seek(at)
        return f.read(length)


def read_params(elf: Path) -> bytes:
    addr, size = symbol(elf, PARAMS_SYMBOL)
    if size != _FMT.size:
        raise ValueError(f"{elf}: {PARAMS_SYMBOL} is {size} bytes, expected {_FMT.size}")
    return image_bytes(elf, addr, size)


def patch_params(src: Path, dst: Path, params: CalParams) -> Path:
    """Copy `src` to `dst` with the cell written into CAL_PARAMS' image."""
    addr, size = symbol(src, PARAMS_SYMBOL)
    if size != _FMT.size:
        raise ValueError(f"{src}: {PARAMS_SYMBOL} is {size} bytes, expected {_FMT.size}")
    at = _file_offset(src, addr, size)
    data = bytearray(src.read_bytes())
    data[at:at + size] = params.pack()
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_bytes(bytes(data))
    return dst


def patch_symbol(src: Path, dst: Path, name: str, data: bytes) -> Path:
    """Copy `src` to `dst` with `data` written over the initial image of symbol `name`."""
    addr, size = symbol(src, name)
    if size != len(data):
        raise ValueError(f"{src}: {name} is {size} bytes, got {len(data)}")
    at = _file_offset(src, addr, size)
    image = bytearray(src.read_bytes())
    image[at:at + size] = data
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_bytes(bytes(image))
    return dst
