---
type: Dataset
title: Catálogo Canónico de Estaciones de Monitoreo de Calidad del Aire
description: Catálogo desambiguado de las 16 estaciones de monitoreo de calidad del aire en 12 ciudades
  y 9 departamentos de Bolivia.
tags:
- dataset
- estaciones
- calidad-aire
- bolivia
- TLP:CLEAR
status: draft
generated:
  by: antigravity/calidad-aire-bo-odkn-builder-0.1
  at: "2026-12-27T01:02:40Z"
sources:
- id: siarh_monica
  title: Red MoniCA / SIARH — Ministerio de Medio Ambiente y Agua (MMAyA)
  resource: https://monica.siarh.gob.bo/
- id: gamlp_aire
  title: Gobierno Autónomo Municipal de La Paz (GAMLP) — Calidad del Aire
  resource: https://lapaz.bo/
- id: monica_potosi
  title: Red MoniCA Potosí — Estaciones urbanas de calidad del aire
  resource: http://redmonica.potosi.bo/
x-odkn:
  labels:
    es:
      pref: Catálogo Canónico de Estaciones de Monitoreo de Calidad del Aire
  coverage:
    temporal:
      start: "2014-03-19"
      end: "2026-06-25"
      accrual_periodicity: P1D
    spatial_bbox:
    - -68.701184
    - -21.526391
    - -63.092632
    - -11.319049
  metadata:
  - path: /datasets/datapackage.yaml
    standard: datapackage/2.0
    sha256: a53daa5ddb23757e02d8b76827d70700696302eb604b930cc04268cc1be77c98
  contracts:
  - path: /datasets/estaciones_calidad_aire.schema.json
    standard: tableschema/2.0
    sha256: 60183d04c31314d6bd9240ff98d59b4b0b6a708ccca9a748ae959048a3355fb4
  - path: /datasets/estaciones_calidad_aire.odcs.yaml
    standard: odcs/3.0.2
    sha256: 9ec193ddfa4acf466d876f0a94891bc055565eab0477cac3ab961bd18c4eba12
  distributions:
  - path: /datasets/data/estaciones_calidad_aire.csv
    media_type: text/csv
    format: csv
    byte_size: 4253
    sha256: d6fb68a8cb722f889ec8eb7b9d8d578d6a3c15404e3a99a3875f11397998e536
  lineage:
  - path: /datasets/mediciones_calidad_aire.md
    relation: prov:wasDerivedFrom
  - path: /datasets/mediciones_cuarentena.md
    relation: prov:used
  - path: /rules/desambiguacion_estaciones_lapaz.md
    relation: prov:used
  - path: /crosswalks/municipios_a_ine_dpa.md
    relation: prov:used
  relations:
  - predicate: dct:spatial
    ref: wd:Q750
  - predicate: dct:conformsTo
    ref: ine-dpa:departamentos
  - predicate: dct:conformsTo
    ref: ine-dpa:municipios
---

# Catálogo Canónico de Estaciones de Monitoreo de Calidad del Aire

Reúne las `16` estaciones canónicas identificadas en las tres redes de monitoreo de calidad del aire[^siarh_monica][^gamlp_aire][^monica_potosi], cubriendo `12` ciudades y los `9` departamentos de Bolivia. El detalle de tipos y restricciones de columnas se mantiene de forma única en `estaciones_calidad_aire.schema.json` y `estaciones_calidad_aire.odcs.yaml`.

## Notas metodológicas

- **Desambiguación de La Paz**: las tres estaciones que comparten la etiqueta cruda `LA PAZ` se separan por coordenadas geográficas y red operadora según [la regla de desambiguación de estaciones de La Paz](../rules/desambiguacion_estaciones_lapaz.md).
- **Indicadores agregados por estación**: los campos `ica_promedio_valido` e `ica_maximo_valido` se calculan exclusivamente sobre mediciones con `es_valido = true`, reportando además el conteo transparente de `registros_insuficientes` y `registros_cuarentena`.
- **Interoperabilidad territorial**: cada estación incorpora `codigo_ine_depto` y `codigo_ine_muni` alineados a `datos-bo/ine-dpa` mediante [la correspondencia municipal](../crosswalks/municipios_a_ine_dpa.md).
