"""Tier 5 permanent white-box adversarial regression test suite.

Covers all 17 empirically reproduced bugs (9 pipeline/ODKN/CI + 8 dashboard/a11y)
and all 10 coverage gaps identified during Phase 2 adversarial hardening.
"""

from __future__ import annotations

import functools
import http.server
import importlib.util
import json
import os
import re
import shutil
import socketserver
import threading
import urllib.parse
from pathlib import Path
from typing import Any, Iterator
from unittest.mock import MagicMock

import duckdb
import numpy as np
import pandas as pd
import pytest
import yaml
from playwright.sync_api import Browser, Route, sync_playwright

from air_quality_bo import acquire as aq_acquire
from air_quality_bo import build_odkn as aq_build_odkn
from air_quality_bo import reconcile as aq_reconcile

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
DATA_DIR = REPO_ROOT / "data"
PROCESSED_DIR = DATA_DIR / "processed"
RECONCILE_REF_DIR = DATA_DIR / "reference"
REFERENCE_DIR = DATA_DIR / "reference" / "ine_dpa"
KNOWLEDGE_DIR = REPO_ROOT / "knowledge"
DIST_DIR = REPO_ROOT / "dashboard" / "dist"
WORKFLOWS_DIR = REPO_ROOT / ".github" / "workflows"
SYNC_SCRIPT_PATH = REPO_ROOT / "scripts" / "sync_dashboard_data.py"

MOUNT_PREFIX = "/air-quality-lapaz"
RAW_MMAYA_TYPO = (
    "Sistema de Información Ambienta y de Recursos Hídricos - "
    "Ministerio de Medio Ambiente y Agua "
)
CLEAN_MMAYA = (
    "Sistema de Información Ambiental y de Recursos Hídricos - "
    "Ministerio de Medio Ambiente y Agua"
)

