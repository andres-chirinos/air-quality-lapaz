---
type: Variable
title: Código Departamental INE-DPA (codigo_ine_depto)
description: Código oficial INE-DPA de 2 dígitos con cero inicial (01 a 09) para el departamento boliviano.
resource: /datasets/datapackage.yaml#mediciones_calidad_aire/codigo_ine_depto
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
    ref: ine-dpa:departamentos
  - predicate: skos:exactMatch
    ref: ine-dpa:departamentos
  - predicate: skos:related
    path: /crosswalks/departamentos_a_ine_dpa.md
---

# Código Departamental INE-DPA (`codigo_ine_depto`)

Clave territorial estandarizada de dos dígitos (`01` Chuquisaca a `09` Pando) conforme a `ine-dpa:departamentos`[^dp_datasets]. Permite uniones federadas estrictas (`skos:exactMatch`) con cualquier paquete de `datos.bo`.

## Recomendación de lectura

Al consultar el CSV desde motores analíticos como DuckDB, utilice `all_varchar=true` o tipado explícito `VARCHAR` para evitar la pérdida de ceros iniciales. Ver [Correspondencia de Departamentos a INE-DPA](../crosswalks/departamentos_a_ine_dpa.md).
