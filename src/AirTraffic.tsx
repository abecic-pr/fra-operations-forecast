import { useEffect, useMemo, useRef, useState } from 'react';
import L from 'leaflet';
import type { TrafficBoard, TrafficFlight } from './data/traffic';
import { frankfurtTime } from './data/departures';

/** Live ADS-B positions from /api/aircraft (schema aircraft-0.1). Runways are what the aircraft's own track shows, never assignments. */
export type BoardMatch = { id: string; number: string; operation: 'landing' | 'departure'; airport: string | null; at: string; matched_by?: 'registration' | 'callsign' };
export type RunwaySeen = { runway: string; phase: 'takeoff_roll' | 'initial_climb' | 'final_approach' | 'landing_roll' | 'on_runway'; movement: 'landing' | 'departure' | null; basis: string };
export type Aircraft = { hex: string; callsign: string | null; registration: string | null; aircraft_type: string | null; latitude: number; longitude: number; altitude_ft: number | null; on_ground: boolean; ground_speed_kt: number | null; track_deg: number | null; vertical_rate_fpm: number | null; observed_at: string; board_flight: BoardMatch | null; runway_observation?: RunwaySeen | null; distance_nm?: number; fra_related?: boolean; ground_since?: string; ground_since_exact?: boolean };
export type RunwayEvent = { hex: string; kind: 'landing' | 'departure'; runway: string; phase: RunwaySeen['phase']; seen_at: string; callsign: string | null; registration: string | null; aircraft_type: string | null; flight: string | null; airport: string | null; board_at: string | null };
/** Last runway seen for an aircraft in this session: kept after it leaves the runway area. */
export type RunwayMemory = Map<string, RunwaySeen & { seenAt: string; flightId: string | null }>;
export type AircraftData = { schema_version: string; generated_at: string; source: { name: string; url: string; licence: string; status: string; error?: string }; radius_nm: number; aircraft: Aircraft[]; runway_events?: RunwayEvent[]; runway_events_since?: string | null };

const COLOR = { landing: '#63d6ff', departure: '#ffb688', none: '#e9efe9' };
const PLANE = 'M12 2l2 7 7 5v2l-7-2v5l2 2v1l-4-1-4 1v-1l2-2v-5l-7 2v-2l7-5z';
const MAX_AGE = 90_000;

/** background: keeps polling while the tab is not in front. Browsers may slow that down to once a minute. */
export function useAircraft(enabled: boolean, background = false) {
  const [data, setData] = useState<AircraftData | null>(null), [error, setError] = useState<string | null>(null);
  const runways = useRef<RunwayMemory>(new Map()), events = useRef<RunwayEvent[]>([]);
  useEffect(() => {
    if (!enabled) return;
    const controller = new AbortController();
    let last = Date.now();
    const load = () => fetch('/api/aircraft', { signal: controller.signal, cache: 'no-store' })
      .then(r => { if (!r.ok) throw new Error(`Aircraft positions unavailable (${r.status})`); return r.json(); })
      .then((value: AircraftData) => { if (value.schema_version !== 'aircraft-0.1') throw new Error('Unsupported aircraft data'); remember(runways.current, value); events.current = mergeEvents(events.current, value.runway_events ?? []); setData(value); setError(value.source.status === 'available' ? null : 'ADS-B source unavailable'); })
      .catch(reason => { if (reason.name !== 'AbortError') setError(String(reason.message ?? reason)); });
    void load();
    const timer = window.setInterval(() => { if (!document.hidden || (background && Date.now() - last >= 19_000)) { last = Date.now(); void load(); } }, 5_000);
    return () => { controller.abort(); window.clearInterval(timer); };
  }, [enabled, background]);
  return { data, error, runways: runways.current, events: events.current };
}

/** Server log + what this page has seen: one event per aircraft and kind within an hour, kept 3 h, newest first. */
function mergeEvents(known: RunwayEvent[], incoming: RunwayEvent[]) {
  const cutoff = Date.now() - 3 * 3600_000, out = known.filter(e => Date.parse(e.seen_at) >= cutoff);
  for (const e of incoming) if (Date.parse(e.seen_at) >= cutoff && !out.some(k => k.hex === e.hex && k.kind === e.kind && Math.abs(Date.parse(k.seen_at) - Date.parse(e.seen_at)) < 3600_000)) out.push(e);
  return out.sort((a, b) => Date.parse(b.seen_at) - Date.parse(a.seen_at));
}

