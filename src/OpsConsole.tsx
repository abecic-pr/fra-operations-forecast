import { useEffect, useMemo, useRef, useState, type KeyboardEvent, type PointerEvent, type ReactNode } from 'react';
import L from 'leaflet';
import 'leaflet/dist/leaflet.css';
import './ops.css';
import { advanced, fresh, useAircraft, type Aircraft, type AircraftData } from './AirTraffic';
import { useOperationsLive } from './OperationsLive';
import { boardTime, useClock, useOpsData, type BoardFlight, type Point, type State } from './data/ops';

/** Operations console: one airport state, one point in time, one selected object. Colour marks deviations only. */
type Ref = '07L/25R' | '07C/25C' | '07R/25L' | '18';
type Selection = { kind: 'runway'; id: Ref } | { kind: 'aircraft'; id: string } | { kind: 'flight'; id: string } | { kind: 'data'; id: '' } | null;
type Tab = 'ground' | 'air' | 'landing' | 'departure';
type Sample = { t: string; ws: number; wd: number | null; gust: number | null; od: '07' | '25' | null; r18: State; s07: State; s25: State; certainty: number | null; p18: number | null; measured: boolean };
type Geometry = { runways: { ref: Ref; line: [number, number][] }[]; piers: { name: string; lat: number; lon: number }[] };

const REFS: Ref[] = ['07L/25R', '07C/25C', '07R/25L', '18'];
const TEXT = '#eef0f3', BLUE = '#8fbcff', RED = '#ee7a7a', AMBER = '#f0a848', MUTED = '#a3abb6';
const PLANE = 'M0 -11 L2 -3 L10 2 L10 4 L2 2 L1.5 7 L4 9.5 L4 11 L0 10 L-4 11 L-4 9.5 L-1.5 7 L-2 2 L-10 4 L-10 2 L-2 -3 Z';
const p2 = (n: number) => String(n).padStart(2, '0');
const hm = (t: string | number) => { const d = new Date(t); return `${p2(d.getUTCHours())}:${p2(d.getUTCMinutes())}`; };
const day = (t: string | number) => new Date(t).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', timeZone: 'UTC' });
const dt = (t: string | number) => `${day(t)} ${hm(t)}`;
const fx = (v: number | null | undefined, k = 0) => v == null ? '–' : (Math.abs(v) < .05 ? 0 : v).toFixed(k);
const age = (ms: number) => ms < 0 ? '0 s' : ms < 120_000 ? `${Math.round(ms / 1000)} s` : ms < 7_200_000 ? `${Math.round(ms / 60_000)} min` : `${Math.round(ms / 3_600_000)} h`;
/** Head wind on a heading in kt; negative is tail wind. */
const head = (s: { ws: number; wd: number | null }, hdg: number) => s.wd === null ? null : s.ws * Math.cos((s.wd - hdg) * Math.PI / 180);
const cross = (speed: number, wd: number | null, hdg: number) => wd === null ? null : Math.abs(speed * Math.sin((wd - hdg) * Math.PI / 180));
const heading = (od: '07' | '25' | null) => od === '07' ? 70 : 250;
const ident = (a: Aircraft) => a.board_flight?.number ?? a.callsign ?? a.registration ?? a.hex.toUpperCase();
/** ADS-B sends pressure altitude (1013 hPa). Below the transition altitude it is converted to height above sea level with the measured QNH. */
const aboveSea = (a: Aircraft, qnh: number | null) => a.altitude_ft! + ((qnh ?? 1013.25) - 1013.25) * 27.3;
const altitude = (a: Aircraft, qnh: number | null) => a.altitude_ft === null ? '–' : aboveSea(a, qnh) < 5000 ? `${(Math.round(aboveSea(a, qnh) / 50) * 50).toLocaleString('en-GB')} ft` : `FL${String(Math.round(a.altitude_ft / 100)).padStart(3, '0')}`;
const speed = (a: Aircraft) => a.ground_speed_kt === null ? '–' : a.on_ground && a.ground_speed_kt < 3 ? 'stopped' : `${Math.round(a.ground_speed_kt)} kt`;
const metres = (aLat: number, aLon: number, bLat: number, bLon: number) => Math.hypot((aLat - bLat) * 110_540, (aLon - bLon) * 111_320 * Math.cos(aLat * Math.PI / 180));

