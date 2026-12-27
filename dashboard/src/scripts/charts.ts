/**
 * Offline-first cartography (Bolivia ADM1 SVG choropleth + station markers via d3-geo + d3)
 * and editorial Observable Plot charts using the WCAG-verified 6-level matte ICA palette.
 */

import boliviaGeoJsonRaw from '../data/bolivia-departamentos.geojson?raw';
import { Plot, d3, d3Geo } from './ojs';
import { ICA_PALETTE, classifyIcaLevel, fmtDec, fmtInt, fmtPct } from './ui';

export interface DeptAggregate {
  codigo_ine: string;
  sigla: string;
  departamento: string;
  registros: number;
  estaciones: number;
  ciudades: number;
  ica_promedio: number;
  ica_mediana?: number;
  ica_p95?: number;
  ica_maximo: number;
  nivel_codigo: string;
  nivel: string;
  periodo: string;
}

export interface StationMarker {
  id: string;
  nombre: string;
  ciudad: string;
  departamento: string;
  codigo_ine: string;
  lat: number | null;
  lon: number | null;
  red: string;
  frecuencia: string;
  registros: number;
  ica_promedio: number;
  ica_maximo: number;
  nivel_codigo: string;
  nivel: string;
}

export interface LevelDatum {
  codigo: string;
  etiqueta: string;
  etiqueta_corta: string;
  rango: string;
  registros: number;
  porcentaje: number;
}

export interface MonthlyTrendDatum {
  mes: string;
  fecha: string;
  ica_promedio: number;
  ica_p95: number;
  ica_maximo: number;
  registros: number;
  estaciones: number;
  nivel_codigo: string;
  nivel: string;
}

export interface DailyPoint {
  f: string;
  p: number;
  x: number;
  n: number;
}

export interface DiurnalPoint {
  hora: number;
  etiqueta: string;
  promedio: number | null;
  p25: number | null;
  mediana: number | null;
  p75: number | null;
  registros: number;
}

export interface SeasonalityPoint {
  mes: number;
  etiqueta: string;
  promedio: number | null;
  p25: number | null;
  mediana: number | null;
  p75: number | null;
  maximo: number | null;
  registros: number;
}

interface GeoFeature {
  type: 'Feature';
  id: string;
  properties: {
    codigo_ine: string;
    departamento: string;
    sigla: string;
    capital: string;
  };
  geometry: d3Geo.GeoPermissibleObjects;
}

interface GeoFeatureCollection {
  type: 'FeatureCollection';
  features: GeoFeature[];
}

let cachedGeo: GeoFeatureCollection | null = null;
export function getBoliviaGeo(): GeoFeatureCollection {
  if (!cachedGeo) {
    cachedGeo = JSON.parse(boliviaGeoJsonRaw) as GeoFeatureCollection;
  }
  return cachedGeo;
}

const ICA_THRESHOLDS = [
  { y: 50, color: '#4F7A65', label: '50 · Buena' },
  { y: 100, color: '#A68F32', label: '100 · Moderada' },
  { y: 150, color: '#C27D2C', label: '150 · Sensible' },
  { y: 200, color: '#B84A39', label: '200 · Dañina' },
  { y: 300, color: '#7A4E73', label: '300 · Muy dañina' },
];

export interface BoliviaMapOptions {
  width: number;
  departments: DeptAggregate[];
  stations?: StationMarker[];
  selectedDepto?: string | null;
  onSelectDepto?: (code: string, dept: DeptAggregate | undefined) => void;
  onSelectStation?: (station: StationMarker) => void;
  onHover?: (text: string) => void;
  ariaLabel?: string;
}

/**
 * Renders the 100% offline Bolivia ADM1 SVG choropleth (9 departments)
 * with optional station point markers, WCAG AA contrasting labels, and keyboard navigation.
 */
