import { useEffect, useRef, useState } from 'react';
import L from 'leaflet';
import { formatUtc, type WindFrame } from './data/wind';
import { drawField, fieldIndex, useWinterExtra, type WinterField } from './WinterLayers';

/** Winter-service data from /api/winter (schema winter-0.1). Provisional rule baseline: no probabilities. */
type LatLon = [number, number];
export type Mosmix = { t2m_c: number | null; dew_c: number | null; t5cm_c: number | null; precip_mm: number | null; snow_equiv_mm: number | null; p_precip: number | null; p_solid: number | null; p_freezing: number | null; p_fog: number | null };
export type WinterHour = { valid_time: string; level: 'none' | 'leicht' | 'mittel' | 'schwer' | 'unknown'; reason_codes: string[]; precip_type: string | null; temperature_c: number | null; dew_point_c?: number | null; wet_bulb_c: number | null; snowfall_cm: number | null; precipitation_mm: number | null; radar_nowcast_mm_h: number | null; t850_c?: number | null; t925_c?: number | null; surface_temp_c?: number | null; warm_layer?: boolean | null; mosmix?: Mosmix | null; ml?: SnowMl | null };
export type SnowMl = { p_winter_precip: number; p_precip: number; p_winter_if_precip: number; model?: string; p_winter_6h?: number | null; model_6h?: string | null };
export type Metar = { time: string; wx: string | null; raw: string; temp_c: number | null; dew_c: number | null; winter_weather: boolean; snow: boolean; freezing: boolean };
export type Observed = { metar?: Metar | null; metar_last_24h?: Metar[]; station?: { station: string; latitude: number; longitude: number; status: string; latest: { time: string; t2m_c: number | null; t5cm_c: number | null; rh_pct: number | null; dew_c: number | null; precip_mm: number | null } | null } | null };
export type RadarCell = { area_km2: number; max_mm_h: number; distance_km: number; direction_from_airport: string; centroid: LatLon; outline: LatLon[]; outline_plus_60min?: LatLon[]; precip_type?: string; arrival?: { minutes: number; basis: string } | null; over_airport: boolean };
export type RadarFrame = { minutes: number; valid_time: string; kind: 'measured' | 'nowcast'; cell_count: number; cells: { outline: LatLon[]; max_mm_h: number; area_km2: number; distance_km: number; precip_type?: string }[] };
export type WinterData = { schema_version: string; generated_at: string; status: string; ruleset: string; observed?: Observed; ml?: { status: string; model_version?: string; target?: string; target_kind?: string; formula?: string; created_at?: string; window_model?: { model_version: string; best_threshold?: Record<string, number> } | null }; mosmix?: { issued_at?: string; url?: string; status?: string }; order_lead_hours?: number; order_level?: string; limitations: string[]; order: { status: string; level: string | null; event_start: string | null; order_by: string | null; hours_left: number | null }; hours: WinterHour[];
  radar: { status: string; data_time?: string; error?: string; motion?: { to_deg: number; speed_kmh: number; east_kmh: number; north_kmh: number } | null; cells?: RadarCell[]; cell_count?: number; timeline?: RadarFrame[]; airport_nowcast?: { lead_minutes: number; max_mm_h_within_5km: number }[] } };

const AIRPORT = L.latLng(50.0259, 8.5213);
const TYPE_COLOR: Record<string, string> = { snow: '#9fb6ff', mixed: '#d98ad6', freezing: '#f08a4b', rain: '#5cc2a0', unknown: '#c7d5ce' };
const LEVEL_COLOR: Record<string, string> = { none: '#7fd3a4', leicht: '#9cc8ff', mittel: '#5a9bf0', schwer: '#f08a4b', unknown: '#c7d5ce' };
const LEVEL_LABEL: Record<string, string> = { none: 'No winter service', leicht: 'Light', mittel: 'Moderate', schwer: 'Heavy', unknown: 'Unknown' };
const TYPE_LABEL: Record<string, string> = { snow: 'Snow', mixed: 'Sleet', freezing: 'Freezing', rain: 'Rain', unknown: 'Type unknown' };
export const levelLabel = (level: string) => LEVEL_LABEL[level] ?? level;
export const typeLabel = (type: string | null | undefined) => (type ? TYPE_LABEL[type] ?? type : 'Dry');

