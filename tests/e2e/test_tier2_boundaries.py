"""Tier 2 Opaque-Box Boundary & Corner-Case E2E Tests (Data, ODKN & Dashboard).

Covers:
- Strict valor_ica bounds (0, 500] vs quarantine <=0 / >500 / non-numeric / null date
- Exact ICA band threshold boundaries (50, 100, 150, 200, 300, 500)
- Leading-zero INE codes ("01".."09", "020101") as strings in CSV, Parquet & DuckDB
- Bolivia WGS84 coordinate bounds
- Byte-level zero UTF-8 BOM & zero CRLF across data/ and knowledge/
- ODKN bundle size (<50 MiB), file count (<2,000), zero symlinks (disk & packed .tar.gz)
- Crosswalk spreadsheet formula-injection protection & [valid_from, valid_to) intervals
- Daily vs hourly cadence boundary
- ODKN validation & schema-index determinism/idempotency + fail-closed strict check
- MCP fail-closed error handling on unknown & path-traversal concept IDs
- Dashboard unknown query params (?depto=INEXISTENTE, XSS probe, ?estacion=INEXISTENTE)
- Daily-only station editorial notice vs hourly GAMLP diurnal chart
- Search <dialog> empty & no-match feedback + Escape close
- /datos/ empty & no-match filter + restore
- Mobile 390x844 popover menu bounds & zero horizontal overflow
"""

from __future__ import annotations

import json
import math
import re
import shutil
import tarfile
from pathlib import Path
from typing import Any, Callable

from ._helpers import (
    BOLIVIA_DEPARTMENTS,
    BOLIVIA_WGS84_BBOX,
    DATA_DIR,
    ISO_DATE_RE,
    KNOWLEDGE_DIR,
    PROCESSED_DIR,
    REPO_ROOT,
    ROUTES,
    SCRIPTS_DIR,
    VIEWPORTS,
    MountedSiteServer,
    PageTelemetry,
    check_utf8_no_bom_lf,
    classify_ica,
    collect_single_word_violations,
    discover_odkn_concepts,
    find_station_select,
    goto_and_wait,
    measure_horizontal_overflow,
    open_mobile_menu,
    open_search_dialog,
    read_csv_rows,
    require_duckdb,
    require_pyarrow,
    run_odkn_mcp_session,
    run_uv,
    snapshot_tree_hashes,
)

# ===========================================================================
# Data & ODKN Boundary Tests (12 tests)
# ===========================================================================


def test_t2_valor_ica_strict_bounds_processed_vs_quarantine() -> None:
    """Processed rows strictly satisfy `0 < valor_ica <= 500`; quarantined rows match exact reason bounds with zero overlap."""
    _, proc_rows = read_csv_rows(PROCESSED_DIR / "mediciones_calidad_aire.csv")
    _, quar_rows = read_csv_rows(PROCESSED_DIR / "mediciones_cuarentena.csv")

    proc_vals = [float(r["valor_ica"]) for r in proc_rows]
    assert all(math.isfinite(v) for v in proc_vals), "Non-finite valor_ica in processed CSV"
    assert min(proc_vals) > 0.0, f"Found non-positive valor_ica in processed CSV: {min(proc_vals)}"
    assert max(proc_vals) <= 500.0, f"Found valor_ica > 500 in processed CSV: {max(proc_vals)}"

    proc_keys = {
        (r["fecha_hora_registro"], r["lugar_nombre_crudo"], f"{float(r['valor_ica']):.6f}")
        for r in proc_rows
    }

    for idx, q in enumerate(quar_rows):
        motivo = q["motivo_cuarentena"]
        raw_ica = q["valor_ica_crudo"].strip()
        if motivo == "valor_ica_no_positivo":
            assert float(raw_ica) <= 0.0, f"Quarantine row {idx + 2} expected <=0, got {raw_ica!r}"
        elif motivo == "valor_ica_mayor_500":
            assert float(raw_ica) > 500.0, f"Quarantine row {idx + 2} expected >500, got {raw_ica!r}"
        elif motivo == "valor_ica_no_numerico":
            is_num = True
            try:
                val = float(raw_ica)
                if not math.isfinite(val):
                    is_num = False
            except ValueError:
                is_num = False
            assert not is_num, f"Quarantine row {idx + 2} marked non-numeric but parsed as {raw_ica!r}"
        elif motivo == "fecha_invalida_o_nula":
            assert not ISO_DATE_RE.match(q["fecha_hora_registro_crudo"][:10]), (
                f"Quarantine row {idx + 2} marked invalid date but has {q['fecha_hora_registro_crudo']!r}"
            )

        if raw_ica:
            try:
                q_key = (q["fecha_hora_registro_crudo"], q["lugar_nombre_crudo"], f"{float(raw_ica):.6f}")
                assert q_key not in proc_keys, f"Double-counted row found in both processed and quarantine: {q_key}"
            except ValueError:
                pass


