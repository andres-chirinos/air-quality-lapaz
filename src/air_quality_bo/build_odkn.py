"""Deterministic ODKN v0.4 / OKF v0.3 knowledge bundle builder for calidad-aire-bo.

Usage:
    uv run python -m air_quality_bo.build_odkn
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

import yaml

BUNDLE_ID = "calidad-aire-bo"
BUNDLE_DID = "did:web:datos.bo:calidad-aire-bo"
BUNDLE_BASE_URI = "https://datos.bo/bundles/calidad-aire-bo/"
GENERATOR_ACTOR = "antigravity/calidad-aire-bo-odkn-builder-0.1"
OKF_VERSION = "0.3"
BUNDLE_LICENSE = "CC-BY-4.0"

ROOT_PREFIXES: dict[str, str] = {
    "dct": "http://purl.org/dc/terms/",
    "dcat": "http://www.w3.org/ns/dcat#",
    "skos": "http://www.w3.org/2004/02/skos/core#",
    "prov": "http://www.w3.org/ns/prov#",
    "wd": "https://www.wikidata.org/wiki/",
    "ine-dpa": "https://datos.bo/bundles/ine-dpa/",
    "calidad-aire-bo": BUNDLE_BASE_URI,
}

# Editorial matte 6-level ICA scale (anchored at #B84A39)
NIVELES_ICA_ROWS: list[dict[str, str]] = [
    {
        "code": "1",
        "label": "Buena",
        "parent_code": "",
        "valid_from": "2014-01-01",
        "valid_to": "",
        "ica_min": "0",
        "ica_max": "50",
        "color_hex": "#4F7A65",
        "color_soft_hex": "#EDF3F0",
        "color_ink_hex": "#315443",
        "notes": "Calidad del aire satisfactoria; riesgo mínimo o nulo para la salud.",
    },
    {
        "code": "2",
        "label": "Moderada",
        "parent_code": "",
        "valid_from": "2014-01-01",
        "valid_to": "",
        "ica_min": "51",
        "ica_max": "100",
        "color_hex": "#A68F32",
        "color_soft_hex": "#F7F4E4",
        "color_ink_hex": "#665717",
        "notes": "Calidad aceptable; posible sensibilidad leve en personas muy vulnerables.",
    },
    {
        "code": "3",
        "label": "Dañina a grupos sensibles",
        "parent_code": "",
        "valid_from": "2014-01-01",
        "valid_to": "",
        "ica_min": "101",
        "ica_max": "150",
        "color_hex": "#C27D2C",
        "color_soft_hex": "#FBF4EA",
        "color_ink_hex": "#7D4C12",
        "notes": "Niños, adultos mayores y personas con afecciones respiratorias pueden experimentar efectos.",
    },
    {
        "code": "4",
        "label": "Dañina a la salud",
        "parent_code": "",
        "valid_from": "2014-01-01",
        "valid_to": "",
        "ica_min": "151",
        "ica_max": "200",
        "color_hex": "#B84A39",
        "color_soft_hex": "#F9ECEA",
        "color_ink_hex": "#8F3325",
        "notes": "Toda la población puede comenzar a experimentar efectos; grupos sensibles con mayor riesgo.",
    },
    {
        "code": "5",
        "label": "Muy dañina",
        "parent_code": "",
        "valid_from": "2014-01-01",
        "valid_to": "",
        "ica_min": "201",
        "ica_max": "300",
        "color_hex": "#7A4E73",
        "color_soft_hex": "#F4EEF3",
        "color_ink_hex": "#5C3756",
        "notes": "Alerta sanitaria; el riesgo de efectos adversos aumenta para toda la población.",
    },
    {
        "code": "6",
        "label": "Peligrosa",
        "parent_code": "",
        "valid_from": "2014-01-01",
        "valid_to": "",
        "ica_min": "301",
        "ica_max": "500",
        "color_hex": "#6E2233",
        "color_soft_hex": "#F5EAED",
        "color_ink_hex": "#5A1927",
        "notes": "Condiciones de emergencia sanitaria; evitar exposición prolongada al aire libre.",
    },
]

BANDERAS_CALIDAD_ROWS: list[dict[str, str]] = [
    {
        "code": "valido",
        "label": "Registro válido",
        "parent_code": "",
        "ambito": "mediciones",
        "incluido_en_metricas": "true",
        "valid_from": "2014-01-01",
        "valid_to": "",
        "notes": "Medición con fecha válida, valor ICA dentro del rango (0, 500] y sin alerta de registros insuficientes.",
    },
    {
        "code": "registros_insuficientes",
        "label": "Registros insuficientes en estación",
        "parent_code": "",
        "ambito": "mediciones",
        "incluido_en_metricas": "false",
        "valid_from": "2014-01-01",
        "valid_to": "",
        "notes": "Fila preservada con observación de fuente indicando cantidad insuficiente de registros válidos; excluida por defecto de promedios y máximos.",
    },
    {
        "code": "valor_ica_no_positivo",
        "label": "Cuarentena: valor ICA menor o igual a cero",
        "parent_code": "",
        "ambito": "cuarentena",
        "incluido_en_metricas": "false",
        "valid_from": "2014-01-01",
        "valid_to": "",
        "notes": "Registro derivado a cuarentena por presentar valor_ica <= 0.",
    },
    {
        "code": "valor_ica_mayor_500",
        "label": "Cuarentena: valor ICA superior a 500",
        "parent_code": "",
        "ambito": "cuarentena",
        "incluido_en_metricas": "false",
        "valid_from": "2014-01-01",
        "valid_to": "",
        "notes": "Registro derivado a cuarentena por exceder el límite superior de la escala estándar ICA (500).",
    },
    {
        "code": "valor_ica_no_numerico",
        "label": "Cuarentena: valor ICA no numérico o nulo",
        "parent_code": "",
        "ambito": "cuarentena",
        "incluido_en_metricas": "false",
        "valid_from": "2014-01-01",
        "valid_to": "",
        "notes": "Registro derivado a cuarentena por valor_ica vacío, nulo o no interpretable como número finito.",
    },
    {
        "code": "fecha_invalida_o_nula",
        "label": "Cuarentena: fecha inválida o nula",
        "parent_code": "",
        "ambito": "cuarentena",
        "incluido_en_metricas": "false",
        "valid_from": "2014-01-01",
        "valid_to": "",
        "notes": "Registro derivado a cuarentena por ausencia o formato inválido de fecha_hora_registro.",
    },
]

REDES_MONITOREO_ROWS: list[dict[str, str]] = [
    {
        "code": "gamlp_lapaz",
        "label": "Sistema de Calidad de Aire de la Ciudad de La Paz (GAMLP)",
        "parent_code": "",
        "frecuencia_medicion": "horaria",
        "institucion": "Gobierno Autónomo Municipal de La Paz (GAMLP)",
        "portal_uri": "https://lapaz.bo/",
        "valid_from": "2025-06-01",
        "valid_to": "",
        "notes": "Estaciones municipales de monitoreo continuo en el municipio de La Paz (Garaje Municipal y Hospital Los Pinos).",
    },
    {
        "code": "monica_siarh_mmaya",
        "label": "Sistema de Información Ambiental y de Recursos Hídricos — MMAyA",
        "parent_code": "",
        "frecuencia_medicion": "diaria",
        "institucion": "Ministerio de Medio Ambiente y Agua (MMAyA)",
        "portal_uri": "https://monica.siarh.gob.bo/",
        "valid_from": "2016-01-01",
        "valid_to": "",
        "notes": "Red Nacional de Monitoreo de Calidad del Aire (Red MoniCA) consolidada vía SIARH en 12 ciudades de los 9 departamentos.",
    },
    {
        "code": "monica_potosi",
        "label": "Red MoniCA — Potosí",
        "parent_code": "",
        "frecuencia_medicion": "diaria",
        "institucion": "Red MoniCA Potosí",
        "portal_uri": "http://redmonica.potosi.bo/",
        "valid_from": "2014-03-01",
        "valid_to": "",
        "notes": "Red de monitoreo local de calidad del aire de Potosí (estaciones Normal Eduardo Avaroa y UATF, usando ica50).",
    },
]


class _QuotedYamlDumper(yaml.SafeDumper):
    """YAML dumper with stable indentation and clean Unicode output."""


def _str_representer(dumper: yaml.SafeDumper, data: str) -> yaml.ScalarNode:
    # Quote strings that could be misread as YAML 1.1 booleans, floats, dates, or contain colons/leading zeros.
    ambiguous = {
        "yes",
        "no",
        "on",
        "off",
        "y",
        "n",
        "true",
        "false",
        "null",
        "~",
    }
    needs_quote = (
        data == ""
        or data.lower() in ambiguous
        or data[0] in ("0", "@", "`", "*", "&", "!", "%", "?", "-", "[", "{")
        or ": " in data
        or data.endswith(":")
        or data.endswith(" ")
        or data.startswith(" ")
        or _looks_like_date_or_version(data)
    )
    style = '"' if needs_quote else None
    return dumper.represent_scalar("tag:yaml.org,2002:str", data, style=style)


def _looks_like_date_or_version(value: str) -> bool:
    if value in ("0.3", "0.4", "1.0.0", "2.0", "3.0.2"):
        return True
    if len(value) >= 10 and value[4:5] == "-" and value[7:8] == "-" and value[:4].isdigit():
        return True
    return False


_QuotedYamlDumper.add_representer(str, _str_representer)


def _sha256_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _sha256_file(path: Path) -> str:
    return _sha256_bytes(path.read_bytes())


def _verify_utf8_no_bom_lf(path: Path) -> None:
    raw = path.read_bytes()
    if raw.startswith(b"\xef\xbb\xbf"):
        raise ValueError(f"UTF-8 BOM detected in {path}")
    if b"\r" in raw:
        raise ValueError(f"CR/CRLF line endings detected in {path}")
    raw.decode("utf-8")


def _write_text_lf(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    if not normalized.endswith("\n"):
        normalized += "\n"
    path.write_bytes(normalized.encode("utf-8"))


def _write_json_lf(path: Path, obj: Any) -> None:
    text = json.dumps(obj, ensure_ascii=False, indent=2) + "\n"
    _write_text_lf(path, text)


def _write_yaml_lf(path: Path, obj: Any) -> None:
    text = yaml.dump(
        obj,
        Dumper=_QuotedYamlDumper,
        allow_unicode=True,
        sort_keys=False,
        width=100,
    )
    _write_text_lf(path, text)


def _write_csv_lf(path: Path, fieldnames: list[str], rows: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=fieldnames,
            lineterminator="\n",
            extrasaction="raise",
        )
        writer.writeheader()
        for row in rows:
            writer.writerow(row)
    _verify_utf8_no_bom_lf(path)


def _render_md_with_frontmatter(frontmatter: dict[str, Any], body: str) -> str:
    fm_yaml = yaml.dump(
        frontmatter,
        Dumper=_QuotedYamlDumper,
        allow_unicode=True,
        sort_keys=False,
        width=100,
    ).rstrip("\n")
    return f"---\n{fm_yaml}\n---\n\n{body.strip()}\n"


def _read_csv_rows(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    _verify_utf8_no_bom_lf(path)
    with path.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        fieldnames = list(reader.fieldnames or [])
        rows = list(reader)
    return fieldnames, rows


_FORMULA_PREFIXES = ("=", "+", "@", "\t", "\r")


def _validate_crosswalk_cell(value: str, context: str) -> None:
    """Reject spreadsheet formula-injection prefixes that trigger ODKN-W015."""
    if not value:
        return
    if value[0] in _FORMULA_PREFIXES:
        raise ValueError(
            f"Crosswalk {context} contains disallowed CSV formula prefix {value[0]!r}: {value!r}"
        )
    if value[0] == "-":
        try:
            float(value)
        except ValueError as exc:
            raise ValueError(
                f"Crosswalk {context} starts with non-numeric '-': {value!r}"
            ) from exc


def _compute_bbox(rows: list[dict[str, str]], lat_col: str = "latitude", lon_col: str = "longitude") -> list[float]:
    lats: list[float] = []
    lons: list[float] = []
    for r in rows:
        raw_lat = r.get(lat_col)
        if raw_lat:
            try:
                val = float(raw_lat)
                if math.isfinite(val):
                    lats.append(val)
            except (ValueError, TypeError):
                pass
        raw_lon = r.get(lon_col)
        if raw_lon:
            try:
                val = float(raw_lon)
                if math.isfinite(val):
                    lons.append(val)
            except (ValueError, TypeError):
                pass
    if not lats or not lons:
        # Bolivia fallback national WGS84 bbox
        return [-69.64, -22.9, -57.45, -9.67]
    return [round(min(lons), 6), round(min(lats), 6), round(max(lons), 6), round(max(lats), 6)]


def _extract_iso_date(raw: str) -> str | None:
    val = (raw or "").strip()
    if len(val) >= 10 and val[4] == "-" and val[7] == "-" and val[:4].isdigit():
        return val[:10]
    return None


def _build_mediciones_schema() -> dict[str, Any]:
    return {
        "$schema": "https://datapackage.org/profiles/2.0/tableschema.json",
        "primaryKey": "registro_id",
        "missingValues": [""],
        "fields": [
            {
                "name": "registro_id",
                "type": "string",
                "description": "Identificador determinista estable de la medición reconciliada.",
                "constraints": {"required": True, "unique": True},
            },
            {
                "name": "fecha_hora_registro",
                "type": "datetime",
                "description": "Marca temporal normalizada en formato ISO-8601 UTC.",
                "constraints": {"required": True},
            },
            {
                "name": "fecha",
                "type": "date",
                "description": "Fecha calendario del registro (YYYY-MM-DD).",
                "constraints": {"required": True},
            },
            {
                "name": "anio",
                "type": "integer",
                "description": "Año calendario de la medición.",
                "constraints": {"required": True, "minimum": 2014, "maximum": 2100},
            },
            {
                "name": "mes",
                "type": "integer",
                "description": "Mes calendario de la medición (1 a 12).",
                "constraints": {"required": True, "minimum": 1, "maximum": 12},
            },
            {
                "name": "hora",
                "type": "integer",
                "description": "Hora UTC del registro (0 a 23) para estaciones horarias; vacío en registros diarios.",
                "constraints": {"required": False, "minimum": 0, "maximum": 23},
            },
            {
                "name": "tiene_hora",
                "type": "boolean",
                "description": "Indica si la medición dispone de resolución horaria explícita.",
                "constraints": {"required": True},
            },
            {
                "name": "frecuencia_medicion",
                "type": "string",
                "description": "Cadencia nominal de medición de la estación (horaria o diaria).",
                "constraints": {"required": True, "enum": ["horaria", "diaria"]},
            },
            {
                "name": "estacion_id",
                "type": "string",
                "description": "Identificador canónico de la estación de monitoreo tras desambiguación.",
                "constraints": {"required": True},
            },
            {
                "name": "estacion_nombre",
                "type": "string",
                "description": "Nombre legible y desambiguado de la estación de monitoreo.",
                "constraints": {"required": True},
            },
            {
                "name": "lugar_nombre_crudo",
                "type": "string",
                "description": "Etiqueta geográfica original recibida desde la fuente primaria.",
                "constraints": {"required": True},
            },
            {
                "name": "codigo_ine_depto",
                "type": "string",
                "description": "Código departamental INE-DPA de 2 dígitos con cero inicial (01 a 09).",
                "constraints": {"required": True, "pattern": "^0[1-9]$"},
            },
            {
                "name": "departamento",
                "type": "string",
                "description": "Nombre oficial del departamento según datos-bo/ine-dpa.",
                "constraints": {"required": True},
            },
            {
                "name": "codigo_ine_muni",
                "type": "string",
                "description": "Código municipal INE-DPA de 6 dígitos (DDPPMM) con cero inicial preservado.",
                "constraints": {"required": True, "pattern": "^[0-9]{6}$"},
            },
            {
                "name": "ciudad",
                "type": "string",
                "description": "Nombre normalizado de la ciudad o municipio monitoreado.",
                "constraints": {"required": True},
            },
            {
                "name": "latitude",
                "type": "number",
                "description": "Latitud geográfica WGS84 de la estación en grados decimales.",
                "constraints": {"required": True, "minimum": -23.0, "maximum": -9.0},
            },
            {
                "name": "longitude",
                "type": "number",
                "description": "Longitud geográfica WGS84 de la estación en grados decimales.",
                "constraints": {"required": True, "minimum": -70.0, "maximum": -57.0},
            },
            {
                "name": "valor_ica",
                "type": "number",
                "description": "Valor numérico del Índice de Calidad del Aire (ICA) en el rango (0, 500].",
                "constraints": {"required": True, "exclusiveMinimum": 0, "maximum": 500.0},
            },
            {
                "name": "nivel_ica_codigo",
                "type": "string",
                "description": "Código ordinal de categoría sanitaria ICA (1 a 6) conforme a niveles_ica.",
                "constraints": {"required": True, "enum": ["1", "2", "3", "4", "5", "6"]},
            },
            {
                "name": "nivel_ica",
                "type": "string",
                "description": "Etiqueta descriptiva de la categoría sanitaria del ICA.",
                "constraints": {"required": True},
            },
            {
                "name": "fuente_codigo",
                "type": "string",
                "description": "Código canónico de la red institucional de monitoreo conforme a redes_monitoreo.",
                "constraints": {
                    "required": True,
                    "enum": ["gamlp_lapaz", "monica_siarh_mmaya", "monica_potosi"],
                },
            },
            {
                "name": "fuente",
                "type": "string",
                "description": "Nombre institucional normalizado de la red de monitoreo.",
                "constraints": {"required": True},
            },
            {
                "name": "fuente_cruda",
                "type": "string",
                "description": "Etiqueta textual sin modificar proveniente de la fuente original para trazabilidad.",
                "constraints": {"required": True},
            },
            {
                "name": "observaciones",
                "type": "string",
                "description": "Notas técnicas u observaciones operativas originales de la estación.",
                "constraints": {"required": False},
            },
            {
                "name": "calidad_bandera",
                "type": "string",
                "description": "Bandera de calidad de la medición conforme a banderas_calidad.",
                "constraints": {"required": True, "enum": ["valido", "registros_insuficientes"]},
            },
            {
                "name": "es_valido",
                "type": "boolean",
                "description": "Indicador booleano verdadero únicamente cuando calidad_bandera es valido.",
                "constraints": {"required": True},
            },
        ],
    }


def _build_estaciones_schema() -> dict[str, Any]:
    return {
        "$schema": "https://datapackage.org/profiles/2.0/tableschema.json",
        "primaryKey": "estacion_id",
        "missingValues": [""],
        "fields": [
            {"name": "estacion_id", "type": "string", "description": "Identificador canónico único de la estación.", "constraints": {"required": True, "unique": True}},
            {"name": "estacion_nombre", "type": "string", "description": "Nombre legible y desambiguado de la estación.", "constraints": {"required": True}},
            {"name": "lugar_nombre_crudo", "type": "string", "description": "Etiqueta geográfica original reportada por la red fuente.", "constraints": {"required": True}},
            {"name": "codigo_ine_depto", "type": "string", "description": "Código departamental INE-DPA de 2 dígitos.", "constraints": {"required": True, "pattern": "^0[1-9]$"}},
            {"name": "departamento", "type": "string", "description": "Nombre oficial del departamento según INE-DPA.", "constraints": {"required": True}},
            {"name": "codigo_ine_muni", "type": "string", "description": "Código municipal INE-DPA de 6 dígitos (DDPPMM).", "constraints": {"required": True, "pattern": "^[0-9]{6}$"}},
            {"name": "ciudad", "type": "string", "description": "Ciudad o municipio donde opera la estación.", "constraints": {"required": True}},
            {"name": "latitude", "type": "number", "description": "Latitud WGS84 de referencia de la estación.", "constraints": {"required": True}},
            {"name": "longitude", "type": "number", "description": "Longitud WGS84 de referencia de la estación.", "constraints": {"required": True}},
            {"name": "fuente_codigo", "type": "string", "description": "Código canónico de la red institucional operadora.", "constraints": {"required": True, "enum": ["gamlp_lapaz", "monica_siarh_mmaya", "monica_potosi"]}},
            {"name": "fuente", "type": "string", "description": "Nombre institucional normalizado de la red operadora.", "constraints": {"required": True}},
            {"name": "frecuencia_medicion", "type": "string", "description": "Cadencia nominal de medición (horaria o diaria).", "constraints": {"required": True, "enum": ["horaria", "diaria"]}},
            {"name": "tiene_hora", "type": "boolean", "description": "Indica si la estación reporta resolución horaria.", "constraints": {"required": True}},
            {"name": "fecha_inicio", "type": "date", "description": "Fecha más antigua observada en mediciones reconciliadas.", "constraints": {"required": True}},
            {"name": "fecha_fin", "type": "date", "description": "Fecha más reciente observada en mediciones reconciliadas.", "constraints": {"required": True}},
            {"name": "registros_totales", "type": "integer", "description": "Total de registros no cuarentenados de la estación.", "constraints": {"required": True, "minimum": 0}},
            {"name": "registros_validos", "type": "integer", "description": "Total de registros con es_valido igual a true.", "constraints": {"required": True, "minimum": 0}},
            {"name": "registros_insuficientes", "type": "integer", "description": "Total de registros marcados como registros_insuficientes.", "constraints": {"required": True, "minimum": 0}},
            {"name": "registros_cuarentena", "type": "integer", "description": "Total de registros derivados a mediciones_cuarentena.", "constraints": {"required": True, "minimum": 0}},
            {"name": "ica_promedio_valido", "type": "number", "description": "Promedio aritmético de valor_ica calculado exclusivamente sobre registros válidos.", "constraints": {"required": True}},
            {"name": "ica_maximo_valido", "type": "number", "description": "Valor máximo de valor_ica registrado exclusivamente en filas válidas.", "constraints": {"required": True}},
        ],
    }


def _build_cuarentena_schema() -> dict[str, Any]:
    return {
        "$schema": "https://datapackage.org/profiles/2.0/tableschema.json",
        "primaryKey": "cuarentena_id",
        "missingValues": [""],
        "fields": [
            {"name": "cuarentena_id", "type": "string", "description": "Identificador determinista del registro en cuarentena.", "constraints": {"required": True, "unique": True}},
            {"name": "fecha_hora_registro_crudo", "type": "string", "description": "Marca temporal original sin alterar tal como llegó de la fuente.", "constraints": {"required": False}},
            {"name": "lugar_nombre_crudo", "type": "string", "description": "Etiqueta geográfica original del registro observado.", "constraints": {"required": True}},
            {"name": "estacion_id", "type": "string", "description": "Identificador canónico de la estación asociada.", "constraints": {"required": True}},
            {"name": "estacion_nombre", "type": "string", "description": "Nombre desambiguado de la estación asociada.", "constraints": {"required": True}},
            {"name": "codigo_ine_depto", "type": "string", "description": "Código departamental INE-DPA de 2 dígitos.", "constraints": {"required": True, "pattern": "^0[1-9]$"}},
            {"name": "departamento", "type": "string", "description": "Nombre oficial del departamento según INE-DPA.", "constraints": {"required": True}},
            {"name": "codigo_ine_muni", "type": "string", "description": "Código municipal INE-DPA de 6 dígitos (DDPPMM).", "constraints": {"required": True, "pattern": "^[0-9]{6}$"}},
            {"name": "ciudad", "type": "string", "description": "Nombre de la ciudad o municipio asociado.", "constraints": {"required": True}},
            {"name": "latitude", "type": "number", "description": "Latitud WGS84 de la estación.", "constraints": {"required": False}},
            {"name": "longitude", "type": "number", "description": "Longitud WGS84 de la estación.", "constraints": {"required": False}},
            {"name": "valor_ica_crudo", "type": "string", "description": "Valor ICA crudo que incumple el rango válido (0, 500].", "constraints": {"required": False}},
            {"name": "fuente_codigo", "type": "string", "description": "Código canónico de la red institucional de origen.", "constraints": {"required": True}},
            {"name": "fuente", "type": "string", "description": "Nombre normalizado de la red institucional de origen.", "constraints": {"required": True}},
            {"name": "fuente_cruda", "type": "string", "description": "Etiqueta textual sin modificar proveniente de la fuente original.", "constraints": {"required": True}},
            {"name": "observaciones", "type": "string", "description": "Observaciones textuales de la fuente primaria.", "constraints": {"required": False}},
            {
                "name": "motivo_cuarentena",
                "type": "string",
                "description": "Código tipificado del motivo de cuarentena conforme a banderas_calidad.",
                "constraints": {
                    "required": True,
                    "enum": [
                        "valor_ica_no_positivo",
                        "valor_ica_mayor_500",
                        "valor_ica_no_numerico",
                        "fecha_invalida_o_nula",
                    ],
                },
            },
            {
                "name": "regla_ref",
                "type": "string",
                "description": "Ruta dentro del paquete hacia el concepto Rule que fundamenta la cuarentena.",
                "constraints": {"required": True},
            },
        ],
    }


def _tableschema_to_odcs(dataset_id: str, title: str, description: str, schema: dict[str, Any]) -> dict[str, Any]:
    type_map = {
        "string": ("string", "VARCHAR"),
        "integer": ("integer", "BIGINT"),
        "number": ("number", "DOUBLE"),
        "boolean": ("boolean", "BOOLEAN"),
        "date": ("date", "DATE"),
        "datetime": ("timestamp", "TIMESTAMP"),
    }
    properties: list[dict[str, Any]] = []
    for f in schema["fields"]:
        logical, physical = type_map.get(f["type"], ("string", "VARCHAR"))
        required = bool((f.get("constraints") or {}).get("required", False))
        prop: dict[str, Any] = {
            "name": f["name"],
            "logicalType": logical,
            "physicalType": physical,
            "required": required,
            "description": f["description"],
        }
        properties.append(prop)

    return {
        "apiVersion": "v3.0.2",
        "kind": "DataContract",
        "id": f"urn:{BUNDLE_ID}:contract:{dataset_id}",
        "version": "1.0.0",
        "status": "active",
        "name": dataset_id,
        "domain": "calidad-aire",
        "description": {
            "purpose": description,
            "usage": f"Tabla analítica {title} del paquete abierto {BUNDLE_ID} (TLP:CLEAR, CC-BY-4.0).",
        },
        "schema": [
            {
                "name": dataset_id,
                "logicalType": "object",
                "physicalType": "table",
                "physicalName": f"data/{dataset_id}.csv",
                "properties": properties,
            }
        ],
    }


def _build_classification_schemas() -> dict[str, dict[str, Any]]:
    return {
        "niveles_ica": {
            "$schema": "https://datapackage.org/profiles/2.0/tableschema.json",
            "primaryKey": "code",
            "missingValues": [""],
            "fields": [
                {"name": "code", "type": "string", "description": "Código ordinal de nivel ICA (1 a 6).", "constraints": {"required": True, "unique": True}},
                {"name": "label", "type": "string", "description": "Nombre oficial de la categoría sanitaria ICA.", "constraints": {"required": True}},
                {"name": "parent_code", "type": "string", "description": "Código padre jerárquico (vacío en clasificación plana).", "constraints": {"required": False}},
                {"name": "valid_from", "type": "date", "description": "Inicio de vigencia de la categoría (intervalo semiabierto).", "constraints": {"required": True}},
                {"name": "valid_to", "type": "date", "description": "Fin exclusivo de vigencia (vacío si vigente).", "constraints": {"required": False}},
                {"name": "ica_min", "type": "integer", "description": "Límite inferior de la banda ICA.", "constraints": {"required": True}},
                {"name": "ica_max", "type": "integer", "description": "Límite superior inclusivo de la banda ICA.", "constraints": {"required": True}},
                {"name": "color_hex", "type": "string", "description": "Color principal mate editorial en formato hexadecimal.", "constraints": {"required": True}},
                {"name": "color_soft_hex", "type": "string", "description": "Color de fondo suave editorial en formato hexadecimal.", "constraints": {"required": True}},
                {"name": "color_ink_hex", "type": "string", "description": "Color de texto de alto contraste editorial en formato hexadecimal.", "constraints": {"required": True}},
                {"name": "notes", "type": "string", "description": "Interpretación sanitaria y guía preventiva resumida.", "constraints": {"required": True}},
            ],
        },
        "banderas_calidad": {
            "$schema": "https://datapackage.org/profiles/2.0/tableschema.json",
            "primaryKey": "code",
            "missingValues": [""],
            "fields": [
                {"name": "code", "type": "string", "description": "Código canónico de bandera de calidad o motivo de cuarentena.", "constraints": {"required": True, "unique": True}},
                {"name": "label", "type": "string", "description": "Etiqueta descriptiva en español de la bandera.", "constraints": {"required": True}},
                {"name": "parent_code", "type": "string", "description": "Código padre jerárquico (vacío en taxonomía plana).", "constraints": {"required": False}},
                {"name": "ambito", "type": "string", "description": "Tabla donde aplica el código (mediciones o cuarentena).", "constraints": {"required": True, "enum": ["mediciones", "cuarentena"]}},
                {"name": "incluido_en_metricas", "type": "boolean", "description": "Indica si los registros con este código entran por defecto en agregados de ICA.", "constraints": {"required": True}},
                {"name": "valid_from", "type": "date", "description": "Inicio de vigencia del código.", "constraints": {"required": True}},
                {"name": "valid_to", "type": "date", "description": "Fin exclusivo de vigencia (vacío si vigente).", "constraints": {"required": False}},
                {"name": "notes", "type": "string", "description": "Criterio técnico y operativa de auditoría.", "constraints": {"required": True}},
            ],
        },
        "redes_monitoreo": {
            "$schema": "https://datapackage.org/profiles/2.0/tableschema.json",
            "primaryKey": "code",
            "missingValues": [""],
            "fields": [
                {"name": "code", "type": "string", "description": "Código canónico de la red institucional de monitoreo de calidad del aire.", "constraints": {"required": True, "unique": True}},
                {"name": "label", "type": "string", "description": "Nombre institucional normalizado de la red.", "constraints": {"required": True}},
                {"name": "parent_code", "type": "string", "description": "Código padre jerárquico (vacío).", "constraints": {"required": False}},
                {"name": "frecuencia_medicion", "type": "string", "description": "Cadencia nominal de reporte (horaria o diaria).", "constraints": {"required": True, "enum": ["horaria", "diaria"]}},
                {"name": "institucion", "type": "string", "description": "Entidad pública o académica responsable de la red.", "constraints": {"required": True}},
                {"name": "portal_uri", "type": "string", "description": "URL oficial del portal institucional de origen.", "constraints": {"required": True}},
                {"name": "valid_from", "type": "date", "description": "Inicio de vigencia operativa en el paquete.", "constraints": {"required": True}},
                {"name": "valid_to", "type": "date", "description": "Fin exclusivo de vigencia (vacío si vigente).", "constraints": {"required": False}},
                {"name": "notes", "type": "string", "description": "Cobertura geográfica y notas metodológicas de la red.", "constraints": {"required": True}},
            ],
        },
    }


def _build_crosswalk_schema(description_map: dict[str, str]) -> dict[str, Any]:
    return {
        "$schema": "https://datapackage.org/profiles/2.0/tableschema.json",
        "missingValues": [""],
        "fields": [
            {"name": "source_code", "type": "string", "description": description_map["source_code"], "constraints": {"required": True}},
            {"name": "target_code", "type": "string", "description": description_map["target_code"], "constraints": {"required": False}},
            {"name": "valid_from", "type": "date", "description": "Inicio inclusivo del intervalo de validez [valid_from, valid_to).", "constraints": {"required": True}},
            {"name": "valid_to", "type": "date", "description": "Fin exclusivo del intervalo de validez (vacío para vigencia abierta).", "constraints": {"required": False}},
            {
                "name": "cardinality",
                "type": "string",
                "description": "Cardinalidad XKOS del mapeo (1:1, N:1 o 1:0).",
                "constraints": {"required": True, "enum": ["1:1", "1:N", "N:1", "M:N", "1:0", "0:1"]},
            },
            {"name": "rule_ref", "type": "string", "description": "Ruta en el paquete hacia el concepto Rule que justifica la correspondencia.", "constraints": {"required": True}},
            {"name": "target_label", "type": "string", "description": "Nombre oficial de referencia de la entidad destino.", "constraints": {"required": False}},
            {"name": "notes", "type": "string", "description": "Nota operativa de conciliación.", "constraints": {"required": False}},
        ],
    }


def _build_datapackage(
    name: str,
    title: str,
    description: str,
    resources_spec: list[tuple[str, Path, str]],
) -> dict[str, Any]:
    resources: list[dict[str, Any]] = []
    for res_name, csv_path, schema_filename in resources_spec:
        raw = csv_path.read_bytes()
        resources.append(
            {
                "name": res_name,
                "path": f"data/{csv_path.name}",
                "format": "csv",
                "mediatype": "text/csv",
                "encoding": "utf-8",
                "bytes": len(raw),
                "hash": f"sha256:{_sha256_bytes(raw)}",
                "schema": schema_filename,
            }
        )
    return {
        "$schema": "https://datapackage.org/profiles/2.0/datapackage.json",
        "name": name,
        "title": title,
        "description": description,
        "licenses": [
            {
                "name": BUNDLE_LICENSE,
                "path": "https://creativecommons.org/licenses/by/4.0/",
                "title": "Creative Commons Attribution 4.0 International",
            }
        ],
        "resources": resources,
    }


def _build_access_descriptor(
    concept_id: str,
    resource_id: str,
    distribution_ref: str,
    contract_ref: str,
    byte_size: int,
) -> dict[str, Any]:
    # Layer 2 Access Descriptor (schema_version 0.4; NO leading '/' in refs; positive integer max_bytes_hint)
    return {
        "schema_version": "0.4",
        "concept_id": concept_id,
        "resources": [
            {
                "id": resource_id,
                "access_kind": "tabular-descriptor",
                "distribution_ref": distribution_ref.lstrip("/"),
                "contract_ref": contract_ref.lstrip("/"),
                "connector_id": "duckdb-csv",
                "capabilities": ["csv-read", "sql-query"],
                "max_bytes_hint": max(byte_size * 2, 4096),
            }
        ],
    }


def _build_policy_hint(concept_id: str) -> dict[str, Any]:
    # Layer 3 Governance Hint (schema_version 0.3; authoritative: false; L0 + TLP:CLEAR)
    return {
        "schema_version": "0.3",
        "concept_id": concept_id,
        "authoritative": False,
        "access_tier_hint": "L0",
        "client_guardrails": {
            "allow_external_llm_context": True,
            "has_personal_data": False,
        },
    }


def _run_odkn_cli(args: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    odkn_bin = Path(sys.executable).parent / "odkn"
    cmd = [str(odkn_bin), *args] if odkn_bin.exists() else ["odkn", *args]
    result = subprocess.run(cmd, cwd=str(cwd), capture_output=True, text=True, check=False)
    if result.returncode != 0:
        raise RuntimeError(
            f"odkn command failed ({result.returncode}): {' '.join(cmd)}\n"
            f"STDOUT:\n{result.stdout}\nSTDERR:\n{result.stderr}"
        )
    return result


def build_bundle(
    processed_dir: Path,
    reference_dir: Path,
    output_dir: Path,
    *,
    generated_at: str | None = None,
    run_odkn_tools: bool = True,
) -> dict[str, Any]:
    """Deterministically and atomically build the ODKN v0.4 / OKF v0.3 knowledge bundle."""
    final_output_dir = Path(output_dir).resolve()
    final_output_dir.parent.mkdir(parents=True, exist_ok=True)
    staging_dir = Path(tempfile.mkdtemp(dir=final_output_dir.parent, prefix=".tmp_odkn_"))
    try:
        result = _build_bundle_staged(
            processed_dir=processed_dir,
            reference_dir=reference_dir,
            output_dir=staging_dir,
            generated_at=generated_at,
            run_odkn_tools=run_odkn_tools,
        )
        backup_dir: Path | None = None
        if final_output_dir.exists():
            backup_dir = final_output_dir.parent / f".tmp_odkn_bak_{staging_dir.name}"
            final_output_dir.rename(backup_dir)
        try:
            staging_dir.rename(final_output_dir)
        except Exception:
            if backup_dir is not None and backup_dir.exists() and not final_output_dir.exists():
                backup_dir.rename(final_output_dir)
            raise
        if backup_dir is not None and backup_dir.exists():
            shutil.rmtree(backup_dir, ignore_errors=True)
    except Exception:
        shutil.rmtree(staging_dir, ignore_errors=True)
        raise

    result["output_dir"] = str(final_output_dir)
    return result


def _build_bundle_staged(
    processed_dir: Path,
    reference_dir: Path,
    output_dir: Path,
    *,
    generated_at: str | None = None,
    run_odkn_tools: bool = True,
) -> dict[str, Any]:
    """Internal implementation writing into an isolated staging directory."""
    processed_dir = Path(processed_dir).resolve()
    reference_dir = Path(reference_dir).resolve()
    output_dir = Path(output_dir).resolve()

    report_path = processed_dir / "reconciliation_report.json"
    if not report_path.exists():
        raise FileNotFoundError(f"Missing reconciliation report: {report_path}")
    report = json.loads(report_path.read_text(encoding="utf-8"))

    ts = generated_at or str(report.get("generated_at") or "2026-12-27T00:00:00Z")
    log_date = ts[:10]

    # Load processed CSVs & reference INE-DPA tables
    src_med_csv = processed_dir / "mediciones_calidad_aire.csv"
    src_est_csv = processed_dir / "estaciones_calidad_aire.csv"
    src_cua_csv = processed_dir / "mediciones_cuarentena.csv"
    ref_deptos_csv = reference_dir / "departamentos.csv"
    ref_munis_csv = reference_dir / "municipios.csv"

    for p in (src_med_csv, src_est_csv, src_cua_csv, ref_deptos_csv, ref_munis_csv):
        if not p.exists():
            raise FileNotFoundError(f"Required input missing: {p}")

    _, med_rows = _read_csv_rows(src_med_csv)
    _, est_rows = _read_csv_rows(src_est_csv)
    _, cua_rows = _read_csv_rows(src_cua_csv)
    _, ine_deptos_rows = _read_csv_rows(ref_deptos_csv)
    _, ine_munis_rows = _read_csv_rows(ref_munis_csv)

    ine_muni_by_code = {r["codigo_ine"]: r for r in ine_munis_rows}
    ine_depto_by_code = {r["codigo_ine"]: r for r in ine_deptos_rows}
    red_label_by_code = {r["code"]: r["label"] for r in REDES_MONITOREO_ROWS}

    if not med_rows:
        raise ValueError(f"Required dataset {src_med_csv} contains 0 data rows")
    if not est_rows:
        raise ValueError(f"Required dataset {src_est_csv} contains 0 data rows")

    # Fail-closed validation of station catalog INE-DPA and network codes
    for row in est_rows:
        est_id = row.get("estacion_id", "")
        depto_code = row.get("codigo_ine_depto", "")
        muni_code = row.get("codigo_ine_muni", "")
        fuente_code = row.get("fuente_codigo", "")
        if depto_code not in ine_depto_by_code:
            raise ValueError(
                f"estaciones_calidad_aire.csv contains invalid codigo_ine_depto {depto_code!r} "
                f"(estacion_id={est_id!r}) not found in reference departamentos.csv"
            )
        if muni_code not in ine_muni_by_code:
            raise ValueError(
                f"estaciones_calidad_aire.csv contains invalid codigo_ine_muni {muni_code!r} "
                f"(estacion_id={est_id!r}) not found in reference municipios.csv"
            )
        if fuente_code not in red_label_by_code:
            raise ValueError(
                f"estaciones_calidad_aire.csv contains unknown fuente_codigo {fuente_code!r} "
                f"(estacion_id={est_id!r}); allowed: {sorted(red_label_by_code)}"
            )

    # Dynamic metrics & coverage computed strictly from actual CSVs
    med_dates = sorted(d for r in med_rows if (d := _extract_iso_date(r.get("fecha", ""))))
    if not med_dates:
        raise ValueError(f"Required dataset {src_med_csv} contains no valid ISO dates in 'fecha'")
    med_start, med_end = med_dates[0], med_dates[-1]
    med_bbox = _compute_bbox(med_rows)
    valid_count = sum(1 for r in med_rows if r.get("es_valido") == "true")
    insufficient_count = sum(1 for r in med_rows if r.get("calidad_bandera") == "registros_insuficientes")

    est_starts = sorted(d for r in est_rows if (d := _extract_iso_date(r.get("fecha_inicio", ""))))
    est_ends = sorted(d for r in est_rows if (d := _extract_iso_date(r.get("fecha_fin", ""))))
    if not est_starts or not est_ends:
        raise ValueError(f"Required dataset {src_est_csv} contains no valid ISO dates in 'fecha_inicio'/'fecha_fin'")
    est_start, est_end = est_starts[0], est_ends[-1]
    est_bbox = _compute_bbox(est_rows)
    distinct_cities = sorted({r["ciudad"] for r in est_rows})
    distinct_deptos = sorted({r["codigo_ine_depto"] for r in est_rows})

    cua_dates = sorted(
        d for r in cua_rows if (d := _extract_iso_date(r.get("fecha_hora_registro_crudo", "")))
    )
    cua_start = cua_dates[0] if cua_dates else med_start
    cua_end = cua_dates[-1] if cua_dates else med_end
    cua_bbox = _compute_bbox(cua_rows)

    # Clean output directory cleanly so stale files never linger
    if output_dir.exists():
        shutil.rmtree(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------
    # 1. Plane 0 — Datasets (copy CSVs byte-identically + verify SHA-256)
    # ------------------------------------------------------------------
    ds_dir = output_dir / "datasets"
    ds_data_dir = ds_dir / "data"
    ds_data_dir.mkdir(parents=True, exist_ok=True)

    dataset_csv_map: dict[str, Path] = {}
    for name, src_path in (
        ("mediciones_calidad_aire", src_med_csv),
        ("estaciones_calidad_aire", src_est_csv),
        ("mediciones_cuarentena", src_cua_csv),
    ):
        dst_path = ds_data_dir / f"{name}.csv"
        shutil.copyfile(src_path, dst_path)
        _verify_utf8_no_bom_lf(dst_path)
        if _sha256_file(dst_path) != _sha256_file(src_path) or dst_path.stat().st_size != src_path.stat().st_size:
            raise RuntimeError(f"SHA-256 or byte-size parity failed copying {src_path} -> {dst_path}")
        dataset_csv_map[name] = dst_path

    ds_schemas = {
        "mediciones_calidad_aire": _build_mediciones_schema(),
        "estaciones_calidad_aire": _build_estaciones_schema(),
        "mediciones_cuarentena": _build_cuarentena_schema(),
    }
    ds_meta_info = {
        "mediciones_calidad_aire": (
            "Mediciones de Calidad del Aire en Bolivia (ICA)",
            "Serie histórica y continua reconciliada del Índice de Calidad del Aire (ICA) con preservación de etiquetas crudas y bandera de calidad.",
        ),
        "estaciones_calidad_aire": (
            "Catálogo Canónico de Estaciones de Monitoreo de Calidad del Aire",
            f"Catálogo consolidado y desambiguado de estaciones activas e históricas en {len(distinct_cities)} ciudades y {len(distinct_deptos)} departamentos de Bolivia.",
        ),
        "mediciones_cuarentena": (
            "Mediciones de Calidad del Aire en Cuarentena",
            "Tabla explícita de auditoría con registros excluidos de la serie analítica por valores ICA fuera de (0, 500] o fechas inválidas.",
        ),
    }

    for ds_id, schema_obj in ds_schemas.items():
        _write_json_lf(ds_dir / f"{ds_id}.schema.json", schema_obj)
        title_str, desc_str = ds_meta_info[ds_id]
        odcs_obj = _tableschema_to_odcs(ds_id, title_str, desc_str, schema_obj)
        _write_yaml_lf(ds_dir / f"{ds_id}.odcs.yaml", odcs_obj)

    ds_dp = _build_datapackage(
        name=f"{BUNDLE_ID}-datasets",
        title="Conjuntos de datos de Calidad del Aire en Bolivia (ICA)",
        description="Recursos tabulares reconciliados de mediciones ICA, catálogo de estaciones y cuarentena de calidad.",
        resources_spec=[
            ("mediciones_calidad_aire", dataset_csv_map["mediciones_calidad_aire"], "mediciones_calidad_aire.schema.json"),
            ("estaciones_calidad_aire", dataset_csv_map["estaciones_calidad_aire"], "estaciones_calidad_aire.schema.json"),
            ("mediciones_cuarentena", dataset_csv_map["mediciones_cuarentena"], "mediciones_cuarentena.schema.json"),
        ],
    )
    ds_dp_path = ds_dir / "datapackage.yaml"
    _write_yaml_lf(ds_dp_path, ds_dp)

    # ------------------------------------------------------------------
    # 2. Plane 0 — Classifications CSVs, Schemas & Datapackage
    # ------------------------------------------------------------------
    cls_dir = output_dir / "classifications"
    cls_data_dir = cls_dir / "data"
    cls_data_dir.mkdir(parents=True, exist_ok=True)

    cls_schemas = _build_classification_schemas()
    cls_rows_by_id: dict[str, list[dict[str, str]]] = {
        "niveles_ica": NIVELES_ICA_ROWS,
        "banderas_calidad": BANDERAS_CALIDAD_ROWS,
        "redes_monitoreo": REDES_MONITOREO_ROWS,
    }
    cls_csv_map: dict[str, Path] = {}
    for cls_id, rows in cls_rows_by_id.items():
        schema_obj = cls_schemas[cls_id]
        fieldnames = [f["name"] for f in schema_obj["fields"]]
        csv_path = cls_data_dir / f"{cls_id}.csv"
        _write_csv_lf(csv_path, fieldnames, rows)
        _write_json_lf(cls_dir / f"{cls_id}.schema.json", schema_obj)
        cls_csv_map[cls_id] = csv_path

    cls_dp = _build_datapackage(
        name=f"{BUNDLE_ID}-classifications",
        title="Clasificaciones de Calidad del Aire en Bolivia",
        description="Taxonomías controladas de niveles ICA, banderas de calidad/cuarentena y redes de monitoreo.",
        resources_spec=[
            ("niveles_ica", cls_csv_map["niveles_ica"], "niveles_ica.schema.json"),
            ("banderas_calidad", cls_csv_map["banderas_calidad"], "banderas_calidad.schema.json"),
            ("redes_monitoreo", cls_csv_map["redes_monitoreo"], "redes_monitoreo.schema.json"),
        ],
    )
    cls_dp_path = cls_dir / "datapackage.yaml"
    _write_yaml_lf(cls_dp_path, cls_dp)

    # ------------------------------------------------------------------
    # 3. Plane 0 — Crosswalks CSVs, Schemas & Datapackage (dynamic + verified)
    # ------------------------------------------------------------------
    cw_dir = output_dir / "crosswalks"
    cw_data_dir = cw_dir / "data"
    cw_data_dir.mkdir(parents=True, exist_ok=True)

    # 3a. departamentos_a_ine_dpa.csv (all 9 INE-DPA departments + explicit 1:0 unmapped quarantine row)
    deptos_cw_rows: list[dict[str, str]] = []
    for drow in sorted(ine_deptos_rows, key=lambda r: r["codigo_ine"]):
        code = drow["codigo_ine"].strip()
        name = drow["departamento"].strip()
        deptos_cw_rows.append(
            {
                "source_code": name,
                "target_code": code,
                "valid_from": "2014-01-01",
                "valid_to": "",
                "cardinality": "1:1",
                "rule_ref": "/rules/validacion_ica_y_cuarentena.md",
                "target_label": name,
                "notes": f"Correspondencia exacta hacia ine-dpa:departamentos ({drow['sigla']}).",
            }
        )
    deptos_cw_rows.append(
        {
            "source_code": "SIN_ASIGNACION_TERRITORIAL",
            "target_code": "",
            "valid_from": "2014-01-01",
            "valid_to": "",
            "cardinality": "1:0",
            "rule_ref": "/rules/validacion_ica_y_cuarentena.md",
            "target_label": "",
            "notes": "Categoría explícita de cuarentena territorial sin descarte silencioso para registros sin departamento asignable.",
        }
    )

    # 3b. municipios_a_ine_dpa.csv (dynamically derived from all observed raw lugar_nombre_crudo across mediciones + cuarentena)
    for drow in deptos_cw_rows:
        _validate_crosswalk_cell(drow["source_code"], "departamentos_a_ine_dpa.source_code")

    observed_places: dict[str, tuple[str, str, str]] = {}
    for row in [*med_rows, *cua_rows]:
        raw_place = row["lugar_nombre_crudo"]
        _validate_crosswalk_cell(raw_place, "municipios_a_ine_dpa.source_code")
        muni_code = row["codigo_ine_muni"]
        city_name = row["ciudad"]
        depto_code = row["codigo_ine_depto"]
        if muni_code not in ine_muni_by_code:
            raise ValueError(f"Observed codigo_ine_muni {muni_code!r} not found in reference municipios.csv")
        if depto_code not in ine_depto_by_code:
            raise ValueError(f"Observed codigo_ine_depto {depto_code!r} not found in reference departamentos.csv")
        existing = observed_places.get(raw_place)
        if existing and existing[0] != muni_code:
            raise ValueError(f"Ambiguous municipality mapping for {raw_place!r}: {existing[0]} vs {muni_code}")
        observed_places[raw_place] = (muni_code, city_name, depto_code)

    target_counts: dict[str, int] = {}
    for muni_code, _, _ in observed_places.values():
        target_counts[muni_code] = target_counts.get(muni_code, 0) + 1

    munis_cw_rows: list[dict[str, str]] = []
    for raw_place in sorted(observed_places.keys()):
        muni_code, city_name, _ = observed_places[raw_place]
        official_muni = ine_muni_by_code[muni_code]["municipio"].strip()
        cardinality = "N:1" if target_counts[muni_code] > 1 else "1:1"
        rule_ref = (
            "/rules/desambiguacion_estaciones_lapaz.md"
            if raw_place == "LA PAZ"
            else "/rules/validacion_ica_y_cuarentena.md"
        )
        note = (
            "Tres estaciones en La Paz comparten esta etiqueta cruda; se desambiguan por coordenadas y red hacia el municipio 020101."
            if raw_place == "LA PAZ"
            else (
                f"Múltiples estaciones y etiquetas crudas convergen al municipio INE-DPA {muni_code} ({city_name})."
                if cardinality == "N:1"
                else f"Correspondencia directa de etiqueta de monitoreo hacia el municipio INE-DPA {muni_code} ({city_name})."
            )
        )
        munis_cw_rows.append(
            {
                "source_code": raw_place,
                "target_code": muni_code,
                "valid_from": "2014-01-01",
                "valid_to": "",
                "cardinality": cardinality,
                "rule_ref": rule_ref,
                "target_label": official_muni,
                "notes": note,
            }
        )

    # 3c. fuentes_crudas_a_redes.csv (all observed fuente_cruda + normalized variant of SIARH label)
    observed_fuentes: dict[str, str] = {}
    for row in [*med_rows, *cua_rows]:
        raw_src = row["fuente_cruda"]
        _validate_crosswalk_cell(raw_src, "fuentes_crudas_a_redes.source_code")
        code = row["fuente_codigo"]
        if code not in red_label_by_code:
            raise ValueError(
                f"Unknown fuente_codigo {code!r} for fuente_cruda {raw_src!r}; "
                f"allowed: {sorted(red_label_by_code)}"
            )
        if raw_src in observed_fuentes and observed_fuentes[raw_src] != code:
            raise ValueError(f"Ambiguous source mapping for {raw_src!r}")
        observed_fuentes[raw_src] = code

    # Include corrected SIARH upstream variant (without typo/trailing space) so future upstream fixes resolve cleanly
    siarh_clean_variant = (
        "Sistema de Información Ambiental y de Recursos Hídricos - Ministerio de Medio Ambiente y Agua"
    )
    if siarh_clean_variant not in observed_fuentes:
        observed_fuentes[siarh_clean_variant] = "monica_siarh_mmaya"

    fuente_target_counts: dict[str, int] = {}
    for code in observed_fuentes.values():
        fuente_target_counts[code] = fuente_target_counts.get(code, 0) + 1

    fuentes_cw_rows: list[dict[str, str]] = []
    for raw_src in sorted(observed_fuentes.keys()):
        code = observed_fuentes[raw_src]
        cardinality = "N:1" if fuente_target_counts[code] > 1 else "1:1"
        if "Ambienta y" in raw_src:
            note = "Etiqueta cruda histórica con errata tipográfica ('Ambienta') y espacio final preservada para trazabilidad y reconciliada a monica_siarh_mmaya."
        elif code == "monica_siarh_mmaya":
            note = "Variante ortográfica corregida de la etiqueta institucional SIARH MMAyA."
        elif code == "gamlp_lapaz":
            note = "Etiqueta original del sistema municipal de monitoreo de calidad del aire de La Paz (GAMLP)."
        else:
            note = "Etiqueta original del portal de Red MoniCA Potosí."
        fuentes_cw_rows.append(
            {
                "source_code": raw_src,
                "target_code": code,
                "valid_from": "2014-01-01",
                "valid_to": "",
                "cardinality": cardinality,
                "rule_ref": "/rules/normalizacion_fuentes_y_registros_insuficientes.md",
                "target_label": red_label_by_code[code],
                "notes": note,
            }
        )

    cw_fieldnames = [
        "source_code",
        "target_code",
        "valid_from",
        "valid_to",
        "cardinality",
        "rule_ref",
        "target_label",
        "notes",
    ]
    cw_specs = {
        "departamentos_a_ine_dpa": (
            deptos_cw_rows,
            {
                "source_code": "Nombre de departamento o código de cuarentena territorial en el paquete.",
                "target_code": "Código departamental INE-DPA de 2 dígitos (01 a 09); vacío para cardinalidad 1:0.",
            },
        ),
        "municipios_a_ine_dpa": (
            munis_cw_rows,
            {
                "source_code": "Etiqueta geográfica cruda (lugar_nombre_crudo) observada en las redes de monitoreo.",
                "target_code": "Código municipal INE-DPA de 6 dígitos (DDPPMM) con cero inicial preservado.",
            },
        ),
        "fuentes_crudas_a_redes": (
            fuentes_cw_rows,
            {
                "source_code": "Etiqueta cruda de fuente (fuente_cruda) recibida desde el portal o archivo histórico.",
                "target_code": "Código canónico de red institucional conforme a classifications/redes_monitoreo.",
            },
        ),
    }

    cw_csv_map: dict[str, Path] = {}
    for cw_id, (rows, desc_map) in cw_specs.items():
        csv_path = cw_data_dir / f"{cw_id}.csv"
        _write_csv_lf(csv_path, cw_fieldnames, rows)
        _write_json_lf(cw_dir / f"{cw_id}.schema.json", _build_crosswalk_schema(desc_map))
        cw_csv_map[cw_id] = csv_path

    cw_dp = _build_datapackage(
        name=f"{BUNDLE_ID}-crosswalks",
        title="Tablas de correspondencia XKOS de Calidad del Aire en Bolivia",
        description="Correspondencias reproducibles hacia datos-bo/ine-dpa (departamentos y municipios) y redes institucionales.",
        resources_spec=[
            ("departamentos_a_ine_dpa", cw_csv_map["departamentos_a_ine_dpa"], "departamentos_a_ine_dpa.schema.json"),
            ("municipios_a_ine_dpa", cw_csv_map["municipios_a_ine_dpa"], "municipios_a_ine_dpa.schema.json"),
            ("fuentes_crudas_a_redes", cw_csv_map["fuentes_crudas_a_redes"], "fuentes_crudas_a_redes.schema.json"),
        ],
    )
    cw_dp_path = cw_dir / "datapackage.yaml"
    _write_yaml_lf(cw_dp_path, cw_dp)

    # ------------------------------------------------------------------
    # 4. Plane 1 — Root index.md & log.md
    # ------------------------------------------------------------------
    root_frontmatter: dict[str, Any] = {
        "okf_version": OKF_VERSION,
        "title": "Calidad del Aire en Bolivia — Índice de Calidad del Aire (ICA)",
        "description": (
            f"Paquete de conocimiento abierto ODKN v0.4 / OKF v0.3 con mediciones históricas y continuas "
            f"del Índice de Calidad del Aire (ICA) de GAMLP La Paz, Red MoniCA / SIARH (MMAyA) y Red MoniCA Potosí "
            f"en {len(distinct_cities)} ciudades de los {len(distinct_deptos)} departamentos de Bolivia ({med_start[:4]}–{med_end[:4]})."
        ),
        "license": BUNDLE_LICENSE,
        "status": "draft",
        "generated": {
            "by": GENERATOR_ACTOR,
            "at": ts,
        },
        "x-odkn": {
            "did": BUNDLE_DID,
            "base_uri": BUNDLE_BASE_URI,
            "tlp_ceiling": "TLP:CLEAR",
            "trust_policy": "gradual",
            "type_map": {
                "Classification": "data",
                "Crosswalk": "data",
            },
            "prefixes": ROOT_PREFIXES,
        },
    }

    root_body = f"""# Calidad del Aire en Bolivia — Índice de Calidad del Aire (ICA)