/** FRA traffic only (on the airport, at a runway, on the board, or low and near), or the whole 60 NM airspace. */
export function scoped(data: AircraftData | null, scope: 'fra' | 'all'): AircraftData | null {
  return !data || scope === 'all' ? data : { ...data, aircraft: data.aircraft.filter(a => a.fra_related !== false) };
}

function remember(memory: RunwayMemory, value: AircraftData) {
  const cutoff = Date.now() - 45 * 60_000;
  for (const a of value.aircraft) if (a.runway_observation) memory.set(a.hex, { ...a.runway_observation, seenAt: a.observed_at, flightId: a.board_flight?.id ?? null });
  for (const [hex, seen] of memory) if (Date.parse(seen.seenAt) < cutoff) memory.delete(hex);
}
const PHASE: Record<RunwaySeen['phase'], string> = { takeoff_roll: 'take-off roll', initial_climb: 'climbing out', final_approach: 'on final', landing_roll: 'landing roll', on_runway: 'on the runway' };
export const runwayText = (r: RunwaySeen | undefined | null) => r ? `RWY ${r.runway} · ${PHASE[r.phase]}` : null;
/** Positions move on by speed and track between polls, at most 20 s: an estimate, marked as such in the panel. */
const MAX_EXTRAPOLATE_S = 20;
export function advanced(a: Aircraft, now: number): [number, number] {
  if (a.on_ground || a.ground_speed_kt === null || a.track_deg === null) return [a.latitude, a.longitude];
  const s = Math.min(MAX_EXTRAPOLATE_S, Math.max(0, (now - Date.parse(a.observed_at)) / 1000)), metres = a.ground_speed_kt * 0.5144 * s, rad = a.track_deg * Math.PI / 180;
  return [a.latitude + metres * Math.cos(rad) / 110_540, a.longitude + metres * Math.sin(rad) / (111_320 * Math.cos(a.latitude * Math.PI / 180))];
}
const altitude = (a: Aircraft) => a.on_ground ? 'Ground' : a.altitude_ft === null ? '—' : a.altitude_ft >= 6000 ? `FL${Math.round(a.altitude_ft / 100).toString().padStart(3, '0')}` : `${Math.round(a.altitude_ft / 100) * 100} ft`;
export const fresh = (a: Aircraft, now: number) => now - Date.parse(a.observed_at) <= MAX_AGE;

