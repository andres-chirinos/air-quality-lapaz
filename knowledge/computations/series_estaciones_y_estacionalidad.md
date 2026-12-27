---
type: Attested Computation
title: Series por Estación, Cadencia y Estacionalidad Mensual (DuckDB)
description: Agrega métricas válidas de ICA por estación, cadencia horaria/diaria y mes calendario vinculando
  municipios INE-DPA y redes normalizadas.
runtime: duckdb
tags:
- computation
- duckdb
- estaciones
- estacionalidad
- TLP:CLEAR
status: draft
generated:
  by: antigravity/calidad-aire-bo-odkn-builder-0.1
  at: "2026-12-27T01:02:40Z"
sources:
- id: ds_mediciones
  title: Mediciones de Calidad del Aire en Bolivia (ICA)
  resource: /datasets/mediciones_calidad_aire.md
- id: cw_munis
  title: Correspondencia de Municipios a INE-DPA
  resource: /crosswalks/municipios_a_ine_dpa.md
- id: cw_fuentes
  title: Correspondencia de Fuentes Crudas a Redes de Monitoreo
  resource: /crosswalks/fuentes_crudas_a_redes.md
x-odkn:
  lineage:
  - path: /datasets/mediciones_calidad_aire.md
    relation: prov:used
  - path: /crosswalks/municipios_a_ine_dpa.md
    relation: prov:used
  - path: /crosswalks/fuentes_crudas_a_redes.md
    relation: prov:used
  relations:
  - predicate: dct:conformsTo
    ref: ine-dpa:municipios
---

# Series por Estación, Cadencia y Estacionalidad Mensual (DuckDB)

Produce el perfil estacional mensual (`mes` 1 a 12) por estación canónica separando explícitamente las series horarias (`tiene_hora = 'true'`) de las series diarias (`tiene_hora = 'false'`)[^ds_mediciones]. Usa `LEFT JOIN` hacia [Municipios a INE-DPA](../crosswalks/municipios_a_ine_dpa.md)[^cw_munis] y [Fuentes Crudas a Redes](../crosswalks/fuentes_crudas_a_redes.md)[^cw_fuentes] con `all_varchar=true` para conservar ceros iniciales y sin descartar filas no mapeadas. Ejecutar desde la raíz del paquete (`knowledge/`).

## Computation

```sql
WITH munis_cw AS (
    SELECT source_code, target_code
    FROM read_csv('crosswalks/data/municipios_a_ine_dpa.csv', header=true, all_varchar=true)
    WHERE COALESCE(valid_to, '') = ''
),
fuentes_cw AS (
    SELECT source_code, target_code
    FROM read_csv('crosswalks/data/fuentes_crudas_a_redes.csv', header=true, all_varchar=true)
    WHERE COALESCE(valid_to, '') = ''
)
SELECT
    m.estacion_id,
    m.estacion_nombre,
    m.codigo_ine_depto,
    COALESCE(NULLIF(mcw.target_code, ''), m.codigo_ine_muni) AS codigo_ine_muni,
    m.ciudad,
    COALESCE(NULLIF(fcw.target_code, ''), m.fuente_codigo) AS fuente_codigo,
    m.frecuencia_medicion,
    m.tiene_hora,
    CAST(m.mes AS INTEGER) AS mes,
    COUNT(*) FILTER (WHERE m.es_valido = 'true') AS registros_validos,
    COUNT(*) FILTER (WHERE m.calidad_bandera = 'registros_insuficientes') AS registros_insuficientes,
    ROUND(AVG(CAST(m.valor_ica AS DOUBLE)) FILTER (WHERE m.es_valido = 'true'), 2) AS ica_promedio_valido,
    ROUND(MAX(CAST(m.valor_ica AS DOUBLE)) FILTER (WHERE m.es_valido = 'true'), 2) AS ica_maximo_valido
FROM read_csv('datasets/data/mediciones_calidad_aire.csv', header=true, all_varchar=true) AS m
LEFT JOIN munis_cw AS mcw
    ON m.lugar_nombre_crudo = mcw.source_code
LEFT JOIN fuentes_cw AS fcw
    ON m.fuente_cruda = fcw.source_code
GROUP BY
    m.estacion_id,
    m.estacion_nombre,
    m.codigo_ine_depto,
    COALESCE(NULLIF(mcw.target_code, ''), m.codigo_ine_muni),
    m.ciudad,
    COALESCE(NULLIF(fcw.target_code, ''), m.fuente_codigo),
    m.frecuencia_medicion,
    m.tiene_hora,
    CAST(m.mes AS INTEGER)
ORDER BY m.codigo_ine_depto, m.estacion_id, mes;
```
