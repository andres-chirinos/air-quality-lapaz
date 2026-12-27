"""Tier 1 Opaque-Box Functional E2E Tests — Data Pipeline & Repo Hygiene (Features F1–F6).

Covers:
- F1: Feature branch & repo hygiene (.gitattributes LF, .gitignore, config UTF-8/LF & .agents untracked, SENAMHI/San Calixto excluded from processed/consolidated)
- F2: Python uv environment (pyproject.toml, uv.lock, pinned odkn v0.5.0, vendored scripts/validate_okf.py)
- F3: Historical gh-pages + live Potosi + ine-dpa reference snapshots & data/raw/manifest.json
- F4: Zero-silent-drop reconciliation, 797 insufficient-data flag, MMAyA typo normalization + fuente_cruda,
      3 La Paz stations disambiguated, quarantine table & reconciliation_report.json
- F5: CSV <-> Parquet parity, UTF-8 without BOM, pure LF, SHA-256 verification
- F6: Air-quality allowlist, Kaggle data/consolidated/ backwards compatibility, pipeline.yml self-hosted compat
"""

from __future__ import annotations

import ast
import json
import math
import re
import subprocess
import tomllib
from pathlib import Path

import pytest

from ._helpers import (
    ALLOWED_FUENTE_CODIGOS,
    ALLOWED_QUARANTINE_MOTIVOS,
    BASELINE_FLOORS,
    BOLIVIA_DEPARTMENTS,
    CANONICAL_CITIES,
    CONSOLIDATED_DIR,
    DATA_DIR,
    GH_PAGES_HISTORICAL_ROWS,
    GH_PAGES_HISTORICAL_SHA256,
    INSUFFICIENT_DATA_OBS,
    ISO_DATE_RE,
    OUT_OF_SCOPE_TOKENS,
    PINNED_ODKN_REV,
    PINNED_ODKN_SUBDIR,
    PROCESSED_DIR,
    RAW_DIR,
    RAW_MMAYA_TYPO_FUENTE,
    REF_INE_DPA_DIR,
    REPO_ROOT,
    REQUIRED_CONSOLIDATED_COLS,
    REQUIRED_PROCESSED_COLS,
    REQUIRED_QUARANTINE_COLS,
    REQUIRED_STATION_COLS,
    RFC3339_RE,
    SCRIPTS_DIR,
    WORKFLOWS_DIR,
    assert_csv_parquet_parity,
    check_utf8_no_bom_lf,
    classify_ica,
    parse_yaml_strict,
    read_csv_rows,
    require_pyarrow,
    run_uv,
    sha256_file,
)

# ===========================================================================
# Feature F1 — Feature Branch & Repo Hygiene (5 tests)
# ===========================================================================


def test_f1_gitattributes_enforces_lf() -> None:
    """`.gitattributes` enforces `* text=auto eol=lf` across repository text files."""
    gitattributes = REPO_ROOT / ".gitattributes"
    text = check_utf8_no_bom_lf(gitattributes)
    matched = False
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        tokens = line.split()
        if tokens[0] == "*" and "text=auto" in tokens[1:] and "eol=lf" in tokens[1:]:
            matched = True
            break
    assert matched, (
        f".gitattributes must contain a global `* text=auto eol=lf` rule; got:\n{text}"
    )


def test_f1_gitignore_covers_astro_and_venv_artifacts() -> None:
    """`.gitignore` ignores Astro build/synced artifacts and `.venv/`."""
    gitignore = REPO_ROOT / ".gitignore"
    assert gitignore.is_file(), "Missing .gitignore at repository root"
    probe_paths = [
        "dashboard/public/data/summary.json",
        "dashboard/dist/index.html",
        "dashboard/node_modules/astro/index.js",
        "dashboard/.astro/types.d.ts",
        ".venv/bin/python",
    ]
    missing: list[str] = []
    for rel_path in probe_paths:
        proc = subprocess.run(
            ["git", "check-ignore", "-q", "--no-index", rel_path],
            cwd=str(REPO_ROOT),
            text=True,
            capture_output=True,
            check=False,
        )
        if proc.returncode != 0:
            missing.append(rel_path)
    assert not missing, (
        f".gitignore does not ignore required generated/venv paths: {missing}"
    )


def test_f1_repo_config_files_utf8_lf_and_agents_untracked() -> None:
    """Repository config files use UTF-8 no-BOM LF and `.agents/` is never tracked in git."""
    for rel_name in (".gitattributes", ".gitignore", "pyproject.toml"):
        cfg_path = REPO_ROOT / rel_name
        text = check_utf8_no_bom_lf(cfg_path)
        assert text.strip(), f"Repository config file is unexpectedly empty: {cfg_path}"

    proc = subprocess.run(
        ["git", "ls-files", ".agents"],
        cwd=str(REPO_ROOT),
        text=True,
        capture_output=True,
        check=False,
    )
    assert proc.returncode == 0, f"`git ls-files .agents` failed: {proc.stderr}"
    tracked = [line for line in proc.stdout.splitlines() if line.strip()]
    assert not tracked, (
        f"Orchestration directory `.agents/` must never be tracked in git; found: {tracked[:10]}"
    )


def test_f1_out_of_scope_and_in_scope_scripts_preserved_valid_python() -> None:
    """Out-of-scope SENAMHI/San Calixto extractors and in-scope scripts remain intact and parseable."""
    expected_scripts = [
        "senamhi_alerts_extract.py",
        "senamhi_hidro_stations_export.py",
        "senamhi_sequias_extract.py",
        "obs_san_calixto_extract.py",
        "lapaz_air_quality_extract.py",
        "monica_siarh_extract.py",
        "potosi_air_quality_extract.py",
        "merge_datasets.py",
        "upload_kaggle.py",
    ]
    for name in expected_scripts:
        script_path = SCRIPTS_DIR / name
        assert script_path.is_file(), f"Required script missing: {script_path}"
        source = script_path.read_text(encoding="utf-8")
        try:
            ast.parse(source, filename=str(script_path))
        except SyntaxError as exc:
            pytest.fail(f"Syntax error in preserved script {script_path}: {exc}")


