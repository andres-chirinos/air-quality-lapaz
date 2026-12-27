---
type: Variable
title: Bandera de Calidad de la Medición (calidad_bandera)
description: Estado de calidad asignado a cada registro no cuarentenado (valido o registros_insuficientes).
resource: /datasets/datapackage.yaml#mediciones_calidad_aire/calidad_bandera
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
    path: /classifications/banderas_calidad.md
  - predicate: skos:exactMatch
    path: /classifications/banderas_calidad.md
---

# Bandera de Calidad de la Medición (`calidad_bandera`)

Distingue mediciones analíticamente válidas (`valido`) de filas preservadas por transparencia que portan la advertencia original de datos insuficientes (`registros_insuficientes`)[^dp_datasets].

Su dominio controlado se especifica en [Banderas de Calidad](../classifications/banderas_calidad.md) y su criterio de asignación en [la regla de normalización y registros insuficientes](../rules/normalizacion_fuentes_y_registros_insuficientes.md).
