"""Tier 3 Opaque-Box Cross-Feature Pairwise Integration E2E Tests.

Verifies cross-layer contracts across:
- M1 (`data/processed/`, `data/consolidated/`, `reconciliation_report.json`)
- M2 (`knowledge/` Plane 0/1/2, XKOS crosswalks, DuckDB Attested Computations, `README.md`)
- M3 (`scripts/sync_dashboard_data.py`, Bolivia GeoJSON, Astro routes, search `<dialog>`, `/datos/` downloads)
- CI (`.github/workflows/deploy-pages.yml`)
"""

from __future__ import annotations

import csv
import io
import json
import math
import re
from pathlib import Path
from typing import Any, Callable

from ._helpers import (
    BOLIVIA_DEPARTMENTS,
    CONSOLIDATED_DIR,
    DASHBOARD_DIR,
    FORBIDDEN_VISIBLE_TABLE_HEADERS_RE,
    KNOWLEDGE_DIR,
    PROCESSED_DIR,
    REPO_ROOT,
    VIEWPORTS,
    WORKFLOWS_DIR,
    MountedSiteServer,
    PageTelemetry,
    as_list,
    check_utf8_no_bom_lf,
    discover_odkn_concepts,
    execute_computation_sql,
    extract_active_main_context,
    extract_computation_sql,
    goto_and_wait,
    normalize_es_number,
    open_search_dialog,
    parse_markdown_frontmatter,
    parse_yaml_strict,
    read_csv_rows,
    require_duckdb,
    require_pyarrow,
    sha256_file,
    wait_for_page_hydration,
    walk_json_values,
)


def test_t3_processed_data_to_odkn_distribution_sha256_and_row_parity() -> None:
    """`data/processed/*.csv` match `knowledge/datasets/data/*.csv` with exact SHA-256 & row-count parity."""
    report = json.loads(check_utf8_no_bom_lf(PROCESSED_DIR / "reconciliation_report.json"))
    dp = parse_yaml_strict(
        check_utf8_no_bom_lf(KNOWLEDGE_DIR / "datasets" / "datapackage.yaml"),
        source_label="datapackage.yaml",
    )
    dp_by_name = {
        Path(str(r.get("path", ""))).name: r for r in dp.get("resources", []) if isinstance(r, dict)
    }

    for fname in (
        "mediciones_calidad_aire.csv",
        "estaciones_calidad_aire.csv",
        "mediciones_cuarentena.csv",
    ):
        proc_csv = PROCESSED_DIR / fname
        odkn_csv = KNOWLEDGE_DIR / "datasets" / "data" / fname
        assert proc_csv.is_file(), f"Missing processed CSV: {proc_csv}"
        assert odkn_csv.is_file(), f"Missing ODKN bundle distribution CSV: {odkn_csv}"

        proc_sha = sha256_file(proc_csv)
        odkn_sha = sha256_file(odkn_csv)
        assert proc_sha == odkn_sha, (
            f"SHA-256 mismatch between {proc_csv} ({proc_sha}) and {odkn_csv} ({odkn_sha})"
        )

        # Verify datapackage.yaml hash agrees
        dp_res = dp_by_name.get(fname)
        assert dp_res is not None, f"{fname} not listed in datapackage.yaml"
        if "hash" in dp_res:
            assert str(dp_res["hash"]).removeprefix("sha256:") == odkn_sha

        # Verify reconciliation_report.json agrees
        report_entry = next(
            (v for k, v in report.get("artifacts", {}).items() if k.endswith(fname)),
            None,
        )
        assert report_entry is not None, f"{fname} missing in reconciliation_report.json artifacts"
        assert report_entry["sha256"] == proc_sha