/** Plane markers on a map; colour from the matched board movement, grey when unmatched. Markers persist and glide between polls. */
export function AircraftPositions({ map, data, selected, onSelect, now, runways, filter = 'all' }: { map: L.Map | null; data: AircraftData | null; selected: string | null; onSelect: (hex: string) => void; now: number; runways?: RunwayMemory; filter?: TrafficFilter }) {
  const markers = useRef(new Map<string, { marker: L.Marker; aircraft: Aircraft }>()), group = useRef<L.LayerGroup | null>(null);
  useEffect(() => {
    if (!map) return;
    if (!map.getPane('aircraft')) { const pane = map.createPane('aircraft'); pane.style.zIndex = '640'; }
    group.current = L.layerGroup().addTo(map);
    return () => { group.current?.remove(); group.current = null; markers.current.clear(); };
  }, [map]);
  useEffect(() => {
    const layer = group.current; if (!map || !layer) return;
    const current = new Set<string>();
    for (const a of data?.aircraft ?? []) {
      if (!fresh(a, Date.now())) continue;
      current.add(a.hex);
      const color = COLOR[a.board_flight?.operation ?? 'none'], active = a.hex === selected, seen = runwayText(runways?.get(a.hex));
      const dim = filter !== 'all' && movementOf(a) !== filter;
      const icon = L.divIcon({ className: `live-plane${active ? ' is-selected' : ''}${a.on_ground ? ' is-ground' : ''}${dim ? ' is-dim' : ''}`, iconSize: [26, 26], iconAnchor: [13, 13],
        html: `<svg viewBox="0 0 24 24" style="transform:rotate(${a.track_deg ?? 0}deg)"><path d="${PLANE}" fill="${color}"/></svg>` });
      const label = document.createElement('span');
      label.textContent = `${a.board_flight?.number ?? a.callsign ?? a.registration ?? a.hex} · ${altitude(a)}${seen ? ` · ${seen}` : ''}`;
      const known = markers.current.get(a.hex);
      if (known) { known.marker.setIcon(icon); known.marker.unbindTooltip(); known.aircraft = a; }
      const marker = known?.marker ?? L.marker(advanced(a, Date.now()), { icon, pane: 'aircraft', keyboard: false, title: `${a.callsign ?? a.hex}` }).on('click', () => onSelect(a.hex)).addTo(layer);
      marker.bindTooltip(label, { permanent: active || Boolean(a.board_flight), direction: 'right', className: `live-plane-label${active ? ' is-selected' : ''}`, pane: 'aircraft' });
      if (!known) markers.current.set(a.hex, { marker, aircraft: a });
    }
    for (const [hex, item] of markers.current) if (!current.has(hex)) { item.marker.remove(); markers.current.delete(hex); }
  }, [map, data, selected, onSelect, runways, filter]);
  useEffect(() => { for (const { marker, aircraft } of markers.current.values()) marker.setLatLng(advanced(aircraft, now)); }, [now, data]);
  return null;
}

export type Movement = 'landing' | 'departure';
export type TrafficFilter = 'all' | Movement;
const movementOf = (a: Aircraft): Movement | null => a.runway_observation?.movement ?? a.board_flight?.operation ?? null;
/** The window for runway use, the KPIs and the timeline. */
export const USE_WINDOW = 30 * 60_000;
/** Physical runways, north to south, then 18. An event's runway (e.g. "25L") belongs to the pair that names it. */
export const RUNWAY_PAIRS = ['07L/25R', '07C/25C', '07R/25L', '18'] as const;
export const pairOf = (runway: string) => RUNWAY_PAIRS.find(p => p.split('/').includes(runway)) ?? null;
export type RunwayUse = { pair: string; ident: string; departure: number; landing: number; kind: Movement | null };
/** What the aircraft's own tracks showed in the last 30 min. Not an assignment and not the official runway status. */
export function runwayUse(events: RunwayEvent[], now: number): RunwayUse[] {
  return RUNWAY_PAIRS.map(pair => {
    const seen = events.filter(e => pairOf(e.runway) === pair && now - Date.parse(e.seen_at) <= USE_WINDOW && Date.parse(e.seen_at) <= now + 60_000);
    const departure = seen.filter(e => e.kind === 'departure').length, landing = seen.length - departure;
    const tally = new Map<string, number>(); for (const e of seen) tally.set(e.runway, (tally.get(e.runway) ?? 0) + 1);
    const ident = [...tally].sort((x, y) => y[1] - x[1])[0]?.[0] ?? pair;
    return { pair, ident, departure, landing, kind: !seen.length ? null : departure >= landing ? 'departure' : 'landing' };
  });
}
const label = (e: { flight: string | null; callsign: string | null; registration: string | null; hex: string }) => e.flight ?? e.callsign ?? e.registration ?? e.hex;
const ARROW = { landing: '↘', departure: '↗' } as const;

type Row = { flight: TrafficFlight; live: Aircraft | null };

