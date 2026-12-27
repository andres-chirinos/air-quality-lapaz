"""Tier 4 Opaque-Box Real-World End-to-End Scenarios (S1–S7).

Exercises full multi-step user, researcher, DataMesh consumer, analyst, mobile,
maintainer, and offline GitHub Pages deployment journeys across the entire system:
- S1: Citizen Air Quality Investigation (La Paz: Resumen -> Territorio -> Estaciones hourly vs daily)
- S2: Researcher Discovery, ICA Semantics & Open Data Download (Ctrl+K search -> badges -> CSV/Parquet)
- S3: Offline DataMesh Consumer (`odkn pack` -> `odkn verify --all` -> multi-turn NDJSON `odkn mcp serve`)
- S4: Data Analyst Executing Every Sanctioned DuckDB Attested Computation + Crosswalk Join
- S5: Mobile User Full-Site Flow at 390x844 (popover nav, tabs, filter, double-click sort toggle, dialog)
- S6: Maintainer Running `scripts/merge_datasets.py` in Isolated Workspace with Decoys & Outliers
- S7: Full Offline GitHub Pages Deployment Simulation (`dashboard/dist/` + `knowledge/` + `.nojekyll`)
"""

from __future__ import annotations

import csv
import io
import json
import math
import re
import shutil
import tarfile
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable

from ._helpers import (
    BOLIVIA_DEPARTMENTS,
    DASHBOARD_DIST_DIR,
    DATA_DIR,
    FORBIDDEN_NEON_HEX,
    INSUFFICIENT_DATA_OBS,
    KNOWLEDGE_DIR,
    MOUNT_PREFIX,
    PROCESSED_DIR,
    RAW_MMAYA_TYPO_FUENTE,
    REF_INE_DPA_DIR,
    REPO_ROOT,
    REQUIRED_CONSOLIDATED_COLS,
    ROUTES,
    SCRIPTS_DIR,
    VIEWPORTS,
    MountedSiteServer,
    PageTelemetry,
    as_list,
    assert_csv_parquet_parity,
    check_utf8_no_bom_lf,
    collect_forbidden_jargon_violations,
    collect_single_word_violations,
    discover_odkn_concepts,
    execute_computation_sql,
    extract_active_main_context,
    extract_computation_sql,
    find_station_select,
    goto_and_wait,
    hex_to_rgb_str,
    measure_horizontal_overflow,
    open_mobile_menu,
    open_search_dialog,
    parse_yaml_strict,
    read_csv_rows,
    require_duckdb,
    require_pyarrow,
    run_odkn_mcp_session,
    run_uv,
    snapshot_tree_hashes,
    wait_for_page_hydration,
)

# ===========================================================================
# Scenario S1 — Citizen Air Quality Investigation (La Paz)
# ===========================================================================