Este paquete consolida series históricas y continuas del **Índice de Calidad del Aire (ICA)** en Bolivia provenientes exclusivamente de tres redes públicas de monitoreo de calidad del aire:

- **GAMLP La Paz** (`gamlp_lapaz`): monitoreo horario en dos estaciones municipales del municipio de La Paz.
- **Red MoniCA / SIARH — MMAyA** (`monica_siarh_mmaya`): monitoreo diario en doce ciudades capitales e intermedias de los nueve departamentos.
- **Red MoniCA Potosí** (`monica_potosi`): monitoreo diario histórico en dos estaciones de la ciudad de Potosí (`ica50`).

## Cobertura y conciliación sin descartes silenciosos

- **Cobertura temporal**: `{med_start}` a `{med_end}`.
- **Cobertura territorial**: `{len(est_rows)}` estaciones canónicas en `{len(distinct_cities)}` ciudades y los `{len(distinct_deptos)}` departamentos de Bolivia enlazados a `datos-bo/ine-dpa`.
- **Contabilidad íntegra**: `{len(med_rows) + len(cua_rows):,}` registros brutos reconciliados en `{valid_count:,}` mediciones válidas, `{insufficient_count:,}` filas preservadas con bandera `registros_insuficientes` y `{len(cua_rows):,}` registros aislados en cuarentena explícita (`0` descartes silenciosos).

