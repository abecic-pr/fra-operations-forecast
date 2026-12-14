import { useEffect, useRef } from 'react';
import L from 'leaflet';
import { type WindFrame } from './data/wind';
import { seriesOf, useWindSeries, type WindSeriesKey } from './data/windSeries';

/** Runway 18 midpoint (OSM centre line). */
const RWY18_MID: L.LatLngExpression = [50.01633, 8.52612];
const SIZE = 420, C = SIZE / 2;

type Arrow = { key: WindSeriesKey; dx: number; dy: number; value: number; dashed: boolean };

/** Screen direction (x east, y south) each selected quantity points to: where the air pushes an aircraft on runway 18. */
function arrows(frame: WindFrame, keys: WindSeriesKey[]): { list: Arrow[]; zero: WindSeriesKey[] } {
  const east = frame.eastKt ?? 0, north = frame.northKt ?? 0, speed = Math.hypot(east, north) || 1, side = east >= 0 ? 1 : -1;
  const dir: Record<WindSeriesKey, [number, number]> = {
    tailwind: [0, 1], headwind: [0, -1], crosswind: [side, 0], gustCrosswind: [side, 0], speed: [east / speed, -north / speed], gust: [east / speed, -north / speed],
  };
  const list: Arrow[] = [], zero: WindSeriesKey[] = [];
  for (const key of keys) {
    const value = seriesOf(key).value(frame);
    if (value === null) continue;
    if (value < 0.5) { zero.push(key); continue; }
    list.push({ key, dx: dir[key][0], dy: dir[key][1], value, dashed: key === 'gust' || key === 'gustCrosswind' });
  }
  // Gusts are drawn first, so the mean wind sits on top of the longer dashed arrow.
  list.sort((a, b) => Number(b.dashed) - Number(a.dashed));
  return { list, zero };
}

function svg(frame: WindFrame, keys: WindSeriesKey[]) {
  const { list, zero } = arrows(frame, keys);
  const max = Math.max(6, ...list.map(a => a.value)), scale = (C - 80) / max; // longest arrow fills the box; below 6 kt lengths stay comparable
  const parts = list.map(a => {
    const len = a.value * scale, x = C + a.dx * len, y = C + a.dy * len, color = seriesOf(a.key).dark;
    const angle = Math.atan2(a.dy, a.dx), hx = (r: number) => x - 13 * Math.cos(angle + r), hy = (r: number) => y - 13 * Math.sin(angle + r);
    const lx = x + a.dx * 10 + (Math.abs(a.dx) < 0.3 ? 10 : 0), ly = y + a.dy * 14 + (a.dashed && Math.abs(a.dy) < 0.3 ? 16 : 0);
    const anchor = a.dx > 0.3 ? 'start' : a.dx < -0.3 ? 'end' : 'start';
    return `<g><line x1="${C}" y1="${C}" x2="${x}" y2="${y}" stroke="#0b1630" stroke-opacity=".55" stroke-width="7" stroke-linecap="round"/>`
      + `<line x1="${C}" y1="${C}" x2="${x}" y2="${y}" stroke="${color}" stroke-width="4" stroke-linecap="round"${a.dashed ? ' stroke-dasharray="7 6"' : ''}/>`
      + `<path d="M${hx(0.45)} ${hy(0.45)} L${x} ${y} L${hx(-0.45)} ${hy(-0.45)}" fill="none" stroke="${color}" stroke-width="4" stroke-linecap="round" stroke-linejoin="round"/>`
      + `<text x="${lx}" y="${ly}" text-anchor="${anchor}" class="wind-vector-label"><tspan fill="${color}">${seriesOf(a.key).label}</tspan> ${a.value.toFixed(1)} kt</text></g>`;
  }).join('');
  const zeros = zero.length ? `<text x="${C}" y="${C + 26}" text-anchor="middle" class="wind-vector-label is-zero">${zero.map(k => seriesOf(k).label).join(', ')}: 0 kt</text>` : '';
  return `<svg viewBox="0 0 ${SIZE} ${SIZE}" width="${SIZE}" height="${SIZE}" aria-hidden="true">${parts}<circle cx="${C}" cy="${C}" r="6" fill="#fff" stroke="#0b1630" stroke-width="2"/>${zeros}</svg>`;
}

/** The selected wind quantities (same choice and colours as the forecast chart) as arrows on runway 18. */
export default function WindVectors({ map, frame }: { map: L.Map | null; frame: WindFrame }) {
  const [keys] = useWindSeries();
  const marker = useRef<L.Marker | null>(null);
  useEffect(() => {
    if (!map) return;
    if (!map.getPane('wind-vectors')) { const pane = map.createPane('wind-vectors'); pane.style.zIndex = '630'; pane.style.pointerEvents = 'none'; }
    marker.current = L.marker(RWY18_MID, { pane: 'wind-vectors', interactive: false, keyboard: false, icon: L.divIcon({ className: 'wind-vectors', iconSize: [SIZE, SIZE], html: '' }) }).addTo(map);
    return () => { marker.current?.remove(); marker.current = null; };
  }, [map]);
  useEffect(() => {
    marker.current?.setIcon(L.divIcon({ className: 'wind-vectors', iconSize: [SIZE, SIZE], iconAnchor: [C, C], html: frame.eastKt === null ? '' : svg(frame, keys) }));
  }, [frame, keys, map]);
  return null;
}
