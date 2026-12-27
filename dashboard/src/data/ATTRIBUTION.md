# Atribución cartográfica

## `bolivia-departamentos.geojson`

- **Contenido**: Límites departamentales (ADM1, 9 departamentos) del Estado Plurinacional de Bolivia (`codigo_ine` `"01"`..`"09"`).
- **Fuente primaria**: GeoBolivia, derivado de la capa oficial ADM3 (`https://geo.gob.bo/geonetwork/srv/spa/catalog.search#/metadata/aeeb85a9-23df-48d4-a4e5-dd19e8b206db`).
- **Distribución consultada**: geoBoundaries `gbOpen/BOL/ADM1` (`BOL-ADM1-26024454`, versión simplificada `geoBoundaries-BOL-ADM1_simplified.geojson`, `buildDate: Nov 02, 2026`).
- **Licencia**: Dominio Público (`Public Domain; "free use and access to information"`).
- **Procesamiento local (offline-first)**:
  - Simplificación geométrica Douglas-Peucker (`eps = 0.012°`) y redondeo a 4 decimales (`~11 m`), descartando polígonos/islotes residuales con área `< 1e-3 deg²` (`53.2 KB`, `2,611` vértices).
  - Reorientación uniforme de anillos exteriores en sentido horario (`d3-geo` spherical winding order) para garantizar renderizado correcto con `@observablehq/plot` / `d3-geo` sin inversión hemisférica.
  - Enriquecimiento de propiedades con código oficial INE (`codigo_ine`), nombre en español (`departamento`), `sigla` y `capital`.
