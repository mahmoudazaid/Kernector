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
    records = payload if isinstance(payload, list) else [payload]

    args.output_dir.mkdir(parents=True, exist_ok=True)
    written = []
    for raw in records:
        try:
            record = validate_manual_baseline_record(raw)
        except ManualBaselineContractError as exc:
            raise SystemExit(f"invalid record: {exc}") from exc
        out = args.output_dir / f"{record.record_id}.json"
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
