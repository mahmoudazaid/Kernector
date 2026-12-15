#!/usr/bin/env python3
"""Validate and append a PROTOCOL §11 manual baseline capture record."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


HARNESS_ROOT = Path(__file__).resolve().parents[1]
if str(HARNESS_ROOT) not in sys.path:
    sys.path.insert(0, str(HARNESS_ROOT))

from contracts.manual_baseline import (  # noqa: E402
    ManualBaselineContractError,
    validate_manual_baseline_record,
)


DEFAULT_DIR = HARNESS_ROOT / "runs" / "manual_baseline"


def _safe_output_path(output_dir: Path, record_id: str) -> Path:
    """Resolve record path under output_dir; reject path escape."""
    if not record_id or record_id != Path(record_id).name:
        raise SystemExit(
            f"record_id must be a plain filename stem, got {record_id!r}"
        )
    if any(part in {"..", ".", ""} for part in Path(record_id).parts):
        raise SystemExit(f"record_id path escape rejected: {record_id!r}")
    if "/" in record_id or "\\" in record_id:
        raise SystemExit(f"record_id path escape rejected: {record_id!r}")
    output_root = output_dir.resolve()
    out = (output_dir / f"{record_id}.json").resolve()
    try:
        out.relative_to(output_root)
    except ValueError as exc:
        raise SystemExit(
            f"record path escapes output-dir: {out} not under {output_root}"
        ) from exc
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--input",
        type=Path,
        required=True,
        help="JSON file with one or more baseline records (object or list)",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_DIR,
        help="Directory to write validated records (default runs/manual_baseline)",
    )
    args = parser.parse_args(argv)

    payload = json.loads(args.input.read_text(encoding="utf-8"))
    records_raw = payload if isinstance(payload, list) else [payload]

    # Validate the whole batch and resolve paths before writing anything.
    validated: list[tuple[Path, object]] = []
    seen_record_ids: set[str] = set()
    for raw in records_raw:
        try:
            record = validate_manual_baseline_record(raw)
        except ManualBaselineContractError as exc:
            raise SystemExit(f"invalid record: {exc}") from exc
        if record.record_id in seen_record_ids:
            raise SystemExit(
                f"duplicate record_id in batch: {record.record_id!r}"
            )
        seen_record_ids.add(record.record_id)
        out = _safe_output_path(args.output_dir, record.record_id)
        if out.exists():
            raise SystemExit(
                f"refusing to overwrite existing baseline record: {out}"
            )
        validated.append((out, record))

    args.output_dir.mkdir(parents=True, exist_ok=True)
    written = []
    for out, record in validated:
        out.write_text(
            json.dumps(record.raw, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        written.append(str(out))

    print(f"wrote {len(written)} record(s)")
    for path in written:
        print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
