---
type: Variable
title: Código Canónico de Red de Monitoreo (fuente_codigo)
description: Identificador normalizado de la red institucional de calidad del aire emisora del registro.
resource: /datasets/datapackage.yaml#mediciones_calidad_aire/fuente_codigo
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
    path: /classifications/redes_monitoreo.md
  - predicate: skos:exactMatch
    path: /classifications/redes_monitoreo.md
  - predicate: skos:related
    path: /crosswalks/fuentes_crudas_a_redes.md
---

# Código Canónico de Red de Monitoreo (`fuente_codigo`)

Asigna cada observación a una de las tres redes de calidad del aire en [Redes de Monitoreo](../classifications/redes_monitoreo.md) (`gamlp_lapaz`, `monica_siarh_mmaya`, `monica_potosi`)[^dp_datasets].

Deriva de `fuente_cruda` mediante [Correspondencia de Fuentes Crudas a Redes](../crosswalks/fuentes_crudas_a_redes.md), reparando la errata histórica y el espacio final de SIARH sin alterar el texto crudo original.