def test_f1_no_senamhi_or_sancalixto_in_processed_and_consolidated() -> None:
    """Zero SENAMHI or Observatorio San Calixto contamination in `data/processed/` or `data/consolidated/`."""
    hits: list[str] = []

    def _scan_text(label: str, text: str) -> None:
        low = text.lower()
        for tok in OUT_OF_SCOPE_TOKENS:
            if tok in low:
                hits.append(f"{label}: matched forbidden out-of-scope token {tok!r}")

    for folder in (PROCESSED_DIR, CONSOLIDATED_DIR):
        assert folder.is_dir(), f"Expected directory missing: {folder}"
        csv_files = sorted(folder.glob("*.csv"))
        assert csv_files, f"No CSV files found under {folder}"
        for csv_file in csv_files:
            _scan_text(str(csv_file.relative_to(REPO_ROOT)), csv_file.read_text(encoding="utf-8"))

    assert not hits, "Out-of-scope SENAMHI/San Calixto contamination found:\n- " + "\n- ".join(
        hits[:15]
    )


# ===========================================================================
# Feature F2 — Python `uv` Environment & Vendored Validator (5 tests)
# ===========================================================================


def test_f2_pyproject_toml_valid_and_requires_python_312() -> None:
    """`pyproject.toml` declares Python >=3.12 and all required runtime/validation packages."""
    pyproject_path = REPO_ROOT / "pyproject.toml"
    assert pyproject_path.is_file(), "Missing pyproject.toml at repository root"
    data = tomllib.loads(check_utf8_no_bom_lf(pyproject_path))
    project = data.get("project")
    assert isinstance(project, dict), "pyproject.toml missing [project] table"

    req_py = str(project.get("requires-python", ""))
    assert ">=3.12" in req_py, (
        f"[project].requires-python must require >=3.12, got {req_py!r}"
    )

    all_dep_specs: list[str] = list(project.get("dependencies", []))
    for grp in (project.get("optional-dependencies") or {}).values():
        all_dep_specs.extend(grp)
    for grp in (data.get("dependency-groups") or {}).values():
        all_dep_specs.extend(x for x in grp if isinstance(x, str))

    def _norm_pkg(spec: str) -> str:
        name = re.split(r"[\s\[<>=!~;@]", spec.strip(), maxsplit=1)[0]
        return name.lower().replace("_", "-")

    installed_names = {_norm_pkg(s) for s in all_dep_specs if isinstance(s, str)}
    required_pkgs = {
        "duckdb",
        "pandas",
        "pyarrow",
        "requests",
        "pyyaml",
        "jsonschema",
        "click",
        "cryptography",
        "kagglehub",
        "odkn",
        "pytest",
    }
    missing = sorted(required_pkgs - installed_names)
    assert not missing, (
        f"pyproject.toml missing required dependencies: {missing} (found: {sorted(installed_names)})"
    )


def test_f2_pyproject_pins_odkn_exact_commit_and_subdir() -> None:
    """`[tool.uv.sources].odkn` pins exact upstream commit and subdirectory."""
    pyproject_path = REPO_ROOT / "pyproject.toml"
    data = tomllib.loads(check_utf8_no_bom_lf(pyproject_path))
    sources = data.get("tool", {}).get("uv", {}).get("sources", {})
    odkn_src = sources.get("odkn")
    assert isinstance(odkn_src, dict), (
        f"pyproject.toml missing [tool.uv.sources].odkn mapping; found sources={sources!r}"
    )
    assert "andres-chirinos/odkn" in str(odkn_src.get("git", "")), (
        f"odkn git source must point to andres-chirinos/odkn, got {odkn_src.get('git')!r}"
    )
    assert odkn_src.get("rev") == PINNED_ODKN_REV, (
        f"odkn rev mismatch: expected {PINNED_ODKN_REV}, got {odkn_src.get('rev')!r}"
    )
    assert odkn_src.get("subdirectory") == PINNED_ODKN_SUBDIR, (
        f"odkn subdirectory mismatch: expected {PINNED_ODKN_SUBDIR!r}, got {odkn_src.get('subdirectory')!r}"
    )


def test_f2_uv_lock_present_and_consistent() -> None:
    """`uv.lock` exists and passes read-only `uv lock --check`."""
    uv_lock = REPO_ROOT / "uv.lock"
    assert uv_lock.is_file() and uv_lock.stat().st_size > 100, "Missing or empty uv.lock"
    proc = subprocess.run(
        ["uv", "lock", "--check"],
        cwd=str(REPO_ROOT),
        text=True,
        capture_output=True,
        timeout=60,
        check=False,
    )
    assert proc.returncode == 0, (
        f"`uv lock --check` failed (exit {proc.returncode}):\n{proc.stderr}\n{proc.stdout}"
    )


def test_f2_uv_environment_can_import_core_stack_and_run_odkn_cli() -> None:
    """`uv run` imports the full data/ODKN stack and exposes all required `odkn` CLI subcommands."""
    imp = run_uv(
        [
            "python",
            "-c",
            (
                "import duckdb, pandas, pyarrow, yaml, jsonschema, click, "
                "cryptography, requests, kagglehub, odkn; "
                "print(getattr(odkn, '__version__', 'ok'))"
            ),
        ]
    )
    assert imp.returncode == 0, (
        f"Failed importing core stack via `uv run`: {imp.stderr}\n{imp.stdout}"
    )
    cli = run_uv(["odkn", "--help"])
    assert cli.returncode == 0, f"`uv run odkn --help` failed: {cli.stderr}"
    for subcmd in ("validate", "schema-index", "profile", "pack", "verify", "mcp"):
        assert subcmd in cli.stdout, (
            f"Expected subcommand {subcmd!r} in `odkn --help` output:\n{cli.stdout}"
        )


def test_f2_validate_okf_script_vendored_and_executable() -> None:
    """Vendored `scripts/validate_okf.py` parses cleanly and supports `--strict` and `--json`."""
    validator = SCRIPTS_DIR / "validate_okf.py"
    assert validator.is_file(), f"Missing vendored OKF validator: {validator}"
    ast.parse(validator.read_text(encoding="utf-8"), filename=str(validator))
    proc = run_uv(["python", str(validator), "--help"])
    assert proc.returncode == 0, f"`validate_okf.py --help` failed: {proc.stderr}"
    assert "--strict" in proc.stdout and "--json" in proc.stdout, (
        f"validate_okf.py --help must document --strict and --json; got:\n{proc.stdout}"
    )


# ===========================================================================
# Feature F3 — Historical & Live Snapshot Acquisition (5 tests)
# ===========================================================================


def _extract_manifest_entries(manifest_obj: object) -> list[dict]:
    """Normalize `data/raw/manifest.json` entries from list or dict representations."""
    if isinstance(manifest_obj, list):
        return [e for e in manifest_obj if isinstance(e, dict)]
    if isinstance(manifest_obj, dict):
        for key in ("sources", "snapshots", "files", "artifacts"):
            val = manifest_obj.get(key)
            if isinstance(val, list):
                return [e for e in val if isinstance(e, dict)]
            if isinstance(val, dict):
                out = []
                for k, v in val.items():
                    if isinstance(v, dict):
                        entry = dict(v)
                        entry.setdefault("path", k)
                        out.append(entry)
                return out
    return []


