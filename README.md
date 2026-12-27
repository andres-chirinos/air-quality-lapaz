# Calidad del Aire en Bolivia (`calidad-aire-bo`)

Paquete de conocimiento abierto **ODKN v0.4 / OKF v0.3** (`did:web:datos.bo:calidad-aire-bo`) y explorador editorial web **Aire Bolivia** sobre mediciones históricas y continuas del **Índice de Calidad del Aire (ICA)** en Bolivia.

## Alcance temático

Este repositorio consolida, reconcilia y publica exclusivamente datos de **calidad del aire** provenientes de tres redes públicas bolivianas:

| Red (`fuente_codigo`) | Institución | Frecuencia | Cobertura |
|---|---|---|---|
| `gamlp_lapaz` | Gobierno Autónomo Municipal de La Paz (GAMLP) | Horaria (`tiene_hora = true`) | 2 estaciones en La Paz (`lpz_garaje_municipal`, `lpz_hospital_los_pinos`) |
| `monica_siarh_mmaya` | Red MoniCA / SIARH — Ministerio de Medio Ambiente y Agua (MMAyA) | Diaria (`tiene_hora = false`) | 12 estaciones en 12 ciudades de los 9 departamentos |
| `monica_potosi` | Red MoniCA Potosí (`ica50`) | Diaria (`tiene_hora = false`) | 2 estaciones en Potosí (`potosi_normal_avaroa`, `potosi_uatf`) |

- **Cobertura consolidada**: **16 estaciones canónicas**, **12 ciudades**, los **9 departamentos** de Bolivia enlazados a `datos-bo/ine-dpa` (`01`–`09` y códigos municipales `DDPPMM`) y horizonte temporal **`2014-03-19` a `2026-06-25`**.
- **Exclusión explícita de fuentes ajenas a calidad del aire**: los scripts heredados de **SENAMHI** (`scripts/senamhi_*.py`) y **Observatorio San Calixto** (`scripts/obs_san_calixto_extract.py`) se conservan intactos únicamente para no romper el flujo heredado de `.github/workflows/pipeline.yml` en el runner `self-hosted`, pero quedan **estrictamente excluidos** de `data/processed/`, del paquete ODKN (`knowledge/`) y del explorador editorial (`dashboard/`).

---

## Reconciliación y calidad de datos (cero descartes silenciosos)

El flujo de reconciliación (`src/air_quality_bo/reconcile.py`) garantiza contabilidad exacta sin descartes silenciosos (`data/processed/reconciliation_report.json`):

- **Registros brutos ingresados**: `32,835` (`30,284` del histórico consolidado + `2,551` de Red MoniCA Potosí).
- **Registros en serie principal (`mediciones_calidad_aire`)**: `32,826` filas:
  - **`32,029` registros válidos** (`calidad_bandera = "valido"`, `es_valido = true`), utilizados por defecto en promedios, máximos y visualizaciones.
  - **`797` registros marcados como `registros_insuficientes`** (`es_valido = false`), preservados por transparencia cuando la estación reporta `"NO EXISTE LA CANTIDAD SUFICIENTE DE REGISTROS VALIDOS"` y excluidos por defecto de los agregados.
- **Registros en cuarentena explícita (`mediciones_cuarentena`)**: `9` filas atípicas de Red MoniCA Potosí (`4` con `valor_ica <= 0` y `5` con `valor_ica > 500`), documentadas con `motivo_cuarentena` y `regla_ref = /rules/validacion_ica_y_cuarentena.md`.
- **Descartes silenciosos**: `0` (`32,835 == 32,029 + 797 + 9`).
- **Reparaciones trazables**:
  - `8,716` normalizaciones de la errata histórica y espacio final en `fuente_cruda` de SIARH MMAyA (`"Ambienta y"` → `"Ambiental y"`), conservando intacta `fuente_cruda`.
  - `24,391` desambiguaciones de estaciones en La Paz (`lugar_nombre_crudo = "LA PAZ"`) hacia `lpz_garaje_municipal`, `lpz_hospital_los_pinos` y `lpz_siarh_cota_cota`.