export function renderBoliviaMapSvg(opts: BoliviaMapOptions): SVGSVGElement {
  const fc = getBoliviaGeo();
  const width = Math.max(260, Math.min(opts.width, 640));
  const height = Math.round(width * 1.04);

  const deptByCode = new Map<string, DeptAggregate>();
  for (const d of opts.departments) {
    deptByCode.set(d.codigo_ine.padStart(2, '0'), d);
  }

  const projection = d3Geo.geoMercator().fitExtent(
    [
      [16, 16],
      [width - 16, height - 16],
    ],
    fc as unknown as d3Geo.GeoPermissibleObjects
  );
  const pathGen = d3Geo.geoPath(projection);

  const svg = d3
    .create('svg')
    .attr('viewBox', `0 0 ${width} ${height}`)
    .attr('width', width)
    .attr('height', height)
    .attr('role', 'group')
    .attr('aria-roledescription', 'mapa interactivo')
    .attr(
      'aria-label',
      opts.ariaLabel ||
        'Mapa departamental de Bolivia con promedio del Índice de Calidad del Aire y estaciones de monitoreo'
    );

  svg
    .append('title')
    .text(
      opts.ariaLabel ||
        'Mapa departamental de Bolivia con calidad del aire por departamento y estaciones oficiales'
    );

  const deptGroup = svg.append('g').attr('class', 'map-departments');

  for (const feature of fc.features) {
    const code = String(feature.properties.codigo_ine).padStart(2, '0');
    const agg = deptByCode.get(code);
    const levelMeta = agg ? ICA_PALETTE[agg.nivel_codigo] : undefined;
    const fill = levelMeta ? levelMeta.fill : '#F2F1EC';
    const isSelected = Boolean(opts.selectedDepto && opts.selectedDepto === code);
    const dimmed = Boolean(opts.selectedDepto && opts.selectedDepto !== code);

    const ariaText = agg
      ? `${feature.properties.departamento}: ICA promedio ${fmtDec(agg.ica_promedio)}, nivel ${agg.nivel}, ${fmtInt(agg.registros)} registros válidos`
      : `${feature.properties.departamento}: sin registros disponibles`;

    const p = deptGroup
      .append('path')
      .attr('d', pathGen(feature as unknown as d3Geo.GeoPermissibleObjects) || '')
      .attr('fill', fill)
      .attr('fill-opacity', dimmed ? 0.38 : 1)
      .attr('stroke', isSelected ? '#1B2024' : '#FFFFFF')
      .attr('stroke-width', isSelected ? 2.2 : 1.1)
      .attr('data-depto', code)
      .attr('data-nombre', feature.properties.departamento)
      .attr('tabindex', '0')
      .attr('role', 'button')
      .attr('aria-label', ariaText);

    p.append('title').text(ariaText);

    p.on('mouseenter focus', () => {
      opts.onHover?.(ariaText);
    });

    p.on('click', () => {
      opts.onSelectDepto?.(code, agg);
    });

    p.on('keydown', (event: KeyboardEvent) => {
      if (event.key === 'Enter' || event.key === ' ') {
        event.preventDefault();
        opts.onSelectDepto?.(code, agg);
      }
    });
  }

  // Department siglas positioned at geographic centroids with WCAG AA label contrast
  const labelGroup = svg.append('g').attr('class', 'map-labels').attr('pointer-events', 'none');
  for (const feature of fc.features) {
    const code = String(feature.properties.codigo_ine).padStart(2, '0');
    const agg = deptByCode.get(code);
    const levelMeta = agg ? ICA_PALETTE[agg.nivel_codigo] : undefined;
    const labelColor = levelMeta ? levelMeta.labelOnFill : '#1B2024';
    const [cx, cy] = pathGen.centroid(feature as unknown as d3Geo.GeoPermissibleObjects);
    if (!Number.isFinite(cx) || !Number.isFinite(cy)) continue;

    // Slight visual nudge for La Paz & Chuquisaca so dots don't crowd the acronym
    const dx = code === '01' ? 6 : 0;
    const dy = code === '02' ? -14 : 0;

    labelGroup
      .append('text')
      .attr('x', cx + dx)
      .attr('y', cy + dy)
      .attr('text-anchor', 'middle')
      .attr('dominant-baseline', 'central')
      .attr('font-size', width < 360 ? '9.5px' : '11px')
      .attr('font-weight', '600')
      .attr('letter-spacing', '0.04em')
      .attr('fill', labelColor)
      .text(feature.properties.sigla);
  }

  // Optional 16 station markers overlaid on ADM1 polygons
  if (opts.stations && opts.stations.length > 0) {
    const stationGroup = svg.append('g').attr('class', 'map-stations');
    for (const st of opts.stations) {
      if (st.lat == null || st.lon == null || !Number.isFinite(st.lat) || !Number.isFinite(st.lon)) {
        continue;
      }
      const projected = projection([st.lon, st.lat]);
      if (!projected) continue;
      const [sx, sy] = projected;
      const levelMeta = ICA_PALETTE[st.nivel_codigo];
      const dotFill = levelMeta ? levelMeta.fill : '#1D4E6E';
      const stLabel = `${st.nombre} (${st.ciudad}): ICA promedio ${fmtDec(st.ica_promedio)}, ${st.nivel}, ${fmtInt(st.registros)} registros`;

      const c = stationGroup
        .append('circle')
        .attr('cx', sx)
        .attr('cy', sy)
        .attr('r', width < 360 ? 4.5 : 5.5)
        .attr('fill', dotFill)
        .attr('stroke', '#FFFFFF')
        .attr('stroke-width', 1.6)
        .attr('data-estacion', st.id)
        .attr('data-depto-station', st.codigo_ine)
        .attr('tabindex', '0')
        .attr('role', 'button')
        .attr('aria-label', stLabel);

      c.append('title').text(stLabel);

      c.on('mouseenter focus', () => {
        opts.onHover?.(stLabel);
      });

      c.on('click', (event: MouseEvent) => {
        event.stopPropagation();
        opts.onSelectStation?.(st);
      });

      c.on('keydown', (event: KeyboardEvent) => {
        if (event.key === 'Enter' || event.key === ' ') {
          event.preventDefault();
          event.stopPropagation();
          opts.onSelectStation?.(st);
        }
      });
    }
  }

  return svg.node() as SVGSVGElement;
}