def test_t2_ica_threshold_boundary_classification_precision() -> None:
    """Exact integer boundaries (50, 100, 150, 200, 300, 500) classify without off-by-one errors."""
    _, rows = read_csv_rows(PROCESSED_DIR / "mediciones_calidad_aire.csv")
    boundaries = (50.0, 100.0, 150.0, 200.0, 300.0, 500.0)
    checked_near_boundary = 0
    for r in rows:
        v = float(r["valor_ica"])
        if any(abs(v - b) <= 1.0 for b in boundaries):
            checked_near_boundary += 1
        exp_code, exp_label = classify_ica(v)
        assert r["nivel_ica_codigo"] == exp_code and r["nivel_ica"] == exp_label, (
            f"Boundary misclassification at valor_ica={v}: got ({r['nivel_ica_codigo']}, {r['nivel_ica']}), "
            f"expected ({exp_code}, {exp_label})"
        )
    assert checked_near_boundary >= 10, (
        f"Expected >=10 real rows near ICA threshold boundaries, found {checked_near_boundary}"
    )


def test_t2_leading_zero_ine_codes_preserved_in_csv_parquet_and_duckdb() -> None:
    """Leading-zero INE codes (`01`..`09`, `020101`) remain strings across CSV, Parquet, and DuckDB."""
    pa, pq = require_pyarrow()
    duckdb = require_duckdb()

    csv_path = PROCESSED_DIR / "mediciones_calidad_aire.csv"
    pq_path = PROCESSED_DIR / "mediciones_calidad_aire.parquet"
    depto_re = re.compile(r"^0[1-9]$")
    muni_re = re.compile(r"^0[1-9]\d{4}$")

    # 1. CSV raw string preservation
    _, rows = read_csv_rows(csv_path)
    csv_deptos = {r["codigo_ine_depto"] for r in rows}
    csv_munis = {r["codigo_ine_muni"] for r in rows}
    assert all(depto_re.match(c) for c in csv_deptos), f"CSV depto codes lost leading zero: {csv_deptos}"
    assert all(muni_re.match(c) for c in csv_munis), f"CSV muni codes lost leading zero: {csv_munis}"
    assert "020101" in csv_munis and "01" in csv_deptos and "09" in csv_deptos

    # 2. Parquet Arrow string schema preservation
    table = pq.read_table(pq_path)
    is_string_view = getattr(pa.types, "is_string_view", lambda _dtype: False)
    for col in ("codigo_ine_depto", "codigo_ine_muni"):
        dtype = table.schema.field(col).type
        assert (
            pa.types.is_string(dtype)
            or pa.types.is_large_string(dtype)
            or is_string_view(dtype)
        ), f"Parquet column {col} must be string, got {dtype}"
    pq_deptos = set(table.column("codigo_ine_depto").to_pylist())
    pq_munis = set(table.column("codigo_ine_muni").to_pylist())
    assert pq_deptos == csv_deptos and pq_munis == csv_munis

    # 3. DuckDB query on bundle CSV (all_varchar=true) and Parquet
    bundle_csv = KNOWLEDGE_DIR / "datasets" / "data" / "mediciones_calidad_aire.csv"
    assert bundle_csv.is_file(), f"Missing bundle CSV: {bundle_csv}"
    con = duckdb.connect(":memory:")
    try:
        duck_csv = con.execute(
            f"SELECT DISTINCT codigo_ine_depto, codigo_ine_muni "
            f"FROM read_csv('{bundle_csv.as_posix()}', all_varchar=true)"
        ).fetchall()
        duck_pq = con.execute(
            f"SELECT DISTINCT codigo_ine_depto, codigo_ine_muni "
            f"FROM read_parquet('{pq_path.as_posix()}')"
        ).fetchall()
    finally:
        con.close()

    assert {d for d, _ in duck_csv} == set(BOLIVIA_DEPARTMENTS.keys())
    assert all(isinstance(d, str) and depto_re.match(d) for d, _ in duck_csv)
    assert all(isinstance(m, str) and muni_re.match(m) for _, m in duck_csv)
    assert set(duck_csv) == set(duck_pq)


