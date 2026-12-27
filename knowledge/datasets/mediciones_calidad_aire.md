---
type: Dataset
title: Mediciones de Calidad del Aire en Bolivia (ICA)
description: Serie histórica y continua reconciliada del Índice de Calidad del Aire (ICA) en 12 ciudades
  de los 9 departamentos de Bolivia.
tags:
- dataset
- calidad-aire
- ica
- bolivia
- TLP:CLEAR
status: draft
generated:
  by: antigravity/calidad-aire-bo-odkn-builder-0.1
  at: "2026-12-27T01:02:40Z"
sources:
- id: siarh_monica
  title: Red MoniCA / SIARH — Ministerio de Medio Ambiente y Agua (MMAyA)
  resource: https://monica.siarh.gob.bo/
- id: gamlp_aire
  title: Gobierno Autónomo Municipal de La Paz (GAMLP) — Calidad del Aire
  resource: https://lapaz.bo/
- id: monica_potosi
  title: Red MoniCA Potosí — Simulación y reportes históricos ICA
  resource: http://redmonica.potosi.bo/
x-odkn:
  labels:
    es:
      pref: Mediciones de Calidad del Aire en Bolivia (ICA)
  coverage:
    temporal:
      start: "2014-03-19"
      end: "2026-06-25"
      accrual_periodicity: P1D
    spatial_bbox:
    - -68.701184
    - -21.526391
    - -63.092632
    - -11.319049
  metadata:
  - path: /datasets/datapackage.yaml
    standard: datapackage/2.0
    sha256: a53daa5ddb23757e02d8b76827d70700696302eb604b930cc04268cc1be77c98
  contracts:
  - path: /datasets/mediciones_calidad_aire.schema.json
    standard: tableschema/2.0
    sha256: "02b9b9852e5b9e5c7a261664c6529b3c2319855e5d26b2f65e37c0166a5cc19c"
  - path: /datasets/mediciones_calidad_aire.odcs.yaml
    standard: odcs/3.0.2
    sha256: b2e967403a653a05055e0a0e52091d941496d5b3ddb9c5f297d412d5019a34c8
  distributions:
  - path: /datasets/data/mediciones_calidad_aire.csv
    media_type: text/csv
    format: csv
    byte_size: 11444053
    sha256: 34b39c55904e3347342d83cef91c6356bdf1d02c35a000844ce8e6eecf00bfc3
  lineage:
  - ref: https://monica.siarh.gob.bo/
    relation: prov:wasDerivedFrom
  - ref: https://lapaz.bo/
    relation: prov:wasDerivedFrom
  - ref: http://redmonica.potosi.bo/
    relation: prov:wasDerivedFrom
  - path: /crosswalks/departamentos_a_ine_dpa.md
    relation: prov:used
  - path: /crosswalks/municipios_a_ine_dpa.md
    relation: prov:used
  - path: /crosswalks/fuentes_crudas_a_redes.md
    relation: prov:used
  - path: /rules/validacion_ica_y_cuarentena.md
    relation: prov:used
  - path: /rules/desambiguacion_estaciones_lapaz.md
    relation: prov:used
  - path: /rules/normalizacion_fuentes_y_registros_insuficientes.md
    relation: prov:used
  relations:
  - predicate: dct:spatial
    ref: wd:Q750
  - predicate: dcat:theme
    ref: wd:Q131123
  - predicate: dct:conformsTo
    ref: ine-dpa:departamentos
  - predicate: dct:conformsTo
    ref: ine-dpa:municipios
---

# Mediciones de Calidad del Aire en Bolivia (ICA)

Consolida las mediciones del Índice de Calidad del Aire (ICA) reportadas por la Red MoniCA / SIARH del MMAyA[^siarh_monica], el sistema municipal del GAMLP en La Paz[^gamlp_aire] y la Red MoniCA Potosí[^monica_potosi]. El contrato de columnas, tipos y restricciones reside exclusivamente en `datapackage.yaml`, `mediciones_calidad_aire.schema.json` y `mediciones_calidad_aire.odcs.yaml`.

## Alcance y criterios analíticos

- **Volumen reconciliado**: `32,826` filas no cuarentenadas (`32,029` con `es_valido = true` y `797` preservadas con `calidad_bandera = registros_insuficientes`).
- **Cadencias diferenciadas**: las dos estaciones del GAMLP reportan cadencia horaria (`tiene_hora = true`), mientras que las estaciones de Red MoniCA / SIARH y Red MoniCA Potosí reportan resúmenes diarios (`tiene_hora = false`, `hora` vacío).
- **Filtrado analítico por defecto**: todo indicador agregado (promedios, máximos, estacionalidad) debe filtrar `es_valido = true` según [la regla de normalización y registros insuficientes](../rules/normalizacion_fuentes_y_registros_insuficientes.md).
- **Trazabilidad íntegra**: las etiquetas crudas `lugar_nombre_crudo` y `fuente_cruda` se preservan sin pérdida junto a las claves normalizadas enlazadas a [los crosswalks territoriales](../crosswalks/municipios_a_ine_dpa.md) y [de redes](../crosswalks/fuentes_crudas_a_redes.md).
- **Registros fuera de rango**: los valores `valor_ica <= 0` o `> 500` se derivan explícitamente a [Mediciones en Cuarentena](mediciones_cuarentena.md) conforme a [la regla de validación y cuarentena](../rules/validacion_ica_y_cuarentena.md).

## Relación con otros conceptos

- Catálogo maestro de estaciones: [Catálogo Canónico de Estaciones](estaciones_calidad_aire.md).
- Clasificaciones normativas: [Niveles ICA](../classifications/niveles_ica.md), [Banderas de Calidad](../classifications/banderas_calidad.md) y [Redes de Monitoreo](../classifications/redes_monitoreo.md).
- Cómputos reproducibles: [Resumen Nacional y Departamental](../computations/resumen_nacional_departamental.md) y [Series por Estación y Estacionalidad](../computations/series_estaciones_y_estacionalidad.md).
