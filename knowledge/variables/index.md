# Variables del paquete (Contract-First)

Este índice vincula los campos declarados en los contratos Plane 0 con sus conceptos semánticos locales y sus clasificaciones o estándares externos.

## Schema Index

| Resource | Column | Type | Local Variable | Relation |
| :--- | :--- | :--- | :--- | :--- |
| `banderas_calidad` | `ambito` | `string` | — | — |
| `banderas_calidad` | `code` | `string` | — | — |
| `banderas_calidad` | `incluido_en_metricas` | `boolean` | — | — |
| `banderas_calidad` | `label` | `string` | — | — |
| `banderas_calidad` | `notes` | `string` | — | — |
| `banderas_calidad` | `parent_code` | `string` | — | — |
| `banderas_calidad` | `valid_from` | `date` | — | — |
| `banderas_calidad` | `valid_to` | `date` | — | — |
| `departamentos_a_ine_dpa` | `cardinality` | `string` | — | — |
| `departamentos_a_ine_dpa` | `notes` | `string` | — | — |
| `departamentos_a_ine_dpa` | `rule_ref` | `string` | — | — |
| `departamentos_a_ine_dpa` | `source_code` | `string` | — | — |
| `departamentos_a_ine_dpa` | `target_code` | `string` | — | — |
| `departamentos_a_ine_dpa` | `target_label` | `string` | — | — |
| `departamentos_a_ine_dpa` | `valid_from` | `date` | — | — |
| `departamentos_a_ine_dpa` | `valid_to` | `date` | — | — |
| `estaciones_calidad_aire` | `ciudad` | `string` | — | — |
| `estaciones_calidad_aire` | `codigo_ine_depto` | `string` | — | — |
| `estaciones_calidad_aire` | `codigo_ine_muni` | `string` | — | — |
| `estaciones_calidad_aire` | `departamento` | `string` | — | — |
| `estaciones_calidad_aire` | `estacion_id` | `string` | — | — |
| `estaciones_calidad_aire` | `estacion_nombre` | `string` | — | — |
| `estaciones_calidad_aire` | `fecha_fin` | `date` | — | — |
| `estaciones_calidad_aire` | `fecha_inicio` | `date` | — | — |
| `estaciones_calidad_aire` | `frecuencia_medicion` | `string` | — | — |
| `estaciones_calidad_aire` | `fuente` | `string` | — | — |
| `estaciones_calidad_aire` | `fuente_codigo` | `string` | — | — |
| `estaciones_calidad_aire` | `ica_maximo_valido` | `number` | — | — |
| `estaciones_calidad_aire` | `ica_promedio_valido` | `number` | — | — |
| `estaciones_calidad_aire` | `latitude` | `number` | — | — |
| `estaciones_calidad_aire` | `longitude` | `number` | — | — |
| `estaciones_calidad_aire` | `lugar_nombre_crudo` | `string` | — | — |
| `estaciones_calidad_aire` | `registros_cuarentena` | `integer` | — | — |
| `estaciones_calidad_aire` | `registros_insuficientes` | `integer` | — | — |
| `estaciones_calidad_aire` | `registros_totales` | `integer` | — | — |
| `estaciones_calidad_aire` | `registros_validos` | `integer` | — | — |
| `estaciones_calidad_aire` | `tiene_hora` | `boolean` | — | — |
| `fuentes_crudas_a_redes` | `cardinality` | `string` | — | — |
| `fuentes_crudas_a_redes` | `notes` | `string` | — | — |
| `fuentes_crudas_a_redes` | `rule_ref` | `string` | — | — |
| `fuentes_crudas_a_redes` | `source_code` | `string` | — | — |
| `fuentes_crudas_a_redes` | `target_code` | `string` | — | — |
| `fuentes_crudas_a_redes` | `target_label` | `string` | — | — |
| `fuentes_crudas_a_redes` | `valid_from` | `date` | — | — |
| `fuentes_crudas_a_redes` | `valid_to` | `date` | — | — |
| `mediciones_calidad_aire` | `anio` | `integer` | — | — |
| `mediciones_calidad_aire` | `calidad_bandera` | `string` | [calidad_bandera.md](calidad_bandera.md) | `dct:conformsTo` -> `/classifications/banderas_calidad.md`; `skos:exactMatch` -> `/classifications/banderas_calidad.md` |
| `mediciones_calidad_aire` | `ciudad` | `string` | — | — |
| `mediciones_calidad_aire` | `codigo_ine_depto` | `string` | [codigo_ine_depto.md](codigo_ine_depto.md) | `dct:conformsTo` -> `ine-dpa:departamentos`; `skos:exactMatch` -> `ine-dpa:departamentos` |
| `mediciones_calidad_aire` | `codigo_ine_muni` | `string` | [codigo_ine_muni.md](codigo_ine_muni.md) | `dct:conformsTo` -> `ine-dpa:municipios`; `skos:exactMatch` -> `ine-dpa:municipios` |
| `mediciones_calidad_aire` | `departamento` | `string` | — | — |
| `mediciones_calidad_aire` | `es_valido` | `boolean` | — | — |
| `mediciones_calidad_aire` | `estacion_id` | `string` | [estacion_id.md](estacion_id.md) | — |
| `mediciones_calidad_aire` | `estacion_nombre` | `string` | — | — |
| `mediciones_calidad_aire` | `fecha` | `date` | — | — |
| `mediciones_calidad_aire` | `fecha_hora_registro` | `datetime (date-time)` | [fecha_hora_registro.md](fecha_hora_registro.md) | — |
| `mediciones_calidad_aire` | `frecuencia_medicion` | `string` | — | — |
| `mediciones_calidad_aire` | `fuente` | `string` | — | — |
| `mediciones_calidad_aire` | `fuente_codigo` | `string` | [fuente_codigo.md](fuente_codigo.md) | `dct:conformsTo` -> `/classifications/redes_monitoreo.md`; `skos:exactMatch` -> `/classifications/redes_monitoreo.md` |
| `mediciones_calidad_aire` | `fuente_cruda` | `string` | — | — |
| `mediciones_calidad_aire` | `hora` | `integer` | — | — |
| `mediciones_calidad_aire` | `latitude` | `number` | — | — |
| `mediciones_calidad_aire` | `longitude` | `number` | — | — |
| `mediciones_calidad_aire` | `lugar_nombre_crudo` | `string` | — | — |
| `mediciones_calidad_aire` | `mes` | `integer` | — | — |
| `mediciones_calidad_aire` | `nivel_ica` | `string` | — | — |
| `mediciones_calidad_aire` | `nivel_ica_codigo` | `string` | [nivel_ica_codigo.md](nivel_ica_codigo.md) | `dct:conformsTo` -> `/classifications/niveles_ica.md`; `skos:exactMatch` -> `/classifications/niveles_ica.md` |
| `mediciones_calidad_aire` | `observaciones` | `string` | — | — |
| `mediciones_calidad_aire` | `registro_id` | `string` | — | — |
| `mediciones_calidad_aire` | `tiene_hora` | `boolean` | — | — |
| `mediciones_calidad_aire` | `valor_ica` | `number` | [valor_ica.md](valor_ica.md) | — |
| `mediciones_cuarentena` | `ciudad` | `string` | — | — |
| `mediciones_cuarentena` | `codigo_ine_depto` | `string` | — | — |
| `mediciones_cuarentena` | `codigo_ine_muni` | `string` | — | — |
| `mediciones_cuarentena` | `cuarentena_id` | `string` | — | — |
| `mediciones_cuarentena` | `departamento` | `string` | — | — |
| `mediciones_cuarentena` | `estacion_id` | `string` | — | — |
| `mediciones_cuarentena` | `estacion_nombre` | `string` | — | — |
| `mediciones_cuarentena` | `fecha_hora_registro_crudo` | `string` | — | — |
| `mediciones_cuarentena` | `fuente` | `string` | — | — |
| `mediciones_cuarentena` | `fuente_codigo` | `string` | — | — |
| `mediciones_cuarentena` | `fuente_cruda` | `string` | — | — |
| `mediciones_cuarentena` | `latitude` | `number` | — | — |
| `mediciones_cuarentena` | `longitude` | `number` | — | — |
| `mediciones_cuarentena` | `lugar_nombre_crudo` | `string` | — | — |
| `mediciones_cuarentena` | `motivo_cuarentena` | `string` | — | — |
| `mediciones_cuarentena` | `observaciones` | `string` | — | — |
| `mediciones_cuarentena` | `regla_ref` | `string` | — | — |
| `mediciones_cuarentena` | `valor_ica_crudo` | `string` | — | — |
| `municipios_a_ine_dpa` | `cardinality` | `string` | — | — |
| `municipios_a_ine_dpa` | `notes` | `string` | — | — |
| `municipios_a_ine_dpa` | `rule_ref` | `string` | — | — |
| `municipios_a_ine_dpa` | `source_code` | `string` | — | — |
| `municipios_a_ine_dpa` | `target_code` | `string` | — | — |
| `municipios_a_ine_dpa` | `target_label` | `string` | — | — |
| `municipios_a_ine_dpa` | `valid_from` | `date` | — | — |
| `municipios_a_ine_dpa` | `valid_to` | `date` | — | — |
| `niveles_ica` | `code` | `string` | — | — |
| `niveles_ica` | `color_hex` | `string` | — | — |
| `niveles_ica` | `color_ink_hex` | `string` | — | — |
| `niveles_ica` | `color_soft_hex` | `string` | — | — |
| `niveles_ica` | `ica_max` | `integer` | — | — |
| `niveles_ica` | `ica_min` | `integer` | — | — |
| `niveles_ica` | `label` | `string` | — | — |
| `niveles_ica` | `notes` | `string` | — | — |
| `niveles_ica` | `parent_code` | `string` | — | — |
| `niveles_ica` | `valid_from` | `date` | — | — |
| `niveles_ica` | `valid_to` | `date` | — | — |
| `redes_monitoreo` | `code` | `string` | — | — |
| `redes_monitoreo` | `frecuencia_medicion` | `string` | — | — |
| `redes_monitoreo` | `institucion` | `string` | — | — |
| `redes_monitoreo` | `label` | `string` | — | — |
| `redes_monitoreo` | `notes` | `string` | — | — |
| `redes_monitoreo` | `parent_code` | `string` | — | — |
| `redes_monitoreo` | `portal_uri` | `string` | — | — |
| `redes_monitoreo` | `valid_from` | `date` | — | — |
| `redes_monitoreo` | `valid_to` | `date` | — | — |