def test_t2_coordinates_within_bolivia_wgs84_bbox() -> None:
    """All station and measurement WGS84 coordinates lie strictly within Bolivia's bounding box."""
    for fname in ("mediciones_calidad_aire.csv", "estaciones_calidad_aire.csv"):
        _, rows = read_csv_rows(PROCESSED_DIR / fname)
        assert rows, f"Empty file: {fname}"
        for idx, r in enumerate(rows):
            lat = float(r["latitude"])
            lon = float(r["longitude"])
            assert BOLIVIA_WGS84_BBOX["lat_min"] <= lat <= BOLIVIA_WGS84_BBOX["lat_max"], (
                f"{fname} row {idx + 2} latitude {lat} outside Bolivia WGS84 bbox"
            )
            assert BOLIVIA_WGS84_BBOX["lon_min"] <= lon <= BOLIVIA_WGS84_BBOX["lon_max"], (
                f"{fname} row {idx + 2} longitude {lon} outside Bolivia WGS84 bbox"
            )


def test_t2_zero_utf8_bom_and_zero_crlf_across_all_csvs_and_knowledge() -> None:
    """Zero UTF-8 BOM and zero CR/CRLF bytes across ALL `data/` text files and ALL `knowledge/` files."""
    text_exts = {".csv", ".json", ".md", ".yaml", ".yml"}
    checked = 0
    for root in (DATA_DIR, KNOWLEDGE_DIR):
        assert root.is_dir(), f"Missing directory: {root}"
        for p in sorted(root.rglob("*")):
            if p.is_file() and p.suffix.lower() in text_exts:
                check_utf8_no_bom_lf(p)
                checked += 1
    assert checked >= 20, f"Expected >=20 text/data files across data/ and knowledge/, checked {checked}"


def test_t2_odkn_bundle_size_file_count_and_no_symlinks(tmp_path: Path) -> None:
    """`knowledge/` and its packed `.tar.gz` obey ODKN hard limits (<50 MiB, <2,000 files, zero symlinks)."""
    max_bytes = 50 * 1024 * 1024
    max_files = 2000

    total_bytes = 0
    total_files = 0
    for p in KNOWLEDGE_DIR.rglob("*"):
        assert not p.is_symlink(), f"Forbidden symlink inside ODKN bundle: {p}"
        if p.is_file():
            total_files += 1
            total_bytes += p.stat().st_size

    assert 0 < total_files < max_files, f"Bundle file count out of bounds: {total_files}"
    assert 0 < total_bytes < max_bytes, f"Bundle uncompressed bytes out of bounds: {total_bytes}"

    tarball = tmp_path / "bundle_bounds.tar.gz"
    proc = run_uv(["odkn", "pack", str(KNOWLEDGE_DIR), "-o", str(tarball)])
    assert proc.returncode == 0, f"odkn pack failed: {proc.stderr}"
    assert 0 < tarball.stat().st_size < max_bytes
    with tarfile.open(tarball, "r:gz") as tf:
        members = tf.getmembers()
        assert 0 < len(members) < max_files
        assert not any(m.issym() or m.islnk() for m in members), (
            "Packed ODKN tarball must not contain symlinks or hardlinks"
        )


