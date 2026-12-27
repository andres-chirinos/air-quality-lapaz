"""Shared opaque-box helpers, contract constants, local HTTP server, and Playwright utilities.

CRITICAL IMPORT DISCIPLINE:
- Top-level imports MUST use ONLY Python standard library + pytest.
- Third-party packages (yaml, duckdb, pyarrow, jsonschema, playwright) are lazily
  imported inside helper functions so `pytest --collect-only` and non-browser tiers
  always collect cleanly while runtime tests fail closed with clear diagnostics.
- NEVER import from `src/` or `scripts/`.
"""

from __future__ import annotations

import csv
import dataclasses
import hashlib
import http.server
import io
import json
import math
import os
import re
import socketserver
import subprocess
import threading
import urllib.parse
from pathlib import Path
from typing import Any, Callable

import pytest

# ---------------------------------------------------------------------------
# Repository Paths
# ---------------------------------------------------------------------------

REPO_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = REPO_ROOT / "data"
RAW_DIR = DATA_DIR / "raw"
REF_INE_DPA_DIR = DATA_DIR / "reference" / "ine_dpa"
PROCESSED_DIR = DATA_DIR / "processed"
CONSOLIDATED_DIR = DATA_DIR / "consolidated"
KNOWLEDGE_DIR = REPO_ROOT / "knowledge"
DASHBOARD_DIR = REPO_ROOT / "dashboard"
DASHBOARD_DIST_DIR = DASHBOARD_DIR / "dist"
DASHBOARD_PUBLIC_DATA_DIR = DASHBOARD_DIR / "public" / "data"
SCRIPTS_DIR = REPO_ROOT / "scripts"
WORKFLOWS_DIR = REPO_ROOT / ".github" / "workflows"

# ---------------------------------------------------------------------------
# Shared Contract Constants (PROJECT.md & ORIGINAL_REQUEST.md)
# ---------------------------------------------------------------------------

MOUNT_PREFIX = "/air-quality-lapaz/"

ROUTES: dict[str, str] = {
    "Resumen": "/air-quality-lapaz/",
    "Territorio": "/air-quality-lapaz/territorio/",
    "Estaciones": "/air-quality-lapaz/estaciones/",
    "Datos": "/air-quality-lapaz/datos/",
}

VIEWPORTS: dict[str, dict[str, int]] = {
    "desktop": {"width": 1440, "height": 900},
    "mobile": {"width": 390, "height": 844},
}

# Strictly one Spanish word (letters + Spanish diacritics; no spaces, digits, punctuation)
SINGLE_WORD_ES_RE = re.compile(r"^[A-Za-zÁÉÍÓÚÜÑáéíóúüñ]+$")

# 6-level WCAG-verified matte ICA palette (PROJECT.md §3)
ICA_MATTE_HEX: dict[int, str] = {
    1: "#4f7a65",  # Buena (0-50) - Salvia
    2: "#a68f32",  # Moderada (51-100) - Ocre suave
    3: "#c27d2c",  # Dañina a grupos sensibles (101-150) - Ámbar
    4: "#b84a39",  # Dañina a la salud (151-200) - Terracota
    5: "#7a4e73",  # Muy dañina (201-300) - Ciruela apagado
    6: "#6e2233",  # Peligrosa (301-500) - Burdeos
}

ICA_LEVEL_NAMES: dict[str, str] = {
    "1": "Buena",
    "2": "Moderada",
    "3": "Dañina a grupos sensibles",
    "4": "Dañina a la salud",
    "5": "Muy dañina",
    "6": "Peligrosa",
}

FORBIDDEN_NEON_HEX: set[str] = {"#00e400", "#ffff00", "#ff7e00", "#ff0000"}

# Forbidden technical jargon in document.body.innerText (CSV & Parquet explicitly allowed)
FORBIDDEN_JARGON_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "ODKN/standards jargon",
        re.compile(
            r"\b(?:ODKN|OKF|ODCS|XKOS|DuckDB|SQL|RFC[- ]?4180|SHA-?256|SHA256|JSON-LD|Frictionless|OpenAPI)\b",
            re.I,
        ),
    ),
    (
        "Plane/Tier/TLP/DID",
        re.compile(
            r"\b(?:Plane\s*[012]|Tier\s*[12](?:/[12])?|TLP:(?:CLEAR|GREEN|AMBER|RED)|st/v1|did:web)\b",
            re.I,
        ),
    ),
    (
        "ODKN metadata nouns",
        re.compile(
            r"\b(?:Drift|Crosswalk|cuarentena|quarantine|ine-dpa|datapackage(?:\.json|\.yaml)?|tableschema|llms\.txt)\b",
            re.I,
        ),
    ),
    (
        "ISO/ratio jargon",
        re.compile(r"\b(?:BO-[BCHLNOPST]|1:0)\b", re.I),
    ),
    (
        "Raw air-quality field codes",
        re.compile(
            r"\b(?:ica50|zone_id|id_parametro|all_varchar|fue_reparado|calidad_bandera|"
            r"fuente_cruda|lugar_nombre|valor_ica|fecha_hora_registro|fecha_hora_calculo|"
            r"codigo_ine|esquema_taxonomico)\b",
            re.I,
        ),
    ),
    (
        "Raw MMAyA source typo",
        re.compile(r"Informaci[oó]n\s+Ambienta\s+y", re.I),
    ),
    (
        "Raw snake_case identifier",
        re.compile(r"\b[a-z][a-z0-9]*_[a-z0-9_]+\b"),
    ),
]

FORBIDDEN_VISIBLE_TABLE_HEADERS_RE = re.compile(
    r"(?:registro_id|codigo_ine|calidad_bandera|es_valido|fuente_cruda|fuente_codigo|"
    r"lugar_nombre_crudo|estacion_id|tiene_hora|frecuencia_medicion|zone_id|ica50|"
    r"sha256|cuarentena|fue_reparado)",
    re.I,
)

BOLIVIA_DEPARTMENTS: dict[str, str] = {
    "01": "Chuquisaca",
    "02": "La Paz",
    "03": "Cochabamba",
    "04": "Oruro",
    "05": "Potosí",
    "06": "Tarija",
    "07": "Santa Cruz",
    "08": "Beni",
    "09": "Pando",
}

CANONICAL_CITIES: dict[str, str] = {
    "010101": "Sucre",
    "020101": "La Paz",
    "020105": "El Alto",
    "030101": "Cochabamba",
    "030901": "Quillacollo",
    "031001": "Sacaba",
    "040101": "Oruro",
    "050101": "Potosí",
    "060101": "Tarija",
    "070101": "Santa Cruz de la Sierra",
    "080101": "Trinidad",
    "090101": "Cobija",
}

