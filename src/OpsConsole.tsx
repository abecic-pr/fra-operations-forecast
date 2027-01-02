import LoadingScreen, { CONSOLE_SOURCES, type LoadingSource } from './LoadingScreen';
import { useEffect, useMemo, useRef, useState, type KeyboardEvent, type PointerEvent, type ReactNode } from 'react';
import OpsDecisions, { type Departure, type LimitCheck } from './OpsDecisions';
import './ops.css';
import { fresh, useAircraft, type Aircraft, type AircraftData } from './AirTraffic';
import { useOperationsLive } from './OperationsLive';
import OpsMap, { type Focus, type RouteLine } from './OpsMap';
import { ownFlight, stationary, takeoffFor, taxiwayAt, useStays, useTaxiRoutes, useTaxiways, type Direction, type Stay, type Takeoff } from './data/ground';
import { boardTime, useClock, useDirectionChange, useOpsData, type BoardFlight, type Point } from './data/ops';
import { AMBER, MUTED, RED, REFS, TEXT, aboveSea, age, altitude, cross, day, dt, fx, head, heading, hm, ident, p2, place, runwayInfo, speed, useGeometry, type Ref, type Sample, type Selection, type View } from './opsShared';

/** Operations console in four views (decisions, all, ground, air): one airport state, one selected object. Colour marks deviations only. */
type Row = { key: string; a: string; b: string; c: string; warn?: boolean; pale?: boolean; on: boolean; pick: () => void };
type Group = { title: string; rows: Row[] };
type Detail = { k: string; v: ReactNode; color?: string };
const kv = (k: string, v: ReactNode, color?: string): Detail => ({ k, v, color });
type AirTab = 'now' | 'landing' | 'departure';
const VIEWS: [View, string][] = [['decisions', 'Decisions'], ['all', 'All'], ['ground', 'Ground'], ['air', 'Air']];
const viewFromHash = (): View => { const v = window.location.hash.split('/')[1]; return v === 'ground' || v === 'air' || v === 'all' ? v : 'decisions'; };
/** An aircraft on the ground stays listed, paler and with its age, for up to 3 min without a signal. */
const HOLD = 180_000, PAST = 30 * 60_000, AHEAD = 90 * 60_000, AIR_PAST = 60 * 60_000;
const duration = (ms: number) => { const s = Math.max(0, Math.floor(ms / 1000)), h = Math.floor(s / 3600); return h ? `${h}:${p2(Math.floor(s % 3600 / 60))} h` : `${Math.floor(s / 60)}:${p2(s % 60)}`; };
const stopped = (a: Aircraft) => (a.ground_speed_kt ?? 0) < 3;
const count = (n: number, what: string) => `${n} ${what}${n === 1 ? '' : 's'}`;
const km = (m: number) => `${(m / 1000).toFixed(1)} km`;

function List({ groups, empty, columns = 'ops-aircraft' }: { groups: Group[]; empty: string; columns?: string }) {
  return <div className="ops-list">{groups.some(g => g.rows.length) ? groups.filter(g => g.rows.length).map(g => <section key={g.title} aria-label={g.title || undefined}>{g.title && <h3>{g.title} {g.rows.length}</h3>}
    {g.rows.map(r => <button key={r.key} className={`ops-row ${columns}`} style={{ opacity: r.pale ? .6 : undefined }} aria-pressed={r.on} onClick={r.pick}><b>{r.a}</b><i>{r.b}</i><span style={{ color: r.warn ? AMBER : undefined }}>{r.c}</span></button>)}</section>) : <p className="ops-empty">{empty}</p>}</div>;
}
/** Time strip up to now (and a little ahead): one lane per aircraft or runway. */
type Lane = { key: string; a: string; b: string; c: string; on: boolean; pick: () => void; marks: { from: number; to: number; kind: 'taxi' | 'still' | 'event' | 'expected' | 'planned' | 'note' | 'before'; mid?: number; text?: string; title?: string }[] };
function Strip({ title, note, lanes, now, past, ahead, empty, tall }: { title: string; note: string; lanes: Lane[]; now: number; past: number; ahead: number; empty: string; tall?: boolean }) {
  const from = now - past, span = past + ahead, x = (t: number) => (t - from) / span * 100, step = span > 45 * 60_000 ? 600_000 : 300_000, ticks: number[] = [];
  for (let t = Math.ceil(from / step) * step; t < now + ahead; t += step) ticks.push(t);
  return <section className={`ops-strip${tall ? ' is-tall' : ''}`} aria-label={title}>
    <div className="ops-strip-head"><b>{title}<i>{note}</i></b><span>{ticks.map(t => <i key={t} style={{ left: `${x(t)}%` }}>{hm(t)}</i>)}</span></div>
    <div className="ops-lanes">{lanes.length ? lanes.map(l => <button key={l.key} className="ops-lane" aria-pressed={l.on} onClick={l.pick}><b>{l.a}</b><i>{l.b}</i><em>{l.c}</em><span>
      {l.marks.filter(m => m.to > from && m.from < now + ahead).map((m, n) => { const left = Math.max(0, x(m.from)); return <span key={n} className={`is-${m.kind}`} title={m.title} style={{ left: `${left}%`, width: m.kind === 'event' || m.kind === 'note' || m.kind === 'before' ? undefined : `${Math.max(.2, Math.min(100, x(m.to)) - left)}%` }}>{m.mid !== undefined && x(m.mid) < 100 && <s style={{ left: `${(x(m.mid) - left) / (Math.min(100, x(m.to)) - left) * 100}%` }}/>}{m.text}</span>; })}
      <u style={{ left: `${x(now)}%` }}/></span></button>) : <p className="ops-empty">{empty}</p>}</div>
  </section>;
}

