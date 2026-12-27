---
type: Variable
title: Identificador Canónico de Estación (estacion_id)
description: Clave única estable de cada estación de monitoreo tras la desambiguación geográfica y de
  red.
resource: /datasets/datapackage.yaml#mediciones_calidad_aire/estacion_id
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
    path: /datasets/estaciones_calidad_aire.md
  - predicate: skos:related
    path: /rules/desambiguacion_estaciones_lapaz.md
---

# Identificador Canónico de Estación (`estacion_id`)

Enlaza cada medición con su ficha maestra en [Catálogo Canónico de Estaciones](../datasets/estaciones_calidad_aire.md)[^dp_datasets]. Resuelve de forma determinista la colisión de etiquetas crudas `LA PAZ` entre las tres estaciones paceñas según [la regla de desambiguación de La Paz](../rules/desambiguacion_estaciones_lapaz.md) y diferencia las dos estaciones de Red MoniCA Potosí respecto a la estación SIARH de Potosí.