## Navegación del paquete

- [Conjuntos de datos](datasets/index.md) — Series reconciliadas, catálogo de estaciones y tabla de cuarentena con contratos Frictionless y ODCS.
- [Clasificaciones](classifications/index.md) — Escala de niveles ICA, banderas de calidad y catálogo de redes de monitoreo.
- [Tablas de correspondencia](crosswalks/index.md) — Correspondencias XKOS hacia `ine-dpa:departamentos`, `ine-dpa:municipios` y redes normalizadas.
- [Variables](variables/index.md) — Índice de variables vinculadas por contrato (*Contract-First*).
- [Reglas analíticas](rules/index.md) — Validación de rangos ICA, cuarentena, desambiguación de La Paz y normalización de fuentes.
- [Cómputos sancionados](computations/index.md) — Consultas reproducibles en DuckDB sobre las distribuciones locales.
- [Bitácora de cambios](log.md) — Registro cronológico de actualizaciones del paquete.
"""
    _write_text_lf(output_dir / "index.md", _render_md_with_frontmatter(root_frontmatter, root_body))

    log_body = f"""# Bitácora del paquete `calidad-aire-bo`

## {log_date}

- Construcción inicial del paquete abierto ODKN v0.4 / OKF v0.3 (`did:web:datos.bo:calidad-aire-bo`) en estado `draft` y clasificación `TLP:CLEAR`.
- Incorporación de distribuciones reconciliadas UTF-8 sin BOM y saltos LF desde `data/processed/`: `{len(med_rows):,}` mediciones (`{valid_count:,}` válidas + `{insufficient_count:,}` con bandera `registros_insuficientes`), `{len(est_rows)}` estaciones canónicas y `{len(cua_rows)}` registros en cuarentena explícita (`{med_start}` a `{med_end}`).
- Publicación de contratos Plane 0 (`datapackage/2.0`, `tableschema/2.0`, `odcs/3.0.2`), clasificaciones (`niveles_ica`, `banderas_calidad`, `redes_monitoreo`), correspondencias XKOS hacia `datos-bo/ine-dpa` y redes crudas, 8 variables *Contract-First*, 3 reglas de calidad y 2 cómputos reproducibles en DuckDB.
- Generación de descriptores de acceso Plane 2 (`.odkn/access/` v0.4), sugerencias de gobernanza (`.odkn/policy/` v0.3) y perfiles locales de deriva (`.odkn/drift/`).
"""
    _write_text_lf(output_dir / "log.md", log_body)

    # ------------------------------------------------------------------
    # 5. Plane 1 — Datasets concepts + index.md (NO frontmatter on subdir index.md)
    # ------------------------------------------------------------------
    ds_index_body = """# Conjuntos de datos

