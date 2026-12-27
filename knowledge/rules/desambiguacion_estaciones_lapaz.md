---
type: Rule
title: Desambiguación Geográfica de Estaciones de La Paz
description: Separa las tres estaciones paceñas que comparten la etiqueta cruda LA PAZ mediante coordenadas
  WGS84 y red institucional.
tags:
- rule
- desambiguacion
- la-paz
- estaciones
- TLP:CLEAR
status: draft
generated:
  by: antigravity/calidad-aire-bo-odkn-builder-0.1
  at: "2026-12-27T01:02:40Z"
sources:
- id: ds_estaciones
  title: Catálogo Canónico de Estaciones de Monitoreo de Calidad del Aire
  resource: /datasets/estaciones_calidad_aire.md
x-odkn:
  relations:
  - predicate: skos:related
    path: /datasets/estaciones_calidad_aire.md
  - predicate: skos:related
    path: /crosswalks/municipios_a_ine_dpa.md
---

# Desambiguación Geográfica de Estaciones de La Paz

## Problema detectado

En las fuentes históricas consolidadas, tres estaciones físicas distintas ubicadas dentro del municipio de Nuestra Señora de La Paz (`020101`) compartían exactamente la misma etiqueta `lugar_nombre_crudo = "LA PAZ"`, lo cual mezclaba series horarias municipales con series diarias nacionales de SIARH.

## Regla de asignación canónica

Cada registro con `lugar_nombre_crudo = "LA PAZ"` se clasifica por cercanía geográfica a las coordenadas de referencia y por su red institucional[^ds_estaciones]:

1. **`lpz_garaje_municipal`** (*La Paz · Garaje Municipal*): latitud `-16.4977984`, longitud `-68.1336858`, red `gamlp_lapaz`, frecuencia `horaria`.
2. **`lpz_hospital_los_pinos`** (*La Paz · Hospital Los Pinos*): latitud `-16.5424872`, longitud `-68.0716009`, red `gamlp_lapaz`, frecuencia `horaria`.
3. **`lpz_siarh_cota_cota`** (*La Paz · Red MoniCA SIARH*): latitud `-16.544536`, longitud `-68.018835`, red `monica_siarh_mmaya`, frecuencia `diaria`.

## Impacto auditado

- `24,391` mediciones de La Paz fueron desambiguadas hacia sus identificadores canónicos conservando intacta la columna `lugar_nombre_crudo = "LA PAZ"`.