/**
 * 6-level matte ICA horizontal bar chart (Resumen page).
 */
export function renderLevelsChart(levels: LevelDatum[], width: number): Element {
  const maxReg = Math.max(...levels.map((l) => l.registros), 1);
  const labelOf = (d: LevelDatum) => `${d.etiqueta_corta} (${d.rango})`;
  const domain = levels.map(labelOf);
  const narrow = width < 420;

  const plot = Plot.plot({
    width,
    height: 256,
    marginLeft: narrow ? 130 : 146,
    marginRight: narrow ? 48 : 64,
    marginTop: 10,
    marginBottom: 34,
    style: {
      background: 'transparent',
      color: '#1B2024',
      fontFamily: 'Inter, system-ui, sans-serif',
      fontSize: narrow ? '11px' : '12px',
    },
    x: {
      label: 'Registros válidos',
      domain: [0, maxReg * (narrow ? 1.24 : 1.16)],
      ticks: narrow ? 3 : 4,
      grid: true,
      tickFormat: (d: number) => fmtInt(d),
    },
    y: {
      label: null,
      domain,
    },
    marks: [
      Plot.barX(levels, {
        x: 'registros',
        y: labelOf,
        fill: (d: LevelDatum) => ICA_PALETTE[d.codigo]?.fill || '#1D4E6E',
        rx: 2,
        title: (d: LevelDatum) =>
          `${d.etiqueta} (${d.rango}): ${fmtInt(d.registros)} registros (${fmtPct(d.porcentaje)})`,
      }),
      Plot.text(levels, {
        x: 'registros',
        y: labelOf,
        text: (d: LevelDatum) => `${fmtPct(d.porcentaje)}`,
        dx: 5,
        textAnchor: 'start',
        fill: '#1B2024',
        fontSize: narrow ? 10.5 : 11,
        fontWeight: 500,
      }),
      Plot.ruleX([0], { stroke: '#CBC8BF' }),
    ],
  });

  plot.setAttribute('role', 'img');
  plot.setAttribute('aria-label', 'Distribución de mediciones válidas por los seis niveles del ICA');
  return plot;
}

/**
 * National monthly ICA time-series chart with editorial threshold lines (Resumen page).
 */
