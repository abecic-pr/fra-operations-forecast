import { useEffect, useState } from 'react';
import { CROSSWIND_LIMIT_KT, DEPARTURE_LIMIT_KT, type WindFrame } from './wind';

/** Wind quantities that can be drawn for runway 18 (heading 180°). All knots, from the same frame. */
export type WindSeriesKey = 'tailwind' | 'headwind' | 'crosswind' | 'gustCrosswind' | 'speed' | 'gust';
export type WindSeries = { key: WindSeriesKey; label: string; dark: string; light: string; limit?: { kt: number; label: string }; value: (f: WindFrame) => number | null };

// Categorical slots in fixed order (dataviz reference palette); green is kept for measured values.
export const WIND_SERIES: WindSeries[] = [
  { key: 'tailwind', label: 'Tailwind', dark: '#338ced', light: '#257de0', limit: { kt: DEPARTURE_LIMIT_KT, label: 'Departure limit · 15 kt' }, value: f => f.tailwindKt },
  { key: 'headwind', label: 'Headwind', dark: '#e76624', light: '#f47230', value: f => f.northKt === null ? null : Math.max(0, f.northKt) },
  { key: 'crosswind', label: 'Crosswind', dark: '#00a888', light: '#00b894', limit: { kt: CROSSWIND_LIMIT_KT, label: 'Crosswind limit · 40 kt' }, value: f => f.crosswindKt },
  { key: 'gustCrosswind', label: 'Gust crosswind', dark: '#d28e05', light: '#f2a600', limit: { kt: CROSSWIND_LIMIT_KT, label: 'Crosswind limit · 40 kt' }, value: f => f.gustCrosswindKt },
  { key: 'speed', label: 'Wind speed', dark: '#e24d8b', light: '#ee7fac', value: f => f.eastKt === null || f.northKt === null ? null : Math.hypot(f.eastKt, f.northKt) },
  { key: 'gust', label: 'Gusts', dark: '#9887ef', light: '#6a4ce2', value: f => f.gustKt },
];
export const seriesOf = (key: WindSeriesKey) => WIND_SERIES.find(s => s.key === key)!;

/** Toggle one series; at least one stays selected. Order always follows WIND_SERIES. */
export function toggleSeries(selected: WindSeriesKey[], key: WindSeriesKey): WindSeriesKey[] {
  const next = selected.includes(key) ? selected.filter(k => k !== key) : [...selected, key];
  return next.length ? WIND_SERIES.map(s => s.key).filter(k => next.includes(k)) : selected;
}
export const ALL_SERIES = WIND_SERIES.map(s => s.key);

/** Limit lines for the selected series, one per value, coloured like the series they apply to. */
export function limitsFor(selected: WindSeriesKey[]) {
  const limits = new Map<number, { label: string; colors: string[] }>();
  for (const key of selected) {
    const s = seriesOf(key), l = s.limit; if (!l) continue;
    const known = limits.get(l.kt) ?? { label: l.label, colors: [] };
    known.colors.push(s.dark); limits.set(l.kt, known);
  }
  return [...limits].map(([kt, { label, colors }]) => ({ kt, label, colors }));
}

/** The selected series, shared by the forecast chart and the map (same browser, kept in localStorage). */
const STORE = 'fra.windSeries', EVENT = 'fra-wind-series';
function readSeries(): WindSeriesKey[] {
  try { const v = JSON.parse(localStorage.getItem(STORE) ?? '[]'); const keys = Array.isArray(v) ? ALL_SERIES.filter(k => v.includes(k)) : []; return keys.length ? keys : ['tailwind']; }
  catch { return ['tailwind']; }
}
export function useWindSeries(): [WindSeriesKey[], (keys: WindSeriesKey[]) => void] {
  const [keys, setKeys] = useState<WindSeriesKey[]>(readSeries);
  useEffect(() => { const sync = () => setKeys(readSeries()); window.addEventListener(EVENT, sync); return () => window.removeEventListener(EVENT, sync); }, []);
  return [keys, (next) => { try { localStorage.setItem(STORE, JSON.stringify(next)); } catch { /* private mode */ } setKeys(next); window.dispatchEvent(new Event(EVENT)); }];
}

/** Upper bound of the y axis, zoomed to the data: 20 % headroom, at least 8 kt. A limit is drawn only when the data
 * come within 60 % of it; limits further up are shown as a note at the top edge instead of squashing the chart. */
export function axisMax(values: number[], limits: number[]) {
  const top = Math.max(0, ...values);
  const near = limits.filter(l => top >= l * 0.6);
  const raw = Math.max(top * 1.2, 8, ...near.map(l => l + 3));
  const step = tickStep(raw);
  return Math.ceil(raw / step) * step;
}
const tickStep = (max: number) => max > 30 ? 10 : max > 12 ? 5 : 2;
export const ticks = (max: number) => { const step = tickStep(max); return Array.from({ length: Math.floor(max / step) + 1 }, (_, i) => i * step); };
