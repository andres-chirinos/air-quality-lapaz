# Cómputos sancionados (DuckDB)

Consultas analíticas reproducibles sobre las distribuciones CSV locales del paquete, aplicando `all_varchar=true` para preservar ceros iniciales de códigos INE-DPA, `LEFT JOIN` para no descartar cubetas `1:0` y filtrado estricto `es_valido = 'true'` en las métricas de ICA.

- [Resumen Nacional y Departamental de Calidad del Aire](resumen_nacional_departamental.md)
- [Series por Estación, Cadencia y Estacionalidad Mensual](series_estaciones_y_estacionalidad.md)