- **Higiene y paridad**: todos los CSV se escriben en **UTF-8 sin BOM** y terminaciones **LF (`\n`)**, con paridad verificada entre CSV y Parquet (`data/processed/` y `data/consolidated/`).

---

## Estructura del repositorio

```text
air-quality-lapaz/
├── pyproject.toml                   # Entorno Python >=3.12 gestionado con uv (odkn v0.5.0 fijado)
├── .gitattributes                   # * text=auto eol=lf
├── src/air_quality_bo/
│   ├── acquire.py                   # Recuperación de snapshots históricos, Potosí e INE-DPA
│   ├── reconcile.py                 # Reconciliación sin descartes silenciosos y cuarentena
│   └── build_odkn.py                # Generador determinista del paquete ODKN v0.4 / OKF v0.3
├── scripts/
│   ├── merge_datasets.py            # Consolidación con lista blanca exclusiva de calidad del aire
│   ├── validate_okf.py              # Validador estricto OKF v0.3 (andres-chirinos/odkn)
│   ├── sync_dashboard_data.py       # Sincronización solo-lectura hacia dashboard/public/data/
│   └── *_extract.py / upload_kaggle.py
├── data/
│   ├── raw/                         # Snapshots crudos + manifest.json
│   ├── reference/ine_dpa/           # Tablas oficiales datos-bo/ine-dpa (departamentos y municipios)
│   ├── processed/                   # mediciones, estaciones, cuarentena (CSV+Parquet) + reporte
│   └── consolidated/                # air_quality_consolidated.{csv,parquet} (compatibilidad Kaggle)
├── knowledge/                       # Paquete ODKN v0.4 / OKF v0.3 (id: calidad-aire-bo)
│   ├── index.md, log.md             # Raíz OKF v0.3 (status: draft, TLP:CLEAR, sin verified[])
│   ├── datasets/                    # Plane 0 (datapackage, schema.json, odcs.yaml, CSV) + Plane 1
│   ├── classifications/             # niveles_ica, banderas_calidad, redes_monitoreo
│   ├── crosswalks/                  # XKOS a ine-dpa:departamentos, ine-dpa:municipios y redes
│   ├── variables/                   # 8 variables Contract-First + index.md generado por odkn
│   ├── rules/                       # Reglas de validación, desambiguación y normalización
│   ├── computations/                # Cómputos reproducibles en DuckDB (Attested Computation)
│   └── .odkn/{access,policy,drift}/ # Plane 2 (access v0.4, policy v0.3, drift profiles)
├── dashboard/                       # Explorador editorial web Astro 5 + Observable JS ("Aire Bolivia")
└── tests/                           # Pruebas de reconciliación, validación ODKN y Playwright
```

---

## Guía rápida (Quickstart)

### 1. Instalar dependencias Python (`uv`)

```bash
uv sync
```

### 2. Adquisición y reconciliación de datos

```bash
# Recuperar snapshots crudos y referencias INE-DPA (si se requiere refrescar)
uv run python -m air_quality_bo.acquire

# Ejecutar reconciliación sin descartes silenciosos y tabla de cuarentena
uv run python -m air_quality_bo.reconcile
```

### 3. Construir el paquete ODKN v0.4 / OKF v0.3 (`knowledge/`)

```bash
uv run python -m air_quality_bo.build_odkn
```

El constructor copia las distribuciones verificando paridad SHA-256, genera los contratos Plane 0 (`datapackage.yaml`, `*.schema.json`, `*.odcs.yaml`), conceptos Plane 1, descriptores Plane 2 (`.odkn/access/` y `.odkn/policy/`) y ejecuta `odkn schema-index` y `odkn profile`.

### 4. Ejecutar las 5 compuertas estrictas de validación ODKN / OKF