export function renderTrendChart(series: MonthlyTrendDatum[], width: number): Element {
  const parsed = series.map((d) => ({
    ...d,
    dateObj: new Date(`${d.fecha}T12:00:00Z`),
  }));
  const maxVal = Math.max(...parsed.map((d) => d.ica_p95), 210);
  const yMax = Math.min(500, Math.ceil(maxVal / 50) * 50);

  const activeThresholds = ICA_THRESHOLDS.filter((t) => t.y <= yMax);

  const plot = Plot.plot({
    width,
    height: width < 460 ? 250 : 290,
    marginLeft: 44,
    marginRight: 18,
    marginTop: 18,
    marginBottom: 34,
    style: {
      background: 'transparent',
      color: '#1B2024',
      fontFamily: 'Inter, system-ui, sans-serif',
      fontSize: '12px',
    },
    x: {
      type: 'utc',
      label: null,
      grid: false,
    },
    y: {
      label: 'ICA',
      domain: [0, yMax],
      grid: true,
    },
    marks: [
      ...activeThresholds.map((t) =>
        Plot.ruleY([t.y], {
          stroke: t.color,
          strokeOpacity: 0.45,
          strokeDasharray: '4,3',
        })
      ),
      Plot.areaY(parsed, {
        x: 'dateObj',
        y1: 'ica_promedio',
        y2: 'ica_p95',
        fill: '#1D4E6E',
        fillOpacity: 0.12,
        curve: 'monotone-x',
      }),
      Plot.line(parsed, {
        x: 'dateObj',
        y: 'ica_promedio',
        stroke: '#1D4E6E',
        strokeWidth: 2,
        curve: 'monotone-x',
      }),
      Plot.dot(parsed, {
        x: 'dateObj',
        y: 'ica_promedio',
        r: 2.8,
        fill: (d: MonthlyTrendDatum) => ICA_PALETTE[d.nivel_codigo]?.fill || '#1D4E6E',
        stroke: '#FFFFFF',
        strokeWidth: 0.8,
        title: (d: MonthlyTrendDatum) =>
          `${d.mes} · Promedio: ${fmtDec(d.ica_promedio)} (${d.nivel}) · P95: ${fmtDec(d.ica_p95)} · ${fmtInt(d.registros)} registros`,
      }),
      Plot.ruleY([0], { stroke: '#CBC8BF' }),
    ],
  });

  plot.setAttribute('role', 'img');
  plot.setAttribute('aria-label', 'Tendencia mensual nacional del Índice de Calidad del Aire con banda percentil 95');
  return plot;
}

/**
 * Horizontal comparative bar chart for Departments or Cities (Territorio page).
 */
export function renderTerritoryComparisonChart(
  items: Array<{ nombre: string; ica_promedio: number; ica_maximo: number; nivel_codigo: string; nivel: string; registros: number }>,
  width: number
): Element {
  const sorted = [...items].sort((a, b) => b.ica_promedio - a.ica_promedio);
  const maxAvg = Math.max(...sorted.map((d) => d.ica_promedio), 100);
  const rowH = 30;
  const height = Math.max(220, sorted.length * rowH + 56);

  const narrow = width < 440;
  const formatTerritoryLabel = (name: string): string => {
    if (!narrow) return name;
    if (name === 'Santa Cruz de la Sierra') return 'Santa Cruz';
    return name.length > 16 ? `${name.slice(0, 15)}…` : name;
  };

  const plot = Plot.plot({
    width,
    height,
    marginLeft: narrow ? 104 : 148,
    marginRight: narrow ? 46 : 52,
    marginTop: 12,
    marginBottom: 34,
    style: {
      background: 'transparent',
      color: '#1B2024',
      fontFamily: 'Inter, system-ui, sans-serif',
      fontSize: narrow ? '10.5px' : '12px',
    },
    x: {
      label: 'ICA promedio (registros válidos)',
      domain: [0, Math.ceil((maxAvg * 1.18) / 25) * 25],
      grid: true,
    },
    y: {
      label: null,
      domain: sorted.map((d) => d.nombre),
      tickFormat: formatTerritoryLabel,
    },
    marks: [
      Plot.ruleX([50], { stroke: '#4F7A65', strokeOpacity: 0.45, strokeDasharray: '3,3' }),
      Plot.ruleX([100], { stroke: '#A68F32', strokeOpacity: 0.55, strokeDasharray: '3,3' }),
      Plot.ruleX([150], { stroke: '#C27D2C', strokeOpacity: 0.55, strokeDasharray: '3,3' }),
      Plot.barX(sorted, {
        x: 'ica_promedio',
        y: 'nombre',
        fill: (d) => ICA_PALETTE[d.nivel_codigo]?.fill || '#1D4E6E',
        rx: 2,
        title: (d) =>
          `${d.nombre}: promedio ${fmtDec(d.ica_promedio)} (${d.nivel}), máximo ${fmtDec(d.ica_maximo)}, ${fmtInt(d.registros)} registros`,
      }),
      Plot.text(sorted, {
        x: 'ica_promedio',
        y: 'nombre',
        text: (d) => fmtDec(d.ica_promedio),
        dx: 6,
        textAnchor: 'start',
        fill: '#1B2024',
        fontSize: 11,
        fontWeight: 600,
      }),
      Plot.ruleX([0], { stroke: '#CBC8BF' }),
    ],
  });

  plot.setAttribute('role', 'img');
  plot.setAttribute('aria-label', 'Comparativa del Índice de Calidad del Aire promedio por territorio');
  return plot;
}