def test_t3_duckdb_computations_match_reconciliation_report_and_processed_data() -> None:
    """Every DuckDB `Attested Computation` executes cleanly and agrees with `reconciliation_report.json` & Parquet."""
    duckdb = require_duckdb()
    report = json.loads(check_utf8_no_bom_lf(PROCESSED_DIR / "reconciliation_report.json"))
    valid_total = int(report["accounting"]["valid_total"])

    # Compute independent ground truth directly from processed Parquet
    pq_path = PROCESSED_DIR / "mediciones_calidad_aire.parquet"
    con = duckdb.connect(":memory:")
    try:
        gt_by_depto = {
            row[0]: (int(row[1]), float(row[2]))
            for row in con.execute(
                f"SELECT codigo_ine_depto, COUNT(*), AVG(valor_ica) "
                f"FROM read_parquet('{pq_path.as_posix()}') "
                f"WHERE es_valido = true GROUP BY codigo_ine_depto"
            ).fetchall()
        }
    finally:
        con.close()
    assert sum(c for c, _ in gt_by_depto.values()) == valid_total

    concepts = discover_odkn_concepts(KNOWLEDGE_DIR)
    comp_files = [
        (cid, path)
        for cid, (path, fm, _) in concepts.items()
        if fm.get("type") == "Attested Computation"
    ]
    assert len(comp_files) >= 2

    dept_scoped_count = 0
    reconciled_count = 0
    for cid, md_path in comp_files:
        sql = extract_computation_sql(md_path)
        cols, rows = execute_computation_sql(sql, knowledge_dir=KNOWLEDGE_DIR)
        assert len(rows) > 0, f"Computation {cid} returned 0 rows"
        col_lower = [c.lower() for c in cols]

        # If computation includes department codes & integer count columns, strictly verify exact valid counts & means
        depto_col = next((i for i, c in enumerate(col_lower) if "depto" in c and "cod" in c), None)

        def _is_int_col(idx: int) -> bool:
            vals = [r[idx] for r in rows if r[idx] is not None]
            return bool(vals) and all(isinstance(v, int) and not isinstance(v, bool) for v in vals)

        def _is_count_name(c: str) -> bool:
            return any(k in c for k in ("registros", "total", "conteo", "count")) or c.startswith("n_")

        # Priority 1: integer column explicitly counting valid records (e.g., registros_validos, n_validos)
        count_col = next(
            (i for i, c in enumerate(col_lower) if _is_count_name(c) and "valid" in c and _is_int_col(i)),
            None,
        )
        # Priority 2: fallback to first generic integer count column
        if count_col is None:
            count_col = next(
                (i for i, c in enumerate(col_lower) if _is_count_name(c) and _is_int_col(i)),
                None,
            )

        if depto_col is not None and count_col is not None:
            dept_scoped_count += 1
            dept_vals: dict[str, int] = {}
            for r in rows:
                assert r[depto_col] is not None, f"Computation {cid} has null department code row: {r}"
                assert r[count_col] is not None, f"Computation {cid} has null valid count row: {r}"
                cnt = int(r[count_col])
                assert cnt >= 0, f"Computation {cid} has negative valid count ({cnt}) in row: {r}"
                code = str(r[depto_col])
                dept_vals[code] = dept_vals.get(code, 0) + cnt

            assert set(dept_vals.keys()) == set(BOLIVIA_DEPARTMENTS.keys()), (
                f"Computation {cid} department codes {sorted(dept_vals.keys())} != "
                f"expected {sorted(BOLIVIA_DEPARTMENTS.keys())}"
            )
            total_from_comp = sum(dept_vals.values())
            assert total_from_comp == valid_total, (
                f"Computation {cid} summed valid count ({total_from_comp}) != "
                f"reconciliation_report valid_total ({valid_total})"
            )
            for code, (gt_cnt, _) in gt_by_depto.items():
                assert dept_vals[code] == gt_cnt, (
                    f"Computation {cid} department {code} count ({dept_vals[code]}) != Parquet ({gt_cnt})"
                )

            # Whenever a valid-mean ICA column exists (1-row/dept OR multi-row station*month), verify count-weighted parity
            mean_col = next(
                (
                    i
                    for i, c in enumerate(col_lower)
                    if "ica" in c and ("prom" in c or "mean" in c or "avg" in c) and "valid" in c
                ),
                None,
            )
            if mean_col is not None:
                weighted_sum_by_depto: dict[str, float] = {code: 0.0 for code in BOLIVIA_DEPARTMENTS}
                for r in rows:
                    code = str(r[depto_col])
                    cnt = int(r[count_col])
                    if cnt > 0:
                        assert r[mean_col] is not None, (
                            f"Computation {cid} has null valid mean ICA on positive-count row: {r}"
                        )
                        weighted_sum_by_depto[code] += cnt * float(r[mean_col])
                for code, (_gt_cnt, gt_mean) in gt_by_depto.items():
                    assert dept_vals[code] > 0, f"Computation {cid} department {code} has 0 valid rows"
                    comp_mean = weighted_sum_by_depto[code] / dept_vals[code]
                    assert math.isclose(comp_mean, gt_mean, abs_tol=0.02), (
                        f"Computation {cid} department {code} weighted mean ICA ({comp_mean:.4f}) "
                        f"!= Parquet ({gt_mean:.4f})"
                    )

            reconciled_count += 1

    assert dept_scoped_count >= 2, (
        f"Expected at least 2 department-scoped DuckDB Attested Computations, found {dept_scoped_count}"
    )
    assert reconciled_count == dept_scoped_count and reconciled_count >= 2, (
        f"Every department-scoped DuckDB Attested Computation must numerically reconcile "
        f"({reconciled_count}/{dept_scoped_count} reconciled)"
    )