REQUIRED_PROCESSED_COLS: list[str] = [
    "registro_id",
    "fecha_hora_registro",
    "fecha",
    "anio",
    "mes",
    "hora",
    "tiene_hora",
    "frecuencia_medicion",
    "estacion_id",
    "estacion_nombre",
    "lugar_nombre_crudo",
    "codigo_ine_depto",
    "departamento",
    "codigo_ine_muni",
    "ciudad",
    "latitude",
    "longitude",
    "valor_ica",
    "nivel_ica_codigo",
    "nivel_ica",
    "fuente_codigo",
    "fuente",
    "fuente_cruda",
    "observaciones",
    "calidad_bandera",
    "es_valido",
]

REQUIRED_QUARANTINE_COLS: list[str] = [
    "cuarentena_id",
    "fecha_hora_registro_crudo",
    "lugar_nombre_crudo",
    "estacion_id",
    "estacion_nombre",
    "codigo_ine_depto",
    "departamento",
    "codigo_ine_muni",
    "ciudad",
    "latitude",
    "longitude",
    "valor_ica_crudo",
    "fuente_codigo",
    "fuente",
    "fuente_cruda",
    "observaciones",
    "motivo_cuarentena",
    "regla_ref",
]

REQUIRED_STATION_COLS: list[str] = [
    "estacion_id",
    "estacion_nombre",
    "lugar_nombre_crudo",
    "codigo_ine_depto",
    "departamento",
    "codigo_ine_muni",
    "ciudad",
    "latitude",
    "longitude",
    "fuente_codigo",
    "fuente",
    "frecuencia_medicion",
    "tiene_hora",
    "fecha_inicio",
    "fecha_fin",
    "registros_totales",
    "registros_validos",
    "registros_insuficientes",
    "registros_cuarentena",
    "ica_promedio_valido",
    "ica_maximo_valido",
]

REQUIRED_CONSOLIDATED_COLS: list[str] = [
    "fecha_hora_registro",
    "lugar_nombre",
    "latitude",
    "longitude",
    "valor_ica",
    "observaciones",
    "fuente",
]

ALLOWED_QUARANTINE_MOTIVOS: set[str] = {
    "valor_ica_no_positivo",
    "valor_ica_mayor_500",
    "valor_ica_no_numerico",
    "fecha_invalida_o_nula",
}

ALLOWED_FUENTE_CODIGOS: set[str] = {
    "gamlp_lapaz",
    "monica_siarh_mmaya",
    "monica_potosi",
}

RAW_MMAYA_TYPO_FUENTE = (
    "Sistema de Información Ambienta y de Recursos Hídricos - "
    "Ministerio de Medio Ambiente y Agua "
)
INSUFFICIENT_DATA_OBS = "NO EXISTE LA CANTIDAD SUFICIENTE DE REGISTROS VALIDOS"

GH_PAGES_HISTORICAL_SHA256 = (
    "c6ae1c60e69fde332e3650061674b014b10531dfa1009b4ea1939ab5340e2914"
)
GH_PAGES_HISTORICAL_ROWS = 30284
PINNED_ODKN_REV = "a63cb2eff6d21aaf8b63097cb68f103c9e1c7167"
PINNED_ODKN_SUBDIR = "usecases/odkn/python"

BASELINE_FLOORS: dict[str, int] = {
    "raw_total": 32835,
    "processed_total": 32826,
    "valid_total": 32029,
    "flagged_insufficient_total": 797,
    "quarantined_total": 9,
    "stations": 16,
    "potosi_raw_rows": 2551,
}

OUT_OF_SCOPE_TOKENS: tuple[str, ...] = (
    "senamhi",
    "san calixto",
    "san_calixto",
    "sismos",
    "sequias",
    "hidro_stations",
    "mydewetra",
    "osc.org.bo",
)

BOLIVIA_WGS84_BBOX = {
    "lat_min": -22.95,
    "lat_max": -9.60,
    "lon_min": -69.70,
    "lon_max": -57.40,
}

RFC3339_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$"
)
ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

MIME_TYPES: dict[str, str] = {
    ".html": "text/html; charset=utf-8",
    ".htm": "text/html; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".mjs": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".geojson": "application/json; charset=utf-8",
    ".topojson": "application/json; charset=utf-8",
    ".csv": "text/csv; charset=utf-8",
    ".parquet": "application/vnd.apache.parquet",
    ".svg": "image/svg+xml",
    ".woff2": "font/woff2",
    ".woff": "font/woff",
    ".md": "text/markdown; charset=utf-8",
    ".yaml": "text/yaml; charset=utf-8",
    ".yml": "text/yaml; charset=utf-8",
    ".png": "image/png",
    ".webp": "image/webp",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".ico": "image/x-icon",
    ".txt": "text/plain; charset=utf-8",
    ".nojekyll": "application/octet-stream",
}

_CHDIR_LOCK = threading.Lock()


# ---------------------------------------------------------------------------
# Lazy Third-Party Importers (Fail-Closed)
# ---------------------------------------------------------------------------


def require_yaml():
    try:
        import yaml  # type: ignore[import-untyped]
    except ImportError as exc:
        pytest.fail(
            f"PyYAML (`yaml`) is required to execute this E2E test but is not installed "
            f"in the active Python environment: {exc}. Run via `uv run pytest tests/e2e/`."
        )
    return yaml


def require_duckdb():
    try:
        import duckdb  # type: ignore[import-untyped]
    except ImportError as exc:
        pytest.fail(
            f"`duckdb` is required to execute this E2E test but is not installed "
            f"in the active Python environment: {exc}. Run via `uv run pytest tests/e2e/`."
        )
    return duckdb


def require_pyarrow():
    try:
        import pyarrow as pa  # type: ignore[import-untyped]
        import pyarrow.parquet as pq  # type: ignore[import-untyped]
    except ImportError as exc:
        pytest.fail(
            f"`pyarrow` is required to execute this E2E test but is not installed "
            f"in the active Python environment: {exc}. Run via `uv run pytest tests/e2e/`."
        )
    return pa, pq


def require_jsonschema():
    try:
        import jsonschema  # type: ignore[import-untyped]
    except ImportError as exc:
        pytest.fail(
            f"`jsonschema` is required to execute this E2E test but is not installed "
            f"in the active Python environment: {exc}. Run via `uv run pytest tests/e2e/`."
        )
    return jsonschema


def require_playwright_sync_api():
    try:
        from playwright.sync_api import sync_playwright  # type: ignore[import-untyped]
    except ImportError as exc:
        pytest.fail(
            f"`playwright` is required to execute browser E2E tests but is not installed "
            f"in the active Python environment: {exc}. Run via "
            f"`uv run --with playwright==1.65.2 pytest tests/e2e/`."
        )
    return sync_playwright