Los conjuntos de datos del paquete separan la serie operativa reconciliada, el catálogo maestro de estaciones y la tabla explícita de cuarentena, manteniendo contratos técnicos en `datapackage.yaml`, `*.schema.json` y `*.odcs.yaml`.

- [Mediciones de Calidad del Aire en Bolivia (ICA)](mediciones_calidad_aire.md)
- [Catálogo Canónico de Estaciones de Monitoreo de Calidad del Aire](estaciones_calidad_aire.md)
- [Mediciones de Calidad del Aire en Cuarentena](mediciones_cuarentena.md)
"""
    _write_text_lf(ds_dir / "index.md", ds_index_body)

    def _dataset_frontmatter(
        ds_id: str,
        title: str,
        description: str,
        tags: list[str],
        sources: list[dict[str, str]],
        temporal_start: str,
        temporal_end: str,
        bbox: list[float],
        lineage: list[dict[str, Any]],
        relations: list[dict[str, Any]],
    ) -> dict[str, Any]:
        csv_p = ds_data_dir / f"{ds_id}.csv"
        schema_p = ds_dir / f"{ds_id}.schema.json"
        odcs_p = ds_dir / f"{ds_id}.odcs.yaml"
        return {
            "type": "Dataset",
            "title": title,
            "description": description,
            "tags": [*tags, "TLP:CLEAR"],
            "status": "draft",
            "generated": {"by": GENERATOR_ACTOR, "at": ts},
            "sources": sources,
            "x-odkn": {
                "labels": {
                    "es": {"pref": title},
                },
                "coverage": {
                    "temporal": {
                        "start": temporal_start,
                        "end": temporal_end,
                        "accrual_periodicity": "P1D",
                    },
                    "spatial_bbox": bbox,
                },
                "metadata": [
                    {
                        "path": "/datasets/datapackage.yaml",
                        "standard": "datapackage/2.0",
                        "sha256": _sha256_file(ds_dp_path),
                    }
                ],
                "contracts": [
                    {
                        "path": f"/datasets/{ds_id}.schema.json",
                        "standard": "tableschema/2.0",
                        "sha256": _sha256_file(schema_p),
                    },
                    {
                        "path": f"/datasets/{ds_id}.odcs.yaml",
                        "standard": "odcs/3.0.2",
                        "sha256": _sha256_file(odcs_p),
                    },
                ],
                "distributions": [
                    {
                        "path": f"/datasets/data/{ds_id}.csv",
                        "media_type": "text/csv",
                        "format": "csv",
                        "byte_size": csv_p.stat().st_size,
                        "sha256": _sha256_file(csv_p),
                    }
                ],
                "lineage": lineage,
                "relations": relations,
            },
        }

    # 5a. mediciones_calidad_aire.md
    med_fm = _dataset_frontmatter(
        ds_id="mediciones_calidad_aire",
        title="Mediciones de Calidad del Aire en Bolivia (ICA)",
        description=f"Serie histórica y continua reconciliada del Índice de Calidad del Aire (ICA) en {len(distinct_cities)} ciudades de los {len(distinct_deptos)} departamentos de Bolivia.",
        tags=["dataset", "calidad-aire", "ica", "bolivia"],
        sources=[
            {
                "id": "siarh_monica",
                "title": "Red MoniCA / SIARH — Ministerio de Medio Ambiente y Agua (MMAyA)",
                "resource": "https://monica.siarh.gob.bo/",
            },
            {
                "id": "gamlp_aire",
                "title": "Gobierno Autónomo Municipal de La Paz (GAMLP) — Calidad del Aire",
                "resource": "https://lapaz.bo/",
            },
            {
                "id": "monica_potosi",
                "title": "Red MoniCA Potosí — Simulación y reportes históricos ICA",
                "resource": "http://redmonica.potosi.bo/",
            },
        ],
        temporal_start=med_start,
        temporal_end=med_end,
        bbox=med_bbox,
        lineage=[
            {"ref": "https://monica.siarh.gob.bo/", "relation": "prov:wasDerivedFrom"},
            {"ref": "https://lapaz.bo/", "relation": "prov:wasDerivedFrom"},
            {"ref": "http://redmonica.potosi.bo/", "relation": "prov:wasDerivedFrom"},
            {"path": "/crosswalks/departamentos_a_ine_dpa.md", "relation": "prov:used"},
            {"path": "/crosswalks/municipios_a_ine_dpa.md", "relation": "prov:used"},
            {"path": "/crosswalks/fuentes_crudas_a_redes.md", "relation": "prov:used"},
            {"path": "/rules/validacion_ica_y_cuarentena.md", "relation": "prov:used"},
            {"path": "/rules/desambiguacion_estaciones_lapaz.md", "relation": "prov:used"},
            {"path": "/rules/normalizacion_fuentes_y_registros_insuficientes.md", "relation": "prov:used"},
        ],
        relations=[
            {"predicate": "dct:spatial", "ref": "wd:Q750"},
            {"predicate": "dcat:theme", "ref": "wd:Q131123"},
            {"predicate": "dct:conformsTo", "ref": "ine-dpa:departamentos"},
            {"predicate": "dct:conformsTo", "ref": "ine-dpa:municipios"},
        ],
    )
    med_body = f"""# Mediciones de Calidad del Aire en Bolivia (ICA)

