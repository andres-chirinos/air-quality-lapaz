---
type: Variable
title: Código Municipal INE-DPA (codigo_ine_muni)
description: Código oficial INE-DPA de 6 dígitos (DDPPMM) con cero inicial preservado para el municipio
  monitoreado.
resource: /datasets/datapackage.yaml#mediciones_calidad_aire/codigo_ine_muni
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
    ref: ine-dpa:municipios
  - predicate: skos:exactMatch
    ref: ine-dpa:municipios
  - predicate: skos:related
    path: /crosswalks/municipios_a_ine_dpa.md
---

# Código Municipal INE-DPA (`codigo_ine_muni`)

Clave oficial municipal de seis dígitos (`DDPPMM`) conforme a `ine-dpa:municipios`[^dp_datasets], asignada de manera reproducible mediante [Correspondencia de Municipios a INE-DPA](../crosswalks/municipios_a_ine_dpa.md).

Preserva el cero inicial en departamentos `01`–`09` (por ejemplo `020101` para Nuestra Señora de La Paz y `050101` para Potosí).