def test_s1_citizen_lapaz_overview_to_stations(
    dashboard_server: MountedSiteServer,
    open_tracked_page: Callable[..., tuple[Any, PageTelemetry]],
) -> None:
    """S1: Citizen inspects Resumen -> activates La Paz on Bolivia SVG map -> Territorio -> 3 La Paz stations."""
    page, telemetry = open_tracked_page(viewport=VIEWPORTS["desktop"])

    # 1. Land on Resumen
    goto_and_wait(page, dashboard_server.url_for(""), wait_for_svg=True)
    assert page.locator("header a", has_text="Aire Bolivia").first.is_visible()
    assert " ".join(page.locator("h1").first.inner_text().split()) == "Resumen"
    assert collect_single_word_violations(page) == []
    assert collect_forbidden_jargon_violations(page) == []
    assert measure_horizontal_overflow(page)["overflowPx"] <= 1

    # 2. Activate La Paz on offline Bolivia SVG map (resilient priority order)
    lp_selectors = [
        'main svg [data-depto="02"]',
        'main svg [aria-label*="La Paz" i]',
        'main svg [data-departamento*="La Paz" i]',
        'main a[href*="depto=02"]',
    ]
    clicked_map = False
    for sel in lp_selectors:
        loc = page.locator(sel).first
        if loc.count() > 0 and loc.is_visible():
            loc.click()
            clicked_map = True
            break
    assert clicked_map, "Could not locate interactive La Paz department element on Bolivia SVG map"

    # Wait for either direct navigation to /territorio/ or a visible summary deep-link anchor (no silent bypass!)
    page.wait_for_function(
        """() => {
            if (window.location.href.includes('/territorio/')) return true;
            const links = Array.from(document.querySelectorAll('main a[href*="territorio"][href*="02"]'));
            return links.some(a => {
                const r = a.getBoundingClientRect();
                return r.width > 0 && r.height > 0;
            });
        }""",
        timeout=3000,
    )
    if "/territorio/" not in page.url:
        deep_link = page.locator('main a[href*="territorio"][href*="02"]').first
        assert deep_link.count() > 0 and deep_link.is_visible(), (
            "Clicking La Paz on Bolivia SVG map neither navigated to /territorio/ "
            "nor revealed a visible deep-link anchor to /territorio/?depto=02"
        )
        deep_link.click()
        page.wait_for_url("**/territorio/**", timeout=10000)
    wait_for_page_hydration(page)

    # 3. Verify Territorio filtered to La Paz (active non-<select> content + filtered table + selected option)
    assert " ".join(page.locator("h1").first.inner_text().split()) == "Territorio"
    terr_ctx = extract_active_main_context(page)
    terr_text = terr_ctx["visibleTextExclSelect"]
    assert "La Paz" in terr_text and "El Alto" in terr_text, (
        f"Territorio La Paz view must display La Paz and El Alto in active visible content "
        f"(excl. <select>); got {terr_text[:300]!r}"
    )
    assert any(
        re.search(r"La Paz", opt["text"], re.I) or opt["value"] == "02"
        for opt in terr_ctx["selectedOptions"]
    ), f"Expected selected <select> option on Territorio La Paz view; got {terr_ctx['selectedOptions']}"
    assert terr_ctx["activeTables"] and terr_ctx["activeTables"][0], (
        "Expected active visible table rows on Territorio La Paz view"
    )
    assert all(re.search(r"La Paz", row, re.I) for row in terr_ctx["activeTables"][0]), (
        f"Expected active visible table on Territorio La Paz view to be filtered to La Paz; "
        f"rows={terr_ctx['activeTables'][0]}"
    )
    assert collect_single_word_violations(page) == []
    assert collect_forbidden_jargon_violations(page) == []

    # 4. Navigate to Estaciones via top nav or deep link
    page.locator('header nav a', has_text="Estaciones").first.click()
    page.wait_for_url("**/estaciones/**", timeout=10000)
    wait_for_page_hydration(page, require_select_options=True)
    assert " ".join(page.locator("h1").first.inner_text().split()) == "Estaciones"

    # 5. Inspect 3 disambiguated La Paz stations in selector
    select_el = find_station_select(page)
    options: list[dict[str, str]] = select_el.evaluate(
        "el => Array.from(el.options).map(o => ({ value: o.value, text: (o.textContent || '').trim() }))"
    )
    lp_opts = [
        o
        for o in options
        if "la paz" in o["text"].lower() or "garaje" in o["text"].lower() or "pinos" in o["text"].lower()
    ]
    assert len(lp_opts) >= 3, f"Expected 3 disambiguated La Paz stations, found: {lp_opts}"

    hourly_lp = next((o for o in lp_opts if "garaje" in o["text"].lower() or "pinos" in o["text"].lower()), None)
    daily_opt = next(
        (
            o
            for o in options
            if any(k in o["text"].lower() for k in ("siarh", "cota cota", "potos"))
            and "garaje" not in o["text"].lower()
            and "pinos" not in o["text"].lower()
        ),
        None,
    )
    assert hourly_lp is not None and daily_opt is not None

    def _activate_horario_tab_if_present() -> None:
        tabs = page.locator('main [role="tab"]')
        for idx in range(tabs.count()):
            tab = tabs.nth(idx)
            txt = (tab.inner_text() or "").strip()
            if re.search(r"(?:horario|diurno|ciclo|horas)", txt, re.I):
                if tab.get_attribute("aria-selected") != "true":
                    tab.click()
                break

    # 6. Select hourly GAMLP station -> Horario/diurnal section renders SVG chart
    select_el.select_option(hourly_lp["value"])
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

    # 7. Switch to daily-only station -> Horario/diurnal section renders editorial notice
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

    assert collect_single_word_violations(page) == []
    assert collect_forbidden_jargon_violations(page) == []
    assert measure_horizontal_overflow(page)["overflowPx"] <= 1
    telemetry.assert_clean()


# ===========================================================================
# Scenario S2 — Researcher Discovery, ICA Semantics & Open Data Download
# ===========================================================================


