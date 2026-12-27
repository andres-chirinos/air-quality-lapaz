"""Zero-silent-drop air quality reconciliation, station disambiguation, and quarantine.

Usage:
    uv run python -m air_quality_bo.reconcile
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import logging
import math
import re
import unicodedata
from collections import Counter
from decimal import Decimal
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from air_quality_bo.acquire import check_text_hygiene, sha256_bytes, utc_now_iso

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger(__name__)

# Strict air-quality-only allowlist (excludes SENAMHI, Observatorio San Calixto, etc.)
AIR_QUALITY_ALLOWED_PREFIXES: tuple[str, ...] = (
    "postgres2_",
    "monica_api_",
    "potosi_api_",
    "gh_pages_air_quality_",
)

QUARANTINE_RULE_REF = "/rules/validacion_ica_y_cuarentena.md"
INSUFFICIENT_OBS_MARKER = "NO EXISTE LA CANTIDAD SUFICIENTE DE REGISTROS VALIDOS"

QUARANTINE_REASONS: tuple[str, ...] = (
    "fecha_invalida_o_nula",
    "valor_ica_no_numerico",
    "valor_ica_no_positivo",
    "valor_ica_mayor_500",
)

MEDICIONES_COLUMNS: list[str] = [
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

CUARENTENA_COLUMNS: list[str] = [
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

ESTACIONES_COLUMNS: list[str] = [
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

CONSOLIDATED_COLUMNS: list[str] = [
    "fecha_hora_registro",
    "lugar_nombre",
    "latitude",
    "longitude",
    "valor_ica",
    "observaciones",
    "fuente",
]

# Reference coordinates for La Paz 3-station disambiguation
LAPAZ_COORDS: dict[str, tuple[float, float]] = {
    "lpz_garaje_municipal": (-16.4977984, -68.1336858),
    "lpz_hospital_los_pinos": (-16.5424872, -68.0716009),
    "lpz_siarh_cota_cota": (-16.544536, -68.018835),
}

# Canonical SIARH non-La Paz stations keyed by normalized place name
SIARH_STATIONS: dict[str, dict[str, str]] = {
    "EL ALTO": {
        "estacion_id": "el_alto_siarh",
        "estacion_nombre": "El Alto · Red MoniCA SIARH",
        "codigo_ine_depto": "02",
        "codigo_ine_muni": "020105",
        "ciudad": "El Alto",
    },
    "COBIJA": {
        "estacion_id": "cobija_siarh",
        "estacion_nombre": "Cobija · Red MoniCA SIARH",
        "codigo_ine_depto": "09",
        "codigo_ine_muni": "090101",
        "ciudad": "Cobija",
    },
    "COCHABAMBA": {
        "estacion_id": "cochabamba_siarh",
        "estacion_nombre": "Cochabamba · Red MoniCA SIARH",
        "codigo_ine_depto": "03",
        "codigo_ine_muni": "030101",
        "ciudad": "Cochabamba",
    },
    "QUILLACOLLO": {
        "estacion_id": "quillacollo_siarh",
        "estacion_nombre": "Quillacollo · Red MoniCA SIARH",
        "codigo_ine_depto": "03",
        "codigo_ine_muni": "030901",
        "ciudad": "Quillacollo",
    },
    "SACABA": {
        "estacion_id": "sacaba_siarh",
        "estacion_nombre": "Sacaba · Red MoniCA SIARH",
        "codigo_ine_depto": "03",
        "codigo_ine_muni": "031001",
        "ciudad": "Sacaba",
    },
    "ORURO": {
        "estacion_id": "oruro_siarh",
        "estacion_nombre": "Oruro · Red MoniCA SIARH",
        "codigo_ine_depto": "04",
        "codigo_ine_muni": "040101",
        "ciudad": "Oruro",
    },
    "POTOSI": {
        "estacion_id": "potosi_siarh",
        "estacion_nombre": "Potosí · Red MoniCA SIARH",
        "codigo_ine_depto": "05",
        "codigo_ine_muni": "050101",
        "ciudad": "Potosí",
    },
    "SANTA CRUZ": {
        "estacion_id": "santa_cruz_siarh",
        "estacion_nombre": "Santa Cruz de la Sierra · Red MoniCA SIARH",
        "codigo_ine_depto": "07",
        "codigo_ine_muni": "070101",
        "ciudad": "Santa Cruz de la Sierra",
    },
    "SANTA CRUZ DE LA SIERRA": {
        "estacion_id": "santa_cruz_siarh",
        "estacion_nombre": "Santa Cruz de la Sierra · Red MoniCA SIARH",
        "codigo_ine_depto": "07",
        "codigo_ine_muni": "070101",
        "ciudad": "Santa Cruz de la Sierra",
    },
    "SUCRE": {
        "estacion_id": "sucre_siarh",
        "estacion_nombre": "Sucre · Red MoniCA SIARH",
        "codigo_ine_depto": "01",
        "codigo_ine_muni": "010101",
        "ciudad": "Sucre",
    },
    "TARIJA": {
        "estacion_id": "tarija_siarh",
        "estacion_nombre": "Tarija · Red MoniCA SIARH",
        "codigo_ine_depto": "06",
        "codigo_ine_muni": "060101",
        "ciudad": "Tarija",
    },
    "TRINIDAD": {
        "estacion_id": "trinidad_siarh",
        "estacion_nombre": "Trinidad · Red MoniCA SIARH",
        "codigo_ine_depto": "08",
        "codigo_ine_muni": "080101",
        "ciudad": "Trinidad",
    },
}

# Canonical Red MONICA Potosí stations (live zones 3 & 4 + all other ZONE_MAPPING zones)
POTOSI_ZONE_STATIONS: list[tuple[tuple[str, ...], str, str]] = [
    (("UNIVERSIDAD AUTONOMA TOMAS FRIAS", "UATF"), "potosi_uatf", "Potosí · UATF"),
    (("NORMAL EDUARDO AVAROA",), "potosi_normal_avaroa", "Potosí · Normal Eduardo Avaroa"),
    (("PLAZA AMARRILLA", "PLAZA AMARILLA"), "potosi_plaza_amarilla", "Potosí · Plaza Amarilla"),
    (("NUEVA TERMINAL",), "potosi_nueva_terminal", "Potosí · Nueva Terminal"),
    (
        ("ESCUELA MUNICIPAL DE PLATERIA",),
        "potosi_escuela_plateria",
        "Potosí · Escuela Municipal de Platería",
    ),
    (
        ("PARQUE RECREACIONAL Y CULTURAL POTOSI",),
        "potosi_parque_recreacional",
        "Potosí · Parque Recreacional y Cultural",
    ),
    (("MERCADO UYUNI",), "potosi_mercado_uyuni", "Potosí · Mercado Uyuni"),
    (("EX TRANSITO",), "potosi_ex_transito", "Potosí · Ex Tránsito"),
    (("AVENIDA UNIVERSITARIA",), "potosi_avenida_universitaria", "Potosí · Avenida Universitaria"),
    (("BLANCO DE CAMPO",), "potosi_blanco_de_campo", "Potosí · Blanco de Campo"),
    (("PLAZA SAN PEDRO",), "potosi_plaza_san_pedro", "Potosí · Plaza San Pedro"),
    (("PLAZA TUMUSLA",), "potosi_plaza_tumusla", "Potosí · Plaza Tumusla"),
]


def _strip_accents_upper(value: str) -> str:
    nfkd = unicodedata.normalize("NFKD", value)
    ascii_only = "".join(ch for ch in nfkd if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", ascii_only).strip().upper()


def _slugify(value: str) -> str:
    norm = _strip_accents_upper(value).lower()
    slug = re.sub(r"[^a-z0-9]+", "_", norm).strip("_")
    return slug or "desconocido"


def is_allowed_air_quality_file(path: Path) -> bool:
    """Return True iff path is an allowlisted air-quality CSV or Parquet file."""
    if not path.is_file():
        return False
    suffix = path.suffix.lower()
    if suffix not in (".parquet", ".csv"):
        return False
    name_lower = path.name.lower()
    return any(name_lower.startswith(prefix) for prefix in AIR_QUALITY_ALLOWED_PREFIXES)


def discover_air_quality_files(
    data_dir: Path | None = None,
    raw_dir: Path | None = None,
) -> list[Path]:
    """Discover allowlisted air-quality files with data_dir > raw_dir and .parquet > .csv priority.

    Explicitly excludes non-allowlisted datasets such as senamhi_* and observatorio_san_calixto_*.
    """
    selected_by_stem: dict[str, Path] = {}

    # Priority order: data_dir first (fresh self-hosted extractions), then raw_dir (baseline snapshots).
    search_dirs: list[Path] = []
    if data_dir is not None and data_dir.exists():
        search_dirs.append(data_dir)
    if raw_dir is not None and raw_dir.exists():
        if data_dir is None or raw_dir.resolve() != data_dir.resolve():
            search_dirs.append(raw_dir)

    for directory in search_dirs:
        candidates_in_dir: dict[str, dict[str, Path]] = {}
        for entry in sorted(directory.iterdir(), key=lambda p: p.name):
            if not is_allowed_air_quality_file(entry):
                continue
            stem = entry.stem.lower()
            ext = entry.suffix.lower()
            candidates_in_dir.setdefault(stem, {})[ext] = entry

        for stem, ext_map in sorted(candidates_in_dir.items()):
            if stem in selected_by_stem:
                continue
            chosen = ext_map.get(".parquet") or ext_map.get(".csv")
            if chosen is not None:
                selected_by_stem[stem] = chosen

    return [selected_by_stem[stem] for stem in sorted(selected_by_stem)]


def load_ine_dpa_reference(reference_dir: Path) -> tuple[dict[str, str], dict[str, dict[str, str]]]:
    """Load official INE-DPA department and municipality tables as zero-padded strings."""
    ine_dir = reference_dir / "ine_dpa"
    deptos_path = ine_dir / "departamentos.csv"
    munis_path = ine_dir / "municipios.csv"

    if not deptos_path.exists() or not munis_path.exists():
        raise FileNotFoundError(
            f"Missing INE-DPA reference files under {ine_dir}. "
            "Run `uv run python -m air_quality_bo.acquire` first."
        )

    deptos_df = pd.read_csv(deptos_path, dtype=str, keep_default_na=False)
    munis_df = pd.read_csv(munis_path, dtype=str, keep_default_na=False)

    deptos: dict[str, str] = {}
    for _, row in deptos_df.iterrows():
        code = str(row["codigo_ine"]).strip().zfill(2)
        deptos[code] = str(row["departamento"]).strip()

    munis: dict[str, dict[str, str]] = {}
    for _, row in munis_df.iterrows():
        code = str(row["codigo_ine"]).strip().zfill(6)
        munis[code] = {
            "municipio": str(row["municipio"]).strip(),
            "alias": str(row.get("alias", "")).strip(),
            "codigo_departamento": str(row["codigo_departamento"]).strip().zfill(2),
            "departamento": str(row["departamento"]).strip(),
        }

    return deptos, munis


def normalize_source(fuente_cruda: str) -> tuple[str, str, bool]:
    """Normalize raw source label without mutating fuente_cruda.

    Returns (fuente_codigo, fuente_normalizada, typo_or_whitespace_repaired).
    """
    lower = fuente_cruda.lower()
    if "calidad de aire de la ciudad de la paz" in lower or "gamlp" in lower:
        return (
            "gamlp_lapaz",
            "Sistema de Calidad de Aire de la Ciudad de La Paz (GAMLP)",
            False,
        )
    if (
        "recursos hídricos" in lower
        or "recursos hidricos" in lower
        or "medio ambiente" in lower
        or "siarh" in lower
        or "mmaya" in lower
    ):
        repaired = bool(
            re.search(r"\bambienta\b", _strip_accents_upper(fuente_cruda).lower())
            or fuente_cruda != fuente_cruda.strip()
        )
        return (
            "monica_siarh_mmaya",
            "Sistema de Información Ambiental y de Recursos Hídricos — MMAyA",
            repaired,
        )
    if "potos" in lower or "red monica" in lower or "monica" in lower:
        return ("monica_potosi", "Red MoniCA — Potosí", False)

    clean = fuente_cruda.strip() or "Fuente desconocida"
    return (_slugify(clean), clean, False)


_STRICT_ISO_TS_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?)?$"
)
_MIN_VALID_YEAR = 1990
_MAX_VALID_YEAR = 2100


def _normalize_newlines(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _is_scalar_na(value: Any) -> bool:
    if value is None or value is pd.NaT:
        return True
    if isinstance(value, Decimal):
        return value.is_nan()
    if not pd.api.types.is_scalar(value):
        return False
    try:
        res = pd.isna(value)
    except (TypeError, ValueError):
        return False
    return isinstance(res, (bool, np.bool_)) and bool(res)


def _parse_float(value: Any) -> float | None:
    if value is None or isinstance(value, (bool, np.bool_, np.timedelta64)):
        return None
    if isinstance(value, (int, float, np.integer, np.floating)):
        try:
            fval = float(value)
        except (TypeError, ValueError, OverflowError):
            return None
        return None if (math.isnan(fval) or math.isinf(fval)) else fval
    if not isinstance(value, str) and not pd.api.types.is_scalar(value):
        return None
    s = str(value).strip()
    if not s or s.lower() in ("nan", "none", "null", "na", "<na>", "nat"):
        return None
    try:
        fval = float(s)
    except (ValueError, OverflowError):
        return None
    return None if (math.isnan(fval) or math.isinf(fval)) else fval


def _clean_raw_str(value: Any, *, preserve_whitespace: bool = False) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        s = _normalize_newlines(value)
        return s if preserve_whitespace else s.strip()
    if isinstance(value, float) and math.isnan(value):
        return ""
    if isinstance(value, Decimal) and value.is_nan():
        return ""
    if pd.api.types.is_scalar(value):
        try:
            if pd.isna(value):
                return ""
        except (TypeError, ValueError):
            pass
    s = _normalize_newlines(str(value))
    return s if preserve_whitespace else s.strip()


def _classify_ica(valor_ica: float) -> tuple[str, str]:
    if valor_ica <= 50.0:
        return "1", "Buena"
    if valor_ica <= 100.0:
        return "2", "Moderada"
    if valor_ica <= 150.0:
        return "3", "Dañina a grupos sensibles"
    if valor_ica <= 200.0:
        return "4", "Dañina a la salud"
    if valor_ica <= 300.0:
        return "5", "Muy dañina"
    return "6", "Peligrosa"


def _parse_utc_timestamp(value: Any) -> dt.datetime | None:
    if isinstance(value, (bool, np.bool_)):
        return None
    if isinstance(value, str):
        s = value.strip()
        if not s or not _STRICT_ISO_TS_RE.fullmatch(s):
            return None
        try:
            parsed = dt.datetime.fromisoformat(s)
        except ValueError:
            return None
    else:
        if _is_scalar_na(value):
            return None
        if isinstance(value, pd.Timestamp):
            try:
                parsed = value.to_pydatetime(warn=False)
            except (ValueError, OverflowError):
                return None
        elif isinstance(value, np.datetime64):
            try:
                ts = pd.Timestamp(value)
                if ts is pd.NaT:
                    return None
                parsed = ts.to_pydatetime(warn=False)
            except (ValueError, OverflowError, TypeError):
                return None
        elif isinstance(value, dt.datetime):
            parsed = value
        elif isinstance(value, dt.date):
            parsed = dt.datetime(value.year, value.month, value.day, tzinfo=dt.timezone.utc)
        else:
            return None

    if parsed.tzinfo is None or parsed.utcoffset() is None:
        utc_dt = parsed.replace(tzinfo=dt.timezone.utc)
    else:
        try:
            utc_dt = parsed.astimezone(dt.timezone.utc)
        except (OverflowError, ValueError):
            return None

    if utc_dt.year < _MIN_VALID_YEAR or utc_dt.year > _MAX_VALID_YEAR:
        return None
    return utc_dt


def _format_utc_iso(ts: dt.datetime) -> str:
    if _is_scalar_na(ts):
        raise ValueError("Cannot format NaT/null as UTC ISO-8601 timestamp")
    utc_ts = (
        ts.replace(tzinfo=dt.timezone.utc)
        if (ts.tzinfo is None or ts.utcoffset() is None)
        else ts.astimezone(dt.timezone.utc)
    )
    if utc_ts.microsecond:
        frac = f"{utc_ts.microsecond:06d}".rstrip("0")
        return utc_ts.strftime("%Y-%m-%dT%H:%M:%S") + f".{frac}Z"
    return utc_ts.strftime("%Y-%m-%dT%H:%M:%SZ")


def disambiguate_station(
    lugar_nombre_crudo: str | None,
    fuente_codigo: str,
    latitude: float | None,
    longitude: float | None,
    deptos_ref: dict[str, str],
    munis_ref: dict[str, dict[str, str]],
) -> tuple[dict[str, str], bool]:
    """Map raw station/place + coordinates + source to canonical station & INE-DPA codes.

    Returns (station_meta, was_lapaz_ambiguous_disambiguated).
    """
    lugar_clean = _clean_raw_str(lugar_nombre_crudo)
    norm_place = _strip_accents_upper(lugar_clean)
    was_lapaz_disambiguated = False

    # 1. Explicit La Paz GAMLP station names (post-2026-07-17 extractor format)
    if "GARAJE MUNICIPAL" in norm_place:
        meta = {
            "estacion_id": "lpz_garaje_municipal",
            "estacion_nombre": "La Paz · Garaje Municipal",
            "codigo_ine_depto": "02",
            "codigo_ine_muni": "020101",
            "ciudad": "La Paz",
        }
    elif "HOSPITAL LOS PINOS" in norm_place:
        meta = {
            "estacion_id": "lpz_hospital_los_pinos",
            "estacion_nombre": "La Paz · Hospital Los Pinos",
            "codigo_ine_depto": "02",
            "codigo_ine_muni": "020101",
            "ciudad": "La Paz",
        }
    # 2. Historical ambiguous "LA PAZ" (3 stations disambiguated by source + coordinates)
    elif norm_place == "LA PAZ":
        was_lapaz_disambiguated = True
        chosen_id: str
        if fuente_codigo == "monica_siarh_mmaya":
            chosen_id = "lpz_siarh_cota_cota"
        elif latitude is not None and longitude is not None:
            # Nearest canonical La Paz station by Euclidean degree distance
            candidates = (
                ("lpz_garaje_municipal", "lpz_hospital_los_pinos")
                if fuente_codigo == "gamlp_lapaz"
                else tuple(LAPAZ_COORDS.keys())
            )
            chosen_id = min(
                candidates,
                key=lambda sid: (
                    (latitude - LAPAZ_COORDS[sid][0]) ** 2
                    + (longitude - LAPAZ_COORDS[sid][1]) ** 2
                ),
            )
        else:
            chosen_id = (
                "lpz_garaje_municipal"
                if fuente_codigo == "gamlp_lapaz"
                else "lpz_siarh_cota_cota"
            )

        names = {
            "lpz_garaje_municipal": "La Paz · Garaje Municipal",
            "lpz_hospital_los_pinos": "La Paz · Hospital Los Pinos",
            "lpz_siarh_cota_cota": "La Paz · Red MoniCA SIARH",
        }
        meta = {
            "estacion_id": chosen_id,
            "estacion_nombre": names[chosen_id],
            "codigo_ine_depto": "02",
            "codigo_ine_muni": "020101",
            "ciudad": "La Paz",
        }
    # 3. Red MONICA Potosí zone stations
    elif fuente_codigo == "monica_potosi" or norm_place.startswith("POTOSI -"):
        matched_potosi: tuple[str, str] | None = None
        for tokens, sid, sname in POTOSI_ZONE_STATIONS:
            if any(tok in norm_place for tok in tokens):
                matched_potosi = (sid, sname)
                break
        if matched_potosi is None:
            zone_suffix = _slugify(norm_place.replace("POTOSI", "").strip(" -"))
            matched_potosi = (
                f"potosi_{zone_suffix}",
                f"Potosí · {lugar_clean.strip() or 'Desconocido'}",
            )
        meta = {
            "estacion_id": matched_potosi[0],
            "estacion_nombre": matched_potosi[1],
            "codigo_ine_depto": "05",
            "codigo_ine_muni": "050101",
            "ciudad": "Potosí",
        }
    # 4. Canonical SIARH stations
    elif norm_place in SIARH_STATIONS:
        meta = dict(SIARH_STATIONS[norm_place])
    else:
        # Graceful fallback lookup against INE-DPA municipios table
        matched_muni_code = ""
        matched_depto_code = ""
        matched_city = lugar_clean.strip()
        if norm_place:
            for mcode, minfo in munis_ref.items():
                candidates: set[str] = set()
                muni_clean = minfo.get("municipio", "").strip()
                if muni_clean:
                    candidates.add(_strip_accents_upper(muni_clean))
                alias_clean = minfo.get("alias", "").strip()
                if alias_clean:
                    candidates.add(_strip_accents_upper(alias_clean))
                if norm_place in candidates:
                    matched_muni_code = mcode
                    matched_depto_code = minfo["codigo_departamento"]
                    matched_city = alias_clean or muni_clean
                    break
        display_city = matched_city or "Desconocido"
        fallback_net_label = {
            "gamlp_lapaz": "GAMLP",
            "monica_siarh_mmaya": "Red MoniCA SIARH",
            "monica_potosi": "Red MoniCA Potosí",
        }.get(fuente_codigo, fuente_codigo.replace("_", " ").title())
        meta = {
            "estacion_id": f"{_slugify(norm_place)}_{fuente_codigo}",
            "estacion_nombre": f"{display_city} · {fallback_net_label}",
            "codigo_ine_depto": matched_depto_code,
            "codigo_ine_muni": matched_muni_code,
            "ciudad": matched_city,
        }

    # Validate against INE-DPA reference and attach official department name
    depto_code = meta["codigo_ine_depto"]
    muni_code = meta["codigo_ine_muni"]
    if depto_code:
        if depto_code not in deptos_ref:
            raise ValueError(f"codigo_ine_depto '{depto_code}' not found in INE-DPA reference")
        meta["departamento"] = deptos_ref[depto_code]
    else:
        meta["departamento"] = ""

    if muni_code:
        if muni_code not in munis_ref:
            raise ValueError(f"codigo_ine_muni '{muni_code}' not found in INE-DPA reference")
        if munis_ref[muni_code]["codigo_departamento"] != depto_code:
            raise ValueError(
                f"INE-DPA mismatch: municipality {muni_code} does not belong to department {depto_code}"
            )

    return meta, was_lapaz_disambiguated


def _read_raw_records(path: Path) -> list[dict[str, Any]]:
    """Read raw air-quality CSV or Parquet preserving unmodified string fields."""
    if path.suffix.lower() == ".parquet":
        df = pd.read_parquet(path)
        return df.to_dict(orient="records")
    df = pd.read_csv(path, dtype=str, keep_default_na=False)
    return df.to_dict(orient="records")


def _build_deterministic_id(prefix: str, key_parts: tuple[str, ...], seen: Counter[str]) -> str:
    base_key = "|".join(key_parts)
    occ = seen[base_key]
    seen[base_key] += 1
    digest = hashlib.sha1(f"{base_key}#{occ}".encode("utf-8")).hexdigest()[:16]
    return f"{prefix}_{digest}"


def _write_table_with_parity(
    df: pd.DataFrame,
    csv_path: Path,
    parquet_path: Path,
    *,
    str_cols: set[str],
    int_cols: set[str],
    nullable_int_cols: set[str],
    float_cols: set[str],
    bool_cols: set[str],
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Write CSV (UTF-8 no-BOM, LF) and Parquet, then programmatically verify exact parity."""
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    parquet_path.parent.mkdir(parents=True, exist_ok=True)

    out = df.copy()
    for col in str_cols:
        out[col] = (
            out[col]
            .fillna("")
            .astype(str)
            .str.replace("\r\n", "\n", regex=False)
            .str.replace("\r", "\n", regex=False)
        )
    for col in int_cols:
        out[col] = pd.Series(out[col], index=out.index, dtype="int64")
    for col in nullable_int_cols:
        out[col] = pd.Series(out[col], index=out.index, dtype="Int64")
    for col in float_cols:
        out[col] = pd.to_numeric(out[col], errors="coerce").astype("float64")
    for col in bool_cols:
        out[col] = out[col].astype("bool")

    # Serialize booleans as lowercase "true"/"false" in CSV while keeping native bool in Parquet
    csv_out = out.copy()
    for col in bool_cols:
        csv_out[col] = out[col].map({True: "true", False: "false"})

    csv_out.to_csv(csv_path, index=False, encoding="utf-8", lineterminator="\n")
    out.to_parquet(parquet_path, index=False)

    csv_bytes = csv_path.read_bytes()
    parquet_bytes = parquet_path.read_bytes()
    utf8_no_bom, lf_only = check_text_hygiene(csv_bytes)
    if not utf8_no_bom or not lf_only:
        raise ValueError(
            f"Encoding hygiene failure on {csv_path}: utf8_no_bom={utf8_no_bom}, lf_only={lf_only}"
        )

    parity_ok = verify_csv_parquet_parity(
        csv_path,
        parquet_path,
        str_cols=str_cols,
        int_cols=int_cols,
        nullable_int_cols=nullable_int_cols,
        float_cols=float_cols,
        bool_cols=bool_cols,
    )
    if not parity_ok:
        raise ValueError(f"CSV↔Parquet parity check failed for {csv_path.name}")

    csv_meta = {
        "path": csv_path.as_posix(),
        "row_count": int(len(out)),
        "byte_size": len(csv_bytes),
        "sha256": sha256_bytes(csv_bytes),
        "utf8_no_bom": utf8_no_bom,
        "lf_only": lf_only,
        "csv_parquet_parity": True,
    }
    parquet_meta = {
        "path": parquet_path.as_posix(),
        "row_count": int(len(out)),
        "byte_size": len(parquet_bytes),
        "sha256": sha256_bytes(parquet_bytes),
        "utf8_no_bom": True,
        "lf_only": True,
        "csv_parquet_parity": True,
    }
    return csv_meta, parquet_meta


