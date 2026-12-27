---
type: Attested Computation
title: Resumen Nacional y Departamental de Calidad del Aire (DuckDB)
description: Calcula estadísticas válidas de ICA y contabilidad de calidad/cuarentena por departamento
  INE-DPA preservando ceros iniciales y filas no mapeadas.
runtime: duckdb
tags:
- computation
- duckdb
- departamentos
- ica
- TLP:CLEAR
status: draft
generated:
  by: antigravity/calidad-aire-bo-odkn-builder-0.1
  at: "2026-12-27T01:02:40Z"
sources:
- id: ds_mediciones
  title: Mediciones de Calidad del Aire en Bolivia (ICA)
  resource: /datasets/mediciones_calidad_aire.md
- id: ds_cuarentena
  title: Mediciones de Calidad del Aire en Cuarentena
  resource: /datasets/mediciones_cuarentena.md
- id: cw_deptos
  title: Correspondencia de Departamentos a INE-DPA
  resource: /crosswalks/departamentos_a_ine_dpa.md
x-odkn:
  lineage:
  - path: /datasets/mediciones_calidad_aire.md
    relation: prov:used
  - path: /datasets/mediciones_cuarentena.md
    relation: prov:used
  - path: /crosswalks/departamentos_a_ine_dpa.md
    relation: prov:used
  relations:
  - predicate: dct:conformsTo
    ref: ine-dpa:departamentos
---

# Resumen Nacional y Departamental de Calidad del Aire (DuckDB)

Reconcilia por departamento oficial (`01` a `09`) los conteos de mediciones válidas, registros insuficientes y filas en cuarentena[^ds_mediciones][^ds_cuarentena], enlazando el catálogo territorial mediante `LEFT JOIN` sobre [Departamentos a INE-DPA](../crosswalks/departamentos_a_ine_dpa.md)[^cw_deptos] y combinando mediciones y cuarentena mediante `FULL OUTER JOIN` agregado por `codigo_ine_depto` para preservar cualquier fila `1:0` sin asignación y evitar doble conteo. Ejecutar desde la raíz del paquete (`knowledge/`).

## Computation

```sql
WITH deptos_cw AS (
    SELECT
        source_code,
        target_code,
        target_label,
        cardinality
    FROM read_csv('crosswalks/data/departamentos_a_ine_dpa.csv', header=true, all_varchar=true)
    WHERE COALESCE(valid_to, '') = ''
),
mediciones_enriquecidas AS (
    SELECT
        COALESCE(NULLIF(cw.target_code, ''), NULLIF(m.codigo_ine_depto, ''), 'SIN_ASIGNACION_TERRITORIAL') AS codigo_ine_depto,
        CASE
            WHEN COALESCE(NULLIF(cw.target_code, ''), NULLIF(m.codigo_ine_depto, ''), 'SIN_ASIGNACION_TERRITORIAL') = 'SIN_ASIGNACION_TERRITORIAL'
                THEN 'Sin asignación territorial'
            ELSE COALESCE(NULLIF(cw.target_label, ''), NULLIF(m.departamento, ''))
        END AS departamento_canonico,
        m.estacion_id,
        m.calidad_bandera,
        m.es_valido,
        CAST(m.valor_ica AS DOUBLE) AS valor_ica_num,
        m.fecha
    FROM read_csv('datasets/data/mediciones_calidad_aire.csv', header=true, all_varchar=true) AS m
    LEFT JOIN deptos_cw AS cw
        ON m.departamento = cw.source_code
),
mediciones_depto AS (
    SELECT
        codigo_ine_depto,
        MIN(departamento_canonico) AS departamento,
        COUNT(DISTINCT estacion_id) AS estaciones,
        COUNT(*) AS registros_procesados,
        COUNT(*) FILTER (WHERE es_valido = 'true') AS registros_validos,
        COUNT(*) FILTER (WHERE calidad_bandera = 'registros_insuficientes') AS registros_insuficientes,
        ROUND(AVG(valor_ica_num) FILTER (WHERE es_valido = 'true'), 2) AS ica_promedio_valido,
        ROUND(MAX(valor_ica_num) FILTER (WHERE es_valido = 'true'), 2) AS ica_maximo_valido,
        MIN(fecha) AS fecha_inicio,
        MAX(fecha) AS fecha_fin
    FROM mediciones_enriquecidas
    GROUP BY codigo_ine_depto
),
cuarentena_enriquecida AS (
    SELECT
        COALESCE(NULLIF(cw.target_code, ''), NULLIF(q.codigo_ine_depto, ''), 'SIN_ASIGNACION_TERRITORIAL') AS codigo_ine_depto,
        CASE
            WHEN COALESCE(NULLIF(cw.target_code, ''), NULLIF(q.codigo_ine_depto, ''), 'SIN_ASIGNACION_TERRITORIAL') = 'SIN_ASIGNACION_TERRITORIAL'
                THEN 'Sin asignación territorial'
            ELSE COALESCE(NULLIF(cw.target_label, ''), NULLIF(q.departamento, ''))
        END AS departamento_canonico
    FROM read_csv('datasets/data/mediciones_cuarentena.csv', header=true, all_varchar=true) AS q
    LEFT JOIN deptos_cw AS cw
        ON q.departamento = cw.source_code
),
cuarentena_depto AS (
    SELECT
        codigo_ine_depto,
        MIN(departamento_canonico) AS departamento,
        COUNT(*) AS registros_cuarentena
    FROM cuarentena_enriquecida
    GROUP BY codigo_ine_depto
)
SELECT
    COALESCE(m.codigo_ine_depto, q.codigo_ine_depto) AS codigo_ine_depto,
    COALESCE(m.departamento, q.departamento, 'Sin asignación territorial') AS departamento,
    COALESCE(m.estaciones, 0) AS estaciones,
    COALESCE(m.registros_procesados, 0) AS registros_procesados,
    COALESCE(m.registros_validos, 0) AS registros_validos,
    COALESCE(m.registros_insuficientes, 0) AS registros_insuficientes,
    COALESCE(q.registros_cuarentena, 0) AS registros_cuarentena,
    COALESCE(m.registros_procesados, 0) + COALESCE(q.registros_cuarentena, 0) AS registros_brutos_totales,
    m.ica_promedio_valido,
    m.ica_maximo_valido,
    m.fecha_inicio,
    m.fecha_fin
FROM mediciones_depto AS m
FULL OUTER JOIN cuarentena_depto AS q
    ON m.codigo_ine_depto = q.codigo_ine_depto
ORDER BY codigo_ine_depto;
```
