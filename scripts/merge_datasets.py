#!/usr/bin/env python3
"""Air-quality-only dataset merge and zero-silent-drop reconciliation entrypoint.

Uses `air_quality_bo.reconcile` with a strict air-quality filename allowlist
(`postgres2_*`, `monica_api_*`, `potosi_api_*`, `gh_pages_air_quality_*`) so
out-of-scope datasets such as `senamhi_*` and `observatorio_san_calixto_*`
never contaminate air-quality processed tables, quarantine, or Kaggle exports.
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from air_quality_bo.reconcile import (  # noqa: E402
    AIR_QUALITY_ALLOWED_PREFIXES,
    build_arg_parser,
    discover_air_quality_files,
    reconcile_datasets,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)

__all__ = [
    "AIR_QUALITY_ALLOWED_PREFIXES",
    "discover_air_quality_files",
    "merge_datasets",
]


def merge_datasets(
    *,
    data_dir: Path | None = None,
    raw_dir: Path | None = None,
    processed_dir: Path | None = None,
    consolidated_dir: Path | None = None,
    reference_dir: Path | None = None,
) -> dict[str, Any]:
    """Run zero-silent-drop air quality reconciliation and emit processed + consolidated outputs."""
    resolved_data = data_dir or (PROJECT_ROOT / "data")
    resolved_raw = raw_dir or (resolved_data / "raw")
    resolved_processed = processed_dir or (resolved_data / "processed")
    resolved_consolidated = consolidated_dir or (resolved_data / "consolidated")
    resolved_reference = reference_dir or (PROJECT_ROOT / "data" / "reference")

    return reconcile_datasets(
        data_dir=resolved_data,
        raw_dir=resolved_raw,
        processed_dir=resolved_processed,
        consolidated_dir=resolved_consolidated,
        reference_dir=resolved_reference,
        project_root=PROJECT_ROOT,
    )


def main(argv: list[str] | None = None) -> None:
    parser = build_arg_parser(PROJECT_ROOT)
    args = parser.parse_args(argv)
    merge_datasets(
        data_dir=args.data_dir,
        raw_dir=args.raw_dir,
        processed_dir=args.processed_dir,
        consolidated_dir=args.consolidated_dir,
        reference_dir=args.reference_dir,
    )


if __name__ == "__main__":
    main()