def verify_csv_parquet_parity(
    csv_path: Path,
    parquet_path: Path,
    *,
    str_cols: set[str],
    int_cols: set[str],
    nullable_int_cols: set[str],
    float_cols: set[str],
    bool_cols: set[str],
) -> bool:
    """Read back both CSV and Parquet from disk and assert exact schema & value parity."""
    csv_raw = pd.read_csv(csv_path, dtype=str, keep_default_na=False)
    pq_df = pd.read_parquet(parquet_path)

    if list(csv_raw.columns) != list(pq_df.columns):
        logger.error("Column mismatch: csv=%s vs parquet=%s", list(csv_raw.columns), list(pq_df.columns))
        return False

    if len(csv_raw) != len(pq_df):
        logger.error("Row count mismatch: csv=%d vs parquet=%d", len(csv_raw), len(pq_df))
        return False

    classified_cols = str_cols | int_cols | nullable_int_cols | float_cols | bool_cols
    for col in csv_raw.columns:
        if col not in classified_cols:
            raise ValueError(f"Unclassified column in parity check: {col}")

    if len(csv_raw) == 0:
        return True

    for col in csv_raw.columns:
        if col in str_cols:
            csv_vals = csv_raw[col].astype(str).tolist()
            pq_vals = pq_df[col].fillna("").astype(str).tolist()
            if csv_vals != pq_vals:
                logger.error("String parity mismatch in column %s", col)
                return False
        elif col in int_cols:
            csv_vals = pd.to_numeric(csv_raw[col], errors="raise").astype("int64").tolist()
            pq_vals = pq_df[col].astype("int64").tolist()
            if csv_vals != pq_vals:
                logger.error("Int parity mismatch in column %s", col)
                return False
        elif col in nullable_int_cols:
            csv_vals = [None if v == "" else int(v) for v in csv_raw[col].tolist()]
            pq_vals = [None if pd.isna(v) else int(v) for v in pq_df[col].tolist()]
            if csv_vals != pq_vals:
                logger.error("Nullable Int parity mismatch in column %s", col)
                return False
        elif col in float_cols:
            csv_arr = pd.to_numeric(csv_raw[col].replace("", np.nan), errors="raise").to_numpy(dtype=float)
            pq_arr = pq_df[col].to_numpy(dtype=float)
            if not np.allclose(csv_arr, pq_arr, rtol=1e-9, atol=1e-9, equal_nan=True):
                logger.error("Float parity mismatch in column %s", col)
                return False
        elif col in bool_cols:
            raw_tokens = csv_raw[col].tolist()
            if any(tok not in ("true", "false") for tok in raw_tokens):
                logger.error("Invalid boolean token in CSV column %s", col)
                return False
            csv_vals = [tok == "true" for tok in raw_tokens]
            pq_raw = pq_df[col].tolist()
            if any(not isinstance(v, (bool, np.bool_)) for v in pq_raw):
                logger.error("Non-boolean or null value in Parquet bool column %s", col)
                return False
            pq_vals = [bool(v) for v in pq_raw]
            if csv_vals != pq_vals:
                logger.error("Bool parity mismatch in column %s", col)
                return False
        else:
            raise ValueError(f"Unclassified column in parity check: {col}")

    return True