def test_t3_dashboard_valid_only_kpis_agree_with_reconciliation_and_duckdb(
    ensure_dashboard_synced: Path,
    dashboard_server: MountedSiteServer,
    open_tracked_page: Callable[..., tuple[Any, PageTelemetry]],
) -> None:
    """Independent DuckDB Parquet query, `reconciliation_report.json`, synced JSON, and rendered `/` KPIs agree."""
    duckdb = require_duckdb()
    pq_path = PROCESSED_DIR / "mediciones_calidad_aire.parquet"
    con = duckdb.connect(":memory:")
    try:
        valid_count, mean_ica, n_deptos, n_cities = con.execute(
            f"SELECT COUNT(*), AVG(valor_ica), COUNT(DISTINCT codigo_ine_depto), COUNT(DISTINCT ciudad) "
            f"FROM read_parquet('{pq_path.as_posix()}') WHERE es_valido = true"
        ).fetchone()
    finally:
        con.close()

    report = json.loads(check_utf8_no_bom_lf(PROCESSED_DIR / "reconciliation_report.json"))
    assert int(report["accounting"]["valid_total"]) == int(valid_count)
    assert int(n_deptos) == 9 and int(n_cities) >= 12

    # Check synced JSON
    json_files = sorted(ensure_dashboard_synced.rglob("*.json"))
    found_valid_in_json = False
    found_mean_in_json = False
    for jf in json_files:
        obj = json.loads(check_utf8_no_bom_lf(jf))
        if walk_json_values(obj, lambda _k, v: isinstance(v, int) and not isinstance(v, bool) and v == int(valid_count)):
            found_valid_in_json = True
        if walk_json_values(
            obj,
            lambda _k, v: isinstance(v, (int, float))
            and not isinstance(v, bool)
            and math.isclose(float(v), float(mean_ica), abs_tol=0.25),
        ):
            found_mean_in_json = True
    assert found_valid_in_json, f"Synced JSON missing valid_total={valid_count}"
    assert found_mean_in_json, f"Synced JSON missing national mean ICA≈{mean_ica:.2f}"

    # Check rendered Resumen KPI strip
    page, telemetry = open_tracked_page(viewport=VIEWPORTS["desktop"])
    goto_and_wait(page, dashboard_server.url_for(""), wait_for_svg=True)
    main_text = page.locator("main").first.inner_text()
    extracted_nums = [
        normalize_es_number(tok)
        for tok in re.findall(
            r"\d{1,3}(?:[.,\u00a0\u202f]\d{3})+(?:[.,]\d+)?|\d+(?:[.,]\d+)?",
            main_text,
        )
    ]
    nums = [n for n in extracted_nums if n is not None]
    assert any(abs(n - float(valid_count)) < 1.0 for n in nums), (
        f"Rendered Resumen KPIs do not show valid-only count {valid_count}; parsed numbers={nums[:20]}"
    )
    assert any(abs(n - float(mean_ica)) <= 0.5 for n in nums), (
        f"Rendered Resumen KPIs do not show national valid mean ICA ≈ {mean_ica:.1f}; parsed numbers={nums[:20]}"
    )
    telemetry.assert_clean()