def test_t2_crosswalk_csvs_free_of_spreadsheet_formula_injection_and_interval_overlaps() -> None:
    """Crosswalk CSVs have zero formula-injection cells (`=,+,-,@`) and valid half-open `[valid_from, valid_to)` intervals."""
    cw_csvs = sorted((KNOWLEDGE_DIR / "crosswalks" / "data").glob("*.csv"))
    assert len(cw_csvs) >= 3, f"Expected >=3 crosswalk CSVs, found {len(cw_csvs)}"

    formula_prefixes = ("=", "+", "@", "\t", "\r")
    for csv_path in cw_csvs:
        headers, rows = read_csv_rows(csv_path)
        for row_idx, r in enumerate(rows):
            for col, val in r.items():
                if not val:
                    continue
                assert not val.startswith(formula_prefixes), (
                    f"Formula-injection risk in {csv_path.name} row {row_idx + 2} col {col!r}: {val!r}"
                )
                if val.startswith("-"):
                    try:
                        float(val)
                    except ValueError:
                        raise AssertionError(
                            f"Non-numeric leading '-' in {csv_path.name} row {row_idx + 2} col {col!r}: {val!r}"
                        )
            vf = r.get("valid_from", "").strip()
            vt = r.get("valid_to", "").strip()
            assert ISO_DATE_RE.match(vf), f"Invalid valid_from in {csv_path.name}: {vf!r}"
            if vt:
                assert ISO_DATE_RE.match(vt), f"Invalid valid_to in {csv_path.name}: {vt!r}"
                assert vf < vt, f"Half-open interval requires valid_from < valid_to: {vf} vs {vt}"
            if r.get("cardinality", "").strip() == "1:0":
                assert r.get("target_code", "").strip() == "", "1:0 crosswalk row must have empty target_code"
                if "rule_ref" in headers and r.get("rule_ref", "").strip():
                    ref = r["rule_ref"].strip().lstrip("/")
                    assert (KNOWLEDGE_DIR / ref).is_file(), f"1:0 crosswalk rule_ref not found: {ref}"


def test_t2_daily_vs_hourly_cadence_boundary() -> None:
    """GAMLP La Paz records are strictly hourly (`tiene_hora=true`, >=20 distinct hours); SIARH/Potosí are strictly daily."""
    _, rows = read_csv_rows(PROCESSED_DIR / "mediciones_calidad_aire.csv")
    gamlp_hours: set[int] = set()
    daily_count = 0

    for r in rows:
        src = r["fuente_codigo"]
        tiene_hora = r["tiene_hora"].lower() == "true"
        freq = r["frecuencia_medicion"]
        if src == "gamlp_lapaz":
            assert freq == "horaria" and tiene_hora is True, (
                f"GAMLP row must be horaria/tiene_hora=true: {r['registro_id']}"
            )
            gamlp_hours.add(int(r["hora"]))
        else:
            assert freq == "diaria" and tiene_hora is False, (
                f"SIARH/Potosí row ({src}) must be diaria/tiene_hora=false: {r['registro_id']}"
            )
            daily_count += 1

    assert len(gamlp_hours) >= 20, (
        f"Expected GAMLP hourly readings across >=20 distinct hours of day, got {sorted(gamlp_hours)}"
    )
    assert daily_count >= 10000, f"Expected >=10,000 daily SIARH+Potosí rows, got {daily_count}"


def test_t2_odkn_validate_and_schema_index_idempotency() -> None:
    """Repeated `odkn validate` and `odkn schema-index --stdout` are byte-identical and mutate zero files."""
    before = snapshot_tree_hashes(KNOWLEDGE_DIR)

    v1 = run_uv(["odkn", "validate", "--check-crosswalk", "--strict", "--json", str(KNOWLEDGE_DIR)])
    v2 = run_uv(["odkn", "validate", "--check-crosswalk", "--strict", "--json", str(KNOWLEDGE_DIR)])
    assert v1.returncode == 0 and v2.returncode == 0
    assert json.loads(v1.stdout) == [] and v1.stdout == v2.stdout

    s1 = run_uv(["odkn", "schema-index", "--stdout", str(KNOWLEDGE_DIR)])
    s2 = run_uv(["odkn", "schema-index", "--stdout", str(KNOWLEDGE_DIR)])
    assert s1.returncode == 0 and s2.returncode == 0
    assert s1.stdout == s2.stdout and len(s1.stdout.strip()) > 50

    after = snapshot_tree_hashes(KNOWLEDGE_DIR)
    assert after == before, "Read-only odkn validate/schema-index unexpectedly modified knowledge/"