/** Air traffic at FRA: what is at the runways now, the take-off/landing log and the board. Runways are seen on the aircraft's own track, never assignments. */
export function TrafficPanel({ board, failed, data, error, now, selected, onSelect, onClose, runways, events = [], scope = 'fra', onScope, total, filter, onFilter, onPickEvent }: { board: TrafficBoard | null; failed: boolean; data: AircraftData | null; error: string | null; now: number; selected: string | null; onSelect: (a: Aircraft) => void; onClose: () => void; runways?: RunwayMemory; events?: RunwayEvent[]; scope?: 'fra' | 'all'; onScope?: (scope: 'fra' | 'all') => void; total?: number; filter: TrafficFilter; onFilter: (f: TrafficFilter) => void; onPickEvent: (hex: string) => void }) {
  const [missing, setMissing] = useState<string | null>(null), [tab, setTab] = useState<'log' | 'board'>('log');
  const shown = (k: Movement | null) => filter === 'all' || k === filter;
  const live = useMemo(() => new Map((data?.aircraft ?? []).filter(a => a.board_flight && fresh(a, now)).map(a => [a.board_flight!.id, a])), [data, now]);
  const rows: Row[] = useMemo(() => (board?.flights ?? [])
    .filter(f => Date.parse(f.at) >= now - 30 * 60_000 && Date.parse(f.at) <= now + 3 * 3600_000 && shown(f.operation))
    .map(f => ({ flight: f, live: live.get(f.id) ?? null }))
    .sort((a, b) => Number(Boolean(b.live)) - Number(Boolean(a.live)) || Date.parse(a.flight.at) - Date.parse(b.flight.at)), [board, now, filter, live]);
  const airborne = (data?.aircraft ?? []).filter(a => fresh(a, now));
  const byFlight = useMemo(() => new Map([...(runways ?? new Map() as RunwayMemory).values()].filter(r => r.flightId).map(r => [r.flightId!, r])), [runways, data]);
  const use = useMemo(() => runwayUse(events, now), [events, now]);
  const recent = events.filter(e => now - Date.parse(e.seen_at) <= USE_WINDOW);
  const perRunway = (k: Movement) => use.filter(u => u[k]).map(u => `${u.ident} ${u[k]}`).join(' · ') || 'none seen';
  const nextDeparture = board?.flights.filter(f => f.operation === 'departure' && Date.parse(f.at) >= now && !/cancel|departed/i.test(f.status)).sort((a, b) => Date.parse(a.at) - Date.parse(b.at))[0];
  const atRunway = airborne.filter(a => a.runway_observation).sort((x, y) => x.runway_observation!.runway.localeCompare(y.runway_observation!.runway));
  const byHex = new Map(airborne.map(a => [a.hex, a]));
  const unmatched = airborne.filter(a => !a.board_flight);
  const fra = (total !== undefined && scope === 'fra') ? airborne.length : undefined;
  const kpis = [
    { kind: 'departure' as const, name: 'Departures', value: String(recent.filter(e => e.kind === 'departure').length), sub: `last 30 min · ${perRunway('departure')}` },
    { kind: 'landing' as const, name: 'Landings', value: String(recent.filter(e => e.kind === 'landing').length), sub: `last 30 min · ${perRunway('landing')}` },
    { kind: 'departure' as const, name: 'Next departure', value: nextDeparture ? frankfurtTime(nextDeparture.at) : '—', sub: nextDeparture ? `${nextDeparture.number} · board` : board ? 'none on the board' : 'board loading' }
  ];
  return <section className="glass air-traffic-panel" aria-label="Air traffic">
    <header><span aria-hidden="true" className="air-traffic-glyph">✈</span><h2>Air traffic</h2><span className="air-traffic-live-chip"><i />Live</span><span className="air-traffic-clock">{frankfurtTime(now)}</span><button aria-label="Hide air traffic" onClick={onClose}>✕</button></header>
    <div className="segmented air-traffic-scope" role="group" aria-label="Which aircraft">{(['fra', 'all'] as const).map(v => <button key={v} className={scope === v ? 'is-active' : ''} aria-pressed={scope === v} onClick={() => onScope?.(v)}>{v === 'fra' ? `FRA traffic${fra !== undefined ? ` (${fra})` : ''}` : `All airspace${total !== undefined ? ` (${total})` : ''}`}</button>)}</div>
    <dl className="air-traffic-kpis">{kpis.map(k => <div key={k.name}><dt><span aria-hidden="true" style={{ color: COLOR[k.kind] }}>{ARROW[k.kind]}</span>{k.name}</dt><dd>{k.value}</dd><small title={k.sub}>{k.sub}</small></div>)}</dl>
    <div className="air-traffic-chips" role="group" aria-label="Filter movements">{(['all', 'departure', 'landing'] as const).map(f => <button key={f} aria-pressed={filter === f} className={filter === f ? 'is-active' : ''} onClick={() => onFilter(f)}><i style={{ background: f === 'all' ? '#c7d5ce' : COLOR[f] }} />{f === 'all' ? 'All' : f === 'departure' ? 'Departures' : 'Landings'}</button>)}</div>
    <div className="air-traffic-now">
      <h3>At the runways now<small>on final · rolling · climbing out</small></h3>
      <ol className="air-traffic-list">
        {atRunway.map(a => { const r = a.runway_observation!, op = r.movement ?? a.board_flight?.operation ?? null; return <li key={a.hex} className={`${a.hex === selected ? 'is-selected' : ''}${shown(op) ? '' : ' is-dim'}`}><button onClick={() => onSelect(a)}>
          <span className="air-traffic-rwy is-big" data-kind={op ?? undefined}>{r.runway}</span>
          <span className="air-traffic-flight"><strong style={{ color: op ? COLOR[op] : undefined }}>{op ? ARROW[op] : '·'} {a.board_flight?.number ?? a.callsign ?? a.registration ?? a.hex}</strong><em>{PHASE[r.phase]}{a.board_flight?.airport ? ` · ${a.board_flight.operation === 'landing' ? 'from' : 'to'} ${a.board_flight.airport}` : a.aircraft_type ? ` · ${a.aircraft_type}` : ''}</em></span>
          <span className="air-traffic-live"><i />{altitude(a)}</span></button></li>; })}
        {!atRunway.length && <li className="air-traffic-empty">{data ? 'No aircraft on a runway, on final or climbing out right now.' : 'Loading positions…'}</li>}
      </ol>
    </div>
    <div className="air-traffic-tabs" role="tablist">{(['log', 'board'] as const).map(t => <button key={t} role="tab" aria-selected={tab === t} className={tab === t ? 'is-active' : ''} onClick={() => setTab(t)}>{t === 'log' ? 'Log' : 'Board'}</button>)}<small>{tab === 'log' ? (events.length ? `since ${frankfurtTime(events[events.length - 1].seen_at)}` : '') : 'passenger board times'}</small></div>
    {tab === 'log' ? <ol className="air-traffic-list air-traffic-log">
      {events.filter(e => shown(e.kind)).slice(0, 60).map(e => { const a = byHex.get(e.hex); return <li key={`${e.hex}-${e.kind}-${e.seen_at}`} className={e.hex === selected ? 'is-selected' : ''}><button onClick={() => a ? onSelect(a) : onPickEvent(e.hex)} aria-label={`${e.kind} ${label(e)} runway ${e.runway} at ${frankfurtTime(e.seen_at)}`}>
        <span className="air-traffic-time">{frankfurtTime(e.seen_at)}<small>seen</small></span>
        <span className="air-traffic-flight"><strong style={{ color: COLOR[e.kind] }}>{ARROW[e.kind]} {label(e)}</strong><em className={e.airport ? '' : 'is-muted'}>{e.airport ? `${e.kind === 'landing' ? 'from' : 'to'} ${e.airport}` : `not on the board${e.aircraft_type ? ` · ${e.aircraft_type}` : ''}`}</em></span>
        <span className="air-traffic-rwy" data-kind={e.kind}>{e.runway}</span></button></li>; })}
      {!events.some(e => shown(e.kind)) && <li className="air-traffic-empty">No take-off or landing seen yet. The log fills while this view is open.</li>}
    </ol> : <ol className="air-traffic-list">
      {rows.slice(0, 40).map(({ flight, live: a }) => { const seen = byFlight.get(flight.id) ?? (a ? runways?.get(a.hex) : undefined); return <li key={flight.id} className={a && a.hex === selected ? 'is-selected' : ''}>
        <button onClick={() => a ? onSelect(a) : setMissing(missing === flight.id ? null : flight.id)} aria-expanded={a ? undefined : missing === flight.id}>
          <span className="air-traffic-time">{frankfurtTime(flight.at)}<small>{flight.estimated ? 'est.' : 'sched.'}</small></span>
          <span className="air-traffic-flight"><strong style={{ color: COLOR[flight.operation] }}>{ARROW[flight.operation]} {flight.number}</strong><em>{flight.operation === 'landing' ? 'from' : 'to'} {flight.airport}</em></span>
          <span className="air-traffic-live">{seen && <span className="air-traffic-rwy" data-kind={flight.operation} title={runwayText(seen) ?? ''}>{seen.runway}</span>}{a ? <><i />{altitude(a)}</> : <small>{flight.status}</small>}</span>
        </button>
        {missing === flight.id && <p className="air-traffic-missing">No live position: not yet on ADS-B (at the gate, outside 60 NM or not received), or its registration and callsign do not match the board.</p>}
      </li>; })}
      {!rows.length && <li className="air-traffic-empty">{board ? 'No board movements in the next 3 h.' : failed ? 'Flight board unavailable.' : 'Loading flight board…'}</li>}
    </ol>}
    {error && <p className="air-traffic-missing">{error}</p>}
    <details className="air-traffic-note"><summary>Sources and limits</summary>Times: Fraport passenger board (Frankfurt time), not wheels-off/touchdown. Positions: ADS-B via {data?.source.name ?? 'adsb.lol'} ({data?.source.licence ?? 'ODbL'}), {data?.radius_nm ?? 60} NM, every 5 s; between updates planes move on by speed and track (at most 20 s). Linked to the board by registration, else by callsign; {unmatched.length} shown unmatched (grey). Runways and runway colours: seen on the aircraft's own track in the last 30 min, not assignments or official status. The take-off/landing log covers only the time this view has been open (here or for another user); it is not a complete movement record.</details>
  </section>;
}