def test_t3_ine_dpa_crosswalk_matches_bolivia_geojson_codigo_ine() -> None:
    """`ine-dpa` department crosswalk, Bolivia GeoJSON `codigo_ine`, and stations catalog share exact 01..09 codes."""
    concepts = discover_odkn_concepts(KNOWLEDGE_DIR)
    depto_cw_csv: Path | None = None
    for cid, (_, fm, _) in concepts.items():
        if fm.get("type") == "Crosswalk" and ("depto" in cid or "departamento" in cid):
            dists = as_list(fm.get("x-odkn", {}).get("distributions"))
            if dists:
                depto_cw_csv = KNOWLEDGE_DIR / str(dists[0]["path"]).lstrip("/")
                break
    assert depto_cw_csv is not None and depto_cw_csv.is_file(), (
        "Department crosswalk CSV not found in knowledge/crosswalks/"
    )
    _, cw_rows = read_csv_rows(depto_cw_csv)
    cw_codes: set[str] = set()
    for r in cw_rows:
        cardinality = r.get("cardinality", "").strip()
        target_code = r["target_code"].strip()
        if cardinality == "1:0":
            assert target_code == "", (
                f"XKOS 1:0 row {r.get('source_code')!r} in {depto_cw_csv.name} must have empty target_code, "
                f"got {target_code!r}"
            )
        else:
            assert target_code != "", (
                f"Mapped ({cardinality!r}) row {r.get('source_code')!r} in {depto_cw_csv.name} has empty target_code"
            )
            cw_codes.add(target_code)

    # Locate vendored Bolivia GeoJSON under dashboard/src/data/
    geojson_candidates = list((DASHBOARD_DIR / "src" / "data").glob("*bolivia*.geojson")) + list(
        (DASHBOARD_DIR / "src" / "data").glob("*bolivia*.json")
    )
    assert geojson_candidates, f"Missing vendored Bolivia GeoJSON under {DASHBOARD_DIR / 'src' / 'data'}"
    gj = json.loads(check_utf8_no_bom_lf(geojson_candidates[0]))
    features = gj.get("features", [])
    assert len(features) == 9, f"Bolivia GeoJSON must have exactly 9 department features, got {len(features)}"
    candidate_code_keys = ("codigo_ine", "codigo_ine_depto", "cod_dep", "ine_code", "dpa_code", "codigo")
    gj_codes: set[str] = set()
    for feat in features:
        props = feat.get("properties") or {}
        code_val = ""
        for k in candidate_code_keys:
            if props.get(k) not in (None, ""):
                code_val = str(props[k]).strip()
                break
        if not code_val and feat.get("id") not in (None, ""):
            code_val = str(feat["id"]).strip()
        if code_val:
            gj_codes.add(code_val)

    _, st_rows = read_csv_rows(PROCESSED_DIR / "estaciones_calidad_aire.csv")
    st_codes = {r["codigo_ine_depto"].strip() for r in st_rows}

    expected = set(BOLIVIA_DEPARTMENTS.keys())
    assert cw_codes == expected, f"Crosswalk codes mismatch: {cw_codes}"
    assert gj_codes == expected, f"GeoJSON department INE codes mismatch: {gj_codes}"
    assert st_codes == expected, f"Stations codigo_ine_depto mismatch: {st_codes}"