# ---------------------------------------------------------------------------
# Encoding, Hashing, CSV, Parquet & Strict YAML Frontmatter Helpers
# ---------------------------------------------------------------------------


def check_utf8_no_bom_lf(path: Path) -> str:
    """Assert file is UTF-8 without BOM and uses strictly LF line endings; return text."""
    assert path.is_file(), f"Expected file does not exist: {path}"
    raw = path.read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf"), (
        f"File contains forbidden UTF-8 BOM (\\xef\\xbb\\xbf): {path}"
    )
    assert b"\r" not in raw, (
        f"File contains forbidden CR/CRLF (\\r) byte(s): {path}"
    )
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise AssertionError(f"File is not valid UTF-8 ({path}): {exc}") from exc


def sha256_file(path: Path) -> str:
    """Return lowercase 64-hex SHA-256 digest of file contents."""
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def snapshot_tree_hashes(root: Path) -> dict[str, str]:
    """Return sorted {relative_posix_path: sha256} for all regular files under root."""
    if not root.exists():
        return {}
    result: dict[str, str] = {}
    for p in sorted(root.rglob("*")):
        if p.is_file() and not p.is_symlink():
            result[p.relative_to(root).as_posix()] = sha256_file(p)
    return result


def _build_strict_yaml_loader():
    yaml = require_yaml()

    class _NoTimestampStrictLoader(yaml.SafeLoader):
        """YAML SafeLoader preserving ISO timestamp strings and rejecting duplicate keys."""

    # Deep copy implicit resolvers so we never mutate global yaml.SafeLoader
    _NoTimestampStrictLoader.yaml_implicit_resolvers = {
        key: [
            (tag, regexp)
            for tag, regexp in resolvers
            if tag != "tag:yaml.org,2002:timestamp"
        ]
        for key, resolvers in yaml.SafeLoader.yaml_implicit_resolvers.items()
    }

    def _construct_mapping_no_dupes(loader, node, deep=False):
        mapping: dict[Any, Any] = {}
        for key_node, value_node in node.value:
            key = loader.construct_object(key_node, deep=deep)
            if key in mapping:
                raise ValueError(
                    f"Duplicate YAML mapping key detected: {key!r} "
                    f"at line {key_node.start_mark.line + 1}"
                )
            mapping[key] = loader.construct_object(value_node, deep=deep)
        return mapping

    _NoTimestampStrictLoader.add_constructor(
        yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG,
        _construct_mapping_no_dupes,
    )
    return yaml, _NoTimestampStrictLoader


def parse_yaml_strict(text: str, source_label: str = "<string>") -> Any:
    """Parse YAML preserving timestamp strings and failing on duplicate keys."""
    yaml, loader_cls = _build_strict_yaml_loader()
    try:
        return yaml.load(text, Loader=loader_cls)
    except Exception as exc:
        raise AssertionError(f"Strict YAML parse failed for {source_label}: {exc}") from exc


def parse_markdown_frontmatter(
    path: Path,
) -> tuple[dict[str, Any] | None, str, dict[str, Any]]:
    """Parse line-delimited YAML frontmatter from a UTF-8 no-BOM LF Markdown file.

    Returns (frontmatter_dict_or_None, body_markdown, metadata).
    Never uses greedy regex across horizontal rules in body text.
    """
    text = check_utf8_no_bom_lf(path)
    if not text.startswith("---\n"):
        return None, text, {"has_frontmatter": False}

    lines = text.split("\n")
    closing_idx: int | None = None
    for idx in range(1, len(lines)):
        if lines[idx] == "---":
            closing_idx = idx
            break
    if closing_idx is None:
        raise AssertionError(
            f"Markdown file starts with '---' but has no closing '---' delimiter line: {path}"
        )

    fm_text = "\n".join(lines[1:closing_idx])
    body = "\n".join(lines[closing_idx + 1 :])
    parsed = parse_yaml_strict(fm_text, source_label=str(path))
    if parsed is None:
        parsed = {}
    assert isinstance(parsed, dict), (
        f"YAML frontmatter in {path} must be a mapping, got {type(parsed).__name__}"
    )
    return parsed, body, {"has_frontmatter": True, "closing_line": closing_idx + 1}


