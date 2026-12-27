# Bitácora del paquete `calidad-aire-bo`

## 2026-12-27

- Construcción inicial del paquete abierto ODKN v0.4 / OKF v0.3 (`did:web:datos.bo:calidad-aire-bo`) en estado `draft` y clasificación `TLP:CLEAR`.
- Incorporación de distribuciones reconciliadas UTF-8 sin BOM y saltos LF desde `data/processed/`: `32,826` mediciones (`32,029` válidas + `797` con bandera `registros_insuficientes`), `16` estaciones canónicas y `9` registros en cuarentena explícita (`2014-03-19` a `2026-06-25`).
- Publicación de contratos Plane 0 (`datapackage/2.0`, `tableschema/2.0`, `odcs/3.0.2`), clasificaciones (`niveles_ica`, `banderas_calidad`, `redes_monitoreo`), correspondencias XKOS hacia `datos-bo/ine-dpa` y redes crudas, 8 variables *Contract-First*, 3 reglas de calidad y 2 cómputos reproducibles en DuckDB.
- Generación de descriptores de acceso Plane 2 (`.odkn/access/` v0.4), sugerencias de gobernanza (`.odkn/policy/` v0.3) y perfiles locales de deriva (`.odkn/drift/`).