def test_t2_mcp_fail_closed_on_unknown_and_traversal_concept_ids() -> None:
    """`odkn mcp serve` returns clean JSON-RPC errors on missing & path-traversal IDs and stays healthy."""
    responses = run_odkn_mcp_session(
        KNOWLEDGE_DIR,
        [
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2024-11-05",
                    "clientInfo": {"name": "e2e-boundary", "version": "1.0"},
                },
            },
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {
                    "name": "get_concept",
                    "arguments": {"concept_id": "datasets/does_not_exist"},
                },
            },
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "get_concept",
                    "arguments": {"concept_id": "../../etc/passwd"},
                },
            },
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {"name": "list_concepts", "arguments": {}},
            },
        ],
    )
    assert "result" in responses[0]
    assert "error" in responses[1], f"Unknown concept_id must return JSON-RPC error: {responses[1]}"
    assert "error" in responses[2], f"Path traversal concept_id must return JSON-RPC error: {responses[2]}"
    assert "result" in responses[3] and len(responses[3]["result"].get("concepts", [])) >= 10, (
        f"MCP session should remain healthy after error calls: {responses[3]}"
    )


def test_t2_plane2_access_relative_refs_and_max_bytes_bounds() -> None:
    """All Plane 2 `.access.json` descriptors keep `max_bytes_hint >= actual_file_size` and relative refs."""
    access_files = sorted((KNOWLEDGE_DIR / ".odkn" / "access").rglob("*.access.json"))
    assert len(access_files) >= 6, f"Expected >=6 access descriptors, found {len(access_files)}"
    for af in access_files:
        doc = json.loads(check_utf8_no_bom_lf(af))
        for res in doc.get("resources", []):
            dist_ref = str(res["distribution_ref"])
            assert not dist_ref.startswith("/") and ".." not in Path(dist_ref).parts
            disk_file = KNOWLEDGE_DIR / dist_ref
            assert disk_file.is_file()
            assert int(res["max_bytes_hint"]) >= disk_file.stat().st_size, (
                f"{af.name} max_bytes_hint ({res['max_bytes_hint']}) smaller than disk file "
                f"({disk_file.stat().st_size})"
            )


def test_t2_validate_okf_strict_rejects_corrupted_bundle_in_temp_copy(tmp_path: Path) -> None:
    """Fail-closed boundary: `scripts/validate_okf.py --strict` rejects a temp bundle with broken YAML."""
    corrupt_dir = tmp_path / "corrupt_knowledge"
    shutil.copytree(KNOWLEDGE_DIR, corrupt_dir)
    root_idx = corrupt_dir / "index.md"
    # Inject invalid okf_version float and broken TLP
    text = root_idx.read_text(encoding="utf-8")
    mutated = text.replace('okf_version: "0.3"', "okf_version: 999")
    if mutated == text:
        mutated = "---\ninvalid_root: true\n---\n# Broken\n"
    root_idx.write_text(mutated, encoding="utf-8")

    proc = run_uv(
        ["python", str(SCRIPTS_DIR / "validate_okf.py"), "--strict", "--json", str(corrupt_dir)]
    )
    assert proc.returncode != 0, (
        f"validate_okf.py --strict MUST fail closed on corrupted index.md, but exited 0!\n{proc.stdout}"
    )


# ===========================================================================
# Dashboard Boundary & Corner-Case Tests (6 tests)
# ===========================================================================


def test_t2_dashboard_unknown_depto_query_param(
    dashboard_server: MountedSiteServer,
    open_tracked_page: Callable[..., tuple[Any, PageTelemetry]],
) -> None:
    """`/territorio/` handles unknown and XSS-probe `?depto=` query params gracefully with zero errors."""
    page, telemetry = open_tracked_page(viewport=VIEWPORTS["desktop"])
    for query in ("?depto=INEXISTENTE", "?depto=99", "?depto=%3Cscript%3Ealert(1)%3C/script%3E"):
        goto_and_wait(page, dashboard_server.url_for(f"territorio/{query}"))
        body_text = page.evaluate("() => document.body.innerText.trim()")
        assert len(body_text) > 50, f"Blank screen rendered for /territorio/{query}"
        injected = page.evaluate(
            "() => Array.from(document.querySelectorAll('script')).some(s => (s.textContent || '').includes('alert(1)'))"
        )
        assert not injected, f"XSS payload injected into DOM for /territorio/{query}"
        assert collect_single_word_violations(page) == []
    telemetry.assert_clean()


