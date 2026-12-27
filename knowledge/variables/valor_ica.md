---
type: Variable
title: Valor del Índice de Calidad del Aire (valor_ica)
description: Medición numérica continua del Índice de Calidad del Aire (ICA) en el rango válido (0, 500].
resource: /datasets/datapackage.yaml#mediciones_calidad_aire/valor_ica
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
  - predicate: skos:related
    path: /classifications/niveles_ica.md
  - predicate: skos:related
    path: /rules/validacion_ica_y_cuarentena.md
---

# Valor del Índice de Calidad del Aire (`valor_ica`)

Representa la magnitud numérica del ICA reportada por la estación de monitoreo (incluyendo el indicador `ica50` en la Red MoniCA Potosí)[^dp_datasets]. En la tabla analítica principal se admiten únicamente valores finitos en el intervalo `(0, 500]`; cualquier observación `<= 0`, `> 500` o no numérica se deriva a [Mediciones en Cuarentena](../datasets/mediciones_cuarentena.md) según [la regla de validación y cuarentena](../rules/validacion_ica_y_cuarentena.md).

## Cautela analítica

Para el cálculo de promedios, máximos o tendencias, filtre siempre `es_valido = true` para excluir los registros marcados con `calidad_bandera = registros_insuficientes`.
