---
type: Crosswalk
title: Correspondencia de Fuentes Crudas a Redes de Monitoreo
description: Tabla XKOS que normaliza las etiquetas crudas fuente_cruda (incluida la errata histórica
  de SIARH) hacia los códigos canónicos de redes_monitoreo.
tags:
- crosswalk
- xkos
- fuentes
- normalizacion
- TLP:CLEAR
status: draft
generated:
  by: antigravity/calidad-aire-bo-odkn-builder-0.1
  at: "2026-12-27T01:02:40Z"
sources:
- id: regla_fuentes
  title: Regla de normalización de fuentes y registros insuficientes
  resource: /rules/normalizacion_fuentes_y_registros_insuficientes.md
x-odkn:
  labels:
    es:
      pref: Correspondencia de Fuentes Crudas a Redes de Monitoreo
  metadata:
  - path: /crosswalks/datapackage.yaml
    standard: datapackage/2.0
    sha256: 4f0381763e386450a05925496a1a79ff21260808a13353c07a0f557dd13cb901
  contracts:
  - path: /crosswalks/fuentes_crudas_a_redes.schema.json
    standard: tableschema/2.0
    sha256: 357dbbedf3ef36c23ec0ce879f23e78cbf18797195c619592cadaec1dc43170a
  distributions:
  - path: /crosswalks/data/fuentes_crudas_a_redes.csv
    media_type: text/csv
    format: csv
    byte_size: 1287
    sha256: ae0d7e8d6d8a9e08cd8d137233c78b3e97fe9b34422a7617709949f00c1eefb3
  lineage:
  - path: /datasets/mediciones_calidad_aire.md
    relation: prov:used
  - path: /classifications/redes_monitoreo.md
    relation: prov:used
  relations:
  - predicate: dct:conformsTo
    path: /classifications/redes_monitoreo.md
  - predicate: skos:closeMatch
    path: /classifications/redes_monitoreo.md
---

# Correspondencia de Fuentes Crudas a Redes de Monitoreo

Normaliza cada etiqueta literal observada en `fuente_cruda` hacia el catálogo controlado [Redes de Monitoreo](../classifications/redes_monitoreo.md), conforme a [la regla de normalización de fuentes](../rules/normalizacion_fuentes_y_registros_insuficientes.md)[^regla_fuentes].

En particular, captura literalmente la cadena histórica con errata tipográfica y espacio final de SIARH MMAyA junto con su variante ortográfica corregida (`N:1` hacia `monica_siarh_mmaya`), manteniendo trazabilidad exacta sin sobrescribir la evidencia de origen.