function useGeometry() {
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

/** Where an aircraft on the ground is: the runway its own track shows, else the nearest pier within 350 m. */
function place(a: Aircraft, geometry: Geometry | null) {
  if (a.runway_observation) return `on ${a.runway_observation.runway}`;
  const near = geometry?.piers.map(p => ({ p, d: metres(a.latitude, a.longitude, p.lat, p.lon) })).sort((x, y) => x.d - y.d)[0];
  return near && near.d < 350 ? near.p.name : 'taxiway or apron';
}

type RunwayInfo = { ref: Ref; end: string; landing: boolean; limit: number; heading: number; state: State; tail: number | null; cross: number | null };
function runwayInfo(ref: Ref, s: Sample): RunwayInfo {
  const landing = ref === '07L/25R' || ref === '07R/25L', hdg = ref === '18' ? 180 : heading(s.od), h = head(s, hdg);
  return { ref, landing, heading: hdg, limit: landing ? 10 : 15, end: ref === '18' ? '18' : s.od ? ref.split('/').find(e => e.startsWith(s.od!))! : ref,
    state: ref === '18' ? s.r18 : s.od === '07' ? s.s07 : s.od === '25' ? s.s25 : 'unknown', tail: h === null || (ref !== '18' && !s.od) ? null : Math.max(0, -h), cross: ref !== '18' && !s.od ? null : cross(s.gust ?? s.ws, s.wd, hdg) };
}

function ConsoleMap({ geometry, sample, aircraft, qnh, now, selection, onSelect, focus }: { qnh: number | null; geometry: Geometry | null; sample: Sample | null; aircraft: Aircraft[]; now: number; selection: Selection; onSelect: (s: Selection) => void; focus: { hex: string; n: number } | null }) {
  const host = useRef<HTMLDivElement>(null), [map, setMap] = useState<L.Map | null>(null), [tileError, setTileError] = useState(false), [moved, setMoved] = useState(false);
  const planes = useRef(new Map<string, { marker: L.Marker; key: string }>()), select = useRef(onSelect), latest = useRef(aircraft), auto = useRef(true);
  select.current = onSelect; latest.current = aircraft;
  const bounds = useMemo(() => geometry ? L.latLngBounds(geometry.runways.flatMap(r => r.line)) : null, [geometry]);
  const home = () => { if (map && bounds) { auto.current = true; map.fitBounds(bounds, { paddingTopLeft: [100, 60], paddingBottomRight: [130, 40], animate: false }); setMoved(false); } };
  useEffect(() => {
    if (!host.current) return;
    const instance = L.map(host.current, { zoomControl: false, zoomSnap: .25, minZoom: 8, attributionControl: false }).setView([50.035, 8.55], 13);
    L.control.attribution({ prefix: false }).addTo(instance);
    L.tileLayer('https://services.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}', { maxZoom: 18, attribution: 'Imagery © Esri, Vantor, Earthstar Geographics · Runways © OpenStreetMap · Aircraft adsb.lol' }).on('tileerror', () => setTileError(true)).on('tileload', () => setTileError(false)).addTo(instance);
    instance.on('dragstart', () => { auto.current = false; setMoved(true); });
    const touched = () => { auto.current = false; setMoved(true); };
    host.current.addEventListener('wheel', touched, { passive: true });
    const observer = new ResizeObserver(() => instance.invalidateSize({ animate: false })); observer.observe(host.current);
    const element = host.current; setMap(instance);
    return () => { observer.disconnect(); element.removeEventListener('wheel', touched); planes.current.clear(); instance.remove(); setMap(null); };
  }, []);
  useEffect(() => { if (!map || !bounds) return; home(); const again = () => { if (auto.current) home(); }; map.on('resize', again); return () => { map.off('resize', again); }; }, [map, bounds]);

  const od = sample?.od ?? null, state18 = sample?.r18, state = od === '07' ? sample?.s07 : sample?.s25, chosen = selection?.kind === 'runway' ? selection.id : null;
  useEffect(() => {
    if (!map || !geometry || !sample) return;
    const group = L.layerGroup().addTo(map);
    for (const { ref, line } of geometry.runways) {
      const info = runwayInfo(ref, sample), known = ref === '18' || !!od, bad = info.state === 'not_usable', color = bad ? RED : chosen === ref ? BLUE : TEXT;
      const ends = [line[0], line[line.length - 1]], along = (p: [number, number]) => ref === '18' ? -p[0] : od === '07' ? p[1] : -p[1];
      const [from, to] = along(ends[0]) < along(ends[1]) ? ends : [ends[1], ends[0]], pick = () => select.current({ kind: 'runway', id: ref });
      L.polyline([from, to], { color, weight: 2.5, opacity: 1 }).on('click', pick).addTo(group);
      if (known) {
        const angle = Math.atan2((to[1] - from[1]) * Math.cos(from[0] * Math.PI / 180), to[0] - from[0]) * 180 / Math.PI;
        L.marker(to, { interactive: false, keyboard: false, icon: L.divIcon({ className: '', iconSize: [16, 16], iconAnchor: [8, 8], html: `<svg width="16" height="16" viewBox="-8 -8 16 16" style="overflow:visible;transform:rotate(${angle}deg)"><path d="M-6 7L0 0L6 7" fill="none" stroke="${color}" stroke-width="2.5"/></svg>` }) }).addTo(group);
      }
      const side = ref === '18' ? 'top' : od === '07' ? 'left' : 'right', use = bad ? 'not usable' : info.landing ? 'Landing' : 'Departure';
      L.marker(from, { keyboard: true, title: `Runway ${ref}`, zIndexOffset: 500, icon: L.divIcon({ className: `ops-label is-${side}`, iconSize: [0, 0], html: `<span style="color:${color}"><b>${info.end}</b>${known ? ` ${use}` : ''}</span>` }) }).on('click', pick).addTo(group);
    }
    return () => { group.remove(); };
  }, [map, geometry, od, state18, state, chosen]);

  useEffect(() => {
    if (!map) return;
    const seen = new Set<string>();
    for (const a of aircraft) {
      seen.add(a.hex);
      const at = advanced(a, now), on = selection?.kind === 'aircraft' && selection.id === a.hex, color = on ? BLUE : TEXT, key = `${Math.round(a.track_deg ?? 0)}|${ident(a)}|${a.on_ground ? '' : altitude(a, qnh)}|${on}`, old = planes.current.get(a.hex);
      const icon = () => { const element = document.createElement('span'); element.style.color = color; element.innerHTML = `<svg width="20" height="20" viewBox="-12 -12 24 24" style="transform:rotate(${Number(a.track_deg ?? 0)}deg)"><path d="${PLANE}" fill="currentColor" stroke="#0d0f11" stroke-width="1.4"/></svg>`; const label = document.createElement('i'); label.textContent = `${ident(a)}${a.on_ground ? '' : ` ${altitude(a, qnh)}`}`; element.append(label); return L.divIcon({ className: 'ops-plane', iconSize: [20, 20], iconAnchor: [10, 10], html: element }); };
      if (old) { old.marker.setLatLng(at); if (old.key !== key) { old.marker.setIcon(icon()); old.key = key; } }
      else planes.current.set(a.hex, { key, marker: L.marker(at, { icon: icon(), title: ident(a), zIndexOffset: 1000 }).on('click', () => select.current({ kind: 'aircraft', id: a.hex })).addTo(map) });
    }
    for (const [hex, item] of planes.current) if (!seen.has(hex)) { item.marker.remove(); planes.current.delete(hex); }
  }, [map, aircraft, qnh, now, selection]);

  useEffect(() => {
    const a = focus && latest.current.find(x => x.hex === focus.hex);
    if (!map || !a) return;
    const at = advanced(a, Date.now()); auto.current = false; setMoved(true);
    map.setView(at, a.on_ground ? Math.max(map.getZoom(), 15) : Math.min(map.getZoom(), 12), { animate: true });
  }, [map, focus]);

  const zoom = (by: number) => { auto.current = false; setMoved(true); map?.setZoom(map.getZoom() + by); };
  return <section className="ops-map" aria-label="Map">
    <div ref={host} className="ops-map-host"/>
    {sample && sample.wd !== null && <div className="ops-wind"><svg width="20" height="20" viewBox="-10 -10 20 20" aria-hidden="true" style={{ transform: `rotate(${sample.wd}deg)` }}><path d="M0 -8V8M-4 3L0 8L4 3" fill="none" stroke="currentColor" strokeWidth="1.6"/></svg>Wind {fx(sample.wd)}° {fx(sample.ws)} kt</div>}
    <div className="ops-zoom"><button aria-label="Zoom in" onClick={() => zoom(1)}>+</button><button aria-label="Zoom out" onClick={() => zoom(-1)}>−</button>
      {moved && <button aria-label="Show all runways" title="Show all runways" onClick={home}><svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true"><path d="M1 5V1h4M9 1h4v4M13 9v4H9M5 13H1V9" fill="none" stroke="currentColor" strokeWidth="1.5"/></svg></button>}</div>
    {tileError && <p className="ops-map-note">Satellite image not loading</p>}
  </section>;
}

type Row = { key: string; a: string; b: string; c: string; warn?: boolean; on: boolean; pick: () => void };

export default function OpsConsole({ onBack }: { onBack: () => void }) {
  const now = useClock(), { forecast, board } = useOpsData(), { data: polled, error: adsbError } = useAircraft(true), ops = useOperationsLive(), geometry = useGeometry();
  const [at, setAt] = useState<string | null>(null), [selection, setSelection] = useState<Selection>(null), [tab, setTab] = useState<Tab>('ground'), [focus, setFocus] = useState<{ hex: string; n: number } | null>(null);
  // A failed poll keeps the last received positions; they age visibly and drop out after 90 s.
  const received = useRef<AircraftData | null>(null);
  if (polled?.source.status === 'available' && (!received.current || Date.parse(polled.generated_at) >= Date.parse(received.current.generated_at))) received.current = polled;
  const adsb = received.current;
  const f = forecast.data, qnh = f?.current?.qnh ?? null, opened = useRef(now), reported = ops.data?.reported ?? null;
  const points = useMemo(() => f?.points.filter(p => Date.parse(p.t) > now) ?? [], [f, Math.floor(now / 60_000)]);
  const samples: Sample[] = useMemo(() => {
    const c = f?.current, list: Sample[] = points.map((p: Point) => ({ ...p, measured: false }));
    return c ? [{ t: c.t, ws: c.ws, wd: c.wd, gust: c.gust, od: reported?.operating_direction ?? null, r18: 'unknown', s07: 'unknown', s25: 'unknown', certainty: null, p18: null, measured: true }, ...list] : list;
  }, [f, points, reported?.operating_direction]);
  const found = at === null ? 0 : samples.findIndex(s => s.t === at), index = Math.max(0, found), sample = samples[index] ?? null, N = samples.length;
  const setIndex = (i: number) => { const s = samples[Math.max(0, Math.min(N - 1, i))]; if (s) setAt(s.measured ? null : s.t); };
  const when = !sample ? '' : sample.measured ? `Now, wind measured ${hm(sample.t)}` : `Forecast ${dt(sample.t)}`;

  // --- data ages: nothing old passes as live
  const sources = [
    { name: 'Aircraft', at: adsb?.generated_at ?? null, max: 30_000, from: 'adsb.lol, ADS-B' },
    { name: 'Direction', at: reported?.observed_at ?? null, max: 6 * 60_000, from: 'DFS via UNH', failed: reported?.status === 'stale' },
    { name: 'Measured wind', at: f?.current?.t ?? null, max: 45 * 60_000, from: 'METAR EDDF' },
    { name: 'Forecast', at: f?.generatedAt ?? null, max: 25 * 60_000, from: f?.model ?? '' },
    { name: 'Flight board', at: board.data?.generatedAt ?? null, max: 25 * 60_000, from: 'Frankfurt Airport' },
  ].map(s => ({ ...s, age: s.at ? now - Date.parse(s.at) : null })).map(s => ({ ...s, late: s.age === null || s.age > s.max || !!s.failed }));
  const late = sources.filter(s => s.late), starting = now - opened.current < 20_000 && late.length > 0 && late.every(s => s.age === null) && !forecast.error && !board.error && !adsbError && !ops.error;
  const status = starting ? 'Loading' : !late.length ? 'Live' : late.length === 1 ? `${late[0].name} ${late[0].age === null ? 'missing' : `${age(late[0].age)} old`}` : `${late.length} of ${sources.length} sources not live`;

  const aircraft = useMemo(() => (adsb?.aircraft ?? []).filter(a => a.fra_related !== false && fresh(a, now) && (a.on_ground || !!a.board_flight || !!a.runway_observation || (a.altitude_ft ?? 0) < 10_000)), [adsb, Math.floor(now / 5000)]);
  const is = (kind: string, id: string) => selection?.kind === kind && selection.id === id;
  const toggle = (next: NonNullable<Selection>) => setSelection(is(next.kind, next.id) ? null : next);
  const pickAircraft = (a: Aircraft) => { const on = is('aircraft', a.hex); toggle({ kind: 'aircraft', id: a.hex }); if (!on) setFocus(old => ({ hex: a.hex, n: (old?.n ?? 0) + 1 })); };
  const route = (a: Aircraft) => a.board_flight?.airport ? `${a.board_flight.operation === 'landing' ? 'from' : 'to'} ${a.board_flight.airport}` : null;
  const ground = aircraft.filter(a => a.on_ground).sort((a, b) => (b.ground_speed_kt ?? 0) - (a.ground_speed_kt ?? 0) || ident(a).localeCompare(ident(b)));
  const air = aircraft.filter(a => !a.on_ground).sort((a, b) => (a.altitude_ft ?? 1e6) - (b.altitude_ft ?? 1e6));
  const flightRow = (x: BoardFlight): Row => {
    const delay = x.estimated && x.scheduled ? Math.round((Date.parse(x.estimated) - Date.parse(x.scheduled)) / 60_000) : 0, plane = aircraft.find(a => a.board_flight?.id === x.id);
    return { key: x.id, a: hm(boardTime(x)), b: `${x.number}  ${x.airport}`, c: delay >= 15 ? `+${delay} min` : x.status === 'unknown' ? '' : x.status, warn: delay >= 15, on: is('flight', x.id) || (!!plane && is('aircraft', plane.hex)), pick: () => plane ? pickAircraft(plane) : toggle({ kind: 'flight', id: x.id }) };
  };
  const flights = (op: 'landing' | 'departure') => (board.data?.flights ?? []).filter(x => x.operation === op && boardTime(x) >= now - 5 * 60_000 && !/cancel|landed|arrived|departed/i.test(x.status)).slice(0, 40).map(flightRow);
  const tabs: [Tab, string][] = [['ground', `Ground ${ground.length}`], ['air', `Air ${air.length}`], ['landing', 'Landings'], ['departure', 'Departures']];
  const rows: Row[] = tab === 'landing' || tab === 'departure' ? flights(tab) : (tab === 'ground' ? ground : air).map(a => ({ key: a.hex, a: ident(a), b: tab === 'ground' ? place(a, geometry) : a.runway_observation ? `${a.runway_observation.phase === 'final_approach' ? 'final' : 'climb'} ${a.runway_observation.runway}` : route(a) ?? a.aircraft_type ?? '', c: tab === 'ground' ? speed(a) : altitude(a, qnh), on: is('aircraft', a.hex), pick: () => pickAircraft(a) }));
  const empty = tab === 'ground' || tab === 'air' ? (adsb ? 'No aircraft received' : adsbError ?? 'Loading') : board.error ? 'Flight board not available' : board.data ? 'No flights' : 'Loading';

  // --- header
  const change = f?.change, last = points[points.length - 1]?.t, expected = change?.status === 'change_expected', differs = ops.data?.agreement === 'differ';
  const outlook = differs ? `Aircraft are using ${ops.data!.observed.direction}` : !f ? (forecast.error ? 'Forecast not available' : 'Loading forecast') : expected ? `Change expected ${change!.earliest ? `from ${dt(change!.earliest)}` : change!.latest ? `by ${dt(change!.latest)}` : ''} UTC` : change?.status === 'no_change_within_horizon' && last ? `No change expected until ${dt(last)} UTC` : 'Next change unknown';

  // --- details of the selected object
  const tightest = (hdg: (p: Point) => number, limit: number) => points.length ? points.map(p => ({ t: p.t, margin: limit + head(p, hdg(p))! })).reduce((a, b) => b.margin < a.margin ? b : a) : null;
  const margin = (m: { t: string; margin: number } | null) => m ? `${dt(m.t)}, ${m.margin < 0 ? `${fx(-m.margin, 1)} kt over` : `${fx(m.margin, 1)} kt left`}` : '–';
  const kv = (k: string, v: ReactNode, color?: string) => ({ k, v, color });
  let title = 'Operating direction', details: { k: string; v: ReactNode; color?: string }[];
  const plane = selection?.kind === 'aircraft' ? adsb?.aircraft.find(a => a.hex === selection.id) : undefined, flight = selection?.kind === 'flight' ? board.data?.flights.find(x => x.id === selection.id) : undefined;
  if (selection?.kind === 'data') { title = 'Data'; details = sources.map(s => kv(s.name, `${s.age === null ? 'missing' : `${age(s.age)} old`}${s.from ? `, ${s.from}` : ''}`, s.late ? AMBER : undefined)); }
  else if (selection?.kind === 'aircraft' && !plane) { title = 'Aircraft'; details = [kv('Position', 'no longer received', MUTED)]; }
  else if (plane) {
    title = ident(plane); const seen = plane.runway_observation;
    details = [kv('Aircraft', [plane.aircraft_type, plane.registration].filter(Boolean).join(', ') || '–'), kv(plane.board_flight ? plane.board_flight.operation === 'landing' ? 'From' : 'To' : 'Route', plane.board_flight?.airport ?? 'not matched to the board', plane.board_flight ? undefined : MUTED),
      ...(plane.on_ground ? [kv('Position', place(plane, geometry)), kv('Movement', speed(plane))] : [kv('Runway seen', seen ? `${seen.runway}, ${seen.phase === 'final_approach' ? 'on final' : 'climbing out'}` : 'none', seen ? undefined : MUTED), kv('Altitude, speed', `${altitude(plane, qnh)}, ${speed(plane)}`)]),
      kv('Position age', age(now - Date.parse(plane.observed_at))), ...(plane.on_ground ? [kv('Ground time', 'not measured yet', MUTED), kv('Taxi route', 'not available yet', MUTED)] : [])];
  } else if (flight) {
    title = flight.number; details = [kv(flight.operation === 'landing' ? 'From' : 'To', flight.airport || '–'), kv('Aircraft', flight.type ?? '–'), kv('Scheduled', flight.scheduled ? `${hm(flight.scheduled)} UTC` : '–'), kv('Expected', flight.estimated ? `${hm(flight.estimated)} UTC` : '–'), kv('Status', flight.status && flight.status !== 'unknown' ? flight.status : '–'), kv('Position', 'not received', MUTED)];
  } else if (selection?.kind === 'runway' && sample) {
    const r = runwayInfo(selection.id, sample), bad = r.state === 'not_usable'; title = `Runway ${r.ref}`;
    details = [kv('Use', `${r.landing ? 'Landing' : 'Departure'} ${r.end}`), kv('Weather', sample.measured ? 'not rated for now' : bad ? 'not usable' : r.state, bad ? RED : undefined), kv('Tailwind', `${fx(r.tail, 1)} of ${r.limit} kt`), kv(sample.gust === null ? 'Crosswind' : 'Crosswind, gust', `${fx(r.cross, 1)} of 40 kt`),
      kv('Tightest hour', margin(tightest(p => r.ref === '18' ? 180 : heading(p.od), r.limit))), ...(r.ref === '18' && sample.p18 !== null ? [kv('Probability', `${Math.round(sample.p18 * 100)} % usable`)] : []), kv('Official status', 'not known', MUTED)];
  } else {
    const o = ops.data?.observed, next = sample && !sample.measured ? sample : samples.find(s => !s.measured);
    details = [kv('Reported', reported ? `${reported.operating_direction}, since ${dt(reported.since)}` : 'not available', reported ? undefined : AMBER), kv('Seen in traffic', o?.direction ? `${o.direction}, ${o.counts[o.direction]} of ${o.movements} movements` : 'too few movements', differs ? AMBER : o?.direction ? undefined : MUTED),
      kv('Forecast', next?.od ? `${next.od}, ${dt(next.t)}` : '–'), kv('Tightest hour', margin(tightest(p => heading(p.od), 10))), kv('Certainty', next?.certainty != null ? `${Math.round(next.certainty * 100)} %` : 'not available', next?.certainty != null ? undefined : MUTED), kv('Basis', next?.certainty != null ? 'Trained model' : `Wind rule, ${f?.model ?? '–'}`)];
  }

  // --- timeline
  const is18 = is('runway', '18'), axis = is18 ? 180 : heading(sample?.od ?? reported?.operating_direction ?? null), axisName = is18 ? '18' : axis === 70 ? '07' : '25', limit = is18 ? 15 : 10, K = 2.6, zero = 120, w = N ? 100 / N : 0;
  const segments = <T,>(key: (s: Sample) => T) => samples.reduce<{ k: T; from: number; n: number }[]>((out, s, i) => { const k = key(s), e = out[out.length - 1]; if (e && e.k === k) e.n++; else out.push({ k, from: i, n: 1 }); return out; }, []);
  const pointTo = (e: PointerEvent<HTMLDivElement>) => { const r = e.currentTarget.getBoundingClientRect(); setIndex(Math.floor((e.clientX - r.left) / r.width * N)); };
  const keys: Record<string, number> = { ArrowRight: 1, ArrowUp: 1, ArrowLeft: -1, ArrowDown: -1, PageUp: 6, PageDown: -6, Home: -N, End: N };
  const onKey = (e: KeyboardEvent) => { if (e.key in keys) { e.preventDefault(); setIndex(index + keys[e.key]); } };
  const cur = f?.current ?? null, fc = sample && !sample.measured ? sample : samples.find(s => !s.measured) ?? null, fcTemp = fc ? points.find(p => p.t === fc.t)?.temp : null, hdg = heading(sample?.od ?? null);
  const weather: [string, string, string?][] = [
    ['Wind', cur ? `${cur.wd === null ? 'variable' : `${fx(cur.wd)}°`} ${fx(cur.ws)} kt` : '–', fc ? `${fx(fc.wd)}° ${fx(fc.ws)} kt` : '–'], ['Gust', cur?.gust == null ? '–' : `${fx(cur.gust)} kt`, fc?.gust == null ? '–' : `${fx(fc.gust)} kt`],
    ['Crosswind', cur ? `${fx(cross(cur.ws, cur.wd, hdg))} kt` : '–', fc ? `${fx(cross(fc.ws, fc.wd, hdg))} kt` : '–'], ['Temperature', cur?.temp == null ? '–' : `${fx(cur.temp)} °C`, fcTemp == null ? '–' : `${fx(fcTemp)} °C`],
    ['Clouds', cur?.clouds ?? '–'], ['Visibility', cur?.visibility === '6+' ? '≥ 10 km' : cur?.visibility ?? '–'], ['QNH', cur?.qnh == null ? '–' : `${fx(cur.qnh)} hPa`],
  ];
  const clock = new Date(now), local = new Intl.DateTimeFormat('en-GB', { timeZone: 'Europe/Berlin', hour: '2-digit', minute: '2-digit' }).format(clock);

  return <main className="ops">
    <header className="ops-head">
      <button className="ops-home" onClick={onBack} title="Back to the overview">Frankfurt EDDF</button>
      <p><strong>Operating direction {reported?.operating_direction ?? '–'}</strong><span style={{ color: differs || expected ? AMBER : MUTED }}>{outlook}</span></p>
      <button className="ops-status" style={{ color: late.length && !starting ? AMBER : MUTED }} aria-pressed={selection?.kind === 'data'} onClick={() => toggle({ kind: 'data', id: '' })}>{status}</button>
      <time className="ops-clock" dateTime={clock.toISOString()}><strong>{hm(now)}:{p2(clock.getUTCSeconds())}</strong> UTC<span>{local} local</span></time>
    </header>
    <div className="ops-body">
      <section className="ops-left" aria-label="Runways and weather">
        <div className="ops-title"><h2>Runways</h2><span>{when}</span></div>
        <div className="ops-runway ops-cols"><span/><span>Use</span><span>Tailwind / limit</span></div>
        {sample ? REFS.map(ref => { const r = runwayInfo(ref, sample), bad = r.state === 'not_usable'; return <button key={ref} className="ops-row ops-runway" aria-pressed={is('runway', ref)} onClick={() => toggle({ kind: 'runway', id: ref })}><b>{r.end}</b><span style={{ color: bad ? RED : undefined }}>{bad ? 'not usable' : r.landing ? 'Landing' : 'Departure'}</span><span>{fx(r.tail, 1)} <i>/ {r.limit} kt</i></span></button>; }) : <p className="ops-empty">{forecast.error ? 'Weather data not available' : 'Loading'}</p>}
        <div className="ops-title"><h2>Weather</h2></div>
        <div className="ops-weather ops-cols"><span/><span>Measured<br/>{cur ? hm(cur.t) : ''}</span><span>Forecast<br/>{fc ? hm(fc.t) : ''}</span></div>
        {weather.map(([k, a, b]) => <div key={k} className="ops-weather"><i>{k}</i><span>{a}</span><span>{b}</span></div>)}
      </section>
      <ConsoleMap geometry={geometry} sample={sample ?? (reported ? { t: '', ws: 0, wd: null, gust: null, od: reported.operating_direction, r18: 'unknown', s07: 'unknown', s25: 'unknown', certainty: null, p18: null, measured: true } : null)} aircraft={aircraft} qnh={qnh} now={now} selection={selection} onSelect={setSelection} focus={focus}/>
      <section className="ops-right" aria-label="Aircraft and details">
        <nav className="ops-tabs" aria-label="Lists">{tabs.map(([id, label]) => <button key={id} aria-pressed={tab === id} onClick={() => setTab(id)}>{label}</button>)}</nav>
        <div className="ops-list">{rows.length ? rows.map(r => <button key={r.key} className={`ops-row ${tab === 'landing' || tab === 'departure' ? 'ops-flight' : 'ops-aircraft'}`} aria-pressed={r.on} onClick={r.pick}><b>{r.a}</b><i>{r.b}</i><span style={{ color: r.warn ? AMBER : undefined }}>{r.c}</span></button>) : <p className="ops-empty">{empty}</p>}</div>
        <div className="ops-details"><div><h2>{title}</h2>{selection && <button onClick={() => setSelection(null)}>Close</button>}</div><dl>{details.map(d => <div key={d.k}><dt>{d.k}</dt><dd style={{ color: d.color }}>{d.v}</dd></div>)}</dl></div>
      </section>
    </div>
    <section className="ops-time" aria-label="Forecast timeline">
      <div className="ops-time-labels"><b>{when}</b><span>Operating direction</span><span>Runway 18, weather</span><span>Headwind on {axisName}<i>{is18 ? 'Below the line: no departures on 18' : `Below the line: change to ${axisName === '25' ? '07' : '25'}`}</i></span></div>
      {N > 0 ? <div className="ops-track" role="slider" tabIndex={0} aria-label="Time" aria-valuemin={0} aria-valuemax={N - 1} aria-valuenow={index} aria-valuetext={when} onPointerDown={e => { e.currentTarget.setPointerCapture(e.pointerId); pointTo(e); }} onPointerMove={e => { if (e.buttons & 1) pointTo(e); }} onKeyDown={onKey}>
        {samples.map((s, i) => { const h = new Date(s.t).getUTCHours(); return s.measured || (h % 6 === 0 && i > 1) ? <span key={s.t} className={`ops-tick${!s.measured && h === 0 ? ' is-day' : ''}`} style={{ left: `${i * w}%` }}>{s.measured ? 'Now' : h === 0 ? day(s.t) : hm(s.t)}</span> : null; })}
        {segments(s => s.od).map(e => <span key={`d${e.from}`} className={`ops-band${e.k === '07' ? ' is-07' : e.k ? '' : ' is-none'}`} style={{ left: `${e.from * w}%`, width: `${e.n * w}%`, top: 24 }}>{e.k}</span>)}
        {segments(s => s.r18).map(e => <span key={`r${e.from}`} className={`ops-band${e.k === 'not_usable' ? ' is-bad' : e.k === 'unknown' ? ' is-none' : ''}`} style={{ left: `${e.from * w}%`, width: `${e.n * w}%`, top: 50 }}>{e.k === 'usable' ? 'usable' : e.k === 'not_usable' && e.n > 2 ? 'not usable' : ''}</span>)}
        <span className="ops-zero" style={{ top: zero }}/>
        {samples.map((s, i) => { const h = head(s, axis); if (h === null) return null; const v = Math.max(-18, Math.min(18, h)), px = Math.max(1, Math.abs(v) * K); return <span key={`b${s.t}`} className="ops-bar" style={{ left: `${i * w}%`, width: `${w * .8}%`, height: px, top: v >= 0 ? zero - px : zero, background: v <= -limit ? RED : s.measured ? TEXT : '#8b95a1' }}/>; })}
        <span className="ops-limit" style={{ top: zero + limit * K }}><i>Limit {limit} kt tailwind</i></span>
        <span className="ops-cursor" style={{ left: `${index * w}%`, width: `${w * .8}%` }}/>
      </div> : <p className="ops-empty">{forecast.error ? 'Forecast not available' : 'Loading forecast'}</p>}
    </section>
  </main>;
}