def test_t2_dashboard_unknown_estacion_query_param(
    dashboard_server: MountedSiteServer,
    open_tracked_page: Callable[..., tuple[Any, PageTelemetry]],
) -> None:
    """`/estaciones/` handles unknown `?estacion=INEXISTENTE` and `?ciudad=INEXISTENTE` cleanly."""
    page, telemetry = open_tracked_page(viewport=VIEWPORTS["desktop"])
    for query in ("?estacion=INEXISTENTE", "?ciudad=INEXISTENTE"):
        goto_and_wait(page, dashboard_server.url_for(f"estaciones/{query}"))
        body_text = page.evaluate("() => document.body.innerText.trim()")
        assert len(body_text) > 50, f"Blank screen rendered for /estaciones/{query}"
        assert collect_single_word_violations(page) == []
    telemetry.assert_clean()


def test_t2_dashboard_daily_only_station_editorial_notice(
    dashboard_server: MountedSiteServer,
    open_tracked_page: Callable[..., tuple[Any, PageTelemetry]],
) -> None:
    """Daily-only stations display an editorial Spanish notice in `Horario`; hourly GAMLP stations render an SVG chart."""
    page, telemetry = open_tracked_page(viewport=VIEWPORTS["desktop"])
    goto_and_wait(page, dashboard_server.url_for("estaciones/"))

    select_el = find_station_select(page)

    options: list[dict[str, str]] = select_el.evaluate(
        "el => Array.from(el.options).map(o => ({ value: o.value, text: (o.textContent || '').trim() }))"
    )
    hourly_opt = next(
        (o for o in options if "garaje" in o["text"].lower() or "pinos" in o["text"].lower()),
        None,
    )
    daily_opt = next(
        (
            o
            for o in options
            if any(k in o["text"].lower() for k in ("potos", "cochabamba", "sucre", "siarh", "cota cota"))
        ),
        None,
    )
    assert hourly_opt is not None, f"Could not find hourly GAMLP station option in {options}"
    assert daily_opt is not None, f"Could not find daily-only station option in {options}"

    def _activate_horario_tab_if_present() -> None:
        tabs = page.locator('main [role="tab"]')
        for idx in range(tabs.count()):
            tab = tabs.nth(idx)
            txt = (tab.inner_text() or "").strip()
            if re.search(r"(?:horario|diurno|ciclo|horas)", txt, re.I):
                if tab.get_attribute("aria-selected") != "true":
                    tab.click()
                break

    def _inspect_horario_section() -> dict[str, Any]:
        return page.evaluate(
            """() => {
                const re = /(?:horario|diurno|ciclo|horas)/i;
                let container = null;
                const h = Array.from(document.querySelectorAll('main h2, main h3'))
                    .find(el => re.test((el.innerText || el.textContent || '').trim()));
                if (h) {
                    container = h.closest('section, article') || h.parentElement;
                } else {
                    const tab = Array.from(document.querySelectorAll('main [role="tab"]'))
                        .find(el => re.test((el.innerText || el.textContent || '').trim()));
                    if (tab) {
                        const ctrl = tab.getAttribute('aria-controls');
                        container = (ctrl && document.getElementById(ctrl))
                            || tab.closest('section, article')
                            || tab.parentElement;
                    }
                }
                if (!container) return { found: false };
                const svgs = Array.from(container.querySelectorAll('svg')).map(s => {
                    const r = s.getBoundingClientRect();
                    return { width: r.width, height: r.height };
                });
                return {
                    found: true,
                    text: (container.innerText || container.textContent || '').trim(),
                    svgs,
                };
            }"""
        )

    # 1. Select hourly GAMLP station -> expects SVG diurnal chart
    select_el.select_option(hourly_opt["value"])
    _activate_horario_tab_if_present()
    page.wait_for_function(
        """() => {
            const re = /(?:horario|diurno|ciclo|horas)/i;
            let c = null;
            const h = Array.from(document.querySelectorAll('main h2, main h3'))
                .find(el => re.test((el.innerText || el.textContent || '').trim()));
            if (h) {
                c = h.closest('section, article') || h.parentElement;
            } else {
                const tab = Array.from(document.querySelectorAll('main [role="tab"]'))
                    .find(el => re.test((el.innerText || el.textContent || '').trim()));
                if (tab) {
                    const ctrl = tab.getAttribute('aria-controls');
                    c = (ctrl && document.getElementById(ctrl))
                        || tab.closest('section, article')
                        || tab.parentElement;
                }
            }
            if (!c) return false;
            return Array.from(c.querySelectorAll('svg')).some(s => s.getBoundingClientRect().width > 100);
        }""",
        timeout=8000,
    )
    hourly_info = _inspect_horario_section()
    assert hourly_info.get("found") and any(s["width"] > 100 for s in hourly_info["svgs"]), (
        f"Hourly station ({hourly_opt['text']}) did not render Horario/diurnal SVG chart: {hourly_info}"
    )

    # 2. Switch to daily-only station -> expects editorial Spanish notice instead of fake midnight spike
    select_el.select_option(daily_opt["value"])
    _activate_horario_tab_if_present()
    page.wait_for_function(
        """() => {
            const re = /(?:horario|diurno|ciclo|horas)/i;
            let c = null;
            const h = Array.from(document.querySelectorAll('main h2, main h3'))
                .find(el => re.test((el.innerText || el.textContent || '').trim()));
            if (h) {
                c = h.closest('section, article') || h.parentElement;
            } else {
                const tab = Array.from(document.querySelectorAll('main [role="tab"]'))
                    .find(el => re.test((el.innerText || el.textContent || '').trim()));
                if (tab) {
                    const ctrl = tab.getAttribute('aria-controls');
                    c = (ctrl && document.getElementById(ctrl))
                        || tab.closest('section, article')
                        || tab.parentElement;
                }
            }
            if (!c) return false;
            return /diari[ao]|continua|no disponible|un valor|consolidado|sin desglose/i.test(c.innerText || '');
        }""",
        timeout=8000,
    )
    daily_info = _inspect_horario_section()
    assert re.search(
        r"diari[ao]|continua|no disponible|un valor|consolidado|sin desglose",
        daily_info.get("text", ""),
        re.I,
    ), f"Daily-only station ({daily_opt['text']}) missing editorial notice in Horario/diurnal section: {daily_info}"
    telemetry.assert_clean()