def test_s2_researcher_search_ica_badges_and_downloads(
    dashboard_server: MountedSiteServer,
    open_tracked_page: Callable[..., tuple[Any, PageTelemetry]],
) -> None:
    """S2: Researcher opens Ctrl+K search -> finds Potosí -> checks matte ICA semantics -> downloads CSV & Parquet."""
    _, pq = require_pyarrow()
    page, telemetry = open_tracked_page(viewport=VIEWPORTS["desktop"])

    # 1. Open Resumen and invoke Ctrl+K (or Buscar trigger)
    goto_and_wait(page, dashboard_server.url_for(""), wait_for_svg=True)
    dialog = open_search_dialog(page, prefer_shortcut=True)
    assert collect_single_word_violations(page) == []

    # 2. Search "Potosí" offline
    search_input = dialog.locator('input[type="search"], input[type="text"], input:not([type])').first
    search_input.fill("Potosí")
    potosi_link = dialog.locator("a[href]", has_text=re.compile(r"Potos[ií]", re.I)).first
    potosi_link.wait_for(state="visible", timeout=5000)

    # 3. Follow result link to Potosí view
    prev_url = page.url
    potosi_link.click()
    page.wait_for_function("(prev) => window.location.href !== prev", arg=prev_url, timeout=10000)
    wait_for_page_hydration(page)
    potosi_ctx = extract_active_main_context(page)
    potosi_text = potosi_ctx["visibleTextExclSelect"]
    assert re.search(r"Potos[ií]", potosi_text, re.I), (
        f"Following 'Potosí' search result did not render Potosí in active visible content "
        f"(excl. <select>): {potosi_text[:300]!r}"
    )
    if "/territorio/" in page.url:
        assert "depto=05" in page.url or any(
            re.search(r"Potos[ií]", opt["text"], re.I) or opt["value"] == "05"
            for opt in potosi_ctx["selectedOptions"]
        ), (
            f"Expected /territorio/ URL or selected <select> option to reflect Potosí; "
            f"url={page.url!r}, selectedOptions={potosi_ctx['selectedOptions']}"
        )
        assert potosi_ctx["activeTables"] and potosi_ctx["activeTables"][0], (
            "Expected active visible table rows on Potosí /territorio/ view"
        )
        assert all(re.search(r"Potos[ií]", row, re.I) for row in potosi_ctx["activeTables"][0]), (
            f"Expected active visible table on /territorio/ to be filtered strictly to Potosí; "
            f"rows={potosi_ctx['activeTables'][0]}"
        )
    else:
        assert any(re.search(r"Potos[ií]", opt["text"], re.I) for opt in potosi_ctx["selectedOptions"]), (
            f"Expected selected <select> option on {page.url!r} to reflect Potosí; "
            f"got {potosi_ctx['selectedOptions']}"
        )

    # 4. Verify non-neon matte ICA styling and domain text
    svg_colors = set(
        page.evaluate(
            """() => {
                const out = [];
                for (const n of document.querySelectorAll(
                    'svg path, svg rect, svg circle, svg line, svg polygon, svg polyline, svg [fill], svg [stroke]'
                )) {
                    const f = n.getAttribute('fill');
                    const s = n.getAttribute('stroke');
                    if (f) out.push(f.toLowerCase());
                    if (s) out.push(s.toLowerCase());
                    const cs = window.getComputedStyle(n);
                    if (cs.fill && cs.fill !== 'none') out.push(cs.fill.toLowerCase());
                    if (cs.stroke && cs.stroke !== 'none') out.push(cs.stroke.toLowerCase());
                }
                return out;
            }"""
        )
    )
    for neon in FORBIDDEN_NEON_HEX:
        neon_rgb = hex_to_rgb_str(neon)
        assert neon not in svg_colors and neon_rgb not in svg_colors, (
            f"Legacy neon color {neon} ({neon_rgb}) found on Potosí page"
        )
    assert collect_forbidden_jargon_violations(page) == []

    # 5. Navigate to Datos via top nav
    page.locator("header nav a", has_text="Datos").first.click()
    page.wait_for_url("**/datos/**", timeout=10000)
    wait_for_page_hydration(page, require_active_table_rows=True)
    assert " ".join(page.locator("h1").first.inner_text().split()) == "Datos"
    datos_text = page.evaluate("() => document.body.innerText")
    assert "CSV" in datos_text and "Parquet" in datos_text
    assert collect_forbidden_jargon_violations(page) == []

    # 6. Fetch CSV and Parquet download links via HTTP and assert parity (>25,000 rows)
    csv_urls = page.locator('main a[href$=".csv"], main a[href*=".csv?"]').evaluate_all(
        "els => els.map(a => a.href)"
    )
    pq_urls = page.locator('main a[href$=".parquet"], main a[href*=".parquet?"]').evaluate_all(
        "els => els.map(a => a.href)"
    )
    assert csv_urls and pq_urls

    csv_counts: list[int] = []
    for url in csv_urls:
        resp = page.request.get(url)
        assert resp.status == 200
        raw = resp.body()
        assert not raw.startswith(b"\xef\xbb\xbf") and b"\r\n" not in raw
        parsed_rows = list(csv.reader(io.StringIO(raw.decode("utf-8"), newline="")))
        assert len(parsed_rows) >= 2
        csv_counts.append(len(parsed_rows) - 1)

    pq_counts: list[int] = []
    for url in pq_urls:
        resp = page.request.get(url)
        assert resp.status == 200
        pq_counts.append(pq.read_table(io.BytesIO(resp.body())).num_rows)

    large_csv = [c for c in csv_counts if c > 25000]
    large_pq = [c for c in pq_counts if c > 25000]
    assert large_csv and large_pq, (
        f"Expected downloadable measurements CSV & Parquet with >25,000 rows; got csv={csv_counts}, pq={pq_counts}"
    )
    assert set(large_csv) & set(large_pq), (
        f"Downloaded CSV ({large_csv}) and Parquet ({large_pq}) row counts do not match"
    )
    telemetry.assert_clean()


# ===========================================================================
# Scenario S3 — Offline DataMesh Consumer (`odkn pack`, `verify`, `mcp serve`)
# ===========================================================================


