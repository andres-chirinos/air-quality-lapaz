---
okf_version: "0.3"
title: Calidad del Aire en Bolivia — Índice de Calidad del Aire (ICA)
description: Paquete de conocimiento abierto ODKN v0.4 / OKF v0.3 con mediciones históricas y continuas
  del Índice de Calidad del Aire (ICA) de GAMLP La Paz, Red MoniCA / SIARH (MMAyA) y Red MoniCA Potosí
  en 12 ciudades de los 9 departamentos de Bolivia (2014–2026).
license: CC-BY-4.0
status: draft
generated:
  by: antigravity/calidad-aire-bo-odkn-builder-0.1
  at: "2026-12-27T01:02:40Z"
x-odkn:
  did: did:web:datos.bo:calidad-aire-bo
  base_uri: https://datos.bo/bundles/calidad-aire-bo/
  tlp_ceiling: TLP:CLEAR
  trust_policy: gradual
  type_map:
    Classification: data
    Crosswalk: data
  prefixes:
    dct: http://purl.org/dc/terms/
    dcat: http://www.w3.org/ns/dcat#
    skos: http://www.w3.org/2004/02/skos/core#
    prov: http://www.w3.org/ns/prov#
    wd: https://www.wikidata.org/wiki/
    ine-dpa: https://datos.bo/bundles/ine-dpa/
    calidad-aire-bo: https://datos.bo/bundles/calidad-aire-bo/
---

# Calidad del Aire en Bolivia — Índice de Calidad del Aire (ICA)

Este paquete consolida series históricas y continuas del **Índice de Calidad del Aire (ICA)** en Bolivia provenientes exclusivamente de tres redes públicas de monitoreo de calidad del aire:

- **GAMLP La Paz** (`gamlp_lapaz`): monitoreo horario en dos estaciones municipales del municipio de La Paz.
- **Red MoniCA / SIARH — MMAyA** (`monica_siarh_mmaya`): monitoreo diario en doce ciudades capitales e intermedias de los nueve departamentos.
- **Red MoniCA Potosí** (`monica_potosi`): monitoreo diario histórico en dos estaciones de la ciudad de Potosí (`ica50`).

## Cobertura y conciliación sin descartes silenciosos

- **Cobertura temporal**: `2014-03-19` a `2026-06-25`.
- **Cobertura territorial**: `16` estaciones canónicas en `12` ciudades y los `9` departamentos de Bolivia enlazados a `datos-bo/ine-dpa`.
- **Contabilidad íntegra**: `32,835` registros brutos reconciliados en `32,029` mediciones válidas, `797` filas preservadas con bandera `registros_insuficientes` y `9` registros aislados en cuarentena explícita (`0` descartes silenciosos).

## Navegación del paquete

- [Conjuntos de datos](datasets/index.md) — Series reconciliadas, catálogo de estaciones y tabla de cuarentena con contratos Frictionless y ODCS.
- [Clasificaciones](classifications/index.md) — Escala de niveles ICA, banderas de calidad y catálogo de redes de monitoreo.
- [Tablas de correspondencia](crosswalks/index.md) — Correspondencias XKOS hacia `ine-dpa:departamentos`, `ine-dpa:municipios` y redes normalizadas.
- [Variables](variables/index.md) — Índice de variables vinculadas por contrato (*Contract-First*).
- [Reglas analíticas](rules/index.md) — Validación de rangos ICA, cuarentena, desambiguación de La Paz y normalización de fuentes.
- [Cómputos sancionados](computations/index.md) — Consultas reproducibles en DuckDB sobre las distribuciones locales.
- [Bitácora de cambios](log.md) — Registro cronológico de actualizaciones del paquete.