/**
 * Station temporal series chart with moving average & ICA thresholds (Estaciones page).
 */
export function renderStationSeriesChart(
  series: DailyPoint[],
  metric: 'Promedio' | 'Máximo',
  width: number
): Element {
  const parsed = series.map((d) => {
    const val = metric === 'Máximo' ? d.x : d.p;
    return {
      dateObj: new Date(`${d.f}T12:00:00Z`),
      fecha: d.f,
      val,
      n: d.n,
      lvl: classifyIcaLevel(val),
    };
  });

  // 7-point rolling mean
  const rolling = parsed.map((pt, i) => {
    const slice = parsed.slice(Math.max(0, i - 6), i + 1);
    const mean = slice.reduce((acc, s) => acc + s.val, 0) / slice.length;
    return { dateObj: pt.dateObj, mean };
  });

  const maxV = Math.max(...parsed.map((d) => d.val), 110);
  const yMax = Math.min(500, Math.ceil((maxV * 1.08) / 50) * 50);
  const activeThresholds = ICA_THRESHOLDS.filter((t) => t.y <= yMax);

  const MESES_ES = ['Ene', 'Feb', 'Mar', 'Abr', 'May', 'Jun', 'Jul', 'Ago', 'Sep', 'Oct', 'Nov', 'Dic'];
  const startDate = parsed.length > 0 ? parsed[0].dateObj : new Date();
  const endDate = parsed.length > 0 ? parsed[parsed.length - 1].dateObj : startDate;
  const spanDays =
    parsed.length > 1 ? (endDate.getTime() - startDate.getTime()) / 86_400_000 : 0;

  const maxTicks = width < 460 ? 5 : 7;
  let explicitTicks: Date[] | undefined;
  let tickMode: 'year' | 'month' | 'day' = 'month';

  if (spanDays > 1100) {
    tickMode = 'year';
    const minY = startDate.getUTCFullYear();
    const maxY = endDate.getUTCFullYear();
    const yearCount = maxY - minY + 1;
    const yearStep = Math.max(1, Math.ceil(yearCount / maxTicks));
    const candidates: Date[] = [];
    for (let y = minY; y <= maxY; y += yearStep) {
      const d = new Date(Date.UTC(y, 0, 1));
      if (d.getTime() >= startDate.getTime() - 15 * 86_400_000 && d.getTime() <= endDate.getTime() + 15 * 86_400_000) {
        candidates.push(d);
      }
    }
    if (candidates.length >= 2) {
      explicitTicks = candidates;
    }
  } else if (spanDays >= 45) {
    tickMode = 'month';
    const startM = startDate.getUTCFullYear() * 12 + startDate.getUTCMonth();
    const endM = endDate.getUTCFullYear() * 12 + endDate.getUTCMonth();
    const totalMonths = Math.max(1, endM - startM);
    const stepCandidates = [1, 2, 3, 4, 6, 12];
    const monthStep = stepCandidates.find((s) => Math.floor(totalMonths / s) + 1 <= maxTicks) ?? 12;
    const candidates: Date[] = [];
    const firstAligned = Math.ceil(startM / monthStep) * monthStep;
    for (let m = firstAligned; m <= endM; m += monthStep) {
      const y = Math.floor(m / 12);
      const mo = m % 12;
      const d = new Date(Date.UTC(y, mo, 1));
      if (d.getTime() >= startDate.getTime() - 86_400_000 && d.getTime() <= endDate.getTime() + 86_400_000) {
        candidates.push(d);
      }
    }
    if (candidates.length >= 2) {
      explicitTicks = candidates;
    }
  } else {
    tickMode = 'day';
    const dayStep = Math.max(1, Math.ceil(Math.max(1, spanDays) / maxTicks));
    const candidates: Date[] = [];
    const startUtcDay = Date.UTC(startDate.getUTCFullYear(), startDate.getUTCMonth(), startDate.getUTCDate());
    const endUtcDay = Date.UTC(endDate.getUTCFullYear(), endDate.getUTCMonth(), endDate.getUTCDate());
    for (let t = startUtcDay; t <= endUtcDay; t += dayStep * 86_400_000) {
      candidates.push(new Date(t));
    }
    if (candidates.length >= 1) {
      explicitTicks = candidates;
    }
  }

  const plot = Plot.plot({
    width,
    height: width < 460 ? 240 : 280,
    marginLeft: 44,
    marginRight: 16,
    marginTop: 16,
    marginBottom: 34,
    style: {
      background: 'transparent',
      color: '#1B2024',
      fontFamily: 'Inter, system-ui, sans-serif',
      fontSize: '12px',
    },
    x: {
      type: 'utc',
      label: null,
      ...(explicitTicks ? { ticks: explicitTicks } : { ticks: maxTicks }),
      tickFormat: (d: Date) => {
        const dt = d instanceof Date ? d : new Date(d);
        if (tickMode === 'year') {
          return String(dt.getUTCFullYear());
        }
        const m = MESES_ES[dt.getUTCMonth()] || '';
        if (tickMode === 'day') {
          return `${dt.getUTCDate()} ${m}`;
        }
        return `${m} ${dt.getUTCFullYear()}`;
      },
    },
    y: {
      label: `ICA (${metric.toLowerCase()})`,
      domain: [0, yMax],
      grid: true,
    },
    marks: [
      ...activeThresholds.map((t) =>
        Plot.ruleY([t.y], {
          stroke: t.color,
          strokeOpacity: 0.45,
          strokeDasharray: '4,3',
        })
      ),
      Plot.dot(parsed, {
        x: 'dateObj',
        y: 'val',
        r: parsed.length > 400 ? 1.8 : 2.6,
        fill: (d) => ICA_PALETTE[d.lvl]?.fill || '#1D4E6E',
        fillOpacity: 0.72,
        title: (d) =>
          `${d.fecha} · ICA ${metric.toLowerCase()}: ${fmtDec(d.val)} (${ICA_PALETTE[d.lvl]?.label || ''}) · ${fmtInt(d.n)} lecturas`,
      }),
      Plot.line(rolling, {
        x: 'dateObj',
        y: 'mean',
        stroke: '#1B2024',
        strokeWidth: 1.75,
        curve: 'monotone-x',
      }),
      Plot.ruleY([0], { stroke: '#CBC8BF' }),
    ],
  });

  plot.setAttribute('role', 'img');
  plot.setAttribute('aria-label', 'Serie temporal diaria de la estación seleccionada con tendencia móvil');
  return plot;
}