def test_s3_datamesh_consumer_pack_verify_and_mcp_offline(tmp_path: Path) -> None:
    """S3: Downstream DataMesh consumer packs, verifies `--all` offline, and runs a 7-turn NDJSON MCP session."""
    tarball = tmp_path / "calidad-aire-bo.tar.gz"
    pack_proc = run_uv(["odkn", "pack", str(KNOWLEDGE_DIR), "-o", str(tarball)])
    assert pack_proc.returncode == 0, f"odkn pack failed: {pack_proc.stderr}"
    assert 0 < tarball.stat().st_size < 50 * 1024 * 1024

    with tarfile.open(tarball, "r:gz") as tf:
        names = tf.getnames()
        assert 0 < len(names) < 2000
        assert any(".odkn/access/" in n for n in names), "Packed archive missing .odkn/access/ sidecars"
        assert any(".odkn/policy/" in n for n in names), "Packed archive missing .odkn/policy/ sidecars"

    verify_proc = run_uv(
        [
            "odkn",
            "verify",
            "--all",
            "--min-trust",
            "discovery",
            "--no-default-trust-config",
            str(tarball),
        ]
    )
    assert verify_proc.returncode == 0, f"odkn verify --all failed: {verify_proc.stderr}"
    plans = json.loads(verify_proc.stdout)
    assert isinstance(plans, list) and len(plans) >= 10
    assert all(p.get("ok") is True and p.get("effective_tlp") == "TLP:CLEAR" for p in plans)

    # 7-turn NDJSON JSON-RPC 2.0 conversation directly against the packed tarball
    responses = run_odkn_mcp_session(
        tarball,
        [
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2024-11-05",
                    "clientInfo": {"name": "datamesh-consumer", "version": "1.0"},
                },
            },
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "list_concepts", "arguments": {}},
            },
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {
                    "name": "get_concept",
                    "arguments": {"concept_id": "datasets/mediciones_calidad_aire"},
                },
            },
            {
                "jsonrpc": "2.0",
                "id": 5,
                "method": "tools/call",
                "params": {
                    "name": "get_schema_markdown",
                    "arguments": {"concept_id": "datasets/mediciones_calidad_aire"},
                },
            },
            {
                "jsonrpc": "2.0",
                "id": 6,
                "method": "tools/call",
                "params": {
                    "name": "get_access_descriptor",
                    "arguments": {"concept_id": "datasets/mediciones_calidad_aire"},
                },
            },
            {
                "jsonrpc": "2.0",
                "id": 7,
                "method": "tools/call",
                "params": {
                    "name": "get_governance_hint",
                    "arguments": {"concept_id": "datasets/mediciones_calidad_aire"},
                },
            },
        ],
    )

    # Turn 1: initialize
    init_res = responses[0]["result"]
    assert init_res["protocolVersion"] == "2024-11-05"
    assert init_res["serverInfo"]["name"] == "odkn-mcp"
    odkn_caps = init_res.get("capabilities", {}).get("experimental", {}).get("odkn", {})
    assert odkn_caps.get("bundle_tlp_ceiling") == "TLP:CLEAR"

    # Turn 2: tools/list (exact 6 ODKN MCP tools)
    tool_names = {t["name"] for t in responses[1]["result"]["tools"]}
    assert tool_names == {
        "list_concepts",
        "get_concept",
        "get_trust_report",
        "get_access_descriptor",
        "get_governance_hint",
        "get_schema_markdown",
    }

    # Turn 3: list_concepts covers every semantic directory
    cids = {
        c["concept_id"] if isinstance(c, dict) else str(c)
        for c in responses[2]["result"]["concepts"]
    }
    for prefix in ("datasets/", "classifications/", "crosswalks/", "variables/", "rules/", "computations/"):
        assert any(cid.startswith(prefix) for cid in cids), (
            f"MCP list_concepts missing any concept under {prefix}"
        )

    # Turn 4: get_concept (aligned to real odkn v0.5.0 trust report schema)
    concept_res = responses[3]["result"]
    assert concept_res.get("body"), "Empty body in get_concept"
    assert concept_res.get("tlp") == "TLP:CLEAR"
    assert concept_res.get("restricted") is False
    assert concept_res.get("allow_external_llm_context") is True
    report_obj = concept_res.get("report", {})
    assert report_obj.get("concept_id") == "datasets/mediciones_calidad_aire", (
        f"Unexpected MCP report.concept_id: {report_obj}"
    )
    assert report_obj.get("is_stale") is False, f"MCP concept report marked stale: {report_obj}"
    assert report_obj.get("diagnostics") == [], f"Unexpected MCP diagnostics: {report_obj}"
    assert report_obj.get("drift_status") == "ok", f"Unexpected MCP drift_status: {report_obj}"
    assert concept_res.get("degraded_layers") == {}, (
        f"Unexpected degraded_layers in MCP get_concept: {concept_res.get('degraded_layers')}"
    )

    # Turn 5: get_schema_markdown
    schema_res = responses[4]["result"]
    assert schema_res.get("concept_id") == "datasets/mediciones_calidad_aire"
    md = str(schema_res.get("markdown", ""))
    for col in ("valor_ica", "codigo_ine_depto", "codigo_ine_muni", "calidad_bandera"):
        assert col in md, f"get_schema_markdown missing column {col!r}"

    # Turn 6: get_access_descriptor
    access_res = responses[5]["result"]
    descriptor = access_res.get("descriptor", access_res)
    assert descriptor["resources"][0]["connector_id"], "Missing connector_id in MCP access descriptor"

    # Turn 7: get_governance_hint
    gov_res = responses[6]["result"]
    hint = gov_res.get("hint", gov_res)
    assert hint.get("authoritative") is False
    assert hint.get("access_tier_hint") == "L0"


# ===========================================================================
# Scenario S4 — Analyst Executes All Attested Computations in DuckDB
# ===========================================================================


