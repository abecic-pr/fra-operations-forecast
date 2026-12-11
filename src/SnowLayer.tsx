import { useEffect, useRef, useState } from 'react';
import L from 'leaflet';
import { formatUtc, type WindFrame } from './data/wind';

/** Winter-service data from /api/winter (schema winter-0.1). Provisional rule baseline: no probabilities. */
type LatLon = [number, number];
export type WinterHour = { valid_time: string; level: 'none' | 'leicht' | 'mittel' | 'schwer' | 'unknown'; reason_codes: string[]; precip_type: string | null; temperature_c: number | null; wet_bulb_c: number | null; snowfall_cm: number | null; precipitation_mm: number | null; radar_nowcast_mm_h: number | null };
export type RadarCell = { area_km2: number; max_mm_h: number; distance_km: number; direction_from_airport: string; centroid: LatLon; outline: LatLon[]; outline_plus_60min?: LatLon[]; precip_type?: string; arrival?: { minutes: number; basis: string } | null; over_airport: boolean };
export type WinterData = { schema_version: string; generated_at: string; status: string; order: { status: string; level: string | null; event_start: string | null; order_by: string | null; hours_left: number | null }; hours: WinterHour[];
  radar: { status: string; data_time?: string; error?: string; motion?: { to_deg: number; speed_kmh: number; east_kmh: number; north_kmh: number } | null; cells?: RadarCell[]; cell_count?: number; airport_nowcast?: { lead_minutes: number; max_mm_h_within_5km: number }[] } };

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

/** Radar cells and nowcast motion on the map, above the wind overlay, plus a label at the airport. */
export default function SnowLayer({ map, data, frame, enabled }: { map: L.Map | null; data: WinterData | null; frame: WindFrame; enabled: boolean }) {
  const card = useRef<HTMLDivElement | null>(null);
  useEffect(() => {
    if (!map || !enabled || !data?.radar.cells) return;
    if (!map.getPane('snow')) { const pane = map.createPane('snow'); pane.style.zIndex = '455'; pane.style.pointerEvents = 'none'; }
    const group = L.layerGroup().addTo(map);
    const motion = data.radar.motion;
    for (const cell of data.radar.cells) {
      const color = TYPE_COLOR[cell.precip_type ?? 'unknown'] ?? TYPE_COLOR.unknown;
      const strength = Math.min(1, cell.max_mm_h / 3);
      L.polygon(cell.outline, { pane: 'snow', color, weight: 1, opacity: .9, fillColor: color, fillOpacity: .22 + .4 * strength, interactive: false }).addTo(group);
      if (cell.outline_plus_60min) L.polygon(cell.outline_plus_60min, { pane: 'snow', color: '#ffffff', weight: 1, opacity: .55, dashArray: '4 5', fill: false, interactive: false }).addTo(group);
      if (motion && cell.area_km2 >= 40) {
        const [lat, lon] = cell.centroid;
        const end = L.latLng(lat + motion.north_kmh / 111.32, lon + motion.east_kmh / (111.32 * Math.cos(lat * Math.PI / 180)));
        L.polyline([[lat, lon], end], { pane: 'snow', color: '#ffffff', weight: 2, opacity: .85, interactive: false }).addTo(group);
        L.circleMarker(end, { pane: 'snow', radius: 2.5, color: '#ffffff', fillColor: '#ffffff', fillOpacity: 1, weight: 0, interactive: false }).addTo(group);
      }
    }
    return () => { group.remove(); };
  }, [map, enabled, data]);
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

export function SnowLegend({ map, data, error, frame }: { map: L.Map | null; data: WinterData | null; error: string | null; frame: WindFrame }) {
  const radar = data?.radar, hour = winterHour(data, frame.validTime);
  const nearest = radar?.cells?.[0];
  const arriving = radar?.cells?.filter(c => c.arrival).sort((a, b) => a.arrival!.minutes - b.arrival!.minutes)[0];
  const nowcast = radar?.airport_nowcast?.length ? Math.max(...radar.airport_nowcast.map(p => p.max_mm_h_within_5km)) : null;
  const showRegion = () => {
    if (!map || !radar?.cells?.length) return;
    const points = radar.cells.filter(c => c.distance_km <= 160).flatMap(c => c.outline);
    map.fitBounds(L.latLngBounds([...points, [AIRPORT.lat, AIRPORT.lng]]).pad(.08), { paddingBottomRight: [Math.min(540, map.getSize().x * .4), 40], maxZoom: 10 });
  };
  const order = data?.order;
  return <section className="glass snow-legend" aria-label="Snow radar and winter service">
    <div className="snow-legend-heading"><span aria-hidden="true" className="snow-glyph">❄</span><strong>Snow radar & winter service</strong><span className="wind-mode">Provisional</span></div>
    {error && <p className="snow-error">{error}</p>}
    {data && <>
      <div className="snow-types">{['snow', 'mixed', 'freezing', 'rain'].map(t => <span key={t}><i style={{ background: TYPE_COLOR[t] }} />{TYPE_LABEL[t]}</span>)}</div>
      <p>{radar?.status === 'ok' ? `DWD radar ${formatUtc(radar.data_time!)} UTC · ${radar.cell_count} cells${radar.motion ? ` · moving to ${radar.motion.to_deg}° at ${radar.motion.speed_kmh} km/h` : ''}` : `Radar unavailable${radar?.error ? `: ${radar.error}` : ''}`}</p>
      {nearest && <p>Nearest cell: {nearest.over_airport ? 'over the airport' : `${nearest.distance_km} km ${nearest.direction_from_airport}`}, max {nearest.max_mm_h.toFixed(1)} mm/h</p>}
      {radar?.status === 'ok' && <p>{arriving?.arrival ? `Next cell over FRA: in ~${arriving.arrival.minutes} min${arriving.arrival.basis === 'radar_nowcast' ? ' (nowcast)' : ' (extrapolated)'}` : 'No cell heading for FRA'}</p>}
      {nowcast !== null && <p>Nowcast at airport, next 2 h: {nowcast < .1 ? 'dry' : `up to ${nowcast.toFixed(1)} mm/h`}</p>}
      <p>{hour ? `${formatUtc(hour.valid_time)} UTC: ${levelLabel(hour.level)}` : 'No winter hour selected'}{order?.status === 'order_by' ? ` · Order ${levelLabel(order.level ?? '').toLowerCase()} by ${dayTime(order.order_by!)} UTC` : order?.status === 'too_late' ? ' · Event within 8 h' : order?.status === 'no_order_needed' ? ' · No order needed' : ''}</p>
      {radar?.cells?.length ? <button className="snow-region" onClick={showRegion}>Show radar region</button> : null}
      <small>Rule baseline, no probability yet. Cell type uses the airport wet-bulb forecast. Dashed: +60 min.</small>
    </>}
    {!data && !error && <p>Loading winter data…</p>}
  </section>;
}
