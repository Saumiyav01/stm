"""Export JSON Schema for every record type (pydantic models are the source of truth)."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from pydantic import BaseModel

from ppe.schemas.models import Outcome, Point, RunRecord, Site, StateClass, VVector

MODELS: tuple[type[BaseModel], ...] = (Site, StateClass, Point, VVector, Outcome, RunRecord)


def export_schemas(out_dir: Path) -> list[Path]:
    """Write <Model>.schema.json per record into out_dir; deterministic output."""
    out_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for model in MODELS:
        path = out_dir / f"{model.__name__}.schema.json"
        schema = model.model_json_schema()
        path.write_text(json.dumps(schema, indent=2, sort_keys=True) + "\n")
        written.append(path)
    return written


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("out_dir", type=Path, nargs="?", default=Path("specs/schemas"))
    args = ap.parse_args(argv)
    for p in export_schemas(args.out_dir):
        print(p)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
