---
type: Classification
title: Redes Institucionales de Monitoreo de Calidad del Aire
description: Catálogo controlado de las tres redes bolivianas de monitoreo de calidad del aire incluidas
  en el paquete.
tags:
- classification
- redes
- calidad-aire
- bolivia
- TLP:CLEAR
status: draft
generated:
  by: antigravity/calidad-aire-bo-odkn-builder-0.1
  at: "2026-12-27T01:02:40Z"
sources:
- id: gamlp_portal
  title: Gobierno Autónomo Municipal de La Paz (GAMLP)
  resource: https://lapaz.bo/
- id: siarh_portal
  title: Red MoniCA / SIARH — Ministerio de Medio Ambiente y Agua (MMAyA)
  resource: https://monica.siarh.gob.bo/
- id: potosi_portal
  title: Red MoniCA Potosí
  resource: http://redmonica.potosi.bo/
x-odkn:
  labels:
    es:
      pref: Redes Institucionales de Monitoreo de Calidad del Aire
  metadata:
  - path: /classifications/datapackage.yaml
    standard: datapackage/2.0
    sha256: ad9d3a9d5e36d10fee47153715715824058646324721c1a100021c5de5f59a87
  contracts:
  - path: /classifications/redes_monitoreo.schema.json
    standard: tableschema/2.0
    sha256: 37abfbf5dfe9282931aa34a6c024a1c67ac880349856cf202d62c2a08bfff3a1
  distributions:
  - path: /classifications/data/redes_monitoreo.csv
    media_type: text/csv
    format: csv
    byte_size: 878
    sha256: 1d26455c9a88885ae7607c5796eff3b1ac18f581ae09d97c60b31451a3dff6ea
  relations:
  - predicate: dct:spatial
    ref: wd:Q750
---

# Redes Institucionales de Monitoreo de Calidad del Aire

Identifica las tres redes públicas de calidad del aire consolidadas en este paquete: **GAMLP La Paz** (`gamlp_lapaz`)[^gamlp_portal], **Red MoniCA / SIARH — MMAyA** (`monica_siarh_mmaya`)[^siarh_portal] y **Red MoniCA Potosí** (`monica_potosi`)[^potosi_portal].

El detalle tabular de frecuencias, entidades operadoras y URLs oficiales reside en `data/redes_monitoreo.csv` bajo el contrato `redes_monitoreo.schema.json`. Se vincula a la variable [`fuente_codigo`](../variables/fuente_codigo.md) y a la correspondencia [Fuentes Crudas a Redes](../crosswalks/fuentes_crudas_a_redes.md).