def test_t3_plane0_contracts_match_plane1_variables_and_schema_index() -> None:
    """Every Plane 1 `Variable` `#fragment` resolves to a real Plane 0 contract column and appears in `variables/index.md`."""
    concepts = discover_odkn_concepts(KNOWLEDGE_DIR)
    var_concepts = {
        cid: fm for cid, (_, fm, _) in concepts.items() if fm.get("type") == "Variable"
    }
    assert var_concepts, "No Variable concepts found in knowledge/variables/"

    var_index_text = check_utf8_no_bom_lf(KNOWLEDGE_DIR / "variables" / "index.md")
    dp_path = KNOWLEDGE_DIR / "datasets" / "datapackage.yaml"
    dp = parse_yaml_strict(
        check_utf8_no_bom_lf(dp_path),
        source_label="datapackage.yaml",
    )
    dp_res_map: dict[str, dict[str, Any]] = {}
    dp_res_fields: dict[str, set[str]] = {}
    all_dp_fields: set[str] = set()
    for res in dp.get("resources", []):
        if not isinstance(res, dict):
            continue
        rname = str(res.get("name", ""))
        dp_res_map[rname] = res
        r_fields: set[str] = set()
        schema_ref = res.get("schema")
        if isinstance(schema_ref, str):
            sf = (dp_path.parent / schema_ref).resolve()
            if sf.is_file():
                s_obj = json.loads(check_utf8_no_bom_lf(sf))
                r_fields.update(f["name"] for f in s_obj.get("fields", []) if isinstance(f, dict) and "name" in f)
        elif isinstance(schema_ref, dict):
            r_fields.update(f["name"] for f in schema_ref.get("fields", []) if isinstance(f, dict) and "name" in f)
        if not r_fields and isinstance(res.get("path"), str):
            csv_f = (dp_path.parent / res["path"]).resolve()
            if csv_f.is_file():
                hdrs, _ = read_csv_rows(csv_f)
                r_fields.update(hdrs)
        dp_res_fields[rname] = r_fields
        all_dp_fields.update(r_fields)

    for cid, fm in var_concepts.items():
        resource = str(fm.get("resource", ""))
        assert "#" in resource and resource.startswith("/"), f"Invalid Variable resource: {cid} -> {resource}"
        file_part, fragment = resource.split("#", 1)
        target_file = KNOWLEDGE_DIR / file_part.lstrip("/")
        assert target_file.is_file(), f"Variable {cid} contract file missing: {target_file}"

        parts = [p for p in fragment.strip("/").split("/") if p]
        assert parts, f"Variable {cid} has empty fragment in resource: {resource!r}"
        field_name = parts[-1]

        if target_file.name.endswith(".schema.json"):
            schema = json.loads(check_utf8_no_bom_lf(target_file))
            names = {f["name"] for f in schema.get("fields", []) if isinstance(f, dict) and "name" in f}
            assert field_name in names, f"Variable {cid} field {field_name!r} not in {target_file.name}"
        elif target_file.name == "datapackage.yaml":
            if parts[0] == "fields":
                # Style 1: #/fields/<col>
                assert field_name in all_dp_fields, (
                    f"Variable {cid} field {field_name!r} not found in any datapackage.yaml resource"
                )
            elif len(parts) >= 2:
                # Style 2: #<resource>/<col> or #<resource>/fields/<col>
                res_name = parts[0]
                assert res_name in dp_res_map, (
                    f"Variable {cid} resource {res_name!r} not in datapackage.yaml"
                )
                assert field_name in dp_res_fields.get(res_name, set()), (
                    f"Variable {cid} field {field_name!r} not in datapackage resource {res_name!r}"
                )
            else:
                # Style 3: #<col>
                assert field_name in all_dp_fields, (
                    f"Variable {cid} field {field_name!r} not found in any datapackage.yaml resource"
                )
        elif target_file.name.endswith((".odcs.yaml", ".odcs.yml")):
            odcs_doc = parse_yaml_strict(check_utf8_no_bom_lf(target_file), source_label=str(target_file))
            odcs_fields: set[str] = set()
            for sch in as_list(odcs_doc.get("schema")):
                if isinstance(sch, dict):
                    for prop in as_list(sch.get("properties")):
                        if isinstance(prop, dict) and "name" in prop:
                            odcs_fields.add(str(prop["name"]))
            assert field_name in odcs_fields, (
                f"Variable {cid} field {field_name!r} not in ODCS contract {target_file.name}"
            )

        # Variable must appear in deterministic variables/index.md Schema Index
        short_id = cid.split("/")[-1]
        assert short_id in var_index_text or field_name in var_index_text, (
            f"Variable {cid} not listed in knowledge/variables/index.md Schema Index"
        )