/** Runways coloured by what the tracks showed in the last 30 min, with chevrons in the direction of travel. Replaces the runway highlight while traffic is shown. */
export function RunwayUseLayer({ map, events, now, filter }: { map: L.Map | null; events: RunwayEvent[]; now: number; filter: TrafficFilter }) {
  const [lines, setLines] = useState<{ ref: string; coords: L.LatLngTuple[] }[]>([]);
  useEffect(() => {
    const controller = new AbortController();
    fetch('/data/frankfurt-airport.geojson', { signal: controller.signal }).then(r => r.json()).then((data: { features: { properties: { aeroway: string; ref?: string }; geometry: { type: string; coordinates: number[][] } }[] }) => {
      setLines(data.features.filter(f => f.properties.aeroway === 'runway' && f.geometry.type === 'LineString' && f.properties.ref).map(f => ({ ref: f.properties.ref!, coords: f.geometry.coordinates.map(([lon, lat]) => [lat, lon] as L.LatLngTuple) })));
    }).catch(() => {});
    return () => controller.abort();
  }, []);
  const minute = Math.floor(now / 60_000);
  const use = useMemo(() => runwayUse(events, now), [events, minute]);
  useEffect(() => {
    if (!map || !lines.length) return;
    const group = L.layerGroup().addTo(map);
    for (const u of use) {
      const line = lines.find(l => l.ref === u.pair); if (!line) continue;
      const on = u.kind !== null && (filter === 'all' || filter === u.kind), color = u.kind ? COLOR[u.kind] : COLOR.none;
      L.polyline(line.coords, { color: '#0b1630', weight: 11, opacity: .45, interactive: false }).addTo(group);
      const path = L.polyline(line.coords, { color, weight: u.kind ? 6 : 4, opacity: on ? .95 : u.kind ? .35 : .45, dashArray: u.kind ? undefined : '6 8', interactive: false }).addTo(group);
      const text = u.kind ? [u.departure && `↗ ${u.departure}`, u.landing && `↘ ${u.landing}`].filter(Boolean).join(' ') : '–';
      // The centre and south runways lie close together: their labels go above and below the line so they never touch.
      const side = u.pair === '07C/25C' ? { direction: 'top' as const, offset: L.point(0, -8) } : u.pair === '07R/25L' ? { direction: 'bottom' as const, offset: L.point(0, 8) } : { direction: 'center' as const };
      path.bindTooltip(`${u.ident} ${text}`, { permanent: true, ...side, className: `runway-use-label${u.kind ? ` is-${u.kind}` : ''}${on || !u.kind ? '' : ' is-dim'}` });
      if (!u.kind || !/^\d{2}/.test(u.ident)) continue;
      // Travel direction from the runway number (×10° ≈ heading); the map is north-up.
      const bearing = Number(u.ident.slice(0, 2)) * 10, [a, b] = [line.coords[0], line.coords[line.coords.length - 1]];
      for (const f of [.3, .55, .8]) L.marker([a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f], { interactive: false, keyboard: false, icon: L.divIcon({ className: 'runway-flow', iconSize: [16, 16], iconAnchor: [8, 8], html: `<svg viewBox="-8 -8 16 16" style="transform:rotate(${bearing - 90}deg);opacity:${on ? 1 : .35}"><path d="M-3 -5 L3 0 L-3 5"/></svg>` }) }).addTo(group);
    }
    return () => { group.remove(); };
  }, [map, lines, use, filter]);
  return null;
}

