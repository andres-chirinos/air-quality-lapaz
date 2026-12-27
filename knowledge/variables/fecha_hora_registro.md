---
type: Variable
title: Marca Temporal del Registro (fecha_hora_registro)
description: Fecha y hora normalizada en formato ISO-8601 UTC de la medición de calidad del aire.
resource: /datasets/datapackage.yaml#mediciones_calidad_aire/fecha_hora_registro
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
    path: /rules/validacion_ica_y_cuarentena.md
---

# Marca Temporal del Registro (`fecha_hora_registro`)

Marca temporal estandarizada en UTC (`YYYY-MM-DDTHH:MM:SSZ` o con milisegundos en reportes del GAMLP)[^dp_datasets].

## Cadencia horaria frente a diaria

Las series diarias (`tiene_hora = false`, `frecuencia_medicion = diaria`) anclan la marca a `00:00:00Z` y dejan vacío el campo `hora`; por ello, los análisis de ciclo diurno deben restringirse explícitamente a `tiene_hora = true`.