def test_t3_plane2_access_policy_drift_cover_every_data_concept() -> None:
    """Plane 2 `.odkn/{access,policy,drift}` have exact 1:1 coverage with Plane 1 data concepts & matching row counts."""
    concepts = discover_odkn_concepts(KNOWLEDGE_DIR)
    data_concepts = {
        cid: fm
        for cid, (_, fm, _) in concepts.items()
        if fm.get("type") in {"Dataset", "Classification", "Crosswalk"}
    }
    expected_ids = set(data_concepts.keys())
    assert len(expected_ids) >= 6

    access_root = KNOWLEDGE_DIR / ".odkn" / "access"
    policy_root = KNOWLEDGE_DIR / ".odkn" / "policy"
    drift_root = KNOWLEDGE_DIR / ".odkn" / "drift"

    found_access = {
        p.relative_to(access_root).as_posix().removesuffix(".access.json")
        for p in access_root.rglob("*.access.json")
    }
    found_policy = {
        p.relative_to(policy_root).as_posix().removesuffix(".policy.json")
        for p in policy_root.rglob("*.policy.json")
    }
    found_drift = {
        p.relative_to(drift_root).as_posix().removesuffix(".json")
        for p in drift_root.rglob("*.json")
        if p.name != "_run.json"
    }

    assert found_access == expected_ids, (
        f"Plane 2 access sidecars mismatch: missing={expected_ids - found_access}, extra={found_access - expected_ids}"
    )
    assert found_policy == expected_ids, (
        f"Plane 2 policy sidecars mismatch: missing={expected_ids - found_policy}, extra={found_policy - expected_ids}"
    )
    assert expected_ids.issubset(found_drift), (
        f"Plane 2 drift profiles missing data concepts: {expected_ids - found_drift}"
    )

    # Verify drift distributions[].observed_profile.row_count agrees with actual CSV row counts (fail-closed)
    for cid in sorted(data_concepts.keys()):
        drift_doc = json.loads(check_utf8_no_bom_lf(drift_root / f"{cid}.json"))
        distributions = drift_doc.get("distributions")
        assert isinstance(distributions, list) and len(distributions) >= 1, (
            f"Drift profile for {cid} missing non-empty distributions[]: {drift_doc}"
        )
        checked_row_count = False
        for dist_entry in distributions:
            if not isinstance(dist_entry, dict):
                continue
            obs = dist_entry.get("observed_profile") or {}
            if "row_count" in obs:
                target_ref = str(dist_entry.get("target_ref", "")).lstrip("/")
                assert target_ref, f"Drift distribution for {cid} missing target_ref: {dist_entry}"
                dist_path = (KNOWLEDGE_DIR / target_ref).resolve()
                assert dist_path.is_relative_to(KNOWLEDGE_DIR.resolve()) and dist_path.is_file(), (
                    f"Drift distribution target_ref for {cid} not found: {target_ref!r}"
                )
                _, rows = read_csv_rows(dist_path)
                assert int(obs["row_count"]) == len(rows), (
                    f"Drift profile row_count for {cid} ({obs['row_count']}) != "
                    f"CSV rows of {target_ref} ({len(rows)})"
                )
                checked_row_count = True
        assert checked_row_count, (
            f"Drift profile for {cid} had no distribution with observed_profile.row_count: {distributions}"
        )


def test_t3_quarantine_regla_ref_links_to_valid_odkn_rule_and_crosswalk() -> None:
    """Every `regla_ref` in quarantine CSV and `rule_ref` in crosswalk CSVs resolves to a `Rule` concept."""
    _, q_rows = read_csv_rows(PROCESSED_DIR / "mediciones_cuarentena.csv")
    refs: set[str] = {r["regla_ref"].strip() for r in q_rows if r.get("regla_ref", "").strip()}
    assert refs, "Quarantine CSV has no regla_ref entries"

    for cw_csv in sorted((KNOWLEDGE_DIR / "crosswalks" / "data").glob("*.csv")):
        headers, rows = read_csv_rows(cw_csv)
        if "rule_ref" in headers:
            for r in rows:
                val = r.get("rule_ref", "").strip()
                if val:
                    refs.add(val)

    for ref in sorted(refs):
        target = KNOWLEDGE_DIR / ref.lstrip("/")
        assert target.is_file(), f"Rule reference does not resolve on disk: {ref!r}"
        fm, _, _ = parse_markdown_frontmatter(target)
        assert fm is not None and fm.get("type") == "Rule", (
            f"Rule reference {ref!r} target must have type='Rule', got {fm.get('type') if fm else None!r}"
        )


def test_t3_dashboard_synced_downloads_match_processed_csv_and_parquet(
    ensure_dashboard_synced: Path,
) -> None:
    """Synced downloadable CSV & Parquet in `dashboard/public/data/` match `data/processed/` row counts."""
    _, pq = require_pyarrow()
    _, proc_rows = read_csv_rows(PROCESSED_DIR / "mediciones_calidad_aire.csv")
    proc_pq_rows = pq.read_table(PROCESSED_DIR / "mediciones_calidad_aire.parquet").num_rows
    assert len(proc_rows) == proc_pq_rows

    synced_csvs = sorted(ensure_dashboard_synced.rglob("*.csv"))
    synced_pqs = sorted(ensure_dashboard_synced.rglob("*.parquet"))
    assert synced_csvs and synced_pqs

    csv_row_counts = [len(read_csv_rows(p)[1]) for p in synced_csvs]
    pq_row_counts = [pq.read_table(p).num_rows for p in synced_pqs]

    assert len(proc_rows) in csv_row_counts, (
        f"No synced CSV in {ensure_dashboard_synced} matches processed measurements row count {len(proc_rows)}; "
        f"found counts={csv_row_counts}"
    )
    assert proc_pq_rows in pq_row_counts, (
        f"No synced Parquet in {ensure_dashboard_synced} matches processed measurements row count {proc_pq_rows}; "
        f"found counts={pq_row_counts}"
    )