Consolida las mediciones del Índice de Calidad del Aire (ICA) reportadas por la Red MoniCA / SIARH del MMAyA[^siarh_monica], el sistema municipal del GAMLP en La Paz[^gamlp_aire] y la Red MoniCA Potosí[^monica_potosi]. El contrato de columnas, tipos y restricciones reside exclusivamente en `datapackage.yaml`, `mediciones_calidad_aire.schema.json` y `mediciones_calidad_aire.odcs.yaml`.

## Alcance y criterios analíticos

- **Volumen reconciliado**: `{len(med_rows):,}` filas no cuarentenadas (`{valid_count:,}` con `es_valido = true` y `{insufficient_count:,}` preservadas con `calidad_bandera = registros_insuficientes`).
- **Cadencias diferenciadas**: las dos estaciones del GAMLP reportan cadencia horaria (`tiene_hora = true`), mientras que las estaciones de Red MoniCA / SIARH y Red MoniCA Potosí reportan resúmenes diarios (`tiene_hora = false`, `hora` vacío).
- **Filtrado analítico por defecto**: todo indicador agregado (promedios, máximos, estacionalidad) debe filtrar `es_valido = true` según [la regla de normalización y registros insuficientes](../rules/normalizacion_fuentes_y_registros_insuficientes.md).
- **Trazabilidad íntegra**: las etiquetas crudas `lugar_nombre_crudo` y `fuente_cruda` se preservan sin pérdida junto a las claves normalizadas enlazadas a [los crosswalks territoriales](../crosswalks/municipios_a_ine_dpa.md) y [de redes](../crosswalks/fuentes_crudas_a_redes.md).
- **Registros fuera de rango**: los valores `valor_ica <= 0` o `> 500` se derivan explícitamente a [Mediciones en Cuarentena](mediciones_cuarentena.md) conforme a [la regla de validación y cuarentena](../rules/validacion_ica_y_cuarentena.md).

## Relación con otros conceptos

- Catálogo maestro de estaciones: [Catálogo Canónico de Estaciones](estaciones_calidad_aire.md).
- Clasificaciones normativas: [Niveles ICA](../classifications/niveles_ica.md), [Banderas de Calidad](../classifications/banderas_calidad.md) y [Redes de Monitoreo](../classifications/redes_monitoreo.md).
- Cómputos reproducibles: [Resumen Nacional y Departamental](../computations/resumen_nacional_departamental.md) y [Series por Estación y Estacionalidad](../computations/series_estaciones_y_estacionalidad.md).
"""
    _write_text_lf(ds_dir / "mediciones_calidad_aire.md", _render_md_with_frontmatter(med_fm, med_body))

    # 5b. estaciones_calidad_aire.md
    est_fm = _dataset_frontmatter(
        ds_id="estaciones_calidad_aire",
        title="Catálogo Canónico de Estaciones de Monitoreo de Calidad del Aire",
        description=f"Catálogo desambiguado de las {len(est_rows)} estaciones de monitoreo de calidad del aire en {len(distinct_cities)} ciudades y {len(distinct_deptos)} departamentos de Bolivia.",
        tags=["dataset", "estaciones", "calidad-aire", "bolivia"],
        sources=[
            {
                "id": "siarh_monica",
                "title": "Red MoniCA / SIARH — Ministerio de Medio Ambiente y Agua (MMAyA)",
                "resource": "https://monica.siarh.gob.bo/",
            },
            {
                "id": "gamlp_aire",
                "title": "Gobierno Autónomo Municipal de La Paz (GAMLP) — Calidad del Aire",
                "resource": "https://lapaz.bo/",
            },
            {
                "id": "monica_potosi",
                "title": "Red MoniCA Potosí — Estaciones urbanas de calidad del aire",
                "resource": "http://redmonica.potosi.bo/",
            },
        ],
        temporal_start=est_start,
        temporal_end=est_end,
        bbox=est_bbox,
        lineage=[
            {"path": "/datasets/mediciones_calidad_aire.md", "relation": "prov:wasDerivedFrom"},
            {"path": "/datasets/mediciones_cuarentena.md", "relation": "prov:used"},
            {"path": "/rules/desambiguacion_estaciones_lapaz.md", "relation": "prov:used"},
            {"path": "/crosswalks/municipios_a_ine_dpa.md", "relation": "prov:used"},
        ],
        relations=[
            {"predicate": "dct:spatial", "ref": "wd:Q750"},
            {"predicate": "dct:conformsTo", "ref": "ine-dpa:departamentos"},
            {"predicate": "dct:conformsTo", "ref": "ine-dpa:municipios"},
        ],
    )
    est_body = f"""# Catálogo Canónico de Estaciones de Monitoreo de Calidad del Aire

Reúne las `{len(est_rows)}` estaciones canónicas identificadas en las tres redes de monitoreo de calidad del aire[^siarh_monica][^gamlp_aire][^monica_potosi], cubriendo `{len(distinct_cities)}` ciudades y los `{len(distinct_deptos)}` departamentos de Bolivia. El detalle de tipos y restricciones de columnas se mantiene de forma única en `estaciones_calidad_aire.schema.json` y `estaciones_calidad_aire.odcs.yaml`.

## Notas metodológicas

- **Desambiguación de La Paz**: las tres estaciones que comparten la etiqueta cruda `LA PAZ` se separan por coordenadas geográficas y red operadora según [la regla de desambiguación de estaciones de La Paz](../rules/desambiguacion_estaciones_lapaz.md).
- **Indicadores agregados por estación**: los campos `ica_promedio_valido` e `ica_maximo_valido` se calculan exclusivamente sobre mediciones con `es_valido = true`, reportando además el conteo transparente de `registros_insuficientes` y `registros_cuarentena`.
- **Interoperabilidad territorial**: cada estación incorpora `codigo_ine_depto` y `codigo_ine_muni` alineados a `datos-bo/ine-dpa` mediante [la correspondencia municipal](../crosswalks/municipios_a_ine_dpa.md).
"""
    _write_text_lf(ds_dir / "estaciones_calidad_aire.md", _render_md_with_frontmatter(est_fm, est_body))

    # 5c. mediciones_cuarentena.md
    cua_fm = _dataset_frontmatter(
        ds_id="mediciones_cuarentena",
        title="Mediciones de Calidad del Aire en Cuarentena",
        description="Registro auditable de mediciones excluidas de la serie analítica por valores ICA fuera de rango o fechas inválidas.",
        tags=["dataset", "cuarentena", "calidad-datos", "calidad-aire"],
        sources=[
            {
                "id": "monica_potosi",
                "title": "Red MoniCA Potosí — Registros históricos originales con valores atípicos",
                "resource": "http://redmonica.potosi.bo/",
            },
            {
                "id": "regla_cuarentena",
                "title": "Regla de validación de rango ICA y cuarentena sin descartes silenciosos",
                "resource": "/rules/validacion_ica_y_cuarentena.md",
            },
        ],
        temporal_start=cua_start,
        temporal_end=cua_end,
        bbox=cua_bbox,
        lineage=[
            {"ref": "http://redmonica.potosi.bo/", "relation": "prov:wasDerivedFrom"},
            {"path": "/rules/validacion_ica_y_cuarentena.md", "relation": "prov:used"},
        ],
        relations=[
            {"predicate": "dct:spatial", "ref": "wd:Q750"},
            {"predicate": "dct:conformsTo", "path": "/classifications/banderas_calidad.md"},
        ],
    )
    cua_fuentes = sorted({r.get("fuente", "").strip() for r in cua_rows if r.get("fuente", "").strip()})
    if cua_rows and cua_fuentes:
        cua_summary_line = (
            f"- **Total de registros en cuarentena**: `{len(cua_rows)}` filas observadas en "
            f"{', '.join(cua_fuentes)} (`valor_ica <= 0`, `valor_ica > 500` o fecha inválida)."
        )
    else:
        cua_summary_line = (
            f"- **Total de registros en cuarentena**: `{len(cua_rows)}` filas "
            "(`valor_ica <= 0`, `valor_ica > 500` o fecha inválida)."
        )
    cua_body = f"""# Mediciones de Calidad del Aire en Cuarentena

Garantiza el principio de **cero descartes silenciosos**: todo registro proveniente de las fuentes primarias[^monica_potosi] que incumple las restricciones de validez definidas en [la regla de validación y cuarentena](../rules/validacion_ica_y_cuarentena.md)[^regla_cuarentena] se almacena íntegro en esta tabla con su motivo tipificado (`motivo_cuarentena`) y referencia normativa (`regla_ref`).

## Resumen del lote actual

{cua_summary_line}
- **Trazabilidad**: conserva `fecha_hora_registro_crudo`, `valor_ica_crudo`, `lugar_nombre_crudo` y `fuente_cruda` sin alteración para auditoría posterior.
- **Esquema**: definido exclusivamente en `mediciones_cuarentena.schema.json` y `mediciones_cuarentena.odcs.yaml`.
"""
    _write_text_lf(ds_dir / "mediciones_cuarentena.md", _render_md_with_frontmatter(cua_fm, cua_body))

    # ------------------------------------------------------------------
    # 6. Plane 1 — Classifications concepts + index.md (NO frontmatter on index.md)
    # ------------------------------------------------------------------
    cls_index_body = """# Clasificaciones

Taxonomías controladas del paquete almacenadas como tablas CSV UTF-8 con esquemas Frictionless en `classifications/data/`:

- [Niveles del Índice de Calidad del Aire (ICA)](niveles_ica.md)
- [Banderas de Calidad y Motivos de Cuarentena](banderas_calidad.md)
- [Redes Institucionales de Monitoreo de Calidad del Aire](redes_monitoreo.md)
"""
    _write_text_lf(cls_dir / "index.md", cls_index_body)

    def _classification_frontmatter(
        cls_id: str,
        title: str,
        description: str,
        tags: list[str],
        sources: list[dict[str, str]],
        relations: list[dict[str, Any]],
    ) -> dict[str, Any]:
        csv_p = cls_data_dir / f"{cls_id}.csv"
        schema_p = cls_dir / f"{cls_id}.schema.json"
        return {
            "type": "Classification",
            "title": title,
            "description": description,
            "tags": [*tags, "TLP:CLEAR"],
            "status": "draft",
            "generated": {"by": GENERATOR_ACTOR, "at": ts},
            "sources": sources,
            "x-odkn": {
                "labels": {"es": {"pref": title}},
                "metadata": [
                    {
                        "path": "/classifications/datapackage.yaml",
                        "standard": "datapackage/2.0",
                        "sha256": _sha256_file(cls_dp_path),
                    }
                ],
                "contracts": [
                    {
                        "path": f"/classifications/{cls_id}.schema.json",
                        "standard": "tableschema/2.0",
                        "sha256": _sha256_file(schema_p),
                    }
                ],
                "distributions": [
                    {
                        "path": f"/classifications/data/{cls_id}.csv",
                        "media_type": "text/csv",
                        "format": "csv",
                        "byte_size": csv_p.stat().st_size,
                        "sha256": _sha256_file(csv_p),
                    }
                ],
                "relations": relations,
            },
        }

    # 6a. niveles_ica.md
    niveles_fm = _classification_frontmatter(
        cls_id="niveles_ica",
        title="Niveles del Índice de Calidad del Aire (ICA)",
        description="Escala sanitaria ordinal de seis niveles del Índice de Calidad del Aire (0 a 500) con paleta editorial mate.",
        tags=["classification", "ica", "salud-ambiental"],
        sources=[
            {
                "id": "siarh_escala",
                "title": "Red MoniCA / SIARH MMAyA — Categorías del Índice de Calidad del Aire",
                "resource": "https://monica.siarh.gob.bo/",
            }
        ],
        relations=[{"predicate": "dcat:theme", "ref": "wd:Q131123"}],
    )
    niveles_body = """# Niveles del Índice de Calidad del Aire (ICA)

Define las seis categorías ordinales (`1` a `6`) aplicadas en Bolivia para interpretar el valor numérico del Índice de Calidad del Aire (ICA) en el dominio `(0, 500]`[^siarh_escala]: **Buena** (`0–50`), **Moderada** (`51–100`), **Dañina a grupos sensibles** (`101–150`), **Dañina a la salud** (`151–200`), **Muy dañina** (`201–300`) y **Peligrosa** (`301–500`).

La tabla de códigos, límites numéricos y tokens cromáticos editoriales mate se distribuye en `data/niveles_ica.csv` con contrato en `niveles_ica.schema.json`. Es referenciada por la variable [`nivel_ica_codigo`](../variables/nivel_ica_codigo.md) y por [la regla de validación ICA](../rules/validacion_ica_y_cuarentena.md).
"""
    _write_text_lf(cls_dir / "niveles_ica.md", _render_md_with_frontmatter(niveles_fm, niveles_body))

    # 6b. banderas_calidad.md
    banderas_fm = _classification_frontmatter(
        cls_id="banderas_calidad",
        title="Banderas de Calidad y Motivos de Cuarentena",
        description="Vocabulario controlado de estados de calidad en mediciones reconciliadas y motivos tipificados de cuarentena.",
        tags=["classification", "calidad-datos", "cuarentena"],
        sources=[
            {
                "id": "regla_validacion",
                "title": "Regla de validación ICA y cuarentena del paquete calidad-aire-bo",
                "resource": "/rules/validacion_ica_y_cuarentena.md",
            },
            {
                "id": "regla_insuficientes",
                "title": "Regla de normalización de fuentes y registros insuficientes",
                "resource": "/rules/normalizacion_fuentes_y_registros_insuficientes.md",
            },
        ],
        relations=[
            {"predicate": "skos:related", "path": "/rules/validacion_ica_y_cuarentena.md"},
            {"predicate": "skos:related", "path": "/rules/normalizacion_fuentes_y_registros_insuficientes.md"},
        ],
    )
    banderas_body = """# Banderas de Calidad y Motivos de Cuarentena

Taxonomía única que unifica los códigos de calidad de la tabla de mediciones (`valido`, `registros_insuficientes`)[^regla_insuficientes] y los cuatro motivos normativos de cuarentena (`valor_ica_no_positivo`, `valor_ica_mayor_500`, `valor_ica_no_numerico`, `fecha_invalida_o_nula`)[^regla_validacion].

Los códigos y el indicador `incluido_en_metricas` se distribuyen en `data/banderas_calidad.csv` con esquema `banderas_calidad.schema.json`. Vinculada a la variable [`calidad_bandera`](../variables/calidad_bandera.md).
"""
    _write_text_lf(cls_dir / "banderas_calidad.md", _render_md_with_frontmatter(banderas_fm, banderas_body))

    # 6c. redes_monitoreo.md
    redes_fm = _classification_frontmatter(
        cls_id="redes_monitoreo",
        title="Redes Institucionales de Monitoreo de Calidad del Aire",
        description="Catálogo controlado de las tres redes bolivianas de monitoreo de calidad del aire incluidas en el paquete.",
        tags=["classification", "redes", "calidad-aire", "bolivia"],
        sources=[
            {
                "id": "gamlp_portal",
                "title": "Gobierno Autónomo Municipal de La Paz (GAMLP)",
                "resource": "https://lapaz.bo/",
            },
            {
                "id": "siarh_portal",
                "title": "Red MoniCA / SIARH — Ministerio de Medio Ambiente y Agua (MMAyA)",
                "resource": "https://monica.siarh.gob.bo/",
            },
            {
                "id": "potosi_portal",
                "title": "Red MoniCA Potosí",
                "resource": "http://redmonica.potosi.bo/",
            },
        ],
        relations=[{"predicate": "dct:spatial", "ref": "wd:Q750"}],
    )
    redes_body = """# Redes Institucionales de Monitoreo de Calidad del Aire