def test_f3_raw_manifest_schema_and_hashes_match_disk() -> None:
    """`data/raw/manifest.json` lists raw snapshots whose disk SHA-256 and byte sizes match."""
    manifest_path = RAW_DIR / "manifest.json"
    text = check_utf8_no_bom_lf(manifest_path)
    manifest = json.loads(text)
    entries = _extract_manifest_entries(manifest)
    assert len(entries) >= 2, (
        f"data/raw/manifest.json must describe at least 2 raw snapshots (gh-pages + Potosí), got {len(entries)}"
    )
    for entry in entries:
        rel_path = entry.get("path") or entry.get("file") or entry.get("filename")
        assert rel_path, f"Manifest entry missing path/file key: {entry}"
        candidate = (REPO_ROOT / rel_path) if (REPO_ROOT / rel_path).is_file() else (RAW_DIR / rel_path)
        assert candidate.is_file(), f"Manifest snapshot file not found on disk: {rel_path}"
        if "sha256" in entry:
            actual_sha = sha256_file(candidate)
            assert actual_sha == entry["sha256"], (
                f"SHA-256 mismatch for {rel_path}: manifest={entry['sha256']} vs disk={actual_sha}"
            )
        if "byte_size" in entry or "bytes" in entry:
            expected_bytes = entry.get("byte_size", entry.get("bytes"))
            assert candidate.stat().st_size == expected_bytes, (
                f"Byte size mismatch for {rel_path}: manifest={expected_bytes} vs disk={candidate.stat().st_size}"
            )


def test_f3_historical_gh_pages_snapshot_verified() -> None:
    """Recovered `gh-pages` historical CSV in `data/raw/` has verified SHA-256 and 30,284 rows."""
    assert RAW_DIR.is_dir(), f"Missing raw data directory: {RAW_DIR}"
    matched_csv: Path | None = None
    for csv_path in sorted(RAW_DIR.rglob("*.csv")):
        if sha256_file(csv_path) == GH_PAGES_HISTORICAL_SHA256:
            matched_csv = csv_path
            break
    assert matched_csv is not None, (
        f"No CSV under {RAW_DIR} matches verified gh-pages SHA-256 {GH_PAGES_HISTORICAL_SHA256}"
    )
    _, rows = read_csv_rows(matched_csv)
    assert len(rows) == GH_PAGES_HISTORICAL_ROWS, (
        f"Historical gh-pages snapshot {matched_csv} must have {GH_PAGES_HISTORICAL_ROWS} rows, got {len(rows)}"
    )


def test_f3_live_potosi_snapshot_present_and_uses_ica50() -> None:
    """Live Red MONICA Potosí snapshot exists in `data/raw/` with >=2,551 rows and expected outliers."""
    potosi_csvs = [
        p for p in sorted(RAW_DIR.rglob("*.csv")) if "potosi" in p.name.lower()
    ]
    assert potosi_csvs, f"No Potosí snapshot CSV found under {RAW_DIR}"
    potosi_csv = potosi_csvs[0]
    headers, rows = read_csv_rows(potosi_csv)
    assert len(rows) >= BASELINE_FLOORS["potosi_raw_rows"], (
        f"Potosí snapshot {potosi_csv.name} expected >= {BASELINE_FLOORS['potosi_raw_rows']} rows, got {len(rows)}"
    )
    ica_col = "valor_ica" if "valor_ica" in headers else ("ica50" if "ica50" in headers else None)
    assert ica_col is not None, (
        f"Potosí snapshot missing valor_ica/ica50 column; headers={headers}"
    )

    lugares = {r.get("lugar_nombre", "").upper() for r in rows}
    assert any("TOMAS FRIAS" in s or "UATF" in s for s in lugares), (
        f"Potosí snapshot missing Zone 3 (UATF / Tomas Frias); lugares={sorted(lugares)[:10]}"
    )
    assert any("AVAROA" in s for s in lugares), (
        f"Potosí snapshot missing Zone 4 (Normal Eduardo Avaroa); lugares={sorted(lugares)[:10]}"
    )

    non_pos = 0
    over_500 = 0
    for r in rows:
        raw_v = r.get(ica_col, "").strip()
        if not raw_v:
            continue
        try:
            val = float(raw_v)
        except ValueError:
            continue
        if not math.isfinite(val):
            continue
        if val <= 0:
            non_pos += 1
        elif val > 500:
            over_500 += 1
    assert non_pos >= 4 and over_500 >= 5, (
        f"Potosí raw snapshot expected >=4 non-positive and >=5 >500 raw outliers, "
        f"got non_pos={non_pos}, over_500={over_500}"
    )


def test_f3_ine_dpa_reference_tables_vendored_and_complete() -> None:
    """`data/reference/ine_dpa/{departamentos,municipios}.csv` are vendored with full INE codes and names."""
    deptos_path = REF_INE_DPA_DIR / "departamentos.csv"
    munis_path = REF_INE_DPA_DIR / "municipios.csv"
    assert deptos_path.is_file(), f"Missing vendored INE DPA departments: {deptos_path}"
    assert munis_path.is_file(), f"Missing vendored INE DPA municipalities: {munis_path}"

    d_headers, d_rows = read_csv_rows(deptos_path)
    assert len(d_rows) == 9, f"Expected 9 INE departments, got {len(d_rows)}"
    d_code_col = next((c for c in d_headers if "cod" in c.lower()), d_headers[0])
    d_name_col = next(
        (c for c in d_headers if any(k in c.lower() for k in ("nom", "depto", "depart", "name"))),
        d_headers[1] if len(d_headers) > 1 else d_headers[0],
    )
    d_map = {r[d_code_col].strip(): r[d_name_col].strip() for r in d_rows}
    assert set(d_map.keys()) == set(BOLIVIA_DEPARTMENTS.keys()), (
        f"INE department codes mismatch: {set(d_map.keys())} vs {set(BOLIVIA_DEPARTMENTS.keys())}"
    )
    for code, expected_name in BOLIVIA_DEPARTMENTS.items():
        actual_name = d_map[code]
        assert actual_name and (
            expected_name.lower() in actual_name.lower()
            or actual_name.lower() in expected_name.lower()
        ), (
            f"INE department {code} name mismatch: expected {expected_name!r}, got {actual_name!r}"
        )

    m_headers, m_rows = read_csv_rows(munis_path)
    assert len(m_rows) >= 339, f"Expected >=339 (baseline 343) INE municipalities, got {len(m_rows)}"
    m_code_col = next((c for c in m_headers if "cod" in c.lower()), m_headers[0])
    m_codes = {r[m_code_col].strip() for r in m_rows}
    missing_cities = sorted(set(CANONICAL_CITIES.keys()) - m_codes)
    assert not missing_cities, (
        f"Vendored municipios.csv missing baseline city INE codes: {missing_cities}"
    )