/**
 * 24-hour diurnal cycle chart (00h–23h) with IQR band (only for hourly stations).
 */
export function renderDiurnalChart(points: DiurnalPoint[], width: number): Element {
  const valid = points.filter((p) => p.promedio !== null);
  const maxV = Math.max(...valid.map((p) => p.p75 ?? p.promedio ?? 0), 60);
  const yMax = Math.min(500, Math.ceil((maxV * 1.15) / 25) * 25);

  const plot = Plot.plot({
    width,
    height: 240,
    marginLeft: 44,
    marginRight: 16,
    marginTop: 14,
    marginBottom: 34,
    style: {
      background: 'transparent',
      color: '#1B2024',
      fontFamily: 'Inter, system-ui, sans-serif',
      fontSize: '12px',
    },
    x: {
      label: 'Hora del día',
      domain: [0, 23],
      ticks: width < 420 ? [0, 4, 8, 12, 16, 20, 23] : [0, 3, 6, 9, 12, 15, 18, 21, 23],
      tickFormat: (h: number) => `${String(h).padStart(2, '0')}h`,
    },
    y: {
      label: 'ICA',
      domain: [0, yMax],
      grid: true,
    },
    marks: [
      ...(yMax >= 50 ? [Plot.ruleY([50], { stroke: '#4F7A65', strokeOpacity: 0.45, strokeDasharray: '4,3' })] : []),
      ...(yMax >= 100 ? [Plot.ruleY([100], { stroke: '#A68F32', strokeOpacity: 0.5, strokeDasharray: '4,3' })] : []),
      Plot.areaY(valid, {
        x: 'hora',
        y1: 'p25',
        y2: 'p75',
        fill: '#1D4E6E',
        fillOpacity: 0.16,
        curve: 'monotone-x',
      }),
      Plot.line(valid, {
        x: 'hora',
        y: 'promedio',
        stroke: '#1D4E6E',
        strokeWidth: 2,
        curve: 'monotone-x',
      }),
      Plot.dot(valid, {
        x: 'hora',
        y: 'promedio',
        r: 3.2,
        fill: (d: DiurnalPoint) => ICA_PALETTE[classifyIcaLevel(d.promedio)]?.fill || '#1D4E6E',
        stroke: '#FFFFFF',
        strokeWidth: 1,
        title: (d: DiurnalPoint) =>
          `${d.etiqueta} · Promedio: ${fmtDec(d.promedio ?? 0)} · Rango intercuartil: ${fmtDec(d.p25 ?? 0)}–${fmtDec(d.p75 ?? 0)} (${fmtInt(d.registros)} lecturas)`,
      }),
      Plot.ruleY([0], { stroke: '#CBC8BF' }),
    ],
  });

  plot.setAttribute('role', 'img');
  plot.setAttribute('aria-label', 'Ciclo horario del Índice de Calidad del Aire de 00h a 23h con rango intercuartil');
  return plot;
}