Identifica las tres redes públicas de calidad del aire consolidadas en este paquete: **GAMLP La Paz** (`gamlp_lapaz`)[^gamlp_portal], **Red MoniCA / SIARH — MMAyA** (`monica_siarh_mmaya`)[^siarh_portal] y **Red MoniCA Potosí** (`monica_potosi`)[^potosi_portal].

El detalle tabular de frecuencias, entidades operadoras y URLs oficiales reside en `data/redes_monitoreo.csv` bajo el contrato `redes_monitoreo.schema.json`. Se vincula a la variable [`fuente_codigo`](../variables/fuente_codigo.md) y a la correspondencia [Fuentes Crudas a Redes](../crosswalks/fuentes_crudas_a_redes.md).
"""
    _write_text_lf(cls_dir / "redes_monitoreo.md", _render_md_with_frontmatter(redes_fm, redes_body))

    # ------------------------------------------------------------------
    # 7. Plane 1 — Crosswalks concepts + index.md (NO frontmatter on index.md)
    # ------------------------------------------------------------------
    cw_index_body = """# Tablas de correspondencia (Crosswalks XKOS)

Correspondencias explícitas y auditables entre etiquetas crudas de monitoreo, clasificaciones internas del paquete y la División Político-Administrativa oficial (`datos-bo/ine-dpa`).

- [Departamentos a INE-DPA](departamentos_a_ine_dpa.md)
- [Municipios y Etiquetas de Estación a INE-DPA](municipios_a_ine_dpa.md)
- [Fuentes Crudas a Redes de Monitoreo](fuentes_crudas_a_redes.md)
"""
    _write_text_lf(cw_dir / "index.md", cw_index_body)

    def _crosswalk_frontmatter(
        cw_id: str,
        title: str,
        description: str,
        tags: list[str],
        sources: list[dict[str, str]],
        lineage: list[dict[str, Any]],
        relations: list[dict[str, Any]],
    ) -> dict[str, Any]:
        csv_p = cw_data_dir / f"{cw_id}.csv"
        schema_p = cw_dir / f"{cw_id}.schema.json"
        return {
            "type": "Crosswalk",
            "title": title,
            "description": description,
            "tags": [*tags, "TLP:CLEAR"],
            "status": "draft",
            "generated": {"by": GENERATOR_ACTOR, "at": ts},
            "sources": sources,
            "x-odkn": {
                "labels": {"es": {"pref": title}},
                "metadata": [
                    {
                        "path": "/crosswalks/datapackage.yaml",
                        "standard": "datapackage/2.0",
                        "sha256": _sha256_file(cw_dp_path),
                    }
                ],
                "contracts": [
                    {
                        "path": f"/crosswalks/{cw_id}.schema.json",
                        "standard": "tableschema/2.0",
                        "sha256": _sha256_file(schema_p),
                    }
                ],
                "distributions": [
                    {
                        "path": f"/crosswalks/data/{cw_id}.csv",
                        "media_type": "text/csv",
                        "format": "csv",
                        "byte_size": csv_p.stat().st_size,
                        "sha256": _sha256_file(csv_p),
                    }
                ],
                "lineage": lineage,
                "relations": relations,
            },
        }

    # 7a. departamentos_a_ine_dpa.md
    cw_deptos_fm = _crosswalk_frontmatter(
        cw_id="departamentos_a_ine_dpa",
        title="Correspondencia de Departamentos a INE-DPA",
        description="Tabla XKOS que enlaza los nueve departamentos del paquete con los códigos oficiales de 2 dígitos de datos-bo/ine-dpa e incluye cubeta 1:0 de cuarentena territorial.",
        tags=["crosswalk", "xkos", "ine-dpa", "departamentos"],
        sources=[
            {
                "id": "ine_dpa_deptos",
                "title": "datos-bo/ine-dpa — Clasificación oficial de departamentos de Bolivia",
                "resource": "https://datos.bo/bundles/ine-dpa/departamentos",
            }
        ],
        lineage=[
            {"path": "/datasets/mediciones_calidad_aire.md", "relation": "prov:used"},
            {"ref": "ine-dpa:departamentos", "relation": "prov:used"},
        ],
        relations=[
            {"predicate": "dct:conformsTo", "ref": "ine-dpa:departamentos"},
            {"predicate": "skos:exactMatch", "ref": "ine-dpa:departamentos"},
        ],
    )
    cw_deptos_body = """# Correspondencia de Departamentos a INE-DPA

Mapea de forma exacta (`1:1`) los nueve departamentos de Bolivia hacia sus códigos oficiales de dos dígitos (`01` a `09`) publicados en `datos-bo/ine-dpa`[^ine_dpa_deptos], preservando los ceros iniciales como texto (`VARCHAR`).

Además declara una fila explícita `1:0` (`SIN_ASIGNACION_TERRITORIAL`) con destino vacío y referencia a [la regla de validación y cuarentena](../rules/validacion_ica_y_cuarentena.md), de modo que cualquier consulta mediante `LEFT JOIN` preserve posibles registros sin asignación territorial sin descartes silenciosos.
"""
    _write_text_lf(cw_dir / "departamentos_a_ine_dpa.md", _render_md_with_frontmatter(cw_deptos_fm, cw_deptos_body))

    # 7b. municipios_a_ine_dpa.md
    cw_munis_fm = _crosswalk_frontmatter(
        cw_id="municipios_a_ine_dpa",
        title="Correspondencia de Etiquetas de Estación y Municipios a INE-DPA",
        description="Tabla XKOS que mapea todas las etiquetas crudas lugar_nombre_crudo observadas hacia los códigos municipales DDPPMM de 6 dígitos de datos-bo/ine-dpa.",
        tags=["crosswalk", "xkos", "ine-dpa", "municipios"],
        sources=[
            {
                "id": "ine_dpa_munis",
                "title": "datos-bo/ine-dpa — Clasificación oficial de municipios de Bolivia (343 municipios)",
                "resource": "https://datos.bo/bundles/ine-dpa/municipios",
            }
        ],
        lineage=[
            {"path": "/datasets/mediciones_calidad_aire.md", "relation": "prov:used"},
            {"path": "/datasets/mediciones_cuarentena.md", "relation": "prov:used"},
            {"ref": "ine-dpa:municipios", "relation": "prov:used"},
        ],
        relations=[
            {"predicate": "dct:conformsTo", "ref": "ine-dpa:municipios"},
            {"predicate": "skos:exactMatch", "ref": "ine-dpa:municipios"},
        ],
    )
    cw_munis_body = f"""# Correspondencia de Etiquetas de Estación y Municipios a INE-DPA

Enlaza las `{len(munis_cw_rows)}` etiquetas crudas `lugar_nombre_crudo` observadas en las redes de monitoreo hacia los `{len(distinct_cities)}` códigos municipales oficiales `DDPPMM` de `datos-bo/ine-dpa`[^ine_dpa_munis].

- **Cardinalidad `N:1` en Potosí**: las tres etiquetas crudas (`POTOSI`, `POTOSI - NORMAL EDUARDO AVAROA` y `POTOSI - UNIVERSIDAD AUTONOMA TOMAS FRIAS`) convergen al código municipal `050101` (Potosí).
- **Desambiguación de La Paz**: la etiqueta `LA PAZ` corresponde al municipio `020101` (Nuestra Señora de La Paz), mientras que la separación en tres estaciones físicas se rige por [la regla de desambiguación de estaciones de La Paz](../rules/desambiguacion_estaciones_lapaz.md).
- **Otros municipios**: cada etiqueta restante mantiene correspondencia `1:1` con su código `DDPPMM` oficial (`010101`, `020105`, `030101`, `030901`, `031001`, `040101`, `060101`, `070101`, `080101`, `090101`).
"""
    _write_text_lf(cw_dir / "municipios_a_ine_dpa.md", _render_md_with_frontmatter(cw_munis_fm, cw_munis_body))

    # 7c. fuentes_crudas_a_redes.md
    cw_fuentes_fm = _crosswalk_frontmatter(
        cw_id="fuentes_crudas_a_redes",
        title="Correspondencia de Fuentes Crudas a Redes de Monitoreo",
        description="Tabla XKOS que normaliza las etiquetas crudas fuente_cruda (incluida la errata histórica de SIARH) hacia los códigos canónicos de redes_monitoreo.",
        tags=["crosswalk", "xkos", "fuentes", "normalizacion"],
        sources=[
            {
                "id": "regla_fuentes",
                "title": "Regla de normalización de fuentes y registros insuficientes",
                "resource": "/rules/normalizacion_fuentes_y_registros_insuficientes.md",
            }
        ],
        lineage=[
            {"path": "/datasets/mediciones_calidad_aire.md", "relation": "prov:used"},
            {"path": "/classifications/redes_monitoreo.md", "relation": "prov:used"},
        ],
        relations=[
            {"predicate": "dct:conformsTo", "path": "/classifications/redes_monitoreo.md"},
            {"predicate": "skos:closeMatch", "path": "/classifications/redes_monitoreo.md"},
        ],
    )
    cw_fuentes_body = """# Correspondencia de Fuentes Crudas a Redes de Monitoreo

Normaliza cada etiqueta literal observada en `fuente_cruda` hacia el catálogo controlado [Redes de Monitoreo](../classifications/redes_monitoreo.md), conforme a [la regla de normalización de fuentes](../rules/normalizacion_fuentes_y_registros_insuficientes.md)[^regla_fuentes].

En particular, captura literalmente la cadena histórica con errata tipográfica y espacio final de SIARH MMAyA junto con su variante ortográfica corregida (`N:1` hacia `monica_siarh_mmaya`), manteniendo trazabilidad exacta sin sobrescribir la evidencia de origen.
"""
    _write_text_lf(cw_dir / "fuentes_crudas_a_redes.md", _render_md_with_frontmatter(cw_fuentes_fm, cw_fuentes_body))

    # ------------------------------------------------------------------
    # 8. Plane 1 — Contract-First Variables
    # ------------------------------------------------------------------
    var_dir = output_dir / "variables"
    var_dir.mkdir(parents=True, exist_ok=True)

    # Initial prose for variables/index.md (NO frontmatter; odkn schema-index will append ## Schema Index)
    var_index_intro = """# Variables del paquete (Contract-First)

Este índice vincula los campos declarados en los contratos Plane 0 con sus conceptos semánticos locales y sus clasificaciones o estándares externos.
"""
    _write_text_lf(var_dir / "index.md", var_index_intro)

    variables_spec: list[dict[str, Any]] = [
        {
            "id": "valor_ica",
            "title": "Valor del Índice de Calidad del Aire (valor_ica)",
            "description": "Medición numérica continua del Índice de Calidad del Aire (ICA) en el rango válido (0, 500].",
            "field": "valor_ica",
            "relations": [
                {"predicate": "skos:related", "path": "/classifications/niveles_ica.md"},
                {"predicate": "skos:related", "path": "/rules/validacion_ica_y_cuarentena.md"},
            ],
            "body": (
                "# Valor del Índice de Calidad del Aire (`valor_ica`)\n\n"
                "Representa la magnitud numérica del ICA reportada por la estación de monitoreo (incluyendo el indicador `ica50` "
                "en la Red MoniCA Potosí)[^dp_datasets]. En la tabla analítica principal se admiten únicamente valores finitos "
                "en el intervalo `(0, 500]`; cualquier observación `<= 0`, `> 500` o no numérica se deriva a "
                "[Mediciones en Cuarentena](../datasets/mediciones_cuarentena.md) según "
                "[la regla de validación y cuarentena](../rules/validacion_ica_y_cuarentena.md).\n\n"
                "## Cautela analítica\n\n"
                "Para el cálculo de promedios, máximos o tendencias, filtre siempre `es_valido = true` para excluir los "
                "registros marcados con `calidad_bandera = registros_insuficientes`.\n"
            ),
        },
        {
            "id": "nivel_ica_codigo",
            "title": "Código de Nivel ICA (nivel_ica_codigo)",
            "description": "Código ordinal de categoría sanitaria del ICA (1 a 6) derivado deterministamente de valor_ica.",
            "field": "nivel_ica_codigo",
            "relations": [
                {"predicate": "dct:conformsTo", "path": "/classifications/niveles_ica.md"},
                {"predicate": "skos:exactMatch", "path": "/classifications/niveles_ica.md"},
            ],
            "body": (
                "# Código de Nivel ICA (`nivel_ica_codigo`)\n\n"
                "Clasifica cada valor válido de `valor_ica` en una de las seis categorías sanitarias ordinales (`1` Buena "
                "hasta `6` Peligrosa) definidas en [Niveles del Índice de Calidad del Aire](../classifications/niveles_ica.md)[^dp_datasets].\n\n"
                "Debe leerse como cadena de texto (`string`) para preservar su identidad de código categórico en uniones exactas.\n"
            ),
        },
        {
            "id": "codigo_ine_depto",
            "title": "Código Departamental INE-DPA (codigo_ine_depto)",
            "description": "Código oficial INE-DPA de 2 dígitos con cero inicial (01 a 09) para el departamento boliviano.",
            "field": "codigo_ine_depto",
            "relations": [
                {"predicate": "dct:conformsTo", "ref": "ine-dpa:departamentos"},
                {"predicate": "skos:exactMatch", "ref": "ine-dpa:departamentos"},
                {"predicate": "skos:related", "path": "/crosswalks/departamentos_a_ine_dpa.md"},
            ],
            "body": (
                "# Código Departamental INE-DPA (`codigo_ine_depto`)\n\n"
                "Clave territorial estandarizada de dos dígitos (`01` Chuquisaca a `09` Pando) conforme a `ine-dpa:departamentos`[^dp_datasets]. "
                "Permite uniones federadas estrictas (`skos:exactMatch`) con cualquier paquete de `datos.bo`.\n\n"
                "## Recomendación de lectura\n\n"
                "Al consultar el CSV desde motores analíticos como DuckDB, utilice `all_varchar=true` o tipado explícito `VARCHAR` "
                "para evitar la pérdida de ceros iniciales. Ver [Correspondencia de Departamentos a INE-DPA](../crosswalks/departamentos_a_ine_dpa.md).\n"
            ),
        },
        {
            "id": "codigo_ine_muni",
            "title": "Código Municipal INE-DPA (codigo_ine_muni)",
            "description": "Código oficial INE-DPA de 6 dígitos (DDPPMM) con cero inicial preservado para el municipio monitoreado.",
            "field": "codigo_ine_muni",
            "relations": [
                {"predicate": "dct:conformsTo", "ref": "ine-dpa:municipios"},
                {"predicate": "skos:exactMatch", "ref": "ine-dpa:municipios"},
                {"predicate": "skos:related", "path": "/crosswalks/municipios_a_ine_dpa.md"},
            ],
            "body": (
                "# Código Municipal INE-DPA (`codigo_ine_muni`)\n\n"
                "Clave oficial municipal de seis dígitos (`DDPPMM`) conforme a `ine-dpa:municipios`[^dp_datasets], "
                "asignada de manera reproducible mediante [Correspondencia de Municipios a INE-DPA](../crosswalks/municipios_a_ine_dpa.md).\n\n"
                "Preserva el cero inicial en departamentos `01`–`09` (por ejemplo `020101` para Nuestra Señora de La Paz y `050101` para Potosí).\n"
            ),
        },
        {
            "id": "estacion_id",
            "title": "Identificador Canónico de Estación (estacion_id)",
            "description": "Clave única estable de cada estación de monitoreo tras la desambiguación geográfica y de red.",
            "field": "estacion_id",
            "relations": [
                {"predicate": "skos:related", "path": "/datasets/estaciones_calidad_aire.md"},
                {"predicate": "skos:related", "path": "/rules/desambiguacion_estaciones_lapaz.md"},
            ],
            "body": (
                "# Identificador Canónico de Estación (`estacion_id`)\n\n"
                "Enlaza cada medición con su ficha maestra en [Catálogo Canónico de Estaciones](../datasets/estaciones_calidad_aire.md)[^dp_datasets]. "
                "Resuelve de forma determinista la colisión de etiquetas crudas `LA PAZ` entre las tres estaciones paceñas "
                "según [la regla de desambiguación de La Paz](../rules/desambiguacion_estaciones_lapaz.md) y diferencia las dos "
                "estaciones de Red MoniCA Potosí respecto a la estación SIARH de Potosí.\n"
            ),
        },
        {
            "id": "calidad_bandera",
            "title": "Bandera de Calidad de la Medición (calidad_bandera)",
            "description": "Estado de calidad asignado a cada registro no cuarentenado (valido o registros_insuficientes).",
            "field": "calidad_bandera",
            "relations": [
                {"predicate": "dct:conformsTo", "path": "/classifications/banderas_calidad.md"},
                {"predicate": "skos:exactMatch", "path": "/classifications/banderas_calidad.md"},
            ],
            "body": (
                "# Bandera de Calidad de la Medición (`calidad_bandera`)\n\n"
                "Distingue mediciones analíticamente válidas (`valido`) de filas preservadas por transparencia que portan "
                "la advertencia original de datos insuficientes (`registros_insuficientes`)[^dp_datasets].\n\n"
                "Su dominio controlado se especifica en [Banderas de Calidad](../classifications/banderas_calidad.md) y su "
                "criterio de asignación en [la regla de normalización y registros insuficientes](../rules/normalizacion_fuentes_y_registros_insuficientes.md).\n"
            ),
        },
        {
            "id": "fuente_codigo",
            "title": "Código Canónico de Red de Monitoreo (fuente_codigo)",
            "description": "Identificador normalizado de la red institucional de calidad del aire emisora del registro.",
            "field": "fuente_codigo",
            "relations": [
                {"predicate": "dct:conformsTo", "path": "/classifications/redes_monitoreo.md"},
                {"predicate": "skos:exactMatch", "path": "/classifications/redes_monitoreo.md"},
                {"predicate": "skos:related", "path": "/crosswalks/fuentes_crudas_a_redes.md"},
            ],
            "body": (
                "# Código Canónico de Red de Monitoreo (`fuente_codigo`)\n\n"
                "Asigna cada observación a una de las tres redes de calidad del aire en [Redes de Monitoreo](../classifications/redes_monitoreo.md) "
                "(`gamlp_lapaz`, `monica_siarh_mmaya`, `monica_potosi`)[^dp_datasets].\n\n"
                "Deriva de `fuente_cruda` mediante [Correspondencia de Fuentes Crudas a Redes](../crosswalks/fuentes_crudas_a_redes.md), "
                "reparando la errata histórica y el espacio final de SIARH sin alterar el texto crudo original.\n"
            ),
        },
        {
            "id": "fecha_hora_registro",
            "title": "Marca Temporal del Registro (fecha_hora_registro)",
            "description": "Fecha y hora normalizada en formato ISO-8601 UTC de la medición de calidad del aire.",
            "field": "fecha_hora_registro",
            "relations": [
                {"predicate": "skos:related", "path": "/rules/validacion_ica_y_cuarentena.md"},
            ],
            "body": (
                "# Marca Temporal del Registro (`fecha_hora_registro`)\n\n"
                "Marca temporal estandarizada en UTC (`YYYY-MM-DDTHH:MM:SSZ` o con milisegundos en reportes del GAMLP)[^dp_datasets].\n\n"
                "## Cadencia horaria frente a diaria\n\n"
                "Las series diarias (`tiene_hora = false`, `frecuencia_medicion = diaria`) anclan la marca a `00:00:00Z` y dejan "
                "vacío el campo `hora`; por ello, los análisis de ciclo diurno deben restringirse explícitamente a `tiene_hora = true`.\n"
            ),
        },
    ]

    for v in variables_spec:
        v_fm = {
            "type": "Variable",
            "title": v["title"],
            "description": v["description"],
            "resource": f"/datasets/datapackage.yaml#mediciones_calidad_aire/{v['field']}",
            "tags": ["variable", "calidad-aire", "TLP:CLEAR"],
            "status": "draft",
            "generated": {"by": GENERATOR_ACTOR, "at": ts},
            "sources": [
                {
                    "id": "dp_datasets",
                    "title": "Contrato Frictionless Data Package de conjuntos de datos calidad-aire-bo",
                    "resource": "/datasets/datapackage.yaml",
                }
            ],
            "x-odkn": {
                "relations": v["relations"],
            },
        }
        _write_text_lf(var_dir / f"{v['id']}.md", _render_md_with_frontmatter(v_fm, v["body"]))

    # ------------------------------------------------------------------
    # 9. Plane 1 — Rules concepts + index.md (NO frontmatter on index.md)
    # ------------------------------------------------------------------
    rules_dir = output_dir / "rules"
    rules_dir.mkdir(parents=True, exist_ok=True)

    rules_index_body = """# Reglas analíticas y de calidad de datos