def test_s4_analyst_executes_all_attested_computations_in_duckdb() -> None:
    """S4: Analyst discovers & runs every `Attested Computation` in DuckDB and verifies crosswalk joins."""
    duckdb = require_duckdb()
    concepts = discover_odkn_concepts(KNOWLEDGE_DIR)
    comps = [
        (cid, path, fm)
        for cid, (path, fm, _) in concepts.items()
        if fm.get("type") == "Attested Computation"
    ]
    assert len(comps) >= 2, f"Expected >=2 Attested Computations, found {len(comps)}"

    for cid, md_path, fm in comps:
        assert fm.get("runtime") == "duckdb"
        assert fm.get("status") == "draft"
        assert "verified" not in fm
        for lin in as_list(fm.get("x-odkn", {}).get("lineage")):
            if isinstance(lin, dict):
                ref = str(lin.get("resource") or lin.get("path") or "")
                if ref.startswith("/"):
                    assert (KNOWLEDGE_DIR / ref.lstrip("/")).is_file(), (
                        f"Computation {cid} lineage ref missing on disk: {ref!r}"
                    )

        sql = extract_computation_sql(md_path)
        cols, rows = execute_computation_sql(sql, knowledge_dir=KNOWLEDGE_DIR)
        assert cols and len(rows) > 0, f"Computation {cid} returned no rows"
        for row in rows:
            for val in row:
                if isinstance(val, float):
                    assert math.isfinite(val), f"Non-finite numeric value in {cid}: {row}"
        for idx, col in enumerate(cols):
            if "codigo_ine_depto" in col.lower():
                vals = {str(r[idx]) for r in rows if r[idx] is not None}
                assert all(re.match(r"^0[1-9]$", v) for v in vals), (
                    f"Leading zeros lost in {cid} column {col}: {vals}"
                )

    # Also verify analyst LEFT JOIN of bundle CSV + department crosswalk + niveles_ica with all_varchar=true
    depto_cw = next((KNOWLEDGE_DIR / "crosswalks" / "data").glob("*depto*.csv"), None) or next(
        (KNOWLEDGE_DIR / "crosswalks" / "data").glob("*departamento*.csv"), None
    )
    assert depto_cw is not None and depto_cw.is_file()
    meas_csv = KNOWLEDGE_DIR / "datasets" / "data" / "mediciones_calidad_aire.csv"
    niveles_csv = KNOWLEDGE_DIR / "classifications" / "data" / "niveles_ica.csv"
    assert meas_csv.is_file() and niveles_csv.is_file()

    report = json.loads(check_utf8_no_bom_lf(PROCESSED_DIR / "reconciliation_report.json"))
    con = duckdb.connect(":memory:")
    try:
        total_valid, unmatched_depto = con.execute(
            f"""
            SELECT
                COUNT(*) AS total_valid,
                SUM(CASE WHEN cw.target_code IS NULL THEN 1 ELSE 0 END) AS unmatched_depto
            FROM read_csv('{meas_csv.as_posix()}', all_varchar=true) m
            LEFT JOIN (
                SELECT DISTINCT target_code
                FROM read_csv('{depto_cw.as_posix()}', all_varchar=true)
            ) cw ON m.codigo_ine_depto = cw.target_code
            WHERE lower(m.es_valido) = 'true'
            """
        ).fetchone()
    finally:
        con.close()

    assert int(total_valid) == int(report["accounting"]["valid_total"])
    assert int(unmatched_depto) == 0, f"Found {unmatched_depto} valid measurements unmatched in ine-dpa crosswalk"


# ===========================================================================
# Scenario S5 — Mobile User Full-Site Flow (390x844)
# ===========================================================================