def test_f3_raw_and_reference_snapshots_utf8_no_bom_and_lf() -> None:
    """Every CSV and JSON under `data/raw/` and `data/reference/ine_dpa/` is UTF-8 no-BOM LF."""
    checked = 0
    for folder in (RAW_DIR, REF_INE_DPA_DIR):
        assert folder.is_dir(), f"Missing directory: {folder}"
        for f in sorted(folder.rglob("*")):
            if f.is_file() and f.suffix.lower() in {".csv", ".json"}:
                check_utf8_no_bom_lf(f)
                checked += 1
    assert checked >= 4, f"Expected >=4 raw/reference CSV/JSON files, checked only {checked}"


# ===========================================================================
# Feature F4 — Zero-Silent-Drop Reconciliation & Quarantine (8 tests)
# ===========================================================================


def _load_reconciliation_report() -> dict:
    report_path = PROCESSED_DIR / "reconciliation_report.json"
    text = check_utf8_no_bom_lf(report_path)
    return json.loads(text)


def test_f4_reconciliation_report_exact_zero_silent_drop_accounting() -> None:
    """`reconciliation_report.json` proves exact zero-silent-drop accounting matching disk rows."""
    report = _load_reconciliation_report()
    for key in ("generated_at", "sources", "accounting", "repairs", "artifacts"):
        assert key in report, f"reconciliation_report.json missing top-level key {key!r}"
    assert RFC3339_RE.match(str(report["generated_at"])), (
        f"generated_at must be RFC3339 UTC, got {report['generated_at']!r}"
    )

    acc = report["accounting"]
    assert acc["silent_drops"] == 0, f"Silent drops must be 0, got {acc['silent_drops']}"
    assert acc["balanced"] is True, f"accounting.balanced must be True, got {acc['balanced']!r}"
    assert acc["raw_total"] == (
        acc["valid_total"] + acc["flagged_insufficient_total"] + acc["quarantined_total"]
    ), f"Accounting identity broken: {acc}"
    assert acc["processed_total"] == acc["valid_total"] + acc["flagged_insufficient_total"], (
        f"processed_total != valid + flagged: {acc}"
    )

    for floor_key in (
        "raw_total",
        "processed_total",
        "valid_total",
        "flagged_insufficient_total",
        "quarantined_total",
    ):
        assert acc[floor_key] >= BASELINE_FLOORS[floor_key], (
            f"accounting[{floor_key!r}]={acc[floor_key]} below baseline floor {BASELINE_FLOORS[floor_key]}"
        )

    _, proc_rows = read_csv_rows(PROCESSED_DIR / "mediciones_calidad_aire.csv")
    _, quar_rows = read_csv_rows(PROCESSED_DIR / "mediciones_cuarentena.csv")
    assert len(proc_rows) == acc["processed_total"], (
        f"Processed CSV rows ({len(proc_rows)}) != accounting.processed_total ({acc['processed_total']})"
    )
    assert len(quar_rows) == acc["quarantined_total"], (
        f"Quarantine CSV rows ({len(quar_rows)}) != accounting.quarantined_total ({acc['quarantined_total']})"
    )


def test_f4_processed_measurements_exact_schema_and_types() -> None:
    """`data/processed/mediciones_calidad_aire.csv` satisfies exact 26-column schema & invariants."""
    headers, rows = read_csv_rows(PROCESSED_DIR / "mediciones_calidad_aire.csv")
    assert headers == REQUIRED_PROCESSED_COLS, (
        f"Processed measurements schema mismatch.\nExpected: {REQUIRED_PROCESSED_COLS}\nActual:   {headers}"
    )
    assert len(rows) >= BASELINE_FLOORS["processed_total"]

    seen_ids: set[str] = set()
    for idx, r in enumerate(rows):
        rid = r["registro_id"]
        assert rid and rid not in seen_ids, f"Duplicate or empty registro_id at row {idx + 2}: {rid!r}"
        seen_ids.add(rid)

        assert ISO_DATE_RE.match(r["fecha"]), f"Invalid fecha at row {idx + 2}: {r['fecha']!r}"
        y, m, _ = r["fecha"].split("-")
        assert int(r["anio"]) == int(y) and int(r["mes"]) == int(m), (
            f"anio/mes mismatch with fecha at row {idx + 2}: {r['fecha']} vs {r['anio']}-{r['mes']}"
        )
        assert r["frecuencia_medicion"] in {"horaria", "diaria"}, (
            f"Invalid frecuencia_medicion at row {idx + 2}: {r['frecuencia_medicion']!r}"
        )
        tiene_hora = r["tiene_hora"].lower() == "true"
        assert tiene_hora == (r["frecuencia_medicion"] == "horaria"), (
            f"tiene_hora inconsistent with frecuencia_medicion at row {idx + 2}"
        )
        if tiene_hora:
            hr = int(r["hora"])
            assert 0 <= hr <= 23, f"Hour out of range 0..23 at row {idx + 2}: {hr}"
        assert r["fuente_codigo"] in ALLOWED_FUENTE_CODIGOS, (
            f"Unexpected fuente_codigo at row {idx + 2}: {r['fuente_codigo']!r}"
        )
        assert r["codigo_ine_depto"] in BOLIVIA_DEPARTMENTS, (
            f"Invalid codigo_ine_depto at row {idx + 2}: {r['codigo_ine_depto']!r}"
        )
        assert r["calidad_bandera"] in {"valido", "registros_insuficientes"}, (
            f"Unexpected calidad_bandera at row {idx + 2}: {r['calidad_bandera']!r}"
        )
        assert (r["es_valido"].lower() == "true") == (r["calidad_bandera"] == "valido"), (
            f"es_valido inconsistent with calidad_bandera at row {idx + 2}"
        )