def test_t3_map_and_search_deep_links_filter_territorio_and_estaciones(
    dashboard_server: MountedSiteServer,
    open_tracked_page: Callable[..., tuple[Any, PageTelemetry]],
) -> None:
    """`/territorio/?depto=02` filters to La Paz (showing La Paz & El Alto), and `/` search navigates cleanly."""
    page, telemetry = open_tracked_page(viewport=VIEWPORTS["desktop"])

    # 1. Deep link from Resumen map -> /territorio/?depto=02
    goto_and_wait(page, dashboard_server.url_for("territorio/?depto=02"))
    wait_for_page_hydration(page)
    lp_ctx = extract_active_main_context(page)
    lp_text = lp_ctx["visibleTextExclSelect"]
    assert "La Paz" in lp_text and "El Alto" in lp_text, (
        f"Expected /territorio/?depto=02 active visible content (excl. <select>) to display "
        f"La Paz and El Alto; got {lp_text[:300]!r}"
    )
    assert any(
        re.search(r"La Paz", opt["text"], re.I) or opt["value"] == "02"
        for opt in lp_ctx["selectedOptions"]
    ), f"Expected selected <select> option on /territorio/?depto=02 to reflect La Paz; got {lp_ctx['selectedOptions']}"
    assert lp_ctx["activeTables"] and lp_ctx["activeTables"][0], (
        "Expected active visible table rows on /territorio/?depto=02"
    )
    assert all(re.search(r"La Paz", row, re.I) for row in lp_ctx["activeTables"][0]), (
        f"Expected active visible table on /territorio/?depto=02 to be filtered to La Paz; "
        f"rows={lp_ctx['activeTables'][0]}"
    )

    # 2. Search <dialog> from Resumen -> query Potosí -> follow result link
    goto_and_wait(page, dashboard_server.url_for(""))
    dialog = open_search_dialog(page)
    search_input = dialog.locator('input[type="search"], input[type="text"], input:not([type])').first
    search_input.fill("Potosí")
    dialog.locator("a[href]").first.wait_for(state="visible", timeout=5000)
    first_result = dialog.locator("a[href]", has_text=re.compile(r"Potos[ií]", re.I)).first
    assert first_result.count() > 0, "Search dialog returned no result link matching 'Potosí'"
    prev_url = page.url
    first_result.click()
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
    telemetry.assert_clean()


def test_t3_datos_http_downloads_match_processed_artifacts_while_ui_hides_audit_columns(
    dashboard_server: MountedSiteServer,
    open_tracked_page: Callable[..., tuple[Any, PageTelemetry]],
) -> None:
    """`/datos/` HTTP 200 CSV & Parquet downloads match `data/processed/` while UI hides internal/code columns."""
    _, pq = require_pyarrow()
    page, telemetry = open_tracked_page(viewport=VIEWPORTS["desktop"])
    goto_and_wait(page, dashboard_server.url_for("datos/"))

    # UI table headers hide audit/code columns
    headers = page.evaluate(
        """() => Array.from(document.querySelectorAll('main table thead th'))
            .map(th => (th.innerText || th.textContent || '').trim())"""
    )
    assert headers and all(not FORBIDDEN_VISIBLE_TABLE_HEADERS_RE.search(h) for h in headers), (
        f"UI table on /datos/ exposed forbidden internal header: {headers}"
    )

    # Fetch CSV and Parquet downloads via Playwright HTTP client
    csv_hrefs = page.locator('main a[href$=".csv"], main a[href*=".csv?"]').evaluate_all(
        "els => els.map(a => a.href)"
    )
    pq_hrefs = page.locator('main a[href$=".parquet"], main a[href*=".parquet?"]').evaluate_all(
        "els => els.map(a => a.href)"
    )
    assert csv_hrefs and pq_hrefs, "Missing CSV or Parquet download links on /datos/"

    _, proc_meas_rows = read_csv_rows(PROCESSED_DIR / "mediciones_calidad_aire.csv")
    csv_counts: list[int] = []
    for url in csv_hrefs:
        resp = page.request.get(url)
        assert resp.status == 200, f"Download failed ({resp.status}): {url}"
        raw = resp.body()
        assert not raw.startswith(b"\xef\xbb\xbf"), f"Downloaded CSV has UTF-8 BOM: {url}"
        assert b"\r\n" not in raw, f"Downloaded CSV has CRLF: {url}"
        parsed_rows = list(csv.reader(io.StringIO(raw.decode("utf-8"), newline="")))
        assert len(parsed_rows) >= 2
        csv_counts.append(len(parsed_rows) - 1)

    pq_counts: list[int] = []
    for url in pq_hrefs:
        resp = page.request.get(url)
        assert resp.status == 200, f"Download failed ({resp.status}): {url}"
        tbl = pq.read_table(io.BytesIO(resp.body()))
        assert tbl.num_rows >= 1
        pq_counts.append(tbl.num_rows)

    assert len(proc_meas_rows) in csv_counts, (
        f"Downloaded CSVs ({csv_counts}) did not include full processed measurements ({len(proc_meas_rows)} rows)"
    )
    assert len(proc_meas_rows) in pq_counts, (
        f"Downloaded Parquets ({pq_counts}) did not include full processed measurements ({len(proc_meas_rows)} rows)"
    )
    telemetry.assert_clean()