def test_s5_mobile_user_full_navigation_tabs_filter_sort_dialog(
    dashboard_server: MountedSiteServer,
    open_tracked_page: Callable[..., tuple[Any, PageTelemetry]],
) -> None:
    """S5: Mobile 390x844 user navigates all 4 pages via popover menu, switches tabs, filters, double-sorts, and opens dialog."""
    page, telemetry = open_tracked_page(viewport=VIEWPORTS["mobile"])

    # 1. Resumen at 390x844
    goto_and_wait(page, dashboard_server.url_for(""))
    assert measure_horizontal_overflow(page)["overflowPx"] <= 1
    assert collect_forbidden_jargon_violations(page) == []

    # 2. Mobile menu -> Territorio + tab switching
    links = open_mobile_menu(page)
    links.filter(has_text="Territorio").first.click()
    page.wait_for_url("**/territorio/**", timeout=10000)
    wait_for_page_hydration(page)
    assert measure_horizontal_overflow(page)["overflowPx"] <= 1

    tabs = page.locator('[role="tab"]')
    assert tabs.count() >= 2
    tabs.nth(1).click()
    assert tabs.nth(1).get_attribute("aria-selected") == "true"
    assert measure_horizontal_overflow(page)["overflowPx"] <= 1

    # 3. Mobile menu -> Estaciones
    links = open_mobile_menu(page)
    links.filter(has_text="Estaciones").first.click()
    page.wait_for_url("**/estaciones/**", timeout=10000)
    wait_for_page_hydration(page, require_select_options=True)
    assert measure_horizontal_overflow(page)["overflowPx"] <= 1

    # 4. Mobile menu -> Datos -> filter & double-click sort toggle (catches Chrome 158 double-sort bugs!)
    links = open_mobile_menu(page)
    links.filter(has_text="Datos").first.click()
    page.wait_for_url("**/datos/**", timeout=10000)
    wait_for_page_hydration(page, require_active_table_rows=True)
    assert measure_horizontal_overflow(page)["overflowPx"] <= 1

    _active_table_js = """(() => {
        const t = Array.from(document.querySelectorAll('main table'))
            .find(el => !el.closest('[hidden]') && window.getComputedStyle(el).display !== 'none');
        return t ? Array.from(t.querySelectorAll('tbody tr')) : [];
    })()"""
    filter_input = page.locator(
        'main input[type="search"], main input[type="text"], main input:not([type])'
    ).first
    filter_input.fill("La Paz")
    page.wait_for_function(
        f"() => ({_active_table_js}).length >= 1",
        timeout=5000,
    )
    active_rows_text: list[str] = page.evaluate(
        f"() => ({_active_table_js}).map(tr => (tr.innerText || '').trim()).filter(Boolean)"
    )
    assert active_rows_text and all("La Paz" in row for row in active_rows_text), (
        f"Expected active visible table on /datos/ to be filtered to La Paz; rows={active_rows_text[:5]}"
    )

    btn_triggers = page.locator("main table thead th[aria-sort] button")
    if btn_triggers.count() == 0:
        btn_triggers = page.locator("main table thead th button")
    sort_triggers = (
        btn_triggers
        if btn_triggers.count() > 0
        else page.locator("main table thead th[aria-sort]")
    )
    assert sort_triggers.count() >= 1, (
        "Expected at least one sortable header trigger (`th button` or `th[aria-sort]`) on /datos/"
    )
    sort_trigger = sort_triggers.first
    sort_trigger.scroll_into_view_if_needed()
    assert sort_trigger.is_visible(), "Sortable header trigger on /datos/ is not visible after scroll"
    th_el = sort_trigger.locator("xpath=ancestor-or-self::th[1]")
    sort_trigger.click()
    first_sort = th_el.get_attribute("aria-sort") or sort_trigger.get_attribute("aria-sort")
    assert first_sort in {"ascending", "descending"}, (
        f"First click on sortable header did not set aria-sort to ascending/descending (got {first_sort!r})"
    )
    sort_trigger.click()
    second_sort = th_el.get_attribute("aria-sort") or sort_trigger.get_attribute("aria-sort")
    assert second_sort in {"ascending", "descending"} and second_sort != first_sort, (
        f"Second click on sortable header did not flip aria-sort "
        f"(first={first_sort!r}, second={second_sort!r} — possible Chrome 158 double-fire bug)"
    )

    # 5. Open search <dialog> on mobile, verify 0 overflow, and close via Escape
    open_search_dialog(page)
    assert measure_horizontal_overflow(page)["overflowPx"] <= 1
    page.keyboard.press("Escape")
    page.wait_for_function("() => !document.querySelector('dialog[open]')", timeout=5000)
    assert collect_forbidden_jargon_violations(page) == []
    telemetry.assert_clean()


# ===========================================================================
# Scenario S6 — Maintainer Isolated `merge_datasets.py` with Decoys & Outliers
# ===========================================================================