const dayTime = (time: string) => `${new Intl.DateTimeFormat('en-GB', { timeZone: 'UTC', weekday: 'short' }).format(new Date(time))} ${formatUtc(time)}`;

export function useWinter(enabled: boolean, version: string) {
  const [data, setData] = useState<WinterData | null>(null), [error, setError] = useState<string | null>(null);
  useEffect(() => {
    if (!enabled) return;
    const controller = new AbortController();
    fetch('/api/winter', { signal: controller.signal, cache: 'no-store' })
      .then(response => { if (!response.ok) throw new Error(response.status === 404 ? 'No winter forecast yet. Refresh the data.' : `Winter data unavailable (${response.status})`); return response.json(); })
      .then((value: WinterData) => { if (value.schema_version !== 'winter-0.1') throw new Error('Unsupported winter data'); setData(value); setError(null); })
      .catch(reason => { if (reason.name !== 'AbortError') setError(String(reason.message ?? reason)); });
    return () => controller.abort();
  }, [enabled, version]);
  return { data, error };
}

export function winterHour(data: WinterData | null, validTime: string) {
  if (!data?.hours.length) return null;
  const at = Date.parse(validTime);
  const best = data.hours.reduce((a, b) => Math.abs(Date.parse(b.valid_time) - at) < Math.abs(Date.parse(a.valid_time) - at) ? b : a);
  // Hour 0 is the latest measurement, which is always before the first forecast hour: show that hour.
  if (best === data.hours[0] && at < Date.parse(best.valid_time)) return best;
  return Math.abs(Date.parse(best.valid_time) - at) <= 45 * 60_000 ? best : null;
}

/** Draws radar cells, their +60 min outline and the motion arrow into a pane above the wind overlay. */
function drawCells(map: L.Map, data: WinterData) {
  if (!map.getPane('snow')) { const pane = map.createPane('snow'); pane.style.zIndex = '455'; pane.style.pointerEvents = 'none'; }
  const group = L.layerGroup().addTo(map);
  const motion = data.radar.motion;
  for (const cell of data.radar.cells ?? []) {
    const color = TYPE_COLOR[cell.precip_type ?? 'unknown'] ?? TYPE_COLOR.unknown;
    const strength = Math.min(1, cell.max_mm_h / 3);
    L.polygon(cell.outline, { pane: 'snow', color, weight: 1, opacity: .9, fillColor: color, fillOpacity: .22 + .4 * strength, interactive: false }).addTo(group);
    if (cell.outline_plus_60min) L.polygon(cell.outline_plus_60min, { pane: 'snow', color: '#ffffff', weight: 1, opacity: .55, dashArray: '4 5', fill: false, interactive: false }).addTo(group);
    if (motion && cell.area_km2 >= 40 && (cell.area_km2 >= 400 || cell.distance_km <= 120)) {
      const [lat, lon] = cell.centroid;
      const end = L.latLng(lat + motion.north_kmh / 111.32, lon + motion.east_kmh / (111.32 * Math.cos(lat * Math.PI / 180)));
      L.polyline([[lat, lon], end], { pane: 'snow', color: '#ffffff', weight: 2, opacity: .85, interactive: false }).addTo(group);
      L.circleMarker(end, { pane: 'snow', radius: 2.5, color: '#ffffff', fillColor: '#ffffff', fillOpacity: 1, weight: 0, interactive: false }).addTo(group);
    }
  }
  return () => { group.remove(); };
}

/** One radar time step: measured frames solid, nowcast frames with a dashed white edge. */
function drawFrame(map: L.Map, frame: RadarFrame) {
  if (!map.getPane('snow')) { const pane = map.createPane('snow'); pane.style.zIndex = '455'; pane.style.pointerEvents = 'none'; }
  const group = L.layerGroup().addTo(map), nowcast = frame.kind === 'nowcast';
  for (const cell of frame.cells) {
    const color = TYPE_COLOR[cell.precip_type ?? 'unknown'] ?? TYPE_COLOR.unknown;
    L.polygon(cell.outline, { pane: 'snow', color: nowcast ? '#ffffff' : color, weight: 1, opacity: nowcast ? .7 : .9, dashArray: nowcast ? '4 4' : undefined, fillColor: color, fillOpacity: .2 + .4 * Math.min(1, cell.max_mm_h / 3), interactive: false }).addTo(group);
  }
  return () => { group.remove(); };
}

