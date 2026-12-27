---
type: Dataset
title: Mediciones de Calidad del Aire en Cuarentena
description: Registro auditable de mediciones excluidas de la serie analítica por valores ICA fuera de
  rango o fechas inválidas.
tags:
- dataset
- cuarentena
- calidad-datos
- calidad-aire
- TLP:CLEAR
status: draft
generated:
  by: antigravity/calidad-aire-bo-odkn-builder-0.1
  at: "2026-12-27T01:02:40Z"
sources:
- id: monica_potosi
  title: Red MoniCA Potosí — Registros históricos originales con valores atípicos
  resource: http://redmonica.potosi.bo/
- id: regla_cuarentena
  title: Regla de validación de rango ICA y cuarentena sin descartes silenciosos
  resource: /rules/validacion_ica_y_cuarentena.md
x-odkn:
  labels:
    es:
      pref: Mediciones de Calidad del Aire en Cuarentena
  coverage:
    temporal:
      start: "2014-04-10"
      end: "2023-06-23"
      accrual_periodicity: P1D
    spatial_bbox:
    - -65.757396
    - -19.585024
    - -65.752254
    - -19.571801
  metadata:
  - path: /datasets/datapackage.yaml
    standard: datapackage/2.0
    sha256: a53daa5ddb23757e02d8b76827d70700696302eb604b930cc04268cc1be77c98
  contracts:
  - path: /datasets/mediciones_cuarentena.schema.json
    standard: tableschema/2.0
    sha256: 2d624c81e7cc9dca383e9bb73b270db8fdbbe879fadfb3e6f5d7f26a734386ac
  - path: /datasets/mediciones_cuarentena.odcs.yaml
    standard: odcs/3.0.2
    sha256: e6f7cce9cb4868e42b8899da2b7ecbae72d40739d22a50ec9e52263cbefc7dfe
  distributions:
  - path: /datasets/data/mediciones_cuarentena.csv
    media_type: text/csv
    format: csv
    byte_size: 3122
    sha256: 640a24c31be5065d5be49dcdd78e68b058dd1fb1a555d4f14014c81a3db9c263
  lineage:
  - ref: http://redmonica.potosi.bo/
    relation: prov:wasDerivedFrom
  - path: /rules/validacion_ica_y_cuarentena.md
    relation: prov:used
  relations:
  - predicate: dct:spatial
    ref: wd:Q750
  - predicate: dct:conformsTo
    path: /classifications/banderas_calidad.md
---

# Mediciones de Calidad del Aire en Cuarentena

Garantiza el principio de **cero descartes silenciosos**: todo registro proveniente de las fuentes primarias[^monica_potosi] que incumple las restricciones de validez definidas en [la regla de validación y cuarentena](../rules/validacion_ica_y_cuarentena.md)[^regla_cuarentena] se almacena íntegro en esta tabla con su motivo tipificado (`motivo_cuarentena`) y referencia normativa (`regla_ref`).

## Resumen del lote actual

- **Total de registros en cuarentena**: `9` filas observadas en Red MoniCA — Potosí (`valor_ica <= 0`, `valor_ica > 500` o fecha inválida).
- **Trazabilidad**: conserva `fecha_hora_registro_crudo`, `valor_ica_crudo`, `lugar_nombre_crudo` y `fuente_cruda` sin alteración para auditoría posterior.
- **Esquema**: definido exclusivamente en `mediciones_cuarentena.schema.json` y `mediciones_cuarentena.odcs.yaml`.
