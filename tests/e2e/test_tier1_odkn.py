"""Tier 1 Opaque-Box Functional E2E Tests — ODKN v0.4 / OKF v0.3 Bundle & Docs (Features F7–F10).

Covers:
- F7: ODKN root (`calidad-aire-bo`, `did:web:datos.bo:calidad-aire-bo`, `TLP:CLEAR`, `status: draft`,
      ZERO `verified[]`, frontmatter-free `log.md` and subdir `index.md`) & Plane 0 contracts/SHA-256
- F8: Plane 1 datasets, classifications, XKOS crosswalks to `datos-bo/ine-dpa`, Contract-First variables,
      rules, DuckDB Attested Computations, sources
- F9: Plane 2 `.odkn/{access,policy,drift}` sidecars (no leading `/` in access refs) & all 5 strict CLI gates
      (`validate_okf.py`, `odkn validate`, `odkn schema-index`, `odkn pack`+`verify`, `odkn mcp serve` NDJSON)
- F10: `README.md` documentation & ready-to-paste `datos-bo/bundles.yaml` YAML snippet
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from ._helpers import (
    ALLOWED_FUENTE_CODIGOS,
    BOLIVIA_DEPARTMENTS,
    CANONICAL_CITIES,
    ICA_LEVEL_NAMES,
    KNOWLEDGE_DIR,
    OUT_OF_SCOPE_TOKENS,
    PROCESSED_DIR,
    RAW_MMAYA_TYPO_FUENTE,
    REPO_ROOT,
    RFC3339_RE,
    SCRIPTS_DIR,
    as_list,
    check_utf8_no_bom_lf,
    discover_odkn_concepts,
    extract_computation_sql,
    parse_markdown_frontmatter,
    parse_yaml_strict,
    read_csv_rows,
    run_odkn_mcp_session,
    run_uv,
    sha256_file,
)

# ===========================================================================
# Feature F7 — ODKN Bundle Root & Plane 0 Contracts (7 tests)
# ===========================================================================


def test_f7_root_index_identity_and_okf_envelope() -> None:
    """`knowledge/index.md` declares canonical ODKN v0.4 / OKF v0.3 identity & zero `verified[]`."""
    root_index = KNOWLEDGE_DIR / "index.md"
    fm, _, _ = parse_markdown_frontmatter(root_index)
    assert fm is not None, "knowledge/index.md must have YAML frontmatter"

    assert fm.get("okf_version") == "0.3" and isinstance(fm.get("okf_version"), str), (
        f"okf_version must be exact string '0.3', got {fm.get('okf_version')!r}"
    )
    assert fm.get("license") == "CC-BY-4.0", f"Unexpected license: {fm.get('license')!r}"
    assert fm.get("status") == "draft", f"Bundle root status must be 'draft', got {fm.get('status')!r}"
    assert "verified" not in fm, "Agent-generated knowledge/index.md MUST NOT contain verified[]"

    gen = fm.get("generated")
    assert isinstance(gen, dict) and gen.get("by") and RFC3339_RE.match(str(gen.get("at", ""))), (
        f"knowledge/index.md generated provenance invalid: {gen!r}"
    )

    x_odkn = fm.get("x-odkn")
    assert isinstance(x_odkn, dict), "knowledge/index.md missing x-odkn mapping"
    assert x_odkn.get("did") == "did:web:datos.bo:calidad-aire-bo", (
        f"Unexpected x-odkn.did: {x_odkn.get('did')!r}"
    )
    assert x_odkn.get("base_uri") == "https://datos.bo/bundles/calidad-aire-bo/", (
        f"Unexpected x-odkn.base_uri: {x_odkn.get('base_uri')!r}"
    )
    assert x_odkn.get("tlp_ceiling") == "TLP:CLEAR", (
        f"Unexpected x-odkn.tlp_ceiling: {x_odkn.get('tlp_ceiling')!r}"
    )

    type_map = x_odkn.get("type_map", {})
    assert type_map.get("Classification") == "data" and type_map.get("Crosswalk") == "data", (
        f"x-odkn.type_map must map Classification->data and Crosswalk->data; got {type_map!r}"
    )

    prefixes = x_odkn.get("prefixes", {})
    assert prefixes.get("ine-dpa") == "https://datos.bo/bundles/ine-dpa/", (
        f"x-odkn.prefixes must declare ine-dpa -> https://datos.bo/bundles/ine-dpa/; got {prefixes!r}"
    )


def test_f7_subdir_indexes_and_log_md_frontmatter_free() -> None:
    """`knowledge/log.md` and every subdirectory `index.md` have ZERO YAML frontmatter."""
    log_md = KNOWLEDGE_DIR / "log.md"
    fm_log, body_log, _ = parse_markdown_frontmatter(log_md)
    assert fm_log is None, "knowledge/log.md MUST NOT contain YAML frontmatter"
    date_headings = re.findall(r"^##\s+(\d{4}-\d{2}-\d{2})\b", body_log, flags=re.M)
    assert len(date_headings) >= 1, (
        "knowledge/log.md must contain at least one `## YYYY-MM-DD` changelog heading"
    )
    assert date_headings == sorted(date_headings, reverse=True), (
        f"knowledge/log.md headings must be newest-first, got {date_headings}"
    )

    subdir_indexes = [
        p
        for p in sorted(KNOWLEDGE_DIR.rglob("index.md"))
        if p != KNOWLEDGE_DIR / "index.md"
        and not p.relative_to(KNOWLEDGE_DIR).parts[0].startswith(".")
    ]
    assert len(subdir_indexes) >= 2, (
        f"Expected >=2 subdirectory index.md files under knowledge/*/, found {len(subdir_indexes)}"
    )
    for idx_path in subdir_indexes:
        fm, _, _ = parse_markdown_frontmatter(idx_path)
        assert fm is None, f"Subdirectory index {idx_path} MUST NOT contain YAML frontmatter"


def test_f7_zero_verified_arrays_and_tlp_clear_on_all_concepts() -> None:
    """Every concept Markdown under `knowledge/` has `status: draft`, `TLP:CLEAR`, `generated`, and NO `verified[]`."""
    concepts = discover_odkn_concepts(KNOWLEDGE_DIR)
    assert len(concepts) >= 10, f"Expected >=10 concepts in knowledge/, found {len(concepts)}"

    forbidden_tlp = {"TLP:GREEN", "TLP:AMBER", "TLP:AMBER+STRICT", "TLP:RED"}
    for cid, (path, fm, _) in concepts.items():
        assert "verified" not in fm, f"Agent-generated concept {cid} ({path}) MUST NOT have verified[]"
        assert fm.get("status") == "draft", (
            f"Agent-generated concept {cid} must have status='draft', got {fm.get('status')!r}"
        )
        gen = fm.get("generated")
        assert isinstance(gen, dict) and gen.get("by") and RFC3339_RE.match(str(gen.get("at", ""))), (
            f"Concept {cid} has invalid generated provenance: {gen!r}"
        )
        tags = fm.get("tags", [])
        assert isinstance(tags, list), f"Concept {cid} tags must be a list"
        assert "TLP:CLEAR" in tags, f"Concept {cid} missing 'TLP:CLEAR' tag (tags={tags!r})"
        assert not (forbidden_tlp & set(tags)), (
            f"Concept {cid} carries TLP tag above bundle ceiling: {tags!r}"
        )


def test_f7_plane0_datapackage_and_table_schemas_valid() -> None:
    """`knowledge/datasets/datapackage.yaml` resolves all CSV resources, bytes, SHA-256, and `*.schema.json`."""
    dp_path = KNOWLEDGE_DIR / "datasets" / "datapackage.yaml"
    dp_text = check_utf8_no_bom_lf(dp_path)
    dp = parse_yaml_strict(dp_text, source_label=str(dp_path))
    assert isinstance(dp, dict), "datapackage.yaml must be a YAML mapping"
    resources = dp.get("resources")
    assert isinstance(resources, list) and len(resources) >= 3, (
        f"datapackage.yaml must declare >=3 resources, got {resources!r}"
    )

    for res in resources:
        rel_path = res.get("path")
        assert isinstance(rel_path, str) and rel_path, f"Resource missing path: {res}"
        csv_file = (dp_path.parent / rel_path).resolve()
        assert csv_file.is_file(), f"datapackage resource not found on disk: {csv_file}"
        check_utf8_no_bom_lf(csv_file)

        if "bytes" in res:
            assert csv_file.stat().st_size == res["bytes"], (
                f"Byte mismatch for {rel_path}: datapackage={res['bytes']} vs disk={csv_file.stat().st_size}"
            )
        if "hash" in res:
            raw_hash = str(res["hash"]).removeprefix("sha256:")
            assert sha256_file(csv_file) == raw_hash, (
                f"SHA-256 mismatch for {rel_path}: datapackage={raw_hash} vs disk={sha256_file(csv_file)}"
            )

        schema_ref = res.get("schema")
        if isinstance(schema_ref, str):
            schema_file = (dp_path.parent / schema_ref).resolve()
            assert schema_file.is_file(), f"Referenced Table Schema not found: {schema_file}"
            schema_obj = json.loads(check_utf8_no_bom_lf(schema_file))
            fields = schema_obj.get("fields", [])
            assert isinstance(fields, list) and len(fields) >= 1, (
                f"Table Schema {schema_file.name} missing fields[]"
            )
            csv_headers, _ = read_csv_rows(csv_file)
            schema_names = [f["name"] for f in fields]
            assert schema_names == csv_headers, (
                f"Table Schema {schema_file.name} fields != CSV headers of {csv_file.name}"
            )


def test_f7_plane0_odcs_contracts_valid_and_aligned() -> None:
    """`knowledge/datasets/*.odcs.yaml` declares valid ODCS v3.0.2 DataContracts aligned to CSV headers."""
    odcs_files = sorted((KNOWLEDGE_DIR / "datasets").glob("*.odcs.yaml"))
    assert len(odcs_files) >= 1, "Expected >=1 ODCS contract (`*.odcs.yaml`) in knowledge/datasets/"

    for odcs_path in odcs_files:
        doc = parse_yaml_strict(check_utf8_no_bom_lf(odcs_path), source_label=str(odcs_path))
        assert doc.get("apiVersion") == "v3.0.2", (
            f"{odcs_path.name} apiVersion must be 'v3.0.2', got {doc.get('apiVersion')!r}"
        )
        assert doc.get("kind") == "DataContract", (
            f"{odcs_path.name} kind must be 'DataContract', got {doc.get('kind')!r}"
        )
        schemas = doc.get("schema")
        assert isinstance(schemas, list) and schemas, f"{odcs_path.name} missing schema[]"
        for entry in schemas:
            props = entry.get("properties", [])
            assert isinstance(props, list) and props, f"ODCS schema entry missing properties: {entry}"
            prop_names = [p["name"] for p in props]
            phys = entry.get("physicalName") or entry.get("name")
            if phys:
                candidates = [
                    KNOWLEDGE_DIR / "datasets" / phys,
                    KNOWLEDGE_DIR / "datasets" / "data" / phys,
                    KNOWLEDGE_DIR / "datasets" / "data" / f"{phys}.csv",
                ]
                csv_match = next((c for c in candidates if c.is_file()), None)
                assert csv_match is not None, (
                    f"ODCS {odcs_path.name} physicalName={phys!r} does not resolve to a local CSV"
                )
                csv_headers, _ = read_csv_rows(csv_match)
                assert prop_names == csv_headers, (
                    f"ODCS {odcs_path.name} properties != CSV headers of {csv_match.name}"
                )


def test_f7_plane0_frontmatter_sha256_and_byte_sizes_verified() -> None:
    """Every `x-odkn.{metadata,contracts,distributions}` entry uses leading `/` and exact SHA-256/bytes."""
    concepts = discover_odkn_concepts(KNOWLEDGE_DIR)
    verified_refs = 0

    for cid, (_, fm, _) in concepts.items():
        x_odkn = fm.get("x-odkn")
        if not isinstance(x_odkn, dict):
            continue
        for section in ("metadata", "contracts", "distributions"):
            items = as_list(x_odkn.get(section))
            for item in items:
                if not isinstance(item, dict) or "path" not in item:
                    continue
                rel = str(item["path"])
                assert rel.startswith("/"), (
                    f"Concept {cid} x-odkn.{section} path MUST start with '/': {rel!r}"
                )
                target = (KNOWLEDGE_DIR / rel.lstrip("/")).resolve()
                assert target.is_relative_to(KNOWLEDGE_DIR.resolve()), (
                    f"Concept {cid} x-odkn.{section} path escapes bundle root: {rel!r}"
                )
                assert target.is_file(), (
                    f"Concept {cid} x-odkn.{section} target missing on disk: {rel!r}"
                )
                if "sha256" in item:
                    expected_sha = str(item["sha256"]).removeprefix("sha256:")
                    actual_sha = sha256_file(target)
                    assert actual_sha == expected_sha, (
                        f"Concept {cid} {section} SHA-256 mismatch for {rel}: "
                        f"frontmatter={expected_sha} vs disk={actual_sha}"
                    )
                if "byte_size" in item:
                    assert target.stat().st_size == item["byte_size"], (
                        f"Concept {cid} {section} byte_size mismatch for {rel}: "
                        f"frontmatter={item['byte_size']} vs disk={target.stat().st_size}"
                    )
                verified_refs += 1

    assert verified_refs >= 6, f"Expected >=6 verified Plane 0 references in frontmatter, got {verified_refs}"


def test_f7_no_senamhi_or_sancalixto_in_knowledge_bundle() -> None:
    """Zero SENAMHI or Observatorio San Calixto contamination anywhere inside `knowledge/`."""
    assert KNOWLEDGE_DIR.is_dir(), f"Expected ODKN bundle directory missing: {KNOWLEDGE_DIR}"
    hits: list[str] = []

    def _scan_text(label: str, text: str) -> None:
        low = text.lower()
        for tok in OUT_OF_SCOPE_TOKENS:
            if tok in low:
                hits.append(f"{label}: matched forbidden out-of-scope token {tok!r}")

    checked_files = 0
    for item in sorted(KNOWLEDGE_DIR.rglob("*")):
        rel = item.relative_to(REPO_ROOT).as_posix()
        _scan_text(f"path:{rel}", rel)
        if not item.is_file():
            continue
        checked_files += 1
        if item.suffix.lower() in {".csv", ".yaml", ".yml", ".json"}:
            _scan_text(rel, check_utf8_no_bom_lf(item))
        elif item.suffix.lower() == ".md":
            fm, _, _ = parse_markdown_frontmatter(item)
            if fm is not None:
                _scan_text(f"frontmatter:{rel}", json.dumps(fm, ensure_ascii=False))

    assert checked_files >= 10, f"Expected >=10 files under knowledge/, found {checked_files}"
    assert not hits, (
        "Out-of-scope SENAMHI/San Calixto contamination found in knowledge/:\n- "
        + "\n- ".join(hits[:15])
    )


# ===========================================================================
# Feature F8 — ODKN Plane 1 Semantic Graph & XKOS Crosswalks (8 tests)
# ===========================================================================


def test_f8_required_datasets_concepts_present() -> None:
    """`knowledge/datasets/*.md` defines canonical `Dataset` concepts for measurements, stations, quarantine."""
    concepts = discover_odkn_concepts(KNOWLEDGE_DIR)
    dataset_concepts = {
        cid: fm for cid, (_, fm, _) in concepts.items() if fm.get("type") == "Dataset"
    }
    expected_ids = {
        "datasets/mediciones_calidad_aire",
        "datasets/estaciones_calidad_aire",
        "datasets/mediciones_cuarentena",
    }
    missing = sorted(expected_ids - set(dataset_concepts.keys()))
    assert not missing, (
        f"Missing required Dataset concepts: {missing}; found {sorted(dataset_concepts.keys())}"
    )

    for cid in expected_ids:
        x_odkn = dataset_concepts[cid].get("x-odkn", {})
        assert as_list(x_odkn.get("distributions")), f"Dataset {cid} missing x-odkn.distributions[]"
        assert as_list(x_odkn.get("contracts")), f"Dataset {cid} missing x-odkn.contracts[]"
        assert as_list(x_odkn.get("metadata")), f"Dataset {cid} missing x-odkn.metadata[]"
        cov = x_odkn.get("coverage")
        assert isinstance(cov, dict) and cov, f"Dataset {cid} missing x-odkn.coverage"


def test_f8_required_classifications_present_and_complete() -> None:
    """`knowledge/classifications/*.md` defines `niveles_ica`, `banderas_calidad`, and `redes_monitoreo`."""
    concepts = discover_odkn_concepts(KNOWLEDGE_DIR)
    cls_concepts = {
        cid: fm for cid, (_, fm, _) in concepts.items() if fm.get("type") == "Classification"
    }
    expected = {
        "classifications/niveles_ica",
        "classifications/banderas_calidad",
        "classifications/redes_monitoreo",
    }
    missing = sorted(expected - set(cls_concepts.keys()))
    assert not missing, (
        f"Missing required Classification concepts: {missing}; found {sorted(cls_concepts.keys())}"
    )

    def _dist_csv(cid: str) -> Path:
        dists = as_list(cls_concepts[cid].get("x-odkn", {}).get("distributions"))
        assert dists, f"Classification {cid} missing distributions[]"
        return KNOWLEDGE_DIR / str(dists[0]["path"]).lstrip("/")

    # niveles_ica: 6 codes "1".."6"
    h_ica, r_ica = read_csv_rows(_dist_csv("classifications/niveles_ica"))
    code_col = next((c for c in h_ica if "cod" in c.lower()), h_ica[0])
    assert {r[code_col].strip() for r in r_ica} == set(ICA_LEVEL_NAMES.keys()), (
        f"niveles_ica classification must cover codes 1..6; got {[r[code_col] for r in r_ica]}"
    )

    # banderas_calidad: valido + registros_insuficientes
    h_band, r_band = read_csv_rows(_dist_csv("classifications/banderas_calidad"))
    b_col = next((c for c in h_band if "cod" in c.lower()), h_band[0])
    assert {"valido", "registros_insuficientes"}.issubset({r[b_col].strip() for r in r_band})

    # redes_monitoreo: 3 air-quality networks only (no SENAMHI/San Calixto)
    h_red, r_red = read_csv_rows(_dist_csv("classifications/redes_monitoreo"))
    red_col = next((c for c in h_red if "cod" in c.lower()), h_red[0])
    red_codes = {r[red_col].strip() for r in r_red}
    assert red_codes == ALLOWED_FUENTE_CODIGOS, (
        f"redes_monitoreo must contain exactly {ALLOWED_FUENTE_CODIGOS}, got {red_codes}"
    )


def test_f8_xkos_crosswalks_link_to_ine_dpa_departamentos_and_municipios() -> None:
    """XKOS `Crosswalk` concepts link to `ine-dpa:departamentos`, `ine-dpa:municipios`, and `redes_monitoreo`."""
    concepts = discover_odkn_concepts(KNOWLEDGE_DIR)
    cw_concepts = {
        cid: fm for cid, (_, fm, _) in concepts.items() if fm.get("type") == "Crosswalk"
    }
    assert len(cw_concepts) >= 3, (
        f"Expected >=3 Crosswalk concepts (deptos, munis, fuentes), found {sorted(cw_concepts.keys())}"
    )

    link_blobs = {
        cid: json.dumps(
            {
                "lineage": as_list(fm.get("x-odkn", {}).get("lineage")),
                "relations": as_list(fm.get("x-odkn", {}).get("relations")),
            },
            ensure_ascii=False,
        )
        for cid, fm in cw_concepts.items()
    }
    assert any("ine-dpa:departamentos" in blob for blob in link_blobs.values()), (
        f"No Crosswalk declares lineage or relations to ine-dpa:departamentos; links={link_blobs}"
    )
    assert any("ine-dpa:municipios" in blob for blob in link_blobs.values()), (
        f"No Crosswalk declares lineage or relations to ine-dpa:municipios; links={link_blobs}"
    )

    required_cw_cols = {"source_code", "target_code", "valid_from", "valid_to", "cardinality"}
    for cid, fm in cw_concepts.items():
        dists = as_list(fm.get("x-odkn", {}).get("distributions"))
        assert dists, f"Crosswalk {cid} missing distributions[]"
        csv_path = KNOWLEDGE_DIR / str(dists[0]["path"]).lstrip("/")
        headers, rows = read_csv_rows(csv_path)
        assert required_cw_cols.issubset(set(headers)), (
            f"Crosswalk {cid} CSV missing required XKOS columns {required_cw_cols - set(headers)}"
        )
        assert len(rows) >= 3, f"Crosswalk {cid} CSV unexpectedly sparse ({len(rows)} rows)"


def test_f8_crosswalk_ine_dpa_codes_exact_match() -> None:
    """Crosswalk CSVs preserve exact 9 INE depto codes, 12 city muni codes, and raw MMAyA typo mapping."""
    concepts = discover_odkn_concepts(KNOWLEDGE_DIR)
    cw_concepts = {
        cid: fm for cid, (_, fm, _) in concepts.items() if fm.get("type") == "Crosswalk"
    }

    found_depto = False
    found_muni = False
    found_fuente = False

    for cid, fm in cw_concepts.items():
        x_odkn = fm.get("x-odkn", {})
        dists = as_list(x_odkn.get("distributions"))
        assert dists, f"Crosswalk {cid} missing distributions[]"
        csv_path = KNOWLEDGE_DIR / str(dists[0]["path"]).lstrip("/")
        _, rows = read_csv_rows(csv_path)
        targets = {r["target_code"] for r in rows}
        link_str = json.dumps(
            {
                "lineage": as_list(x_odkn.get("lineage")),
                "relations": as_list(x_odkn.get("relations")),
            },
            ensure_ascii=False,
        )

        if "ine-dpa:departamentos" in link_str or "depto" in cid or "departamento" in cid:
            found_depto = True
            assert set(BOLIVIA_DEPARTMENTS.keys()).issubset(targets), (
                f"Department crosswalk {cid} missing official 2-digit codes: "
                f"{sorted(set(BOLIVIA_DEPARTMENTS.keys()) - targets)}"
            )
        if "ine-dpa:municipios" in link_str or "muni" in cid:
            found_muni = True
            assert set(CANONICAL_CITIES.keys()).issubset(targets), (
                f"Municipality crosswalk {cid} missing official 6-digit codes: "
                f"{sorted(set(CANONICAL_CITIES.keys()) - targets)}"
            )
        if "fuente" in cid or "redes" in cid:
            found_fuente = True
            typo_matches = [
                r
                for r in rows
                if r["source_code"] == RAW_MMAYA_TYPO_FUENTE
                and r["target_code"] == "monica_siarh_mmaya"
            ]
            assert typo_matches, (
                f"Raw source crosswalk {cid} must map exact MMAyA typo+trailing space to monica_siarh_mmaya"
            )

    assert found_depto and found_muni and found_fuente, (
        f"Expected all 3 crosswalks (depto={found_depto}, muni={found_muni}, fuente={found_fuente})"
    )


def test_f8_contract_first_variables_and_deterministic_schema_index() -> None:
    """`knowledge/variables/*.md` use Contract-First `#fragment` refs and `variables/index.md` has Schema Index."""
    concepts = discover_odkn_concepts(KNOWLEDGE_DIR)
    var_concepts = {
        cid: fm for cid, (_, fm, _) in concepts.items() if fm.get("type") == "Variable"
    }
    assert len(var_concepts) >= 6, (
        f"Expected >=6 Contract-First Variable concepts, found {len(var_concepts)}"
    )

    var_names_blob = " ".join(var_concepts.keys()).lower()
    for key_var in ("valor_ica", "codigo_ine_depto", "codigo_ine_muni", "calidad_bandera"):
        assert key_var in var_names_blob, (
            f"Missing Variable concept for {key_var!r}; found {sorted(var_concepts.keys())}"
        )

    for cid, fm in var_concepts.items():
        resource = fm.get("resource")
        assert isinstance(resource, str) and resource.startswith("/") and "#" in resource, (
            f"Variable {cid} must use Contract-First local `#fragment` resource link, got {resource!r}"
        )
        file_part = resource.split("#", 1)[0].lstrip("/")
        assert (KNOWLEDGE_DIR / file_part).is_file(), (
            f"Variable {cid} resource file does not exist: {resource!r}"
        )

    var_index = KNOWLEDGE_DIR / "variables" / "index.md"
    fm_idx, body_idx, _ = parse_markdown_frontmatter(var_index)
    assert fm_idx is None, "knowledge/variables/index.md MUST NOT have YAML frontmatter"
    assert "## Schema Index" in body_idx and "|" in body_idx, (
        "knowledge/variables/index.md must contain a populated `## Schema Index` Markdown table"
    )


def test_f8_analytical_rules_exist_and_resolve_from_quarantine() -> None:
    """`knowledge/rules/*.md` defines >=2 `Rule` concepts and resolves every quarantine `regla_ref`."""
    concepts = discover_odkn_concepts(KNOWLEDGE_DIR)
    rule_concepts = {
        cid: fm for cid, (_, fm, _) in concepts.items() if fm.get("type") == "Rule"
    }
    assert len(rule_concepts) >= 2, (
        f"Expected >=2 Rule concepts under knowledge/rules/, found {sorted(rule_concepts.keys())}"
    )

    _, q_rows = read_csv_rows(PROCESSED_DIR / "mediciones_cuarentena.csv")
    regla_refs = {r["regla_ref"].strip() for r in q_rows if r["regla_ref"].strip()}
    assert regla_refs, "mediciones_cuarentena.csv must populate regla_ref"
    for ref in regla_refs:
        assert ref.startswith("/"), f"Quarantine regla_ref must start with '/': {ref!r}"
        target = KNOWLEDGE_DIR / ref.lstrip("/")
        assert target.is_file(), f"Quarantine regla_ref does not resolve inside knowledge/: {ref!r}"
        fm_rule, _, _ = parse_markdown_frontmatter(target)
        assert fm_rule is not None and fm_rule.get("type") == "Rule", (
            f"Quarantine regla_ref {ref!r} target must have type: Rule"
        )


def test_f8_attested_computations_duckdb_structure() -> None:
    """`knowledge/computations/*.md` has >=2 DuckDB `Attested Computation` concepts with 1 SQL block each."""
    concepts = discover_odkn_concepts(KNOWLEDGE_DIR)
    comp_concepts = {
        cid: (path, fm, body)
        for cid, (path, fm, body) in concepts.items()
        if fm.get("type") == "Attested Computation"
    }
    assert len(comp_concepts) >= 2, (
        f"Expected >=2 Attested Computation concepts under knowledge/computations/, "
        f"found {sorted(comp_concepts.keys())}"
    )

    saw_all_varchar = False
    for cid, (path, fm, _) in comp_concepts.items():
        assert fm.get("runtime") == "duckdb", (
            f"Computation {cid} must declare runtime='duckdb', got {fm.get('runtime')!r}"
        )
        assert "computation" not in fm, (
            f"Computation {cid} must not duplicate SQL in frontmatter `computation:` (use `# Computation` body)"
        )
        sql = extract_computation_sql(path)
        if "all_varchar" in sql.lower() or "varchar" in sql.lower():
            saw_all_varchar = True
        if "crosswalks/" in sql.lower():
            assert "left join" in sql.lower(), (
                f"Computation {cid} joining crosswalks should use LEFT JOIN to avoid silent row drops"
            )

    assert saw_all_varchar, (
        "At least one Attested Computation must use `all_varchar=true` / VARCHAR casting to protect INE leading zeros"
    )


def test_f8_concept_sources_resolve_cleanly() -> None:
    """Every `sources[]` entry across all concepts uses either an HTTP(S) URL or an existing bundle path."""
    concepts = discover_odkn_concepts(KNOWLEDGE_DIR)
    checked = 0
    for cid, (_, fm, _) in concepts.items():
        sources = fm.get("sources") or []
        for src in sources:
            if isinstance(src, str):
                ref = src
            elif isinstance(src, dict):
                ref = str(src.get("resource") or src.get("url") or src.get("href") or "")
            else:
                continue
            if not ref:
                continue
            if ref.startswith(("http://", "https://")):
                checked += 1
            elif ref.startswith("/"):
                path_part = ref.split("#", 1)[0].lstrip("/")
                assert (KNOWLEDGE_DIR / path_part).is_file(), (
                    f"Concept {cid} source path does not resolve inside knowledge/: {ref!r}"
                )
                checked += 1
    assert checked >= 3, f"Expected >=3 verifiable sources[] references across bundle, got {checked}"


# ===========================================================================
# Feature F9 — ODKN Plane 2 Sidecars & All 5 Strict CLI Gates (7 tests)
# ===========================================================================


def _data_plane_concept_ids() -> set[str]:
    concepts = discover_odkn_concepts(KNOWLEDGE_DIR)
    return {
        cid
        for cid, (_, fm, _) in concepts.items()
        if fm.get("type") in {"Dataset", "Classification", "Crosswalk"}
    }


def test_f9_plane2_access_descriptors_valid_and_no_leading_slash() -> None:
    """Every data concept has a `.odkn/access/*.access.json` (v0.4, relative refs without leading `/`)."""
    data_cids = _data_plane_concept_ids()
    assert len(data_cids) >= 6

    access_dir = KNOWLEDGE_DIR / ".odkn" / "access"
    assert access_dir.is_dir(), f"Missing Plane 2 access directory: {access_dir}"

    for cid in sorted(data_cids):
        access_file = access_dir / f"{cid}.access.json"
        assert access_file.is_file(), f"Missing access descriptor for {cid}: {access_file}"
        doc = json.loads(check_utf8_no_bom_lf(access_file))
        assert doc.get("schema_version") == "0.4", (
            f"{access_file.name} schema_version must be '0.4', got {doc.get('schema_version')!r}"
        )
        assert doc.get("concept_id") == cid and not str(doc.get("concept_id")).endswith(".md"), (
            f"{access_file.name} concept_id mismatch: expected {cid!r}, got {doc.get('concept_id')!r}"
        )
        resources = doc.get("resources")
        assert isinstance(resources, list) and resources, f"{access_file.name} missing resources[]"
        for res in resources:
            dist_ref = str(res.get("distribution_ref", ""))
            assert dist_ref and not dist_ref.startswith("/"), (
                f"{access_file.name} distribution_ref MUST NOT start with '/': {dist_ref!r}"
            )
            assert (KNOWLEDGE_DIR / dist_ref).is_file(), (
                f"{access_file.name} distribution_ref not found: {dist_ref!r}"
            )
            if "contract_ref" in res and res["contract_ref"] is not None:
                c_ref = str(res["contract_ref"])
                assert not c_ref.startswith("/"), (
                    f"{access_file.name} contract_ref MUST NOT start with '/': {c_ref!r}"
                )
            assert res.get("connector_id"), f"{access_file.name} missing connector_id"
            max_bytes = res.get("max_bytes_hint")
            assert isinstance(max_bytes, int) and max_bytes >= 1, (
                f"{access_file.name} max_bytes_hint must be int >= 1, got {max_bytes!r}"
            )


def test_f9_plane2_policy_hints_non_authoritative_l0() -> None:
    """Every data concept has a `.odkn/policy/*.policy.json` (v0.3, `authoritative: false`, `L0`)."""
    data_cids = _data_plane_concept_ids()
    policy_dir = KNOWLEDGE_DIR / ".odkn" / "policy"
    assert policy_dir.is_dir(), f"Missing Plane 2 policy directory: {policy_dir}"

    for cid in sorted(data_cids):
        policy_file = policy_dir / f"{cid}.policy.json"
        assert policy_file.is_file(), f"Missing policy hint for {cid}: {policy_file}"
        doc = json.loads(check_utf8_no_bom_lf(policy_file))
        assert doc.get("schema_version") == "0.3", (
            f"{policy_file.name} schema_version must be '0.3', got {doc.get('schema_version')!r}"
        )
        assert doc.get("authoritative") is False, (
            f"{policy_file.name} authoritative MUST be False"
        )
        assert doc.get("access_tier_hint") == "L0", (
            f"{policy_file.name} access_tier_hint must be 'L0', got {doc.get('access_tier_hint')!r}"
        )
        guard = doc.get("client_guardrails", {})
        assert guard.get("allow_external_llm_context") is True, (
            f"{policy_file.name} allow_external_llm_context must be True"
        )
        assert guard.get("has_personal_data") is False, (
            f"{policy_file.name} has_personal_data must be False"
        )


def test_f9_plane2_drift_profiles_present_and_ok() -> None:
    """`knowledge/.odkn/drift/_run.json` reports 0 drift, 0 errors, and matching per-concept profiles."""
    drift_dir = KNOWLEDGE_DIR / ".odkn" / "drift"
    run_json = drift_dir / "_run.json"
    assert run_json.is_file(), f"Missing Plane 2 drift summary: {run_json}"
    summary = json.loads(check_utf8_no_bom_lf(run_json))
    assert summary.get("drifted_count") == 0, f"Drift detected in _run.json: {summary}"
    assert summary.get("error_count") == 0, f"Drift profile errors in _run.json: {summary}"
    assert int(summary.get("concepts_checked", 0)) >= 3, (
        f"Expected >=3 concepts_checked in _run.json, got {summary}"
    )

    per_concept_files = [
        p for p in sorted(drift_dir.rglob("*.json")) if p.name != "_run.json"
    ]
    assert len(per_concept_files) >= 3, "Expected >=3 per-concept drift profile JSON files"
    for pf in per_concept_files:
        doc = json.loads(check_utf8_no_bom_lf(pf))
        assert doc.get("status") == "ok", f"Drift profile {pf} status != 'ok': {doc.get('status')!r}"


def test_f9_gate1_validate_okf_strict_zero_errors_zero_warnings() -> None:
    """Gate 1: `scripts/validate_okf.py --strict --json knowledge` exits 0 with 0 errors & 0 warnings."""
    proc = run_uv(
        ["python", str(SCRIPTS_DIR / "validate_okf.py"), "--strict", "--json", str(KNOWLEDGE_DIR)]
    )
    assert proc.returncode == 0, (
        f"Gate 1 validate_okf.py --strict failed (exit {proc.returncode}):\n"
        f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    )
    payload = json.loads(proc.stdout)
    if isinstance(payload, dict):
        if "errors" in payload and isinstance(payload["errors"], int):
            assert payload["errors"] == 0 and payload.get("warnings", 0) == 0, payload
        elif "summary" in payload and isinstance(payload["summary"], dict):
            assert payload["summary"].get("errors", 0) == 0
            assert payload["summary"].get("warnings", 0) == 0
        elif "findings" in payload and isinstance(payload["findings"], list):
            bad = [
                f
                for f in payload["findings"]
                if str(f.get("severity", "")).lower() in {"error", "warning"}
            ]
            assert not bad, f"Gate 1 reported error/warning findings: {bad}"
    elif isinstance(payload, list):
        bad = [
            f
            for f in payload
            if isinstance(f, dict) and str(f.get("severity", "")).lower() in {"error", "warning"}
        ]
        assert not bad, f"Gate 1 reported error/warning findings: {bad}"


def test_f9_gate2_odkn_validate_strict_crosswalk_empty_findings() -> None:
    """Gate 2: `odkn validate --check-crosswalk --strict --json knowledge` exits 0 with `[]`."""
    proc = run_uv(
        ["odkn", "validate", "--check-crosswalk", "--strict", "--json", str(KNOWLEDGE_DIR)]
    )
    assert proc.returncode == 0, (
        f"Gate 2 odkn validate failed (exit {proc.returncode}):\n"
        f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    )
    findings = json.loads(proc.stdout)
    assert findings == [], f"Gate 2 odkn validate returned non-empty findings: {findings}"


def test_f9_gate3_odkn_schema_index_check_unchanged() -> None:
    """Gate 3: `odkn schema-index --check knowledge` exits 0 with `unchanged`."""
    proc = run_uv(["odkn", "schema-index", "--check", str(KNOWLEDGE_DIR)])
    assert proc.returncode == 0, (
        f"Gate 3 odkn schema-index --check failed (exit {proc.returncode}):\n"
        f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    )
    combined = (proc.stdout + proc.stderr).lower()
    assert "unchanged" in combined or "up to date" in combined, (
        f"Gate 3 `odkn schema-index --check` output did not confirm unchanged status:\n"
        f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    )


def test_f9_gate4_and_gate5_pack_verify_and_mcp_stdio_smoke(tmp_path: Path) -> None:
    """Gate 4 (`odkn pack` + `odkn verify --all`) & Gate 5 (`odkn mcp serve` NDJSON smoke)."""
    tarball = tmp_path / "calidad-aire-bo.tar.gz"
    pack_proc = run_uv(["odkn", "pack", str(KNOWLEDGE_DIR), "-o", str(tarball)])
    assert pack_proc.returncode == 0, (
        f"Gate 4 odkn pack failed (exit {pack_proc.returncode}):\n{pack_proc.stderr}\n{pack_proc.stdout}"
    )
    assert tarball.is_file() and tarball.stat().st_size > 0, "Packed tarball missing or empty"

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
    assert verify_proc.returncode == 0, (
        f"Gate 4 odkn verify failed (exit {verify_proc.returncode}):\n{verify_proc.stderr}\n{verify_proc.stdout}"
    )
    plans = json.loads(verify_proc.stdout)
    assert isinstance(plans, list) and len(plans) >= 10, (
        f"Expected >=10 verified concept plans, got {len(plans) if isinstance(plans, list) else plans}"
    )
    for item in plans:
        assert item.get("ok") is True, f"Concept failed odkn verify: {item}"
        assert item.get("effective_tlp") == "TLP:CLEAR", (
            f"Concept effective_tlp != TLP:CLEAR: {item}"
        )

    # Gate 5: NDJSON MCP stdio smoke (initialize, tools/list, list_concepts)
    responses = run_odkn_mcp_session(
        KNOWLEDGE_DIR,
        [
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2024-11-05",
                    "clientInfo": {"name": "e2e-tier1", "version": "1.0"},
                },
            },
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "list_concepts", "arguments": {}},
            },
        ],
    )
    init_res = responses[0].get("result", {})
    assert init_res.get("protocolVersion") == "2024-11-05", f"Unexpected MCP init: {responses[0]}"
    assert init_res.get("serverInfo", {}).get("name") == "odkn-mcp"

    tools = responses[1].get("result", {}).get("tools", [])
    tool_names = {t.get("name") for t in tools if isinstance(t, dict)}
    expected_tools = {
        "list_concepts",
        "get_concept",
        "get_trust_report",
        "get_access_descriptor",
        "get_governance_hint",
        "get_schema_markdown",
    }
    assert expected_tools.issubset(tool_names), (
        f"MCP tools/list missing tools: {expected_tools - tool_names}"
    )

    concepts_list = responses[2].get("result", {}).get("concepts", [])
    concept_ids = {
        c.get("concept_id") if isinstance(c, dict) else str(c) for c in concepts_list
    }
    assert "datasets/mediciones_calidad_aire" in concept_ids, (
        f"MCP list_concepts missing datasets/mediciones_calidad_aire; got {sorted(concept_ids)[:15]}"
    )


# ===========================================================================
# Feature F10 — Documentation & `datos-bo/bundles.yaml` Snippet (5 tests)
# ===========================================================================


def _extract_bundles_yaml_entry(readme_text: str) -> dict:
    blocks = re.findall(r"```ya?ml\s*\n(.*?)```", readme_text, flags=re.S | re.I)
    for block in blocks:
        if "calidad-aire-bo" in block and ("subpath" in block or "repo" in block):
            parsed = parse_yaml_strict(block, source_label="README.md bundles.yaml snippet")
            if isinstance(parsed, list) and parsed and isinstance(parsed[0], dict):
                return parsed[0]
            if isinstance(parsed, dict):
                if "bundles" in parsed and isinstance(parsed["bundles"], list) and parsed["bundles"]:
                    return parsed["bundles"][0]
                return parsed
    raise AssertionError(
        "README.md must contain a fenced ```yaml``` snippet for `datos-bo/bundles.yaml` with `id: calidad-aire-bo`"
    )


def test_f10_readme_exists_and_replaces_legacy_template() -> None:
    """`README.md` replaces the legacy template and documents architecture, pipeline, ODKN, and dashboard."""
    readme = check_utf8_no_bom_lf(REPO_ROOT / "README.md")
    assert "# github_actions_etl_template" not in readme, (
        "README.md still contains the legacy template title `# github_actions_etl_template`"
    )
    assert len(readme.splitlines()) >= 30, "README.md is unexpectedly short"
    low = readme.lower()
    for topic in ("calidad-aire-bo", "odkn", "dashboard", "knowledge"):
        assert topic in low, f"README.md missing documentation topic: {topic!r}"


def test_f10_readme_contains_valid_datos_bo_bundles_yaml_snippet() -> None:
    """`README.md` embeds a valid YAML snippet ready to paste into `datos-bo/bundles.yaml`."""
    readme = check_utf8_no_bom_lf(REPO_ROOT / "README.md")
    entry = _extract_bundles_yaml_entry(readme)
    assert isinstance(entry, dict) and entry.get("id") == "calidad-aire-bo"


def test_f10_bundles_yaml_snippet_fields_match_datos_bo_schema() -> None:
    """Parsed `bundles.yaml` snippet matches `datos-bo` catalog schema fields."""
    readme = check_utf8_no_bom_lf(REPO_ROOT / "README.md")
    entry = _extract_bundles_yaml_entry(readme)
    assert entry.get("id") == "calidad-aire-bo"
    assert entry.get("title"), "bundles.yaml snippet missing title"
    assert "andres-chirinos/air-quality-lapaz" in str(entry.get("repo", "")), (
        f"bundles.yaml repo mismatch: {entry.get('repo')!r}"
    )
    assert "sha" in entry and entry["sha"], "bundles.yaml snippet missing sha"
    assert entry.get("subpath") == "knowledge", (
        f"bundles.yaml subpath must be 'knowledge', got {entry.get('subpath')!r}"
    )
    assert entry.get("status") in {"active", "draft"}, (
        f"bundles.yaml status invalid: {entry.get('status')!r}"
    )
    max_mb = entry.get("max_size_mb")
    assert isinstance(max_mb, (int, float)) and 0 < max_mb <= 50, (
        f"bundles.yaml max_size_mb must be <=50, got {max_mb!r}"
    )
    attributions = entry.get("attributions")
    assert isinstance(attributions, list) and len(attributions) >= 3, (
        f"bundles.yaml attributions must list >=3 Bolivian air-quality sources, got {attributions!r}"
    )
    attr_text = " ".join(str(a) for a in attributions).lower()
    assert any(tok in attr_text for tok in ("gamlp", "la paz")), "Missing GAMLP attribution"
    assert any(tok in attr_text for tok in ("mmaya", "siarh", "monica")), "Missing MMAyA/SIARH attribution"
    assert "potos" in attr_text, "Missing Red MONICA Potosí attribution"


def test_f10_readme_documents_canonical_bundle_identity_and_gates() -> None:
    """`README.md` documents DID, base_uri, strict validation commands, and GitHub Pages URL."""
    readme = check_utf8_no_bom_lf(REPO_ROOT / "README.md")
    for token in (
        "did:web:datos.bo:calidad-aire-bo",
        "https://datos.bo/bundles/calidad-aire-bo/",
        "odkn validate",
        "validate_okf.py",
        "www.andreschirinos.com/air-quality-lapaz/",
    ):
        assert token in readme, f"README.md missing canonical reference {token!r}"


def test_f10_readme_utf8_no_bom_lf() -> None:
    """`README.md` uses UTF-8 without BOM and pure LF line endings."""
    text = check_utf8_no_bom_lf(REPO_ROOT / "README.md")
    assert text.strip(), "README.md must not be empty"
