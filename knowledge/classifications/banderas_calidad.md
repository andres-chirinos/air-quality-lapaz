---
type: Classification
title: Banderas de Calidad y Motivos de Cuarentena
description: Vocabulario controlado de estados de calidad en mediciones reconciliadas y motivos tipificados
  de cuarentena.
tags:
- classification
- calidad-datos
- cuarentena
- TLP:CLEAR
status: draft
generated:
  by: antigravity/calidad-aire-bo-odkn-builder-0.1
  at: "2026-12-27T01:02:40Z"
sources:
- id: regla_validacion
  title: Regla de validación ICA y cuarentena del paquete calidad-aire-bo
  resource: /rules/validacion_ica_y_cuarentena.md
- id: regla_insuficientes
  title: Regla de normalización de fuentes y registros insuficientes
  resource: /rules/normalizacion_fuentes_y_registros_insuficientes.md
x-odkn:
  labels:
    es:
      pref: Banderas de Calidad y Motivos de Cuarentena
  metadata:
  - path: /classifications/datapackage.yaml
    standard: datapackage/2.0
    sha256: ad9d3a9d5e36d10fee47153715715824058646324721c1a100021c5de5f59a87
  contracts:
  - path: /classifications/banderas_calidad.schema.json
    standard: tableschema/2.0
    sha256: 4db3adb834907774a1394bf982c74e0953d5c3b0bd85a0bb7c706bf8bb77883f
  distributions:
  - path: /classifications/data/banderas_calidad.csv
    media_type: text/csv
    format: csv
    byte_size: 1182
    sha256: f19b46a3031f0daf7bce071ac390c8d42913fe8f8f4eda905d9d360d717b44b0
  relations:
  - predicate: skos:related
    path: /rules/validacion_ica_y_cuarentena.md
  - predicate: skos:related
    path: /rules/normalizacion_fuentes_y_registros_insuficientes.md
---

# Banderas de Calidad y Motivos de Cuarentena

Taxonomía única que unifica los códigos de calidad de la tabla de mediciones (`valido`, `registros_insuficientes`)[^regla_insuficientes] y los cuatro motivos normativos de cuarentena (`valor_ica_no_positivo`, `valor_ica_mayor_500`, `valor_ica_no_numerico`, `fecha_invalida_o_nula`)[^regla_validacion].

Los códigos y el indicador `incluido_en_metricas` se distribuyen en `data/banderas_calidad.csv` con esquema `banderas_calidad.schema.json`. Vinculada a la variable [`calidad_bandera`](../variables/calidad_bandera.md).