def test_f4_797_insufficient_data_rows_preserved_and_flagged() -> None:
    """All >=797 insufficient-data GAMLP rows are preserved and flagged `registros_insuficientes`."""
    _, rows = read_csv_rows(PROCESSED_DIR / "mediciones_calidad_aire.csv")
    insufficient_obs_rows = [
        r for r in rows if r["observaciones"].strip() == INSUFFICIENT_DATA_OBS
    ]
    assert len(insufficient_obs_rows) >= BASELINE_FLOORS["flagged_insufficient_total"], (
        f"Expected >={BASELINE_FLOORS['flagged_insufficient_total']} rows with insufficient-data "
        f"observation, found {len(insufficient_obs_rows)}"
    )
    for r in insufficient_obs_rows:
        assert r["calidad_bandera"] == "registros_insuficientes", (
            f"Insufficient-data row not flagged properly: {r['registro_id']}"
        )
        assert r["es_valido"].lower() == "false", (
            f"Insufficient-data row must have es_valido=false: {r['registro_id']}"
        )

    valid_rows = [r for r in rows if r["calidad_bandera"] == "valido"]
    assert len(valid_rows) >= BASELINE_FLOORS["valid_total"]
    for r in valid_rows:
        assert r["es_valido"].lower() == "true"
        assert r["observaciones"].strip() != INSUFFICIENT_DATA_OBS


def test_f4_mmaya_typo_normalized_and_fuente_cruda_preserved() -> None:
    """MMAyA typo/trailing space is normalized in `fuente` while preserved verbatim in `fuente_cruda`."""
    report = _load_reconciliation_report()
    _, rows = read_csv_rows(PROCESSED_DIR / "mediciones_calidad_aire.csv")

    typo_rows = 0
    siarh_rows = 0
    for r in rows:
        fuente = r["fuente"]
        assert fuente == fuente.strip(), f"Leading/trailing whitespace in normalized fuente: {fuente!r}"
        assert "ambienta " not in fuente.lower(), (
            f"Raw MMAyA typo leaked into normalized fuente: {fuente!r}"
        )
        if r["fuente_codigo"] == "monica_siarh_mmaya":
            siarh_rows += 1
            assert "ambiental" in fuente.lower(), (
                f"Normalized SIARH fuente missing 'Ambiental': {fuente!r}"
            )
        if r["fuente_cruda"] == RAW_MMAYA_TYPO_FUENTE:
            typo_rows += 1

    # Cross-check against raw gh-pages snapshot typo count
    raw_typo_rows = 0
    for csv_path in sorted(RAW_DIR.rglob("*.csv")):
        if sha256_file(csv_path) == GH_PAGES_HISTORICAL_SHA256:
            _, raw_rows = read_csv_rows(csv_path)
            raw_typo_rows = sum(1 for r in raw_rows if r.get("fuente") == RAW_MMAYA_TYPO_FUENTE)
            break
    assert raw_typo_rows > 0, "Raw gh-pages snapshot expected >0 rows with exact MMAyA typo"
    assert siarh_rows >= raw_typo_rows, (
        f"Expected >={raw_typo_rows} monica_siarh_mmaya rows (matching raw snapshot), got {siarh_rows}"
    )
    assert typo_rows >= raw_typo_rows, (
        f"Expected >={raw_typo_rows} rows preserving exact raw typo in fuente_cruda, got {typo_rows}"
    )
    reported_typo = report["repairs"]["fuente_typo_normalized_count"]
    assert isinstance(reported_typo, int) and not isinstance(reported_typo, bool) and reported_typo >= typo_rows, (
        f"repairs.fuente_typo_normalized_count={reported_typo!r} must be int >= {typo_rows}"
    )


def test_f4_three_lapaz_stations_disambiguated_by_coordinates() -> None:
    """Three La Paz stations (Garaje Municipal, Hospital Los Pinos, SIARH) are disambiguated."""
    report = _load_reconciliation_report()
    _, rows = read_csv_rows(PROCESSED_DIR / "mediciones_calidad_aire.csv")
    lp_rows = [r for r in rows if r["codigo_ine_muni"] == "020101"]
    assert len(lp_rows) >= 1000, (
        f"Expected substantial La Paz measurements (>=1000 rows), got {len(lp_rows)}"
    )

    by_station: dict[str, list[dict[str, str]]] = {}
    for r in lp_rows:
        by_station.setdefault(r["estacion_id"], []).append(r)

    assert len(by_station) == 3, (
        f"Expected exactly 3 disambiguated La Paz stations for codigo_ine_muni='020101', "
        f"got {len(by_station)}: {sorted(by_station.keys())}"
    )

    expected_coords = [
        ("Garaje Municipal", -16.4978, -68.1337, True),
        ("Hospital Los Pinos", -16.5425, -68.0716, True),
        ("SIARH", -16.5445, -68.0188, False),
    ]
    matched_clusters = 0
    for label, target_lat, target_lon, expected_hourly in expected_coords:
        found = False
        for sid, srows in by_station.items():
            lat = float(srows[0]["latitude"])
            lon = float(srows[0]["longitude"])
            if abs(lat - target_lat) < 0.01 and abs(lon - target_lon) < 0.01:
                found = True
                assert len(srows) > 0, f"Empty row group for La Paz cluster {label} ({sid})"
                assert all(r["lugar_nombre_crudo"] for r in srows), (
                    f"Missing lugar_nombre_crudo on La Paz station {sid}"
                )
                assert (srows[0]["tiene_hora"].lower() == "true") == expected_hourly, (
                    f"Cadence mismatch for La Paz cluster {label} ({sid})"
                )
                break
        assert found, f"Missing disambiguated La Paz coordinate cluster for {label}"
        matched_clusters += 1

    assert matched_clusters == 3
    disambig_val = report["repairs"]["lapaz_stations_disambiguated_count"]
    assert isinstance(disambig_val, int) and not isinstance(disambig_val, bool) and disambig_val >= 3, (
        f"repairs.lapaz_stations_disambiguated_count must be int >= 3, got {disambig_val!r}"
    )