def test_t2_dashboard_search_dialog_empty_and_no_match(
    dashboard_server: MountedSiteServer,
    open_tracked_page: Callable[..., tuple[Any, PageTelemetry]],
) -> None:
    """Search `<dialog>` handles empty, whitespace, and no-match queries gracefully and closes via Escape."""
    page, telemetry = open_tracked_page(viewport=VIEWPORTS["desktop"])
    goto_and_wait(page, dashboard_server.url_for(""))

    dialog = open_search_dialog(page)
    search_input = dialog.locator('input[type="search"], input[type="text"], input:not([type])').first
    assert search_input.is_visible(), "Search input inside <dialog> is not visible"

    # Empty and whitespace queries
    search_input.fill("")
    search_input.fill("   ")

    # Non-matching query
    search_input.fill("ZZZ_INEXISTENTE_99999")
    page.wait_for_function(
        """() => {
            const dlg = document.querySelector('dialog[open]');
            if (!dlg) return false;
            const links = dlg.querySelectorAll('a[href]');
            const txt = dlg.innerText || '';
            return links.length === 0 && /sin (coincidencias|resultados)|no se encontr/i.test(txt);
        }""",
        timeout=5000,
    )
    assert dialog.locator("a[href]").count() == 0, "No-match query unexpectedly showed result links"

    # Escape closes <dialog>
    page.keyboard.press("Escape")
    page.wait_for_function("() => !document.querySelector('dialog[open]')", timeout=5000)
    telemetry.assert_clean()