/**
 * 12-month seasonality chart (Ene–Dic) showing dry/burn season patterns.
 */
export function renderSeasonalityChart(points: SeasonalityPoint[], width: number): Element {
  const valid = points.filter((p) => p.promedio !== null);
  const maxV = Math.max(...valid.map((p) => p.promedio ?? 0), 60);
  const yMax = Math.min(500, Math.ceil((maxV * 1.18) / 25) * 25);

  const plot = Plot.plot({
    width,
    height: 240,
    marginLeft: 44,
    marginRight: 16,
    marginTop: 14,
    marginBottom: 34,
    style: {
      background: 'transparent',
      color: '#1B2024',
      fontFamily: 'Inter, system-ui, sans-serif',
      fontSize: '12px',
    },
    x: {
      label: 'Mes del año',
      domain: points.map((p) => p.etiqueta),
    },
    y: {
      label: 'ICA promedio',
      domain: [0, yMax],
      grid: true,
    },
    marks: [
      ...(yMax >= 50 ? [Plot.ruleY([50], { stroke: '#4F7A65', strokeOpacity: 0.45, strokeDasharray: '4,3' })] : []),
      ...(yMax >= 100 ? [Plot.ruleY([100], { stroke: '#A68F32', strokeOpacity: 0.5, strokeDasharray: '4,3' })] : []),
      ...(yMax >= 150 ? [Plot.ruleY([150], { stroke: '#C27D2C', strokeOpacity: 0.5, strokeDasharray: '4,3' })] : []),
      Plot.barY(valid, {
        x: 'etiqueta',
        y: 'promedio',
        fill: (d: SeasonalityPoint) => ICA_PALETTE[classifyIcaLevel(d.promedio)]?.fill || '#1D4E6E',
        rx: 2,
        title: (d: SeasonalityPoint) =>
          `${d.etiqueta} · Promedio: ${fmtDec(d.promedio ?? 0)} · Máximo: ${fmtDec(d.maximo ?? 0)} · ${fmtInt(d.registros)} registros`,
      }),
      Plot.ruleY([0], { stroke: '#CBC8BF' }),
    ],
  });

  plot.setAttribute('role', 'img');
  plot.setAttribute('aria-label', 'Estacionalidad mensual del Índice de Calidad del Aire de enero a diciembre');
  return plot;
}