Documentación normativa de las transformaciones aplicadas durante la conciliación sin descartes silenciosos:

- [Validación de rango ICA y cuarentena explícita](validacion_ica_y_cuarentena.md)
- [Desambiguación geográfica de estaciones de La Paz](desambiguacion_estaciones_lapaz.md)
- [Normalización de fuentes crudas y marcado de registros insuficientes](normalizacion_fuentes_y_registros_insuficientes.md)
"""
    _write_text_lf(rules_dir / "index.md", rules_index_body)

    # 9a. validacion_ica_y_cuarentena.md
    rule_val_fm = {
        "type": "Rule",
        "title": "Validación de Rango ICA y Cuarentena sin Descartes Silenciosos",
        "description": "Define las fronteras numéricas del ICA (0, 500], la validación temporal y el enrutamiento obligatorio hacia mediciones_cuarentena.",
        "tags": ["rule", "cuarentena", "calidad-datos", "ica", "TLP:CLEAR"],
        "status": "draft",
        "generated": {"by": GENERATOR_ACTOR, "at": ts},
        "sources": [
            {
                "id": "ds_cuarentena",
                "title": "Mediciones de Calidad del Aire en Cuarentena",
                "resource": "/datasets/mediciones_cuarentena.md",
            },
            {
                "id": "cls_banderas",
                "title": "Banderas de Calidad y Motivos de Cuarentena",
                "resource": "/classifications/banderas_calidad.md",
            },
        ],
        "x-odkn": {
            "relations": [
                {"predicate": "skos:related", "path": "/datasets/mediciones_calidad_aire.md"},
                {"predicate": "skos:related", "path": "/datasets/mediciones_cuarentena.md"},
                {"predicate": "skos:related", "path": "/classifications/niveles_ica.md"},
                {"predicate": "skos:related", "path": "/classifications/banderas_calidad.md"},
                {"predicate": "skos:related", "path": "/crosswalks/departamentos_a_ine_dpa.md"},
                {"predicate": "skos:related", "path": "/crosswalks/municipios_a_ine_dpa.md"},
            ]
        },
    }
    q_breakdown = (report.get("repairs") or {}).get("quarantine_breakdown") or {}
    rule_val_body = f"""# Validación de Rango ICA y Cuarentena sin Descartes Silenciosos

## Regla normativa

Ningún registro de calidad del aire puede eliminarse silenciosamente durante la ingesta o reconciliación. Cada fila bruta debe cumplir simultáneamente:

1. **Marca temporal válida**: `fecha_hora_registro` debe interpretarse como fecha/hora ISO-8601 válida; en caso contrario se deriva a cuarentena con `motivo_cuarentena = fecha_invalida_o_nula`[^cls_banderas].
2. **Valor ICA numérico finito**: `valor_ica` debe ser un número finito interpretable; en caso contrario recibe `valor_ica_no_numerico`.
3. **Dominio sanitario `(0, 500]`**:
   - Si `valor_ica <= 0`, la fila se enruta a [Mediciones en Cuarentena](../datasets/mediciones_cuarentena.md)[^ds_cuarentena] con motivo `valor_ica_no_positivo`.
   - Si `valor_ica > 500`, la fila se enruta a cuarentena con motivo `valor_ica_mayor_500`.
4. **Asignación territorial explícita**: cada estación se vincula a `datos-bo/ine-dpa` (`01`–`09` y `DDPPMM`). Si en futuras cargas apareciera un registro sin asignación departamental, la fila `1:0` (`SIN_ASIGNACION_TERRITORIAL`) en [Departamentos a INE-DPA](../crosswalks/departamentos_a_ine_dpa.md) impide descartarlo en uniones analíticas.

## Resultado verificado en la instantánea actual

- **Contabilidad total**: `{len(med_rows) + len(cua_rows):,}` registros brutos = `{len(med_rows):,}` en serie principal + `{len(cua_rows):,}` en cuarentena (`0` descartes silenciosos).
- **Desglose de cuarentena**: `{q_breakdown.get("valor_ica_no_positivo", 0)}` por `valor_ica_no_positivo`, `{q_breakdown.get("valor_ica_mayor_500", 0)}` por `valor_ica_mayor_500`, `{q_breakdown.get("valor_ica_no_numerico", 0)}` por `valor_ica_no_numerico` y `{q_breakdown.get("fecha_invalida_o_nula", 0)}` por `fecha_invalida_o_nula`.
"""
    _write_text_lf(rules_dir / "validacion_ica_y_cuarentena.md", _render_md_with_frontmatter(rule_val_fm, rule_val_body))

    # 9b. desambiguacion_estaciones_lapaz.md
    rule_lpz_fm = {
        "type": "Rule",
        "title": "Desambiguación Geográfica de Estaciones de La Paz",
        "description": "Separa las tres estaciones paceñas que comparten la etiqueta cruda LA PAZ mediante coordenadas WGS84 y red institucional.",
        "tags": ["rule", "desambiguacion", "la-paz", "estaciones", "TLP:CLEAR"],
        "status": "draft",
        "generated": {"by": GENERATOR_ACTOR, "at": ts},
        "sources": [
            {
                "id": "ds_estaciones",
                "title": "Catálogo Canónico de Estaciones de Monitoreo de Calidad del Aire",
                "resource": "/datasets/estaciones_calidad_aire.md",
            }
        ],
        "x-odkn": {
            "relations": [
                {"predicate": "skos:related", "path": "/datasets/estaciones_calidad_aire.md"},
                {"predicate": "skos:related", "path": "/crosswalks/municipios_a_ine_dpa.md"},
            ]
        },
    }
    lpz_disamb_count = (report.get("repairs") or {}).get("lapaz_stations_disambiguated_count", 0)
    rule_lpz_body = f"""# Desambiguación Geográfica de Estaciones de La Paz

## Problema detectado

En las fuentes históricas consolidadas, tres estaciones físicas distintas ubicadas dentro del municipio de Nuestra Señora de La Paz (`020101`) compartían exactamente la misma etiqueta `lugar_nombre_crudo = "LA PAZ"`, lo cual mezclaba series horarias municipales con series diarias nacionales de SIARH.

## Regla de asignación canónica

Cada registro con `lugar_nombre_crudo = "LA PAZ"` se clasifica por cercanía geográfica a las coordenadas de referencia y por su red institucional[^ds_estaciones]:

1. **`lpz_garaje_municipal`** (*La Paz · Garaje Municipal*): latitud `-16.4977984`, longitud `-68.1336858`, red `gamlp_lapaz`, frecuencia `horaria`.
2. **`lpz_hospital_los_pinos`** (*La Paz · Hospital Los Pinos*): latitud `-16.5424872`, longitud `-68.0716009`, red `gamlp_lapaz`, frecuencia `horaria`.
3. **`lpz_siarh_cota_cota`** (*La Paz · Red MoniCA SIARH*): latitud `-16.544536`, longitud `-68.018835`, red `monica_siarh_mmaya`, frecuencia `diaria`.

## Impacto auditado

- `{lpz_disamb_count:,}` mediciones de La Paz fueron desambiguadas hacia sus identificadores canónicos conservando intacta la columna `lugar_nombre_crudo = "LA PAZ"`.
"""
    _write_text_lf(
        rules_dir / "desambiguacion_estaciones_lapaz.md",
        _render_md_with_frontmatter(rule_lpz_fm, rule_lpz_body),
    )

    # 9c. normalizacion_fuentes_y_registros_insuficientes.md
    rule_src_fm = {
        "type": "Rule",
        "title": "Normalización de Fuentes Crudas y Marcado de Registros Insuficientes",
        "description": "Repara la errata histórica de SIARH preservando fuente_cruda y marca sin eliminar las filas con registros insuficientes.",
        "tags": ["rule", "normalizacion", "calidad-datos", "fuentes", "TLP:CLEAR"],
        "status": "draft",
        "generated": {"by": GENERATOR_ACTOR, "at": ts},
        "sources": [
            {
                "id": "cw_fuentes",
                "title": "Correspondencia de Fuentes Crudas a Redes de Monitoreo",
                "resource": "/crosswalks/fuentes_crudas_a_redes.md",
            },
            {
                "id": "cls_banderas",
                "title": "Banderas de Calidad y Motivos de Cuarentena",
                "resource": "/classifications/banderas_calidad.md",
            },
        ],
        "x-odkn": {
            "relations": [
                {"predicate": "skos:related", "path": "/crosswalks/fuentes_crudas_a_redes.md"},
                {"predicate": "skos:related", "path": "/classifications/redes_monitoreo.md"},
                {"predicate": "skos:related", "path": "/classifications/banderas_calidad.md"},
            ]
        },
    }
    typo_count = (report.get("repairs") or {}).get("fuente_typo_normalized_count", 0)
    insufficient_stations = sorted(
        {
            r.get("estacion_id", "").strip()
            for r in med_rows
            if r.get("calidad_bandera") == "registros_insuficientes" and r.get("estacion_id", "").strip()
        }
    )
    if insufficient_stations:
        stations_clause = " (concentradas en " + ", ".join(f"`{sid}`" for sid in insufficient_stations) + ")"
    else:
        stations_clause = ""
    rule_src_body = f"""# Normalización de Fuentes Crudas y Marcado de Registros Insuficientes

## 1. Normalización de etiquetas de red (`fuente_cruda` → `fuente_codigo`)

Las exportaciones de SIARH MMAyA presentan históricamente la errata ortográfica `"Ambienta"` y un espacio final en la cadena literal de fuente. Durante la reconciliación:

- Se conserva la cadena exacta en `fuente_cruda` para auditoría completa.
- Se asigna `fuente_codigo = "monica_siarh_mmaya"` y la denominación institucional limpia `"Sistema de Información Ambiental y de Recursos Hídricos — MMAyA"` mediante [Correspondencia de Fuentes Crudas a Redes](../crosswalks/fuentes_crudas_a_redes.md)[^cw_fuentes].
- Total de filas reparadas en la instantánea actual: `{typo_count:,}`.

## 2. Marcado de filas con registros insuficientes

Cuando la columna `observaciones` contiene el aviso operativo `"NO EXISTE LA CANTIDAD SUFICIENTE DE REGISTROS VALIDOS"`:

- La fila **permanece** en [Mediciones de Calidad del Aire](../datasets/mediciones_calidad_aire.md) para no ocultar brechas de monitoreo.
- Se marca con `calidad_bandera = "registros_insuficientes"` y `es_valido = false` conforme a [Banderas de Calidad](../classifications/banderas_calidad.md)[^cls_banderas].
- Total de filas marcadas en la instantánea actual: `{insufficient_count:,}`{stations_clause}, excluidas por defecto de los agregados analíticos y paneles públicos.
"""
    _write_text_lf(
        rules_dir / "normalizacion_fuentes_y_registros_insuficientes.md",
        _render_md_with_frontmatter(rule_src_fm, rule_src_body),
    )

    # ------------------------------------------------------------------
    # 10. Plane 1 — Attested Computations (DuckDB SQL) + index.md
    # ------------------------------------------------------------------
    comp_dir = output_dir / "computations"
    comp_dir.mkdir(parents=True, exist_ok=True)

    comp_index_body = """# Cómputos sancionados (DuckDB)

Consultas analíticas reproducibles sobre las distribuciones CSV locales del paquete, aplicando `all_varchar=true` para preservar ceros iniciales de códigos INE-DPA, `LEFT JOIN` para no descartar cubetas `1:0` y filtrado estricto `es_valido = 'true'` en las métricas de ICA.