def read_csv_rows(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    """Read UTF-8 no-BOM LF CSV (RFC-4180 multiline-safe) preserving all values as exact strings."""
    text = check_utf8_no_bom_lf(path)
    reader = csv.DictReader(io.StringIO(text, newline=""))
    assert reader.fieldnames is not None, f"CSV has no header row: {path}"
    headers = list(reader.fieldnames)
    rows = list(reader)
    return headers, rows


def classify_ica(valor: float) -> tuple[str, str]:
    """Return canonical (nivel_ica_codigo, nivel_ica) for valor_ica in (0, 500]."""
    assert math.isfinite(valor) and 0.0 < valor <= 500.0, (
        f"valor_ica out of valid range (0, 500]: {valor!r}"
    )
    if valor <= 50.0:
        return "1", ICA_LEVEL_NAMES["1"]
    if valor <= 100.0:
        return "2", ICA_LEVEL_NAMES["2"]
    if valor <= 150.0:
        return "3", ICA_LEVEL_NAMES["3"]
    if valor <= 200.0:
        return "4", ICA_LEVEL_NAMES["4"]
    if valor <= 300.0:
        return "5", ICA_LEVEL_NAMES["5"]
    return "6", ICA_LEVEL_NAMES["6"]


def _parse_csv_bool(raw: str) -> bool | None:
    low = raw.strip().lower()
    if low == "":
        return None
    if low in {"true", "1"}:
        return True
    if low in {"false", "0"}:
        return False
    raise AssertionError(f"Invalid boolean CSV cell: {raw!r}")


def assert_csv_parquet_parity(
    csv_path: Path,
    parquet_path: Path,
    *,
    string_cols: set[str] | None = None,
    bool_cols: set[str] | None = None,
    float_cols: set[str] | None = None,
    int_cols: set[str] | None = None,
) -> int:
    """Assert strict schema, dtype, row-count, and cell parity between CSV and Parquet."""
    pa, pq = require_pyarrow()
    string_cols = string_cols or set()
    bool_cols = bool_cols or set()
    float_cols = float_cols or set()
    int_cols = int_cols or set()

    text = check_utf8_no_bom_lf(csv_path)
    assert parquet_path.is_file(), f"Missing Parquet mirror: {parquet_path}"

    rows_raw = list(csv.reader(io.StringIO(text, newline="")))
    assert len(rows_raw) >= 1, f"Empty CSV file (missing header): {csv_path}"
    csv_headers = rows_raw[0]
    csv_data = rows_raw[1:]

    table = pq.read_table(parquet_path)
    pq_headers = list(table.column_names)
    assert pq_headers == csv_headers, (
        f"Column mismatch between {csv_path.name} and {parquet_path.name}: "
        f"CSV={csv_headers} vs Parquet={pq_headers}"
    )
    assert table.num_rows == len(csv_data), (
        f"Row count mismatch for {csv_path.name}: CSV={len(csv_data)} vs Parquet={table.num_rows}"
    )

    is_string_view = getattr(pa.types, "is_string_view", lambda _dtype: False)
    for col in string_cols:
        if col in pq_headers:
            dtype = table.schema.field(col).type
            assert (
                pa.types.is_string(dtype)
                or pa.types.is_large_string(dtype)
                or is_string_view(dtype)
            ), (
                f"Parquet column {col!r} in {parquet_path.name} must be string/large_string/string_view "
                f"(to preserve leading zeros), got {dtype}"
            )

    for col_idx, col_name in enumerate(csv_headers):
        pq_vals = table.column(col_name).to_pylist()
        field_type = table.schema.field(col_name).type
        is_bool = col_name in bool_cols or pa.types.is_boolean(field_type)
        is_float = col_name in float_cols or pa.types.is_floating(field_type)
        is_int = col_name in int_cols or pa.types.is_integer(field_type)

        for row_idx, csv_row in enumerate(csv_data):
            assert len(csv_row) == len(csv_headers), (
                f"Malformed CSV row {row_idx + 2} in {csv_path.name}: "
                f"expected {len(csv_headers)} cols, got {len(csv_row)}"
            )
            c_val = csv_row[col_idx]
            p_val = pq_vals[row_idx]

            if is_bool:
                c_bool = _parse_csv_bool(c_val)
                assert c_bool == p_val, (
                    f"Boolean parity mismatch at {csv_path.name} row {row_idx + 1} "
                    f"col {col_name!r}: CSV={c_val!r} ({c_bool}) vs Parquet={p_val!r}"
                )
            elif is_float:
                if c_val == "":
                    assert p_val is None or (isinstance(p_val, float) and math.isnan(p_val)), (
                        f"Float null mismatch at {csv_path.name} row {row_idx + 1} "
                        f"col {col_name!r}: CSV='' vs Parquet={p_val!r}"
                    )
                else:
                    assert p_val is not None and not (isinstance(p_val, float) and math.isnan(p_val)), (
                        f"Float value mismatch at {csv_path.name} row {row_idx + 1} "
                        f"col {col_name!r}: CSV={c_val!r} vs Parquet={p_val!r}"
                    )
                    assert math.isclose(float(c_val), float(p_val), rel_tol=1e-9, abs_tol=1e-9), (
                        f"Float parity mismatch at {csv_path.name} row {row_idx + 1} "
                        f"col {col_name!r}: CSV={c_val!r} vs Parquet={p_val!r}"
                    )
            elif is_int:
                if c_val == "":
                    assert p_val is None, (
                        f"Int null mismatch at {csv_path.name} row {row_idx + 1} "
                        f"col {col_name!r}: CSV='' vs Parquet={p_val!r}"
                    )
                else:
                    assert p_val is not None, (
                        f"Int value mismatch at {csv_path.name} row {row_idx + 1} "
                        f"col {col_name!r}: CSV={c_val!r} vs Parquet=None"
                    )
                    assert int(c_val) == int(p_val), (
                        f"Int parity mismatch at {csv_path.name} row {row_idx + 1} "
                        f"col {col_name!r}: CSV={c_val!r} vs Parquet={p_val!r}"
                    )
            else:
                # String / timestamp / text comparison
                if c_val == "" and p_val is None:
                    continue
                p_str = "" if p_val is None else str(p_val)
                assert c_val == p_str, (
                    f"String parity mismatch at {csv_path.name} row {row_idx + 1} "
                    f"col {col_name!r}: CSV={c_val!r} vs Parquet={p_val!r}"
                )

    return len(csv_data)


# ---------------------------------------------------------------------------
# Subprocess, uv, ODKN MCP (NDJSON), and DuckDB Helpers
# ---------------------------------------------------------------------------


def run_uv(
    args: list[str],
    *,
    cwd: Path = REPO_ROOT,
    timeout: int = 90,
    extra_env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run `uv run --project <REPO_ROOT> <args>` with deterministic UTF-8 environment."""
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    if extra_env:
        env.update(extra_env)
    return subprocess.run(
        ["uv", "run", "--project", str(REPO_ROOT), *args],
        cwd=str(cwd),
        env=env,
        text=True,
        capture_output=True,
        timeout=timeout,
        check=False,
    )


def run_odkn_mcp_session(
    bundle_path: Path,
    requests: list[dict[str, Any]],
    *,
    timeout: int = 45,
) -> list[dict[str, Any]]:
    """Run an offline NDJSON JSON-RPC 2.0 session against `odkn mcp serve`.

    IMPORTANT: `odkn mcp serve` uses 1-JSON-object-per-line NDJSON framing (NOT
    `Content-Length` headers) and does NOT implement `notifications/initialized`.
    """
    payload = "".join(json.dumps(req, ensure_ascii=False) + "\n" for req in requests)
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    proc = subprocess.run(
        [
            "uv",
            "run",
            "--project",
            str(REPO_ROOT),
            "odkn",
            "mcp",
            "serve",
            "--bundle",
            str(bundle_path),
            "--min-trust",
            "discovery",
            "--no-default-trust-config",
        ],
        cwd=str(REPO_ROOT),
        env=env,
        input=payload,
        text=True,
        capture_output=True,
        timeout=timeout,
        check=False,
    )
    assert proc.returncode == 0, (
        f"`odkn mcp serve` exited {proc.returncode}.\n"
        f"STDERR:\n{proc.stderr}\nSTDOUT:\n{proc.stdout}"
    )
    lines = [line for line in proc.stdout.splitlines() if line.strip()]
    assert len(lines) == len(requests), (
        f"Expected {len(requests)} NDJSON responses from `odkn mcp serve`, "
        f"got {len(lines)}.\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    )
    responses: list[dict[str, Any]] = []
    for idx, (req, raw_line) in enumerate(zip(requests, lines)):
        try:
            resp = json.loads(raw_line)
        except json.JSONDecodeError as exc:
            raise AssertionError(
                f"Invalid JSON on MCP response line {idx + 1}: {raw_line!r} ({exc})"
            ) from exc
        if "id" in req:
            assert resp.get("id") == req["id"], (
                f"MCP response id mismatch at turn {idx + 1}: "
                f"expected {req['id']!r}, got {resp.get('id')!r}"
            )
        responses.append(resp)
    return responses


def discover_odkn_concepts(
    knowledge_dir: Path = KNOWLEDGE_DIR,
) -> dict[str, tuple[Path, dict[str, Any], str]]:
    """Return {concept_id: (path, frontmatter, body)} for all concept .md files under knowledge/."""
    assert knowledge_dir.is_dir(), f"Missing ODKN bundle directory: {knowledge_dir}"
    concepts: dict[str, tuple[Path, dict[str, Any], str]] = {}
    for md in sorted(knowledge_dir.rglob("*.md")):
        rel = md.relative_to(knowledge_dir)
        # Skip .odkn internal dir, root index.md, log.md, and subdir index.md
        if rel.parts[0].startswith("."):
            continue
        if rel.name in {"index.md", "log.md"}:
            continue
        fm, body, _ = parse_markdown_frontmatter(md)
        assert fm is not None, f"Concept Markdown missing YAML frontmatter: {md}"
        concept_id = rel.with_suffix("").as_posix()
        concepts[concept_id] = (md, fm, body)
    return concepts


def extract_computation_sql(md_path: Path) -> str:
    """Extract the single fenced SQL code block from the `# Computation` / `## Computation` section."""
    _, body, _ = parse_markdown_frontmatter(md_path)
    # Locate Computation heading (level 1 or 2)
    lines = body.splitlines()
    start_idx: int | None = None
    heading_level = 2
    for idx, line in enumerate(lines):
        m = re.match(r"^(#{1,3})\s+Computation\s*$", line.strip(), re.I)
        if m:
            start_idx = idx + 1
            heading_level = len(m.group(1))
            break
    assert start_idx is not None, (
        f"Attested Computation {md_path} missing `# Computation` / `## Computation` section"
    )

    section_lines: list[str] = []
    for line in lines[start_idx:]:
        m_next = re.match(r"^(#{1,6})\s+", line.strip())
        if m_next and len(m_next.group(1)) <= heading_level:
            break
        section_lines.append(line)

    section_text = "\n".join(section_lines)
    blocks = re.findall(
        r"```(?:sql|duckdb)\s*\n(.*?)```",
        section_text,
        flags=re.S | re.I,
    )
    assert len(blocks) == 1, (
        f"Expected exactly 1 fenced SQL/DuckDB block in Computation section of {md_path}, "
        f"found {len(blocks)}"
    )
    sql = blocks[0].strip()
    assert sql, f"Empty SQL block in Computation section of {md_path}"
    return sql


def execute_computation_sql(
    sql: str,
    *,
    knowledge_dir: Path = KNOWLEDGE_DIR,
) -> tuple[list[str], list[tuple[Any, ...]]]:
    """Execute a DuckDB computation SQL statement cleanly in an in-memory DuckDB connection."""
    duckdb = require_duckdb()
    # Resolve working directory according to path convention in SQL
    uses_knowledge_prefix = bool(re.search(r"['\"]knowledge/", sql))
    exec_cwd = knowledge_dir.parent if uses_knowledge_prefix else knowledge_dir

    with _CHDIR_LOCK:
        prev_cwd = Path.cwd()
        try:
            os.chdir(exec_cwd)
            con = duckdb.connect(":memory:")
            try:
                cur = con.execute(sql)
                cols = [desc[0] for desc in (cur.description or [])]
                rows = cur.fetchall()
            finally:
                con.close()
        finally:
            os.chdir(prev_cwd)
    return cols, rows


# ---------------------------------------------------------------------------
# Ephemeral Subpath-Mounted HTTP Server (/air-quality-lapaz/)
# ---------------------------------------------------------------------------


@dataclasses.dataclass
class MountedSiteServer:
    host: str
    port: int
    prefix: str
    root_dir: Path
    server: socketserver.TCPServer
    thread: threading.Thread
    request_log: list[tuple[str, int]]

    @property
    def origin(self) -> str:
        return f"http://{self.host}:{self.port}"

    @property
    def base_url(self) -> str:
        return f"http://{self.host}:{self.port}{self.prefix}"

    def url_for(self, route_suffix: str = "") -> str:
        return f"{self.base_url}{route_suffix.lstrip('/')}"

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5.0)


def _guess_mime(path: Path) -> str:
    if path.name == ".nojekyll":
        return MIME_TYPES[".nojekyll"]
    return MIME_TYPES.get(path.suffix.lower(), "application/octet-stream")


def start_subpath_server(
    root_dir: Path,
    prefix: str = MOUNT_PREFIX,
) -> MountedSiteServer:
    """Start a threaded HTTP server on 127.0.0.1:0 strictly mounted at `prefix`."""
    resolved_root = root_dir.resolve()
    assert resolved_root.is_dir(), f"Cannot serve non-existent directory: {resolved_root}"
    norm_prefix = "/" + prefix.strip("/") + "/"
    request_log: list[tuple[str, int]] = []

    class _SubpathStaticHandler(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def _resolve(self) -> tuple[int, Path | str | None]:
            parsed = urllib.parse.urlsplit(self.path)
            url_path = urllib.parse.unquote(parsed.path)
            query_suffix = f"?{parsed.query}" if parsed.query else ""
            if url_path == norm_prefix.rstrip("/"):
                return 301, norm_prefix + query_suffix
            if not url_path.startswith(norm_prefix):
                return 404, None
            rel = url_path[len(norm_prefix) :]
            if rel.startswith("/") or ".." in Path(rel).parts:
                return 403, None
            candidate = (resolved_root / rel).resolve()
            if not candidate.is_relative_to(resolved_root):
                return 403, None
            if candidate.is_dir():
                if rel != "" and not url_path.endswith("/"):
                    return 301, url_path + "/" + query_suffix
                index_file = candidate / "index.html"
                if index_file.is_file():
                    return 200, index_file
                return 404, None
            if candidate.is_file():
                return 200, candidate
            return 404, None

        def _serve(self, send_body: bool) -> None:
            status, target = self._resolve()
            request_log.append((self.path, status))
            if status == 301 and isinstance(target, str):
                self.send_response(301)
                self.send_header("Location", target)
                self.send_header("Content-Length", "0")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                return
            if status != 200 or not isinstance(target, Path):
                body = f"{status} Not Found\n".encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                if send_body:
                    self.wfile.write(body)
                return

            data = target.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", _guess_mime(target))
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            if send_body:
                self.wfile.write(data)

        def do_GET(self) -> None:  # noqa: N802
            self._serve(send_body=True)

        def do_HEAD(self) -> None:  # noqa: N802
            self._serve(send_body=False)

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            # Silence stderr spam; requests are recorded in request_log
            return

    class _ReusableThreadingHTTPServer(http.server.ThreadingHTTPServer):
        allow_reuse_address = True
        daemon_threads = True

    httpd = _ReusableThreadingHTTPServer(("127.0.0.1", 0), _SubpathStaticHandler)
    port = httpd.server_address[1]
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    return MountedSiteServer(
        host="127.0.0.1",
        port=port,
        prefix=norm_prefix,
        root_dir=resolved_root,
        server=httpd,
        thread=thread,
        request_log=request_log,
    )


# ---------------------------------------------------------------------------
# Playwright Launch, Network Telemetry & Semantic DOM Helpers
# ---------------------------------------------------------------------------


def resolve_chromium_launch_candidates() -> list[dict[str, Any]]:
    """Return ordered list of Chromium/Chrome launch kwargs candidates (offline-first)."""
    base_args = ["--no-sandbox", "--disable-dev-shm-usage"]
    candidates: list[dict[str, Any]] = []

    env_chrome = os.environ.get("CHROME_EXECUTABLE")
    if env_chrome and Path(env_chrome).is_file():
        candidates.append(
            {"headless": True, "executable_path": env_chrome, "args": base_args}
        )

    # Default Playwright browser (uses PLAYWRIGHT_BROWSERS_PATH=/opt/ms-playwright)
    candidates.append({"headless": True, "args": base_args})

    # Explicit preinstalled ms-playwright chromium-1255 binary
    ms_chrome = Path("/opt/ms-playwright/chromium-1255/chrome-linux64/chrome")
    if ms_chrome.is_file():
        candidates.append(
            {"headless": True, "executable_path": str(ms_chrome), "args": base_args}
        )

    # System Google Chrome fallback
    sys_chrome = Path("/usr/bin/google-chrome")
    if sys_chrome.is_file():
        candidates.append(
            {"headless": True, "executable_path": str(sys_chrome), "args": base_args}
        )

    return candidates


def is_allowed_local_url(url: str, allowed_ports: set[int]) -> bool:
    """Return True iff URL is local-only (active ephemeral server port or data/blob/about)."""
    if url.startswith(("data:", "blob:", "about:")):
        return True
    parsed = urllib.parse.urlsplit(url)
    return (
        parsed.scheme == "http"
        and parsed.hostname in {"127.0.0.1", "localhost"}
        and (parsed.port in allowed_ports)
    )


@dataclasses.dataclass
class PageTelemetry:
    requests: list[dict[str, str]] = dataclasses.field(default_factory=list)
    external_requests: list[dict[str, str]] = dataclasses.field(default_factory=list)
    failed_responses: list[dict[str, Any]] = dataclasses.field(default_factory=list)
    request_failures: list[dict[str, str]] = dataclasses.field(default_factory=list)
    console_errors: list[str] = dataclasses.field(default_factory=list)
    page_errors: list[str] = dataclasses.field(default_factory=list)
    allowed_ports: set[int] | None = None

    def assert_clean(self, allow_failed_urls: set[str] | None = None) -> None:
        allow_failed_urls = allow_failed_urls or set()
        unexpected_failed = [
            item
            for item in self.failed_responses
            if item["url"] not in allow_failed_urls
        ]
        external_urls = {r.get("url", "") for r in self.external_requests}
        unexpected_req_failures = [
            item
            for item in self.request_failures
            if item.get("url", "") not in allow_failed_urls
            and item.get("url", "") not in external_urls
            and (
                self.allowed_ports is None
                or is_allowed_local_url(item.get("url", ""), self.allowed_ports)
            )
        ]
        problems: list[str] = []
        if self.external_requests:
            problems.append(
                f"External network requests ({len(self.external_requests)}): "
                + ", ".join(r["url"] for r in self.external_requests[:5])
            )
        if self.console_errors:
            problems.append(
                f"Console errors ({len(self.console_errors)}): "
                + " | ".join(self.console_errors[:5])
            )
        if self.page_errors:
            problems.append(
                f"Uncaught page errors ({len(self.page_errors)}): "
                + " | ".join(self.page_errors[:5])
            )
        if unexpected_failed:
            problems.append(
                f"HTTP >=400 responses ({len(unexpected_failed)}): "
                + ", ".join(f"{r['status']} {r['url']}" for r in unexpected_failed[:5])
            )
        if unexpected_req_failures:
            problems.append(
                f"Local request failures ({len(unexpected_req_failures)}): "
                + ", ".join(
                    f"{r.get('failure', 'failed')} {r.get('url', '')}"
                    for r in unexpected_req_failures[:5]
                )
            )
        assert not problems, "Browser telemetry violations detected:\n- " + "\n- ".join(problems)


def goto_and_wait(
    page: Any,
    url: str,
    *,
    expected_status: int = 200,
    wait_for_svg: bool = False,
) -> Any:
    """Navigate to URL, assert HTTP status, wait for hydration, fonts, <main> and <h1>."""
    response = page.goto(url, wait_until="domcontentloaded", timeout=15000)
    assert response is not None, f"Navigation returned None response for {url}"
    assert response.status == expected_status, (
        f"Expected HTTP {expected_status} for {url}, got {response.status}"
    )
    page.wait_for_load_state("load", timeout=10000)
    try:
        page.wait_for_load_state("networkidle", timeout=5000)
    except Exception:
        # Bounded wait; page may keep benign idle observers
        pass
    page.evaluate("() => document.fonts ? document.fonts.ready.then(() => true) : true")
    page.locator("main").first.wait_for(state="visible", timeout=10000)
    page.locator("h1").first.wait_for(state="visible", timeout=10000)
    if wait_for_svg:
        page.locator("main svg").first.wait_for(state="visible", timeout=10000)
    return response


def collect_single_word_violations(page: Any) -> list[dict[str, str]]:
    """Return any visible `header nav a, h1, h2, h3, [role='tab']` failing SINGLE_WORD_ES_RE."""
    items: list[dict[str, str]] = page.evaluate(
        """() => {
            const els = document.querySelectorAll('header nav a, h1, h2, h3, [role="tab"]');
            const out = [];
            for (const el of els) {
                const style = window.getComputedStyle(el);
                if (style.display === 'none' || style.visibility === 'hidden' || style.opacity === '0') continue;
                const rect = el.getBoundingClientRect();
                if (rect.width === 0 && rect.height === 0) continue;
                const text = (el.innerText || el.textContent || '').trim().replace(/\\s+/g, ' ');
                if (!text) continue;
                out.push({ tag: el.tagName.toLowerCase(), role: el.getAttribute('role') || '', text });
            }
            return out;
        }"""
    )
    violations: list[dict[str, str]] = []
    for item in items:
        if not SINGLE_WORD_ES_RE.match(item["text"]):
            violations.append(item)
    return violations


def collect_forbidden_jargon_in_text(text: str) -> list[dict[str, str]]:
    """Run all FORBIDDEN_JARGON_PATTERNS against plain text and return match records."""
    violations: list[dict[str, str]] = []
    for label, pattern in FORBIDDEN_JARGON_PATTERNS:
        for match in pattern.finditer(text):
            start = max(0, match.start() - 25)
            end = min(len(text), match.end() + 25)
            snippet = " ".join(text[start:end].split())
            violations.append(
                {
                    "category": label,
                    "match": match.group(0),
                    "snippet": snippet,
                }
            )
    return violations


def collect_forbidden_jargon_violations(page: Any) -> list[dict[str, str]]:
    """Inspect document.body.innerText for any forbidden technical jargon."""
    body_text: str = page.evaluate("() => document.body ? document.body.innerText : ''")
    return collect_forbidden_jargon_in_text(body_text)


def measure_horizontal_overflow(page: Any) -> dict[str, int]:
    """Measure horizontal overflow on documentElement and body."""
    return page.evaluate(
        """() => {
            const de = document.documentElement;
            const b = document.body;
            const docScrollWidth = de ? de.scrollWidth : 0;
            const docClientWidth = de ? de.clientWidth : 0;
            const bodyScrollWidth = b ? b.scrollWidth : 0;
            return {
                docScrollWidth,
                docClientWidth,
                bodyScrollWidth,
                innerWidth: window.innerWidth,
                overflowPx: Math.max(0, docScrollWidth - docClientWidth),
            };
        }"""
    )


def normalize_es_number(text: str) -> float | None:
    """Parse Spanish or English formatted number text (e.g., '32.029', '32,029', '55,2', '-.123') into float."""
    cleaned = text.strip().replace("\u00a0", " ").replace("\u202f", " ")
    m = re.search(r"-?(?:\d[\d.,\s]*\d|[.,]\d+|\d)", cleaned)
    if not m:
        return None
    token = re.sub(r"\s+", "", m.group(0))
    if token.startswith(("-.", "-,")):
        token = "-0." + token[2:]
    elif token.startswith((".", ",")):
        token = "0." + token[1:]
    elif "." in token and "," in token:
        # Both '.' and ',' present -> whichever appears last is the decimal separator
        if token.rfind(",") > token.rfind("."):
            token = token.replace(".", "").replace(",", ".")
        else:
            token = token.replace(",", "")
    elif "," in token:
        parts = token.split(",")
        head = parts[0].lstrip("-")
        try:
            head_int = int(head) if head else 0
        except ValueError:
            head_int = 0
        if len(parts) == 2 and len(parts[1]) == 3 and 0 < len(head) <= 3 and head_int > 0:
            # Ambiguous thousands separator like '32,029' or '-100,000'
            token = "".join(parts)
        elif len(parts) > 2:
            token = "".join(parts)
        else:
            token = token.replace(",", ".")
    elif "." in token:
        parts = token.split(".")
        head = parts[0].lstrip("-")
        try:
            head_int = int(head) if head else 0
        except ValueError:
            head_int = 0
        if len(parts) == 2 and len(parts[1]) == 3 and 0 < len(head) <= 3 and head_int > 0:
            # Spanish thousands separator like '32.029' or '-100.000'
            token = "".join(parts)
        elif len(parts) > 2:
            token = "".join(parts)
    try:
        return float(token)
    except ValueError:
        return None


def as_list(val: Any) -> list[Any]:
    """Normalize an ODKN v0.4 field that may legally be a single dict or a list."""
    if isinstance(val, dict):
        return [val]
    if isinstance(val, list):
        return list(val)
    return []


def hex_to_rgb_str(hex_color: str) -> str:
    """Convert '#rrggbb' hex color to Chromium CSSOM 'rgb(r, g, b)' string."""
    cleaned = hex_color.strip().lstrip("#")
    assert len(cleaned) == 6, f"Expected 6-digit hex color, got {hex_color!r}"
    return f"rgb({int(cleaned[0:2], 16)}, {int(cleaned[2:4], 16)}, {int(cleaned[4:6], 16)})"


def find_station_select(page: Any, *, required: bool = True) -> Any:
    """Locate the station selector `<select>` under `<main>` (ignoring preceding filter dropdowns)."""
    selects = page.locator("main select")
    count = selects.count()
    candidates: list[tuple[int, list[str], str]] = []
    summary: list[list[str]] = []
    for idx in range(count):
        loc = selects.nth(idx)
        opts: list[str] = loc.evaluate(
            "el => Array.from(el.options).map(o => (o.textContent || '').trim()).filter(Boolean)"
        )
        summary.append(opts[:5])
        joined = " | ".join(opts).lower()
        candidates.append((idx, opts, joined))

    # Pass 1: explicit canonical station keywords (never present in department/city filters)
    for idx, _opts, joined in candidates:
        if any(k in joined for k in ("garaje", "pinos", "uatf", "avaroa")):
            return selects.nth(idx)

    # Pass 2: option count >= 14 (strictly above 10-option department & 13-option city filters)
    for idx, opts, _joined in candidates:
        if len(opts) >= 14:
            return selects.nth(idx)

    # Pass 3: among >= 10-option selects, pick the one with the largest option count
    ge_10 = [(idx, opts) for idx, opts, _joined in candidates if len(opts) >= 10]
    if ge_10:
        best_idx = max(ge_10, key=lambda item: len(item[1]))[0]
        return selects.nth(best_idx)

    # Pass 4: fallback to first select mentioning Potosí
    for idx, _opts, joined in candidates:
        if "potos" in joined:
            return selects.nth(idx)

    if required:
        raise AssertionError(
            f"Could not locate station selector <select> under <main> "
            f"(found {count} <select> elements with sample options={summary})"
        )
    return None


def open_search_dialog(page: Any, *, prefer_shortcut: bool = False) -> Any:
    """Open the native search <dialog> using keyboard shortcut or header trigger button."""
    dialog = page.locator("dialog[open]")
    if prefer_shortcut:
        page.keyboard.press("Control+k")
        try:
            dialog.first.wait_for(state="visible", timeout=1500)
            return dialog.first
        except Exception:
            pass

    trigger_selectors = [
        'header button:has-text("Buscar")',
        'header button[commandfor]',
        'header button[aria-haspopup="dialog"]',
        'header button[aria-label*="Buscar" i]',
    ]
    for sel in trigger_selectors:
        btn = page.locator(sel).first
        if btn.count() > 0 and btn.is_visible():
            btn.click()
            dialog.first.wait_for(state="visible", timeout=5000)
            return dialog.first

    # Fallback shortcut if header button is inside mobile drawer or icon-only
    page.keyboard.press("Control+k")
    dialog.first.wait_for(state="visible", timeout=5000)
    return dialog.first


def open_mobile_menu(page: Any) -> Any:
    """Open the responsive mobile navigation menu/popover on 390x844 viewports."""
    trigger_selectors = [
        "header button[popovertarget]",
        "header button[aria-expanded]",
        'header button[aria-label*="Men" i]',
        'header button[aria-label*="Naveg" i]',
        'header button:has-text("Menú")',
    ]
    for sel in trigger_selectors:
        btn = page.locator(sel).first
        if btn.count() > 0 and btn.is_visible():
            btn.click()
            break
    else:
        pytest.fail("No visible mobile menu trigger button found in <header> at 390x844")

    # Wait for either native top-layer popover or visible nav container
    page.wait_for_function(
        """() => {
            const pop = document.querySelector('[popover]:popover-open a');
            if (pop) return true;
            const navLinks = Array.from(document.querySelectorAll('header nav a'));
            return navLinks.filter(a => {
                const r = a.getBoundingClientRect();
                return r.width > 0 && r.height > 0;
            }).length >= 4;
        }""",
        timeout=5000,
    )
    pop_links = page.locator("[popover]:popover-open a")
    if pop_links.count() >= 4:
        return pop_links
    return page.locator("header nav a")


def walk_json_values(obj: Any, predicate: Callable[[str, Any], bool], path: str = "") -> list[tuple[str, Any]]:
    """Recursively collect (key_path, value) pairs matching predicate from a JSON structure."""
    hits: list[tuple[str, Any]] = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            sub = f"{path}.{k}" if path else str(k)
            if predicate(str(k), v):
                hits.append((sub, v))
            hits.extend(walk_json_values(v, predicate, sub))
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            sub = f"{path}[{idx}]"
            hits.extend(walk_json_values(item, predicate, sub))
    return hits


def wait_for_page_hydration(
    page: Any,
    *,
    require_select_options: bool = False,
    require_active_table_rows: bool = False,
    timeout: int = 10000,
) -> None:
    """Wait for post-navigation networkidle, visible <main>/<h1>, and generic client hydration.

    Strictly opaque-box and domain-agnostic: never waits on target asserted literals
    (such as 'La Paz', 'El Alto', or 'Potosi'); only waits for generic async DOM readiness
    (populated active table/SVG/select and absence of placeholder KPI dashes).
    """
    page.wait_for_load_state("load", timeout=timeout)
    try:
        page.wait_for_load_state("networkidle", timeout=min(timeout, 5000))
    except Exception:
        # Bounded wait; page may keep benign idle observers
        pass
    page.locator("main").first.wait_for(state="visible", timeout=timeout)
    page.locator("h1").first.wait_for(state="visible", timeout=timeout)
    page.wait_for_function(
        """(opts) => {
            const main = document.querySelector('main');
            if (!main) return false;
            const isVisible = (el) =>
                !el.closest('[hidden]')
                && window.getComputedStyle(el).display !== 'none'
                && window.getComputedStyle(el).visibility !== 'hidden';
            const activeTable = Array.from(main.querySelectorAll('table')).find(isVisible);
            const activeRows = activeTable ? activeTable.querySelectorAll('tbody tr').length : 0;
            const hasSvg = Array.from(main.querySelectorAll('svg')).some(isVisible);
            const hasPopulatedSelect = Array.from(main.querySelectorAll('select'))
                .some(sel => isVisible(sel) && sel.options.length >= 2);
            const mainText = main.innerText || '';
            const pendingKpi = /(?:REGISTROS\\s+VÁLIDOS|ICA\\s+PROMEDIO|MÁXIMO\\s+REGISTRADO|ESTACIONES)\\s*\\n?\\s*—/i.test(mainText);
            if (pendingKpi) return false;
            if (opts.requireSelectOptions) return hasPopulatedSelect;
            if (opts.requireActiveTableRows) return activeRows >= 1;
            return activeRows >= 1 || hasSvg;
        }""",
        arg={
            "requireSelectOptions": require_select_options,
            "requireActiveTableRows": require_active_table_rows,
        },
        timeout=timeout,
    )


def extract_active_main_context(page: Any) -> dict[str, Any]:
    """Extract active visible <main> content excluding unselected <select>/<option> and <svg> subtrees."""
    return page.evaluate(
        """() => {
            const main = document.querySelector('main');
            if (!main) {
                return { visibleTextExclSelect: '', selectedOptions: [], activeTables: [] };
            }
            const isHidden = (el) => {
                let cur = el;
                while (cur && cur !== main.parentElement) {
                    if (cur.nodeType === 1) {
                        if (cur.hasAttribute('hidden')) return true;
                        const cs = window.getComputedStyle(cur);
                        if (cs.display === 'none' || cs.visibility === 'hidden') return true;
                    }
                    cur = cur.parentElement;
                }
                return false;
            };
            const isExcludedTag = (el) => {
                let cur = el;
                while (cur && cur !== main) {
                    if (cur.nodeType === 1) {
                        const tag = cur.tagName.toLowerCase();
                        if (
                            tag === 'select'
                            || tag === 'option'
                            || tag === 'optgroup'
                            || tag === 'script'
                            || tag === 'style'
                            || tag === 'template'
                            || tag === 'svg'
                        ) {
                            return true;
                        }
                    }
                    cur = cur.parentElement;
                }
                return false;
            };
            const textParts = [];
            const walker = document.createTreeWalker(main, NodeFilter.SHOW_TEXT);
            let node;
            while ((node = walker.nextNode())) {
                const raw = (node.nodeValue || '').trim();
                if (!raw) continue;
                const parent = node.parentElement;
                if (!parent) continue;
                if (isExcludedTag(parent) || isHidden(parent)) continue;
                textParts.push(raw);
            }
            const selectedOptions = Array.from(main.querySelectorAll('select'))
                .filter(sel => !isHidden(sel))
                .map(sel => {
                    const opt = sel.options[sel.selectedIndex];
                    return {
                        value: sel.value || '',
                        text: opt ? (opt.textContent || '').trim() : '',
                    };
                });
            const activeTables = Array.from(main.querySelectorAll('table'))
                .filter(tbl => !isHidden(tbl))
                .map(tbl => Array.from(tbl.querySelectorAll('tbody tr'))
                    .filter(tr => !isHidden(tr))
                    .map(tr => (tr.innerText || '').trim())
                    .filter(Boolean));
            return {
                visibleTextExclSelect: textParts.join(' '),
                selectedOptions,
                activeTables,
            };
        }"""
    )