/** Airport label with the winter-service level for the selected hour; cells optional (the split view shows them). */
export default function SnowLayer({ map, data, frame, enabled, cells = true }: { map: L.Map | null; data: WinterData | null; frame: WindFrame; enabled: boolean; cells?: boolean }) {
  const card = useRef<HTMLDivElement | null>(null);
  useEffect(() => {
    if (!map || !enabled || !cells || !data?.radar.cells) return;
    return drawCells(map, data);
  }, [map, enabled, data, cells]);
  useEffect(() => {
    if (!map || !enabled) return;
    const element = document.createElement('div');
    element.className = 'snow-marker'; element.setAttribute('role', 'status');
    map.getContainer().append(element); card.current = element;
    const place = () => { const point = map.latLngToContainerPoint(AIRPORT); element.style.transform = `translate(${point.x}px, ${point.y}px)`; };
    place(); map.on('move zoom resize viewreset', place);
    return () => { map.off('move zoom resize viewreset', place); element.remove(); card.current = null; };
  }, [map, enabled]);
  useEffect(() => {
    const element = card.current;
    if (!element) return;
    const hour = winterHour(data, frame.validTime);
    if (!hour) { element.innerHTML = '<div class="snow-card is-missing"><strong>Winter service unavailable</strong></div>'; element.setAttribute('aria-label', 'Winter service unavailable'); return; }
    const detail = hour.level === 'unknown' ? 'Snow forecast missing' : `${typeLabel(hour.precip_type)} · ${hour.temperature_c === null ? '—' : hour.temperature_c.toFixed(1)} °C · ${hour.snowfall_cm === null ? '—' : hour.snowfall_cm.toFixed(1)} cm/h`;
    element.setAttribute('aria-label', `Winter service ${levelLabel(hour.level)}, ${detail}, ${formatUtc(hour.valid_time)} UTC, rule baseline`);
    element.innerHTML = `<div class="snow-card" style="--snow-color:${LEVEL_COLOR[hour.level] ?? LEVEL_COLOR.unknown}"><span class="snow-badge">❄</span>`
      + `<span><strong>${levelLabel(hour.level)}</strong><em>${detail}</em><em>Rule baseline · ${formatUtc(hour.valid_time)} UTC</em></span></div>`;
  }, [data, frame, enabled, map]);
  return null;
}

export function SnowLegend({ data, error, frame }: { data: WinterData | null; error: string | null; frame: WindFrame }) {
  const radar = data?.radar, hour = winterHour(data, frame.validTime), order = data?.order;
  const nowcast = radar?.airport_nowcast?.length ? Math.max(...radar.airport_nowcast.map(p => p.max_mm_h_within_5km)) : null;
  return <section className="glass snow-legend" aria-label="Winter service at the airport">
    <div className="snow-legend-heading"><span aria-hidden="true" className="snow-glyph">❄</span><strong>Winter service</strong><span className="wind-mode">Rule baseline</span></div>
    {error && <p className="snow-error">{error}</p>}
    {data && <>
      <p className="snow-level"><i style={{ background: LEVEL_COLOR[hour?.level ?? 'unknown'] }} />{hour ? `${levelLabel(hour.level)} · ${formatUtc(hour.valid_time)} UTC` : 'No winter hour selected'}</p>
      <p>{order?.status === 'order_by' ? `Order ${levelLabel(order.level ?? '').toLowerCase()} by ${dayTime(order.order_by!)} UTC` : order?.status === 'too_late' ? `${levelLabel(order.level ?? '')} event within 8 h` : order?.status === 'no_order_needed' ? 'No order needed in 48 h' : 'Order status unknown'}</p>
      {nowcast !== null && <p>Radar nowcast at airport, next 2 h: {nowcast < .1 ? 'dry' : `up to ${nowcast.toFixed(1)} mm/h`}</p>}
      <small>No probability yet: placeholder rules until Fraport's level definitions and records are connected.</small>
    </>}
    {!data && !error && <p>Loading winter data…</p>}
  </section>;
}

