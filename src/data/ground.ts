import { useEffect, useRef, useState } from 'react';
import type { Aircraft, AircraftData, RunwayEvent } from '../AirTraffic';

/** Ground side of the operations console: taxiway map, taxi-route forecast and the ground-time clock. */
export type Direction = '07' | '25';
export type TaxiRoute = { path: [number, number][]; taxiways: string[]; length_m: number; line_up_s: { median: number; from: number; to: number; n: number } | null };
export type TaxiForecast = { hex: string; observed_at: string; phase: 'departure' | 'arrival' | 'unknown'; directions: Partial<Record<Direction, { excluded: string | null; runways: string[] }>>; routes: Record<string, TaxiRoute> };
export type TaxiData = { generated_at: string; source_status: string; aircraft: TaxiForecast[]; model: { version: string; trained_days: number; evaluation: { test_days: number; departures: number; points_on_route: number; points_on_route_shortest_path: number; line_up_error_s: number; line_up_error_s_constant: number } } };
export type Taxiways = { taxiways: [string | null, [number, number][]][]; stands: [string, number, number][] };

const KY = 110_540, KX = 111_320 * Math.cos(50.0333 * Math.PI / 180);
export const metres = (aLat: number, aLon: number, bLat: number, bLon: number) => Math.hypot((aLat - bLat) * KY, (aLon - bLon) * KX);
/** Distance from a point to a line of [lat, lon] points, and the index of the nearest segment's end. */
export function toLine(lat: number, lon: number, line: [number, number][]) {
  let best = Infinity, end = 1;
  for (let i = 1; i < line.length; i++) {
    const [aLat, aLon] = line[i - 1], dx = (line[i][1] - aLon) * KX, dy = (line[i][0] - aLat) * KY, x = (lon - aLon) * KX, y = (lat - aLat) * KY;
    const t = Math.max(0, Math.min(1, (x * dx + y * dy) / (dx * dx + dy * dy || 1))), d = Math.hypot(t * dx - x, t * dy - y);
    if (d < best - .5) { best = d; end = i; }
  }
  return { d: best, end };
}
export function taxiwayAt(map: Taxiways | null, lat: number, lon: number) {
  let best = 30, name: string | null = null;
  for (const [ref, line] of map?.taxiways ?? []) if (ref) { const { d } = toLine(lat, lon, line); if (d < best) { best = d; name = ref; } }
  return name;
}

export function useTaxiways() {
  const [value, setValue] = useState<Taxiways | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    fetch('/data/frankfurt-taxiways.json', { signal: controller.signal }).then(r => { if (!r.ok) throw Error(); return r.json(); }).then(setValue).catch(() => {});
    return () => controller.abort();
  }, []);
  return value;
}

/** Route forecasts, polled every 10 s. An older snapshot (another server instance) never replaces a newer one. */
export function useTaxiRoutes() {
  const [data, setData] = useState<TaxiData | null>(null), [error, setError] = useState<string | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    let busy = false;
    const load = async () => {
      if (busy || document.hidden) return;
      busy = true;
      try {
        const r = await fetch('/api/taxi-routes', { signal: controller.signal, cache: 'no-store' });
        if (!r.ok) throw new Error(`HTTP ${r.status}`);
        const next = await r.json() as TaxiData;
        if (next.source_status !== 'available') throw new Error('ADS-B source unavailable');
        setData(old => old && Date.parse(old.generated_at) > Date.parse(next.generated_at) ? old : next); setError(null);
      } catch (reason: any) { if (reason.name !== 'AbortError') setError(String(reason.message ?? reason)); } finally { busy = false; }
    };
    void load();
    const timer = window.setInterval(() => void load(), 10_000);
    document.addEventListener('visibilitychange', load);
    return () => { controller.abort(); window.clearInterval(timer); document.removeEventListener('visibilitychange', load); };
  }, []);
  return { data, error };
}

/** One stay on the ground, timed from received positions. exact: the landing was seen; otherwise the time is a minimum. */
export type Stay = { a: Aircraft; since: number; exact: boolean; moved: boolean; last: number; parts: { taxi: boolean; from: number; to: number }[]; track: [number, number, number][] };
const KEEP = 25 * 60_000, GAP = 120_000, STORE = 'ops-ground-v1';
export const stationary = (s: Stay) => s.parts.reduce((n, p) => p.taxi ? n : n + p.to - p.from, 0);

export function updateStays(stays: Map<string, Stay>, airborne: Map<string, number>, aircraft: Aircraft[], events: RunwayEvent[], now: number) {
  const lastEvent = new Map<string, RunwayEvent>();
  for (const e of events) { const old = lastEvent.get(e.hex); if (!old || Date.parse(e.seen_at) > Date.parse(old.seen_at)) lastEvent.set(e.hex, e); }
  for (const a of aircraft) {
    const at = Date.parse(a.observed_at);
    if (!a.on_ground) { if (!(stays.get(a.hex)?.last! > at)) stays.delete(a.hex); airborne.set(a.hex, at); continue; }
    if (a.fra_related === false) continue;
    let s = stays.get(a.hex);
    if (s && at - s.last > KEEP) s = undefined;
    const taxi = (a.ground_speed_kt ?? 0) >= 3, event = lastEvent.get(a.hex), landed = event?.kind === 'landing' ? Date.parse(event.seen_at) : null, flew = airborne.get(a.hex);
    if (!s) { s = { a, since: at, exact: false, moved: false, last: 0, parts: [], track: [] }; stays.set(a.hex, s); if (flew && at - flew < 90_000) { s.since = flew; s.exact = true; } }
    if (!s.exact && landed !== null && landed <= at) { s.since = Math.min(landed, s.since); s.exact = true; }
    if (at <= s.last) continue;
    const part = s.parts[s.parts.length - 1], near = s.last > 0 && at - s.last <= GAP;
    if (part && near) { part.to = at; if (part.taxi !== taxi) s.parts.push({ taxi, from: at, to: at }); } else s.parts.push({ taxi, from: at, to: at });
    const old = s.track[s.track.length - 1];
    if (!old || metres(old[1], old[2], a.latitude, a.longitude) > 15) { s.track.push([at, a.latitude, a.longitude]); if (s.track.length > 500) s.track.shift(); }
    s.a = a; s.last = at; s.moved ||= taxi;
  }
  for (const [hex, s] of stays) if (now - s.last > KEEP) stays.delete(hex);
  for (const [hex, at] of airborne) if (now - at > 10 * 60_000) airborne.delete(hex);
}

/** Ground-time clock for every aircraft received on the ground. It survives a reload of the page, but only runs while the console is open. */
export function useStays(data: AircraftData | null, events: RunwayEvent[], now: number) {
  const ref = useRef<Map<string, Stay> | null>(null), airborne = useRef(new Map<string, number>()), done = useRef<AircraftData | null>(null), saved = useRef(0);
  if (!ref.current) {
    ref.current = new Map();
    try { for (const [hex, s] of JSON.parse(sessionStorage.getItem(STORE) ?? '[]') as [string, Stay][]) if (now - s.last < KEEP) ref.current.set(hex, s); } catch { /* nothing usable stored: the clocks start new */ }
  }
  if (data && data !== done.current) { done.current = data; updateStays(ref.current, airborne.current, data.aircraft, events, now); }
  useEffect(() => {
    if (!data || Date.now() - saved.current < 15_000) return;
    saved.current = Date.now();
    try { sessionStorage.setItem(STORE, JSON.stringify([...ref.current!])); } catch { /* storage full or blocked: a reload restarts the clocks */ }
  }, [data]);
  return ref.current;
}