SINGLE_WORD_ES_RE = re.compile(r"^[A-Za-zÁÉÍÓÚÜÑáéíóúüñ]+$")
FORBIDDEN_UI_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "ODKN/standards jargon",
        re.compile(
            r"\b(?:ODKN|OKF|ODCS|XKOS|DuckDB|SQL|RFC[- ]?4180|SHA-?256|SHA256|JSON-LD|Frictionless|OpenAPI)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "Plane/Tier/TLP/did",
        re.compile(
            r"\b(?:Plane\s*[012]|Tier\s*[12](?:/[12])?|TLP:(?:CLEAR|GREEN|AMBER|RED)|st/v1|did:web)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "ODKN metadata nouns",
        re.compile(
            r"\b(?:Drift|Crosswalk|cuarentena|quarantine|ine-dpa|datapackage(?:\.json|\.yaml)?|tableschema|llms\.txt)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "Raw internal fields",
        re.compile(
            r"\b(?:ica50|zone_id|id_parametro|all_varchar|fue_reparado|calidad_bandera|fuente_cruda|"
            r"lugar_nombre|valor_ica|fecha_hora_registro|fecha_hora_calculo|codigo_ine)\b",
            re.IGNORECASE,
        ),
    ),
    ("Raw typo source label", re.compile(r"Informaci[oó]n Ambienta\s+y", re.IGNORECASE)),
    (
        "Raw snake_case identifier",
        re.compile(r"\b[A-Za-zÁÉÍÓÚÜÑáéíóúüñ][A-Za-z0-9ÁÉÍÓÚÜÑáéíóúüñ]*_[A-Za-z0-9ÁÉÍÓÚÜÑáéíóúüñ_]+\b"),
    ),
]


def _load_sync_module() -> Any:
    spec = importlib.util.spec_from_file_location("sync_dashboard_data_t5", SYNC_SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _write_csv_bytes(path: Path, df: pd.DataFrame, *, bom: bool = False, crlf: bool = False) -> None:
    text = df.to_csv(index=False, lineterminator="\r\n" if crlf else "\n")
    raw = text.encode("utf-8")
    if bom:
        raw = b"\xef\xbb\xbf" + raw
    path.write_bytes(raw)


def _extract_sql_block(md_path: Path) -> str:
    text = md_path.read_text(encoding="utf-8")
    match = re.search(r"```sql\n(.*?)\n```", text, re.DOTALL)
    assert match is not None, f"No ```sql fenced block found in {md_path}"
    return match.group(1)


class _SubpathStaticHandler(http.server.SimpleHTTPRequestHandler):
    def translate_path(self, path: str) -> str:
        parsed = urllib.parse.urlsplit(path)
        clean_path = urllib.parse.unquote(parsed.path)
        if clean_path == MOUNT_PREFIX:
            clean_path = f"{MOUNT_PREFIX}/"
        if not clean_path.startswith(f"{MOUNT_PREFIX}/"):
            return str(DIST_DIR / "__not_mounted_404__")
        rel = clean_path[len(MOUNT_PREFIX) :]
        return super().translate_path(rel)

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        return


class _ReusableTCPServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


@pytest.fixture(scope="module")
def base_url() -> Iterator[str]:
    assert DIST_DIR.is_dir(), f"Missing built dashboard at {DIST_DIR}. Run npm run build first."
    handler = functools.partial(_SubpathStaticHandler, directory=str(DIST_DIR))
    server = _ReusableTCPServer(("127.0.0.1", 0), handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.shutdown()
        server.server_close()


@pytest.fixture(scope="module")
def browser() -> Iterator[Browser]:
    chrome_path = Path("/usr/bin/google-chrome")
    with sync_playwright() as p:
        launch_kwargs: dict[str, object] = {"headless": True}
        if chrome_path.is_file() and os.access(chrome_path, os.X_OK):
            launch_kwargs["executable_path"] = str(chrome_path)
        br = p.chromium.launch(**launch_kwargs)
        try:
            yield br
        finally:
            br.close()


# =============================================================================
# Part 1 — Data Pipeline, ODKN Bundle & CI Workflow Adversarial Tests (8 tests)
# =============================================================================


def test_t5_reconcile_ica_exact_thresholds_and_exotic_numerics(tmp_path: Path) -> None:
    """C1 GAP-1: Exact ICA band thresholds + exotic numerics (inf, sci-notation, comma decimal)."""
    data_dir = tmp_path / "data"
    raw_dir = data_dir / "raw"
    raw_dir.mkdir(parents=True)

    # (raw_ica, expected_table, expected_code_or_reason, expected_label_or_none)
    cases: list[tuple[str, str, str, str | None]] = [
        ("0.00001", "med", "1", "Buena"),
        ("0.0001", "med", "1", "Buena"),
        ("1e-2", "med", "1", "Buena"),
        ("50", "med", "1", "Buena"),
        ("50.0001", "med", "2", "Moderada"),
        ("100", "med", "2", "Moderada"),
        ("100.0001", "med", "3", "Dañina a grupos sensibles"),
        ("150", "med", "3", "Dañina a grupos sensibles"),
        ("150.0001", "med", "4", "Dañina a la salud"),
        ("200", "med", "4", "Dañina a la salud"),
        ("200.0001", "med", "5", "Muy dañina"),
        ("300", "med", "5", "Muy dañina"),
        ("300.0001", "med", "6", "Peligrosa"),
        ("500", "med", "6", "Peligrosa"),
        ("0", "cua", "valor_ica_no_positivo", None),
        ("-0.0001", "cua", "valor_ica_no_positivo", None),
        ("500.0001", "cua", "valor_ica_mayor_500", None),
        ("1e3", "cua", "valor_ica_mayor_500", None),
        ("inf", "cua", "valor_ica_no_numerico", None),
        ("-inf", "cua", "valor_ica_no_numerico", None),
        ("Infinity", "cua", "valor_ica_no_numerico", None),
        ("45,5", "cua", "valor_ica_no_numerico", None),
    ]

    rows = []
    for idx, (raw_ica, _, _, _) in enumerate(cases):
        rows.append(
            {
                "fecha_hora_registro": f"2025-07-{(idx % 28) + 1:02d}T12:00:00Z",
                "lugar_nombre": "COCHABAMBA",
                "latitude": -17.3936,
                "longitude": -66.1569,
                "valor_ica": raw_ica,
                "observaciones": f"case_{idx}",
                "fuente": CLEAN_MMAYA,
            }
        )

    _write_csv_bytes(raw_dir / "monica_api_thresholds.csv", pd.DataFrame(rows))

    report = aq_reconcile.reconcile_datasets(
        data_dir=data_dir,
        raw_dir=raw_dir,
        processed_dir=data_dir / "processed",
        consolidated_dir=data_dir / "consolidated",
        reference_dir=RECONCILE_REF_DIR,
    )

    acc = report["accounting"]
    assert acc["raw_total"] == len(cases)
    assert acc["silent_drops"] == 0
    assert acc["balanced"] is True
    assert acc["valid_total"] == sum(1 for c in cases if c[1] == "med")
    assert acc["quarantined_total"] == sum(1 for c in cases if c[1] == "cua")

    med = pd.read_csv(
        data_dir / "processed" / "mediciones_calidad_aire.csv", dtype=str, keep_default_na=False
    ).set_index("observaciones")
    cua = pd.read_csv(
        data_dir / "processed" / "mediciones_cuarentena.csv", dtype=str, keep_default_na=False
    ).set_index("observaciones")

    for idx, (_, table, expected_code, expected_label) in enumerate(cases):
        key = f"case_{idx}"
        if table == "med":
            assert key in med.index, f"Expected valid row for {cases[idx]}"
            assert med.loc[key, "nivel_ica_codigo"] == expected_code
            assert med.loc[key, "nivel_ica"] == expected_label
        else:
            assert key in cua.index, f"Expected quarantined row for {cases[idx]}"
            assert cua.loc[key, "motivo_cuarentena"] == expected_code


def test_t5_reconcile_typo_fallback_name_and_accented_insufficient(tmp_path: Path) -> None:
    """C1 BUG-2, BUG-3, BUG-4: Clean SIARH no false-positive repair, clean fallback name, accented VÁLIDOS."""
    # BUG-2: normalize_source word-boundary typo detection
    code_clean, norm_clean, rep_clean = aq_reconcile.normalize_source(CLEAN_MMAYA)
    assert code_clean == "monica_siarh_mmaya"
    assert "Ambiental" in norm_clean
    assert rep_clean is False

    _, _, rep_clean_no_acc = aq_reconcile.normalize_source(
        "Sistema de Informacion Ambiental y de Recursos Hidricos - Ministerio de Medio Ambiente y Agua"
    )
    assert rep_clean_no_acc is False

    _, _, rep_typo = aq_reconcile.normalize_source(RAW_MMAYA_TYPO)
    assert rep_typo is True

    _, _, rep_trailing_space = aq_reconcile.normalize_source(CLEAN_MMAYA + " ")
    assert rep_trailing_space is True

    # BUG-3: fallback disambiguation for non-baseline Bolivian municipality has no snake_case
    deptos_ref, munis_ref = aq_reconcile.load_ine_dpa_reference(RECONCILE_REF_DIR)
    montero_meta, was_lpz = aq_reconcile.disambiguate_station(
        "MONTERO", "monica_siarh_mmaya", -17.34, -63.25, deptos_ref, munis_ref
    )
    assert was_lpz is False
    assert montero_meta["estacion_nombre"] == "Montero · Red MoniCA SIARH"
    assert "_" not in montero_meta["estacion_nombre"]
    sync_mod = _load_sync_module()
    assert sync_mod.scan_display_strings({"nombre": montero_meta["estacion_nombre"]}) == []

    # BUG-4: accented 'VÁLIDOS' and multi-space insufficient-data observations are flagged
    data_dir = tmp_path / "data"
    raw_dir = data_dir / "raw"
    raw_dir.mkdir(parents=True)
    df_in = pd.DataFrame(
        [
            {
                "fecha_hora_registro": "2025-07-01T00:00:00Z",
                "lugar_nombre": "MONTERO",
                "latitude": -17.34,
                "longitude": -63.25,
                "valor_ica": 42.0,
                "observaciones": "NO EXISTE LA CANTIDAD SUFICIENTE DE REGISTROS VÁLIDOS",
                "fuente": CLEAN_MMAYA,
            },
            {
                "fecha_hora_registro": "2025-07-02T00:00:00Z",
                "lugar_nombre": "MONTERO",
                "latitude": -17.34,
                "longitude": -63.25,
                "valor_ica": 44.0,
                "observaciones": "NO EXISTE   LA CANTIDAD SUFICIENTE DE REGISTROS  VALIDOS",
                "fuente": CLEAN_MMAYA,
            },
            {
                "fecha_hora_registro": "2025-07-03T00:00:00Z",
                "lugar_nombre": "MONTERO",
                "latitude": -17.34,
                "longitude": -63.25,
                "valor_ica": 46.0,
                "observaciones": "",
                "fuente": CLEAN_MMAYA,
            },
        ]
    )
    _write_csv_bytes(raw_dir / "monica_api_accented.csv", df_in)

    report = aq_reconcile.reconcile_datasets(
        data_dir=data_dir,
        raw_dir=raw_dir,
        processed_dir=data_dir / "processed",
        consolidated_dir=data_dir / "consolidated",
        reference_dir=RECONCILE_REF_DIR,
    )
    assert report["repairs"]["fuente_typo_normalized_count"] == 0
    assert report["accounting"]["valid_total"] == 1
    assert report["accounting"]["flagged_insufficient_total"] == 2

    med = pd.read_csv(
        data_dir / "processed" / "mediciones_calidad_aire.csv", dtype=str, keep_default_na=False
    )
    by_date = med.set_index("fecha")
    assert by_date.loc["2025-07-01", "calidad_bandera"] == "registros_insuficientes"
    assert by_date.loc["2025-07-01", "es_valido"] == "false"
    assert by_date.loc["2025-07-02", "calidad_bandera"] == "registros_insuficientes"
    assert by_date.loc["2025-07-02", "es_valido"] == "false"
    assert by_date.loc["2025-07-03", "calidad_bandera"] == "valido"
    assert by_date.loc["2025-07-03", "es_valido"] == "true"
    assert by_date.loc["2025-07-03", "estacion_nombre"] == "Montero · Red MoniCA SIARH"


def test_t5_reconcile_calendar_dates_duplicates_bom_and_empty_error_paths(tmp_path: Path) -> None:
    """C1 GAP-2: Leap day, TZ variants, duplicate deterministic IDs, BOM input, header-only & error paths."""
    data_dir = tmp_path / "run_main"
    raw_dir = data_dir / "raw"
    raw_dir.mkdir(parents=True)

    df_in = pd.DataFrame(
        [
            # Valid leap day
            {
                "fecha_hora_registro": "2024-02-29T10:00:00Z",
                "lugar_nombre": "SUCRE",
                "latitude": -19.0478,
                "longitude": -65.2596,
                "valor_ica": 35.0,
                "observaciones": "leap_valid",
                "fuente": CLEAN_MMAYA,
            },
            # Invalid non-leap 2025-02-29
            {
                "fecha_hora_registro": "2025-02-29T10:00:00Z",
                "lugar_nombre": "SUCRE",
                "latitude": -19.0478,
                "longitude": -65.2596,
                "valor_ica": 35.0,
                "observaciones": "leap_invalid_2025",
                "fuente": CLEAN_MMAYA,
            },
            # Impossible 2024-02-30
            {
                "fecha_hora_registro": "2024-02-30",
                "lugar_nombre": "SUCRE",
                "latitude": -19.0478,
                "longitude": -65.2596,
                "valor_ica": 35.0,
                "observaciones": "feb_30_invalid",
                "fuente": CLEAN_MMAYA,
            },
            # Offset -0400 valid -> UTC +4h
            {
                "fecha_hora_registro": "2025-07-29T12:00:00-0400",
                "lugar_nombre": "SUCRE",
                "latitude": -19.0478,
                "longitude": -65.2596,
                "valor_ica": 55.0,
                "observaciones": "tz_minus_0400",
                "fuente": CLEAN_MMAYA,
            },
            # Lowercase 'z' rejected by strict ISO regex
            {
                "fecha_hora_registro": "2025-07-29T12:00:00z",
                "lugar_nombre": "SUCRE",
                "latitude": -19.0478,
                "longitude": -65.2596,
                "valor_ica": 55.0,
                "observaciones": "lowercase_z_invalid",
                "fuente": CLEAN_MMAYA,
            },
            # Exact duplicate pair -> distinct deterministic IDs
            {
                "fecha_hora_registro": "2025-08-01T00:00:00Z",
                "lugar_nombre": "SUCRE",
                "latitude": -19.0478,
                "longitude": -65.2596,
                "valor_ica": 60.0,
                "observaciones": "dup_pair",
                "fuente": CLEAN_MMAYA,
            },
            {
                "fecha_hora_registro": "2025-08-01T00:00:00Z",
                "lugar_nombre": "SUCRE",
                "latitude": -19.0478,
                "longitude": -65.2596,
                "valor_ica": 60.0,
                "observaciones": "dup_pair",
                "fuente": CLEAN_MMAYA,
            },
        ]
    )
    # Write with UTF-8 BOM + CRLF to verify input normalization
    _write_csv_bytes(raw_dir / "monica_api_bom_dates.csv", df_in, bom=True, crlf=True)

    report = aq_reconcile.reconcile_datasets(
        data_dir=data_dir,
        raw_dir=raw_dir,
        processed_dir=data_dir / "processed",
        consolidated_dir=data_dir / "consolidated",
        reference_dir=RECONCILE_REF_DIR,
    )
    assert report["accounting"]["balanced"] is True
    assert report["accounting"]["valid_total"] == 4
    assert report["accounting"]["quarantined_total"] == 3

    med_csv = data_dir / "processed" / "mediciones_calidad_aire.csv"
    med_raw_bytes = med_csv.read_bytes()
    assert not med_raw_bytes.startswith(b"\xef\xbb\xbf")
    assert b"\r" not in med_raw_bytes

    med = pd.read_csv(med_csv, dtype=str, keep_default_na=False)
    cua = pd.read_csv(
        data_dir / "processed" / "mediciones_cuarentena.csv", dtype=str, keep_default_na=False
    )

    assert set(cua["observaciones"]) == {"leap_invalid_2025", "feb_30_invalid", "lowercase_z_invalid"}
    assert set(cua["motivo_cuarentena"]) == {"fecha_invalida_o_nula"}

    tz_row = med[med["observaciones"] == "tz_minus_0400"].iloc[0]
    assert tz_row["fecha_hora_registro"] == "2025-07-29T16:00:00Z"

    dup_ids = med[med["observaciones"] == "dup_pair"]["registro_id"].tolist()
    assert len(dup_ids) == 2 and len(set(dup_ids)) == 2

    # Header-only CSV (0 rows) reconciles cleanly with balanced=True
    hdr_dir = tmp_path / "header_only"
    (hdr_dir / "raw").mkdir(parents=True)
    _write_csv_bytes(
        hdr_dir / "raw" / "monica_api_empty.csv",
        pd.DataFrame(
            columns=[
                "fecha_hora_registro",
                "lugar_nombre",
                "latitude",
                "longitude",
                "valor_ica",
                "observaciones",
                "fuente",
            ]
        ),
    )
    hdr_report = aq_reconcile.reconcile_datasets(
        data_dir=hdr_dir,
        raw_dir=hdr_dir / "raw",
        processed_dir=hdr_dir / "processed",
        consolidated_dir=hdr_dir / "consolidated",
        reference_dir=RECONCILE_REF_DIR,
    )
    assert hdr_report["accounting"]["raw_total"] == 0
    assert hdr_report["accounting"]["balanced"] is True

    # 0-byte corrupt CSV raises EmptyDataError
    zero_dir = tmp_path / "zero_byte"
    (zero_dir / "raw").mkdir(parents=True)
    (zero_dir / "raw" / "monica_api_zero.csv").write_bytes(b"")
    with pytest.raises(pd.errors.EmptyDataError):
        aq_reconcile.reconcile_datasets(
            data_dir=zero_dir,
            raw_dir=zero_dir / "raw",
            processed_dir=zero_dir / "processed",
            consolidated_dir=zero_dir / "consolidated",
            reference_dir=RECONCILE_REF_DIR,
        )

    # Empty data_dir + raw_dir raises FileNotFoundError
    empty_dir = tmp_path / "no_files"
    (empty_dir / "raw").mkdir(parents=True)
    with pytest.raises(FileNotFoundError):
        aq_reconcile.reconcile_datasets(
            data_dir=empty_dir,
            raw_dir=empty_dir / "raw",
            processed_dir=empty_dir / "processed",
            consolidated_dir=empty_dir / "consolidated",
            reference_dir=RECONCILE_REF_DIR,
        )

    # Missing INE-DPA reference raises FileNotFoundError
    with pytest.raises(FileNotFoundError):
        aq_reconcile.reconcile_datasets(
            data_dir=data_dir,
            raw_dir=raw_dir,
            processed_dir=tmp_path / "out_missing_ref",
            consolidated_dir=tmp_path / "cons_missing_ref",
            reference_dir=tmp_path / "nonexistent_ine_dpa",
        )


def test_t5_acquire_fail_closed_and_malformed_potosi_payloads(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """C1 BUG-7 + GAP-3: acquire fail-closed checks, malformed Potosí payloads, and BOM/CRLF reference normalization."""
    # 1. acquire_gh_pages_snapshot fail-closed on SHA-256 mismatch
    monkeypatch.setattr(aq_acquire, "_fetch_github_raw", lambda repo, ref, path: b"bad,csv\n1,2\n")
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        aq_acquire.acquire_gh_pages_snapshot(tmp_path / "gh_bad_sha")

    # Row-count mismatch with matching SHA-256
    fake_csv = b"fecha_hora_registro,lugar_nombre\n2025-01-01,LA PAZ\n"
    fake_sha = aq_acquire.sha256_bytes(fake_csv)
    monkeypatch.setattr(aq_acquire, "_fetch_github_raw", lambda repo, ref, path: fake_csv)
    monkeypatch.setattr(aq_acquire, "GH_PAGES_EXPECTED_SHA256", fake_sha)
    with pytest.raises(ValueError, match=r"(?i)row count mismatch"):
        aq_acquire.acquire_gh_pages_snapshot(tmp_path / "gh_bad_rows")

    # CRLF rejection even if SHA-256 & row count match
    crlf_csv = b"fecha_hora_registro,lugar_nombre\r\n2025-01-01,LA PAZ\r\n"
    monkeypatch.setattr(aq_acquire, "_fetch_github_raw", lambda repo, ref, path: crlf_csv)
    monkeypatch.setattr(aq_acquire, "GH_PAGES_EXPECTED_SHA256", aq_acquire.sha256_bytes(crlf_csv))
    monkeypatch.setattr(aq_acquire, "GH_PAGES_EXPECTED_ROWS", 1)
    with pytest.raises(ValueError, match="Encoding/line-ending violation"):
        aq_acquire.acquire_gh_pages_snapshot(tmp_path / "gh_crlf")

    # 2. acquire_potosi_live_snapshot rejects empty/non-list & non-dict elements
    def _mock_resp(payload: Any) -> MagicMock:
        resp = MagicMock()
        resp.raise_for_status.return_value = None
        resp.json.return_value = payload
        return resp

    for bad_payload in ([], {"not": "a list"}):
        monkeypatch.setattr(aq_acquire.requests, "get", lambda *a, _p=bad_payload, **kw: _mock_resp(_p))
        with pytest.raises(ValueError, match="empty or non-list"):
            aq_acquire.acquire_potosi_live_snapshot(tmp_path / "potosi_bad")

    monkeypatch.setattr(aq_acquire.requests, "get", lambda *a, **kw: _mock_resp([None]))
    with pytest.raises(ValueError, match="non-object element"):
        aq_acquire.acquire_potosi_live_snapshot(tmp_path / "potosi_none")

    # 3. Malformed Potosí records sanitized cleanly -> downstream reconcile quarantines without drops
    adversarial_payload = [
        {"date": "2025-07-10 00:00:00", "zone_id": True, "ica50": True},
        {"date": "2025-07-11 00:00:00", "zone_id": 6, "ica50": "inf"},
        {"date": "2025-07-12 00:00:00", "zone_id": 6, "ica50": {"nested": 1}},
        {"date": "bad\r\ndate", "zone_id": 6, "ica50": 55.0},
        {"date": 0, "zone_id": 6, "ica50": 55.0},
        {"date": "2025-07-15 00:00:00", "zone_id": 99, "ica50": 48.0},
        {"date": "2025-07-16 00:00:00", "zone_id": 6, "ica50": 62.5},
    ]
    monkeypatch.setattr(aq_acquire.requests, "get", lambda *a, **kw: _mock_resp(adversarial_payload))
    potosi_raw = tmp_path / "potosi_adv" / "raw"
    artifacts = aq_acquire.acquire_potosi_live_snapshot(potosi_raw)
    assert len(artifacts) == 2

    csv_path = potosi_raw / "potosi_api_historical.csv"
    csv_bytes = csv_path.read_bytes()
    assert not csv_bytes.startswith(b"\xef\xbb\xbf")
    assert b"\r" not in csv_bytes
    df_out = pd.read_csv(csv_path, dtype=str, keep_default_na=False)
    assert len(df_out) == len(adversarial_payload)
    # Row 0: bool zone_id must NOT map to Zone 1 (PLAZA AMARRILLA); bool ica50 coerced to empty
    assert "PLAZA AMARRILLA" not in df_out.loc[0, "lugar_nombre"]
    assert df_out.loc[0, "valor_ica"] == ""
    # Row 1 & 2: inf and dict ica50 coerced to empty
    assert df_out.loc[1, "valor_ica"] == ""
    assert df_out.loc[2, "valor_ica"] == ""
    # Row 3: CRLF bad date cleaned
    assert df_out.loc[3, "fecha_hora_registro"] == "bad date"
    # Row 4: numeric 0 date NOT coerced to 1970-01-01
    assert df_out.loc[4, "fecha_hora_registro"] == ""
    # Row 5: unknown zone 99 keeps None coords
    assert df_out.loc[5, "lugar_nombre"] == "POTOSÍ - ZONA 99"
    assert df_out.loc[5, "latitude"] == ""
    # Row 6: valid row intact
    assert float(df_out.loc[6, "valor_ica"]) == 62.5

    # Downstream reconcile: 5 malformed rows quarantined, 2 valid rows processed, 0 silent drops
    rec_report = aq_reconcile.reconcile_datasets(
        data_dir=tmp_path / "potosi_adv",
        raw_dir=potosi_raw,
        processed_dir=tmp_path / "potosi_adv" / "processed",
        consolidated_dir=tmp_path / "potosi_adv" / "consolidated",
        reference_dir=RECONCILE_REF_DIR,
    )
    assert rec_report["accounting"]["raw_total"] == 7
    assert rec_report["accounting"]["valid_total"] == 2
    assert rec_report["accounting"]["quarantined_total"] == 5
    assert rec_report["accounting"]["silent_drops"] == 0

    # 4. acquire_ine_dpa_reference strips BOM and normalizes CRLF -> LF
    bom_deptos = (
        b"\xef\xbb\xbfcodigo_ine,departamento,sigla\r\n"
        b"01,Chuquisaca,CH\r\n"
        b"02,La Paz,LP\r\n"
        b"03,Cochabamba,CB\r\n"
        b"04,Oruro,OR\r\n"
        b"05,Potos\xc3\xad,PT\r\n"
        b"06,Tarija,TJ\r\n"
        b"07,Santa Cruz,SC\r\n"
        b"08,Beni,BN\r\n"
        b"09,Pando,PD\r\n"
    )
    bom_munis = b"\xef\xbb\xbfcodigo_ine,municipio,codigo_departamento,departamento\r\n020101,La Paz,02,La Paz\r\n"

    def _mock_ine(repo: str, ref: str, path: str) -> bytes:
        return bom_deptos if "departamentos" in path else bom_munis

    monkeypatch.setattr(aq_acquire, "_fetch_github_raw", _mock_ine)
    ref_out = tmp_path / "ref_norm"
    aq_acquire.acquire_ine_dpa_reference(ref_out)
    for fname in ("departamentos.csv", "municipios.csv"):
        raw_b = (ref_out / "ine_dpa" / fname).read_bytes()
        assert not raw_b.startswith(b"\xef\xbb\xbf")
        assert b"\r" not in raw_b


def test_t5_build_odkn_atomic_failure_bbox_finiteness_and_formula_guard(tmp_path: Path) -> None:
    """C1 BUG-6: Atomic build preserves existing output_dir on failure, finite bbox, formula-injection guard."""
    # 1. _compute_bbox filters NaN / ±inf / non-numeric and falls back cleanly
    fallback = [-69.64, -22.9, -57.45, -9.67]
    assert aq_build_odkn._compute_bbox([{"latitude": "NaN", "longitude": "inf"}]) == fallback
    assert aq_build_odkn._compute_bbox([{"latitude": "-inf", "longitude": "abc"}]) == fallback
    assert aq_build_odkn._compute_bbox(
        [
            {"latitude": "NaN", "longitude": "inf"},
            {"latitude": "-16.5", "longitude": "-68.15"},
        ]
    ) == [-68.15, -16.5, -68.15, -16.5]

    # 2. Schema alignment: valor_ica uses exclusiveMinimum: 0
    schema = json.loads(
        (KNOWLEDGE_DIR / "datasets" / "mediciones_calidad_aire.schema.json").read_text(encoding="utf-8")
    )
    valor_ica_field = next(f for f in schema["fields"] if f["name"] == "valor_ica")
    assert valor_ica_field["constraints"]["exclusiveMinimum"] == 0
    assert valor_ica_field["constraints"]["maximum"] == 500.0

    # 3. Copy baseline processed dir and create sentinel valid output_dir
    proc_copy = tmp_path / "processed"
    shutil.copytree(PROCESSED_DIR, proc_copy)
    out_dir = tmp_path / "knowledge_out"
    out_dir.mkdir()
    sentinel = out_dir / "index.md"
    sentinel.write_text("SENTINEL_EXISTING_VALID_BUNDLE\n", encoding="utf-8")

    # 3a. Corrupt fuente_codigo -> raises ValueError, existing output_dir untouched, no staging dirs left
    med_path = proc_copy / "mediciones_calidad_aire.csv"
    med_df = pd.read_csv(med_path, dtype=str, keep_default_na=False).head(5)
    med_df.loc[0, "fuente_codigo"] = "red_corrupta"
    _write_csv_bytes(med_path, med_df)

    with pytest.raises(ValueError, match="Unknown fuente_codigo"):
        aq_build_odkn.build_bundle(
            processed_dir=proc_copy,
            reference_dir=REFERENCE_DIR,
            output_dir=out_dir,
            run_odkn_tools=False,
        )

    assert sentinel.read_text(encoding="utf-8") == "SENTINEL_EXISTING_VALID_BUNDLE\n"
    assert list(out_dir.iterdir()) == [sentinel]
    assert not [p for p in tmp_path.iterdir() if p.name.startswith(".tmp_odkn_")]

    # 3b. Formula-injection cell in crosswalk source_code ('=' and non-numeric '-') -> rejected atomically
    for injected in ('=HYPERLINK("http://evil","LA PAZ")', "-CMD|'/C calc'!A0"):
        med_df_f = pd.read_csv(PROCESSED_DIR / "mediciones_calidad_aire.csv", dtype=str, keep_default_na=False).head(5)
        med_df_f.loc[0, "lugar_nombre_crudo"] = injected
        _write_csv_bytes(med_path, med_df_f)

        with pytest.raises(ValueError, match="Crosswalk"):
            aq_build_odkn.build_bundle(
                processed_dir=proc_copy,
                reference_dir=REFERENCE_DIR,
                output_dir=out_dir,
                run_odkn_tools=False,
            )
        assert sentinel.read_text(encoding="utf-8") == "SENTINEL_EXISTING_VALID_BUNDLE\n"


def test_t5_duckdb_computations_zero_quarantine_and_zero_valid_department(tmp_path: Path) -> None:
    """C1 GAP-5: Both DuckDB Attested Computations handle 0-row quarantine + 0-valid-row department."""
    kb = tmp_path / "knowledge"
    shutil.copytree(KNOWLEDGE_DIR, kb)

    # Empty quarantine (header-only)
    cua_csv = kb / "datasets" / "data" / "mediciones_cuarentena.csv"
    header_line = cua_csv.read_text(encoding="utf-8").splitlines()[0]
    cua_csv.write_text(header_line + "\n", encoding="utf-8")

    # Set all Chuquisaca ('01') measurements to registros_insuficientes / es_valido=false
    med_csv = kb / "datasets" / "data" / "mediciones_calidad_aire.csv"
    med_df = pd.read_csv(med_csv, dtype=str, keep_default_na=False)
    chuq_mask = med_df["codigo_ine_depto"] == "01"
    assert chuq_mask.sum() > 0
    med_df.loc[chuq_mask, "calidad_bandera"] = "registros_insuficientes"
    med_df.loc[chuq_mask, "es_valido"] = "false"
    _write_csv_bytes(med_csv, med_df)

    sql_resumen = _extract_sql_block(kb / "computations" / "resumen_nacional_departamental.md")
    sql_series = _extract_sql_block(kb / "computations" / "series_estaciones_y_estacionalidad.md")

    prev_cwd = os.getcwd()
    try:
        os.chdir(kb)
        con = duckdb.connect()
        res_rows = con.execute(sql_resumen).fetchall()
        res_cols = [d[0] for d in con.description]
        res_by_depto = {dict(zip(res_cols, r))["codigo_ine_depto"]: dict(zip(res_cols, r)) for r in res_rows}

        assert len(res_by_depto) == 9
        chuq = res_by_depto["01"]
        assert chuq["registros_validos"] == 0
        assert chuq["registros_insuficientes"] == int(chuq_mask.sum())
        assert chuq["registros_cuarentena"] == 0
        assert chuq["ica_promedio_valido"] is None
        assert chuq["ica_maximo_valido"] is None

        # All other departments have 0 quarantine rows and valid aggregates
        assert all(d["registros_cuarentena"] == 0 for d in res_by_depto.values())
        assert res_by_depto["02"]["registros_validos"] > 0

        series_rows = con.execute(sql_series).fetchall()
        series_cols = [d[0] for d in con.description]
        series_dicts = [dict(zip(series_cols, r)) for r in series_rows]
        chuq_series = [r for r in series_dicts if r["codigo_ine_depto"] == "01"]
        assert chuq_series, "Expected Chuquisaca monthly rows preserved with zero valid counts"
        assert all(r["registros_validos"] == 0 for r in chuq_series)
        assert all(r["registros_insuficientes"] > 0 for r in chuq_series)
        assert all(r["ica_promedio_valido"] is None for r in chuq_series)
        assert all(r["ica_maximo_valido"] is None for r in chuq_series)
        assert any(r["codigo_ine_depto"] == "02" and r["registros_validos"] > 0 for r in series_dicts)
        con.close()
    finally:
        os.chdir(prev_cwd)


def test_t5_sync_dashboard_data_adversarial_edge_cases_and_atomic_jargon_guard(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """C1 BUG-1, BUG-5, BUG-9 + GAP-4: sync_dashboard_data fail-closed, RFC 8259 JSON, corrupt index, atomic jargon."""
    sync_mod = _load_sync_module()

    # Direct write_json NaN/Inf rejection
    with pytest.raises(ValueError):
        sync_mod.write_json(tmp_path / "bad.json", {"lat": float("nan")})
    with pytest.raises(ValueError):
        sync_mod.write_json(tmp_path / "bad_inf.json", {"lat": float("inf")})

    # Corrupt non-UTF-8 knowledge/index.md returns None gracefully (BUG-5)
    corrupt_idx = tmp_path / "corrupt_index.md"
    corrupt_idx.write_bytes(b"\xff\xfe\x00\x80")
    monkeypatch.setattr(sync_mod, "KNOWLEDGE_INDEX", corrupt_idx)
    assert sync_mod.load_optional_knowledge_date() is None

    # Missing processed files -> exit 1
    empty_proc = tmp_path / "missing_proc"
    empty_proc.mkdir()
    out_dir = tmp_path / "out_data"
    monkeypatch.setattr(sync_mod, "PROCESSED_DIR", empty_proc)
    monkeypatch.setattr(sync_mod, "OUT_DIR", out_dir)
    assert sync_mod.main() == 1

    # Helper to populate minimal valid processed directory
    def _seed_processed(proc: Path, med_df: pd.DataFrame, est_df: pd.DataFrame) -> None:
        proc.mkdir(parents=True, exist_ok=True)
        med_df.to_parquet(proc / "mediciones_calidad_aire.parquet", index=False)
        _write_csv_bytes(proc / "mediciones_calidad_aire.csv", med_df)
        est_df.to_parquet(proc / "estaciones_calidad_aire.parquet", index=False)
        _write_csv_bytes(proc / "estaciones_calidad_aire.csv", est_df)

    base_med = pd.read_parquet(PROCESSED_DIR / "mediciones_calidad_aire.parquet")
    base_est = pd.read_parquet(PROCESSED_DIR / "estaciones_calidad_aire.parquet")

    # Zero valid rows -> exit 1
    zero_valid_med = base_med.head(2).copy()
    zero_valid_med["es_valido"] = False
    zero_valid_med["calidad_bandera"] = "registros_insuficientes"
    proc_zero = tmp_path / "proc_zero_valid"
    _seed_processed(proc_zero, zero_valid_med, base_est.head(2).copy())
    monkeypatch.setattr(sync_mod, "PROCESSED_DIR", proc_zero)
    assert sync_mod.main() == 1

    # Missing lat/lon (NaN) + all-insufficient station -> succeeds with strict RFC 8259 JSON ("lat": null)
    potosi_valid = base_med[(base_med["estacion_id"] == "potosi_uatf") & (base_med["es_valido"])].head(2).copy()
    sucre_insuff = base_med[base_med["estacion_id"] == "sucre_siarh"].head(1).copy()
    sucre_insuff["es_valido"] = False
    sucre_insuff["calidad_bandera"] = "registros_insuficientes"
    est_sub = base_est[base_est["estacion_id"].isin(["potosi_uatf", "sucre_siarh"])].copy()
    est_sub.loc[est_sub["estacion_id"] == "potosi_uatf", ["latitude", "longitude"]] = np.nan
    proc_nan = tmp_path / "proc_nan_coords"
    _seed_processed(proc_nan, pd.concat([potosi_valid, sucre_insuff], ignore_index=True), est_sub)
    monkeypatch.setattr(sync_mod, "PROCESSED_DIR", proc_nan)
    assert sync_mod.main() == 0

    def _reject_nan_constant(token: str) -> Any:
        raise ValueError(f"Invalid RFC 8259 constant: {token}")

    est_json = json.loads(
        (out_dir / "estaciones.json").read_text(encoding="utf-8"),
        parse_constant=_reject_nan_constant,
    )
    assert len(est_json["estaciones"]) == 1
    assert est_json["estaciones"][0]["id"] == "potosi_uatf"
    assert est_json["estaciones"][0]["lat"] is None
    assert est_json["estaciones"][0]["lon"] is None

    # Save sentinel summary to test atomic failure below
    sentinel_summary = (out_dir / "summary.json").read_bytes()

    # Orphan estacion_id in mediciones -> fail closed exit 1 (no raw KeyError)
    orphan_med = potosi_valid.copy()
    orphan_med["estacion_id"] = "est_orphan_999"
    proc_orphan = tmp_path / "proc_orphan"
    _seed_processed(proc_orphan, orphan_med, est_sub)
    monkeypatch.setattr(sync_mod, "PROCESSED_DIR", proc_orphan)
    assert sync_mod.main() == 1
    assert (out_dir / "summary.json").read_bytes() == sentinel_summary

    # Case-insensitive snake_case jargon guard (BUG-9) catches UPPER_SNAKE_CASE & Mixed_Snake_Case atomically
    for bad_name in ("LA PAZ · RED_MONICA_SIARH", "Estación_Central"):
        assert sync_mod.scan_display_strings({"nombre": bad_name}), f"Failed to flag {bad_name!r}"
        est_bad = est_sub.copy()
        est_bad.loc[est_bad["estacion_id"] == "potosi_uatf", "estacion_nombre"] = bad_name
        med_bad = potosi_valid.copy()
        med_bad["estacion_nombre"] = bad_name
        proc_bad = tmp_path / f"proc_jargon_{bad_name[:4]}"
        _seed_processed(proc_bad, med_bad, est_bad)
        monkeypatch.setattr(sync_mod, "PROCESSED_DIR", proc_bad)
        assert sync_mod.main() == 1
        # Existing OUT_DIR untouched on fail-closed jargon abort
        assert (out_dir / "summary.json").read_bytes() == sentinel_summary


def test_t5_ci_workflows_no_dev_reinstall() -> None:
    """C1 BUG-8: Both GitHub workflows use --no-sync (or --no-dev) on every uv run after uv sync --no-dev."""
    for wf_name in ("deploy-pages.yml", "pipeline.yml"):
        wf_path = WORKFLOWS_DIR / wf_name
        wf = yaml.safe_load(wf_path.read_text(encoding="utf-8"))
        jobs = wf.get("jobs", {})
        saw_sync_no_dev = False
        uv_run_lines: list[str] = []

        for job in jobs.values():
            for step in job.get("steps", []):
                run_cmd = step.get("run", "")
                if not isinstance(run_cmd, str):
                    continue
                for line in run_cmd.splitlines():
                    stripped = line.strip()
                    if "uv sync" in stripped and "--no-dev" in stripped:
                        saw_sync_no_dev = True
                    if re.search(r"\buv\s+run\b", stripped):
                        uv_run_lines.append(stripped)

        assert saw_sync_no_dev, f"{wf_name} missing `uv sync --frozen --no-dev`"
        assert uv_run_lines, f"{wf_name} has no `uv run` steps"
        for line in uv_run_lines:
            assert ("--no-sync" in line) or ("--no-dev" in line), (
                f"{wf_name} runs bare `uv run` without --no-sync/--no-dev (reinstalls dev deps): {line!r}"
            )


# =============================================================================
# Part 2 — Dashboard Astro / TS / Observable JS & A11y Adversarial Tests (5 tests)
# =============================================================================


def test_t5_dashboard_http500_error_resilience_and_search_retry(base_url: str, browser: Browser) -> None:
    """C2 BUG-1 + GAP-1: HTTP 500 resilience across all 4 pages + SearchDialog retry after recovery."""
    routes = [
        f"{MOUNT_PREFIX}/",
        f"{MOUNT_PREFIX}/territorio/",
        f"{MOUNT_PREFIX}/estaciones/",
        f"{MOUNT_PREFIX}/datos/",
    ]
    for route in routes:
        ctx = browser.new_context(viewport={"width": 1440, "height": 900})
        page = ctx.new_page()
        page_errors: list[str] = []
        page.on("pageerror", lambda exc: page_errors.append(str(exc)))
        page.route("**/data/*.json", lambda r: r.fulfill(status=500, body="Internal Server Error"))

        page.goto(f"{base_url}{route}", wait_until="networkidle")
        notice = page.locator('.editorial-notice[role="alert"]')
        notice.wait_for(state="visible", timeout=5000)
        assert notice.count() >= 1
        assert len((notice.first.inner_text() or "").strip()) > 15

        body_text = page.locator("body").inner_text()
        assert "Cargando..." not in body_text
        assert "Cargando nivel..." not in body_text
        assert "Cargando mediciones..." not in body_text
        assert page_errors == [], f"Uncaught pageerror on {route} under HTTP 500: {page_errors}"

        for label, pat in FORBIDDEN_UI_PATTERNS:
            m = pat.search(body_text)
            assert m is None, f"Forbidden jargon {label} ({m.group(0)!r}) on {route} error state"

        headings = page.locator("header nav a, h1, h2, h3, [role='tab']").all_inner_texts()
        for h in headings:
            txt = h.strip()
            if txt:
                assert SINGLE_WORD_ES_RE.match(txt), f"Multi-word heading/nav {txt!r} on {route} error state"
        ctx.close()

    # SearchDialog 500 -> error status -> recover 200 -> reopen succeeds
    ctx = browser.new_context(viewport={"width": 1440, "height": 900})
    page = ctx.new_page()
    page_errors = []
    page.on("pageerror", lambda exc: page_errors.append(str(exc)))

    fail_search = {"enabled": True}

    def _search_route(r: Route) -> None:
        if fail_search["enabled"]:
            r.fulfill(status=500, body="fail")
        else:
            r.continue_()

    page.route("**/data/search-index.json", _search_route)
    page.goto(f"{base_url}{MOUNT_PREFIX}/", wait_until="networkidle")

    page.click('[commandfor="buscar-dialog"][command="show-modal"]')
    page.wait_for_selector("#buscar-dialog[open]", timeout=5000)
    page.wait_for_function(
        "() => (document.getElementById('buscar-status')?.textContent || '').includes('No se pudo cargar')",
        timeout=5000,
    )
    assert page.locator("#buscar-results li a").count() == 0

    # Close, recover to HTTP 200, reopen -> must retry and populate results
    page.keyboard.press("Escape")
    page.wait_for_function("() => !document.getElementById('buscar-dialog')?.open", timeout=5000)
    fail_search["enabled"] = False

    page.click('[commandfor="buscar-dialog"][command="show-modal"]')
    page.wait_for_selector("#buscar-dialog[open]", timeout=5000)
    page.wait_for_selector("#buscar-results li a", timeout=5000)
    assert page.locator("#buscar-results li a").count() >= 5
    assert page_errors == []
    ctx.close()


def test_t5_dashboard_datos_deeplink_summary_and_pagination_sort_reset(base_url: str, browser: Browser) -> None:
    """C2 BUG-2 + GAP-2: ?tabla= deep-link summary accuracy + pagination -> filter -> sort -> clear state machine."""
    ctx = browser.new_context(viewport={"width": 1440, "height": 900})
    page = ctx.new_page()

    # ?tabla=estaciones deep-link
    page.goto(f"{base_url}{MOUNT_PREFIX}/datos/?tabla=estaciones", wait_until="networkidle")
    page.wait_for_selector("#tbody-datos-estaciones tr", timeout=5000)
    assert page.locator("#tab-estaciones").get_attribute("aria-selected") == "true"
    assert page.locator("#datos-table-summary").inner_text().strip() == "16 estaciones oficiales"

    # ?tabla=departamentos deep-link
    page.goto(f"{base_url}{MOUNT_PREFIX}/datos/?tabla=departamentos", wait_until="networkidle")
    page.wait_for_selector("#tbody-datos-deptos tr", timeout=5000)
    assert page.locator("#tab-departamentos").get_attribute("aria-selected") == "true"
    assert page.locator("#datos-table-summary").inner_text().strip() == "9 departamentos de Bolivia"

    # Mediciones pagination -> filter reset -> sort -> page 2 -> Limpiar reset
    page.goto(f"{base_url}{MOUNT_PREFIX}/datos/", wait_until="networkidle")
    page.wait_for_selector("#tbody-mediciones tr", timeout=5000)
    initial_summary = page.locator("#datos-table-summary").inner_text().strip()
    assert "32.029" in initial_summary

    page.click("#med-next")
    page.click("#med-next")
    assert "página 3 de" in page.locator("#med-page-info").inner_text()

    page.select_option("#med-depto", "Potosí")
    assert "página 1 de" in page.locator("#med-page-info").inner_text()
    filtered_summary = page.locator("#datos-table-summary").inner_text().strip()
    assert filtered_summary != initial_summary

    ica_btn = page.locator('#tabla-mediciones thead th[data-key="ica"] button')
    ica_btn.click()
    assert page.locator('#tabla-mediciones thead th[data-key="ica"]').get_attribute("aria-sort") == "ascending"
    assert "página 1 de" in page.locator("#med-page-info").inner_text()

    page.click("#med-next")
    assert "página 2 de" in page.locator("#med-page-info").inner_text()

    page.click("#med-clear")
    assert page.locator("#med-depto").input_value() == ""
    assert page.locator("#med-search").input_value() == ""
    assert "página 1 de" in page.locator("#med-page-info").inner_text()
    assert page.locator("#datos-table-summary").inner_text().strip() == initial_summary
    ctx.close()


def test_t5_dashboard_estaciones_conflicting_params_filters_radio_and_unique_ticks(
    base_url: str, browser: Browser
) -> None:
    """C2 BUG-3, BUG-4, BUG-5 + GAP-3: Conflicting params, incompatible filters, Observable radio, 16-station unique ticks."""
    ctx = browser.new_context(viewport={"width": 1440, "height": 900})
    page = ctx.new_page()

    # BUG-3: ?estacion= takes precedence over conflicting ?ciudad=
    page.goto(f"{base_url}{MOUNT_PREFIX}/estaciones/?ciudad=La%20Paz&estacion=potosi_uatf", wait_until="networkidle")
    page.wait_for_selector("#est-series-chart svg", timeout=5000)
    assert page.locator("#est-station-select").input_value() == "potosi_uatf"
    assert "UATF" in page.locator("#est-active-pill").inner_text()
    assert page.locator("#est-city-filter").input_value() == ""

    # BUG-4: Incompatible Ciudad + Red keeps dropdowns & station options strictly consistent
    page.select_option("#est-city-filter", "Sucre")
    assert page.locator("#est-station-select option").count() == 1
    page.select_option("#est-network-filter", "Red GAMLP — La Paz")
    assert page.locator("#est-city-filter").input_value() == ""
    assert page.locator("#est-network-filter").input_value() == "Red GAMLP — La Paz"
    gamlp_opts = page.locator("#est-station-select option").count()
    assert gamlp_opts == 2, f"Expected 2 GAMLP stations, got {gamlp_opts}"

    # Reverse direction: changing city to incompatible Sucre clears Red
    page.select_option("#est-city-filter", "Sucre")
    assert page.locator("#est-network-filter").input_value() == ""
    assert page.locator("#est-city-filter").input_value() == "Sucre"
    assert page.locator("#est-station-select option").count() == 1

    # Reset filters to inspect all 16 stations + Observable radio toggle
    page.select_option("#est-city-filter", "")
    assert page.locator("#est-station-select option").count() == 16

    page.select_option("#est-station-select", "lpz_garaje_municipal")
    page.wait_for_selector("#est-series-chart svg", timeout=5000)
    assert "ICA (promedio)" in (page.locator("#est-series-chart svg").text_content() or "")

    page.locator('#est-metric-control label:has-text("Máximo") input[type="radio"]').check()
    page.wait_for_function(
        "() => (document.querySelector('#est-series-chart svg')?.textContent || '').includes('ICA (máximo)')",
        timeout=5000,
    )
    page.locator('#est-metric-control label:has-text("Promedio") input[type="radio"]').check()
    page.wait_for_function(
        "() => (document.querySelector('#est-series-chart svg')?.textContent || '').includes('ICA (promedio)')",
        timeout=5000,
    )

    # BUG-5: All 16 stations have unique x-axis tick labels and zero English-only month abbreviations
    station_ids: list[str] = page.evaluate(
        "() => Array.from(document.querySelectorAll('#est-station-select option')).map(o => o.value)"
    )
    assert len(station_ids) == 16
    english_only_months = re.compile(r"\b(?:Jan|Apr|Aug|Dec)\b")

    for sid in station_ids:
        page.select_option("#est-station-select", sid)
        page.wait_for_function(
            f"() => document.getElementById('est-station-select')?.value === '{sid}' && !!document.querySelector('#est-series-chart svg')",
            timeout=5000,
        )
        ticks: list[str] = page.evaluate(
            """() => {
                const svg = document.querySelector('#est-series-chart svg');
                if (!svg) return [];
                const xAxis = svg.querySelector('g[aria-label="x-axis tick label"]');
                if (!xAxis) return [];
                return Array.from(xAxis.querySelectorAll('text'))
                    .map(t => (t.textContent || '').trim())
                    .filter(Boolean);
            }"""
        )
        assert len(ticks) >= 2, f"Station {sid} rendered fewer than 2 x-axis ticks: {ticks}"
        assert len(ticks) == len(set(ticks)), f"Station {sid} has duplicate x-axis ticks: {ticks}"
        for t in ticks:
            assert not english_only_months.search(t), f"Station {sid} has English month tick: {t!r}"

    ctx.close()


def test_t5_dashboard_territorio_cycle_lapaz_link_and_mobile_svg_bounds(
    base_url: str, browser: Browser
) -> None:
    """C2 BUG-6, BUG-8 + GAP-4: Polygon -> select -> reset cycle, La Paz table link, mobile 390x844 SVG bounds."""
    # Desktop cycle + La Paz link check
    ctx_desk = browser.new_context(viewport={"width": 1440, "height": 900})
    page = ctx_desk.new_page()
    page.goto(f"{base_url}{MOUNT_PREFIX}/territorio/", wait_until="networkidle")
    page.wait_for_selector('#ter-map svg path[data-depto="03"]', timeout=5000)

    # BUG-8: La Paz row links to ciudad=La%20Paz (not El%20Alto)
    lpz_href = page.locator('#tbody-departamentos a:has-text("La Paz")').get_attribute("href")
    assert lpz_href is not None
    assert "ciudad=La%20Paz" in lpz_href
    assert "El%20Alto" not in lpz_href

    # Polygon 03 -> Select 05 -> Reset
    page.locator('#ter-map svg path[data-depto="03"]').click()
    assert "depto=03" in page.url
    assert page.locator("#depto-select").input_value() == "03"

    page.select_option("#depto-select", "05")
    assert "depto=05" in page.url
    assert page.locator("#territorio-scope-label").inner_text().strip() == "Potosí"

    page.click("#depto-reset")
    assert "depto=" not in page.url
    assert page.locator("#depto-select").input_value() == ""
    assert page.locator("#territorio-scope-label").inner_text().strip() == "Bolivia (nacional)"
    ctx_desk.close()

    # BUG-6: Mobile 390x844 SVG text bounds on Ciudades tab and ?depto=07
    ctx_mob = browser.new_context(viewport={"width": 390, "height": 844})
    mpage = ctx_mob.new_page()

    def _assert_svg_texts_inside_bounds(label: str) -> None:
        mpage.wait_for_selector("#ter-comparison svg text", timeout=5000)
        overflow = mpage.evaluate(
            """() => {
                const svg = document.querySelector('#ter-comparison svg');
                const sr = svg.getBoundingClientRect();
                const bad = [];
                for (const t of svg.querySelectorAll('text')) {
                    const tr = t.getBoundingClientRect();
                    if (tr.width === 0 && tr.height === 0) continue;
                    if (tr.left < sr.left - 1 || tr.right > sr.right + 1) {
                        bad.push({
                            text: (t.textContent || '').trim(),
                            textLeft: Math.round(tr.left * 10) / 10,
                            textRight: Math.round(tr.right * 10) / 10,
                            svgLeft: Math.round(sr.left * 10) / 10,
                            svgRight: Math.round(sr.right * 10) / 10,
                        });
                    }
                }
                return {
                    bad,
                    pageOverflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
                };
            }"""
        )
        assert overflow["bad"] == [], f"Clipped SVG labels on {label}: {overflow['bad']}"
        assert overflow["pageOverflow"] <= 0, f"Horizontal overflow on {label}: {overflow['pageOverflow']}px"

    mpage.goto(f"{base_url}{MOUNT_PREFIX}/territorio/", wait_until="networkidle")
    mpage.click("#tab-ciudades")
    mpage.wait_for_timeout(150)
    _assert_svg_texts_inside_bounds("territorio Ciudades tab (390x844)")

    mpage.goto(f"{base_url}{MOUNT_PREFIX}/territorio/?depto=07", wait_until="networkidle")
    mpage.wait_for_timeout(150)
    _assert_svg_texts_inside_bounds("territorio ?depto=07 (390x844)")
    ctx_mob.close()


def test_t5_dashboard_station_marker_xss_popover_and_map_aria_group(
    base_url: str, browser: Browser
) -> None:
    """C2 BUG-7 + GAP-5: Station marker nav, poisoned-JSON XSS guard, mobile popover/resize, map ARIA role=group."""
    ctx = browser.new_context(viewport={"width": 1440, "height": 900})
    page = ctx.new_page()

    # BUG-7: Interactive Bolivia maps use role="group" (not role="img")
    page.goto(f"{base_url}{MOUNT_PREFIX}/", wait_until="networkidle")
    page.wait_for_selector("#resumen-map svg", timeout=5000)
    assert page.locator("#resumen-map svg").get_attribute("role") == "group"

    # Click station marker cobija_siarh -> navigates to /estaciones/?estacion=cobija_siarh
    page.locator('#resumen-map svg circle[data-estacion="cobija_siarh"]').click()
    page.wait_for_url("**/estaciones/?estacion=cobija_siarh", timeout=5000)
    page.wait_for_selector("#est-series-chart svg", timeout=5000)
    assert page.locator("#est-station-select").input_value() == "cobija_siarh"

    # Territorio map also uses role="group"
    page.goto(f"{base_url}{MOUNT_PREFIX}/territorio/", wait_until="networkidle")
    page.wait_for_selector("#ter-map svg", timeout=5000)
    assert page.locator("#ter-map svg").get_attribute("role") == "group"

    # Poisoned search-index.json XSS & javascript: URL neutralization
    poisoned = [
        {
            "tipo": "Estación",
            "titulo": "<img src=x onerror=window.__xss=1>La Paz",
            "detalle": "<script>window.__xss=2</script>Detalle",
            "href": "javascript:alert(1)",
        }
    ]
    page.route(
        "**/data/search-index.json",
        lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps(poisoned)),
    )
    page.goto(f"{base_url}{MOUNT_PREFIX}/", wait_until="networkidle")
    page.click('[commandfor="buscar-dialog"][command="show-modal"]')
    page.wait_for_selector("#buscar-results li a", timeout=5000)
    assert page.evaluate("() => Boolean(window.__xss)") is False
    assert page.locator("#buscar-results img, #buscar-results script").count() == 0
    href = page.locator("#buscar-results li a").first.get_attribute("href")
    assert href is not None and href.startswith(f"{MOUNT_PREFIX}/")
    ctx.close()

    # Mobile 390x844 popover dismiss (Escape + outside click) and 390 -> 1440 -> 390 resize
    ctx_mob = browser.new_context(viewport={"width": 390, "height": 844})
    mpage = ctx_mob.new_page()
    mpage.goto(f"{base_url}{MOUNT_PREFIX}/", wait_until="networkidle")
    mpage.wait_for_selector("#resumen-map svg", timeout=5000)

    # Confirm collapsed navbar uses popover="auto" at 390px
    assert mpage.locator(".site-header").evaluate("el => !el.classList.contains('is-wide')")
    assert mpage.locator("#site-menu").get_attribute("popover") == "auto"

    # Open popover & close with Escape
    mpage.click('button.menu-button[popovertarget="site-menu"]')
    assert mpage.locator("#site-menu").evaluate("el => el.matches(':popover-open')")
    mpage.keyboard.press("Escape")
    assert mpage.locator("#site-menu").evaluate("el => !el.matches(':popover-open')")

    # Open popover & close via outside click
    mpage.click('button.menu-button[popovertarget="site-menu"]')
    assert mpage.locator("#site-menu").evaluate("el => el.matches(':popover-open')")
    mpage.mouse.click(10, 700)
    assert mpage.locator("#site-menu").evaluate("el => !el.matches(':popover-open')")

    # Resize 390 -> 1440 -> 390 toggles .is-wide with 0 horizontal overflow
    mpage.set_viewport_size({"width": 1440, "height": 900})
    mpage.wait_for_function("() => document.querySelector('.site-header')?.classList.contains('is-wide')", timeout=5000)
    assert mpage.evaluate("() => document.documentElement.scrollWidth <= document.documentElement.clientWidth")

    mpage.set_viewport_size({"width": 390, "height": 844})
    mpage.wait_for_function("() => !document.querySelector('.site-header')?.classList.contains('is-wide')", timeout=5000)
    assert mpage.evaluate("() => document.documentElement.scrollWidth <= document.documentElement.clientWidth")
    ctx_mob.close()
