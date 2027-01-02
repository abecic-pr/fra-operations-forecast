import { useEffect, useState } from 'react';
import type { Aircraft } from './AirTraffic';
import type { State } from './data/ops';
import { metres, taxiwayAt, toLine, type Taxiways } from './data/ground';

/** Types, formats and small calculations shared by the operations console and its maps. */
export type Ref = '07L/25R' | '07C/25C' | '07R/25L' | '18';
export type Selection = { kind: 'runway'; id: Ref } | { kind: 'aircraft'; id: string } | { kind: 'flight'; id: string } | { kind: 'data' | 'direction'; id: '' } | null;
export type View = 'decisions' | 'all' | 'ground' | 'air';
export type Sample = { t: string; ws: number; wd: number | null; gust: number | null; od: '07' | '25' | null; r18: State; s07: State; s25: State; certainty: number | null; p18: number | null; measured: boolean };
export type Geometry = { runways: { ref: Ref; line: [number, number][] }[]; piers: { name: string; lat: number; lon: number }[] };

export const REFS: Ref[] = ['07L/25R', '07C/25C', '07R/25L', '18'];
export const TEXT = '#eef0f3', BLUE = '#8fbcff', RED = '#ee7a7a', AMBER = '#f0a848', MUTED = '#a3abb6', GREEN = '#4cc38a';
export const PLANE = 'M0 -11 L2 -3 L10 2 L10 4 L2 2 L1.5 7 L4 9.5 L4 11 L0 10 L-4 11 L-4 9.5 L-1.5 7 L-2 2 L-10 4 L-10 2 L-2 -3 Z';
export const p2 = (n: number) => String(n).padStart(2, '0');
export const hm = (t: string | number) => { const d = new Date(t); return `${p2(d.getUTCHours())}:${p2(d.getUTCMinutes())}`; };
export const day = (t: string | number) => new Date(t).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', timeZone: 'UTC' });
export const dt = (t: string | number) => `${day(t)} ${hm(t)}`;
export const fx = (v: number | null | undefined, k = 0) => v == null ? '–' : (Math.abs(v) < .05 ? 0 : v).toFixed(k);
export const age = (ms: number) => ms < 0 ? '0 s' : ms < 120_000 ? `${Math.round(ms / 1000)} s` : ms < 7_200_000 ? `${Math.round(ms / 60_000)} min` : `${Math.round(ms / 3_600_000)} h`;
/** Head wind on a heading in kt; negative is tail wind. */
export const head = (s: { ws: number; wd: number | null }, hdg: number) => s.wd === null ? null : s.ws * Math.cos((s.wd - hdg) * Math.PI / 180);
export const cross = (speed: number, wd: number | null, hdg: number) => wd === null ? null : Math.abs(speed * Math.sin((wd - hdg) * Math.PI / 180));
export const heading = (od: '07' | '25' | null) => od === '07' ? 70 : 250;
export const ident = (a: Aircraft) => a.board_flight?.number ?? a.callsign ?? a.registration ?? a.hex.toUpperCase();
/** ADS-B sends pressure altitude (1013 hPa). Below the transition altitude it is converted to height above sea level with the measured QNH. */
export const aboveSea = (a: Aircraft, qnh: number | null) => a.altitude_ft! + ((qnh ?? 1013.25) - 1013.25) * 27.3;
export const altitude = (a: Aircraft, qnh: number | null) => a.altitude_ft === null ? '–' : aboveSea(a, qnh) < 5000 ? `${(Math.max(0, Math.round(aboveSea(a, qnh) / 50)) * 50).toLocaleString('en-GB')} ft` : `FL${String(Math.round(a.altitude_ft / 100)).padStart(3, '0')}`;
export const speed = (a: Aircraft) => a.ground_speed_kt === null ? '–' : a.on_ground && a.ground_speed_kt < 3 ? 'stopped' : `${Math.round(a.ground_speed_kt)} kt`;

export function useGeometry() {
  const [value, setValue] = useState<Geometry | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    fetch('/data/frankfurt-airport.geojson', { signal: controller.signal }).then(r => { if (!r.ok) throw Error(); return r.json(); }).then(data => setValue({
      runways: data.features.filter((f: any) => f.properties.aeroway === 'runway' && f.geometry.type === 'LineString').map((f: any) => ({ ref: f.properties.ref, line: f.geometry.coordinates.map((c: number[]) => [c[1], c[0]]) })),
      piers: data.features.filter((f: any) => f.properties.aeroway === 'terminal' && f.properties.name).map((f: any) => { const c: number[][] = f.geometry.coordinates[0]; return { name: String(f.properties.name).replace('Terminal 1 ', '').replace('Flugsteig', 'Pier'), lon: c.reduce((s, p) => s + p[0], 0) / c.length, lat: c.reduce((s, p) => s + p[1], 0) / c.length }; }),
    })).catch(() => {});
    return () => controller.abort();
  }, []);
  return value;
}

/** Where an aircraft on the ground is: the runway, the nearest named taxiway within 30 m, a stand, else the nearest pier within 350 m. */
export function place(a: Aircraft, geometry: Geometry | null, map: Taxiways | null) {
  if (a.runway_observation) return `runway ${a.runway_observation.runway}`;
  const { latitude: lat, longitude: lon } = a, runway = geometry?.runways.find(r => toLine(lat, lon, r.line).d < 30);
  if (runway) return `runway ${runway.ref}`;
  const stand = map?.stands.map(([name, y, x]) => ({ name, d: metres(lat, lon, y, x) })).sort((x, y) => x.d - y.d)[0];
  if (stand && stand.d < 40 && (a.ground_speed_kt ?? 0) < 3) return `stand ${stand.name}`;
  const taxiway = taxiwayAt(map, lat, lon);
  if (taxiway) return `taxiway ${taxiway}`;
  const near = geometry?.piers.map(p => ({ p, d: metres(lat, lon, p.lat, p.lon) })).sort((x, y) => x.d - y.d)[0];
  return near && near.d < 350 ? near.p.name : 'apron';
}

export type RunwayInfo = { ref: Ref; end: string; landing: boolean; limit: number; heading: number; state: State; tail: number | null; cross: number | null };
export function runwayInfo(ref: Ref, s: Sample): RunwayInfo {
  const landing = ref === '07L/25R' || ref === '07R/25L', hdg = ref === '18' ? 180 : heading(s.od), h = head(s, hdg);
  return { ref, landing, heading: hdg, limit: landing ? 10 : 15, end: ref === '18' ? '18' : s.od ? ref.split('/').find(e => e.startsWith(s.od!))! : ref,
    state: ref === '18' ? s.r18 : s.od === '07' ? s.s07 : s.od === '25' ? s.s25 : 'unknown', tail: h === null || (ref !== '18' && !s.od) ? null : Math.max(0, -h), cross: ref !== '18' && !s.od ? null : cross(s.gust ?? s.ws, s.wd, hdg) };
}