def test_s6_maintainer_isolated_merge_datasets_with_synthetic_decoys_and_outliers(
    tmp_path: Path,
) -> None:
    """S6: Isolated temp workspace proves zero SENAMHI leakage, exact 11=6+1+4 accounting, and zero repo mutation."""
    pa, pq = require_pyarrow()
    repo_data_before = snapshot_tree_hashes(DATA_DIR)

    ws = tmp_path / "maintainer_ws"
    (ws / "scripts").mkdir(parents=True)
    (ws / "data").mkdir(parents=True)
    if REF_INE_DPA_DIR.is_dir():
        shutil.copytree(REF_INE_DPA_DIR, ws / "data" / "reference" / "ine_dpa")

    merge_src = check_utf8_no_bom_lf(SCRIPTS_DIR / "merge_datasets.py")
    iso_script = ws / "scripts" / "merge_datasets.py"
    iso_script.write_text(merge_src, encoding="utf-8")

    # 1. Synthetic GAMLP La Paz (5 rows: 2 Garaje valid, 1 Los Pinos valid, 1 Los Pinos insufficient, 1 null date)
    gamlp_tbl = pa.table(
        {
            "fecha_hora_registro": [
                "2025-07-01T08:00:00Z",
                "2025-07-01T14:00:00Z",
                "2025-07-01T09:00:00Z",
                "2025-07-01T10:00:00Z",
                None,
            ],
            "lugar_nombre": ["LA PAZ", "LA PAZ", "LA PAZ", "LA PAZ", "LA PAZ"],
            "latitude": [-16.4977984, -16.4977984, -16.5424872, -16.5424872, -16.4977984],
            "longitude": [-68.1336858, -68.1336858, -68.0716009, -68.0716009, -68.1336858],
            "valor_ica": [45.5, 50.0, 82.0, 30.0, 40.0],
            "observaciones": ["", "", "OK", INSUFFICIENT_DATA_OBS, ""],
            "fuente": ["Sistema de Calidad de Aire de la Ciudad de La Paz"] * 5,
        }
    )
    pq.write_table(gamlp_tbl, ws / "data" / "postgres2_ultimas-x-horas.parquet")

    # 2. Synthetic SIARH MMAyA (2 rows with exact raw typo + trailing space)
    siarh_tbl = pa.table(
        {
            "fecha_hora_registro": ["2025-07-01T00:00:00Z", "2025-07-01T00:00:00Z"],
            "lugar_nombre": ["LA PAZ", "SUCRE"],
            "latitude": [-16.544536, -18.927495],
            "longitude": [-68.018835, -64.838861],
            "valor_ica": [120.0, 65.0],
            "observaciones": ["", ""],
            "fuente": [RAW_MMAYA_TYPO_FUENTE, RAW_MMAYA_TYPO_FUENTE],
        }
    )
    pq.write_table(siarh_tbl, ws / "data" / "monica_api_historical.parquet")

    # 3. Synthetic Red MONICA Potosí (4 rows: 1 valid, 1 zero, 1 negative, 1 >500)
    potosi_tbl = pa.table(
        {
            "fecha_hora_registro": [
                "2025-07-01T00:00:00Z",
                "2025-07-02T00:00:00Z",
                "2025-07-03T00:00:00Z",
                "2025-07-04T00:00:00Z",
            ],
            "lugar_nombre": [
                "POTOSI - UNIVERSIDAD AUTONOMA TOMAS FRIAS",
                "POTOSI - NORMAL EDUARDO AVAROA",
                "POTOSI - NORMAL EDUARDO AVAROA",
                "POTOSI - UNIVERSIDAD AUTONOMA TOMAS FRIAS",
            ],
            "latitude": [-19.585024, -19.571801, -19.571801, -19.585024],
            "longitude": [-65.757396, -65.752254, -65.752254, -65.757396],
            "valor_ica": [75.0, 0.0, -5.2, 612.4],
            "observaciones": ["", "", "", ""],
            "fuente": ["Red MoniCA - Potosí"] * 4,
        }
    )
    pq.write_table(potosi_tbl, ws / "data" / "potosi_api_historical.parquet")

    # 4. Out-of-scope decoy files (9 rows total — MUST be completely ignored!)
    for decoy_name, n_rows, label in (
        ("senamhi_alerts.parquet", 3, "SENAMHI_ALERT"),
        ("senamhi_hidro_stations.parquet", 2, "SENAMHI_HIDRO"),
        ("senamhi_sequias.parquet", 2, "SENAMHI_SEQUIA"),
        ("observatorio_san_calixto_sismos.parquet", 2, "SAN_CALIXTO_SISMO"),
    ):
        decoy = pa.table(
            {
                "fecha_hora_registro": ["2025-07-01T00:00:00Z"] * n_rows,
                "lugar_nombre": [label] * n_rows,
                "latitude": [-16.5] * n_rows,
                "longitude": [-68.1] * n_rows,
                "valor_ica": [55.0] * n_rows,
                "observaciones": [label] * n_rows,
                "fuente": [label] * n_rows,
            }
        )
        pq.write_table(decoy, ws / "data" / decoy_name)

    # Execute isolated merge_datasets.py
    extra_env = {"PYTHONPATH": str(REPO_ROOT / "src")} if (REPO_ROOT / "src").is_dir() else None
    proc = run_uv(["python", str(iso_script)], cwd=ws, timeout=90, extra_env=extra_env)
    assert proc.returncode == 0, (
        f"Isolated merge_datasets.py failed (exit {proc.returncode}):\n"
        f"STDERR:\n{proc.stderr}\nSTDOUT:\n{proc.stdout}"
    )

    # Verify exact zero-silent-drop accounting: 11 raw = 6 valid + 1 flagged + 4 quarantined
    iso_proc = ws / "data" / "processed"
    iso_cons = ws / "data" / "consolidated"
    rep = json.loads(check_utf8_no_bom_lf(iso_proc / "reconciliation_report.json"))
    acc = rep["accounting"]
    assert acc["raw_total"] == 11, f"Expected raw_total=11 (zero decoys), got {acc}"
    assert acc["valid_total"] == 6, f"Expected valid_total=6, got {acc}"
    assert acc["flagged_insufficient_total"] == 1, f"Expected flagged=1, got {acc}"
    assert acc["quarantined_total"] == 4, f"Expected quarantined=4, got {acc}"
    assert acc["processed_total"] == 7, f"Expected processed=7, got {acc}"
    assert acc["silent_drops"] == 0 and acc["balanced"] is True

    # Verify zero SENAMHI / San Calixto contamination
    for out_csv in (
        iso_proc / "mediciones_calidad_aire.csv",
        iso_proc / "mediciones_cuarentena.csv",
        iso_cons / "air_quality_consolidated.csv",
    ):
        txt = check_utf8_no_bom_lf(out_csv).lower()
        for bad in ("senamhi", "san_calixto", "sismo", "sequia"):
            assert bad not in txt, f"Decoy token {bad!r} leaked into {out_csv.name}"

    # Verify MMAyA typo normalization + fuente_cruda preservation & 3 disambiguated La Paz stations
    _, meas_rows = read_csv_rows(iso_proc / "mediciones_calidad_aire.csv")
    siarh_out = [r for r in meas_rows if r["fuente_codigo"] == "monica_siarh_mmaya"]
    assert len(siarh_out) == 2
    assert all("ambienta " not in r["fuente"].lower() and r["fuente"] == r["fuente"].strip() for r in siarh_out)
    assert all(r["fuente_cruda"] == RAW_MMAYA_TYPO_FUENTE for r in siarh_out)

    lp_sids = {r["estacion_id"] for r in meas_rows if r["codigo_ine_muni"] == "020101"}
    assert len(lp_sids) == 3, f"Expected 3 disambiguated La Paz stations in S6, got {lp_sids}"

    # Verify all 4 quarantine rows & motivos
    _, q_rows = read_csv_rows(iso_proc / "mediciones_cuarentena.csv")
    assert len(q_rows) == 4
    motivos = [r["motivo_cuarentena"] for r in q_rows]
    assert motivos.count("fecha_invalida_o_nula") == 1
    assert motivos.count("valor_ica_no_positivo") == 2
    assert motivos.count("valor_ica_mayor_500") == 1

    # Verify CSV <-> Parquet parity & legacy Kaggle consolidated schema
    assert_csv_parquet_parity(
        iso_proc / "mediciones_calidad_aire.csv",
        iso_proc / "mediciones_calidad_aire.parquet",
        string_cols={"codigo_ine_depto", "codigo_ine_muni", "nivel_ica_codigo"},
        bool_cols={"tiene_hora", "es_valido"},
        float_cols={"latitude", "longitude", "valor_ica"},
        int_cols={"anio", "mes", "hora"},
    )
    cons_headers, _ = read_csv_rows(iso_cons / "air_quality_consolidated.csv")
    assert cons_headers == REQUIRED_CONSOLIDATED_COLS

    # Verify zero mutation of real repository data/
    assert snapshot_tree_hashes(DATA_DIR) == repo_data_before, (
        "Scenario S6 mutated real repository data/ directory!"
    )


