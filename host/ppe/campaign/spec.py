"""Campaign spec (JSON) and the deterministic build matrix with one `build_id` per ELF."""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, get_args

from pydantic import BaseModel, ConfigDict, Field

from ppe.schemas.models import Config, Env, SiteClass

CONFIG_ORDER: tuple[str, ...] = get_args(Config)


class BuildSpec(BaseModel):
    """One cell of the workload matrix: which ELF realises (config, env)."""

    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)

    config: Config
    env: Env
    elf: Annotated[str, Field(min_length=1)]


class CampaignSpec(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)

    name: Annotated[str, Field(pattern=r"^[A-Za-z0-9_.-]+$")]
    builds: Annotated[list[BuildSpec], Field(min_length=1)]
    funcs: Annotated[list[str], Field(min_length=1)]  # demangled Site.func to enumerate
    classes: Annotated[list[SiteClass], Field(min_length=1)]
    ks: Annotated[list[Annotated[int, Field(ge=1)]], Field(min_length=1)]
    horizon_s: Annotated[float, Field(gt=0)]  # wall seconds before a run counts as a hang


@dataclass(frozen=True)
class Build:
    index: int  # position in the deterministic matrix order
    config: Config
    env: Env
    elf: Path
    build_id: str  # sha256 of the ELF


def load_spec(path: Path) -> tuple[CampaignSpec, str]:
    """The spec and the sha256 of its bytes (recorded in the manifest)."""
    raw = path.read_bytes()
    return CampaignSpec.model_validate_json(raw), hashlib.sha256(raw).hexdigest()


def resolve_builds(spec: CampaignSpec) -> list[Build]:
    """Matrix order is (config order, hog, depth): independent of the order in the spec file."""
    ordered = sorted(spec.builds, key=lambda b: (CONFIG_ORDER.index(b.config), b.env.hog,
                                                 b.env.depth))
    cells = [(b.config, b.env) for b in ordered]
    if len(set(cells)) != len(cells):
        raise ValueError("a (config, env) cell appears twice in the spec")
    builds = [Build(i, b.config, b.env, Path(b.elf),
                    hashlib.sha256(Path(b.elf).read_bytes()).hexdigest())
              for i, b in enumerate(ordered)]
    if len({b.build_id for b in builds}) != len(builds):
        raise ValueError("two cells point at byte-identical ELFs (same build_id)")
    return builds
