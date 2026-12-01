"""Shared base for all PPE records."""
from __future__ import annotations

from typing import Annotated

from pydantic import BaseModel, ConfigDict, StringConstraints

# SHA-256 of the ELF the record was produced from (lowercase hex).
BuildId = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
# `git describe` output of the tool tree; never empty.
ToolVersion = Annotated[str, StringConstraints(min_length=1, strip_whitespace=True)]


class Record(BaseModel):
    """Strict, immutable record; carries provenance so no result joins the wrong binary."""

    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)

    build_id: BuildId
    tool_version: ToolVersion
