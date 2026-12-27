---
type: Crosswalk
title: Correspondencia de Etiquetas de Estación y Municipios a INE-DPA
description: Tabla XKOS que mapea todas las etiquetas crudas lugar_nombre_crudo observadas hacia los códigos
  municipales DDPPMM de 6 dígitos de datos-bo/ine-dpa.
tags:
- crosswalk
- xkos
- ine-dpa
- municipios
- TLP:CLEAR
status: draft
generated:
  by: antigravity/calidad-aire-bo-odkn-builder-0.1
  at: "2026-12-27T01:02:40Z"
sources:
- id: ine_dpa_munis
  title: datos-bo/ine-dpa — Clasificación oficial de municipios de Bolivia (343 municipios)
  resource: https://datos.bo/bundles/ine-dpa/municipios
x-odkn:
  labels:
    es:
      pref: Correspondencia de Etiquetas de Estación y Municipios a INE-DPA
  metadata:
  - path: /crosswalks/datapackage.yaml
    standard: datapackage/2.0
    sha256: 4f0381763e386450a05925496a1a79ff21260808a13353c07a0f557dd13cb901
  contracts:
  - path: /crosswalks/municipios_a_ine_dpa.schema.json
    standard: tableschema/2.0
    sha256: 3fd50dafd16f9e7720822ed2ade23a88fd770f39060551a0cd06904ae3463a4b
  distributions:
  - path: /crosswalks/data/municipios_a_ine_dpa.csv
    media_type: text/csv
    format: csv
    byte_size: 2608
    sha256: bbe7b2d2dcb7581d40a7035d3d78dea71c75a484041d50fb36669c05651b3470
  lineage:
  - path: /datasets/mediciones_calidad_aire.md
    relation: prov:used
  - path: /datasets/mediciones_cuarentena.md
    relation: prov:used
  - ref: ine-dpa:municipios
    relation: prov:used
  relations:
  - predicate: dct:conformsTo
    ref: ine-dpa:municipios
  - predicate: skos:exactMatch
    ref: ine-dpa:municipios
---

# Correspondencia de Etiquetas de Estación y Municipios a INE-DPA

Enlaza las `14` etiquetas crudas `lugar_nombre_crudo` observadas en las redes de monitoreo hacia los `12` códigos municipales oficiales `DDPPMM` de `datos-bo/ine-dpa`[^ine_dpa_munis].

- **Cardinalidad `N:1` en Potosí**: las tres etiquetas crudas (`POTOSI`, `POTOSI - NORMAL EDUARDO AVAROA` y `POTOSI - UNIVERSIDAD AUTONOMA TOMAS FRIAS`) convergen al código municipal `050101` (Potosí).
- **Desambiguación de La Paz**: la etiqueta `LA PAZ` corresponde al municipio `020101` (Nuestra Señora de La Paz), mientras que la separación en tres estaciones físicas se rige por [la regla de desambiguación de estaciones de La Paz](../rules/desambiguacion_estaciones_lapaz.md).
- **Otros municipios**: cada etiqueta restante mantiene correspondencia `1:1` con su código `DDPPMM` oficial (`010101`, `020105`, `030101`, `030901`, `031001`, `040101`, `060101`, `070101`, `080101`, `090101`).