/** Who took off and landed where in the last 30 min: one lane per runway, from the log. */
export function RunwayTimeline({ events, now, filter, selected, onPick }: { events: RunwayEvent[]; now: number; filter: TrafficFilter; selected: string | null; onPick: (hex: string) => void }) {
  const W = 560, x0 = 52, x1 = 548, start = now - USE_WINDOW;
  const X = (t: number) => x0 + (t - start) / USE_WINDOW * (x1 - x0);
  const use = runwayUse(events, now), Y = (i: number) => 14 + i * 23;
  const logStart = events.length ? Date.parse(events[events.length - 1].seen_at) : now;
  const recent = events.filter(e => Date.parse(e.seen_at) >= start && pairOf(e.runway));
  const pick = recent.find(e => e.hex === selected);
  const ticks = [0, 10, 20].map(m => start + m * 60_000);
  return <section className="glass runway-timeline" aria-label="Runway use, last 30 minutes">
    <h3>Who takes off and lands where · last 30 min<small>{pick ? `${label(pick)} · ${frankfurtTime(pick.seen_at)} · ${pick.runway}` : 'Select a movement to highlight it'}</small></h3>
    <svg viewBox={`0 0 ${W} 112`} role="img" aria-label={`Runway timeline: ${use.map(u => `${u.ident} ${u.departure} departures, ${u.landing} landings`).join('; ')}`}>
      {logStart > start && <><rect x={x0} y={4} width={Math.min(x1, X(logStart)) - x0} height={86} className="gap" /><text x={(x0 + Math.min(x1, X(logStart))) / 2} y={50} textAnchor="middle" className="muted">log not yet running</text></>}
      {use.map((u, i) => <g key={u.pair}><line x1={x0} x2={x1} y1={Y(i)} y2={Y(i)} className="lane" /><text x={0} y={Y(i) + 4} className="rwy" fill={u.kind ? COLOR[u.kind] : '#acbeb4'}>{u.ident}</text></g>)}
      {ticks.map(t => <text key={t} x={X(t)} y={106} textAnchor="middle" className="muted">{frankfurtTime(t)}</text>)}
      <line x1={x1} x2={x1} y1={2} y2={92} className="now" /><text x={x1} y={106} textAnchor="end" className="now-label">now</text>
      {recent.map(e => { const i = RUNWAY_PAIRS.indexOf(pairOf(e.runway)!), on = filter === 'all' || filter === e.kind, active = e.hex === selected; return <g key={`${e.hex}-${e.kind}-${e.seen_at}`} opacity={on ? 1 : .2} onClick={() => onPick(e.hex)} style={{ cursor: 'pointer' }}>
        <title>{`${frankfurtTime(e.seen_at)} ${e.kind} ${label(e)} · ${e.runway}`}</title>
        <circle cx={X(Date.parse(e.seen_at))} cy={Y(i)} r={active ? 6.5 : 4.5} fill={COLOR[e.kind]} className="mark" />
        {active && <text x={X(Date.parse(e.seen_at))} y={Y(i) - 9} textAnchor="middle" className="mark-label">{label(e)}</text>}
      </g>; })}
    </svg>
  </section>;
}