/** Right half of the split screen: a second map of Germany with the DWD radar cells; outside Germany is darkened. */
export function RadarSplit({ data, error, onClose, validTime }: { data: WinterData | null; error: string | null; onClose: () => void; validTime: string }) {
  const container = useRef<HTMLDivElement>(null);
  const [map, setMap] = useState<L.Map | null>(null);
  useEffect(() => {
    if (!container.current) return;
    const instance = L.map(container.current, { zoomControl: false, attributionControl: false, zoomSnap: .25 }).setView(AIRPORT, 8);
    L.tileLayer('https://services.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}', { maxZoom: 13 }).addTo(instance);
    L.circleMarker(AIRPORT, { radius: 7, color: '#10201d', weight: 2, fillColor: '#e7f36d', fillOpacity: 1 }).bindTooltip('FRA', { permanent: true, direction: 'right', className: 'radar-fra-label' }).addTo(instance);
    const resize = new ResizeObserver(() => instance.invalidateSize()); resize.observe(container.current);
    setMap(instance);
    return () => { resize.disconnect(); instance.remove(); setMap(null); };
  }, []);
  // Germany outline; everything outside is darkened (Natural Earth 1:50m, public domain).
  const [germany, setGermany] = useState<L.LatLngBounds | null>(null);
  useEffect(() => {
    if (!map) return;
    const controller = new AbortController(); let layers: L.Layer[] = [];
    fetch('/data/germany.geojson', { signal: controller.signal }).then(r => r.json()).then((geo: { features: { geometry: { coordinates: number[][][][] } }[] }) => {
      if (controller.signal.aborted) return;
      if (!map.getPane('mask')) { const pane = map.createPane('mask'); pane.style.zIndex = '410'; pane.style.pointerEvents = 'none'; }
      const rings = geo.features[0].geometry.coordinates.map(polygon => polygon[0].map(([lon, lat]) => L.latLng(lat, lon)));
      const world = [L.latLng(85, -180), L.latLng(85, 180), L.latLng(-85, 180), L.latLng(-85, -180)];
      layers = [L.polygon([world, ...rings], { pane: 'mask', stroke: false, fillColor: '#07110f', fillOpacity: .62, interactive: false }),
        L.polygon(rings, { pane: 'mask', color: '#f3f6e6', weight: 1.6, opacity: .85, fill: false, interactive: false })];
      layers.forEach(layer => layer.addTo(map));
      setGermany(L.latLngBounds(rings.flat()));
    }).catch(() => {});
    return () => { controller.abort(); layers.forEach(layer => layer.remove()); };
  }, [map]);
  const steps = data?.radar.timeline?.length ? data.radar.timeline : null;
  const [minutes, setMinutes] = useState(0), [playing, setPlaying] = useState(false);
  const selected = steps?.find(f => f.minutes === minutes) ?? null;
  useEffect(() => {
    if (!map || !germany) return;
    const { y } = map.getSize();
    map.fitBounds(germany, { paddingTopLeft: [16, Math.min(160, y * .2)], paddingBottomRight: [16, Math.min(180, y * .32)], animate: false });
  }, [map, germany]);
  const [showCells, setShowCells] = useState(true), [showField, setShowField] = useState(true);
  const field = useWinterExtra<WinterField>(showField, '/api/winter-field', data?.generated_at ?? '');
  // The snow-line field follows the radar slider when it is moved, otherwise the hour selected on the main map.
  const fieldTime = minutes !== 0 && selected ? selected.valid_time : validTime;
  const index = fieldIndex(field.data, fieldTime);
  useEffect(() => {
    if (!map || !showField || !field.data || index < 0) return;
    return drawField(map, field.data, index);
  }, [map, showField, field.data, index]);
  useEffect(() => {
    if (!map || !data?.radar.cells || !showCells) return;
    // "Now" keeps the motion arrows and +60 min outlines; other steps show that radar frame.
    return minutes === 0 || !selected ? drawCells(map, data) : drawFrame(map, selected);
  }, [map, data, minutes, selected, showCells]);
  useEffect(() => {
    if (!playing || !steps) return;
    const timer = window.setInterval(() => setMinutes(current => { const index = steps.findIndex(f => f.minutes === current); return steps[(index + 1) % steps.length].minutes; }), 900);
    return () => window.clearInterval(timer);
  }, [playing, steps]);
  const move = (delta: number) => { if (!steps) return; setPlaying(false); const index = steps.findIndex(f => f.minutes === minutes); setMinutes(steps[Math.min(steps.length - 1, Math.max(0, index + delta))].minutes); };
  const radar = data?.radar;
  const cells = (radar?.cells ?? []).slice().sort((a, b) => (a.arrival?.minutes ?? 1e9) - (b.arrival?.minutes ?? 1e9) || a.distance_km - b.distance_km).slice(0, 3);
  return <section className="radar-split" aria-label="Snow radar region">
    <div ref={container} className="radar-split-map" aria-label="Regional radar map around Frankfurt"/>
    <header className="glass radar-split-header">
      <span aria-hidden="true" className="snow-glyph">❄</span>
      <h2>Snow cells · region</h2>
      <span className="radar-split-chip">Provisional</span>
      <span className="radar-split-meta">{radar?.status === 'ok' ? `DWD radar ${formatUtc(radar.data_time!)} UTC · ${radar.cell_count} cells${radar.motion ? ` · to ${radar.motion.to_deg}° at ${radar.motion.speed_kmh} km/h` : ''}` : error ?? (data ? `Radar unavailable${radar?.error ? `: ${radar.error}` : ''}` : 'Loading radar…')}</span>
      <button aria-label="Close split view" onClick={onClose}>✕</button>
      <div className="radar-split-layers" role="group" aria-label="Split map layers">
        <button aria-pressed={showCells} onClick={() => setShowCells(!showCells)}>Radar cells</button>
        <button aria-pressed={showField} onClick={() => setShowField(!showField)}>Snow line · ICON</button>
        {showField && <span>{field.error ? `Snow line: ${field.error.toLowerCase()}` : index >= 0 ? `${formatUtc(field.data!.times[index])} UTC forecast · labels °C` : field.data ? 'No field for this hour' : 'Loading…'}</span>}
      </div>
    </header>
    {steps && <div className="glass radar-split-time">
      <button aria-label={playing ? 'Pause radar animation' : 'Play radar animation'} onClick={() => setPlaying(!playing)}>{playing ? '❚❚' : '▶'}</button>
      <button aria-label="15 minutes back" onClick={() => move(-1)}>‹</button>
      <label><span><strong>{selected ? `${formatUtc(selected.valid_time)} UTC` : '—'}</strong><em className={selected?.kind === 'nowcast' ? 'is-nowcast' : ''}>{minutes === 0 ? 'Radar · now' : selected?.kind === 'nowcast' ? `Nowcast · +${minutes} min` : `Measured · ${minutes} min`}</em></span>
        <input type="range" aria-label="Radar time" min={steps[0].minutes} max={steps[steps.length - 1].minutes} step={15} value={minutes} onChange={e => { setPlaying(false); setMinutes(Number(e.target.value)); }}/>
        <span aria-hidden="true" className="radar-split-ticks"><i>{steps[0].minutes} min</i><i>Now</i><i>+{steps[steps.length - 1].minutes} min</i></span></label>
      <button aria-label="15 minutes forward" onClick={() => move(1)}>›</button>
    </div>}
    <div className="glass radar-split-sheet">
      <div className="snow-types">{['snow', 'mixed', 'freezing', 'rain'].map(t => <span key={t}><i style={{ background: TYPE_COLOR[t] }} />{TYPE_LABEL[t]}</span>)}<span><i className="radar-dash" />Nowcast / +60 min</span><span><i style={{ background: '#e7f36d', borderRadius: '50%' }} />FRA</span></div>
      {cells.length ? <div className="radar-split-cells" role="list">{cells.map((c, i) => <div role="listitem" key={i}>
        <span className="radar-dot" style={{ background: TYPE_COLOR[c.precip_type ?? 'unknown'] }} />
        <span><strong>{c.over_airport ? 'Over the airport' : `${c.distance_km} km ${c.direction_from_airport}`}</strong>
          <em>{typeLabel(c.precip_type)} · max {c.max_mm_h.toFixed(1)} mm/h · {c.area_km2} km²</em>
          <b>{c.arrival ? `Reaches FRA in ~${c.arrival.minutes} min${c.arrival.basis === 'radar_nowcast' ? '' : ' (extrapolated)'}` : 'Not heading for FRA'}</b></span>
      </div>)}</div> : <p>{radar?.status === 'ok' ? 'No precipitation cells in the DWD composite.' : ''}</p>}
      <small>Cell type uses the airport wet-bulb forecast. One regional motion vector from the DWD nowcast; beyond 120 min is extrapolation.</small>
    </div>
  </section>;
}