```bash
# 1. Validación estricta OKF v0.3 (0 errors, 0 warnings)
uv run python scripts/validate_okf.py --strict knowledge

# 2. Validación estricta ODKN + Crosswalks XKOS + bindings de Variables (salida exacta: [])
uv run odkn validate --check-crosswalk --strict --json knowledge

# 3. Verificación determinista del índice Contract-First (variables/index.md)
uv run odkn schema-index --check knowledge

# 4. Empaquetado portable (.tar.gz) y verificación offline fail-closed
tmpd=$(mktemp -d)
uv run odkn pack knowledge -o "$tmpd/calidad-aire-bo.tar.gz"
uv run odkn verify --all --min-trust discovery --no-default-trust-config "$tmpd/calidad-aire-bo.tar.gz"
rm -rf "$tmpd"

# 5. Servidor MCP local 100% offline sobre stdio (JSON-RPC 2.0)
uv run odkn mcp serve --bundle knowledge --min-trust discovery --no-default-trust-config
```

### 5. Ejecutar pruebas automatizadas

```bash
uv run pytest tests/test_reconciliation.py tests/test_odkn_bundle.py -v
```

### 6. Explorador editorial web (`dashboard/`)

```bash
# Sincronizar datos en modo solo-lectura hacia dashboard/public/data/ (ignorado por Git)
uv run python scripts/sync_dashboard_data.py

# Instalar dependencias web, compilar y previsualizar localmente
cd dashboard
npm ci
BASE_PATH=/air-quality-lapaz/ npm run build
npm run preview
```

---

## Publicación (GitHub Pages)

El flujo `.github/workflows/deploy-pages.yml` publica conjuntamente el explorador editorial estático y una copia estática del paquete ODKN bajo el dominio publicado:

- **Explorador editorial (*Aire Bolivia*)**: `https://www.andreschirinos.com/air-quality-lapaz/`
- **Copia estática del paquete ODKN (`knowledge/`)**: `https://www.andreschirinos.com/air-quality-lapaz/knowledge/`
- **Identidad federada (`datos.bo`)**: `did:web:datos.bo:calidad-aire-bo` (`base_uri: https://datos.bo/bundles/calidad-aire-bo/`)

---

## Registro en `andres-chirinos/datos-bo/bundles.yaml`

Bloque YAML listo para incorporar bajo `external:` en `andres-chirinos/datos-bo/bundles.yaml` (`schema_version: 1`). El campo `sha` está fijado actualmente al commit `data(knowledge)` de esta rama (`a3023a8242b554201b6b5646cd9662c01208ce31`) y debe actualizarse al SHA definitivo del commit de merge una vez integrado en `main`:

```yaml
  - id: calidad-aire-bo
    title: Calidad del Aire en Bolivia — Índice de Calidad del Aire (ICA)
    repo: https://github.com/andres-chirinos/air-quality-lapaz.git
    sha: "a3023a8242b554201b6b5646cd9662c01208ce31"
    subpath: knowledge
    status: active
    max_size_mb: 50
    attributions:
      - name: Red MoniCA / SIARH — Ministerio de Medio Ambiente y Agua (MMAyA)
        role: publisher
        uri: https://monica.siarh.gob.bo/
      - name: Gobierno Autónomo Municipal de La Paz (GAMLP)
        role: publisher
        uri: https://lapaz.bo/
      - name: Red MoniCA Potosí
        role: publisher
        uri: http://redmonica.potosi.bo/
      - name: Andres Chirinos
        role: curator
        uri: https://github.com/andres-chirinos/air-quality-lapaz
    notes: >-
      Paquete ODKN v0.4 / OKF v0.3 de mediciones del Índice de Calidad del Aire (ICA)
      en Bolivia (GAMLP La Paz, Red MoniCA / SIARH MMAyA y Red MoniCA Potosí; 12 ciudades
      en los 9 departamentos, 2014–2026) con contratos Frictionless/ODCS, crosswalks XKOS
      a ine-dpa y reconciliación/cuarentena explícita (did:web:datos.bo:calidad-aire-bo;
      base_uri: https://datos.bo/bundles/calidad-aire-bo/).
```

---

## Licencia

- Código fuente del repositorio: ver [LICENSE](LICENSE).
- Paquete de conocimiento abierto (`knowledge/`): **CC-BY-4.0**, clasificación **TLP:CLEAR**, estado inicial **`draft`** pendiente de revisión y firma humana (`verified[]` omitido en contenido generado automáticamente).