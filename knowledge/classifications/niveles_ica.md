---
type: Classification
title: Niveles del Índice de Calidad del Aire (ICA)
description: Escala sanitaria ordinal de seis niveles del Índice de Calidad del Aire (0 a 500) con paleta
  editorial mate.
tags:
- classification
- ica
- salud-ambiental
- TLP:CLEAR
status: draft
generated:
  by: antigravity/calidad-aire-bo-odkn-builder-0.1
  at: "2026-12-27T01:02:40Z"
sources:
- id: siarh_escala
  title: Red MoniCA / SIARH MMAyA — Categorías del Índice de Calidad del Aire
  resource: https://monica.siarh.gob.bo/
x-odkn:
  labels:
    es:
      pref: Niveles del Índice de Calidad del Aire (ICA)
  metadata:
  - path: /classifications/datapackage.yaml
    standard: datapackage/2.0
    sha256: ad9d3a9d5e36d10fee47153715715824058646324721c1a100021c5de5f59a87
  contracts:
  - path: /classifications/niveles_ica.schema.json
    standard: tableschema/2.0
    sha256: 41cc1a1c041e64d3b62837335a83aeede4615c81385e1f94e0d3d213d7e26e7d
  distributions:
  - path: /classifications/data/niveles_ica.csv
    media_type: text/csv
    format: csv
    byte_size: 959
    sha256: a43c3a8d11663f0b1cda09ae633de034a494084744fd47f1d9eb0e99386a37cc
  relations:
  - predicate: dcat:theme
    ref: wd:Q131123
---

# Niveles del Índice de Calidad del Aire (ICA)

Define las seis categorías ordinales (`1` a `6`) aplicadas en Bolivia para interpretar el valor numérico del Índice de Calidad del Aire (ICA) en el dominio `(0, 500]`[^siarh_escala]: **Buena** (`0–50`), **Moderada** (`51–100`), **Dañina a grupos sensibles** (`101–150`), **Dañina a la salud** (`151–200`), **Muy dañina** (`201–300`) y **Peligrosa** (`301–500`).

La tabla de códigos, límites numéricos y tokens cromáticos editoriales mate se distribuye en `data/niveles_ica.csv` con contrato en `niveles_ica.schema.json`. Es referenciada por la variable [`nivel_ica_codigo`](../variables/nivel_ica_codigo.md) y por [la regla de validación ICA](../rules/validacion_ica_y_cuarentena.md).
