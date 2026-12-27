---
type: Rule
title: Normalización de Fuentes Crudas y Marcado de Registros Insuficientes
description: Repara la errata histórica de SIARH preservando fuente_cruda y marca sin eliminar las filas
  con registros insuficientes.
tags:
- rule
- normalizacion
- calidad-datos
- fuentes
- TLP:CLEAR
status: draft
generated:
  by: antigravity/calidad-aire-bo-odkn-builder-0.1
  at: "2026-12-27T01:02:40Z"
sources:
- id: cw_fuentes
  title: Correspondencia de Fuentes Crudas a Redes de Monitoreo
  resource: /crosswalks/fuentes_crudas_a_redes.md
- id: cls_banderas
  title: Banderas de Calidad y Motivos de Cuarentena
  resource: /classifications/banderas_calidad.md
x-odkn:
  relations:
  - predicate: skos:related
    path: /crosswalks/fuentes_crudas_a_redes.md
  - predicate: skos:related
    path: /classifications/redes_monitoreo.md
  - predicate: skos:related
    path: /classifications/banderas_calidad.md
---

# Normalización de Fuentes Crudas y Marcado de Registros Insuficientes

## 1. Normalización de etiquetas de red (`fuente_cruda` → `fuente_codigo`)

Las exportaciones de SIARH MMAyA presentan históricamente la errata ortográfica `"Ambienta"` y un espacio final en la cadena literal de fuente. Durante la reconciliación:

- Se conserva la cadena exacta en `fuente_cruda` para auditoría completa.
- Se asigna `fuente_codigo = "monica_siarh_mmaya"` y la denominación institucional limpia `"Sistema de Información Ambiental y de Recursos Hídricos — MMAyA"` mediante [Correspondencia de Fuentes Crudas a Redes](../crosswalks/fuentes_crudas_a_redes.md)[^cw_fuentes].
- Total de filas reparadas en la instantánea actual: `8,716`.

## 2. Marcado de filas con registros insuficientes

Cuando la columna `observaciones` contiene el aviso operativo `"NO EXISTE LA CANTIDAD SUFICIENTE DE REGISTROS VALIDOS"`:

- La fila **permanece** en [Mediciones de Calidad del Aire](../datasets/mediciones_calidad_aire.md) para no ocultar brechas de monitoreo.
- Se marca con `calidad_bandera = "registros_insuficientes"` y `es_valido = false` conforme a [Banderas de Calidad](../classifications/banderas_calidad.md)[^cls_banderas].
- Total de filas marcadas en la instantánea actual: `797` (concentradas en `lpz_hospital_los_pinos`), excluidas por defecto de los agregados analíticos y paneles públicos.