def test_t2_dashboard_datos_empty_and_no_match_filter(
    dashboard_server: MountedSiteServer,
    open_tracked_page: Callable[..., tuple[Any, PageTelemetry]],
) -> None:
    """Filtering `/datos/` with a non-matching term renders empty-state cleanly, and clearing restores rows."""
    page, telemetry = open_tracked_page(viewport=VIEWPORTS["desktop"])
    goto_and_wait(page, dashboard_server.url_for("datos/"))

    filter_input = page.locator(
        'main input[type="search"], main input[type="text"], main input:not([type])'
    ).first
    assert filter_input.is_visible(), "No table filter input found on /datos/"
    _active_table_js = """(() => {
        const t = Array.from(document.querySelectorAll('main table'))
            .find(el => !el.closest('[hidden]') && window.getComputedStyle(el).display !== 'none');
        return t ? Array.from(t.querySelectorAll('tbody tr')) : [];
    })()"""

    initial_rows: int = page.evaluate(f"() => ({_active_table_js}).length")
    assert initial_rows >= 1

    filter_input.fill("ZZZ_SIN_DATOS_99999")
    page.wait_for_function(
        f"""() => {{
            const rows = {_active_table_js};
            if (rows.length === 0) return true;
            if (rows.length === 1) {{
                return /sin (registros|resultados|coincidencias)|no se encontr/i.test(rows[0].innerText || '');
            }}
            return false;
        }}""",
        timeout=5000,
    )

    expected_min_rows = min(initial_rows, 2)
    filter_input.fill("")
    page.wait_for_function(
        f"""(minRows) => {{
            const rows = {_active_table_js};
            if (rows.length < minRows) return false;
            const emptyRe = /sin (registros|resultados|coincidencias)|no se encontr/i;
            if (rows.length === 1 && emptyRe.test(rows[0].innerText || '')) return false;
            return rows.some(r => (r.innerText || '').trim().length > 0 && !emptyRe.test(r.innerText || ''));
        }}""",
        arg=expected_min_rows,
        timeout=5000,
    )
    restored_state: dict[str, Any] = page.evaluate(
        f"""() => {{
            const rows = {_active_table_js};
            return {{
                count: rows.length,
                text: rows.map(r => (r.innerText || '').trim()).join('\\n'),
            }};
        }}"""
    )
    restored_rows = int(restored_state["count"])
    restored_text = str(restored_state["text"])
    assert restored_rows >= expected_min_rows, (
        f"Clearing filter on /datos/ restored only {restored_rows} rows (expected >= {expected_min_rows})"
    )
    assert not re.search(
        r"sin (registros|resultados|coincidencias)|no se encontr",
        restored_text,
        re.I,
    ), f"Clearing filter on /datos/ still renders empty-state message: {restored_text!r}"
    telemetry.assert_clean()


def test_t2_dashboard_mobile_390x844_popover_and_overflow_boundary(
    dashboard_server: MountedSiteServer,
    open_tracked_page: Callable[..., tuple[Any, PageTelemetry]],
) -> None:
    """At 390x844 mobile viewport, popover menu shows all 4 links inside 0..390px and zero overflow occurs."""
    page, telemetry = open_tracked_page(viewport=VIEWPORTS["mobile"])
    goto_and_wait(page, dashboard_server.url_for(""))

    ov_initial = measure_horizontal_overflow(page)
    assert ov_initial["docScrollWidth"] <= ov_initial["docClientWidth"] + 1, ov_initial

    links = open_mobile_menu(page)
    link_boxes = links.evaluate_all(
        """els => els.map(a => {
            const r = a.getBoundingClientRect();
            return {
                text: (a.innerText || a.textContent || '').trim(),
                left: r.left,
                right: r.right,
                width: r.width,
                height: r.height,
            };
        }).filter(x => x.width > 0 && x.height > 0)"""
    )
    texts = [b["text"] for b in link_boxes]
    for expected in ROUTES.keys():
        assert expected in texts, f"Mobile menu missing route link {expected!r}; found {texts}"
    for box in link_boxes:
        assert box["left"] >= -1 and box["right"] <= 391, (
            f"Mobile menu link overflows 390px viewport bounds: {box}"
        )

    # Navigate to Territorio via mobile menu link
    links.filter(has_text="Territorio").first.click()
    page.wait_for_url("**/territorio/**", timeout=10000)
    page.locator("h1").first.wait_for(state="visible", timeout=10000)
    ov_after = measure_horizontal_overflow(page)
    assert ov_after["docScrollWidth"] <= ov_after["docClientWidth"] + 1, ov_after
    telemetry.assert_clean()