def test_f4_potosi_outliers_quarantined_with_motivo_and_regla_ref() -> None:
    """Quarantine table holds exact 18 columns and routes >=4 <=0 and >=5 >500 Potosí outliers."""
    headers, rows = read_csv_rows(PROCESSED_DIR / "mediciones_cuarentena.csv")
    assert headers == REQUIRED_QUARANTINE_COLS, (
        f"Quarantine schema mismatch.\nExpected: {REQUIRED_QUARANTINE_COLS}\nActual:   {headers}"
    )
    assert len(rows) >= BASELINE_FLOORS["quarantined_total"]

    non_pos = 0
    over_500 = 0
    for idx, r in enumerate(rows):
        motivo = r["motivo_cuarentena"]
        assert motivo in ALLOWED_QUARANTINE_MOTIVOS, (
            f"Unexpected motivo_cuarentena at row {idx + 2}: {motivo!r}"
        )
        assert r["regla_ref"].startswith("/rules/") and r["regla_ref"].endswith(".md"), (
            f"Quarantine regla_ref must point to /rules/*.md, got {r['regla_ref']!r}"
        )
        if motivo == "valor_ica_no_positivo":
            non_pos += 1
        elif motivo == "valor_ica_mayor_500":
            over_500 += 1

    assert non_pos >= 4, f"Expected >=4 valor_ica_no_positivo quarantined rows, got {non_pos}"
    assert over_500 >= 5, f"Expected >=5 valor_ica_mayor_500 quarantined rows, got {over_500}"


def test_f4_canonical_stations_catalog_complete_and_reconciled() -> None:
    """Station catalog has exact 21 columns, >=16 stations across 9 deptos/12 cities, exact sums."""
    report = _load_reconciliation_report()
    headers, stations = read_csv_rows(PROCESSED_DIR / "estaciones_calidad_aire.csv")
    assert headers == REQUIRED_STATION_COLS, (
        f"Stations schema mismatch.\nExpected: {REQUIRED_STATION_COLS}\nActual:   {headers}"
    )
    assert len(stations) >= BASELINE_FLOORS["stations"], (
        f"Expected >={BASELINE_FLOORS['stations']} stations, got {len(stations)}"
    )

    sids = [s["estacion_id"] for s in stations]
    assert len(sids) == len(set(sids)), "Duplicate estacion_id in estaciones_calidad_aire.csv"

    deptos = {s["codigo_ine_depto"] for s in stations}
    assert deptos == set(BOLIVIA_DEPARTMENTS.keys()), (
        f"Stations must cover all 9 departments, got {sorted(deptos)}"
    )
    munis = {s["codigo_ine_muni"] for s in stations}
    assert set(CANONICAL_CITIES.keys()).issubset(munis), (
        f"Stations missing canonical city codes: {sorted(set(CANONICAL_CITIES.keys()) - munis)}"
    )

    acc = report["accounting"]
    sum_valid = sum(int(s["registros_validos"]) for s in stations)
    sum_insuf = sum(int(s["registros_insuficientes"]) for s in stations)
    sum_quar = sum(int(s["registros_cuarentena"]) for s in stations)
    assert sum_valid == acc["valid_total"], (
        f"Sum station registros_validos ({sum_valid}) != accounting.valid_total ({acc['valid_total']})"
    )
    assert sum_insuf == acc["flagged_insufficient_total"], (
        f"Sum station registros_insuficientes ({sum_insuf}) != accounting.flagged_insufficient_total ({acc['flagged_insufficient_total']})"
    )
    assert sum_quar == acc["quarantined_total"], (
        f"Sum station registros_cuarentena ({sum_quar}) != accounting.quarantined_total ({acc['quarantined_total']})"
    )

    # Recompute per-station valid mean & max from measurements
    _, meas = read_csv_rows(PROCESSED_DIR / "mediciones_calidad_aire.csv")
    valid_by_station: dict[str, list[float]] = {}
    for r in meas:
        if r["es_valido"].lower() == "true":
            valid_by_station.setdefault(r["estacion_id"], []).append(float(r["valor_ica"]))

    for s in stations:
        vals = valid_by_station.get(s["estacion_id"], [])
        if vals:
            expected_mean = sum(vals) / len(vals)
            expected_max = max(vals)
            assert math.isclose(
                float(s["ica_promedio_valido"]), expected_mean, rel_tol=1e-4, abs_tol=1e-3
            ), f"Station {s['estacion_id']} ica_promedio_valido mismatch"
            assert math.isclose(
                float(s["ica_maximo_valido"]), expected_max, rel_tol=1e-4, abs_tol=1e-3
            ), f"Station {s['estacion_id']} ica_maximo_valido mismatch"


def test_f4_ica_band_classification_strictly_consistent() -> None:
    """Every row in `mediciones_calidad_aire.csv` maps `valor_ica` to exact 6-level ICA code & label."""
    _, rows = read_csv_rows(PROCESSED_DIR / "mediciones_calidad_aire.csv")
    for idx, r in enumerate(rows):
        val = float(r["valor_ica"])
        exp_code, exp_label = classify_ica(val)
        assert r["nivel_ica_codigo"] == exp_code, (
            f"Row {idx + 2} (valor_ica={val}): expected nivel_ica_codigo={exp_code!r}, "
            f"got {r['nivel_ica_codigo']!r}"
        )
        assert r["nivel_ica"] == exp_label, (
            f"Row {idx + 2} (valor_ica={val}): expected nivel_ica={exp_label!r}, "
            f"got {r['nivel_ica']!r}"
        )


# ===========================================================================
# Feature F5 — CSV <-> Parquet Parity & Encoding Hygiene (5 tests)
# ===========================================================================


_PARITY_TARGETS = [
    (
        "mediciones_calidad_aire",
        PROCESSED_DIR / "mediciones_calidad_aire.csv",
        PROCESSED_DIR / "mediciones_calidad_aire.parquet",
        {"registro_id", "codigo_ine_depto", "codigo_ine_muni", "nivel_ica_codigo", "estacion_id", "fuente_codigo"},
        {"tiene_hora", "es_valido"},
        {"latitude", "longitude", "valor_ica"},
        {"anio", "mes", "hora"},
    ),
    (
        "mediciones_cuarentena",
        PROCESSED_DIR / "mediciones_cuarentena.csv",
        PROCESSED_DIR / "mediciones_cuarentena.parquet",
        {"cuarentena_id", "codigo_ine_depto", "codigo_ine_muni", "estacion_id", "fuente_codigo", "motivo_cuarentena"},
        set(),
        {"latitude", "longitude"},
        set(),
    ),
    (
        "estaciones_calidad_aire",
        PROCESSED_DIR / "estaciones_calidad_aire.csv",
        PROCESSED_DIR / "estaciones_calidad_aire.parquet",
        {"estacion_id", "codigo_ine_depto", "codigo_ine_muni", "fuente_codigo"},
        {"tiene_hora"},
        {"latitude", "longitude", "ica_promedio_valido", "ica_maximo_valido"},
        {"registros_totales", "registros_validos", "registros_insuficientes", "registros_cuarentena"},
    ),
    (
        "air_quality_consolidated",
        CONSOLIDATED_DIR / "air_quality_consolidated.csv",
        CONSOLIDATED_DIR / "air_quality_consolidated.parquet",
        {"lugar_nombre", "observaciones", "fuente"},
        set(),
        {"latitude", "longitude", "valor_ica"},
        set(),
    ),
]


