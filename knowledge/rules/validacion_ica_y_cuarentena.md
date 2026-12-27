---
type: Rule
title: Validación de Rango ICA y Cuarentena sin Descartes Silenciosos
description: Define las fronteras numéricas del ICA (0, 500], la validación temporal y el enrutamiento
  obligatorio hacia mediciones_cuarentena.
tags:
- rule
- cuarentena
- calidad-datos
- ica
- TLP:CLEAR
status: draft
generated:
  by: antigravity/calidad-aire-bo-odkn-builder-0.1
  at: "2026-12-27T01:02:40Z"
sources:
- id: ds_cuarentena
  title: Mediciones de Calidad del Aire en Cuarentena
  resource: /datasets/mediciones_cuarentena.md
- id: cls_banderas
  title: Banderas de Calidad y Motivos de Cuarentena
  resource: /classifications/banderas_calidad.md
x-odkn:
  relations:
  - predicate: skos:related
    path: /datasets/mediciones_calidad_aire.md
  - predicate: skos:related
    path: /datasets/mediciones_cuarentena.md
  - predicate: skos:related
    path: /classifications/niveles_ica.md
  - predicate: skos:related
    path: /classifications/banderas_calidad.md
  - predicate: skos:related
    path: /crosswalks/departamentos_a_ine_dpa.md
  - predicate: skos:related
    path: /crosswalks/municipios_a_ine_dpa.md
---

# Validación de Rango ICA y Cuarentena sin Descartes Silenciosos

## Regla normativa

Ningún registro de calidad del aire puede eliminarse silenciosamente durante la ingesta o reconciliación. Cada fila bruta debe cumplir simultáneamente:

1. **Marca temporal válida**: `fecha_hora_registro` debe interpretarse como fecha/hora ISO-8601 válida; en caso contrario se deriva a cuarentena con `motivo_cuarentena = fecha_invalida_o_nula`[^cls_banderas].
2. **Valor ICA numérico finito**: `valor_ica` debe ser un número finito interpretable; en caso contrario recibe `valor_ica_no_numerico`.
3. **Dominio sanitario `(0, 500]`**:
   - Si `valor_ica <= 0`, la fila se enruta a [Mediciones en Cuarentena](../datasets/mediciones_cuarentena.md)[^ds_cuarentena] con motivo `valor_ica_no_positivo`.
   - Si `valor_ica > 500`, la fila se enruta a cuarentena con motivo `valor_ica_mayor_500`.
4. **Asignación territorial explícita**: cada estación se vincula a `datos-bo/ine-dpa` (`01`–`09` y `DDPPMM`). Si en futuras cargas apareciera un registro sin asignación departamental, la fila `1:0` (`SIN_ASIGNACION_TERRITORIAL`) en [Departamentos a INE-DPA](../crosswalks/departamentos_a_ine_dpa.md) impide descartarlo en uniones analíticas.

## Resultado verificado en la instantánea actual

- **Contabilidad total**: `32,835` registros brutos = `32,826` en serie principal + `9` en cuarentena (`0` descartes silenciosos).
- **Desglose de cuarentena**: `4` por `valor_ica_no_positivo`, `5` por `valor_ica_mayor_500`, `0` por `valor_ica_no_numerico` y `0` por `fecha_invalida_o_nula`.