# ===========================================================================
# Scenario S7 — Full Offline GitHub Pages Deployment Simulation
# ===========================================================================


def test_s7_full_offline_pages_deployment_simulation_ui_and_knowledge(
    tmp_path: Path,
    static_site_server_factory: Callable[..., MountedSiteServer],
    open_tracked_page: Callable[..., tuple[Any, PageTelemetry]],
) -> None:
    """S7: Assembles Pages artifact (`dist/` + `knowledge/` + `.nojekyll`) and verifies UI + ODKN over HTTP."""
    assert (DASHBOARD_DIST_DIR / "index.html").is_file(), "Missing dashboard/dist/index.html"
    assert (KNOWLEDGE_DIR / "index.md").is_file(), "Missing knowledge/index.md"

    pages_root = tmp_path / "pages_site"
    shutil.copytree(DASHBOARD_DIST_DIR, pages_root)
    shutil.copytree(KNOWLEDGE_DIR, pages_root / "knowledge")
    (pages_root / ".nojekyll").write_bytes(b"")

    srv = static_site_server_factory(pages_root, prefix=MOUNT_PREFIX)

    # 1. Verify all 4 Astro UI routes via Playwright with strict offline blocking
    page, telemetry = open_tracked_page(
        viewport=VIEWPORTS["desktop"],
        allowed_ports={srv.port},
    )
    for title, route_path in ROUTES.items():
        goto_and_wait(page, f"{srv.origin}{route_path}")
        assert " ".join(page.locator("h1").first.inner_text().split()) == title
        assert collect_single_word_violations(page) == []
        assert collect_forbidden_jargon_violations(page) == []
    telemetry.assert_clean()

    # 2. Verify co-hosted ODKN bundle & `.nojekyll` via HTTP 200
    def _fetch(path: str) -> tuple[int, bytes]:
        req = urllib.request.Request(f"{srv.origin}{path}", method="GET")
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                return resp.status, resp.read()
        except urllib.error.HTTPError as err:
            return err.code, b""

    st_nojekyll, _ = _fetch("/air-quality-lapaz/.nojekyll")
    assert st_nojekyll == 200, f"Expected HTTP 200 for .nojekyll, got {st_nojekyll}"

    st_idx, body_idx = _fetch("/air-quality-lapaz/knowledge/index.md")
    assert st_idx == 200
    idx_text = body_idx.decode("utf-8")
    assert "did:web:datos.bo:calidad-aire-bo" in idx_text
    assert "TLP:CLEAR" in idx_text
    assert "\nverified:" not in idx_text

    st_drift, body_drift = _fetch("/air-quality-lapaz/knowledge/.odkn/drift/_run.json")
    assert st_drift == 200, f"Expected HTTP 200 for .odkn/drift/_run.json, got {st_drift}"
    drift_obj = json.loads(body_drift.decode("utf-8"))
    assert drift_obj.get("error_count") == 0 and int(drift_obj.get("concepts_checked", 0)) >= 1

    st_dp, body_dp = _fetch("/air-quality-lapaz/knowledge/datasets/datapackage.yaml")
    assert st_dp == 200
    dp_obj = parse_yaml_strict(body_dp.decode("utf-8"), source_label="HTTP datapackage.yaml")
    assert isinstance(dp_obj, dict) and len(dp_obj.get("resources", [])) >= 3

    # 3. Verify strict subpath prefix isolation (outside /air-quality-lapaz/ -> 404)
    assert _fetch("/index.html")[0] == 404
    assert _fetch("/knowledge/index.md")[0] == 404