def test_f5_all_processed_and_consolidated_pairs_exist() -> None:
    """All 4 canonical datasets exist as both `.csv` and `.parquet` files."""
    for _, csv_path, pq_path, *_ in _PARITY_TARGETS:
        assert csv_path.is_file(), f"Missing canonical CSV: {csv_path}"
        assert pq_path.is_file(), f"Missing canonical Parquet: {pq_path}"


@pytest.mark.parametrize(
    ("name", "csv_path", "pq_path", "str_cols", "bool_cols", "float_cols", "int_cols"),
    _PARITY_TARGETS,
    ids=[t[0] for t in _PARITY_TARGETS],
)
def test_f5_csv_parquet_exact_value_and_schema_parity(
    name: str,
    csv_path: Path,
    pq_path: Path,
    str_cols: set[str],
    bool_cols: set[str],
    float_cols: set[str],
    int_cols: set[str],
) -> None:
    """CSV and Parquet mirrors have exact schema, string dtype, row-count, and cell parity."""
    rows = assert_csv_parquet_parity(
        csv_path,
        pq_path,
        string_cols=str_cols,
        bool_cols=bool_cols,
        float_cols=float_cols,
        int_cols=int_cols,
    )
    assert rows > 0, f"Dataset {name} unexpectedly has 0 rows"


def test_f5_all_data_csvs_and_jsons_utf8_no_bom_and_lf_only() -> None:
    """Every `.csv` and `.json` under `data/` is UTF-8 without BOM and pure LF."""
    checked = 0
    for f in sorted(DATA_DIR.rglob("*")):
        if f.is_file() and f.suffix.lower() in {".csv", ".json"}:
            check_utf8_no_bom_lf(f)
            checked += 1
    assert checked >= 8, f"Expected >=8 CSV/JSON files under data/, checked {checked}"


def test_f5_reconciliation_report_artifact_checksums_and_sizes_match() -> None:
    """Every artifact recorded in `reconciliation_report.json` matches on-disk SHA-256, bytes, and rows."""
    report = _load_reconciliation_report()
    artifacts = report["artifacts"]
    assert isinstance(artifacts, dict) and len(artifacts) >= 4, (
        f"reconciliation_report.json artifacts must list >=4 artifacts, got {artifacts!r}"
    )
    _, pq = require_pyarrow()

    for rel_key, meta in artifacts.items():
        candidates: list[Path] = []
        if isinstance(meta, dict) and meta.get("path"):
            candidates.append(REPO_ROOT / str(meta["path"]))
        candidates.extend(
            [
                REPO_ROOT / rel_key,
                PROCESSED_DIR / rel_key,
                CONSOLIDATED_DIR / rel_key,
            ]
        )
        path = next((c for c in candidates if c.is_file()), candidates[0])
        assert path.is_file(), (
            f"Artifact listed in reconciliation_report.json not found: {rel_key} "
            f"(tried {[str(c) for c in candidates]})"
        )
        assert sha256_file(path) == meta["sha256"], (
            f"SHA-256 mismatch for {rel_key}: report={meta['sha256']} vs disk={sha256_file(path)}"
        )
        assert path.stat().st_size == meta["byte_size"], (
            f"Byte size mismatch for {rel_key}: report={meta['byte_size']} vs disk={path.stat().st_size}"
        )
        if path.suffix.lower() == ".csv":
            _, rows = read_csv_rows(path)
            assert len(rows) == meta["row_count"], (
                f"CSV row_count mismatch for {rel_key}: report={meta['row_count']} vs disk={len(rows)}"
            )
            assert meta.get("utf8_no_bom") is True
            assert meta.get("lf_only") is True
        elif path.suffix.lower() == ".parquet":
            pf = pq.ParquetFile(path)
            assert pf.metadata.num_rows == meta["row_count"], (
                f"Parquet row_count mismatch for {rel_key}: report={meta['row_count']} vs disk={pf.metadata.num_rows}"
            )
        if "csv_parquet_parity" in meta:
            assert meta["csv_parquet_parity"] is True


def test_f5_no_empty_or_corrupt_parquet_files() -> None:
    """Every `.parquet` file under `data/` opens cleanly in PyArrow with >=1 row group and >0 rows."""
    _, pq = require_pyarrow()
    pq_files = sorted(DATA_DIR.rglob("*.parquet"))
    assert len(pq_files) >= 4, f"Expected >=4 Parquet files under data/, found {len(pq_files)}"
    for pf_path in pq_files:
        pf = pq.ParquetFile(pf_path)
        assert pf.metadata.num_row_groups >= 1, f"Parquet has 0 row groups: {pf_path}"
        assert pf.metadata.num_rows > 0, f"Parquet has 0 rows: {pf_path}"


# ===========================================================================
# Feature F6 — Air-Quality Allowlist & `pipeline.yml` Compatibility (5 tests)
# ===========================================================================


def test_f6_consolidated_kaggle_schema_backwards_compatible() -> None:
    """`data/consolidated/air_quality_consolidated.csv` preserves exact 7 legacy Kaggle columns."""
    headers, rows = read_csv_rows(CONSOLIDATED_DIR / "air_quality_consolidated.csv")
    assert headers == REQUIRED_CONSOLIDATED_COLS, (
        f"Kaggle consolidated schema mismatch.\nExpected: {REQUIRED_CONSOLIDATED_COLS}\nActual:   {headers}"
    )
    assert len(rows) >= BASELINE_FLOORS["valid_total"], (
        f"Consolidated Kaggle CSV unexpectedly small: {len(rows)} rows"
    )
    for idx, r in enumerate(rows):
        assert r["fecha_hora_registro"].strip(), f"Empty fecha_hora_registro at row {idx + 2}"
        val = float(r["valor_ica"])
        assert 0.0 < val <= 500.0, f"Out-of-range valor_ica in consolidated CSV row {idx + 2}: {val}"
        float(r["latitude"])
        float(r["longitude"])


