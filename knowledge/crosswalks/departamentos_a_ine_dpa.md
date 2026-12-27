---
type: Crosswalk
title: Correspondencia de Departamentos a INE-DPA
description: Tabla XKOS que enlaza los nueve departamentos del paquete con los códigos oficiales de 2
  dígitos de datos-bo/ine-dpa e incluye cubeta 1:0 de cuarentena territorial.
tags:
- crosswalk
- xkos
- ine-dpa
- departamentos
- TLP:CLEAR
status: draft
generated:
  by: antigravity/calidad-aire-bo-odkn-builder-0.1
  at: "2026-12-27T01:02:40Z"
sources:
- id: ine_dpa_deptos
  title: datos-bo/ine-dpa — Clasificación oficial de departamentos de Bolivia
  resource: https://datos.bo/bundles/ine-dpa/departamentos
x-odkn:
  labels:
    es:
      pref: Correspondencia de Departamentos a INE-DPA
  metadata:
  - path: /crosswalks/datapackage.yaml
    standard: datapackage/2.0
    sha256: 4f0381763e386450a05925496a1a79ff21260808a13353c07a0f557dd13cb901
  contracts:
  - path: /crosswalks/departamentos_a_ine_dpa.schema.json
    standard: tableschema/2.0
    sha256: 26dbb70bd4b7a2b6e7417f1f9c7e16e6cb71a40131472b98c2ede7f43716ffe0
  distributions:
  - path: /crosswalks/data/departamentos_a_ine_dpa.csv
    media_type: text/csv
    format: csv
    byte_size: 1461
    sha256: d08a95cbba3bb73db881d4738ea1524c4a6e1fb89227098e37916c94a4b3a74c
  lineage:
  - path: /datasets/mediciones_calidad_aire.md
    relation: prov:used
  - ref: ine-dpa:departamentos
    relation: prov:used
  relations:
  - predicate: dct:conformsTo
    ref: ine-dpa:departamentos
  - predicate: skos:exactMatch
    ref: ine-dpa:departamentos
---

# Correspondencia de Departamentos a INE-DPA

Mapea de forma exacta (`1:1`) los nueve departamentos de Bolivia hacia sus códigos oficiales de dos dígitos (`01` a `09`) publicados en `datos-bo/ine-dpa`[^ine_dpa_deptos], preservando los ceros iniciales como texto (`VARCHAR`).

Además declara una fila explícita `1:0` (`SIN_ASIGNACION_TERRITORIAL`) con destino vacío y referencia a [la regla de validación y cuarentena](../rules/validacion_ica_y_cuarentena.md), de modo que cualquier consulta mediante `LEFT JOIN` preserve posibles registros sin asignación territorial sin descartes silenciosos.
