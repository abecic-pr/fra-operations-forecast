import { useEffect, useState } from 'react';
import L from 'leaflet';
import { formatUtc } from './data/wind';
import type { WinterData } from './SnowLayer';

/** Extra winter layers: observations at the airport (METAR, DWD 01420) and the ICON snow-line field over Germany. */
export type WinterField = { schema_version: string; generated_at: string; times: string[]; note: string; source: { name: string };
  points: { lat: number; lon: number; t2m_c: (number | null)[]; wet_bulb_c: (number | null)[]; precip_mm: (number | null)[]; snowfall_cm: (number | null)[] }[] };

const EDDF: L.LatLngTuple = [50.0333, 8.5706];
const esc = (v: string) => v.replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]!));
const deg = (v: number | null | undefined) => v === null || v === undefined ? '—' : `${v.toFixed(1)} °C`;

export function useWinterExtra<T>(enabled: boolean, path: string, version: string) {
  const [data, setData] = useState<T | null>(null), [error, setError] = useState<string | null>(null);
  useEffect(() => {
    if (!enabled) return;
    const controller = new AbortController();
    fetch(path, { signal: controller.signal, cache: 'no-store' })
      .then(r => { if (!r.ok) throw new Error(r.status === 404 ? 'Not built yet' : `Unavailable (${r.status})`); return r.json(); })
      .then((value: T) => { setData(value); setError(null); })
      .catch(reason => { if (reason.name !== 'AbortError') setError(String(reason.message ?? reason)); });
    return () => controller.abort();
  }, [enabled, path, version]);
  return { data, error };
}

/** Two labelled markers: the latest EDDF METAR at the airport and the DWD 01420 10-minute values at the station. */
export function ObservationLayer({ map, data, enabled }: { map: L.Map | null; data: WinterData | null; enabled: boolean }) {
  useEffect(() => {
    if (!map || !enabled || !data?.observed) return;
    if (!map.getPane('observations')) { const pane = map.createPane('observations'); pane.style.zIndex = '660'; }
    const group = L.layerGroup().addTo(map), { metar, station } = data.observed;
    const card = (cls: string, html: string) => L.divIcon({ className: `obs-marker ${cls}`, iconSize: [0, 0], html: `<div class="obs-card">${html}</div>` });
    if (metar) {
      const wx = metar.wx ? esc(metar.wx) : 'no weather';
      L.marker(EDDF, { pane: 'observations', keyboard: false, interactive: false, icon: card(metar.winter_weather ? 'is-winter' : '',
        `<span class="obs-kind">METAR ${formatUtc(metar.time)} UTC</span><strong>${wx}</strong><em>${deg(metar.temp_c)} · dew ${deg(metar.dew_c)}</em>`) }).addTo(group);
    }
    const s = station?.latest;
    if (station && s) {
      L.marker([station.latitude, station.longitude], { pane: 'observations', keyboard: false, interactive: false, icon: card('is-station',
        `<span class="obs-kind">DWD 01420 ${formatUtc(s.time)} UTC · provisional</span><strong>${deg(s.t2m_c)}</strong><em>5 cm ${deg(s.t5cm_c)} · ${s.precip_mm === null ? '—' : `${s.precip_mm.toFixed(1)} mm/10 min`}</em>`) }).addTo(group);
    }
    return () => { group.remove(); };
  }, [map, data, enabled]);
  return null;
}

const FIELD_COLOR = { snow: '#9fb6ff', mixed: '#d98ad6', rain: '#5cc2a0', dry: '#ffffff' } as const;
export function fieldType(wet: number | null, precip: number | null, snow: number | null): keyof typeof FIELD_COLOR | null {
  if (wet === null || precip === null) return null;
  if ((snow ?? 0) > 0 && precip > 0) return wet <= 1.5 ? 'snow' : 'mixed';
  if (precip < 0.1) return 'dry';
  return wet <= 0.5 ? 'snow' : wet <= 1.5 ? 'mixed' : 'rain';
}

/** ICON grid points as tiles: precipitation type by wet-bulb temperature, label = 2 m temperature. */
export function drawField(map: L.Map, field: WinterField, index: number) {
  if (!map.getPane('field')) { const pane = map.createPane('field'); pane.style.zIndex = '430'; pane.style.pointerEvents = 'none'; }
  const group = L.layerGroup().addTo(map);
  for (const p of field.points) {
    const type = fieldType(p.wet_bulb_c[index], p.precip_mm[index], p.snowfall_cm[index]);
    if (!type) continue;
    const t = p.t2m_c[index], wet = type !== 'dry';
    L.rectangle([[p.lat - .7, p.lon - .8], [p.lat + .7, p.lon + .8]], { pane: 'field', interactive: false, weight: wet ? 0 : .6, color: '#ffffff', opacity: .25,
      fillColor: FIELD_COLOR[type], fillOpacity: wet ? .18 + .3 * Math.min(1, (p.precip_mm[index] ?? 0) / 2) : 0 }).addTo(group);
    if (t !== null) L.marker([p.lat, p.lon], { pane: 'field', interactive: false, keyboard: false,
      icon: L.divIcon({ className: `field-temp${t <= 0 ? ' is-frost' : ''}`, iconSize: [0, 0], html: `<span>${Math.round(t)}°</span>` }) }).addTo(group);
  }
  return () => { group.remove(); };
}

export function fieldIndex(field: WinterField | null, validTime: string) {
  if (!field?.times.length) return -1;
  const at = Date.parse(validTime);
  let best = 0;
  field.times.forEach((t, i) => { if (Math.abs(Date.parse(t) - at) < Math.abs(Date.parse(field.times[best]) - at)) best = i; });
  return Math.abs(Date.parse(field.times[best]) - at) <= 90 * 60_000 ? best : -1;
}
