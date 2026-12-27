#!/usr/bin/env python3
"""Read-only synchronization from data/processed/ into gitignored dashboard/public/data/.

Strictly read-only on ``data/`` and ``knowledge/``.
Computes all analytical aggregates over valid measurements (``es_valido == true``)
while preserving complete processed CSV and Parquet datasets for direct local downloads.
Fails closed if any emitted UI display string violates the forbidden-jargon guardrails.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import shutil
import sys
from pathlib import Path
from typing import Any
from urllib.parse import quote

import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parent.parent
PROCESSED_DIR = REPO_ROOT / "data" / "processed"
KNOWLEDGE_INDEX = REPO_ROOT / "knowledge" / "index.md"
OUT_DIR = REPO_ROOT / "dashboard" / "public" / "data"

DEPT_SIGLA = {
    "01": "CHQ",
    "02": "LPZ",
    "03": "CBB",
    "04": "ORU",
    "05": "PTS",
    "06": "TJA",
    "07": "SCZ",
    "08": "BEN",
    "09": "PND",
}

MONTH_LABELS_ES = {
    1: "Ene",
    2: "Feb",
    3: "Mar",
    4: "Abr",
    5: "May",
    6: "Jun",
    7: "Jul",
    8: "Ago",
    9: "Sep",
    10: "Oct",
    11: "Nov",
    12: "Dic",
}

ICA_LEVELS = [
    {"codigo": "1", "etiqueta": "Buena", "etiqueta_corta": "Buena", "rango": "0–50", "min": 0.0, "max": 50.0},
    {"codigo": "2", "etiqueta": "Moderada", "etiqueta_corta": "Moderada", "rango": "51–100", "min": 50.0, "max": 100.0},
    {
        "codigo": "3",
        "etiqueta": "Dañina a grupos sensibles",
        "etiqueta_corta": "Sensible",
        "rango": "101–150",
        "min": 100.0,
        "max": 150.0,
    },
    {
        "codigo": "4",
        "etiqueta": "Dañina a la salud",
        "etiqueta_corta": "Dañina",
        "rango": "151–200",
        "min": 150.0,
        "max": 200.0,
    },
    {"codigo": "5", "etiqueta": "Muy dañina", "etiqueta_corta": "Alta", "rango": "201–300", "min": 200.0, "max": 300.0},
    {"codigo": "6", "etiqueta": "Peligrosa", "etiqueta_corta": "Peligrosa", "rango": "301–500", "min": 300.0, "max": 500.0},
]

SHORT_NETWORK_NAMES = {
    "Sistema de Calidad de Aire de la Ciudad de La Paz (GAMLP)": "Red GAMLP — La Paz",
    "Sistema de Información Ambiental y de Recursos Hídricos — MMAyA": "Red MoniCA — MMAyA",
    "Red MoniCA — Potosí": "Red MoniCA — Potosí",
}

# Forbidden technical jargon guardrails (survey_explorer_ui/handoff.md § 2.5)
# Explicitly allows CSV and Parquet on /datos/.
FORBIDDEN_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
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
    ("ISO/ratio jargon", re.compile(r"\b(?:BO-[BCHLNOPST]|1:0)\b", re.IGNORECASE)),
    (
        "Raw internal field names",
        re.compile(
            r"\b(?:ica50|zone_id|id_parametro|all_varchar|fue_reparado|calidad_bandera|fuente_cruda|"
            r"lugar_nombre|valor_ica|fecha_hora_registro|fecha_hora_calculo|codigo_ine|esquema_taxonomico)\b",
            re.IGNORECASE,
        ),
    ),
    ("Raw typo source label", re.compile(r"Informaci[oó]n Ambienta\s+y", re.IGNORECASE)),
    (
        "Raw snake_case identifier",
        re.compile(r"\b[A-Za-zÁÉÍÓÚÜÑáéíóúüñ][A-Za-z0-9ÁÉÍÓÚÜÑáéíóúüñ]*_[A-Za-z0-9ÁÉÍÓÚÜÑáéíóúüñ_]+\b"),
    ),
]

# Keys that intentionally carry machine routing IDs / URLs / filenames (not displayed as text)
NON_DISPLAY_KEYS = {
    "id",
    "codigo_ine",
    "href",
    "download_name",
    "sha256",
    "path",
    "archivo",
    "fecha",
    "fecha_inicio",
    "fecha_fin",
    "mes",
    "f",
    "sigla",
}


def classify_ica(value: float) -> tuple[str, str]:
    """Return (codigo, etiqueta) for a valid numeric ICA value."""
    if value <= 50.0:
        return "1", "Buena"
    if value <= 100.0:
        return "2", "Moderada"
    if value <= 150.0:
        return "3", "Dañina a grupos sensibles"
    if value <= 200.0:
        return "4", "Dañina a la salud"
    if value <= 300.0:
        return "5", "Muy dañina"
    return "6", "Peligrosa"


def format_bytes(size: int) -> str:
    """Format byte size into human-readable Spanish string."""
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.1f} KB".replace(".", ",")
    return f"{size / (1024 * 1024):.2f} MB".replace(".", ",")


def r2(val: Any) -> float:
    """Round a numeric value cleanly to 2 decimals."""
    fval = float(val)
    if math.isnan(fval) or math.isinf(fval):
        raise ValueError(f"Invalid non-finite float value: {val}")
    return round(fval, 2)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def opt_coord(val: Any) -> float | None:
    """Return finite WGS84 coordinate rounded to 6 decimals, or None if missing/non-finite."""
    if val is None or pd.isna(val):
        return None
    try:
        fval = float(val)
    except (TypeError, ValueError):
        return None
    return round(fval, 6) if math.isfinite(fval) else None


def write_json(path: Path, payload: Any) -> None:
    """Write deterministic UTF-8 (no BOM) LF JSON (strict RFC 8259, no NaN/Infinity)."""
    text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False) + "\n"
    path.write_bytes(text.encode("utf-8"))


def scan_display_strings(obj: Any, path_ctx: str = "") -> list[str]:
    """Fail-closed scanner over all UI display strings in emitted JSON payloads."""
    violations: list[str] = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in NON_DISPLAY_KEYS:
                continue
            violations.extend(scan_display_strings(v, f"{path_ctx}.{k}" if path_ctx else k))
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            # Compact row arrays in mediciones_validas.json only hold formatted timestamps & ints/floats
            violations.extend(scan_display_strings(item, f"{path_ctx}[{idx}]"))
    elif isinstance(obj, str):
        for label, pat in FORBIDDEN_PATTERNS:
            m = pat.search(obj)
            if m:
                violations.append(f"{path_ctx}: matched {label} ({m.group(0)!r}) in {obj!r}")
    return violations


def build_period_label(start_date: str, end_date: str) -> str:
    y1 = start_date[:4]
    y2 = end_date[:4]
    return y1 if y1 == y2 else f"{y1}–{y2}"


def load_optional_knowledge_date() -> str | None:
    """Read-only peek at knowledge/index.md if present; never fails if missing."""
    if not KNOWLEDGE_INDEX.exists():
        return None
    try:
        text = KNOWLEDGE_INDEX.read_text(encoding="utf-8")
        m = re.search(r"^\s*at:\s*['\"]?(\d{4}-\d{2}-\d{2})", text, re.MULTILINE)
        return m.group(1) if m else None
    except (OSError, UnicodeDecodeError):
        return None


def main() -> int:
    med_parquet = PROCESSED_DIR / "mediciones_calidad_aire.parquet"
    med_csv = PROCESSED_DIR / "mediciones_calidad_aire.csv"
    est_parquet = PROCESSED_DIR / "estaciones_calidad_aire.parquet"
    est_csv = PROCESSED_DIR / "estaciones_calidad_aire.csv"

    for req in (med_parquet, med_csv, est_parquet, est_csv):
        if not req.exists():
            print(f"ERROR: Missing required processed file: {req}", file=sys.stderr)
            return 1

    # Strictly read-only load
    med_df = pd.read_parquet(med_parquet)
    est_df = pd.read_parquet(est_parquet)

    total_rows = int(len(med_df))
    valid_df = med_df[med_df["es_valido"] == True].copy()  # noqa: E712
    valid_rows = int(len(valid_df))
    if valid_rows == 0:
        print("ERROR: Zero valid rows found in mediciones_calidad_aire.parquet", file=sys.stderr)
        return 1

    valid_df["valor_ica"] = pd.to_numeric(valid_df["valor_ica"], errors="raise")
    valid_df["codigo_ine_depto"] = valid_df["codigo_ine_depto"].astype(str).str.zfill(2)
    est_df["codigo_ine_depto"] = est_df["codigo_ine_depto"].astype(str).str.zfill(2)
    valid_df["mes_ym"] = valid_df["fecha"].str.slice(0, 7)

    # --- National KPIs ---
    nat_mean = r2(valid_df["valor_ica"].mean())
    nat_median = r2(valid_df["valor_ica"].median())
    nat_p95 = r2(np.percentile(valid_df["valor_ica"], 95))
    nat_max = r2(valid_df["valor_ica"].max())
    nat_lvl_code, nat_lvl_label = classify_ica(nat_mean)
    nat_start = str(valid_df["fecha"].min())
    nat_end = str(valid_df["fecha"].max())

    kpis_nacional = {
        "registros_validos": valid_rows,
        "ica_promedio": nat_mean,
        "ica_mediana": nat_median,
        "ica_p95": nat_p95,
        "ica_maximo": nat_max,
        "nivel_codigo": nat_lvl_code,
        "nivel": nat_lvl_label,
        "departamentos": int(valid_df["codigo_ine_depto"].nunique()),
        "ciudades": int(valid_df["ciudad"].nunique()),
        "estaciones": int(valid_df["estacion_id"].nunique()),
        "redes": int(valid_df["fuente"].nunique()),
        "fecha_inicio": nat_start,
        "fecha_fin": nat_end,
        "periodo": build_period_label(nat_start, nat_end),
    }
    optional_kb_date = load_optional_knowledge_date()
    if optional_kb_date:
        kpis_nacional["fecha_actualizacion"] = optional_kb_date

    # --- 9 Departments ---
    dept_records: list[dict[str, Any]] = []
    for code, grp in valid_df.groupby("codigo_ine_depto", sort=True):
        code_str = str(code).zfill(2)
        mean_v = r2(grp["valor_ica"].mean())
        lvl_code, lvl_label = classify_ica(mean_v)
        d_start = str(grp["fecha"].min())
        d_end = str(grp["fecha"].max())
        cities_list = sorted(grp["ciudad"].unique().tolist())
        dept_records.append(
            {
                "codigo_ine": code_str,
                "sigla": DEPT_SIGLA.get(code_str, code_str),
                "departamento": str(grp["departamento"].iloc[0]),
                "registros": int(len(grp)),
                "estaciones": int(grp["estacion_id"].nunique()),
                "ciudades": int(grp["ciudad"].nunique()),
                "lista_ciudades": cities_list,
                "ica_promedio": mean_v,
                "ica_mediana": r2(grp["valor_ica"].median()),
                "ica_p95": r2(np.percentile(grp["valor_ica"], 95)),
                "ica_maximo": r2(grp["valor_ica"].max()),
                "nivel_codigo": lvl_code,
                "nivel": lvl_label,
                "fecha_inicio": d_start,
                "fecha_fin": d_end,
                "periodo": build_period_label(d_start, d_end),
            }
        )
    dept_records.sort(key=lambda d: d["codigo_ine"])

    # --- 12 Cities ---
    city_records: list[dict[str, Any]] = []
    for (code, city), grp in valid_df.groupby(["codigo_ine_depto", "ciudad"], sort=True):
        code_str = str(code).zfill(2)
        mean_v = r2(grp["valor_ica"].mean())
        lvl_code, lvl_label = classify_ica(mean_v)
        c_start = str(grp["fecha"].min())
        c_end = str(grp["fecha"].max())
        city_records.append(
            {
                "ciudad": str(city),
                "departamento": str(grp["departamento"].iloc[0]),
                "codigo_ine": code_str,
                "estaciones": int(grp["estacion_id"].nunique()),
                "registros": int(len(grp)),
                "ica_promedio": mean_v,
                "ica_mediana": r2(grp["valor_ica"].median()),
                "ica_p95": r2(np.percentile(grp["valor_ica"], 95)),
                "ica_maximo": r2(grp["valor_ica"].max()),
                "nivel_codigo": lvl_code,
                "nivel": lvl_label,
                "fecha_inicio": c_start,
                "fecha_fin": c_end,
                "periodo": build_period_label(c_start, c_end),
                "redes": sorted(grp["fuente"].unique().tolist()),
            }
        )
    city_records.sort(key=lambda c: (-c["ica_promedio"], c["ciudad"]))

    # --- 6 ICA Levels ---
    lvl_counts = valid_df["nivel_ica_codigo"].astype(str).value_counts().to_dict()
    niveles_records: list[dict[str, Any]] = []
    for lvl in ICA_LEVELS:
        cnt = int(lvl_counts.get(lvl["codigo"], 0))
        niveles_records.append(
            {
                "codigo": lvl["codigo"],
                "etiqueta": lvl["etiqueta"],
                "etiqueta_corta": lvl["etiqueta_corta"],
                "rango": lvl["rango"],
                "registros": cnt,
                "porcentaje": r2((cnt / valid_rows) * 100.0),
            }
        )

    # --- Monthly National Trend ---
    tendencia_mensual: list[dict[str, Any]] = []
    for ym, grp in valid_df.groupby("mes_ym", sort=True):
        mean_v = r2(grp["valor_ica"].mean())
        lvl_code, lvl_label = classify_ica(mean_v)
        tendencia_mensual.append(
            {
                "mes": str(ym),
                "fecha": f"{ym}-01",
                "ica_promedio": mean_v,
                "ica_p95": r2(np.percentile(grp["valor_ica"], 95)),
                "ica_maximo": r2(grp["valor_ica"].max()),
                "registros": int(len(grp)),
                "estaciones": int(grp["estacion_id"].nunique()),
                "nivel_codigo": lvl_code,
                "nivel": lvl_label,
            }
        )

    # --- Normalized Networks (Fuentes) ---
    fuentes_records: list[dict[str, Any]] = []
    for fuente, grp in valid_df.groupby("fuente", sort=True):
        f_name = str(fuente)
        f_start = str(grp["fecha"].min())
        f_end = str(grp["fecha"].max())
        mean_v = r2(grp["valor_ica"].mean())
        lvl_code, lvl_label = classify_ica(mean_v)
        fuentes_records.append(
            {
                "nombre": f_name,
                "nombre_corto": SHORT_NETWORK_NAMES.get(f_name, f_name),
                "registros": int(len(grp)),
                "porcentaje": r2((len(grp) / valid_rows) * 100.0),
                "estaciones": int(grp["estacion_id"].nunique()),
                "ciudades": int(grp["ciudad"].nunique()),
                "ica_promedio": mean_v,
                "ica_maximo": r2(grp["valor_ica"].max()),
                "nivel_codigo": lvl_code,
                "nivel": lvl_label,
                "fecha_inicio": f_start,
                "fecha_fin": f_end,
                "periodo": build_period_label(f_start, f_end),
            }
        )
    fuentes_records.sort(key=lambda x: -x["registros"])

    # --- 16 Canonical Disambiguated Stations ---
    est_meta_map = est_df.set_index("estacion_id").to_dict(orient="index")
    estaciones_full: list[dict[str, Any]] = []
    estaciones_markers: list[dict[str, Any]] = []
    estaciones_tabla: list[dict[str, Any]] = []

    for sid, grp in valid_df.groupby("estacion_id", sort=True):
        sid_str = str(sid)
        if sid_str not in est_meta_map:
            print(
                f"ERROR: Measurement estacion_id '{sid_str}' missing from estaciones_calidad_aire.parquet",
                file=sys.stderr,
            )
            return 1
        meta = est_meta_map[sid_str]
        nombre = str(meta["estacion_nombre"])
        ciudad = str(meta["ciudad"])
        depto = str(meta["departamento"])
        code = str(meta["codigo_ine_depto"]).zfill(2)
        lat = opt_coord(meta["latitude"])
        lon = opt_coord(meta["longitude"])
        red = str(meta["fuente"])
        tiene_hora = bool(grp["tiene_hora"].any())
        valid_hours = grp.loc[grp["tiene_hora"] == True, "hora"].dropna()  # noqa: E712
        distinct_hours = int(valid_hours.nunique()) if tiene_hora else 0
        has_diurnal = bool(tiene_hora and distinct_hours > 1)
        frecuencia_label = "Horaria" if has_diurnal else "Diaria"

        s_start = str(grp["fecha"].min())
        s_end = str(grp["fecha"].max())
        s_period = build_period_label(s_start, s_end)
        mean_v = r2(grp["valor_ica"].mean())
        med_v = r2(grp["valor_ica"].median())
        p95_v = r2(np.percentile(grp["valor_ica"], 95))
        max_v = r2(grp["valor_ica"].max())
        lvl_code, lvl_label = classify_ica(mean_v)
        n_valid = int(len(grp))

        # Daily series for station chart
        serie_diaria: list[dict[str, Any]] = []
        for fdate, dgrp in grp.groupby("fecha", sort=True):
            serie_diaria.append(
                {
                    "f": str(fdate),
                    "p": r2(dgrp["valor_ica"].mean()),
                    "x": r2(dgrp["valor_ica"].max()),
                    "n": int(len(dgrp)),
                }
            )

        # 24h diurnal cycle ONLY when tiene_hora == true and distinct_hours > 1
        ciclo_horario: list[dict[str, Any]] = []
        if has_diurnal:
            h_df = grp[grp["tiene_hora"] == True].dropna(subset=["hora"]).copy()  # noqa: E712
            h_df["hora_int"] = h_df["hora"].astype(int)
            for h in range(24):
                hg = h_df[h_df["hora_int"] == h]["valor_ica"]
                if len(hg) > 0:
                    ciclo_horario.append(
                        {
                            "hora": h,
                            "etiqueta": f"{h:02d}h",
                            "promedio": r2(hg.mean()),
                            "p25": r2(np.percentile(hg, 25)),
                            "mediana": r2(hg.median()),
                            "p75": r2(np.percentile(hg, 75)),
                            "registros": int(len(hg)),
                        }
                    )
                else:
                    ciclo_horario.append(
                        {
                            "hora": h,
                            "etiqueta": f"{h:02d}h",
                            "promedio": None,
                            "p25": None,
                            "mediana": None,
                            "p75": None,
                            "registros": 0,
                        }
                    )

        # 12-month seasonality (Ene..Dic)
        estacionalidad: list[dict[str, Any]] = []
        for m_num in range(1, 13):
            mg = grp[grp["mes"] == m_num]["valor_ica"]
            if len(mg) > 0:
                estacionalidad.append(
                    {
                        "mes": m_num,
                        "etiqueta": MONTH_LABELS_ES[m_num],
                        "promedio": r2(mg.mean()),
                        "p25": r2(np.percentile(mg, 25)),
                        "mediana": r2(mg.median()),
                        "p75": r2(np.percentile(mg, 75)),
                        "maximo": r2(mg.max()),
                        "registros": int(len(mg)),
                    }
                )
            else:
                estacionalidad.append(
                    {
                        "mes": m_num,
                        "etiqueta": MONTH_LABELS_ES[m_num],
                        "promedio": None,
                        "p25": None,
                        "mediana": None,
                        "p75": None,
                        "maximo": None,
                        "registros": 0,
                    }
                )

        estaciones_full.append(
            {
                "id": sid_str,
                "nombre": nombre,
                "ciudad": ciudad,
                "departamento": depto,
                "codigo_ine": code,
                "lat": lat,
                "lon": lon,
                "red": red,
                "red_corta": SHORT_NETWORK_NAMES.get(red, red),
                "frecuencia": frecuencia_label,
                "tiene_hora": has_diurnal,
                "distinct_hours": distinct_hours,
                "fecha_inicio": s_start,
                "fecha_fin": s_end,
                "periodo": s_period,
                "registros": n_valid,
                "ica_promedio": mean_v,
                "ica_mediana": med_v,
                "ica_p95": p95_v,
                "ica_maximo": max_v,
                "nivel_codigo": lvl_code,
                "nivel": lvl_label,
                "serie_diaria": serie_diaria,
                "ciclo_horario": ciclo_horario,
                "estacionalidad": estacionalidad,
            }
        )

        estaciones_markers.append(
            {
                "id": sid_str,
                "nombre": nombre,
                "ciudad": ciudad,
                "departamento": depto,
                "codigo_ine": code,
                "lat": lat,
                "lon": lon,
                "red": SHORT_NETWORK_NAMES.get(red, red),
                "frecuencia": frecuencia_label,
                "registros": n_valid,
                "ica_promedio": mean_v,
                "ica_maximo": max_v,
                "nivel_codigo": lvl_code,
                "nivel": lvl_label,
            }
        )

        estaciones_tabla.append(
            {
                "id": sid_str,
                "estacion": nombre,
                "ciudad": ciudad,
                "departamento": depto,
                "red": SHORT_NETWORK_NAMES.get(red, red),
                "frecuencia": frecuencia_label,
                "registros": n_valid,
                "ica_promedio": mean_v,
                "ica_maximo": max_v,
                "nivel_codigo": lvl_code,
                "nivel": lvl_label,
                "periodo": s_period,
            }
        )

    estaciones_full.sort(key=lambda e: (e["codigo_ine"], e["ciudad"], e["nombre"]))
    estaciones_markers.sort(key=lambda e: (e["codigo_ine"], e["ciudad"], e["nombre"]))
    estaciones_tabla.sort(key=lambda e: (-e["registros"], e["estacion"]))

    # --- Compact valid measurements payload for /datos/ (all 32,029 valid rows) ---
    sorted_valid = valid_df.sort_values(
        by=["fecha_hora_registro", "estacion_nombre"], ascending=[False, True]
    ).reset_index(drop=True)

    dep_vocab = sorted(sorted_valid["departamento"].unique().tolist())
    ciu_vocab = sorted(sorted_valid["ciudad"].unique().tolist())
    est_vocab = sorted(sorted_valid["estacion_nombre"].unique().tolist())
    red_vocab = sorted(
        sorted_valid["fuente"].map(lambda x: SHORT_NETWORK_NAMES.get(str(x), str(x))).unique().tolist()
    )
    niv_vocab = [lvl["etiqueta"] for lvl in ICA_LEVELS]

    dep_idx = {v: i for i, v in enumerate(dep_vocab)}
    ciu_idx = {v: i for i, v in enumerate(ciu_vocab)}
    est_idx = {v: i for i, v in enumerate(est_vocab)}
    red_idx = {v: i for i, v in enumerate(red_vocab)}
    niv_idx = {v: i for i, v in enumerate(niv_vocab)}

    # Format clean Spanish-friendly timestamp: YYYY-MM-DD HH:MM if hourly, else YYYY-MM-DD
    fechas_col = sorted_valid["fecha"].tolist()
    fhr_col = sorted_valid["fecha_hora_registro"].tolist()
    th_col = sorted_valid["tiene_hora"].tolist()
    deps_col = sorted_valid["departamento"].tolist()
    cius_col = sorted_valid["ciudad"].tolist()
    ests_col = sorted_valid["estacion_nombre"].tolist()
    icas_col = sorted_valid["valor_ica"].tolist()
    nivs_col = sorted_valid["nivel_ica"].tolist()
    reds_col = sorted_valid["fuente"].tolist()

    compact_rows: list[list[Any]] = []
    for i in range(len(sorted_valid)):
        if th_col[i]:
            # ISO timestamp like 2026-06-25T14:22:48Z -> "2026-06-25 14:22"
            ts = str(fhr_col[i])
            f_disp = f"{ts[:10]} {ts[11:16]}" if len(ts) >= 16 else str(fechas_col[i])
        else:
            f_disp = str(fechas_col[i])
        r_short = SHORT_NETWORK_NAMES.get(str(reds_col[i]), str(reds_col[i]))
        compact_rows.append(
            [
                f_disp,
                dep_idx[str(deps_col[i])],
                ciu_idx[str(cius_col[i])],
                est_idx[str(ests_col[i])],
                r2(icas_col[i]),
                niv_idx[str(nivs_col[i])],
                red_idx[r_short],
            ]
        )

    mediciones_validas_payload = {
        "departamentos": dep_vocab,
        "ciudades": ciu_vocab,
        "estaciones": est_vocab,
        "redes": red_vocab,
        "niveles": niv_vocab,
        "filas": compact_rows,
    }

    departamentos_tabla = [
        {
            "codigo_ine": d["codigo_ine"],
            "departamento": d["departamento"],
            "ciudades": d["ciudades"],
            "estaciones": d["estaciones"],
            "registros": d["registros"],
            "ica_promedio": d["ica_promedio"],
            "ica_maximo": d["ica_maximo"],
            "nivel_codigo": d["nivel_codigo"],
            "nivel": d["nivel"],
            "periodo": d["periodo"],
        }
        for d in dept_records
    ]

    # --- Download cards metadata (stat read-only source files before writing OUT_DIR) ---
    med_csv_size = med_csv.stat().st_size
    med_pq_size = med_parquet.stat().st_size
    est_csv_size = est_csv.stat().st_size
    est_pq_size = est_parquet.stat().st_size

    datos_index_payload = {
        "totales": {
            "mediciones_validas": valid_rows,
            "mediciones_completas": total_rows,
            "estaciones": len(estaciones_full),
            "departamentos": len(dept_records),
            "periodo": kpis_nacional["periodo"],
        },
        "filtros": {
            "departamentos": dep_vocab,
            "niveles": [{"codigo": l["codigo"], "etiqueta": l["etiqueta"], "rango": l["rango"]} for l in ICA_LEVELS],
            "redes": red_vocab,
            "anios": sorted(valid_df["anio"].astype(int).unique().tolist(), reverse=True),
        },
        "descargas": [
            {
                "titulo": "Mediciones de calidad del aire",
                "descripcion": (
                    "Serie histórica completa de monitoreo en los nueve departamentos de Bolivia, "
                    "incluyendo indicadores de validez y coordenadas de cada estación."
                ),
                "registros": total_rows,
                "columnas": int(len(med_df.columns)),
                "csv": {
                    "href": "data/downloads/mediciones_calidad_aire.csv",
                    "download_name": "mediciones-calidad-aire-bolivia.csv",
                    "tamano_bytes": med_csv_size,
                    "tamano_legible": format_bytes(med_csv_size),
                },
                "parquet": {
                    "href": "data/downloads/mediciones_calidad_aire.parquet",
                    "download_name": "mediciones-calidad-aire-bolivia.parquet",
                    "tamano_bytes": med_pq_size,
                    "tamano_legible": format_bytes(med_pq_size),
                },
            },
            {
                "titulo": "Catálogo de estaciones",
                "descripcion": (
                    "Puntos de monitoreo oficiales con ubicación geográfica, red institucional, "
                    "frecuencia de medición y resúmenes por estación."
                ),
                "registros": int(len(est_df)),
                "columnas": int(len(est_df.columns)),
                "csv": {
                    "href": "data/downloads/estaciones_calidad_aire.csv",
                    "download_name": "estaciones-calidad-aire-bolivia.csv",
                    "tamano_bytes": est_csv_size,
                    "tamano_legible": format_bytes(est_csv_size),
                },
                "parquet": {
                    "href": "data/downloads/estaciones_calidad_aire.parquet",
                    "download_name": "estaciones-calidad-aire-bolivia.parquet",
                    "tamano_bytes": est_pq_size,
                    "tamano_legible": format_bytes(est_pq_size),
                },
            },
        ],
    }

    # --- Search Index for offline <dialog> ---
    search_items: list[dict[str, Any]] = []
    for d in dept_records:
        search_items.append(
            {
                "tipo": "Departamento",
                "titulo": d["departamento"],
                "detalle": f"ICA promedio {d['ica_promedio']:.1f} · {d['nivel']} · {d['estaciones']} estaciones",
                "href": f"territorio/?depto={d['codigo_ine']}",
            }
        )
    for c in city_records:
        search_items.append(
            {
                "tipo": "Ciudad",
                "titulo": c["ciudad"],
                "detalle": f"{c['departamento']} · ICA promedio {c['ica_promedio']:.1f} ({c['nivel']})",
                "href": f"estaciones/?ciudad={quote(c['ciudad'])}",
            }
        )
    for e in estaciones_full:
        search_items.append(
            {
                "tipo": "Estación",
                "titulo": e["nombre"],
                "detalle": f"{e['ciudad']}, {e['departamento']} · {e['red_corta']} · Frecuencia {e['frecuencia'].lower()}",
                "href": f"estaciones/?estacion={quote(e['id'])}",
            }
        )
    search_items.extend(
        [
            {
                "tipo": "Datos",
                "titulo": "Mediciones",
                "detalle": f"{valid_rows:,} registros válidos · Tabla filtrable y descargas CSV y Parquet".replace(",", "."),
                "href": "datos/?tabla=mediciones",
            },
            {
                "tipo": "Datos",
                "titulo": "Estaciones",
                "detalle": f"{len(estaciones_full)} estaciones oficiales en {len(city_records)} ciudades de Bolivia",
                "href": "datos/?tabla=estaciones",
            },
            {
                "tipo": "Datos",
                "titulo": "Departamentos",
                "detalle": f"Resumen comparativo de los {len(dept_records)} departamentos de Bolivia",
                "href": "datos/?tabla=departamentos",
            },
        ]
    )

    # Assemble all JSON payloads
    summary_payload = {
        "kpis": kpis_nacional,
        "departamentos": dept_records,
        "estaciones": estaciones_markers,
        "niveles": niveles_records,
        "tendencia_mensual": tendencia_mensual,
        "fuentes": fuentes_records,
    }
    territorio_payload = {
        "nacional": kpis_nacional,
        "departamentos": dept_records,
        "ciudades": city_records,
    }
    estaciones_payload = {
        "estaciones": estaciones_full,
        "ciudades": sorted(valid_df["ciudad"].unique().tolist()),
        "redes": sorted({e["red_corta"] for e in estaciones_full}),
    }

    payloads: dict[str, Any] = {
        "summary.json": summary_payload,
        "territorio.json": territorio_payload,
        "estaciones.json": estaciones_payload,
        "datos-index.json": datos_index_payload,
        "mediciones_validas.json": mediciones_validas_payload,
        "estaciones_tabla.json": estaciones_tabla,
        "departamentos_tabla.json": departamentos_tabla,
        "search-index.json": search_items,
    }

    # Fail-closed jargon guard BEFORE touching OUT_DIR so failures are 100% atomic
    all_violations: list[str] = []
    for fname, data in payloads.items():
        all_violations.extend(scan_display_strings(data, fname))
    if all_violations:
        print("ERROR: Forbidden technical jargon detected in emitted UI payloads:", file=sys.stderr)
        for v in all_violations[:30]:
            print(f"  - {v}", file=sys.stderr)
        return 1

    # Prepare clean output directory (gitignored dashboard/public/data) only after guard passes
    if OUT_DIR.exists():
        shutil.rmtree(OUT_DIR)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    downloads_dir = OUT_DIR / "downloads"
    downloads_dir.mkdir(parents=True, exist_ok=True)

    # Copy complete processed CSV & Parquet files for direct HTTP 200 downloads
    for src in (med_csv, med_parquet, est_csv, est_parquet):
        shutil.copy2(src, downloads_dir / src.name)

    # Write JSON files
    for fname, data in payloads.items():
        write_json(OUT_DIR / fname, data)

    # Emit manifest.json
    manifest_files: dict[str, dict[str, Any]] = {}
    for file_path in sorted(OUT_DIR.rglob("*")):
        if file_path.is_file() and file_path.name != "manifest.json":
            rel = file_path.relative_to(OUT_DIR).as_posix()
            manifest_files[rel] = {
                "bytes": file_path.stat().st_size,
                "sha256": sha256_file(file_path),
            }
    manifest_payload = {
        "valid_records": valid_rows,
        "total_processed_records": total_rows,
        "stations": len(estaciones_full),
        "departments": len(dept_records),
        "cities": len(city_records),
        "files": manifest_files,
    }
    write_json(OUT_DIR / "manifest.json", manifest_payload)

    out_display = OUT_DIR.relative_to(REPO_ROOT) if OUT_DIR.is_relative_to(REPO_ROOT) else OUT_DIR
    print(
        f"Synced dashboard data -> {out_display} "
        f"({valid_rows} valid / {total_rows} total rows, {len(estaciones_full)} stations, "
        f"{len(dept_records)} departments, {len(city_records)} cities, {len(manifest_files)} files)."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
