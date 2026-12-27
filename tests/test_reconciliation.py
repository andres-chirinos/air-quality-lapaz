"""Unit and integration tests for M1 air-quality acquisition and zero-silent-drop reconciliation."""

from __future__ import annotations

import datetime as dt
import json
import shutil
import subprocess
import sys
import warnings
from decimal import Decimal
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from air_quality_bo.acquire import check_text_hygiene, sha256_bytes
from air_quality_bo.reconcile import (
    CONSOLIDATED_COLUMNS,
    CUARENTENA_COLUMNS,
    ESTACIONES_COLUMNS,
    MEDICIONES_COLUMNS,
    QUARANTINE_RULE_REF,
    _clean_raw_str,
    _format_utc_iso,
    _parse_float,
    _parse_utc_timestamp,
    disambiguate_station,
    discover_air_quality_files,
    load_ine_dpa_reference,
    reconcile_datasets,
    verify_csv_parquet_parity,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = REPO_ROOT / "data"
RAW_DIR = DATA_DIR / "raw"
REFERENCE_DIR = DATA_DIR / "reference"
PROCESSED_DIR = DATA_DIR / "processed"
CONSOLIDATED_DIR = DATA_DIR / "consolidated"

RAW_MMAYA_TYPO = (
    "Sistema de Información Ambienta y de Recursos Hídricos - "
    "Ministerio de Medio Ambiente y Agua "
)


# ---------------------------------------------------------------------------
# 1. Baseline Real-Data Outputs & Accounting Tests
# ---------------------------------------------------------------------------


def test_baseline_reconciliation_report_accounting() -> None:
    report_path = PROCESSED_DIR / "reconciliation_report.json"
    assert report_path.exists(), "Missing data/processed/reconciliation_report.json"

    report = json.loads(report_path.read_text(encoding="utf-8"))
    for key in ("generated_at", "sources", "accounting", "repairs", "artifacts"):
        assert key in report

    acc = report["accounting"]
    assert acc["silent_drops"] == 0
    assert acc["balanced"] is True
    assert acc["processed_total"] == acc["valid_total"] + acc["flagged_insufficient_total"]
    assert acc["raw_total"] == acc["processed_total"] + acc["quarantined_total"]
    assert acc["raw_total"] >= 32835
    assert acc["flagged_insufficient_total"] == 797
    assert acc["quarantined_total"] >= 9

    repairs = report["repairs"]
    assert repairs["fuente_typo_normalized_count"] == 8716
    assert repairs["lapaz_stations_disambiguated_count"] == 24391
    assert repairs["overlap_superseded_count"] == 0
    qb = repairs["quarantine_breakdown"]
    assert sum(qb.values()) == acc["quarantined_total"]
    assert qb["valor_ica_no_positivo"] >= 4
    assert qb["valor_ica_mayor_500"] >= 5

    assert sum(s["row_count"] for s in report["sources"]) == acc["raw_total"]
    for src in report["sources"]:
        assert src["row_count"] + src["superseded_overlap_rows"] == src["raw_file_row_count"]
        assert src["superseded_overlap_rows"] == 0


def test_baseline_mediciones_schema_domains_and_traceability() -> None:
    csv_path = PROCESSED_DIR / "mediciones_calidad_aire.csv"
    pq_path = PROCESSED_DIR / "mediciones_calidad_aire.parquet"
    assert csv_path.exists() and pq_path.exists()

    df_csv = pd.read_csv(csv_path, dtype=str, keep_default_na=False)
    df_pq = pd.read_parquet(pq_path)

    assert list(df_csv.columns) == MEDICIONES_COLUMNS
    assert list(df_pq.columns) == MEDICIONES_COLUMNS
    assert len(df_csv) == len(df_pq) >= 32826

    # Unique deterministic IDs
    assert df_pq["registro_id"].nunique() == len(df_pq)
    assert (df_csv["registro_id"] != "").all()

    # Valid ICA domain (0, 500]
    assert (df_pq["valor_ica"] > 0).all()
    assert (df_pq["valor_ica"] <= 500).all()
    assert set(df_csv["nivel_ica_codigo"].unique()) == {"1", "2", "3", "4", "5", "6"}

    # Territorial coverage: 16 stations, 12 cities, 9 departments, leading-zero INE-DPA codes
    assert df_pq["estacion_id"].nunique() == 16
    assert df_pq["ciudad"].nunique() == 12
    assert set(df_csv["codigo_ine_depto"].unique()) == {f"{i:02d}" for i in range(1, 10)}
    assert df_csv["codigo_ine_depto"].str.fullmatch(r"\d{2}").all()
    assert df_csv["codigo_ine_muni"].str.fullmatch(r"\d{6}").all()

    munis_ref = pd.read_csv(
        REFERENCE_DIR / "ine_dpa" / "municipios.csv", dtype=str, keep_default_na=False
    )
    assert set(df_csv["codigo_ine_muni"].unique()).issubset(set(munis_ref["codigo_ine"]))

    # Quality flags: exact 797 insufficient-data rows
    insuf_mask = df_pq["calidad_bandera"] == "registros_insuficientes"
    assert int(insuf_mask.sum()) == 797
    assert (df_pq.loc[insuf_mask, "es_valido"] == False).all()  # noqa: E712
    assert (df_pq.loc[~insuf_mask, "es_valido"] == True).all()  # noqa: E712

    # Cadence separation: hourly GAMLP vs daily SIARH & Potosí
    gamlp = df_pq["fuente_codigo"] == "gamlp_lapaz"
    assert (df_pq.loc[gamlp, "tiene_hora"] == True).all()  # noqa: E712
    assert (df_pq.loc[gamlp, "frecuencia_medicion"] == "horaria").all()
    assert df_pq.loc[gamlp, "hora"].notna().all()
    assert df_pq.loc[gamlp, "hora"].between(0, 23).all()

    daily = df_pq["fuente_codigo"].isin(["monica_siarh_mmaya", "monica_potosi"])
    assert (df_pq.loc[daily, "tiene_hora"] == False).all()  # noqa: E712
    assert (df_pq.loc[daily, "frecuencia_medicion"] == "diaria").all()
    assert df_pq.loc[daily, "hora"].isna().all()
    assert (df_csv.loc[daily, "hora"] == "").all()

    # Source normalization & raw traceability (preserving exact typo + trailing space)
    siarh_csv = df_csv[df_csv["fuente_codigo"] == "monica_siarh_mmaya"]
    assert len(siarh_csv) == 8716
    assert (siarh_csv["fuente_cruda"] == RAW_MMAYA_TYPO).all()
    assert not df_csv["fuente"].str.contains("Ambienta ", regex=False).any()
    assert (df_csv["fuente"] == df_csv["fuente"].str.strip()).all()

    # Lowercase RFC/DuckDB-friendly CSV booleans ("true" / "false")
    assert set(df_csv["tiene_hora"].unique()) == {"true", "false"}
    assert set(df_csv["es_valido"].unique()) == {"true", "false"}

    # No literal "nan" leaked into observaciones
    assert not (df_csv["observaciones"].str.lower() == "nan").any()


def test_baseline_cuarentena_and_estaciones_and_consolidated() -> None:
    cua_csv = pd.read_csv(
        PROCESSED_DIR / "mediciones_cuarentena.csv", dtype=str, keep_default_na=False
    )
    assert list(cua_csv.columns) == CUARENTENA_COLUMNS
    assert len(cua_csv) >= 9
    assert (cua_csv["regla_ref"] == QUARANTINE_RULE_REF).all()
    assert set(cua_csv["motivo_cuarentena"]).issubset(
        {
            "fecha_invalida_o_nula",
            "valor_ica_no_numerico",
            "valor_ica_no_positivo",
            "valor_ica_mayor_500",
        }
    )

    est_csv = pd.read_csv(
        PROCESSED_DIR / "estaciones_calidad_aire.csv", dtype=str, keep_default_na=False
    )
    est_pq = pd.read_parquet(PROCESSED_DIR / "estaciones_calidad_aire.parquet")
    assert list(est_csv.columns) == ESTACIONES_COLUMNS
    assert set(est_csv["tiene_hora"].unique()) == {"true", "false"}
    assert len(est_pq) == 16
    assert est_pq["ciudad"].nunique() == 12
    assert est_pq["codigo_ine_depto"].nunique() == 9

    report = json.loads((PROCESSED_DIR / "reconciliation_report.json").read_text(encoding="utf-8"))
    assert int(est_pq["registros_totales"].sum()) == report["accounting"]["processed_total"]
    assert (
        int((est_pq["registros_totales"] + est_pq["registros_cuarentena"]).sum())
        == report["accounting"]["raw_total"]
    )
    assert (
        est_pq["registros_totales"]
        == est_pq["registros_validos"] + est_pq["registros_insuficientes"]
    ).all()

    # Verify Hospital Los Pinos metrics exclude the 797 insufficient-data rows
    med_pq = pd.read_parquet(PROCESSED_DIR / "mediciones_calidad_aire.parquet")
    pinos_valid = med_pq[
        (med_pq["estacion_id"] == "lpz_hospital_los_pinos") & (med_pq["es_valido"])
    ]["valor_ica"]
    pinos_row = est_pq[est_pq["estacion_id"] == "lpz_hospital_los_pinos"].iloc[0]
    assert int(pinos_row["registros_insuficientes"]) == 797
    assert pinos_row["ica_promedio_valido"] == pytest.approx(round(float(pinos_valid.mean()), 2))
    assert pinos_row["ica_maximo_valido"] == pytest.approx(round(float(pinos_valid.max()), 2))

    # Legacy Kaggle consolidated dataset
    cons_csv = pd.read_csv(
        CONSOLIDATED_DIR / "air_quality_consolidated.csv", dtype=str, keep_default_na=False
    )
    assert list(cons_csv.columns) == CONSOLIDATED_COLUMNS
    assert len(cons_csv) == report["accounting"]["processed_total"]


def test_baseline_encoding_lf_checksums_and_csv_parquet_parity() -> None:
    # Check UTF-8 no-BOM and LF-only on all generated CSVs
    csv_files = [
        RAW_DIR / "gh_pages_air_quality_consolidated.csv",
        RAW_DIR / "potosi_api_historical.csv",
        REFERENCE_DIR / "ine_dpa" / "departamentos.csv",
        REFERENCE_DIR / "ine_dpa" / "municipios.csv",
        PROCESSED_DIR / "mediciones_calidad_aire.csv",
        PROCESSED_DIR / "mediciones_cuarentena.csv",
        PROCESSED_DIR / "estaciones_calidad_aire.csv",
        CONSOLIDATED_DIR / "air_quality_consolidated.csv",
    ]
    for path in csv_files:
        assert path.exists(), f"Missing expected CSV: {path}"
        raw_bytes = path.read_bytes()
        utf8_no_bom, lf_only = check_text_hygiene(raw_bytes)
        assert utf8_no_bom, f"UTF-8 BOM or invalid UTF-8 in {path}"
        assert lf_only, f"CR/CRLF line endings detected in {path}"

    # Verify SHA-256 and byte sizes in reconciliation_report.json match disk
    report = json.loads((PROCESSED_DIR / "reconciliation_report.json").read_text(encoding="utf-8"))
    for name, meta in report["artifacts"].items():
        artifact_path = REPO_ROOT / meta["path"]
        assert artifact_path.exists(), f"Artifact listed in report missing on disk: {name}"
        content = artifact_path.read_bytes()
        assert sha256_bytes(content) == meta["sha256"]
        assert len(content) == meta["byte_size"]
        assert meta["utf8_no_bom"] is True
        assert meta["lf_only"] is True
        assert meta["csv_parquet_parity"] is True

    # Independent CSV↔Parquet parity check on all 4 paired tables
    assert verify_csv_parquet_parity(
        PROCESSED_DIR / "mediciones_calidad_aire.csv",
        PROCESSED_DIR / "mediciones_calidad_aire.parquet",
        str_cols={
            "registro_id",
            "fecha_hora_registro",
            "fecha",
            "frecuencia_medicion",
            "estacion_id",
            "estacion_nombre",
            "lugar_nombre_crudo",
            "codigo_ine_depto",
            "departamento",
            "codigo_ine_muni",
            "ciudad",
            "nivel_ica_codigo",
            "nivel_ica",
            "fuente_codigo",
            "fuente",
            "fuente_cruda",
            "observaciones",
            "calidad_bandera",
        },
        int_cols={"anio", "mes"},
        nullable_int_cols={"hora"},
        float_cols={"latitude", "longitude", "valor_ica"},
        bool_cols={"tiene_hora", "es_valido"},
    )
    assert verify_csv_parquet_parity(
        PROCESSED_DIR / "mediciones_cuarentena.csv",
        PROCESSED_DIR / "mediciones_cuarentena.parquet",
        str_cols={
            "cuarentena_id",
            "fecha_hora_registro_crudo",
            "lugar_nombre_crudo",
            "estacion_id",
            "estacion_nombre",
            "codigo_ine_depto",
            "departamento",
            "codigo_ine_muni",
            "ciudad",
            "valor_ica_crudo",
            "fuente_codigo",
            "fuente",
            "fuente_cruda",
            "observaciones",
            "motivo_cuarentena",
            "regla_ref",
        },
        int_cols=set(),
        nullable_int_cols=set(),
        float_cols={"latitude", "longitude"},
        bool_cols=set(),
    )
    assert verify_csv_parquet_parity(
        PROCESSED_DIR / "estaciones_calidad_aire.csv",
        PROCESSED_DIR / "estaciones_calidad_aire.parquet",
        str_cols={
            "estacion_id",
            "estacion_nombre",
            "lugar_nombre_crudo",
            "codigo_ine_depto",
            "departamento",
            "codigo_ine_muni",
            "ciudad",
            "fuente_codigo",
            "fuente",
            "frecuencia_medicion",
            "fecha_inicio",
            "fecha_fin",
        },
        int_cols={
            "registros_totales",
            "registros_validos",
            "registros_insuficientes",
            "registros_cuarentena",
        },
        nullable_int_cols=set(),
        float_cols={"latitude", "longitude", "ica_promedio_valido", "ica_maximo_valido"},
        bool_cols={"tiene_hora"},
    )
    assert verify_csv_parquet_parity(
        CONSOLIDATED_DIR / "air_quality_consolidated.csv",
        CONSOLIDATED_DIR / "air_quality_consolidated.parquet",
        str_cols={"fecha_hora_registro", "lugar_nombre", "observaciones", "fuente"},
        int_cols=set(),
        nullable_int_cols=set(),
        float_cols={"latitude", "longitude", "valor_ica"},
        bool_cols=set(),
    )


# ---------------------------------------------------------------------------
# 2. Isolated Synthetic Pipeline Tests (tmp_path)
# ---------------------------------------------------------------------------


def test_senamhi_and_san_calixto_strict_isolation(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    raw_dir = data_dir / "raw"
    processed_dir = data_dir / "processed"
    consolidated_dir = data_dir / "consolidated"
    data_dir.mkdir(parents=True)
    raw_dir.mkdir(parents=True)

    # Out-of-scope files that MUST NEVER be ingested
    pd.DataFrame(
        [{"alerta": "ROJA", "valor_ica": 999, "lugar_nombre": "SENAMHI_ALERTA", "fecha_hora_registro": "2025-01-01T00:00:00Z"}]
    ).to_parquet(data_dir / "senamhi_alerts.parquet", index=False)
    pd.DataFrame(
        [{"estacion": "HIDRO_1", "nivel": 12.5, "lugar_nombre": "SENAMHI_HIDRO"}]
    ).to_csv(data_dir / "senamhi_hidro_stations.csv", index=False)
    pd.DataFrame(
        [{"region": "Altiplano", "msbi": -1.2, "fecha_hora_registro": "2025-02-01T00:00:00"}]
    ).to_parquet(data_dir / "senamhi_sequias.parquet", index=False)
    pd.DataFrame(
        [{"magnitud": 4.8, "lugar_nombre": "SAN_CALIXTO_SISMO", "fecha_hora_registro": "2025-03-01T00:00:00Z"}]
    ).to_parquet(data_dir / "observatorio_san_calixto_sismos.parquet", index=False)

    # Allowlisted air-quality files
    pd.DataFrame(
        [
            {
                "fecha_hora_registro": "2026-08-01T10:00:00+00:00",
                "lugar_nombre": "LA PAZ - GARAJE MUNICIPAL",
                "latitude": -16.4977984,
                "longitude": -68.1336858,
                "valor_ica": 42.5,
                "observaciones": "OK",
                "fuente": "Sistema de Calidad de Aire de la Ciudad de La Paz",
            }
        ]
    ).to_csv(data_dir / "postgres2_ultimas-x-horas.csv", index=False)
    pd.DataFrame(
        [
            {
                "fecha_hora_registro": "2026-08-01T00:00:00",
                "lugar_nombre": "COCHABAMBA",
                "latitude": -17.4457357,
                "longitude": -66.166421,
                "valor_ica": 78.0,
                "observaciones": "",
                "fuente": RAW_MMAYA_TYPO,
            }
        ]
    ).to_parquet(data_dir / "monica_api_historical.parquet", index=False)

    # Run scripts/merge_datasets.py CLI end-to-end
    proc = subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / "scripts" / "merge_datasets.py"),
            "--data-dir",
            str(data_dir),
            "--raw-dir",
            str(raw_dir),
            "--processed-dir",
            str(processed_dir),
            "--consolidated-dir",
            str(consolidated_dir),
            "--reference-dir",
            str(REFERENCE_DIR),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    assert proc.returncode == 0

    report = json.loads((processed_dir / "reconciliation_report.json").read_text(encoding="utf-8"))
    source_names = [Path(s["path"]).name for s in report["sources"]]
    assert source_names == ["monica_api_historical.parquet", "postgres2_ultimas-x-horas.csv"]
    assert report["accounting"]["raw_total"] == 2
    assert report["accounting"]["valid_total"] == 2
    assert report["accounting"]["quarantined_total"] == 0
    assert report["accounting"]["silent_drops"] == 0

    for fname in (
        processed_dir / "mediciones_calidad_aire.csv",
        processed_dir / "mediciones_cuarentena.csv",
        processed_dir / "estaciones_calidad_aire.csv",
        consolidated_dir / "air_quality_consolidated.csv",
    ):
        text = fname.read_text(encoding="utf-8")
        assert "SENAMHI" not in text
        assert "SAN_CALIXTO" not in text
        assert "Altiplano" not in text


def test_quarantine_edge_cases_and_boundaries(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    raw_dir = data_dir / "raw"
    processed_dir = data_dir / "processed"
    consolidated_dir = data_dir / "consolidated"
    raw_dir.mkdir(parents=True)

    rows = [
        # Boundary valid values
        ("2025-01-01T00:00:00Z", "POTOSI - NORMAL EDUARDO AVAROA", -19.5718, -65.7523, "0.01", "", "Red MoniCA - Potosí"),
        ("2025-01-02T00:00:00Z", "POTOSI - NORMAL EDUARDO AVAROA", -19.5718, -65.7523, "500.0", "", "Red MoniCA - Potosí"),
        # Quarantine: valor_ica <= 0
        ("2025-01-03T00:00:00Z", "POTOSI - NORMAL EDUARDO AVAROA", -19.5718, -65.7523, "0", "", "Red MoniCA - Potosí"),
        ("2025-01-04T00:00:00Z", "POTOSI - NORMAL EDUARDO AVAROA", -19.5718, -65.7523, "-5.2", "", "Red MoniCA - Potosí"),
        # Quarantine: valor_ica > 500
        ("2025-01-05T00:00:00Z", "POTOSI - NORMAL EDUARDO AVAROA", -19.5718, -65.7523, "500.01", "", "Red MoniCA - Potosí"),
        ("2025-01-06T00:00:00Z", "POTOSI - NORMAL EDUARDO AVAROA", -19.5718, -65.7523, "999", "", "Red MoniCA - Potosí"),
        # Quarantine: non-numeric / missing ICA
        ("2025-01-07T00:00:00Z", "POTOSI - NORMAL EDUARDO AVAROA", -19.5718, -65.7523, "abc", "", "Red MoniCA - Potosí"),
        ("2025-01-08T00:00:00Z", "POTOSI - NORMAL EDUARDO AVAROA", -19.5718, -65.7523, "", "", "Red MoniCA - Potosí"),
        # Quarantine: missing / invalid date (including precedence over bad ICA)
        ("", "POTOSI - NORMAL EDUARDO AVAROA", -19.5718, -65.7523, "45.0", "", "Red MoniCA - Potosí"),
        ("not-a-date", "POTOSI - NORMAL EDUARDO AVAROA", -19.5718, -65.7523, "-999", "", "Red MoniCA - Potosí"),
    ]
    pd.DataFrame(
        rows,
        columns=[
            "fecha_hora_registro",
            "lugar_nombre",
            "latitude",
            "longitude",
            "valor_ica",
            "observaciones",
            "fuente",
        ],
    ).to_csv(raw_dir / "potosi_api_synthetic.csv", index=False)

    report = reconcile_datasets(
        data_dir=data_dir,
        raw_dir=raw_dir,
        processed_dir=processed_dir,
        consolidated_dir=consolidated_dir,
        reference_dir=REFERENCE_DIR,
    )

    assert report["accounting"] == {
        "raw_total": 10,
        "processed_total": 2,
        "valid_total": 2,
        "flagged_insufficient_total": 0,
        "quarantined_total": 8,
        "silent_drops": 0,
        "balanced": True,
    }
    assert report["repairs"]["quarantine_breakdown"] == {
        "fecha_invalida_o_nula": 2,
        "valor_ica_no_numerico": 2,
        "valor_ica_no_positivo": 2,
        "valor_ica_mayor_500": 2,
    }

    med = pd.read_csv(processed_dir / "mediciones_calidad_aire.csv", dtype=str, keep_default_na=False)
    assert len(med) == 2
    assert set(med["nivel_ica_codigo"]) == {"1", "6"}
    assert set(med["nivel_ica"]) == {"Buena", "Peligrosa"}

    cua = pd.read_csv(processed_dir / "mediciones_cuarentena.csv", dtype=str, keep_default_na=False)
    assert len(cua) == 8
    assert (cua["regla_ref"] == QUARANTINE_RULE_REF).all()


def test_lapaz_three_station_disambiguation_historical_and_new_names(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    raw_dir = data_dir / "raw"
    processed_dir = data_dir / "processed"
    consolidated_dir = data_dir / "consolidated"
    raw_dir.mkdir(parents=True)

    rows = [
        # Historical ambiguous "LA PAZ" (3 distinct stations)
        ("2025-08-01T01:00:00+00:00", "LA PAZ", -16.4977984, -68.1336858, 30.0, "", "Sistema de Calidad de Aire de la Ciudad de La Paz"),
        ("2025-08-01T02:00:00+00:00", "LA PAZ", -16.5424872, -68.0716009, 55.0, "OK", "Sistema de Calidad de Aire de la Ciudad de La Paz"),
        ("2025-08-01T00:00:00", "LA PAZ", -16.544536, -68.018835, 65.0, "", RAW_MMAYA_TYPO),
        # New explicit names from updated lapaz_air_quality_extract.py
        ("2026-08-01T03:00:00+00:00", "LA PAZ - GARAJE MUNICIPAL", -16.4977984, -68.1336858, 35.0, "", "Sistema de Calidad de Aire de la Ciudad de La Paz"),
        ("2026-08-01T04:00:00+00:00", "LA PAZ - HOSPITAL LOS PINOS", -16.5424872, -68.0716009, 60.0, "OK", "Sistema de Calidad de Aire de la Ciudad de La Paz"),
    ]
    pd.DataFrame(
        rows,
        columns=[
            "fecha_hora_registro",
            "lugar_nombre",
            "latitude",
            "longitude",
            "valor_ica",
            "observaciones",
            "fuente",
        ],
    ).to_csv(raw_dir / "postgres2_lapaz_test.csv", index=False)

    report = reconcile_datasets(
        data_dir=data_dir,
        raw_dir=raw_dir,
        processed_dir=processed_dir,
        consolidated_dir=consolidated_dir,
        reference_dir=REFERENCE_DIR,
    )

    assert report["repairs"]["lapaz_stations_disambiguated_count"] == 3
    assert report["repairs"]["fuente_typo_normalized_count"] == 1

    med = pd.read_parquet(processed_dir / "mediciones_calidad_aire.parquet")
    assert set(med["estacion_id"]) == {
        "lpz_garaje_municipal",
        "lpz_hospital_los_pinos",
        "lpz_siarh_cota_cota",
    }
    assert (med["codigo_ine_depto"] == "02").all()
    assert (med["codigo_ine_muni"] == "020101").all()
    assert len(med[med["estacion_id"] == "lpz_garaje_municipal"]) == 2
    assert len(med[med["estacion_id"] == "lpz_hospital_los_pinos"]) == 2
    assert len(med[med["estacion_id"] == "lpz_siarh_cota_cota"]) == 1


def test_insufficient_data_flagging_excluded_from_station_valid_metrics(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    raw_dir = data_dir / "raw"
    processed_dir = data_dir / "processed"
    consolidated_dir = data_dir / "consolidated"
    raw_dir.mkdir(parents=True)

    rows = [
        ("2025-09-01T01:00:00+00:00", "LA PAZ - HOSPITAL LOS PINOS", -16.5424872, -68.0716009, 40.0, "OK", "Sistema de Calidad de Aire de la Ciudad de La Paz"),
        ("2025-09-01T02:00:00+00:00", "LA PAZ - HOSPITAL LOS PINOS", -16.5424872, -68.0716009, 60.0, "OK", "Sistema de Calidad de Aire de la Ciudad de La Paz"),
        (
            "2025-09-01T03:00:00+00:00",
            "LA PAZ - HOSPITAL LOS PINOS",
            -16.5424872,
            -68.0716009,
            490.0,
            "  no existe la cantidad suficiente de registros validos  ",
            "Sistema de Calidad de Aire de la Ciudad de La Paz",
        ),
    ]
    pd.DataFrame(
        rows,
        columns=[
            "fecha_hora_registro",
            "lugar_nombre",
            "latitude",
            "longitude",
            "valor_ica",
            "observaciones",
            "fuente",
        ],
    ).to_csv(raw_dir / "postgres2_insuf_test.csv", index=False)

    report = reconcile_datasets(
        data_dir=data_dir,
        raw_dir=raw_dir,
        processed_dir=processed_dir,
        consolidated_dir=consolidated_dir,
        reference_dir=REFERENCE_DIR,
    )

    assert report["accounting"]["raw_total"] == 3
    assert report["accounting"]["valid_total"] == 2
    assert report["accounting"]["flagged_insufficient_total"] == 1
    assert report["accounting"]["quarantined_total"] == 0

    est = pd.read_parquet(processed_dir / "estaciones_calidad_aire.parquet")
    assert len(est) == 1
    row = est.iloc[0]
    assert int(row["registros_totales"]) == 3
    assert int(row["registros_validos"]) == 2
    assert int(row["registros_insuficientes"]) == 1
    # Must be mean(40, 60)=50.0 and max(40, 60)=60.0 — NOT polluted by the 490.0 flagged row!
    assert row["ica_promedio_valido"] == pytest.approx(50.0)
    assert row["ica_maximo_valido"] == pytest.approx(60.0)


def test_discover_priority_data_over_raw_and_parquet_over_csv(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    raw_dir = data_dir / "raw"
    raw_dir.mkdir(parents=True)

    # Same stem in both data_dir and raw_dir, and both CSV & Parquet
    (raw_dir / "potosi_api_historical.csv").write_text("a\n1\n", encoding="utf-8")
    (raw_dir / "potosi_api_historical.parquet").write_bytes(b"raw")
    (data_dir / "potosi_api_historical.csv").write_text("a\n2\n", encoding="utf-8")
    (data_dir / "potosi_api_historical.parquet").write_bytes(b"fresh")
    (raw_dir / "gh_pages_air_quality_consolidated.csv").write_text("a\n3\n", encoding="utf-8")
    # Disallowed files
    (data_dir / "senamhi_alerts.parquet").write_bytes(b"x")
    (data_dir / "observatorio_san_calixto_sismos.csv").write_text("a\n4\n", encoding="utf-8")

    discovered = discover_air_quality_files(data_dir=data_dir, raw_dir=raw_dir)
    assert discovered == [
        raw_dir / "gh_pages_air_quality_consolidated.csv",
        data_dir / "potosi_api_historical.parquet",
    ]


# ---------------------------------------------------------------------------
# 3. Iteration 2 Regression Tests (Self-Hosted Overlap & Adversarial Fixes)
# ---------------------------------------------------------------------------


def _build_fresh_gamlp_and_siarh_from_baseline() -> tuple[pd.DataFrame, pd.DataFrame]:
    """Split committed gh_pages snapshot into realistic fresh GAMLP & SIARH extractor DataFrames."""
    gh = pd.read_csv(
        RAW_DIR / "gh_pages_air_quality_consolidated.csv", dtype=str, keep_default_na=False
    )
    is_gamlp = gh["fuente"].str.lower().str.contains("calidad de aire de la ciudad de la paz")
    gamlp = gh[is_gamlp].copy()
    # Mirror post-2026-07-17 lapaz_air_quality_extract.py explicit station names
    lat_num = pd.to_numeric(gamlp["latitude"], errors="coerce")
    gamlp["lugar_nombre"] = np.where(
        (lat_num - (-16.4977984)).abs() < (lat_num - (-16.5424872)).abs(),
        "LA PAZ - GARAJE MUNICIPAL",
        "LA PAZ - HOSPITAL LOS PINOS",
    )
    siarh = gh[~is_gamlp].copy()
    return gamlp, siarh


def test_self_hosted_full_overlap_superseding(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    raw_dir = data_dir / "raw"
    processed_dir = data_dir / "processed"
    consolidated_dir = data_dir / "consolidated"
    raw_dir.mkdir(parents=True)

    # Copy real committed raw snapshots
    shutil.copy2(RAW_DIR / "gh_pages_air_quality_consolidated.csv", raw_dir / "gh_pages_air_quality_consolidated.csv")
    shutil.copy2(RAW_DIR / "potosi_api_historical.parquet", raw_dir / "potosi_api_historical.parquet")

    gamlp, siarh = _build_fresh_gamlp_and_siarh_from_baseline()
    potosi = pd.read_parquet(RAW_DIR / "potosi_api_historical.parquet")

    new_gamlp = pd.DataFrame(
        [
            {
                "fecha_hora_registro": "2026-12-26T12:00:00+00:00",
                "lugar_nombre": "LA PAZ - GARAJE MUNICIPAL",
                "latitude": "-16.4977984",
                "longitude": "-68.1336858",
                "valor_ica": "44.0",
                "observaciones": "FRESH_GAMLP",
                "fuente": "Sistema de Calidad de Aire de la Ciudad de La Paz",
            }
        ]
    )
    new_siarh = pd.DataFrame(
        [
            {
                "fecha_hora_registro": "2026-12-26T00:00:00",
                "lugar_nombre": "COCHABAMBA",
                "latitude": "-17.4457357",
                "longitude": "-66.166421",
                "valor_ica": "52.0",
                "observaciones": "FRESH_SIARH",
                "fuente": RAW_MMAYA_TYPO,
            }
        ]
    )
    new_potosi = pd.DataFrame(
        [
            {
                "valor_ica": 31.5,
                "fecha_hora_registro": "2026-12-26T00:00:00+00:00",
                "fecha_hora_calculo": "2026-12-26T00:00:00+00:00",
                "latitude": -19.5718,
                "longitude": -65.7523,
                "lugar_nombre": "POTOSI - NORMAL EDUARDO AVAROA",
                "fuente": "Red MoniCA - Potosí",
            }
        ]
    )

    pd.concat([gamlp, new_gamlp], ignore_index=True).to_parquet(
        data_dir / "postgres2_ultimas-x-horas.parquet", index=False
    )
    pd.concat([siarh, new_siarh], ignore_index=True).to_parquet(
        data_dir / "monica_api_historical.parquet", index=False
    )
    pd.concat([potosi, new_potosi], ignore_index=True).to_parquet(
        data_dir / "potosi_api_historical.parquet", index=False
    )
    # Out-of-scope decoys that must still be ignored
    pd.DataFrame([{"alerta": "ROJA", "valor_ica": 999}]).to_parquet(
        data_dir / "senamhi_alerts.parquet", index=False
    )

    report = reconcile_datasets(
        data_dir=data_dir,
        raw_dir=raw_dir,
        processed_dir=processed_dir,
        consolidated_dir=consolidated_dir,
        reference_dir=REFERENCE_DIR,
    )

    acc = report["accounting"]
    assert acc["silent_drops"] == 0
    assert acc["balanced"] is True
    assert acc["raw_total"] == 32835 + 3
    assert acc["processed_total"] == 32826 + 3
    assert acc["valid_total"] == 32029 + 3
    assert acc["flagged_insufficient_total"] == 797
    assert acc["quarantined_total"] == 9
    assert report["repairs"]["overlap_superseded_count"] == 30284

    assert sum(s["row_count"] for s in report["sources"]) == acc["raw_total"]
    gh_src = next(s for s in report["sources"] if "gh_pages_air_quality_" in s["path"])
    assert gh_src["raw_file_row_count"] == 30284
    assert gh_src["superseded_overlap_rows"] == 30284
    assert gh_src["row_count"] == 0

    med = pd.read_parquet(processed_dir / "mediciones_calidad_aire.parquet")
    assert len(med) == 32829
    assert not med.duplicated(subset=["estacion_id", "fecha_hora_registro"]).any()
    assert "FRESH_GAMLP" in set(med["observaciones"])
    assert "FRESH_SIARH" in set(med["observaciones"])


def test_self_hosted_partial_window_preserves_older_history(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    raw_dir = data_dir / "raw"
    processed_dir = data_dir / "processed"
    consolidated_dir = data_dir / "consolidated"
    raw_dir.mkdir(parents=True)

    shutil.copy2(RAW_DIR / "gh_pages_air_quality_consolidated.csv", raw_dir / "gh_pages_air_quality_consolidated.csv")
    shutil.copy2(RAW_DIR / "potosi_api_historical.parquet", raw_dir / "potosi_api_historical.parquet")

    gamlp, siarh = _build_fresh_gamlp_and_siarh_from_baseline()
    potosi = pd.read_parquet(RAW_DIR / "potosi_api_historical.parquet")

    # Partial GAMLP window: 100 overlapping rows + 2 brand-new rows
    gamlp_overlap = gamlp.head(100).copy()
    gamlp_new = pd.DataFrame(
        [
            {
                "fecha_hora_registro": "2026-12-26T10:00:00+00:00",
                "lugar_nombre": "LA PAZ - GARAJE MUNICIPAL",
                "latitude": "-16.4977984",
                "longitude": "-68.1336858",
                "valor_ica": "41.0",
                "observaciones": "NEW_G1",
                "fuente": "Sistema de Calidad de Aire de la Ciudad de La Paz",
            },
            {
                "fecha_hora_registro": "2026-12-26T11:00:00+00:00",
                "lugar_nombre": "LA PAZ - HOSPITAL LOS PINOS",
                "latitude": "-16.5424872",
                "longitude": "-68.0716009",
                "valor_ica": "46.0",
                "observaciones": "NEW_G2",
                "fuente": "Sistema de Calidad de Aire de la Ciudad de La Paz",
            },
        ]
    )
    siarh_new = pd.DataFrame(
        [
            {
                "fecha_hora_registro": "2026-12-26T00:00:00",
                "lugar_nombre": "COCHABAMBA",
                "latitude": "-17.4457357",
                "longitude": "-66.166421",
                "valor_ica": "55.0",
                "observaciones": "NEW_S1",
                "fuente": RAW_MMAYA_TYPO,
            },
            {
                "fecha_hora_registro": "2026-12-27T00:00:00",
                "lugar_nombre": "TARIJA",
                "latitude": "-21.5355",
                "longitude": "-64.7296",
                "valor_ica": "32.0",
                "observaciones": "NEW_S2",
                "fuente": RAW_MMAYA_TYPO,
            },
        ]
    )
    potosi_new = pd.DataFrame(
        [
            {
                "valor_ica": 29.0,
                "fecha_hora_registro": "2026-12-26T00:00:00+00:00",
                "fecha_hora_calculo": "2026-12-26T00:00:00+00:00",
                "latitude": -19.5718,
                "longitude": -65.7523,
                "lugar_nombre": "POTOSI - NORMAL EDUARDO AVAROA",
                "fuente": "Red MoniCA - Potosí",
            }
        ]
    )

    pd.concat([gamlp_overlap, gamlp_new], ignore_index=True).to_parquet(
        data_dir / "postgres2_ultimas-x-horas.parquet", index=False
    )
    pd.concat([siarh, siarh_new], ignore_index=True).to_parquet(
        data_dir / "monica_api_historical.parquet", index=False
    )
    pd.concat([potosi, potosi_new], ignore_index=True).to_parquet(
        data_dir / "potosi_api_historical.parquet", index=False
    )

    report = reconcile_datasets(
        data_dir=data_dir,
        raw_dir=raw_dir,
        processed_dir=processed_dir,
        consolidated_dir=consolidated_dir,
        reference_dir=REFERENCE_DIR,
    )

    acc = report["accounting"]
    assert acc["silent_drops"] == 0
    assert acc["balanced"] is True
    assert acc["processed_total"] == 32826 + 5
    assert acc["quarantined_total"] == 9
    assert report["repairs"]["overlap_superseded_count"] == 8816

    gh_src = next(s for s in report["sources"] if "gh_pages_air_quality_" in s["path"])
    assert gh_src["raw_file_row_count"] == 30284
    assert gh_src["superseded_overlap_rows"] == 8816
    assert gh_src["row_count"] == 21468
    assert sum(s["row_count"] for s in report["sources"]) == acc["raw_total"]

    med = pd.read_parquet(processed_dir / "mediciones_calidad_aire.parquet")
    assert len(med) == 32831
    assert not med.duplicated(subset=["estacion_id", "fecha_hora_registro"]).any()
    assert len(med[med["fuente_codigo"] == "gamlp_lapaz"]) == 21568 + 2
    assert len(med[med["fuente_codigo"] == "monica_siarh_mmaya"]) == 8716 + 2


def test_self_hosted_partial_failure_preserves_unrefreshed_network_and_bad_dates(
    tmp_path: Path,
) -> None:
    data_dir = tmp_path / "data"
    raw_dir = data_dir / "raw"
    processed_dir = data_dir / "processed"
    consolidated_dir = data_dir / "consolidated"
    raw_dir.mkdir(parents=True)

    # Append 1 unparseable-date row to raw gh_pages to confirm it is NOT superseded
    gh_df = pd.read_csv(
        RAW_DIR / "gh_pages_air_quality_consolidated.csv", dtype=str, keep_default_na=False
    )
    bad_date_row = pd.DataFrame(
        [
            {
                "fecha_hora_registro": "not-a-valid-date",
                "lugar_nombre": "LA PAZ",
                "latitude": "-16.4977984",
                "longitude": "-68.1336858",
                "valor_ica": "42.0",
                "observaciones": "BAD_DATE_FALLBACK",
                "fuente": "Sistema de Calidad de Aire de la Ciudad de La Paz",
            }
        ]
    )
    pd.concat([gh_df, bad_date_row], ignore_index=True).to_csv(
        raw_dir / "gh_pages_air_quality_consolidated.csv", index=False
    )
    shutil.copy2(RAW_DIR / "potosi_api_historical.parquet", raw_dir / "potosi_api_historical.parquet")

    # Only GAMLP succeeded; SIARH extractor failed silently (no monica_api_* file in data_dir)
    gamlp, _ = _build_fresh_gamlp_and_siarh_from_baseline()
    new_gamlp = pd.DataFrame(
        [
            {
                "fecha_hora_registro": "2026-12-26T15:00:00+00:00",
                "lugar_nombre": "LA PAZ - GARAJE MUNICIPAL",
                "latitude": "-16.4977984",
                "longitude": "-68.1336858",
                "valor_ica": "39.0",
                "observaciones": "ONLY_GAMLP_FRESH",
                "fuente": "Sistema de Calidad de Aire de la Ciudad de La Paz",
            }
        ]
    )
    pd.concat([gamlp, new_gamlp], ignore_index=True).to_parquet(
        data_dir / "postgres2_ultimas-x-horas.parquet", index=False
    )

    report = reconcile_datasets(
        data_dir=data_dir,
        raw_dir=raw_dir,
        processed_dir=processed_dir,
        consolidated_dir=consolidated_dir,
        reference_dir=REFERENCE_DIR,
    )

    acc = report["accounting"]
    assert acc["silent_drops"] == 0
    assert acc["balanced"] is True
    assert report["repairs"]["overlap_superseded_count"] == 21568
    assert acc["processed_total"] == 32826 + 1
    assert acc["quarantined_total"] == 9 + 1
    assert report["repairs"]["quarantine_breakdown"]["fecha_invalida_o_nula"] == 1
    assert sum(s["row_count"] for s in report["sources"]) == acc["raw_total"]

    med = pd.read_parquet(processed_dir / "mediciones_calidad_aire.parquet")
    assert not med.duplicated(subset=["estacion_id", "fecha_hora_registro"]).any()
    assert len(med[med["fuente_codigo"] == "monica_siarh_mmaya"]) == 8716
    assert len(med[med["fuente_codigo"] == "gamlp_lapaz"]) == 21568 + 1

    cua = pd.read_csv(processed_dir / "mediciones_cuarentena.csv", dtype=str, keep_default_na=False)
    assert "BAD_DATE_FALLBACK" in set(cua["observaciones"])


def test_discover_case_insensitive_stem_precedence(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    raw_dir = data_dir / "raw"
    raw_dir.mkdir(parents=True)

    (raw_dir / "potosi_api_historical.parquet").write_bytes(b"raw")
    (data_dir / "POTOSI_API_HISTORICAL.csv").write_text("a\n1\n", encoding="utf-8")

    discovered = discover_air_quality_files(data_dir=data_dir, raw_dir=raw_dir)
    assert discovered == [data_dir / "POTOSI_API_HISTORICAL.csv"]


def test_empty_whitespace_none_lugar_nombre_never_maps_to_sucre(tmp_path: Path) -> None:
    deptos_ref, munis_ref = load_ine_dpa_reference(REFERENCE_DIR)

    for raw_place in ("", "   ", "\t\n", None):
        meta, was_lpz = disambiguate_station(
            raw_place, "monica_siarh_mmaya", -17.0, -65.0, deptos_ref, munis_ref
        )
        assert was_lpz is False
        assert meta["codigo_ine_depto"] == ""
        assert meta["departamento"] == ""
        assert meta["codigo_ine_muni"] == ""
        assert meta["ciudad"] == ""

    # Known non-baseline INE-DPA municipality must still match properly
    montero_meta, _ = disambiguate_station(
        "MONTERO", "monica_siarh_mmaya", -17.34, -63.25, deptos_ref, munis_ref
    )
    assert montero_meta["codigo_ine_depto"] == "07"
    assert montero_meta["departamento"] == "Santa Cruz"
    assert montero_meta["codigo_ine_muni"] == "071001"
    assert montero_meta["ciudad"] == "Montero"

    # End-to-end check with empty/null lugar_nombre in Parquet
    data_dir = tmp_path / "data"
    raw_dir = data_dir / "raw"
    raw_dir.mkdir(parents=True)
    pd.DataFrame(
        [
            {
                "fecha_hora_registro": "2025-07-29T00:00:00Z",
                "lugar_nombre": None,
                "latitude": -17.0,
                "longitude": -65.0,
                "valor_ica": 45.0,
                "observaciones": "",
                "fuente": RAW_MMAYA_TYPO,
            }
        ]
    ).to_parquet(raw_dir / "monica_api_empty_place.parquet", index=False)

    reconcile_datasets(
        data_dir=data_dir,
        raw_dir=raw_dir,
        processed_dir=data_dir / "processed",
        consolidated_dir=data_dir / "consolidated",
        reference_dir=REFERENCE_DIR,
    )
    med = pd.read_csv(
        data_dir / "processed" / "mediciones_calidad_aire.csv", dtype=str, keep_default_na=False
    )
    assert med.loc[0, "codigo_ine_depto"] == ""
    assert med.loc[0, "departamento"] == ""
    assert med.loc[0, "codigo_ine_muni"] == ""
    assert med.loc[0, "ciudad"] == ""


def test_embedded_crlf_and_cr_normalized_preserving_lf_hygiene(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    raw_dir = data_dir / "raw"
    processed_dir = data_dir / "processed"
    consolidated_dir = data_dir / "consolidated"
    raw_dir.mkdir(parents=True)

    pd.DataFrame(
        [
            {
                "fecha_hora_registro": "2025-07-29T10:00:00Z",
                "lugar_nombre": "COCHABAMBA",
                "latitude": -17.4457357,
                "longitude": -66.166421,
                "valor_ica": 55.0,
                "observaciones": "Linea 1\r\nLinea 2\rLinea 3",
                "fuente": RAW_MMAYA_TYPO,
            }
        ]
    ).to_parquet(raw_dir / "monica_api_crlf.parquet", index=False)

    report = reconcile_datasets(
        data_dir=data_dir,
        raw_dir=raw_dir,
        processed_dir=processed_dir,
        consolidated_dir=consolidated_dir,
        reference_dir=REFERENCE_DIR,
    )
    assert report["accounting"]["valid_total"] == 1
    assert report["accounting"]["silent_drops"] == 0

    csv_bytes = (processed_dir / "mediciones_calidad_aire.csv").read_bytes()
    utf8_no_bom, lf_only = check_text_hygiene(csv_bytes)
    assert utf8_no_bom is True
    assert lf_only is True

    med = pd.read_csv(
        processed_dir / "mediciones_calidad_aire.csv", dtype=str, keep_default_na=False
    )
    assert med.loc[0, "observaciones"] == "Linea 1\nLinea 2\nLinea 3"
    # Trailing space in fuente_cruda must remain intact
    assert med.loc[0, "fuente_cruda"] == RAW_MMAYA_TYPO


def test_bool_ica_rejected_and_raw_string_literals_preserved(tmp_path: Path) -> None:
    assert _parse_float(True) is None
    assert _parse_float(False) is None
    assert _parse_float(np.bool_(True)) is None
    assert _parse_float(np.bool_(False)) is None

    # 1. Parquet bool valor_ica -> quarantined as valor_ica_no_numerico
    data_dir = tmp_path / "bool_case"
    raw_dir = data_dir / "raw"
    raw_dir.mkdir(parents=True)
    pd.DataFrame(
        {
            "fecha_hora_registro": ["2025-07-29T10:00:00Z", "2025-07-29T11:00:00Z"],
            "lugar_nombre": ["LA PAZ - GARAJE MUNICIPAL", "LA PAZ - GARAJE MUNICIPAL"],
            "latitude": [-16.4977984, -16.4977984],
            "longitude": [-68.1336858, -68.1336858],
            "valor_ica": [True, False],
            "observaciones": [None, np.nan],
            "fuente": [
                "Sistema de Calidad de Aire de la Ciudad de La Paz",
                "Sistema de Calidad de Aire de la Ciudad de La Paz",
            ],
        }
    ).to_parquet(raw_dir / "postgres2_bool.parquet", index=False)

    report_bool = reconcile_datasets(
        data_dir=data_dir,
        raw_dir=raw_dir,
        processed_dir=data_dir / "processed",
        consolidated_dir=data_dir / "consolidated",
        reference_dir=REFERENCE_DIR,
    )
    assert report_bool["accounting"]["processed_total"] == 0
    assert report_bool["accounting"]["quarantined_total"] == 2
    assert report_bool["repairs"]["quarantine_breakdown"]["valor_ica_no_numerico"] == 2
    assert report_bool["repairs"]["quarantine_breakdown"]["valor_ica_no_positivo"] == 0

    cua_bool = pd.read_csv(
        data_dir / "processed" / "mediciones_cuarentena.csv", dtype=str, keep_default_na=False
    )
    assert (cua_bool["observaciones"] == "").all()

    # 2. CSV literal "NaN" in valor_ica and literal "none" in observaciones preserved as-is
    lit_dir = tmp_path / "lit_case"
    lit_raw = lit_dir / "raw"
    lit_raw.mkdir(parents=True)
    pd.DataFrame(
        [
            {
                "fecha_hora_registro": "2025-07-29T10:00:00Z",
                "lugar_nombre": "LA PAZ - GARAJE MUNICIPAL",
                "latitude": "-16.4977984",
                "longitude": "-68.1336858",
                "valor_ica": "NaN",
                "observaciones": "none",
                "fuente": "Sistema de Calidad de Aire de la Ciudad de La Paz",
            },
            {
                "fecha_hora_registro": "2025-07-29T11:00:00Z",
                "lugar_nombre": "LA PAZ - GARAJE MUNICIPAL",
                "latitude": "-16.4977984",
                "longitude": "-68.1336858",
                "valor_ica": "42.0",
                "observaciones": "none",
                "fuente": "Sistema de Calidad de Aire de la Ciudad de La Paz",
            },
        ]
    ).to_csv(lit_raw / "postgres2_literals.csv", index=False)

    report_lit = reconcile_datasets(
        data_dir=lit_dir,
        raw_dir=lit_raw,
        processed_dir=lit_dir / "processed",
        consolidated_dir=lit_dir / "consolidated",
        reference_dir=REFERENCE_DIR,
    )
    assert report_lit["accounting"]["valid_total"] == 1
    assert report_lit["accounting"]["quarantined_total"] == 1
    assert report_lit["repairs"]["quarantine_breakdown"]["valor_ica_no_numerico"] == 1

    cua_lit = pd.read_csv(
        lit_dir / "processed" / "mediciones_cuarentena.csv", dtype=str, keep_default_na=False
    )
    assert cua_lit.loc[0, "valor_ica_crudo"] == "NaN"
    assert cua_lit.loc[0, "observaciones"] == "none"

    med_lit = pd.read_csv(
        lit_dir / "processed" / "mediciones_calidad_aire.csv", dtype=str, keep_default_na=False
    )
    assert med_lit.loc[0, "observaciones"] == "none"


def test_strict_iso_timestamp_parsing_rejects_ambiguous_and_out_of_range(tmp_path: Path) -> None:
    with warnings.catch_warnings():
        warnings.simplefilter("error")

        # Valid ISO-8601 inputs
        assert _parse_utc_timestamp("2025-07-29") is not None
        assert _parse_utc_timestamp("2025-07-29 10:30:00") is not None
        tz_rollover = _parse_utc_timestamp("2025-07-29T22:30:00-04:00")
        assert tz_rollover is not None
        assert tz_rollover.strftime("%Y-%m-%dT%H:%M:%SZ") == "2025-07-30T02:30:00Z"
        assert _parse_utc_timestamp(pd.Timestamp("2025-07-29T10:30:00Z")) is not None

        # Invalid / ambiguous / out-of-range inputs must all return None with zero warnings
        bad_dates = [
            "2025",
            "1600-01-01",
            "2150-01-01",
            "29/07/2025",
            "07/29/2025",
            "12345",
            "0",
            "2025-02-30",
            "not-a-date",
            "",
            None,
        ]
        for bad in bad_dates:
            assert _parse_utc_timestamp(bad) is None, f"Expected None for {bad!r}"

        # End-to-end quarantine check
        data_dir = tmp_path / "ts_case"
        raw_dir = data_dir / "raw"
        raw_dir.mkdir(parents=True)
        rows = [
            {
                "fecha_hora_registro": bad if bad is not None else "",
                "lugar_nombre": "LA PAZ - GARAJE MUNICIPAL",
                "latitude": "-16.4977984",
                "longitude": "-68.1336858",
                "valor_ica": "40.0",
                "observaciones": "",
                "fuente": "Sistema de Calidad de Aire de la Ciudad de La Paz",
            }
            for bad in ["2025", "1600-01-01", "29/07/2025", "12345", "2025-02-30"]
        ]
        pd.DataFrame(rows).to_csv(raw_dir / "postgres2_bad_dates.csv", index=False)

        report = reconcile_datasets(
            data_dir=data_dir,
            raw_dir=raw_dir,
            processed_dir=data_dir / "processed",
            consolidated_dir=data_dir / "consolidated",
            reference_dir=REFERENCE_DIR,
        )
        assert report["accounting"]["processed_total"] == 0
        assert report["accounting"]["quarantined_total"] == 5
        assert report["repairs"]["quarantine_breakdown"]["fecha_invalida_o_nula"] == 5


def test_verify_csv_parquet_parity_fail_closed(tmp_path: Path) -> None:
    csv_path = tmp_path / "sample.csv"
    pq_path = tmp_path / "sample.parquet"

    df = pd.DataFrame({"id": ["a"], "flag": [True], "extra": ["x"]})
    df.to_parquet(pq_path, index=False)
    csv_path.write_text("id,flag,extra\na,true,x\n", encoding="utf-8", newline="\n")

    # 1. Unclassified column MUST raise ValueError (fail closed)
    with pytest.raises(ValueError, match="Unclassified column in parity check: extra"):
        verify_csv_parquet_parity(
            csv_path,
            pq_path,
            str_cols={"id"},
            int_cols=set(),
            nullable_int_cols=set(),
            float_cols=set(),
            bool_cols={"flag"},
        )

    # 2. Invalid boolean token in CSV MUST return False (not silently coerce to False)
    csv_path.write_text("id,flag,extra\na,yes,x\n", encoding="utf-8", newline="\n")
    assert (
        verify_csv_parquet_parity(
            csv_path,
            pq_path,
            str_cols={"id", "extra"},
            int_cols=set(),
            nullable_int_cols=set(),
            float_cols=set(),
            bool_cols={"flag"},
        )
        is False
    )

    # 3. Valid lowercase "true" passes
    csv_path.write_text("id,flag,extra\na,true,x\n", encoding="utf-8", newline="\n")
    assert (
        verify_csv_parquet_parity(
            csv_path,
            pq_path,
            str_cols={"id", "extra"},
            int_cols=set(),
            nullable_int_cols=set(),
            float_cols=set(),
            bool_cols={"flag"},
        )
        is True
    )


# ---------------------------------------------------------------------------
# 4. Iteration 3 Regression Guards: NaT/Native Temporals, Scalars & Parity
# ---------------------------------------------------------------------------


def test_parse_utc_timestamp_and_format_utc_iso_nat_native_and_overflow() -> None:
    # Construct unitless np.datetime64("NaT") outside strict warning filter because
    # NumPy 2.5+ emits a DeprecationWarning on generic-unit construction itself.
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        generic_nat = np.datetime64("NaT")

    with warnings.catch_warnings():
        warnings.simplefilter("error")

        # Null / NA / NaT / bool / non-scalar inputs must all return None with 0 warnings
        null_and_invalid_inputs = [
            None,
            pd.NaT,
            pd.Timestamp("NaT"),
            np.datetime64("NaT", "ns"),
            np.datetime64("NaT", "D"),
            generic_nat,
            pd.NA,
            float("nan"),
            np.float64("nan"),
            True,
            False,
            np.bool_(True),
            [None],
            [1, 2],
        ]
        for val in null_and_invalid_inputs:
            assert _parse_utc_timestamp(val) is None, f"Expected None for {val!r}"

        # Valid non-string temporal objects must normalize to plain UTC dt.datetime with 0 warnings
        naive_ts = _parse_utc_timestamp(pd.Timestamp("2025-07-29 10:30:00"))
        assert type(naive_ts) is dt.datetime
        assert naive_ts == dt.datetime(2025, 7, 29, 10, 30, 0, tzinfo=dt.timezone.utc)

        aware_ts = _parse_utc_timestamp(pd.Timestamp("2025-07-29T22:30:00-04:00"))
        assert type(aware_ts) is dt.datetime
        assert aware_ts == dt.datetime(2025, 7, 30, 2, 30, 0, tzinfo=dt.timezone.utc)

        ns_ts = _parse_utc_timestamp(pd.Timestamp("2025-07-29T10:30:00.123456789Z"))
        assert type(ns_ts) is dt.datetime
        assert ns_ts == dt.datetime(2025, 7, 29, 10, 30, 0, 123456, tzinfo=dt.timezone.utc)

        naive_dt = _parse_utc_timestamp(dt.datetime(2025, 7, 29, 10, 30, 0))
        assert type(naive_dt) is dt.datetime
        assert naive_dt == dt.datetime(2025, 7, 29, 10, 30, 0, tzinfo=dt.timezone.utc)

        aware_dt = _parse_utc_timestamp(
            dt.datetime(2025, 7, 29, 22, 30, 0, tzinfo=dt.timezone(dt.timedelta(hours=-4)))
        )
        assert type(aware_dt) is dt.datetime
        assert aware_dt == dt.datetime(2025, 7, 30, 2, 30, 0, tzinfo=dt.timezone.utc)

        np_dt = _parse_utc_timestamp(np.datetime64("2025-07-29T10:30:00"))
        assert type(np_dt) is dt.datetime
        assert np_dt == dt.datetime(2025, 7, 29, 10, 30, 0, tzinfo=dt.timezone.utc)

        np_date = _parse_utc_timestamp(np.datetime64("2025-07-29", "D"))
        assert type(np_date) is dt.datetime
        assert np_date == dt.datetime(2025, 7, 29, 0, 0, 0, tzinfo=dt.timezone.utc)

        py_date = _parse_utc_timestamp(dt.date(2025, 7, 29))
        assert type(py_date) is dt.datetime
        assert py_date == dt.datetime(2025, 7, 29, 0, 0, 0, tzinfo=dt.timezone.utc)

        # Overflow & out-of-range inputs must return None cleanly without crashing
        overflow_and_oor_inputs = [
            "0001-01-01T00:00:00+04:00",
            "9999-12-31T23:00:00-04:00",
            dt.datetime(1, 1, 1, 0, 0, tzinfo=dt.timezone(dt.timedelta(hours=4))),
            dt.datetime(9999, 12, 31, 23, 0, tzinfo=dt.timezone(dt.timedelta(hours=-4))),
            pd.Timestamp(np.datetime64("10000-01-01")),
            np.datetime64("0000-01-01"),
            np.datetime64("1600-01-01"),
            dt.date(1600, 1, 1),
            dt.date(2101, 1, 1),
        ]
        for bad in overflow_and_oor_inputs:
            assert _parse_utc_timestamp(bad) is None, f"Expected None for {bad!r}"

        # _format_utc_iso: naive treated as UTC (not host local TZ), NaT raises ValueError
        assert _format_utc_iso(dt.datetime(2025, 7, 29, 10, 0, 0)) == "2025-07-29T10:00:00Z"
        assert (
            _format_utc_iso(
                dt.datetime(2025, 7, 29, 22, 0, 0, tzinfo=dt.timezone(dt.timedelta(hours=-4)))
            )
            == "2025-07-30T02:00:00Z"
        )
        with pytest.raises(ValueError, match="Cannot format NaT/null"):
            _format_utc_iso(pd.NaT)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("case_id", "ts_series"),
    [
        (
            "utc_ns",
            pd.to_datetime(["2025-07-29T10:00:00Z", None], utc=True).astype("datetime64[ns, UTC]"),
        ),
        (
            "utc_default",
            pd.to_datetime(["2025-07-29T10:00:00Z", None], utc=True),
        ),
        (
            "naive_ns",
            pd.to_datetime(["2025-07-29 10:00:00", None]).astype("datetime64[ns]"),
        ),
        (
            "naive_default",
            pd.to_datetime(["2025-07-29 10:00:00", None]),
        ),
    ],
)
def test_parquet_native_datetime64_nat_quarantined_without_crash(
    tmp_path: Path,
    case_id: str,
    ts_series: pd.Series,
) -> None:
    data_dir = tmp_path / f"nat_{case_id}"
    raw_dir = data_dir / "raw"
    raw_dir.mkdir(parents=True)

    df = pd.DataFrame(
        {
            "fecha_hora_registro": ts_series,
            "lugar_nombre": ["LA PAZ - GARAJE MUNICIPAL", "LA PAZ - GARAJE MUNICIPAL"],
            "latitude": [-16.4977984, -16.4977984],
            "longitude": [-68.1336858, -68.1336858],
            "valor_ica": [42.0, 55.0],
            "observaciones": ["OK", "NAT_ROW"],
            "fuente": [
                "Sistema de Calidad de Aire de la Ciudad de La Paz",
                "Sistema de Calidad de Aire de la Ciudad de La Paz",
            ],
        }
    )
    df.to_parquet(raw_dir / f"postgres2_nat_{case_id}.parquet", index=False)

    with warnings.catch_warnings():
        warnings.simplefilter("error", UserWarning)
        report = reconcile_datasets(
            data_dir=data_dir,
            raw_dir=raw_dir,
            processed_dir=data_dir / "processed",
            consolidated_dir=data_dir / "consolidated",
            reference_dir=REFERENCE_DIR,
        )

    assert report["accounting"] == {
        "raw_total": 2,
        "processed_total": 1,
        "valid_total": 1,
        "flagged_insufficient_total": 0,
        "quarantined_total": 1,
        "silent_drops": 0,
        "balanced": True,
    }
    assert report["repairs"]["quarantine_breakdown"] == {
        "fecha_invalida_o_nula": 1,
        "valor_ica_no_numerico": 0,
        "valor_ica_no_positivo": 0,
        "valor_ica_mayor_500": 0,
    }
    for art in report["artifacts"].values():
        assert art["csv_parquet_parity"] is True
        assert art["utf8_no_bom"] is True
        assert art["lf_only"] is True

    med = pd.read_csv(
        data_dir / "processed" / "mediciones_calidad_aire.csv",
        dtype=str,
        keep_default_na=False,
    )
    assert len(med) == 1
    assert med.loc[0, "fecha_hora_registro"] == "2025-07-29T10:00:00Z"
    assert med.loc[0, "observaciones"] == "OK"

    quar = pd.read_csv(
        data_dir / "processed" / "mediciones_cuarentena.csv",
        dtype=str,
        keep_default_na=False,
    )
    assert len(quar) == 1
    assert quar.loc[0, "motivo_cuarentena"] == "fecha_invalida_o_nula"
    assert quar.loc[0, "fecha_hora_registro_crudo"] == ""
    assert quar.loc[0, "observaciones"] == "NAT_ROW"
    assert quar.loc[0, "regla_ref"] == QUARANTINE_RULE_REF


def test_parquet_arrow_date32_and_nonzero_nanoseconds_e2e(tmp_path: Path) -> None:
    # 1. Arrow pa.date32() Parquet column with valid date, None, and out-of-range date
    date32_dir = tmp_path / "date32_case"
    date32_raw = date32_dir / "raw"
    date32_raw.mkdir(parents=True)

    date32_table = pa.table(
        {
            "fecha_hora_registro": pa.array(
                [dt.date(2025, 7, 29), None, dt.date(1600, 1, 1)],
                type=pa.date32(),
            ),
            "lugar_nombre": pa.array(["Potosi - UATF", "Potosi - UATF", "Potosi - UATF"]),
            "latitude": pa.array([-19.5836, -19.5836, -19.5836]),
            "longitude": pa.array([-65.7531, -65.7531, -65.7531]),
            "valor_ica": pa.array([35.0, 40.0, 45.0]),
            "observaciones": pa.array(["VALID_DATE32", "NULL_DATE32", "OOR_DATE32"]),
            "fuente": pa.array(["Red MONICA Potosi", "Red MONICA Potosi", "Red MONICA Potosi"]),
        }
    )
    pq.write_table(date32_table, date32_raw / "potosi_api_date32.parquet")

    with warnings.catch_warnings():
        warnings.simplefilter("error", UserWarning)
        rep_date32 = reconcile_datasets(
            data_dir=date32_dir,
            raw_dir=date32_raw,
            processed_dir=date32_dir / "processed",
            consolidated_dir=date32_dir / "consolidated",
            reference_dir=REFERENCE_DIR,
        )

    assert rep_date32["accounting"] == {
        "raw_total": 3,
        "processed_total": 1,
        "valid_total": 1,
        "flagged_insufficient_total": 0,
        "quarantined_total": 2,
        "silent_drops": 0,
        "balanced": True,
    }
    assert rep_date32["repairs"]["quarantine_breakdown"]["fecha_invalida_o_nula"] == 2
    for art in rep_date32["artifacts"].values():
        assert art["csv_parquet_parity"] is True

    med_d32 = pd.read_csv(
        date32_dir / "processed" / "mediciones_calidad_aire.csv",
        dtype=str,
        keep_default_na=False,
    )
    assert len(med_d32) == 1
    assert med_d32.loc[0, "fecha_hora_registro"] == "2025-07-29T00:00:00Z"
    assert med_d32.loc[0, "observaciones"] == "VALID_DATE32"

    # 2. Parquet timestamp[ns, UTC] with nonzero nanoseconds + NaT -> 0 UserWarnings
    ns_dir = tmp_path / "ns_case"
    ns_raw = ns_dir / "raw"
    ns_raw.mkdir(parents=True)

    ns_df = pd.DataFrame(
        {
            "fecha_hora_registro": pd.to_datetime(
                ["2025-07-29T10:30:00.123456789Z", None], utc=True
            ).astype("datetime64[ns, UTC]"),
            "lugar_nombre": ["LA PAZ - GARAJE MUNICIPAL", "LA PAZ - GARAJE MUNICIPAL"],
            "latitude": [-16.4977984, -16.4977984],
            "longitude": [-68.1336858, -68.1336858],
            "valor_ica": [48.0, 52.0],
            "observaciones": ["NS_ROW", "NS_NAT"],
            "fuente": [
                "Sistema de Calidad de Aire de la Ciudad de La Paz",
                "Sistema de Calidad de Aire de la Ciudad de La Paz",
            ],
        }
    )
    ns_df.to_parquet(ns_raw / "postgres2_ns_prec.parquet", index=False)

    with warnings.catch_warnings():
        warnings.simplefilter("error", UserWarning)
        rep_ns = reconcile_datasets(
            data_dir=ns_dir,
            raw_dir=ns_raw,
            processed_dir=ns_dir / "processed",
            consolidated_dir=ns_dir / "consolidated",
            reference_dir=REFERENCE_DIR,
        )

    assert rep_ns["accounting"] == {
        "raw_total": 2,
        "processed_total": 1,
        "valid_total": 1,
        "flagged_insufficient_total": 0,
        "quarantined_total": 1,
        "silent_drops": 0,
        "balanced": True,
    }
    assert rep_ns["repairs"]["quarantine_breakdown"]["fecha_invalida_o_nula"] == 1
    for art in rep_ns["artifacts"].values():
        assert art["csv_parquet_parity"] is True

    med_ns = pd.read_csv(
        ns_dir / "processed" / "mediciones_calidad_aire.csv",
        dtype=str,
        keep_default_na=False,
    )
    assert len(med_ns) == 1
    assert med_ns.loc[0, "fecha_hora_registro"] == "2025-07-29T10:30:00.123456Z"


def test_hardened_scalar_helpers_and_boolean_parity_edge_cases(tmp_path: Path) -> None:
    # _parse_float: timedelta64 subclass trap, huge int overflow, non-scalars
    assert _parse_float(np.timedelta64("NaT", "ns")) is None
    assert _parse_float(np.timedelta64(5, "s")) is None
    assert _parse_float(10**400) is None
    assert _parse_float([42.0]) is None
    assert _parse_float(Decimal("42.5")) == pytest.approx(42.5)
    assert _parse_float(Decimal("sNaN")) is None

    # _clean_raw_str: 1-element null containers must NOT collapse to ""; Decimal("sNaN") -> ""
    assert _clean_raw_str([None]) == "[None]"
    assert _clean_raw_str(np.array([None], dtype=object)) == "[None]"
    assert _clean_raw_str(Decimal("sNaN")) == ""
    assert _clean_raw_str(Decimal("NaN")) == ""
    assert _clean_raw_str(pd.NaT) == ""
    assert _clean_raw_str("NaN") == "NaN"
    assert _clean_raw_str("none") == "none"

    # verify_csv_parquet_parity: reject Parquet nullable boolean with pd.NA
    csv_na = tmp_path / "bool_na.csv"
    pq_na = tmp_path / "bool_na.parquet"
    pd.DataFrame({"id": ["a"], "flag": pd.Series([pd.NA], dtype="boolean")}).to_parquet(
        pq_na, index=False
    )
    csv_na.write_text("id,flag\na,false\n", encoding="utf-8", newline="\n")
    assert (
        verify_csv_parquet_parity(
            csv_na,
            pq_na,
            str_cols={"id"},
            int_cols=set(),
            nullable_int_cols=set(),
            float_cols=set(),
            bool_cols={"flag"},
        )
        is False
    )

    # verify_csv_parquet_parity: reject Parquet str "false" masquerading as truthy bool
    csv_str = tmp_path / "bool_str.csv"
    pq_str = tmp_path / "bool_str.parquet"
    pd.DataFrame({"id": ["a"], "flag": ["false"]}).to_parquet(pq_str, index=False)
    csv_str.write_text("id,flag\na,true\n", encoding="utf-8", newline="\n")
    assert (
        verify_csv_parquet_parity(
            csv_str,
            pq_str,
            str_cols={"id"},
            int_cols=set(),
            nullable_int_cols=set(),
            float_cols=set(),
            bool_cols={"flag"},
        )
        is False
    )

    # verify_csv_parquet_parity: reject non-lowercase CSV boolean token "True"
    csv_upper = tmp_path / "bool_upper.csv"
    pq_upper = tmp_path / "bool_upper.parquet"
    pd.DataFrame({"id": ["a"], "flag": [True]}).to_parquet(pq_upper, index=False)
    csv_upper.write_text("id,flag\na,True\n", encoding="utf-8", newline="\n")
    assert (
        verify_csv_parquet_parity(
            csv_upper,
            pq_upper,
            str_cols={"id"},
            int_cols=set(),
            nullable_int_cols=set(),
            float_cols=set(),
            bool_cols={"flag"},
        )
        is False
    )