def test_t3_deploy_pages_static_knowledge_and_nojekyll_bundle_alignment() -> None:
    """Artifacts co-hosted by `.github/workflows/deploy-pages.yml` exist in `knowledge/` with `.nojekyll` step."""
    wf_text = check_utf8_no_bom_lf(WORKFLOWS_DIR / "deploy-pages.yml")
    assert "dashboard/dist/knowledge" in wf_text
    assert ".nojekyll" in wf_text

    for rel in (
        "index.md",
        "datasets/datapackage.yaml",
        ".odkn/drift/_run.json",
    ):
        assert (KNOWLEDGE_DIR / rel).is_file(), (
            f"Co-hosted ODKN bundle artifact missing: knowledge/{rel}"
        )


def test_t3_readme_bundles_yaml_identity_aligns_with_knowledge_index() -> None:
    """`README.md` `datos-bo/bundles.yaml` snippet agrees with `knowledge/index.md` identity & subpath."""
    readme = check_utf8_no_bom_lf(REPO_ROOT / "README.md")
    fm, _, _ = parse_markdown_frontmatter(KNOWLEDGE_DIR / "index.md")
    assert fm is not None
    x_odkn = fm.get("x-odkn", {})

    blocks = re.findall(r"```ya?ml\s*\n(.*?)```", readme, flags=re.S | re.I)
    snippet = None
    for b in blocks:
        if "calidad-aire-bo" in b and "subpath" in b:
            parsed = parse_yaml_strict(b, source_label="README bundles.yaml")
            snippet = parsed[0] if isinstance(parsed, list) else parsed
            break
    assert isinstance(snippet, dict), "Missing bundles.yaml snippet in README.md"
    bundle_id = snippet["id"]
    assert bundle_id == "calidad-aire-bo"
    assert x_odkn.get("did") == f"did:web:datos.bo:{bundle_id}"
    assert x_odkn.get("base_uri") == f"https://datos.bo/bundles/{bundle_id}/"
    assert snippet.get("subpath") == "knowledge"
    assert (REPO_ROOT / snippet["subpath"] / "index.md").is_file()


def test_t3_consolidated_kaggle_aligns_with_processed_measurements() -> None:
    """`data/consolidated/air_quality_consolidated.csv` aligns cleanly with `data/processed/` without outliers."""
    _, cons_rows = read_csv_rows(CONSOLIDATED_DIR / "air_quality_consolidated.csv")
    _, proc_rows = read_csv_rows(PROCESSED_DIR / "mediciones_calidad_aire.csv")
    report = json.loads(check_utf8_no_bom_lf(PROCESSED_DIR / "reconciliation_report.json"))
    valid_total = int(report["accounting"]["valid_total"])
    processed_total = int(report["accounting"]["processed_total"])

    # Consolidated Kaggle file holds either all processed rows or all valid rows (zero quarantined outliers)
    assert len(cons_rows) in {valid_total, processed_total}, (
        f"Consolidated Kaggle row count ({len(cons_rows)}) should equal processed_total ({processed_total}) "
        f"or valid_total ({valid_total}); processed CSV has {len(proc_rows)}"
    )
    cons_vals = [float(r["valor_ica"]) for r in cons_rows]
    assert min(cons_vals) > 0.0 and max(cons_vals) <= 500.0