def _rel_path(path: Path, project_root: Path | None) -> str:
    if project_root is not None:
        try:
            return path.resolve().relative_to(project_root.resolve()).as_posix()
        except ValueError:
            pass
    return path.as_posix()


def reconcile_datasets(
    *,
    data_dir: Path,
    raw_dir: Path,
    processed_dir: Path,
    consolidated_dir: Path,
    reference_dir: Path,
    project_root: Path | None = None,
) -> dict[str, Any]:
    """Execute zero-silent-drop air quality reconciliation and emit all M1 artifacts."""
    deptos_ref, munis_ref = load_ine_dpa_reference(reference_dir)
    input_files = discover_air_quality_files(data_dir=data_dir, raw_dir=raw_dir)
    if not input_files:
        raise FileNotFoundError(
            f"No allowlisted air-quality files found in data_dir={data_dir} or raw_dir={raw_dir}."
        )

    sources_meta_by_idx: dict[int, dict[str, Any]] = {}
    mediciones_rows: list[dict[str, Any]] = []
    cuarentena_rows: list[dict[str, Any]] = []

    raw_total = 0
    fuente_typo_normalized_count = 0
    lapaz_stations_disambiguated_count = 0
    overlap_superseded_count = 0
    quarantine_breakdown: dict[str, int] = {reason: 0 for reason in QUARANTINE_REASONS}

    med_id_counter: Counter[str] = Counter()
    cua_id_counter: Counter[str] = Counter()

    # Track station metadata across both processed and quarantined rows
    station_acc: dict[str, dict[str, Any]] = {}

    data_dir_resolved = data_dir.resolve() if data_dir is not None else None
    raw_dir_resolved = raw_dir.resolve() if raw_dir is not None else None

    def _classify_source(path: Path) -> tuple[bool, bool]:
        parent_resolved = path.parent.resolve()
        is_gh_pages_name = path.name.lower().startswith("gh_pages_air_quality_")
        is_raw_gh_pages = (
            raw_dir_resolved is not None
            and parent_resolved == raw_dir_resolved
            and is_gh_pages_name
        )
        is_fresh_data = (
            data_dir_resolved is not None
            and parent_resolved == data_dir_resolved
            and not is_gh_pages_name
        )
        return is_fresh_data, is_raw_gh_pages

    # Process fresh data_dir extracts BEFORE raw_dir/gh_pages_air_quality_* fallback snapshots
    # so canonical keys from fresh extracts supersede overlapping historical fallback rows.
    indexed_sources: list[tuple[int, Path, bool, bool]] = []
    for idx, src_path in enumerate(input_files):
        is_fresh_data, is_raw_gh_pages = _classify_source(src_path)
        indexed_sources.append((idx, src_path, is_fresh_data, is_raw_gh_pages))

    processing_order = sorted(
        indexed_sources,
        key=lambda item: (0 if item[2] else (2 if item[3] else 1), item[0]),
    )

    fresh_canonical_keys: set[tuple[str, str, str]] = set()

    for idx, src_path, is_fresh_data, is_raw_gh_pages in processing_order:
        records = _read_raw_records(src_path)
        src_bytes = src_path.read_bytes()
        file_active_count = 0
        file_superseded_count = 0

        for rec in records:
            raw_ts_val = rec.get("fecha_hora_registro")
            fecha_raw = _clean_raw_str(raw_ts_val)
            lugar_raw = _clean_raw_str(rec.get("lugar_nombre"))
            fuente_cruda = _clean_raw_str(rec.get("fuente"), preserve_whitespace=True)
            obs_raw = _clean_raw_str(rec.get("observaciones"))
            ica_raw = _clean_raw_str(rec.get("valor_ica"))

            lat = _parse_float(rec.get("latitude"))
            lon = _parse_float(rec.get("longitude"))

            fuente_codigo, fuente_norm, typo_repaired = normalize_source(fuente_cruda)
            station_meta, was_lpz_disambig = disambiguate_station(
                lugar_raw,
                fuente_codigo,
                lat,
                lon,
                deptos_ref,
                munis_ref,
            )

            estacion_id = station_meta["estacion_id"]
            parsed_ts = _parse_utc_timestamp(raw_ts_val)
            canonical_key = (
                (fuente_codigo, estacion_id, _format_utc_iso(parsed_ts))
                if parsed_ts is not None
                else None
            )

            if (
                is_raw_gh_pages
                and canonical_key is not None
                and canonical_key in fresh_canonical_keys
            ):
                overlap_superseded_count += 1
                file_superseded_count += 1
                continue

            if is_fresh_data and canonical_key is not None:
                fresh_canonical_keys.add(canonical_key)

            raw_total += 1
            file_active_count += 1
            if typo_repaired:
                fuente_typo_normalized_count += 1
            if was_lpz_disambig:
                lapaz_stations_disambiguated_count += 1

            tiene_hora = fuente_codigo == "gamlp_lapaz"
            frecuencia = "horaria" if tiene_hora else "diaria"

            # Initialize station accumulator
            if estacion_id not in station_acc:
                station_acc[estacion_id] = {
                    "estacion_id": estacion_id,
                    "estacion_nombre": station_meta["estacion_nombre"],
                    "lugar_nombre_crudo_counts": Counter(),
                    "codigo_ine_depto": station_meta["codigo_ine_depto"],
                    "departamento": station_meta["departamento"],
                    "codigo_ine_muni": station_meta["codigo_ine_muni"],
                    "ciudad": station_meta["ciudad"],
                    "lat_values": [],
                    "lon_values": [],
                    "fuente_codigo": fuente_codigo,
                    "fuente": fuente_norm,
                    "frecuencia_medicion": frecuencia,
                    "tiene_hora": tiene_hora,
                    "fechas": [],
                    "registros_validos": 0,
                    "registros_insuficientes": 0,
                    "registros_cuarentena": 0,
                    "valid_icas": [],
                }
            acc = station_acc[estacion_id]
            if lugar_raw:
                acc["lugar_nombre_crudo_counts"][lugar_raw] += 1
            if lat is not None:
                acc["lat_values"].append(lat)
            if lon is not None:
                acc["lon_values"].append(lon)

            # Precedence: (1) date -> (2) non-numeric ICA -> (3) ICA <= 0 -> (4) ICA > 500
            ica_val = _parse_float(rec.get("valor_ica"))

            quarantine_reason: str | None = None
            if parsed_ts is None:
                quarantine_reason = "fecha_invalida_o_nula"
            elif ica_val is None:
                quarantine_reason = "valor_ica_no_numerico"
            elif ica_val <= 0.0:
                quarantine_reason = "valor_ica_no_positivo"
            elif ica_val > 500.0:
                quarantine_reason = "valor_ica_mayor_500"

            if quarantine_reason is not None:
                quarantine_breakdown[quarantine_reason] += 1
                acc["registros_cuarentena"] += 1
                cua_id = _build_deterministic_id(
                    "cua",
                    (fuente_codigo, estacion_id, fecha_raw, ica_raw, quarantine_reason),
                    cua_id_counter,
                )
                cuarentena_rows.append(
                    {
                        "cuarentena_id": cua_id,
                        "fecha_hora_registro_crudo": fecha_raw,
                        "lugar_nombre_crudo": lugar_raw,
                        "estacion_id": estacion_id,
                        "estacion_nombre": station_meta["estacion_nombre"],
                        "codigo_ine_depto": station_meta["codigo_ine_depto"],
                        "departamento": station_meta["departamento"],
                        "codigo_ine_muni": station_meta["codigo_ine_muni"],
                        "ciudad": station_meta["ciudad"],
                        "latitude": lat if lat is not None else np.nan,
                        "longitude": lon if lon is not None else np.nan,
                        "valor_ica_crudo": ica_raw,
                        "fuente_codigo": fuente_codigo,
                        "fuente": fuente_norm,
                        "fuente_cruda": fuente_cruda,
                        "observaciones": obs_raw,
                        "motivo_cuarentena": quarantine_reason,
                        "regla_ref": QUARANTINE_RULE_REF,
                    }
                )
                continue

            # Non-quarantined measurement
            assert parsed_ts is not None and ica_val is not None
            iso_ts = _format_utc_iso(parsed_ts)
            fecha_str = parsed_ts.strftime("%Y-%m-%d")
            anio = parsed_ts.year
            mes = parsed_ts.month
            hora = parsed_ts.hour if tiene_hora else pd.NA

            nivel_code, nivel_label = _classify_ica(ica_val)
            is_insufficient = INSUFFICIENT_OBS_MARKER in _strip_accents_upper(obs_raw)
            calidad_bandera = "registros_insuficientes" if is_insufficient else "valido"
            es_valido = not is_insufficient

            acc["fechas"].append(fecha_str)
            if es_valido:
                acc["registros_validos"] += 1
                acc["valid_icas"].append(ica_val)
            else:
                acc["registros_insuficientes"] += 1

            reg_id = _build_deterministic_id(
                "med",
                (fuente_codigo, estacion_id, iso_ts, f"{ica_val:.6f}", obs_raw),
                med_id_counter,
            )
            mediciones_rows.append(
                {
                    "registro_id": reg_id,
                    "fecha_hora_registro": iso_ts,
                    "fecha": fecha_str,
                    "anio": anio,
                    "mes": mes,
                    "hora": hora,
                    "tiene_hora": tiene_hora,
                    "frecuencia_medicion": frecuencia,
                    "estacion_id": estacion_id,
                    "estacion_nombre": station_meta["estacion_nombre"],
                    "lugar_nombre_crudo": lugar_raw,
                    "codigo_ine_depto": station_meta["codigo_ine_depto"],
                    "departamento": station_meta["departamento"],
                    "codigo_ine_muni": station_meta["codigo_ine_muni"],
                    "ciudad": station_meta["ciudad"],
                    "latitude": lat if lat is not None else np.nan,
                    "longitude": lon if lon is not None else np.nan,
                    "valor_ica": ica_val,
                    "nivel_ica_codigo": nivel_code,
                    "nivel_ica": nivel_label,
                    "fuente_codigo": fuente_codigo,
                    "fuente": fuente_norm,
                    "fuente_cruda": fuente_cruda,
                    "observaciones": obs_raw,
                    "calidad_bandera": calidad_bandera,
                    "es_valido": es_valido,
                }
            )

        sources_meta_by_idx[idx] = {
            "path": _rel_path(src_path, project_root),
            "row_count": file_active_count,
            "raw_file_row_count": len(records),
            "superseded_overlap_rows": file_superseded_count,
            "sha256": sha256_bytes(src_bytes),
        }
        logger.info(
            "Loaded allowlisted air-quality source %s (active=%d, file_rows=%d, superseded_overlap=%d)",
            src_path.name,
            file_active_count,
            len(records),
            file_superseded_count,
        )

    sources_meta = [sources_meta_by_idx[i] for i in range(len(input_files))]

    # Build DataFrames with exact schema & deterministic ordering
    mediciones_df = pd.DataFrame(mediciones_rows, columns=MEDICIONES_COLUMNS)
    if not mediciones_df.empty:
        mediciones_df = mediciones_df.sort_values(
            ["fecha_hora_registro", "estacion_id", "registro_id"],
            kind="mergesort",
        ).reset_index(drop=True)

    cuarentena_df = pd.DataFrame(cuarentena_rows, columns=CUARENTENA_COLUMNS)
    if not cuarentena_df.empty:
        cuarentena_df = cuarentena_df.sort_values(
            ["estacion_id", "fecha_hora_registro_crudo", "cuarentena_id"],
            kind="mergesort",
        ).reset_index(drop=True)

    estaciones_rows: list[dict[str, Any]] = []
    for sid in sorted(station_acc):
        acc = station_acc[sid]
        lugar_counts: Counter[str] = acc["lugar_nombre_crudo_counts"]
        lugar_canonical = (
            " | ".join(sorted(lugar_counts.keys())) if lugar_counts else ""
        )
        fechas: list[str] = acc["fechas"]
        valid_icas: list[float] = acc["valid_icas"]
        lat_vals: list[float] = acc["lat_values"]
        lon_vals: list[float] = acc["lon_values"]

        registros_validos = int(acc["registros_validos"])
        registros_insuf = int(acc["registros_insuficientes"])
        registros_cuarentena = int(acc["registros_cuarentena"])
        registros_totales = registros_validos + registros_insuf

        estaciones_rows.append(
            {
                "estacion_id": sid,
                "estacion_nombre": acc["estacion_nombre"],
                "lugar_nombre_crudo": lugar_canonical,
                "codigo_ine_depto": acc["codigo_ine_depto"],
                "departamento": acc["departamento"],
                "codigo_ine_muni": acc["codigo_ine_muni"],
                "ciudad": acc["ciudad"],
                "latitude": float(lat_vals[0]) if lat_vals else np.nan,
                "longitude": float(lon_vals[0]) if lon_vals else np.nan,
                "fuente_codigo": acc["fuente_codigo"],
                "fuente": acc["fuente"],
                "frecuencia_medicion": acc["frecuencia_medicion"],
                "tiene_hora": bool(acc["tiene_hora"]),
                "fecha_inicio": min(fechas) if fechas else "",
                "fecha_fin": max(fechas) if fechas else "",
                "registros_totales": registros_totales,
                "registros_validos": registros_validos,
                "registros_insuficientes": registros_insuf,
                "registros_cuarentena": registros_cuarentena,
                "ica_promedio_valido": (
                    round(float(np.mean(valid_icas)), 2) if valid_icas else np.nan
                ),
                "ica_maximo_valido": (
                    round(float(np.max(valid_icas)), 2) if valid_icas else np.nan
                ),
            }
        )

    estaciones_df = pd.DataFrame(estaciones_rows, columns=ESTACIONES_COLUMNS)
    if not estaciones_df.empty:
        estaciones_df = estaciones_df.sort_values(
            ["codigo_ine_depto", "ciudad", "estacion_id"],
            kind="mergesort",
        ).reset_index(drop=True)

    # Legacy Kaggle consolidated dataset (7 exact columns, non-quarantined rows)
    if mediciones_df.empty:
        consolidated_df = pd.DataFrame(columns=CONSOLIDATED_COLUMNS)
    else:
        consolidated_df = pd.DataFrame(
            {
                "fecha_hora_registro": mediciones_df["fecha_hora_registro"],
                "lugar_nombre": mediciones_df["estacion_nombre"],
                "latitude": mediciones_df["latitude"],
                "longitude": mediciones_df["longitude"],
                "valor_ica": mediciones_df["valor_ica"],
                "observaciones": mediciones_df["observaciones"],
                "fuente": mediciones_df["fuente"],
            },
            columns=CONSOLIDATED_COLUMNS,
        )

    # Strict zero-silent-drop accounting assertions
    processed_total = len(mediciones_df)
    valid_total = int(mediciones_df["es_valido"].sum()) if processed_total else 0
    flagged_insufficient_total = processed_total - valid_total
    quarantined_total = len(cuarentena_df)
    silent_drops = raw_total - (valid_total + flagged_insufficient_total + quarantined_total)
    balanced = (silent_drops == 0) and (
        raw_total == valid_total + flagged_insufficient_total + quarantined_total
    )

    if not balanced:
        raise AssertionError(
            f"Row accounting mismatch! raw={raw_total}, valid={valid_total}, "
            f"flagged={flagged_insufficient_total}, quarantined={quarantined_total}, "
            f"silent_drops={silent_drops}"
        )

    if not mediciones_df.empty and mediciones_df["registro_id"].nunique() != len(mediciones_df):
        raise AssertionError("Duplicate registro_id generated in mediciones_calidad_aire!")

    # Write all artifacts and verify CSV↔Parquet parity + UTF-8 no-BOM + LF
    artifacts: dict[str, Any] = {}

    med_csv_meta, med_pq_meta = _write_table_with_parity(
        mediciones_df,
        processed_dir / "mediciones_calidad_aire.csv",
        processed_dir / "mediciones_calidad_aire.parquet",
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
    artifacts["mediciones_calidad_aire.csv"] = med_csv_meta
    artifacts["mediciones_calidad_aire.parquet"] = med_pq_meta

    cua_csv_meta, cua_pq_meta = _write_table_with_parity(
        cuarentena_df,
        processed_dir / "mediciones_cuarentena.csv",
        processed_dir / "mediciones_cuarentena.parquet",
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
    artifacts["mediciones_cuarentena.csv"] = cua_csv_meta
    artifacts["mediciones_cuarentena.parquet"] = cua_pq_meta

    est_csv_meta, est_pq_meta = _write_table_with_parity(
        estaciones_df,
        processed_dir / "estaciones_calidad_aire.csv",
        processed_dir / "estaciones_calidad_aire.parquet",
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
    artifacts["estaciones_calidad_aire.csv"] = est_csv_meta
    artifacts["estaciones_calidad_aire.parquet"] = est_pq_meta

    cons_csv_meta, cons_pq_meta = _write_table_with_parity(
        consolidated_df,
        consolidated_dir / "air_quality_consolidated.csv",
        consolidated_dir / "air_quality_consolidated.parquet",
        str_cols={
            "fecha_hora_registro",
            "lugar_nombre",
            "observaciones",
            "fuente",
        },
        int_cols=set(),
        nullable_int_cols=set(),
        float_cols={"latitude", "longitude", "valor_ica"},
        bool_cols=set(),
    )
    artifacts["air_quality_consolidated.csv"] = cons_csv_meta
    artifacts["air_quality_consolidated.parquet"] = cons_pq_meta

    # Relativize artifact paths if project_root is provided
    for meta in artifacts.values():
        meta["path"] = _rel_path(Path(meta["path"]), project_root)

    report: dict[str, Any] = {
        "generated_at": utc_now_iso(),
        "sources": sources_meta,
        "accounting": {
            "raw_total": raw_total,
            "processed_total": processed_total,
            "valid_total": valid_total,
            "flagged_insufficient_total": flagged_insufficient_total,
            "quarantined_total": quarantined_total,
            "silent_drops": silent_drops,
            "balanced": balanced,
        },
        "repairs": {
            "fuente_typo_normalized_count": fuente_typo_normalized_count,
            "lapaz_stations_disambiguated_count": lapaz_stations_disambiguated_count,
            "overlap_superseded_count": overlap_superseded_count,
            "quarantine_breakdown": quarantine_breakdown,
        },
        "artifacts": artifacts,
    }

    report_path = processed_dir / "reconciliation_report.json"
    report_text = json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
    report_path.write_text(report_text, encoding="utf-8", newline="\n")

    logger.info(
        "Reconciliation complete: raw=%d -> valid=%d + flagged=%d + quarantined=%d (silent_drops=%d, stations=%d)",
        raw_total,
        valid_total,
        flagged_insufficient_total,
        quarantined_total,
        silent_drops,
        len(estaciones_df),
    )
    return report


def build_arg_parser(default_root: Path) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Reconcile air quality datasets with zero silent drops and explicit quarantine."
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=default_root / "data",
        help="Primary data directory for freshly extracted files (default: data/)",
    )
    parser.add_argument(
        "--raw-dir",
        type=Path,
        default=default_root / "data" / "raw",
        help="Baseline raw snapshots directory (default: data/raw/)",
    )
    parser.add_argument(
        "--processed-dir",
        type=Path,
        default=default_root / "data" / "processed",
        help="Output directory for canonical processed tables and report (default: data/processed/)",
    )
    parser.add_argument(
        "--consolidated-dir",
        type=Path,
        default=default_root / "data" / "consolidated",
        help="Output directory for legacy Kaggle consolidated dataset (default: data/consolidated/)",
    )
    parser.add_argument(
        "--reference-dir",
        type=Path,
        default=default_root / "data" / "reference",
        help="Reference tables directory containing ine_dpa/ (default: data/reference/)",
    )
    return parser


def main(argv: list[str] | None = None) -> None:
    default_root = Path(__file__).resolve().parents[2]
    parser = build_arg_parser(default_root)
    args = parser.parse_args(argv)
    reconcile_datasets(
        data_dir=args.data_dir,
        raw_dir=args.raw_dir,
        processed_dir=args.processed_dir,
        consolidated_dir=args.consolidated_dir,
        reference_dir=args.reference_dir,
        project_root=default_root,
    )


if __name__ == "__main__":
    main()
