---
type: Variable
title: Código de Nivel ICA (nivel_ica_codigo)
description: Código ordinal de categoría sanitaria del ICA (1 a 6) derivado deterministamente de valor_ica.
resource: /datasets/datapackage.yaml#mediciones_calidad_aire/nivel_ica_codigo
tags:
- variable
- calidad-aire
- TLP:CLEAR
status: draft
generated:
  by: antigravity/calidad-aire-bo-odkn-builder-0.1
  at: "2026-12-27T01:02:40Z"
sources:
- id: dp_datasets
  title: Contrato Frictionless Data Package de conjuntos de datos calidad-aire-bo
  resource: /datasets/datapackage.yaml
x-odkn:
  relations:
  - predicate: dct:conformsTo
    path: /classifications/niveles_ica.md
  - predicate: skos:exactMatch
    path: /classifications/niveles_ica.md
---

# Código de Nivel ICA (`nivel_ica_codigo`)

Clasifica cada valor válido de `valor_ica` en una de las seis categorías sanitarias ordinales (`1` Buena hasta `6` Peligrosa) definidas en [Niveles del Índice de Calidad del Aire](../classifications/niveles_ica.md)[^dp_datasets].

Debe leerse como cadena de texto (`string`) para preservar su identidad de código categórico en uniones exactas.