- [Resumen Nacional y Departamental de Calidad del Aire](resumen_nacional_departamental.md)
- [Series por Estación, Cadencia y Estacionalidad Mensual](series_estaciones_y_estacionalidad.md)
"""
    _write_text_lf(comp_dir / "index.md", comp_index_body)

    # 10a. resumen_nacional_departamental.md
    comp_resumen_fm = {
        "type": "Attested Computation",
        "title": "Resumen Nacional y Departamental de Calidad del Aire (DuckDB)",
        "description": "Calcula estadísticas válidas de ICA y contabilidad de calidad/cuarentena por departamento INE-DPA preservando ceros iniciales y filas no mapeadas.",
        "runtime": "duckdb",
        "tags": ["computation", "duckdb", "departamentos", "ica", "TLP:CLEAR"],
        "status": "draft",
        "generated": {"by": GENERATOR_ACTOR, "at": ts},
        "sources": [
            {
                "id": "ds_mediciones",
                "title": "Mediciones de Calidad del Aire en Bolivia (ICA)",
                "resource": "/datasets/mediciones_calidad_aire.md",
            },
            {
                "id": "ds_cuarentena",
                "title": "Mediciones de Calidad del Aire en Cuarentena",
                "resource": "/datasets/mediciones_cuarentena.md",
            },
            {
                "id": "cw_deptos",
                "title": "Correspondencia de Departamentos a INE-DPA",
                "resource": "/crosswalks/departamentos_a_ine_dpa.md",
            },
        ],
        "x-odkn": {
            "lineage": [
                {"path": "/datasets/mediciones_calidad_aire.md", "relation": "prov:used"},
                {"path": "/datasets/mediciones_cuarentena.md", "relation": "prov:used"},
                {"path": "/crosswalks/departamentos_a_ine_dpa.md", "relation": "prov:used"},
            ],
            "relations": [
                {"predicate": "dct:conformsTo", "ref": "ine-dpa:departamentos"},
            ],
        },
    }
    comp_resumen_body = """# Resumen Nacional y Departamental de Calidad del Aire (DuckDB)

Reconcilia por departamento oficial (`01` a `09`) los conteos de mediciones válidas, registros insuficientes y filas en cuarentena[^ds_mediciones][^ds_cuarentena], enlazando el catálogo territorial mediante `LEFT JOIN` sobre [Departamentos a INE-DPA](../crosswalks/departamentos_a_ine_dpa.md)[^cw_deptos] y combinando mediciones y cuarentena mediante `FULL OUTER JOIN` agregado por `codigo_ine_depto` para preservar cualquier fila `1:0` sin asignación y evitar doble conteo. Ejecutar desde la raíz del paquete (`knowledge/`).

## Computation

```sql
WITH deptos_cw AS (
    SELECT
        source_code,
        target_code,
        target_label,
        cardinality
    FROM read_csv('crosswalks/data/departamentos_a_ine_dpa.csv', header=true, all_varchar=true)
    WHERE COALESCE(valid_to, '') = ''
),
mediciones_enriquecidas AS (
    SELECT
        COALESCE(NULLIF(cw.target_code, ''), NULLIF(m.codigo_ine_depto, ''), 'SIN_ASIGNACION_TERRITORIAL') AS codigo_ine_depto,
        CASE
            WHEN COALESCE(NULLIF(cw.target_code, ''), NULLIF(m.codigo_ine_depto, ''), 'SIN_ASIGNACION_TERRITORIAL') = 'SIN_ASIGNACION_TERRITORIAL'
                THEN 'Sin asignación territorial'
            ELSE COALESCE(NULLIF(cw.target_label, ''), NULLIF(m.departamento, ''))
        END AS departamento_canonico,
        m.estacion_id,
        m.calidad_bandera,
        m.es_valido,
        CAST(m.valor_ica AS DOUBLE) AS valor_ica_num,
        m.fecha
    FROM read_csv('datasets/data/mediciones_calidad_aire.csv', header=true, all_varchar=true) AS m
    LEFT JOIN deptos_cw AS cw
        ON m.departamento = cw.source_code
),
mediciones_depto AS (
    SELECT
        codigo_ine_depto,
        MIN(departamento_canonico) AS departamento,
        COUNT(DISTINCT estacion_id) AS estaciones,
        COUNT(*) AS registros_procesados,
        COUNT(*) FILTER (WHERE es_valido = 'true') AS registros_validos,
        COUNT(*) FILTER (WHERE calidad_bandera = 'registros_insuficientes') AS registros_insuficientes,
        ROUND(AVG(valor_ica_num) FILTER (WHERE es_valido = 'true'), 2) AS ica_promedio_valido,
        ROUND(MAX(valor_ica_num) FILTER (WHERE es_valido = 'true'), 2) AS ica_maximo_valido,
        MIN(fecha) AS fecha_inicio,
        MAX(fecha) AS fecha_fin
    FROM mediciones_enriquecidas
    GROUP BY codigo_ine_depto
),
cuarentena_enriquecida AS (
    SELECT
        COALESCE(NULLIF(cw.target_code, ''), NULLIF(q.codigo_ine_depto, ''), 'SIN_ASIGNACION_TERRITORIAL') AS codigo_ine_depto,
        CASE
            WHEN COALESCE(NULLIF(cw.target_code, ''), NULLIF(q.codigo_ine_depto, ''), 'SIN_ASIGNACION_TERRITORIAL') = 'SIN_ASIGNACION_TERRITORIAL'
                THEN 'Sin asignación territorial'
            ELSE COALESCE(NULLIF(cw.target_label, ''), NULLIF(q.departamento, ''))
        END AS departamento_canonico
    FROM read_csv('datasets/data/mediciones_cuarentena.csv', header=true, all_varchar=true) AS q
    LEFT JOIN deptos_cw AS cw
        ON q.departamento = cw.source_code
),
cuarentena_depto AS (
    SELECT
        codigo_ine_depto,
        MIN(departamento_canonico) AS departamento,
        COUNT(*) AS registros_cuarentena
    FROM cuarentena_enriquecida
    GROUP BY codigo_ine_depto
)
SELECT
    COALESCE(m.codigo_ine_depto, q.codigo_ine_depto) AS codigo_ine_depto,
    COALESCE(m.departamento, q.departamento, 'Sin asignación territorial') AS departamento,
    COALESCE(m.estaciones, 0) AS estaciones,
    COALESCE(m.registros_procesados, 0) AS registros_procesados,
    COALESCE(m.registros_validos, 0) AS registros_validos,
    COALESCE(m.registros_insuficientes, 0) AS registros_insuficientes,
    COALESCE(q.registros_cuarentena, 0) AS registros_cuarentena,
    COALESCE(m.registros_procesados, 0) + COALESCE(q.registros_cuarentena, 0) AS registros_brutos_totales,
    m.ica_promedio_valido,
    m.ica_maximo_valido,
    m.fecha_inicio,
    m.fecha_fin
FROM mediciones_depto AS m
FULL OUTER JOIN cuarentena_depto AS q
    ON m.codigo_ine_depto = q.codigo_ine_depto
ORDER BY codigo_ine_depto;
```
"""
    _write_text_lf(
        comp_dir / "resumen_nacional_departamental.md",
        _render_md_with_frontmatter(comp_resumen_fm, comp_resumen_body),
    )

    # 10b. series_estaciones_y_estacionalidad.md
    comp_series_fm = {
        "type": "Attested Computation",
        "title": "Series por Estación, Cadencia y Estacionalidad Mensual (DuckDB)",
        "description": "Agrega métricas válidas de ICA por estación, cadencia horaria/diaria y mes calendario vinculando municipios INE-DPA y redes normalizadas.",
        "runtime": "duckdb",
        "tags": ["computation", "duckdb", "estaciones", "estacionalidad", "TLP:CLEAR"],
        "status": "draft",
        "generated": {"by": GENERATOR_ACTOR, "at": ts},
        "sources": [
            {
                "id": "ds_mediciones",
                "title": "Mediciones de Calidad del Aire en Bolivia (ICA)",
                "resource": "/datasets/mediciones_calidad_aire.md",
            },
            {
                "id": "cw_munis",
                "title": "Correspondencia de Municipios a INE-DPA",
                "resource": "/crosswalks/municipios_a_ine_dpa.md",
            },
            {
                "id": "cw_fuentes",
                "title": "Correspondencia de Fuentes Crudas a Redes de Monitoreo",
                "resource": "/crosswalks/fuentes_crudas_a_redes.md",
            },
        ],
        "x-odkn": {
            "lineage": [
                {"path": "/datasets/mediciones_calidad_aire.md", "relation": "prov:used"},
                {"path": "/crosswalks/municipios_a_ine_dpa.md", "relation": "prov:used"},
                {"path": "/crosswalks/fuentes_crudas_a_redes.md", "relation": "prov:used"},
            ],
            "relations": [
                {"predicate": "dct:conformsTo", "ref": "ine-dpa:municipios"},
            ],
        },
    }
    comp_series_body = """# Series por Estación, Cadencia y Estacionalidad Mensual (DuckDB)

Produce el perfil estacional mensual (`mes` 1 a 12) por estación canónica separando explícitamente las series horarias (`tiene_hora = 'true'`) de las series diarias (`tiene_hora = 'false'`)[^ds_mediciones]. Usa `LEFT JOIN` hacia [Municipios a INE-DPA](../crosswalks/municipios_a_ine_dpa.md)[^cw_munis] y [Fuentes Crudas a Redes](../crosswalks/fuentes_crudas_a_redes.md)[^cw_fuentes] con `all_varchar=true` para conservar ceros iniciales y sin descartar filas no mapeadas. Ejecutar desde la raíz del paquete (`knowledge/`).

## Computation

```sql
WITH munis_cw AS (
    SELECT source_code, target_code
    FROM read_csv('crosswalks/data/municipios_a_ine_dpa.csv', header=true, all_varchar=true)
    WHERE COALESCE(valid_to, '') = ''
),
fuentes_cw AS (
    SELECT source_code, target_code
    FROM read_csv('crosswalks/data/fuentes_crudas_a_redes.csv', header=true, all_varchar=true)
    WHERE COALESCE(valid_to, '') = ''
)
SELECT
    m.estacion_id,
    m.estacion_nombre,
    m.codigo_ine_depto,
    COALESCE(NULLIF(mcw.target_code, ''), m.codigo_ine_muni) AS codigo_ine_muni,
    m.ciudad,
    COALESCE(NULLIF(fcw.target_code, ''), m.fuente_codigo) AS fuente_codigo,
    m.frecuencia_medicion,
    m.tiene_hora,
    CAST(m.mes AS INTEGER) AS mes,
    COUNT(*) FILTER (WHERE m.es_valido = 'true') AS registros_validos,
    COUNT(*) FILTER (WHERE m.calidad_bandera = 'registros_insuficientes') AS registros_insuficientes,
    ROUND(AVG(CAST(m.valor_ica AS DOUBLE)) FILTER (WHERE m.es_valido = 'true'), 2) AS ica_promedio_valido,
    ROUND(MAX(CAST(m.valor_ica AS DOUBLE)) FILTER (WHERE m.es_valido = 'true'), 2) AS ica_maximo_valido
FROM read_csv('datasets/data/mediciones_calidad_aire.csv', header=true, all_varchar=true) AS m
LEFT JOIN munis_cw AS mcw
    ON m.lugar_nombre_crudo = mcw.source_code
LEFT JOIN fuentes_cw AS fcw
    ON m.fuente_cruda = fcw.source_code
GROUP BY
    m.estacion_id,
    m.estacion_nombre,
    m.codigo_ine_depto,
    COALESCE(NULLIF(mcw.target_code, ''), m.codigo_ine_muni),
    m.ciudad,
    COALESCE(NULLIF(fcw.target_code, ''), m.fuente_codigo),
    m.frecuencia_medicion,
    m.tiene_hora,
    CAST(m.mes AS INTEGER)
ORDER BY m.codigo_ine_depto, m.estacion_id, mes;
```
"""
    _write_text_lf(
        comp_dir / "series_estaciones_y_estacionalidad.md",
        _render_md_with_frontmatter(comp_series_fm, comp_series_body),
    )

    # ------------------------------------------------------------------
    # 11. Plane 2 — .odkn/access/ (0.4) & .odkn/policy/ (0.3) for all 9 data concepts
    # ------------------------------------------------------------------
    access_root = output_dir / ".odkn" / "access"
    policy_root = output_dir / ".odkn" / "policy"

    data_concepts: list[tuple[str, str, str, str, Path]] = [
        ("datasets/mediciones_calidad_aire", "mediciones_calidad_aire_csv", "datasets/data/mediciones_calidad_aire.csv", "datasets/mediciones_calidad_aire.schema.json", dataset_csv_map["mediciones_calidad_aire"]),
        ("datasets/estaciones_calidad_aire", "estaciones_calidad_aire_csv", "datasets/data/estaciones_calidad_aire.csv", "datasets/estaciones_calidad_aire.schema.json", dataset_csv_map["estaciones_calidad_aire"]),
        ("datasets/mediciones_cuarentena", "mediciones_cuarentena_csv", "datasets/data/mediciones_cuarentena.csv", "datasets/mediciones_cuarentena.schema.json", dataset_csv_map["mediciones_cuarentena"]),
        ("classifications/niveles_ica", "niveles_ica_csv", "classifications/data/niveles_ica.csv", "classifications/niveles_ica.schema.json", cls_csv_map["niveles_ica"]),
        ("classifications/banderas_calidad", "banderas_calidad_csv", "classifications/data/banderas_calidad.csv", "classifications/banderas_calidad.schema.json", cls_csv_map["banderas_calidad"]),
        ("classifications/redes_monitoreo", "redes_monitoreo_csv", "classifications/data/redes_monitoreo.csv", "classifications/redes_monitoreo.schema.json", cls_csv_map["redes_monitoreo"]),
        ("crosswalks/departamentos_a_ine_dpa", "departamentos_a_ine_dpa_csv", "crosswalks/data/departamentos_a_ine_dpa.csv", "crosswalks/departamentos_a_ine_dpa.schema.json", cw_csv_map["departamentos_a_ine_dpa"]),
        ("crosswalks/municipios_a_ine_dpa", "municipios_a_ine_dpa_csv", "crosswalks/data/municipios_a_ine_dpa.csv", "crosswalks/municipios_a_ine_dpa.schema.json", cw_csv_map["municipios_a_ine_dpa"]),
        ("crosswalks/fuentes_crudas_a_redes", "fuentes_crudas_a_redes_csv", "crosswalks/data/fuentes_crudas_a_redes.csv", "crosswalks/fuentes_crudas_a_redes.schema.json", cw_csv_map["fuentes_crudas_a_redes"]),
    ]

    for concept_id, res_id, dist_ref, contract_ref, csv_path in data_concepts:
        access_obj = _build_access_descriptor(
            concept_id=concept_id,
            resource_id=res_id,
            distribution_ref=dist_ref,
            contract_ref=contract_ref,
            byte_size=csv_path.stat().st_size,
        )
        _write_json_lf(access_root / f"{concept_id}.access.json", access_obj)
        _write_json_lf(policy_root / f"{concept_id}.policy.json", _build_policy_hint(concept_id))

    # ------------------------------------------------------------------
    # 12. Run deterministic `odkn schema-index` & `odkn profile`
    # ------------------------------------------------------------------
    if run_odkn_tools:
        _run_odkn_cli(["schema-index", str(output_dir)], cwd=output_dir.parent)
        _run_odkn_cli(["profile", "--now", ts, "--strict", str(output_dir)], cwd=output_dir.parent)

    all_files = sorted(p for p in output_dir.rglob("*") if p.is_file())
    total_bytes = sum(p.stat().st_size for p in all_files)

    return {
        "bundle_id": BUNDLE_ID,
        "did": BUNDLE_DID,
        "base_uri": BUNDLE_BASE_URI,
        "generated_at": ts,
        "output_dir": str(output_dir),
        "file_count": len(all_files),
        "total_bytes": total_bytes,
        "temporal_coverage": {"start": med_start, "end": med_end},
        "spatial_bbox": med_bbox,
        "datasets": {
            k: {
                "byte_size": p.stat().st_size,
                "sha256": _sha256_file(p),
            }
            for k, p in dataset_csv_map.items()
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build ODKN v0.4 / OKF v0.3 bundle calidad-aire-bo.")
    parser.add_argument(
        "--processed-dir",
        type=Path,
        default=Path("data/processed"),
        help="Path to reconciled processed data directory.",
    )
    parser.add_argument(
        "--reference-dir",
        type=Path,
        default=Path("data/reference/ine_dpa"),
        help="Path to vendored datos-bo/ine-dpa reference CSVs.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("knowledge"),
        help="Destination ODKN bundle directory.",
    )
    parser.add_argument(
        "--generated-at",
        type=str,
        default=None,
        help="Optional fixed UTC RFC3339 timestamp for deterministic builds.",
    )
    parser.add_argument(
        "--skip-odkn-tools",
        action="store_true",
        help="Skip running odkn schema-index and odkn profile.",
    )
    args = parser.parse_args(argv)

    summary = build_bundle(
        processed_dir=args.processed_dir,
        reference_dir=args.reference_dir,
        output_dir=args.output_dir,
        generated_at=args.generated_at,
        run_odkn_tools=not args.skip_odkn_tools,
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