export default function OpsConsole({ onBack }: { onBack: () => void }) {
  const now = useClock(), { forecast, board } = useOpsData(), { data: polled, error: adsbError, events } = useAircraft(true, true), ops = useOperationsLive(), geometry = useGeometry(), taxiways = useTaxiways(), taxi = useTaxiRoutes(), directionChange = useDirectionChange();
  const [at, setAt] = useState<string | null>(null), [selection, setSelection] = useState<Selection>(null), [tab, setTab] = useState<AirTab>('now'), [focus, setFocus] = useState<Focus>(null), [view, setView] = useState<View>(viewFromHash), [test, setTest] = useState(false);
  useEffect(() => { const change = () => { setView(viewFromHash()); setAt(null); setTest(false); }; window.addEventListener('hashchange', change); return () => window.removeEventListener('hashchange', change); }, []);
  const open = (v: View) => { window.location.hash = v === 'decisions' ? '#ops' : `#ops/${v}`; };
  // A failed poll keeps the last received positions; they age visibly and drop out after 90 s.
  const received = useRef<AircraftData | null>(null);
  if (polled?.source.status === 'available' && (!received.current || Date.parse(polled.generated_at) >= Date.parse(received.current.generated_at))) received.current = polled;
  const forecasts = useMemo(() => new Map(taxi.data?.aircraft.map(t => [t.hex, t])), [taxi.data]);
  const adsb = useMemo(() => received.current && { ...received.current, aircraft: received.current.aircraft.map(a => ownFlight(a, forecasts.get(a.hex))) }, [received.current, forecasts]);
  const mounted = useRef(performance.now()), entered = useRef(false); // `now` can jump when the server's time arrives
  const stays = useStays(adsb, events, now);
  const f = forecast.data, qnh = f?.current?.qnh ?? null, opened = useRef(now), reported = ops.data?.reported ?? null;
  const points = useMemo(() => f?.points.filter(p => Date.parse(p.t) > now) ?? [], [f, Math.floor(now / 60_000)]);
  const samples: Sample[] = useMemo(() => {
    const c = f?.current, list: Sample[] = points.map((p: Point) => ({ ...p, measured: false }));
    return c ? [{ t: c.t, ws: c.ws, wd: c.wd, gust: c.gust, od: reported?.operating_direction ?? null, r18: 'unknown', s07: 'unknown', s25: 'unknown', certainty: null, p18: null, measured: true }, ...list] : list;
  }, [f, points, reported?.operating_direction]);
  const found = at === null || view !== 'all' ? 0 : samples.findIndex(s => s.t === at), index = Math.max(0, found), sample = samples[index] ?? null, N = samples.length;
  const setIndex = (i: number) => { const s = samples[Math.max(0, Math.min(N - 1, i))]; if (s) setAt(s.measured ? null : s.t); };
  const when = !sample ? '' : sample.measured ? `Now, wind measured ${hm(sample.t)}` : `Forecast ${dt(sample.t)}`;

  // --- data ages: nothing old passes as live
  const sources = [
    { name: 'Aircraft', at: adsb?.generated_at ?? null, max: 30_000, from: 'adsb.lol, ADS-B' },
    { name: 'Taxi routes', at: taxi.data?.generated_at ?? null, max: 45_000, from: `${taxi.data?.model.version ?? 'model'}, adsb.lol` },
    { name: 'Direction', at: reported?.observed_at ?? null, max: 6 * 60_000, from: 'DFS via UNH', failed: reported?.status === 'stale' },
    { name: 'Measured wind', at: f?.current?.t ?? null, max: 45 * 60_000, from: 'METAR EDDF' },
    { name: 'Forecast', at: f?.generatedAt ?? null, max: 25 * 60_000, from: f?.model ?? '' },
    { name: 'Change forecast', at: directionChange.data?.windFetchedAt ?? null, max: 25 * 60_000, from: 'ICON-D2, DWD' },
    { name: '4-day outlook', at: directionChange.data?.outlookPublishedAt ?? null, max: 8.5 * 3600_000, from: 'ECMWF run' },
    { name: 'Outlook uncertainty', at: directionChange.data?.outlookEnsembleAt ?? null, max: 26 * 3600_000, from: 'ECMWF ensemble' },
    { name: 'Ensemble', at: directionChange.data?.ensembleFetchedAt ?? null, max: 75 * 60_000, from: 'ICON-D2-EPS, DWD' },
    { name: 'Station wind', at: directionChange.data?.stationLatest ?? null, max: 90 * 60_000, from: 'DWD station 1420' },
    { name: 'Flight board', at: board.data?.generatedAt ?? null, max: 25 * 60_000, from: 'Frankfurt Airport' },
  ].map(s => ({ ...s, age: s.at ? now - Date.parse(s.at) : null })).map(s => ({ ...s, late: s.age === null || s.age > s.max || !!s.failed }));
  const late = sources.filter(s => s.late), starting = now - opened.current < 20_000 && late.length > 0 && late.every(s => s.age === null) && !forecast.error && !board.error && !adsbError && !ops.error && !directionChange.error;
  const status = starting ? 'Loading' : !late.length ? 'Live' : late.length === 1 ? `${late[0].name} ${late[0].age === null ? 'missing' : `${age(late[0].age)} old`}` : `${late.length} of ${sources.length} sources not live`;

  const aircraft = useMemo(() => (adsb?.aircraft ?? []).filter(a => a.fra_related !== false && fresh(a, now) && (a.on_ground || !!a.board_flight || !!a.runway_observation || (a.altitude_ft ?? 0) < 10_000)), [adsb, Math.floor(now / 5000)]);
  const is = (kind: string, id: string) => selection?.kind === kind && selection.id === id;
  const toggle = (next: NonNullable<Selection>) => setSelection(is(next.kind, next.id) ? null : next);
  const pickAircraft = (a: Aircraft) => { const on = is('aircraft', a.hex); toggle({ kind: 'aircraft', id: a.hex }); if (!on) setFocus(old => ({ hex: a.hex, n: (old?.n ?? 0) + 1 })); };
  const route = (a: Aircraft) => a.board_flight?.airport ? `${a.board_flight.operation === 'landing' ? 'from' : 'to'} ${a.board_flight.airport}` : null;
  // --- ground side: every stay on the ground, timed since landing or since first received
  const rolling = (a: Aircraft) => a.on_ground && !!a.runway_observation;
  const held = [...stays.values()].filter(s => now - s.last < HOLD && !rolling(s.a)).sort((x, y) => Number(stopped(x.a)) - Number(stopped(y.a)) || x.since - y.since);
  const time = (s: Stay) => `${s.exact ? '' : '≥ '}${duration(now - s.since)}`;
  const groundRow = (s: Stay): Row => ({ key: s.a.hex, a: ident(s.a), b: place(s.a, geometry, taxiways), c: time(s), pale: now - s.last > 45_000, on: is('aircraft', s.a.hex), pick: () => pickAircraft(s.a) });
  const groundGroups: Group[] = [{ title: 'Taxiing', rows: held.filter(s => !stopped(s.a)).map(groundRow) }, { title: 'Stopped', rows: held.filter(s => stopped(s.a)).map(groundRow) }];
  // --- air side
  const movement = (a: Aircraft) => a.runway_observation?.movement ?? a.board_flight?.operation ?? ((a.vertical_rate_fpm ?? 0) < -300 ? 'landing' : (a.vertical_rate_fpm ?? 0) > 300 ? 'departure' : null);
  const flying = aircraft.filter(a => !a.on_ground).sort((a, b) => (a.distance_nm ?? 99) - (b.distance_nm ?? 99)), onRunway = aircraft.filter(rolling), inbound = flying.filter(a => movement(a) === 'landing'), outbound = flying.filter(a => movement(a) === 'departure'), other = flying.filter(a => !movement(a));
  const airRow = (a: Aircraft): Row => ({ key: a.hex, a: ident(a), b: [a.runway_observation?.runway, `${fx(a.distance_nm, 1)} NM`].filter(Boolean).join(', '), c: a.on_ground ? speed(a) : altitude(a, qnh), on: is('aircraft', a.hex), pick: () => pickAircraft(a) });
  const airGroups: Group[] = [{ title: 'Landing', rows: inbound.map(airRow) }, { title: 'On the runway', rows: onRunway.map(airRow) }, { title: 'Departed', rows: outbound.map(airRow) }, { title: 'Level, direction unclear', rows: other.map(airRow) }];
  const flightRow = (x: BoardFlight): Row => {
    const delay = x.estimated && x.scheduled ? Math.round((Date.parse(x.estimated) - Date.parse(x.scheduled)) / 60_000) : 0, plane = aircraft.find(a => a.board_flight?.id === x.id);
    return { key: x.id, a: hm(boardTime(x)), b: `${x.number}  ${x.airport}`, c: delay >= 15 ? `+${delay} min` : x.status === 'unknown' ? '' : x.status, warn: delay >= 15, on: is('flight', x.id) || (!!plane && is('aircraft', plane.hex)), pick: () => plane ? pickAircraft(plane) : toggle({ kind: 'flight', id: x.id }) };
  };
  const flights = (op: 'landing' | 'departure') => (board.data?.flights ?? []).filter(x => x.operation === op && boardTime(x) >= now - 5 * 60_000 && !/cancel|landed|arrived|departed/i.test(x.status)).slice(0, 40).map(flightRow);
  const tabs: [AirTab, string][] = [['now', `Now ${flying.length + onRunway.length}`], ['landing', 'Landings'], ['departure', 'Departures']];
  const noSignal = adsb ? 'No aircraft received' : adsbError ?? 'Loading', noBoard = board.error ? 'Flight board not available' : board.data ? 'No flights' : 'Loading';

  // --- taxi routes: for the reported direction, for the tested one, and for the one before a recent change
  const reportedOd = reported?.operating_direction ?? null, opposite = reportedOd === '07' ? '25' : reportedOd === '25' ? '07' : null, testing = view === 'ground' && test && !!opposite;
  const direction: Direction | null = testing ? opposite : reportedOd, changed = !testing && reported && now - Date.parse(reported.since) < PAST ? Date.parse(reported.since) : null, before: Direction | null = testing ? reportedOd : changed ? opposite : null;
  const routesFor = (s: Stay, od: Direction | null) => {
    const t = forecasts.get(s.a.hex), way = od && t?.directions[od];
    if (!t || !way || rolling(s.a) || (t.route_from === 'position' && s.exact && now - s.since < PAST) || now - Date.parse(t.observed_at) > HOLD + 60_000) return [];
    const from = Date.parse(t.observed_at), gate = t.route_from === 'gate';
    return way.runways.map(runway => { const route = t.routes[runway], l = gate ? null : route.line_up_s; return { runway, route, gate, from: l ? from + l.from * 1000 : null, to: l ? from + l.to * 1000 : null }; }).filter(x => x.route.length_m > 40);
  };
  type Option = ReturnType<typeof routesFor>[number];
  /** Times count from the moment an aircraft taxis: before that, only the route is known. */
  const underWay = (s: Stay) => s.moved || !!forecasts.get(s.a.hex)?.phase_from_position;
  const lineUp = (s: Stay, o: Option) => o.gate ? 'from its gate' : o.from === null || o.to === null ? 'time not known' : !underWay(s) ? 'time once it taxis' : o.to < now ? 'later than usual' : `${hm(Math.max(o.from, now))} to ${hm(o.to)}`;
  const chosenStay = selection?.kind === 'aircraft' ? held.find(s => s.a.hex === selection.id) : undefined;
  const takeoff = (s: Stay, od = direction) => rolling(s.a) ? null : takeoffFor(s, forecasts.get(s.a.hex), od, taxi.data?.turnaround, now);
  const BASIS: Record<Takeoff['basis'], string> = { taxi: 'recorded taxi times from here', board: 'flight board, recorded way out', turnaround: 'usual turnaround of this size' };
  const takeoffDetails = (s: Stay): Detail[] => { const t = takeoff(s); return t ? [kv('Take-off', `${hm(t.from)} to ${hm(t.to)} UTC, middle ${hm(t.mid)}`), kv('Based on', BASIS[t.basis], MUTED)] : [kv('Take-off', 'not known, no departure published', MUTED)]; };
  /** Without a selection the map shows every way out; the way back from the gate only for the selected aircraft. */
  const lines: RouteLine[] = (selection?.kind === 'aircraft' ? chosenStay ? [chosenStay] : [] : held).flatMap(s => routesFor(s, direction).filter(o => s === chosenStay || !o.gate).map(o => ({ hex: s.a.hex, runway: o.runway, route: o.route, on: s === chosenStay, label: `${o.runway}, ${lineUp(s, o)}` })));
  const taxiDetails = (s: Stay): Detail[] => {
    const t = forecasts.get(s.a.hex), options = routesFor(s, direction), excluded = direction && t?.directions[direction]?.excluded;
    if (!t) return [kv('Taxi route', taxi.error ? 'not available' : 'no forecast yet', MUTED)];
    if (t.phase === 'unknown') return [kv('Taxi route', 'departure or arrival not known yet', MUTED)];
    if (!options.length && (t.phase === 'arrival' || (s.exact && now - s.since < PAST))) return [kv('Taxi route', 'none, next departure not published', MUTED)];
    if (!direction) return [kv('Taxi route', 'operating direction not reported', AMBER)];
    if (!options.length) return [kv('Taxi route', 'at the runway or off the taxiways', MUTED)];
    const out = options.flatMap(o => [kv(`Route to ${o.runway}`, `${o.route.taxiways.join(' → ') || 'at the runway'}, ${km(o.route.length_m)}`), ...(o.gate ? [] : [kv(`Line-up ${o.runway}`, lineUp(s, o) + (underWay(s) && o.to !== null && o.to >= now ? ' UTC' : ''), !underWay(s) || o.to === null ? MUTED : undefined)])]);
    out.push(excluded ? kv(`Runway ${excluded}`, 'hardly ever used from here', MUTED) : kv('Assigned runway', options.length > 1 ? 'not published, both possible' : 'not published', MUTED));
    if (before) { const was = routesFor(s, before), a = was.find(o => o.runway !== '18'), b = options.find(o => o.runway !== '18'), d = a && b ? b.route.length_m - a.route.length_m : 0; out.push(kv(testing ? 'If it changes' : `Changed ${hm(changed!)}`, a && b ? `${d > 0 ? '+' : '−'}${km(Math.abs(d))} to the centre runway` : !a && !b ? 'route stays the same' : `${b ? b.runway : a!.runway} ${b ? 'now possible' : 'drops out'}`, AMBER)); }
    return out;
  };
  const driven = useMemo(() => { const names: string[] = []; for (const [, lat, lon] of chosenStay?.track ?? []) { const n = taxiwayAt(taxiways, lat, lon); if (n && names[names.length - 1] !== n) names.push(n); } return names; }, [chosenStay?.a.hex, chosenStay?.track.length, taxiways]);

  // --- decisions: limits in the next 24 hours, the worse of both wind forecasts counts; aircraft whose route a change would alter
  const day24 = points.filter(p => Date.parse(p.t) < now + 24 * 3600_000), dc = directionChange.data?.change ?? null, using = directionChange.data?.direction ?? reportedOd;
  const winds = [...day24, ...(dc?.hours ?? []).flatMap(h => h.forecast ? [{ t: h.from, ws: h.forecast.wind_speed_kt, wd: h.forecast.wind_from_deg_true }] : [])];
  const limitCheck = (id: LimitCheck['id'], ref: Ref, name: string, hdg: number, limit: number, stateOf: (p: Point) => string): LimitCheck => {
    const worst = winds.reduce((m, p) => Math.max(m, -(head(p, hdg) ?? 0)), 0), over = winds.filter(p => -(head(p, hdg) ?? 0) > limit).map(p => p.t), closed = day24.filter(p => stateOf(p) === 'not_usable').map(p => p.t), first = [...over, ...closed].sort((a, b) => Date.parse(a) - Date.parse(b))[0];
    if (!day24.length) return { id, ok: null, title: name, note: forecast.error ? 'Weather forecast not available' : 'Weather forecast still loading' };
    return { id, ok: !first, title: first ? `${name} not usable from ${day(first) === day(now) ? hm(first) : dt(first)}` : `${name} stays usable`, note: `Tailwind ${worst > limit ? 'up to' : 'at most'} ${fx(worst, 1)} of ${limit} kt in 24 h`, open: () => { open('all'); setSelection({ kind: 'runway', id: ref }); } };
  };
  const limits = [limitCheck('r18', '18', 'Runway 18', 180, 15, p => p.r18), ...(using ? [limitCheck('landing', '07L/25R', `Landing on ${using}`, heading(using), 10, p => using === '07' ? p.s07 : p.s25)] : [])];
  const centre = (s: Stay, od: Direction | null) => routesFor(s, od).find(o => o.runway !== '18' && !o.gate) ?? null;
  const affected = dc && using ? held.flatMap(s => { const a = centre(s, using), b = centre(s, dc.to); return a || b ? [{ s, a, b }] : []; }).sort((x, y) => (y.a && y.b ? y.b.route.length_m - y.a.route.length_m : -1e6) - (x.a && x.b ? x.b.route.length_m - x.a.route.length_m : -1e6)) : [];
  const departures: Departure[] = affected.map(({ s, a, b }) => ({ key: s.a.hex, flight: ident(s.a), place: place(s.a, geometry, taxiways), a: a?.route.length_m ?? null, b: b?.route.length_m ?? null, on: is('aircraft', s.a.hex), pick: () => pickAircraft(s.a) }));
  const chosenChange = affected.find(x => x.s.a.hex === selection?.id), changeLines: RouteLine[] = chosenChange ? [chosenChange.a, chosenChange.b].flatMap((o, i) => o ? [{ hex: chosenChange.s.a.hex, runway: o.runway, route: o.route, on: i === 1, label: `new ${o.runway}` }] : []) : [];

  // --- header
  const change = f?.change, last = points[points.length - 1]?.t, expected = change?.status === 'change_expected', differs = ops.data?.agreement === 'differ';
  const outlook = differs ? `Aircraft are using ${ops.data!.observed.direction}` : !f ? (forecast.error ? 'Forecast not available' : 'Loading forecast') : expected ? `Change expected ${change!.earliest ? `from ${dt(change!.earliest)}` : change!.latest ? `by ${dt(change!.latest)}` : ''} UTC` : change?.status === 'no_change_within_horizon' && last ? `No change expected until ${dt(last)} UTC` : 'Next change unknown';

  // --- details of the selected object
  const tightest = (hdg: (p: Point) => number, limit: number) => points.length ? points.map(p => ({ t: p.t, margin: limit + head(p, hdg(p))! })).reduce((a, b) => b.margin < a.margin ? b : a) : null;
  const margin = (m: { t: string; margin: number } | null) => m ? `${dt(m.t)}, ${m.margin < 0 ? `${fx(-m.margin, 1)} kt over` : `${fx(m.margin, 1)} kt left`}` : '–';
    let title = 'Operating direction', details: Detail[];
  const plane = selection?.kind === 'aircraft' ? chosenStay?.a ?? adsb?.aircraft.find(a => a.hex === selection.id) : undefined, flight = selection?.kind === 'flight' ? board.data?.flights.find(x => x.id === selection.id) : undefined;
  if (selection?.kind === 'data') { title = 'Data'; details = sources.map(s => kv(s.name, `${s.age === null ? 'missing' : `${age(s.age)} old`}${s.from ? `, ${s.from}` : ''}`, s.late ? AMBER : undefined)); }
  else if (selection?.kind === 'aircraft' && !plane) { title = 'Aircraft'; details = [kv('Position', 'no longer received', MUTED)]; }
  else if (plane) {
    title = ident(plane); const seen = plane.runway_observation;
    details = [kv('Aircraft', [plane.aircraft_type, plane.registration].filter(Boolean).join(', ') || '–'), kv(plane.board_flight ? plane.board_flight.operation === 'landing' ? 'From' : 'To' : 'Route', plane.board_flight?.airport ?? 'not matched to the board', plane.board_flight ? undefined : MUTED),
      ...(plane.on_ground ? [kv('Position', place(plane, geometry, taxiways)), kv('Movement', stopped(plane) ? 'stopped' : `taxiing, ${speed(plane)}`), ...(chosenStay ? [kv('Ground time', `${time(chosenStay)}${chosenStay.exact ? ' since landing' : ''}`), kv('Stopped for', duration(stationary(chosenStay))), kv('Taxied', driven.join(' → ') || 'nothing yet', driven.length ? undefined : MUTED), ...takeoffDetails(chosenStay), ...taxiDetails(chosenStay)] : [])] : [kv('Runway seen', seen ? `${seen.runway}, ${seen.phase === 'final_approach' ? 'on final' : 'climbing out'}` : 'none', seen ? undefined : MUTED), kv('Altitude, speed', `${altitude(plane, qnh)}, ${speed(plane)}`)]),
      kv('Position age', age(now - Date.parse(plane.observed_at)), now - Date.parse(plane.observed_at) > 45_000 ? AMBER : undefined)];
  } else if (flight) {
    title = flight.number; details = [kv(flight.operation === 'landing' ? 'From' : 'To', flight.airport || '–'), kv('Aircraft', flight.type ?? '–'), kv('Scheduled', flight.scheduled ? `${hm(flight.scheduled)} UTC` : '–'), kv('Expected', flight.estimated ? `${hm(flight.estimated)} UTC` : '–'), kv('Status', flight.status && flight.status !== 'unknown' ? flight.status : '–'), kv('Position', 'not received', MUTED)];
  } else if (selection?.kind === 'runway' && sample) {
    const r = runwayInfo(selection.id, sample), bad = r.state === 'not_usable'; title = `Runway ${r.ref}`;
    details = [kv('Use', `${r.landing ? 'Landing' : 'Departure'} ${r.end}`), kv('Weather', sample.measured ? 'not rated for now' : bad ? 'not usable' : r.state, bad ? RED : undefined), kv('Tailwind', `${fx(r.tail, 1)} of ${r.limit} kt`), kv(sample.gust === null ? 'Crosswind' : 'Crosswind, gust', `${fx(r.cross, 1)} of 40 kt`),
      kv('Tightest hour', margin(tightest(p => r.ref === '18' ? 180 : heading(p.od), r.limit))), ...(r.ref === '18' && sample.p18 !== null ? [kv('Probability', `${Math.round(sample.p18 * 100)} % usable`)] : []), kv('Official status', 'not known', MUTED)];
  } else if (view === 'ground' && !selection) {
    const e = taxi.data?.model.evaluation, longest = [...held].sort((x, y) => x.since - y.since)[0], pct = (v: number) => `${Math.round(v * 100)} %`; title = 'Ground';
    details = [kv('Taxiing', groundGroups[0].rows.length), kv('Stopped', groundGroups[1].rows.length), kv('Longest', longest ? `${ident(longest.a)}, ${time(longest)}` : '–'), kv('Coverage', 'aircraft with an ADS-B signal only', MUTED),
      ...(e ? [kv('Predicted routes', `match ${pct(e.points_on_route)} of positions, shortest path ${pct(e.points_on_route_shortest_path)}`), kv('Tested on', `${e.departures} departures, ${e.test_days} unseen days, runway given`, MUTED), kv('Line-up time', `off by ${(e.line_up_error_s / 60).toFixed(1)} min on average`, MUTED)] : [kv('Predicted routes', taxi.error ? 'not available' : 'loading', taxi.error ? AMBER : MUTED)])];
  } else if (view === 'air' && !selection) {
    const hour = events.filter(e => now - Date.parse(e.seen_at) < AIR_PAST), n = (k: string) => hour.filter(e => e.kind === k).length; title = 'Air';
    details = [kv('Landing', inbound.length), kv('On the runway', onRunway.length), kv('Departed', outbound.length), kv('Last movement', hour[0] ? `${hour[0].flight ?? hour[0].callsign ?? hour[0].registration ?? hour[0].hex}, ${hour[0].kind} ${hour[0].runway}` : 'none seen yet', hour[0] ? undefined : MUTED), kv('Seen, last hour', `${count(n('landing'), 'landing')}, ${count(n('departure'), 'departure')}`), kv('Coverage', 'only while the console is in use', MUTED)];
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

  const inspector = <div className="ops-details"><div><h2>{title}</h2>{selection && <button onClick={() => setSelection(null)}>Close</button>}</div><dl>{details.map(d => <div key={d.k}><dt>{d.k}</dt><dd style={{ color: d.color }}>{d.v}</dd></div>)}</dl></div>;
  const present: Sample = samples[0]?.measured ? samples[0] : { t: '', ws: 0, wd: null, gust: null, od: reportedOd, r18: 'unknown', s07: 'unknown', s25: 'unknown', certainty: null, p18: null, measured: true };
  const mapSample = view === 'all' ? sample ?? (reported ? present : null) : { ...present, od: testing ? opposite : reportedOd };
  const maps = { geometry, sample: mapSample, qnh, now, selection, onSelect: setSelection, focus };
  const groundMap = (full: boolean) => <OpsMap key={`g${full}`} {...maps} kind="ground" layersOn={full} aircraft={[...held.map(s => s.a), ...onRunway, ...flying.filter(a => a.altitude_ft !== null && aboveSea(a, qnh) < 1500)]} taxiways={taxiways} routes={lines} track={chosenStay?.track ?? []}>
    {full && opposite && <div className="ops-test" role="group" aria-label="Operating direction for the predicted routes"><button aria-pressed={!testing} onClick={() => setTest(false)}>Direction {reportedOd}</button><button aria-pressed={testing} onClick={() => setTest(true)}>Test change to {opposite}</button></div>}</OpsMap>;
  const airMap = (full: boolean) => <OpsMap key={`a${full}`} {...maps} kind="air" layersOn={full} aircraft={[...flying, ...onRunway]} track={[]}/>;
  const airTabs = <nav className="ops-tabs" aria-label="Air lists">{tabs.map(([id, label]) => <button key={id} aria-pressed={tab === id} onClick={() => setTab(id)}>{label}</button>)}</nav>;
  const airList = tab === 'now' ? <List groups={airGroups} empty={noSignal}/> : <List groups={[{ title: '', rows: flights(tab) }]} empty={noBoard} columns="ops-flight"/>;
  /** One forecast per flight: filled from the received position, outlined from the flight board or a usual turnaround. */
  const forecastMarks = (s: Stay, t: Takeoff | null): Lane['marks'] => {
    const ways = routesFor(s, direction).map(o => `${o.runway}${o.route.taxiways.length ? ` via ${o.route.taxiways.join(' ')}` : ''}`).join(' or ');
    if (!t) return [{ from: now, to: now + 1, kind: 'note', text: forecasts.has(s.a.hex) ? 'take-off not known' : '' }];
    const late = t.mid > now + AHEAD * .5, inside = t.to - t.from > 30 * 60_000 && t.mid < now + AHEAD * .6, beyond = t.from >= now + AHEAD, text = `${hm(t.mid)}${ways ? `  ${ways}` : ''}`, title = `Take-off ${hm(t.from)} to ${hm(t.to)} UTC, ${BASIS[t.basis]}`;
    return beyond ? [{ from: now, to: now + 1, kind: 'note', text: `take-off about ${text}`, title }] : [{ from: t.from, to: t.to, mid: t.mid, kind: t.basis === 'taxi' ? 'expected' : 'planned', title }, { from: inside ? t.mid : late ? t.from : t.to, to: now + AHEAD, kind: late && !inside ? 'before' : 'note', text, title }];
  };
  const groundLanes: Lane[] = held.map(s => ({ s, t: takeoff(s) })).sort((x, y) => Math.floor((x.t?.mid ?? Infinity) / 60_000) - Math.floor((y.t?.mid ?? Infinity) / 60_000) || x.s.since - y.s.since).map(({ s, t }) => ({ key: s.a.hex, a: ident(s.a), b: forecasts.get(s.a.hex)?.phase === 'departure' || s.a.board_flight?.operation === 'departure' ? 'departure' : s.exact ? 'landed' : '', c: time(s), on: is('aircraft', s.a.hex), pick: () => pickAircraft(s.a),
    marks: [...s.parts.map(p => ({ from: p.from, to: p.to, kind: p.taxi ? 'taxi' as const : 'still' as const })), ...forecastMarks(s, t)] }));
  /** Every movement keeps its mark; the flight is written out only where it fits, newest first. */
  const labelled = (own: typeof events) => { let last = Infinity; return [...own].sort((x, y) => Date.parse(y.seen_at) - Date.parse(x.seen_at)).map(e => { const from = Date.parse(e.seen_at), room = last - from > 5 * 60_000; if (room) last = from; return { from, to: from + 1, kind: 'event' as const, text: room ? `${e.kind === 'landing' ? '↓' : '↑'} ${e.flight ?? e.callsign ?? ''}` : undefined, title: `${e.flight ?? e.callsign ?? e.hex}, ${e.kind} ${e.runway}, ${hm(from)}` }; }); };
  const airLanes: Lane[] = REFS.map(ref => { const own = events.filter(e => ref.split('/').includes(e.runway) && now - Date.parse(e.seen_at) < AIR_PAST), n = (k: string) => own.filter(e => e.kind === k).length; return { key: ref, a: ref, b: '', c: `${count(n('landing'), 'landing')}, ${count(n('departure'), 'departure')}`, on: is('runway', ref), pick: () => toggle({ kind: 'runway', id: ref }), marks: labelled(own) }; });

  // --- opening: wait for every first answer, but only 10 s once the direction and its forecast are answered, and 20 s at most. Nothing at all opens nothing
  const answer = (i: number, got: boolean, failed: boolean, stamp?: string | null): LoadingSource => ({ ...CONSOLE_SOURCES[i], state: got ? 'ready' : failed ? 'missing' : 'waiting', at: stamp });
  const loading = [answer(0, !!reported, !!ops.data || !!ops.error, reported?.observed_at), answer(1, !!directionChange.data?.change || !!directionChange.data?.outlook, !!directionChange.data || !!directionChange.error, directionChange.data?.generatedAt), answer(2, !!f, !!forecast.error, f?.generatedAt),
    answer(3, !!adsb, !!polled || !!adsbError, adsb?.generated_at), answer(4, !!taxi.data, !!taxi.error, taxi.data?.generated_at), answer(5, !!board.data, !!board.error, board.data?.generatedAt)];
  const waited = performance.now() - mounted.current, done = (s: LoadingSource) => s.state !== 'waiting';
  if (!entered.current && loading.some(s => s.state === 'ready') && (loading.every(done) || (waited > 10_000 && loading.slice(0, 2).every(done)) || waited > 20_000)) entered.current = true;
  if (!entered.current) return <LoadingScreen sources={loading} error={loading.every(s => s.state === 'missing')}/>;
  return <main className={`ops${view === 'decisions' ? ' is-decisions' : ''}`}>
    <header className="ops-head">
      <button className="ops-home" onClick={onBack} title="Back to the overview">Frankfurt EDDF</button>
      <nav className="ops-views" aria-label="View">{VIEWS.map(([id, label]) => <button key={id} aria-pressed={view === id} onClick={() => open(id)}>{label}</button>)}</nav>
      <p><button aria-pressed={selection?.kind === 'direction'} onClick={() => toggle({ kind: 'direction', id: '' })}><strong>Operating direction {(testing ? opposite : reportedOd) ?? '–'}</strong></button><span style={{ color: view !== 'decisions' && (testing || differs || expected) ? AMBER : MUTED }}>{testing ? `Test, reported is ${reportedOd}` : view === 'decisions' ? reported ? `reported since ${dt(reported.since)} UTC` : '' : outlook}</span></p>
      <button className="ops-status" style={{ color: late.length && !starting ? AMBER : MUTED }} aria-pressed={selection?.kind === 'data'} onClick={() => toggle({ kind: 'data', id: '' })}>{status}</button>
      <time className="ops-clock" dateTime={clock.toISOString()}><strong>{hm(now)}:{p2(clock.getUTCSeconds())}</strong> UTC<span>{local} local</span></time>
    </header>
    {view === 'decisions' && <OpsDecisions now={now} data={directionChange.data} error={directionChange.error} mismatch={differs ? `Aircraft are already using ${ops.data!.observed.direction}, reported is ${reportedOd}.` : null} limits={limits} departures={departures} board={board.data && now - Date.parse(board.data.generatedAt) < 3600_000 ? board.data.flights : null}
      map={<OpsMap key="decisions" {...maps} kind="ground" aircraft={affected.map(x => x.s.a)} taxiways={taxiways} routes={changeLines} track={[]}/>}/>}
    {view === 'all' && <div className="ops-body is-all">
      <section className="ops-left" aria-label="Runways and weather">
        <div className="ops-title"><h2>Runways</h2><span>{when}</span></div>
        <div className="ops-runway ops-cols"><span/><span>Use</span><span>Tailwind / limit</span></div>
        {sample ? REFS.map(ref => { const r = runwayInfo(ref, sample), bad = r.state === 'not_usable'; return <button key={ref} className="ops-row ops-runway" aria-pressed={is('runway', ref)} onClick={() => toggle({ kind: 'runway', id: ref })}><b>{r.end}</b><span style={{ color: bad ? RED : undefined }}>{bad ? 'not usable' : r.landing ? 'Landing' : 'Departure'}</span><span>{fx(r.tail, 1)} <i>/ {r.limit} kt</i></span></button>; }) : <p className="ops-empty">{forecast.error ? 'Weather data not available' : 'Loading'}</p>}
        {selection ? inspector : <>
        <div className="ops-title"><h2>Weather</h2></div>
        <div className="ops-weather ops-cols"><span/><span>Measured<br/>{cur ? hm(cur.t) : ''}</span><span>Forecast<br/>{fc ? hm(fc.t) : ''}</span></div>
        {weather.map(([k, a, b]) => <div key={k} className="ops-weather"><i>{k}</i><span>{a}</span><span>{b}</span></div>)}
        </>}
      </section>
      <div className="ops-half"><div className="ops-title"><h2>Ground <i>{held.length}</i></h2><button onClick={() => open('ground')}>Open view</button></div>{groundMap(false)}<List groups={groundGroups} empty={noSignal}/></div>
      <div className="ops-half"><div className="ops-title"><h2>Air <i>{flying.length + onRunway.length}</i></h2><button onClick={() => open('air')}>Open view</button></div>{airMap(false)}<div className="ops-tabbed">{airTabs}{airList}</div></div>
    </div>}
    {view === 'ground' && <div className="ops-body">
      <section className="ops-side" aria-label="Aircraft on the ground"><div className="ops-title"><h2>On the ground <i>{held.length}</i></h2><span>Ground time</span></div><List groups={groundGroups} empty={noSignal}/></section>
      {groundMap(true)}
      <section className="ops-right" aria-label="Details">{inspector}</section>
    </div>}
    {view === 'air' && <div className="ops-body">
      <section className="ops-side" aria-label="Aircraft in the air">{airTabs}{airList}</section>
      {airMap(true)}
      <section className="ops-right" aria-label="Details">{inspector}</section>
    </div>}
    {view === 'ground' ? <Strip title="Next take-offs" note="Ground time" lanes={groundLanes} now={now} past={PAST} ahead={AHEAD} empty={noSignal}/> : view === 'decisions' ? null : view === 'air' ? <Strip title="Runway movements" note="seen in ADS-B" lanes={airLanes} now={now} past={AIR_PAST} ahead={0} empty="" tall/> :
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
    </section>}
  </main>;
}