def test_f6_pipeline_yml_preserves_self_hosted_and_all_extractors() -> None:
    """`.github/workflows/pipeline.yml` preserves `self-hosted` runner, extractors, merge, and Kaggle upload."""
    wf_path = WORKFLOWS_DIR / "pipeline.yml"
    text = check_utf8_no_bom_lf(wf_path)
    wf = parse_yaml_strict(text, source_label=str(wf_path))
    assert isinstance(wf, dict), "pipeline.yml must parse to a mapping"

    triggers = wf.get("on") or wf.get(True)
    assert isinstance(triggers, dict), f"pipeline.yml missing `on:` triggers; got {triggers!r}"
    assert "workflow_dispatch" in triggers and "schedule" in triggers, (
        f"pipeline.yml must preserve workflow_dispatch and schedule triggers; got {list(triggers.keys())}"
    )

    jobs = wf.get("jobs", {})
    assert isinstance(jobs, dict) and jobs, "pipeline.yml has no jobs"
    runs_on_values = [j.get("runs-on") for j in jobs.values() if isinstance(j, dict)]
    assert "self-hosted" in runs_on_values, (
        f"pipeline.yml must preserve `runs-on: self-hosted`; found {runs_on_values}"
    )

    all_run_scripts = "\n".join(
        str(step.get("run", ""))
        for job in jobs.values()
        if isinstance(job, dict)
        for step in job.get("steps", [])
        if isinstance(step, dict)
    )
    for required_cmd in (
        "lapaz_air_quality_extract.py",
        "monica_siarh_extract.py",
        "potosi_air_quality_extract.py",
        "senamhi_alerts_extract.py",
        "senamhi_hidro_stations_export.py",
        "senamhi_sequias_extract.py",
        "merge_datasets.py",
        "upload_kaggle.py",
        "data/consolidated",
        "sociest/calidad-aire-monica",
    ):
        assert required_cmd in all_run_scripts, (
            f"pipeline.yml missing required command/argument: {required_cmd!r}"
        )


def test_f6_upload_kaggle_skip_upload_smoke_test() -> None:
    """`scripts/upload_kaggle.py --skip-upload` validates `data/consolidated` cleanly offline."""
    proc = run_uv(
        [
            "python",
            str(SCRIPTS_DIR / "upload_kaggle.py"),
            "--input-dir",
            str(CONSOLIDATED_DIR),
            "--kaggle-id",
            "sociest/calidad-aire-monica",
            "--skip-upload",
        ],
        extra_env={"KAGGLE_API_TOKEN": "KGAT_e2e_offline_smoke_token"},
    )
    assert proc.returncode == 0, (
        f"`upload_kaggle.py --skip-upload` failed (exit {proc.returncode}):\n"
        f"STDERR:\n{proc.stderr}\nSTDOUT:\n{proc.stdout}"
    )


def test_f6_merge_datasets_isolated_allowlist_ignores_senamhi(tmp_path: Path) -> None:
    """`scripts/merge_datasets.py` parses cleanly and rejects SENAMHI decoy files in isolation."""
    pa, pq = require_pyarrow()
    merge_script = SCRIPTS_DIR / "merge_datasets.py"
    source = check_utf8_no_bom_lf(merge_script)
    ast.parse(source, filename=str(merge_script))

    ws = tmp_path / "ws"
    (ws / "scripts").mkdir(parents=True)
    (ws / "data").mkdir(parents=True)
    if REF_INE_DPA_DIR.is_dir():
        (ws / "data" / "reference" / "ine_dpa").mkdir(parents=True)
        for ref_file in REF_INE_DPA_DIR.glob("*.csv"):
            (ws / "data" / "reference" / "ine_dpa" / ref_file.name).write_bytes(
                ref_file.read_bytes()
            )

    # Copy script into isolated workspace so __file__-relative resolution targets ws/data
    iso_script = ws / "scripts" / "merge_datasets.py"
    iso_script.write_text(source, encoding="utf-8")

    # Write 1 valid air-quality file + 1 decoy SENAMHI file
    valid_tbl = pa.table(
        {
            "fecha_hora_registro": ["2025-07-01T10:00:00Z"],
            "lugar_nombre": ["LA PAZ"],
            "latitude": [-16.4977984],
            "longitude": [-68.1336858],
            "valor_ica": [42.0],
            "observaciones": [""],
            "fuente": ["Sistema de Calidad de Aire de la Ciudad de La Paz"],
        }
    )
    pq.write_table(valid_tbl, ws / "data" / "postgres2_ultimas-x-horas.parquet")

    decoy_tbl = pa.table(
        {
            "fecha_hora_registro": ["2025-07-01T10:00:00Z"],
            "lugar_nombre": ["SENAMHI_ALERTA_DECOY"],
            "latitude": [-16.5],
            "longitude": [-68.1],
            "valor_ica": [99.0],
            "observaciones": ["SENAMHI"],
            "fuente": ["SENAMHI"],
        }
    )
    pq.write_table(decoy_tbl, ws / "data" / "senamhi_alerts.parquet")

    src_dir = REPO_ROOT / "src"
    extra_env = {"PYTHONPATH": str(src_dir)} if src_dir.is_dir() else None
    proc = run_uv(["python", str(iso_script)], cwd=ws, timeout=90, extra_env=extra_env)
    assert proc.returncode == 0, (
        f"Isolated merge_datasets.py exited {proc.returncode}:\nSTDERR:\n{proc.stderr}\nSTDOUT:\n{proc.stdout}"
    )

    cons_csv = ws / "data" / "consolidated" / "air_quality_consolidated.csv"
    assert cons_csv.is_file(), "Isolated merge_datasets.py did not emit air_quality_consolidated.csv"
    cons_text = check_utf8_no_bom_lf(cons_csv)
    assert "senamhi" not in cons_text.lower(), (
        "SENAMHI decoy leaked into isolated air_quality_consolidated.csv"
    )
    _, cons_rows = read_csv_rows(cons_csv)
    assert len(cons_rows) == 1, f"Expected exactly 1 air-quality row, got {len(cons_rows)}"


def test_f6_existing_extractors_cli_interfaces_unbroken() -> None:
    """All 3 in-scope air-quality extractors and `upload_kaggle.py` keep `--help` CLI flags intact."""
    checks = [
        ("lapaz_air_quality_extract.py", ["--format", "--extract-from"]),
        ("monica_siarh_extract.py", ["--format", "--data-dir"]),
        ("potosi_air_quality_extract.py", ["--format"]),
        ("upload_kaggle.py", ["--input-dir", "--kaggle-id", "--skip-upload"]),
    ]
    for script_name, expected_flags in checks:
        proc = run_uv(["python", str(SCRIPTS_DIR / script_name), "--help"])
        assert proc.returncode == 0, (
            f"{script_name} --help exited {proc.returncode}:\n{proc.stderr}"
        )
        for flag in expected_flags:
            assert flag in proc.stdout, (
                f"{script_name} --help missing flag {flag!r}:\n{proc.stdout}"
            )
