"""Comprehensive validation and integrity tests for the calidad-aire-bo ODKN v0.4 / OKF v0.3 bundle."""

from __future__ import annotations

import csv
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import duckdb
import pytest
import yaml

from air_quality_bo.build_odkn import (
    BUNDLE_BASE_URI,
    BUNDLE_DID,
    BUNDLE_ID,
    BUNDLE_LICENSE,
    OKF_VERSION,
    build_bundle,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
KNOWLEDGE_DIR = REPO_ROOT / "knowledge"
PROCESSED_DIR = REPO_ROOT / "data" / "processed"
REFERENCE_DIR = REPO_ROOT / "data" / "reference" / "ine_dpa"
README_PATH = REPO_ROOT / "README.md"
VALIDATE_OKF_SCRIPT = REPO_ROOT / "scripts" / "validate_okf.py"


def _odkn_bin() -> str:
    candidate = Path(sys.executable).parent / "odkn"
    return str(candidate) if candidate.exists() else "odkn"


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _parse_frontmatter(md_path: Path) -> tuple[dict[str, Any] | None, str]:
    text = md_path.read_text(encoding="utf-8")
    if not text.startswith("---\n"):
        return None, text
    parts = text.split("---\n", 2)
    assert len(parts) == 3, f"Malformed frontmatter delimiters in {md_path}"
    data = yaml.safe_load(parts[1])
    assert isinstance(data, dict), f"Frontmatter must be a mapping in {md_path}"
    return data, parts[2]


# ---------------------------------------------------------------------------
# 1. Five Strict ODKN / OKF Gates
# ---------------------------------------------------------------------------


def test_gate1_validate_okf_strict() -> None:
    proc = subprocess.run(
        [sys.executable, str(VALIDATE_OKF_SCRIPT), "--strict", "--json", str(KNOWLEDGE_DIR)],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"validate_okf.py failed:\n{proc.stdout}\n{proc.stderr}"
    payload = json.loads(proc.stdout)
    assert payload["errors"] == 0
    assert payload["warnings"] == 0
    assert payload["files_checked"] >= 25


def test_gate2_odkn_validate_crosswalk_strict() -> None:
    proc = subprocess.run(
        [_odkn_bin(), "validate", "--check-crosswalk", "--strict", "--json", str(KNOWLEDGE_DIR)],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"odkn validate failed:\n{proc.stdout}\n{proc.stderr}"
    findings = json.loads(proc.stdout)
    assert findings == [], f"Expected zero ODKN findings, got: {findings}"


def test_gate3_odkn_schema_index_check() -> None:
    proc = subprocess.run(
        [_odkn_bin(), "schema-index", "--check", str(KNOWLEDGE_DIR)],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"odkn schema-index --check failed:\n{proc.stdout}\n{proc.stderr}"
    assert "unchanged" in proc.stdout.lower()


def test_gate4_odkn_pack_and_verify_discovery(tmp_path: Path) -> None:
    archive_path = tmp_path / f"{BUNDLE_ID}.tar.gz"
    pack_proc = subprocess.run(
        [_odkn_bin(), "pack", str(KNOWLEDGE_DIR), "-o", str(archive_path)],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert pack_proc.returncode == 0, f"odkn pack failed:\n{pack_proc.stdout}\n{pack_proc.stderr}"
    assert archive_path.exists() and archive_path.stat().st_size > 0

    verify_proc = subprocess.run(
        [
            _odkn_bin(),
            "verify",
            "--all",
            "--min-trust",
            "discovery",
            "--no-default-trust-config",
            "--json",
            str(archive_path),
        ],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert verify_proc.returncode == 0, f"odkn verify failed:\n{verify_proc.stdout}\n{verify_proc.stderr}"
    plans = json.loads(verify_proc.stdout)
    assert isinstance(plans, list) and len(plans) == 22
    for plan in plans:
        assert plan["ok"] is True, f"Concept verification failed: {plan}"
        assert plan["bundle_tlp_ceiling"] == "TLP:CLEAR"
        assert plan["effective_tlp"] == "TLP:CLEAR"
        assert plan["allow_external_llm_context"] is True


def test_gate5_odkn_mcp_serve_offline_smoke() -> None:
    requests = [
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "pytest-odkn-smoke", "version": "0.1"},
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
                "name": "get_access_descriptor",
                "arguments": {"concept_id": "datasets/mediciones_calidad_aire"},
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 5,
            "method": "tools/call",
            "params": {
                "name": "get_governance_hint",
                "arguments": {"concept_id": "datasets/mediciones_calidad_aire"},
            },
        },
    ]
    payload = "\n".join(json.dumps(r) for r in requests) + "\n"
    proc = subprocess.run(
        [
            _odkn_bin(),
            "mcp",
            "serve",
            "--bundle",
            str(KNOWLEDGE_DIR),
            "--min-trust",
            "discovery",
            "--no-default-trust-config",
        ],
        cwd=str(REPO_ROOT),
        input=payload,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"odkn mcp serve failed:\n{proc.stdout}\n{proc.stderr}"
    responses = [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]
    by_id = {resp["id"]: resp for resp in responses}

    assert by_id[1]["result"]["serverInfo"]["name"] == "odkn-mcp"
    assert by_id[1]["result"]["capabilities"]["experimental"]["odkn"]["bundle_tlp_ceiling"] == "TLP:CLEAR"

    tool_names = {t["name"] for t in by_id[2]["result"]["tools"]}
    assert {
        "list_concepts",
        "get_concept",
        "get_trust_report",
        "get_access_descriptor",
        "get_governance_hint",
        "get_schema_markdown",
    }.issubset(tool_names)

    concepts = by_id[3]["result"]["concepts"]
    assert len(concepts) == 22
    assert "datasets/mediciones_calidad_aire" in concepts
    assert "crosswalks/municipios_a_ine_dpa" in concepts
    assert "computations/resumen_nacional_departamental" in concepts

    descriptor = by_id[4]["result"]["descriptor"]
    assert descriptor["schema_version"] == "0.4"
    assert descriptor["resources"][0]["distribution_ref"] == "datasets/data/mediciones_calidad_aire.csv"

    hint = by_id[5]["result"]["hint"]
    assert hint["schema_version"] == "0.3"
    assert hint["authoritative"] is False
    assert hint["access_tier_hint"] == "L0"
    assert hint["client_guardrails"]["allow_external_llm_context"] is True


# ---------------------------------------------------------------------------
# 2. Root, Concept Frontmatter, Trust & TLP Invariants
# ---------------------------------------------------------------------------


def test_root_identity_and_frontmatter_invariants() -> None:
    root_md = KNOWLEDGE_DIR / "index.md"
    fm, _ = _parse_frontmatter(root_md)
    assert fm is not None
    assert fm["okf_version"] == OKF_VERSION
    assert isinstance(fm["okf_version"], str)
    assert fm["license"] == BUNDLE_LICENSE
    assert fm["status"] == "draft"
    assert "verified" not in fm
    assert "generated" in fm and "by" in fm["generated"] and "at" in fm["generated"]

    xodkn = fm["x-odkn"]
    assert xodkn["did"] == BUNDLE_DID
    assert xodkn["base_uri"] == BUNDLE_BASE_URI
    assert xodkn["tlp_ceiling"] == "TLP:CLEAR"
    assert xodkn["trust_policy"] == "gradual"
    assert xodkn["type_map"] == {"Classification": "data", "Crosswalk": "data"}
    for prefix in ("dct", "dcat", "skos", "prov", "wd", "ine-dpa", "calidad-aire-bo"):
        assert prefix in xodkn["prefixes"]


def test_no_verified_anywhere_and_subdir_indexes_frontmatter_free() -> None:
    no_fm_paths = {
        KNOWLEDGE_DIR / "log.md",
        KNOWLEDGE_DIR / "datasets" / "index.md",
        KNOWLEDGE_DIR / "classifications" / "index.md",
        KNOWLEDGE_DIR / "crosswalks" / "index.md",
        KNOWLEDGE_DIR / "variables" / "index.md",
        KNOWLEDGE_DIR / "rules" / "index.md",
        KNOWLEDGE_DIR / "computations" / "index.md",
    }
    for path in no_fm_paths:
        assert path.exists(), f"Missing required navigation file: {path}"
        fm, _ = _parse_frontmatter(path)
        assert fm is None, f"Subdir index/log MUST NOT have YAML frontmatter: {path}"

    data_concept_ids: list[str] = []
    for md_path in sorted(KNOWLEDGE_DIR.rglob("*.md")):
        if ".odkn" in md_path.parts or md_path in no_fm_paths:
            continue
        fm, _ = _parse_frontmatter(md_path)
        assert fm is not None, f"Concept missing YAML frontmatter: {md_path}"
        assert "verified" not in fm, f"Agent-authored bundle MUST NOT contain verified[]: {md_path}"
        assert fm.get("status") == "draft", f"Concept must be status: draft: {md_path}"
        assert isinstance(fm.get("generated"), dict), f"Concept missing generated block: {md_path}"
        if md_path != KNOWLEDGE_DIR / "index.md":
            tags = fm.get("tags") or []
            assert "TLP:CLEAR" in tags, f"Concept missing TLP:CLEAR tag: {md_path}"
            ctype = fm.get("type")
            if ctype in ("Dataset", "Classification", "Crosswalk"):
                rel_id = md_path.relative_to(KNOWLEDGE_DIR).with_suffix("").as_posix()
                data_concept_ids.append(rel_id)

    assert len(data_concept_ids) == 9
    for cid in data_concept_ids:
        access_path = KNOWLEDGE_DIR / ".odkn" / "access" / f"{cid}.access.json"
        policy_path = KNOWLEDGE_DIR / ".odkn" / "policy" / f"{cid}.policy.json"
        drift_path = KNOWLEDGE_DIR / ".odkn" / "drift" / f"{cid}.json"
        assert access_path.exists(), f"Missing access descriptor: {access_path}"
        assert policy_path.exists(), f"Missing policy hint: {policy_path}"
        assert drift_path.exists(), f"Missing drift profile: {drift_path}"

        acc = json.loads(access_path.read_text(encoding="utf-8"))
        assert acc["schema_version"] == "0.4"
        assert acc["concept_id"] == cid
        for res in acc["resources"]:
            assert not res["distribution_ref"].startswith("/")
            assert not res["contract_ref"].startswith("/")
            assert isinstance(res["max_bytes_hint"], int) and res["max_bytes_hint"] >= 1

        pol = json.loads(policy_path.read_text(encoding="utf-8"))
        assert pol["schema_version"] == "0.3"
        assert pol["authoritative"] is False
        assert pol["access_tier_hint"] == "L0"
        assert pol["client_guardrails"] == {
            "allow_external_llm_context": True,
            "has_personal_data": False,
        }

        drift = json.loads(drift_path.read_text(encoding="utf-8"))
        assert drift["status"] == "ok"


# ---------------------------------------------------------------------------
# 3. Encoding, SHA-256 Parity, Size Caps, Scope Isolation & Classification/Crosswalk Coverage
# ---------------------------------------------------------------------------


def test_encoding_parity_size_and_scope_isolation() -> None:
    files = [p for p in KNOWLEDGE_DIR.rglob("*") if p.is_file()]
    total_bytes = sum(p.stat().st_size for p in files)
    assert len(files) < 2000, f"Bundle exceeds 2,000-file cap: {len(files)}"
    assert total_bytes < 50 * 1024 * 1024, f"Bundle exceeds 50 MiB cap: {total_bytes}"

    forbidden = ("senamhi", "san calixto", "san_calixto")
    for p in files:
        raw = p.read_bytes()
        assert not raw.startswith(b"\xef\xbb\xbf"), f"UTF-8 BOM detected in {p}"
        assert b"\r" not in raw, f"CR/CRLF detected in {p}"
        text = raw.decode("utf-8").lower()
        for term in forbidden:
            assert term not in text, f"Out-of-scope reference {term!r} found in {p}"

    for name in (
        "mediciones_calidad_aire.csv",
        "estaciones_calidad_aire.csv",
        "mediciones_cuarentena.csv",
    ):
        src = PROCESSED_DIR / name
        dst = KNOWLEDGE_DIR / "datasets" / "data" / name
        assert dst.exists(), f"Missing dataset distribution: {dst}"
        assert dst.stat().st_size == src.stat().st_size
        assert _sha256_file(dst) == _sha256_file(src)


def test_crosswalk_coverage_and_niveles_ica_palette() -> None:
    with (KNOWLEDGE_DIR / "classifications" / "data" / "niveles_ica.csv").open(encoding="utf-8", newline="") as f:
        niveles = list(csv.DictReader(f))
    assert [r["code"] for r in niveles] == ["1", "2", "3", "4", "5", "6"]
    assert [r["color_hex"] for r in niveles] == [
        "#4F7A65",
        "#A68F32",
        "#C27D2C",
        "#B84A39",
        "#7A4E73",
        "#6E2233",
    ]

    with (KNOWLEDGE_DIR / "crosswalks" / "data" / "municipios_a_ine_dpa.csv").open(encoding="utf-8", newline="") as f:
        muni_cw = {r["source_code"]: r["target_code"] for r in csv.DictReader(f)}
    with (KNOWLEDGE_DIR / "crosswalks" / "data" / "fuentes_crudas_a_redes.csv").open(encoding="utf-8", newline="") as f:
        fuente_cw = {r["source_code"]: r["target_code"] for r in csv.DictReader(f)}

    observed_places: set[str] = set()
    observed_fuentes: set[str] = set()
    for csv_name in ("mediciones_calidad_aire.csv", "mediciones_cuarentena.csv"):
        with (KNOWLEDGE_DIR / "datasets" / "data" / csv_name).open(encoding="utf-8", newline="") as f:
            for row in csv.DictReader(f):
                observed_places.add(row["lugar_nombre_crudo"])
                observed_fuentes.add(row["fuente_cruda"])

    assert observed_places.issubset(muni_cw.keys()), f"Unmapped places: {observed_places - muni_cw.keys()}"
    assert observed_fuentes.issubset(fuente_cw.keys()), f"Unmapped fuentes: {observed_fuentes - fuente_cw.keys()}"
    typo_label = "Sistema de Información Ambienta y de Recursos Hídricos - Ministerio de Medio Ambiente y Agua "
    assert fuente_cw.get(typo_label) == "monica_siarh_mmaya"


# ---------------------------------------------------------------------------
# 4. Live DuckDB Execution of Every Attested Computation SQL Block
# ---------------------------------------------------------------------------


def test_duckdb_computations_reconcile_with_report() -> None:
    report = json.loads((PROCESSED_DIR / "reconciliation_report.json").read_text(encoding="utf-8"))
    accounting = report["accounting"]

    comp_files = sorted(
        p for p in (KNOWLEDGE_DIR / "computations").glob("*.md") if p.name != "index.md"
    )
    assert len(comp_files) == 2

    prev_cwd = os.getcwd()
    try:
        os.chdir(KNOWLEDGE_DIR)
        con = duckdb.connect(":memory:")
        for comp_path in comp_files:
            text = comp_path.read_text(encoding="utf-8")
            sql_blocks = re.findall(r"```sql\n(.*?)\n```", text, flags=re.S)
            assert len(sql_blocks) == 1, f"Expected exactly 1 SQL block in {comp_path}"
            rel = con.execute(sql_blocks[0])
            cols = [d[0] for d in rel.description]
            rows = rel.fetchall()
            assert len(rows) > 0, f"Empty result from {comp_path}"

            if comp_path.name == "resumen_nacional_departamental.md":
                records = [dict(zip(cols, r)) for r in rows]
                depto_codes = [r["codigo_ine_depto"] for r in records]
                assert depto_codes == [f"{i:02d}" for i in range(1, 10)]
                assert all(isinstance(c, str) and len(c) == 2 for c in depto_codes)
                assert sum(r["estaciones"] for r in records) == 16
                assert sum(r["registros_procesados"] for r in records) == accounting["processed_total"]
                assert sum(r["registros_validos"] for r in records) == accounting["valid_total"]
                assert sum(r["registros_insuficientes"] for r in records) == accounting["flagged_insufficient_total"]
                assert sum(r["registros_cuarentena"] for r in records) == accounting["quarantined_total"]
                assert sum(r["registros_brutos_totales"] for r in records) == accounting["raw_total"]

            elif comp_path.name == "series_estaciones_y_estacionalidad.md":
                records = [dict(zip(cols, r)) for r in rows]
                stations = {r["estacion_id"] for r in records}
                assert len(stations) == 16
                assert {r["frecuencia_medicion"] for r in records} == {"horaria", "diaria"}
                assert {r["tiene_hora"] for r in records} == {"true", "false"}
                assert all(
                    isinstance(r["codigo_ine_muni"], str) and len(r["codigo_ine_muni"]) == 6
                    for r in records
                )
                assert sum(r["registros_validos"] for r in records) == accounting["valid_total"]
                assert sum(r["registros_insuficientes"] for r in records) == accounting["flagged_insufficient_total"]
    finally:
        os.chdir(prev_cwd)


# ---------------------------------------------------------------------------
# 5. Deterministic Reproducible Builder Test (Isolated tmp_path)
# ---------------------------------------------------------------------------


def test_build_bundle_is_reproducible_and_valid(tmp_path: Path) -> None:
    report = json.loads((PROCESSED_DIR / "reconciliation_report.json").read_text(encoding="utf-8"))
    ts = report["generated_at"]

    out_dir = tmp_path / "knowledge"
    summary = build_bundle(
        processed_dir=PROCESSED_DIR,
        reference_dir=REFERENCE_DIR,
        output_dir=out_dir,
        generated_at=ts,
        run_odkn_tools=True,
    )
    assert summary["bundle_id"] == BUNDLE_ID
    assert summary["did"] == BUNDLE_DID
    assert summary["base_uri"] == BUNDLE_BASE_URI
    assert summary["temporal_coverage"] == {"start": "2014-03-19", "end": "2026-06-25"}

    # Byte-for-byte parity between fresh isolated build and committed knowledge/
    expected_files = sorted(p.relative_to(KNOWLEDGE_DIR) for p in KNOWLEDGE_DIR.rglob("*") if p.is_file())
    actual_files = sorted(p.relative_to(out_dir) for p in out_dir.rglob("*") if p.is_file())
    assert actual_files == expected_files
    for rel in expected_files:
        assert _sha256_file(out_dir / rel) == _sha256_file(KNOWLEDGE_DIR / rel), f"Non-deterministic file: {rel}"

    val_proc = subprocess.run(
        [_odkn_bin(), "validate", "--check-crosswalk", "--strict", "--json", str(out_dir)],
        cwd=str(tmp_path),
        capture_output=True,
        text=True,
        check=False,
    )
    assert val_proc.returncode == 0
    assert json.loads(val_proc.stdout) == []


# ---------------------------------------------------------------------------
# 6. README.md datos-bo/bundles.yaml Snippet Validation
# ---------------------------------------------------------------------------


def test_readme_bundles_yaml_snippet_is_valid() -> None:
    readme = README_PATH.read_text(encoding="utf-8")
    yaml_blocks = re.findall(r"```yaml\n(.*?)\n```", readme, flags=re.S)
    assert yaml_blocks, "No ```yaml``` code block found in README.md"

    matching_entry: dict[str, Any] | None = None
    for block in yaml_blocks:
        parsed = yaml.safe_load(block)
        if isinstance(parsed, list):
            for item in parsed:
                if isinstance(item, dict) and item.get("id") == BUNDLE_ID:
                    matching_entry = item
                    break

    assert matching_entry is not None, "README.md missing datos-bo/bundles.yaml entry for calidad-aire-bo"
    assert matching_entry["id"] == "calidad-aire-bo"
    assert matching_entry["subpath"] == "knowledge"
    assert matching_entry["status"] == "active"
    assert matching_entry["max_size_mb"] == 50
    assert matching_entry["repo"] == "https://github.com/andres-chirinos/air-quality-lapaz.git"
    assert isinstance(matching_entry["sha"], str) and len(matching_entry["sha"]) > 0
    assert isinstance(matching_entry["attributions"], list) and len(matching_entry["attributions"]) == 4
    for attr in matching_entry["attributions"]:
        assert {"name", "role", "uri"}.issubset(attr.keys())
    notes = str(matching_entry["notes"])
    assert BUNDLE_DID in notes
    assert BUNDLE_BASE_URI in notes


def test_readme_documents_identity_published_urls_and_gates() -> None:
    readme = README_PATH.read_text(encoding="utf-8")
    for required_ref in (
        BUNDLE_DID,
        BUNDLE_BASE_URI,
        "https://www.andreschirinos.com/air-quality-lapaz/",
        "https://www.andreschirinos.com/air-quality-lapaz/knowledge/",
        "validate_okf.py --strict knowledge",
        "odkn validate --check-crosswalk --strict --json knowledge",
        "odkn schema-index --check knowledge",
        "odkn pack knowledge",
        "odkn verify --all --min-trust discovery --no-default-trust-config",
    ):
        assert required_ref in readme, f"README.md missing required reference: {required_ref!r}"


# ---------------------------------------------------------------------------
# 7. Crosswalk Join Fidelity, Quarantine FULL OUTER JOIN & 1:1 Lineage
# ---------------------------------------------------------------------------


def _extract_single_sql(comp_path: Path) -> str:
    text = comp_path.read_text(encoding="utf-8")
    blocks = re.findall(r"```sql\n(.*?)\n```", text, flags=re.S)
    assert len(blocks) == 1, f"Expected exactly 1 SQL block in {comp_path}"
    return blocks[0]


def test_computation_lineage_matches_sql_inputs_1_to_1() -> None:
    series_md = KNOWLEDGE_DIR / "computations" / "series_estaciones_y_estacionalidad.md"
    fm, _ = _parse_frontmatter(series_md)
    assert fm is not None
    lineage_paths = [item["path"] for item in fm["x-odkn"]["lineage"] if "path" in item]
    assert lineage_paths == [
        "/datasets/mediciones_calidad_aire.md",
        "/crosswalks/municipios_a_ine_dpa.md",
        "/crosswalks/fuentes_crudas_a_redes.md",
    ]


def test_crosswalk_ctes_match_all_rows_and_resolve_blank_codes(tmp_path: Path) -> None:
    resumen_sql = _extract_single_sql(KNOWLEDGE_DIR / "computations" / "resumen_nacional_departamental.md")
    series_sql = _extract_single_sql(KNOWLEDGE_DIR / "computations" / "series_estaciones_y_estacionalidad.md")

    # Ensure no broken `WHERE valid_to = ''` remains in either computation
    assert "WHERE valid_to = ''" not in resumen_sql
    assert "WHERE valid_to = ''" not in series_sql

    # 1. Verify all 3 crosswalk CTEs return non-empty rows and match 32,826 / 32,826 rows
    prev_cwd = os.getcwd()
    try:
        os.chdir(KNOWLEDGE_DIR)
        con = duckdb.connect(":memory:")
        deptos_cte = con.execute(
            "SELECT COUNT(*) FROM read_csv('crosswalks/data/departamentos_a_ine_dpa.csv', header=true, all_varchar=true) "
            "WHERE COALESCE(valid_to, '') = ''"
        ).fetchone()[0]
        munis_cte = con.execute(
            "SELECT COUNT(*) FROM read_csv('crosswalks/data/municipios_a_ine_dpa.csv', header=true, all_varchar=true) "
            "WHERE COALESCE(valid_to, '') = ''"
        ).fetchone()[0]
        fuentes_cte = con.execute(
            "SELECT COUNT(*) FROM read_csv('crosswalks/data/fuentes_crudas_a_redes.csv', header=true, all_varchar=true) "
            "WHERE COALESCE(valid_to, '') = ''"
        ).fetchone()[0]
        assert deptos_cte == 10
        assert munis_cte == 14
        assert fuentes_cte == 4

        med_total, depto_matched = con.execute(
            """
            WITH cw AS (
                SELECT source_code, target_code
                FROM read_csv('crosswalks/data/departamentos_a_ine_dpa.csv', header=true, all_varchar=true)
                WHERE COALESCE(valid_to, '') = ''
            )
            SELECT COUNT(*), COUNT(cw.target_code)
            FROM read_csv('datasets/data/mediciones_calidad_aire.csv', header=true, all_varchar=true) AS m
            LEFT JOIN cw ON m.departamento = cw.source_code
            """
        ).fetchone()
        assert (med_total, depto_matched) == (32826, 32826)

        med_total2, muni_matched = con.execute(
            """
            WITH cw AS (
                SELECT source_code, target_code
                FROM read_csv('crosswalks/data/municipios_a_ine_dpa.csv', header=true, all_varchar=true)
                WHERE COALESCE(valid_to, '') = ''
            )
            SELECT COUNT(*), COUNT(cw.target_code)
            FROM read_csv('datasets/data/mediciones_calidad_aire.csv', header=true, all_varchar=true) AS m
            LEFT JOIN cw ON m.lugar_nombre_crudo = cw.source_code
            """
        ).fetchone()
        assert (med_total2, muni_matched) == (32826, 32826)

        med_total3, fuente_matched = con.execute(
            """
            WITH cw AS (
                SELECT source_code, target_code
                FROM read_csv('crosswalks/data/fuentes_crudas_a_redes.csv', header=true, all_varchar=true)
                WHERE COALESCE(valid_to, '') = ''
            )
            SELECT COUNT(*), COUNT(cw.target_code)
            FROM read_csv('datasets/data/mediciones_calidad_aire.csv', header=true, all_varchar=true) AS m
            LEFT JOIN cw ON m.fuente_cruda = cw.source_code
            """
        ).fetchone()
        assert (med_total3, fuente_matched) == (32826, 32826)
    finally:
        os.chdir(prev_cwd)

    # 2. Synthetic blank-code probe on tmp_path copy: verify crosswalks genuinely resolve
    #    '02', '020101', and 'monica_siarh_mmaya' when dataset codes are blanked out
    copy_dir = tmp_path / "knowledge_blank_probe"
    shutil.copytree(KNOWLEDGE_DIR, copy_dir)
    med_csv = copy_dir / "datasets" / "data" / "mediciones_calidad_aire.csv"
    with med_csv.open(encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        fieldnames = list(reader.fieldnames or [])
        rows = list(reader)

    synth_row = dict(rows[0])
    synth_row.update(
        {
            "registro_id": "synth_blank_cw_probe",
            "fecha_hora_registro": "2026-07-01T00:00:00Z",
            "fecha": "2026-07-01",
            "anio": "2026",
            "mes": "7",
            "hora": "",
            "tiene_hora": "false",
            "frecuencia_medicion": "diaria",
            "estacion_id": "synth_lpz_blank_codes",
            "estacion_nombre": "La Paz · Prueba Crosswalk",
            "lugar_nombre_crudo": "LA PAZ",
            "codigo_ine_depto": "",
            "departamento": "La Paz",
            "codigo_ine_muni": "",
            "ciudad": "La Paz",
            "valor_ica": "55.0",
            "nivel_ica_codigo": "2",
            "nivel_ica": "Moderada",
            "fuente_codigo": "",
            "fuente_cruda": "Sistema de Información Ambienta y de Recursos Hídricos - Ministerio de Medio Ambiente y Agua ",
            "calidad_bandera": "valido",
            "es_valido": "true",
        }
    )
    rows.append(synth_row)
    with med_csv.open("w", encoding="utf-8", newline="\n") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)

    prev_cwd = os.getcwd()
    try:
        os.chdir(copy_dir)
        con = duckdb.connect(":memory:")

        res_rel = con.execute(resumen_sql)
        res_cols = [d[0] for d in res_rel.description]
        res_recs = [dict(zip(res_cols, r)) for r in res_rel.fetchall()]
        assert [r["codigo_ine_depto"] for r in res_recs] == [f"{i:02d}" for i in range(1, 10)]
        lpz_row = next(r for r in res_recs if r["codigo_ine_depto"] == "02")
        assert lpz_row["departamento"] == "La Paz"
        assert lpz_row["registros_procesados"] == 24524  # 24,523 baseline + 1 synthetic

        ser_rel = con.execute(series_sql)
        ser_cols = [d[0] for d in ser_rel.description]
        ser_recs = [dict(zip(ser_cols, r)) for r in ser_rel.fetchall()]
        synth_matches = [r for r in ser_recs if r["estacion_id"] == "synth_lpz_blank_codes"]
        assert len(synth_matches) == 1
        assert synth_matches[0]["codigo_ine_muni"] == "020101"
        assert synth_matches[0]["fuente_codigo"] == "monica_siarh_mmaya"
        assert synth_matches[0]["registros_validos"] == 1
    finally:
        os.chdir(prev_cwd)


def test_resumen_preserves_quarantine_only_1_to_0_and_avoids_double_counting(tmp_path: Path) -> None:
    resumen_sql = _extract_single_sql(KNOWLEDGE_DIR / "computations" / "resumen_nacional_departamental.md")

    # Scenario A: Quarantine-only 1:0 row (SIN_ASIGNACION_TERRITORIAL) ONLY in mediciones_cuarentena.csv
    copy_a = tmp_path / "knowledge_q_only"
    shutil.copytree(KNOWLEDGE_DIR, copy_a)
    cua_csv_a = copy_a / "datasets" / "data" / "mediciones_cuarentena.csv"
    with cua_csv_a.open(encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        cua_fields = list(reader.fieldnames or [])
        cua_rows = list(reader)
    unmapped_q = dict(cua_rows[0])
    unmapped_q.update(
        {
            "cuarentena_id": "q_synth_unmapped_1",
            "codigo_ine_depto": "",
            "departamento": "SIN_ASIGNACION_TERRITORIAL",
            "motivo_cuarentena": "valor_ica_no_positivo",
        }
    )
    cua_rows.append(unmapped_q)
    with cua_csv_a.open("w", encoding="utf-8", newline="\n") as f:
        writer = csv.DictWriter(f, fieldnames=cua_fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(cua_rows)

    prev_cwd = os.getcwd()
    try:
        os.chdir(copy_a)
        con = duckdb.connect(":memory:")
        rel = con.execute(resumen_sql)
        cols = [d[0] for d in rel.description]
        recs = [dict(zip(cols, r)) for r in rel.fetchall()]
        assert len(recs) == 10
        assert sum(r["registros_cuarentena"] for r in recs) == 10
        assert sum(r["registros_brutos_totales"] for r in recs) == 32836
        unmapped_rec = next(r for r in recs if r["codigo_ine_depto"] == "SIN_ASIGNACION_TERRITORIAL")
        assert unmapped_rec["departamento"] == "Sin asignación territorial"
        assert unmapped_rec["registros_procesados"] == 0
        assert unmapped_rec["registros_cuarentena"] == 1
        assert unmapped_rec["registros_brutos_totales"] == 1
    finally:
        os.chdir(prev_cwd)

    # Scenario B: Two unmapped raw departamento labels ('' and 'SIN_ASIGNACION_TERRITORIAL')
    # in mediciones_calidad_aire.csv + 1 unmapped quarantine row -> ZERO double-counting
    copy_b = tmp_path / "knowledge_multi_unmapped"
    shutil.copytree(copy_a, copy_b)
    med_csv_b = copy_b / "datasets" / "data" / "mediciones_calidad_aire.csv"
    with med_csv_b.open(encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        med_fields = list(reader.fieldnames or [])
        med_rows = list(reader)
    for idx, raw_depto in enumerate(("", "SIN_ASIGNACION_TERRITORIAL"), start=1):
        row = dict(med_rows[0])
        row.update(
            {
                "registro_id": f"synth_unmapped_med_{idx}",
                "codigo_ine_depto": "",
                "departamento": raw_depto,
                "estacion_id": f"est_unmapped_{idx}",
                "calidad_bandera": "valido",
                "es_valido": "true",
            }
        )
        med_rows.append(row)
    with med_csv_b.open("w", encoding="utf-8", newline="\n") as f:
        writer = csv.DictWriter(f, fieldnames=med_fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(med_rows)

    prev_cwd = os.getcwd()
    try:
        os.chdir(copy_b)
        con = duckdb.connect(":memory:")
        rel = con.execute(resumen_sql)
        cols = [d[0] for d in rel.description]
        recs = [dict(zip(cols, r)) for r in rel.fetchall()]
        unmapped_rows = [r for r in recs if r["codigo_ine_depto"] == "SIN_ASIGNACION_TERRITORIAL"]
        assert len(unmapped_rows) == 1
        assert unmapped_rows[0]["departamento"] == "Sin asignación territorial"
        assert unmapped_rows[0]["registros_procesados"] == 2
        assert unmapped_rows[0]["registros_cuarentena"] == 1
        assert unmapped_rows[0]["registros_brutos_totales"] == 3
        assert sum(r["registros_cuarentena"] for r in recs) == 10
        assert sum(r["registros_brutos_totales"] for r in recs) == 32838
    finally:
        os.chdir(prev_cwd)


# ---------------------------------------------------------------------------
# 8. Builder Fail-Closed Validation & Dynamic Prose Hygiene
# ---------------------------------------------------------------------------


def _copy_processed_fixture(tmp_path: Path, name: str) -> Path:
    dest = tmp_path / name
    dest.mkdir(parents=True, exist_ok=True)
    for fname in (
        "mediciones_calidad_aire.csv",
        "estaciones_calidad_aire.csv",
        "mediciones_cuarentena.csv",
        "reconciliation_report.json",
    ):
        shutil.copyfile(PROCESSED_DIR / fname, dest / fname)
    return dest


def test_build_bundle_fail_closed_validation(tmp_path: Path) -> None:
    # 1. Invalid codigo_ine_depto in estaciones_calidad_aire.csv -> ValueError
    p_depto = _copy_processed_fixture(tmp_path, "bad_est_depto")
    est_path = p_depto / "estaciones_calidad_aire.csv"
    with est_path.open(encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        fields = list(reader.fieldnames or [])
        rows = list(reader)
    rows[0]["codigo_ine_depto"] = "99"
    with est_path.open("w", encoding="utf-8", newline="\n") as f:
        w = csv.DictWriter(f, fieldnames=fields, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    with pytest.raises(ValueError, match="codigo_ine_depto"):
        build_bundle(
            processed_dir=p_depto,
            reference_dir=REFERENCE_DIR,
            output_dir=tmp_path / "out_bad_depto",
            run_odkn_tools=False,
        )

    # 2. Invalid codigo_ine_muni in estaciones_calidad_aire.csv -> ValueError
    p_muni = _copy_processed_fixture(tmp_path, "bad_est_muni")
    est_path = p_muni / "estaciones_calidad_aire.csv"
    with est_path.open(encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        fields = list(reader.fieldnames or [])
        rows = list(reader)
    rows[0]["codigo_ine_muni"] = "999999"
    with est_path.open("w", encoding="utf-8", newline="\n") as f:
        w = csv.DictWriter(f, fieldnames=fields, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    with pytest.raises(ValueError, match="codigo_ine_muni"):
        build_bundle(
            processed_dir=p_muni,
            reference_dir=REFERENCE_DIR,
            output_dir=tmp_path / "out_bad_muni",
            run_odkn_tools=False,
        )

    # 3. Unknown fuente_codigo in mediciones_calidad_aire.csv -> ValueError (not KeyError)
    p_src = _copy_processed_fixture(tmp_path, "bad_fuente")
    med_path = p_src / "mediciones_calidad_aire.csv"
    with med_path.open(encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        fields = list(reader.fieldnames or [])
        rows = list(reader)
    rows[0]["fuente_codigo"] = "red_fantasma"
    with med_path.open("w", encoding="utf-8", newline="\n") as f:
        w = csv.DictWriter(f, fieldnames=fields, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    with pytest.raises(ValueError, match="fuente_codigo"):
        build_bundle(
            processed_dir=p_src,
            reference_dir=REFERENCE_DIR,
            output_dir=tmp_path / "out_bad_src",
            run_odkn_tools=False,
        )

    # 4. Header-only empty mediciones_calidad_aire.csv -> ValueError (not IndexError)
    p_empty = _copy_processed_fixture(tmp_path, "empty_med")
    med_path = p_empty / "mediciones_calidad_aire.csv"
    with med_path.open(encoding="utf-8", newline="") as f:
        header_line = f.readline()
    med_path.write_text(header_line, encoding="utf-8", newline="\n")
    with pytest.raises(ValueError, match="0 data rows"):
        build_bundle(
            processed_dir=p_empty,
            reference_dir=REFERENCE_DIR,
            output_dir=tmp_path / "out_empty_med",
            run_odkn_tools=False,
        )


def test_build_bundle_dynamic_descriptions_on_subset(tmp_path: Path) -> None:
    p_sub = _copy_processed_fixture(tmp_path, "subset_data")

    # Keep only 2 stations (Sucre & Oruro), valid rows only, 0 quarantine rows
    keep_stations = {"sucre_siarh", "oruro_siarh"}
    for fname, keep_filter in (
        ("estaciones_calidad_aire.csv", lambda r: r["estacion_id"] in keep_stations),
        (
            "mediciones_calidad_aire.csv",
            lambda r: r["estacion_id"] in keep_stations and r["es_valido"] == "true",
        ),
        ("mediciones_cuarentena.csv", lambda _r: False),
    ):
        path = p_sub / fname
        with path.open(encoding="utf-8", newline="") as f:
            reader = csv.DictReader(f)
            fields = list(reader.fieldnames or [])
            kept = [r for r in reader if keep_filter(r)]
        with path.open("w", encoding="utf-8", newline="\n") as f:
            w = csv.DictWriter(f, fieldnames=fields, lineterminator="\n")
            w.writeheader()
            w.writerows(kept)

    out_dir = tmp_path / "subset_knowledge"
    build_bundle(
        processed_dir=p_sub,
        reference_dir=REFERENCE_DIR,
        output_dir=out_dir,
        run_odkn_tools=False,
    )

    med_fm, _ = _parse_frontmatter(out_dir / "datasets" / "mediciones_calidad_aire.md")
    est_fm, _ = _parse_frontmatter(out_dir / "datasets" / "estaciones_calidad_aire.md")
    rule_text = (out_dir / "rules" / "normalizacion_fuentes_y_registros_insuficientes.md").read_text(encoding="utf-8")

    assert med_fm is not None and "2 ciudades de los 2 departamentos" in med_fm["description"]
    assert est_fm is not None and "2 estaciones" in est_fm["description"] and "2 ciudades y 2 departamentos" in est_fm["description"]
    assert "lpz_hospital_los_pinos" not in rule_text

