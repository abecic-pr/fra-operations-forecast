import { useEffect, useRef, useState } from 'react';
import { adaptDirectionChange } from './directionChange';

/** Live inputs of the operations console. Each source loads on its own and keeps its own time stamp. */
export type Point = {
  t: string; ws: number; wd: number; gust: number | null; temp: number | null;
  od: '07' | '25' | null; r18: State; s07: State; s25: State; certainty: number | null; p18: number | null;
};
export type State = 'usable' | 'not_usable' | 'unknown';
export type Current = { t: string; ws: number; wd: number | null; gust: number | null; temp: number | null; qnh: number | null; visibility: string | null; clouds: string | null };
export type Change = { status: string; earliest: string | null; latest: string | null };
export type Forecast = { generatedAt: string; model: string; points: Point[]; current: Current | null; change: Change };
export type BoardFlight = { id: string; number: string; operation: 'landing' | 'departure'; airport: string; type: string | null; scheduled: string | null; estimated: string | null; status: string };
export type Board = { generatedAt: string; flights: BoardFlight[] };

const num = (v: unknown) => typeof v === 'number' && Number.isFinite(v) ? v : null;
const state = (v: unknown): State => v === 'usable' || v === 'not_usable' ? v : 'unknown';
const direction = (v: unknown) => v === '07' || v === '25' ? v : null;

export function adaptForecast(raw: any): Forecast {
  if (!Array.isArray(raw?.forecast) || !Number.isFinite(Date.parse(raw.generated_at))) throw new Error('Invalid forecast');
  const points: Point[] = raw.forecast.flatMap((r: any) => {
    const ws = num(r.wind_speed_kt), wd = num(r.wind_from_deg_true);
    if (ws === null || wd === null || !Number.isFinite(Date.parse(r.valid_time))) return [];
    return [{ t: r.valid_time, ws, wd, gust: num(r.wind_gust_kt), temp: num(r.temperature_c), od: direction(r.direction_forecast?.operating_direction) ?? direction(r.operating_direction),
      r18: state(r.rwy18_weather_state), s07: state(r.runway_wind?.['07']?.weather_state), s25: state(r.runway_wind?.['25']?.weather_state),
      certainty: num(r.direction_forecast?.certainty_score), p18: num(r.p_rwy18_weather_usable) }];
  });
  const m = raw.current_weather, ws = num(m?.wind_speed_kt), change = raw.operating_direction_outlook?.next_change ?? raw.next_operating_direction_change;
  return {
    generatedAt: raw.generated_at, model: String(raw.forecast[0]?.model ?? 'unknown').toUpperCase().replace('_', '-'), points,
    current: m && ws !== null ? { t: m.valid_time, ws, wd: num(m.wind_from_deg_true), gust: num(m.wind_gust_kt), temp: num(m.temperature_c), qnh: num(m.qnh_hpa), visibility: m.visibility_raw == null ? null : String(m.visibility_raw),
      clouds: Array.isArray(m.cloud_layers) && m.cloud_layers.length ? m.cloud_layers.map((c: any) => `${c.cover}${num(c.base) === null ? '' : ` ${c.base.toLocaleString('en-GB')} ft`}`).join(', ') : null } : null,
    change: { status: String(change?.status ?? 'unknown'), earliest: change?.earliest ?? null, latest: change?.latest ?? null },
  };
}

export function adaptBoard(raw: any): Board {
  if (!Array.isArray(raw?.flights) || !Number.isFinite(Date.parse(raw.generated_at))) throw new Error('Invalid flight board');
  const flights: BoardFlight[] = raw.flights.flatMap((f: any) => typeof f?.id !== 'string' || (f.operation !== 'landing' && f.operation !== 'departure') || !(f.estimated_at || f.scheduled_at) ? [] :
    [{ id: f.id, number: String(f.number), operation: f.operation, airport: String(f.airport ?? ''), type: f.aircraft_type ?? null, scheduled: f.scheduled_at ?? null, estimated: f.estimated_at ?? null, status: String(f.status ?? '') }]);
  return { generatedAt: raw.generated_at, flights: flights.sort((a, b) => boardTime(a) - boardTime(b)) };
}
export const boardTime = (f: BoardFlight) => Date.parse(f.estimated ?? f.scheduled!);

/** Device clock, corrected by the server's Date header when it is clearly wrong. */
let clockOffset = 0;
export const serverNow = () => Date.now() + clockOffset;
function calibrate(response: Response, sent: number) {
  const header = Date.parse(response.headers.get('date') ?? '');
  if (!Number.isFinite(header) || response.headers.get('age')) return;
  const offset = header + 500 - (sent + Date.now()) / 2;
  clockOffset = Math.abs(offset) > 2000 ? offset : 0; // the header has whole seconds only
}

/** Ticks on the full second, so the displayed second changes when the real one does. */
export function useClock() {
  const [now, setNow] = useState(serverNow);
  useEffect(() => {
    let timer = 0;
    const tick = () => { const t = serverNow(); setNow(t); timer = window.setTimeout(tick, 1000 - t % 1000 + 5); };
    tick();
    return () => window.clearTimeout(timer);
  }, []);
  return now;
}

/** Polls one endpoint. An older snapshot (another server instance) never replaces a newer one. */
function usePolled<T extends { generatedAt: string }>(url: string, adapt: (raw: any) => T, everyMs: number, version: number) {
  const [data, setData] = useState<T | null>(null), [error, setError] = useState<string | null>(null), adapter = useRef(adapt);
  useEffect(() => {
    const controller = new AbortController();
    let busy = false;
    const load = async () => {
      if (busy) return;
      busy = true;
      try {
        const sent = Date.now(), response = await fetch(url, { signal: controller.signal, cache: 'no-store' });
        calibrate(response, sent);
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        const next = adapter.current(await response.json());
        setData(old => old && Date.parse(old.generatedAt) > Date.parse(next.generatedAt) ? old : next); setError(null);
      } catch (reason: any) { if (reason.name !== 'AbortError') setError(String(reason.message ?? reason)); } finally { busy = false; }
    };
    void load();
    const timer = window.setInterval(() => { if (!document.hidden) void load(); }, everyMs);
    const visible = () => { if (!document.hidden) void load(); };
    document.addEventListener('visibilitychange', visible);
    return () => { controller.abort(); window.clearInterval(timer); document.removeEventListener('visibilitychange', visible); };
  }, [url, everyMs, version]);
  return { data, error };
}

export const useDirectionChange = () => usePolled('/api/direction-change', adaptDirectionChange, 30_000, 0);

const REFRESH_MS = 10 * 60_000;
export function useOpsData() {
  const [version, setVersion] = useState(0);
  const forecast = usePolled('/api/forecast', adaptForecast, 60_000, version), board = usePolled('/api/traffic', adaptBoard, 60_000, version);
  useEffect(() => { // asks the server to collect new weather and board data, as the other views do
    const controller = new AbortController();
    const refresh = () => { if (!document.hidden) fetch('/api/refresh', { method: 'POST', headers: { 'X-FRA-Refresh': '1' }, signal: controller.signal }).then(r => { if (r.ok) setVersion(v => v + 1); }).catch(() => {}); };
    const timer = window.setInterval(refresh, REFRESH_MS);
    return () => { controller.abort(); window.clearInterval(timer); };
  }, []);
  return { forecast, board };
}
