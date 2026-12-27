"""Acquire raw historical/live air quality snapshots and INE-DPA reference tables.

Usage:
    uv run python -m air_quality_bo.acquire
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import io
import json
import logging
import math
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pandas as pd
import requests

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger(__name__)

GH_PAGES_REPO = "andres-chirinos/air-quality-lapaz"
GH_PAGES_REF = "gh-pages"
GH_PAGES_PATH = "data/consolidated/air_quality_consolidated.csv"
GH_PAGES_EXPECTED_SHA256 = (
    "c6ae1c60e69fde332e3650061674b014b10531dfa1009b4ea1939ab5340e2914"
)
GH_PAGES_EXPECTED_ROWS = 30284

POTOSI_API_URL = "http://redmonica.potosi.bo/page/simulation/run?zone=all&month="
POTOSI_FUENTE_RAW = "Red MoniCA - Potosí"

DATOS_BO_REPO = "andres-chirinos/datos-bo"
DATOS_BO_REF = "main"
INE_DPA_FILES = {
    "departamentos.csv": "knowledge/bundles/ine-dpa/departamentos.csv",
    "municipios.csv": "knowledge/bundles/ine-dpa/municipios.csv",
}

# Mirrors scripts/potosi_air_quality_extract.py verbatim for raw snapshot fidelity.
POTOSI_ZONE_MAPPING: dict[int, dict[str, str]] = {
    1: {
        "lugar_nombre": "POTOSI - PLAZA AMARRILLA",
        "latitude": "-19.570804191581686",
        "longitude": "-65.76772320164257",
    },
    2: {
        "lugar_nombre": "POTOSI - NUEVA TERMINAL",
        "latitude": "-19.55803872082381",
        "longitude": "-65.76170899579182",
    },
    3: {
        "lugar_nombre": "POTOSI - UNIVERSIDAD AUTONOMA TOMAS FRIAS",
        "latitude": "-19.58502446927686",
        "longitude": "-65.75739556469925",
    },
    4: {
        "lugar_nombre": "POTOSI - NORMAL EDUARDO AVAROA",
        "latitude": "-19.571800624731402",
        "longitude": "-65.75225395806997",
    },
    5: {
        "lugar_nombre": "POTOSI - ESCUELA MUNICIPAL DE PLATERIA",
        "latitude": "-19.58661649949563",
        "longitude": "-65.76904873340257",
    },
    6: {
        "lugar_nombre": "POTOSI - PARQUE RECREACIONAL Y CULTURAL POTOSI",
        "latitude": "-19.569618586275315",
        "longitude": "-65.77073723432272",
    },
    7: {
        "lugar_nombre": "POTOSI - MERCADO UYUNI",
        "latitude": "-19.57824096110273",
        "longitude": "-65.75314240764938",
    },
    8: {
        "lugar_nombre": "POTOSI - EX TRANSITO",
        "latitude": "-19.582366030372796",
        "longitude": "-65.75715241133447",
    },
    9: {
        "lugar_nombre": "POTOSI - AVENIDA UNIVERSITARIA",
        "latitude": "-19.579635954635204",
        "longitude": "-65.76360193634714",
    },
    10: {
        "lugar_nombre": "POTOSI - BLANCO DE CAMPO",
        "latitude": "-19.557865766316215",
        "longitude": "-65.76149333701625",
    },
    11: {
        "lugar_nombre": "POTOSI - PLAZA SAN PEDRO",
        "latitude": "-19.594644106968346",
        "longitude": "-65.75134988490373",
    },
    12: {
        "lugar_nombre": "POTOSI - PLAZA TUMUSLA",
        "latitude": "-19.592645640700677",
        "longitude": "-65.74118824824475",
    },
}


def utc_now_iso() -> str:
    """Return current UTC timestamp formatted as RFC3339."""
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def check_text_hygiene(raw: bytes) -> tuple[bool, bool]:
    """Return (utf8_no_bom, lf_only) for a byte buffer."""
    utf8_no_bom = not raw.startswith(b"\xef\xbb\xbf")
    if utf8_no_bom:
        try:
            raw.decode("utf-8")
        except UnicodeDecodeError:
            utf8_no_bom = False
    lf_only = b"\r" not in raw
    return utf8_no_bom, lf_only


def count_csv_rows(raw: bytes) -> int:
    text = raw.decode("utf-8")
    reader = csv.reader(io.StringIO(text))
    header = next(reader, None)
    if header is None:
        return 0
    return sum(1 for _ in reader)


def _fetch_github_raw(repo: str, path: str, ref: str) -> bytes:
    """Fetch raw file bytes from GitHub via gh CLI (preferred) or HTTPS fallback."""
    if shutil.which("gh"):
        endpoint = f"repos/{repo}/contents/{path}?ref={ref}"
        proc = subprocess.run(
            ["gh", "api", "-H", "Accept: application/vnd.github.raw+json", endpoint],
            capture_output=True,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout:
            return proc.stdout
        logger.warning(
            "gh api failed for %s (%s); falling back to raw.githubusercontent.com",
            endpoint,
            proc.stderr.decode("utf-8", errors="replace").strip(),
        )

    url = f"https://raw.githubusercontent.com/{repo}/{ref}/{path}"
    resp = requests.get(url, timeout=60)
    resp.raise_for_status()
    return resp.content


def _normalize_utf8_lf(raw: bytes) -> bytes:
    """Ensure UTF-8 without BOM and LF-only line endings."""
    if raw.startswith(b"\xef\xbb\xbf"):
        raw = raw[3:]
    text = raw.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")
    return text.encode("utf-8")


def acquire_gh_pages_snapshot(raw_dir: Path) -> dict[str, Any]:
    """Recover verified historical consolidated CSV verbatim from gh-pages."""
    raw_dir.mkdir(parents=True, exist_ok=True)
    target = raw_dir / "gh_pages_air_quality_consolidated.csv"

    logger.info(
        "Fetching historical snapshot from %s@%s:%s",
        GH_PAGES_REPO,
        GH_PAGES_REF,
        GH_PAGES_PATH,
    )
    payload = _fetch_github_raw(GH_PAGES_REPO, GH_PAGES_PATH, GH_PAGES_REF)
    retrieved_at = utc_now_iso()

    actual_sha = sha256_bytes(payload)
    if actual_sha != GH_PAGES_EXPECTED_SHA256:
        raise ValueError(
            f"SHA-256 mismatch for gh-pages snapshot: "
            f"expected {GH_PAGES_EXPECTED_SHA256}, got {actual_sha}"
        )

    utf8_no_bom, lf_only = check_text_hygiene(payload)
    if not utf8_no_bom or not lf_only:
        raise ValueError(
            f"Encoding/line-ending violation on gh-pages snapshot: "
            f"utf8_no_bom={utf8_no_bom}, lf_only={lf_only}"
        )

    row_count = count_csv_rows(payload)
    if row_count != GH_PAGES_EXPECTED_ROWS:
        raise ValueError(
            f"Row count mismatch for gh-pages snapshot: "
            f"expected {GH_PAGES_EXPECTED_ROWS}, got {row_count}"
        )

    target.write_bytes(payload)
    logger.info(
        "Saved %s (%d rows, %d bytes, sha256=%s)",
        target,
        row_count,
        len(payload),
        actual_sha[:12],
    )

    return {
        "id": "gh_pages_air_quality_consolidated",
        "kind": "raw_historical",
        "source_url": f"https://github.com/{GH_PAGES_REPO}/blob/{GH_PAGES_REF}/{GH_PAGES_PATH}",
        "source_ref": f"{GH_PAGES_REPO}@{GH_PAGES_REF}:{GH_PAGES_PATH}",
        "retrieved_at": retrieved_at,
        "path": target.as_posix(),
        "format": "csv",
        "row_count": row_count,
        "byte_size": len(payload),
        "sha256": actual_sha,
        "utf8_no_bom": utf8_no_bom,
        "lf_only": lf_only,
    }


def _parse_strict_finite_float(raw: Any) -> float | None:
    """Parse scalar numeric value strictly, rejecting bool, non-scalars, NaN, and ±Inf."""
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float)):
        fval = float(raw)
        return fval if math.isfinite(fval) else None
    if isinstance(raw, str):
        s = raw.strip()
        if not s:
            return None
        try:
            fval = float(s)
        except ValueError:
            return None
        return fval if math.isfinite(fval) else None
    return None


def acquire_potosi_live_snapshot(raw_dir: Path) -> list[dict[str, Any]]:
    """Fetch live Red MONICA Potosí snapshot preserving ALL raw rows (incl. outliers)."""
    raw_dir.mkdir(parents=True, exist_ok=True)
    logger.info("Fetching live Red MONICA Potosí snapshot from %s", POTOSI_API_URL)

    headers = {
        "Accept": "application/json, text/plain, */*",
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) air-quality-bo/0.1",
    }
    response = requests.get(POTOSI_API_URL, headers=headers, timeout=45)
    response.raise_for_status()
    payload = response.json()
    retrieved_at = utc_now_iso()

    if not isinstance(payload, list) or not payload:
        raise ValueError("Red MONICA Potosí API returned empty or non-list JSON payload.")

    records: list[dict[str, Any]] = []
    for idx, item in enumerate(payload):
        if not isinstance(item, dict):
            raise ValueError(
                f"Red MONICA Potosí API returned non-object element at index {idx}: {type(item).__name__}"
            )

        raw_date = item.get("date")
        iso_ts: str | None = None
        if isinstance(raw_date, str):
            clean_date = raw_date.replace("\r\n", " ").replace("\r", " ").replace("\n", " ").strip()
            ts = pd.to_datetime(clean_date, errors="coerce") if clean_date else pd.NaT
            if pd.notna(ts):
                if ts.tzinfo is None:
                    ts = ts.tz_localize("UTC")
                else:
                    ts = ts.tz_convert("UTC")
                iso_ts = ts.isoformat()
            else:
                iso_ts = clean_date or None

        raw_zone = item.get("zone_id")
        if isinstance(raw_zone, bool):
            zone_id: int | None = None
        else:
            try:
                zone_id = int(raw_zone) if raw_zone is not None else None
            except (ValueError, TypeError):
                zone_id = None

        zone_info = POTOSI_ZONE_MAPPING.get(
            zone_id if zone_id is not None else -1,
            {
                "lugar_nombre": f"POTOSÍ - ZONA {zone_id}",
                "latitude": None,
                "longitude": None,
            },
        )
        ica_val = _parse_strict_finite_float(item.get("ica50"))

        records.append(
            {
                "valor_ica": ica_val,
                "fecha_hora_registro": iso_ts,
                "fecha_hora_calculo": iso_ts,
                "latitude": (
                    float(zone_info["latitude"])
                    if zone_info["latitude"] is not None
                    else None
                ),
                "longitude": (
                    float(zone_info["longitude"])
                    if zone_info["longitude"] is not None
                    else None
                ),
                "lugar_nombre": zone_info["lugar_nombre"],
                "fuente": POTOSI_FUENTE_RAW,
            }
        )

    df = pd.DataFrame(
        records,
        columns=[
            "valor_ica",
            "fecha_hora_registro",
            "fecha_hora_calculo",
            "latitude",
            "longitude",
            "lugar_nombre",
            "fuente",
        ],
    )
    df["valor_ica"] = pd.to_numeric(df["valor_ica"], errors="coerce")
    df["latitude"] = pd.to_numeric(df["latitude"], errors="coerce")
    df["longitude"] = pd.to_numeric(df["longitude"], errors="coerce")

    csv_path = raw_dir / "potosi_api_historical.csv"
    parquet_path = raw_dir / "potosi_api_historical.parquet"

    df.to_csv(csv_path, index=False, encoding="utf-8", lineterminator="\n")
    df.to_parquet(parquet_path, index=False)

    csv_bytes = csv_path.read_bytes()
    utf8_no_bom, lf_only = check_text_hygiene(csv_bytes)
    if not utf8_no_bom or not lf_only:
        raise ValueError("Generated Potosí CSV failed UTF-8 no-BOM / LF hygiene check.")

    parquet_bytes = parquet_path.read_bytes()
    row_count = len(df)
    logger.info(
        "Saved Potosí snapshot (%d rows) to %s and %s",
        row_count,
        csv_path,
        parquet_path,
    )

    return [
        {
            "id": "potosi_api_historical_csv",
            "kind": "raw_live",
            "source_url": POTOSI_API_URL,
            "source_ref": "redmonica.potosi.bo/page/simulation/run?zone=all&month=",
            "retrieved_at": retrieved_at,
            "path": csv_path.as_posix(),
            "format": "csv",
            "row_count": row_count,
            "byte_size": len(csv_bytes),
            "sha256": sha256_bytes(csv_bytes),
            "utf8_no_bom": utf8_no_bom,
            "lf_only": lf_only,
        },
        {
            "id": "potosi_api_historical_parquet",
            "kind": "raw_live",
            "source_url": POTOSI_API_URL,
            "source_ref": "redmonica.potosi.bo/page/simulation/run?zone=all&month=",
            "retrieved_at": retrieved_at,
            "path": parquet_path.as_posix(),
            "format": "parquet",
            "row_count": row_count,
            "byte_size": len(parquet_bytes),
            "sha256": sha256_bytes(parquet_bytes),
        },
    ]


def acquire_ine_dpa_reference(reference_dir: Path) -> list[dict[str, Any]]:
    """Fetch INE-DPA departamentos.csv and municipios.csv from datos-bo."""
    ine_dir = reference_dir / "ine_dpa"
    ine_dir.mkdir(parents=True, exist_ok=True)
    entries: list[dict[str, Any]] = []

    for filename, remote_path in INE_DPA_FILES.items():
        logger.info(
            "Fetching INE-DPA reference %s from %s@%s:%s",
            filename,
            DATOS_BO_REPO,
            DATOS_BO_REF,
            remote_path,
        )
        raw_bytes = _fetch_github_raw(DATOS_BO_REPO, remote_path, DATOS_BO_REF)
        clean_bytes = _normalize_utf8_lf(raw_bytes)
        retrieved_at = utc_now_iso()

        target = ine_dir / filename
        target.write_bytes(clean_bytes)

        utf8_no_bom, lf_only = check_text_hygiene(clean_bytes)
        row_count = count_csv_rows(clean_bytes)
        sha = sha256_bytes(clean_bytes)
        logger.info(
            "Saved %s (%d rows, %d bytes, sha256=%s)",
            target,
            row_count,
            len(clean_bytes),
            sha[:12],
        )

        entries.append(
            {
                "id": f"ine_dpa_{target.stem}",
                "kind": "reference_ine_dpa",
                "source_url": f"https://github.com/{DATOS_BO_REPO}/blob/{DATOS_BO_REF}/{remote_path}",
                "source_ref": f"{DATOS_BO_REPO}@{DATOS_BO_REF}:{remote_path}",
                "retrieved_at": retrieved_at,
                "path": target.as_posix(),
                "format": "csv",
                "row_count": row_count,
                "byte_size": len(clean_bytes),
                "sha256": sha,
                "utf8_no_bom": utf8_no_bom,
                "lf_only": lf_only,
            }
        )

    return entries


def _relativize_entries(entries: list[dict[str, Any]], project_root: Path) -> list[dict[str, Any]]:
    rel_entries: list[dict[str, Any]] = []
    for entry in entries:
        copy = dict(entry)
        p = Path(copy["path"])
        try:
            copy["path"] = p.resolve().relative_to(project_root.resolve()).as_posix()
        except ValueError:
            copy["path"] = p.as_posix()
        rel_entries.append(copy)
    return rel_entries


def acquire_all(project_root: Path) -> dict[str, Any]:
    """Acquire all raw & reference snapshots and write data/raw/manifest.json."""
    raw_dir = project_root / "data" / "raw"
    reference_dir = project_root / "data" / "reference"

    entries: list[dict[str, Any]] = []
    entries.append(acquire_gh_pages_snapshot(raw_dir))
    entries.extend(acquire_potosi_live_snapshot(raw_dir))
    entries.extend(acquire_ine_dpa_reference(reference_dir))

    manifest = {
        "schema_version": "1.0",
        "generated_at": utc_now_iso(),
        "snapshots": _relativize_entries(entries, project_root),
    }

    manifest_path = raw_dir / "manifest.json"
    manifest_text = json.dumps(manifest, indent=2, ensure_ascii=False) + "\n"
    manifest_path.write_text(manifest_text, encoding="utf-8", newline="\n")
    logger.info("Wrote acquisition manifest to %s", manifest_path)
    return manifest


def parse_args() -> argparse.Namespace:
    default_root = Path(__file__).resolve().parents[2]
    parser = argparse.ArgumentParser(
        description="Acquire historical gh-pages, live Red MONICA Potosí, and INE-DPA snapshots."
    )
    parser.add_argument(
        "--project-root",
        type=Path,
        default=default_root,
        help=f"Repository root directory (default: {default_root})",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    acquire_all(args.project_root)


if __name__ == "__main__":
    main()
