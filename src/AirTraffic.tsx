import { useEffect, useMemo, useRef, useState } from 'react';
import L from 'leaflet';
import type { TrafficBoard, TrafficFlight } from './data/traffic';
import { frankfurtTime } from './data/departures';

/** Live ADS-B positions from /api/aircraft (schema aircraft-0.1). Runways are what the aircraft's own track shows, never assignments. */
export type BoardMatch = { id: string; number: string; operation: 'landing' | 'departure'; airport: string | null; at: string; matched_by?: 'registration' | 'callsign' };
export type RunwaySeen = { runway: string; phase: 'takeoff_roll' | 'initial_climb' | 'final_approach' | 'landing_roll' | 'on_runway'; movement: 'landing' | 'departure' | null; basis: string };
export type Aircraft = { hex: string; callsign: string | null; registration: string | null; aircraft_type: string | null; latitude: number; longitude: number; altitude_ft: number | null; on_ground: boolean; ground_speed_kt: number | null; track_deg: number | null; vertical_rate_fpm: number | null; observed_at: string; board_flight: BoardMatch | null; runway_observation?: RunwaySeen | null; distance_nm?: number; fra_related?: boolean };
export type RunwayEvent = { hex: string; kind: 'landing' | 'departure'; runway: string; phase: RunwaySeen['phase']; seen_at: string; callsign: string | null; registration: string | null; aircraft_type: string | null; flight: string | null; airport: string | null; board_at: string | null };
/** Last runway seen for an aircraft in this session: kept after it leaves the runway area. */
export type RunwayMemory = Map<string, RunwaySeen & { seenAt: string; flightId: string | null }>;
export type AircraftData = { schema_version: string; generated_at: string; source: { name: string; url: string; licence: string; status: string; error?: string }; radius_nm: number; aircraft: Aircraft[]; runway_events?: RunwayEvent[]; runway_events_since?: string | null };

const COLOR = { landing: '#63d6ff', departure: '#ffb688', none: '#e9efe9' };
const PLANE = 'M12 2l2 7 7 5v2l-7-2v5l2 2v1l-4-1-4 1v-1l2-2v-5l-7 2v-2l7-5z';
const MAX_AGE = 90_000;

export function useAircraft(enabled: boolean) {
  const [data, setData] = useState<AircraftData | null>(null), [error, setError] = useState<string | null>(null);
  const runways = useRef<RunwayMemory>(new Map()), events = useRef<RunwayEvent[]>([]);
  useEffect(() => {
    if (!enabled) return;
    const controller = new AbortController();
    const load = () => fetch('/api/aircraft', { signal: controller.signal, cache: 'no-store' })
      .then(r => { if (!r.ok) throw new Error(`Aircraft positions unavailable (${r.status})`); return r.json(); })
      .then((value: AircraftData) => { if (value.schema_version !== 'aircraft-0.1') throw new Error('Unsupported aircraft data'); remember(runways.current, value); events.current = mergeEvents(events.current, value.runway_events ?? []); setData(value); setError(value.source.status === 'available' ? null : 'ADS-B source unavailable'); })
      .catch(reason => { if (reason.name !== 'AbortError') setError(String(reason.message ?? reason)); });
    void load();
    const timer = window.setInterval(() => { if (!document.hidden) void load(); }, 5_000);
    return () => { controller.abort(); window.clearInterval(timer); };
  }, [enabled]);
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
function advanced(a: Aircraft, now: number): [number, number] {
  if (a.on_ground || a.ground_speed_kt === null || a.track_deg === null) return [a.latitude, a.longitude];
  const s = Math.min(MAX_EXTRAPOLATE_S, Math.max(0, (now - Date.parse(a.observed_at)) / 1000)), metres = a.ground_speed_kt * 0.5144 * s, rad = a.track_deg * Math.PI / 180;
  return [a.latitude + metres * Math.cos(rad) / 110_540, a.longitude + metres * Math.sin(rad) / (111_320 * Math.cos(a.latitude * Math.PI / 180))];
}
const altitude = (a: Aircraft) => a.on_ground ? 'Ground' : a.altitude_ft === null ? '—' : a.altitude_ft >= 6000 ? `FL${Math.round(a.altitude_ft / 100).toString().padStart(3, '0')}` : `${Math.round(a.altitude_ft / 100) * 100} ft`;
const fresh = (a: Aircraft, now: number) => now - Date.parse(a.observed_at) <= MAX_AGE;

/** Plane markers on a map; colour from the matched board movement, grey when unmatched. Markers persist and glide between polls. */
export function AircraftPositions({ map, data, selected, onSelect, now, runways }: { map: L.Map | null; data: AircraftData | null; selected: string | null; onSelect: (hex: string) => void; now: number; runways?: RunwayMemory }) {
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
      const icon = L.divIcon({ className: `live-plane${active ? ' is-selected' : ''}${a.on_ground ? ' is-ground' : ''}`, iconSize: [26, 26], iconAnchor: [13, 13],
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
  }, [map, data, selected, onSelect, runways]);
  useEffect(() => { for (const { marker, aircraft } of markers.current.values()) marker.setLatLng(advanced(aircraft, now)); }, [now, data]);
  return null;
}

type Row = { flight: TrafficFlight; live: Aircraft | null };

/** Upcoming board movements (next 3 h) with live position where an ADS-B callsign matches exactly. */
export function TrafficPanel({ board, failed, data, error, now, selected, onSelect, onClose, runways, events = [], scope = 'fra', onScope, total }: { board: TrafficBoard | null; failed: boolean; data: AircraftData | null; error: string | null; now: number; selected: string | null; onSelect: (a: Aircraft) => void; onClose: () => void; runways?: RunwayMemory; events?: RunwayEvent[]; scope?: 'fra' | 'all'; onScope?: (scope: 'fra' | 'all') => void; total?: number }) {
  const [filter, setFilter] = useState<'all' | 'landing' | 'departure'>('all'), [missing, setMissing] = useState<string | null>(null), [tab, setTab] = useState<'runways' | 'board'>('runways');
  const live = useMemo(() => new Map((data?.aircraft ?? []).filter(a => a.board_flight && fresh(a, now)).map(a => [a.board_flight!.id, a])), [data, now]);
  const rows: Row[] = useMemo(() => (board?.flights ?? [])
    .filter(f => Date.parse(f.at) >= now - 30 * 60_000 && Date.parse(f.at) <= now + 3 * 3600_000 && (filter === 'all' || f.operation === filter))
    .map(f => ({ flight: f, live: live.get(f.id) ?? null }))
    .sort((a, b) => Number(Boolean(b.live)) - Number(Boolean(a.live)) || Date.parse(a.flight.at) - Date.parse(b.flight.at)), [board, now, filter, live]);
  const airborne = (data?.aircraft ?? []).filter(a => fresh(a, now));
  const byFlight = useMemo(() => new Map([...(runways ?? new Map() as RunwayMemory).values()].filter(r => r.flightId).map(r => [r.flightId!, r])), [runways, data]);
  const inUse = useMemo(() => {
    const tally: Record<'departure' | 'landing', Record<string, number>> = { departure: {}, landing: {} };
    for (const e of events) if (now - Date.parse(e.seen_at) <= 30 * 60_000) tally[e.kind][e.runway] = (tally[e.kind][e.runway] ?? 0) + 1;
    const list = (m: Record<string, number>) => Object.entries(m).sort((x, y) => y[1] - x[1]).map(([rwy, n]) => `${rwy} (${n})`).join(' · ') || '—';
    return { departure: list(tally.departure), landing: list(tally.landing) };
  }, [events, now]);
  const atRunway = airborne.filter(a => a.runway_observation).sort((x, y) => x.runway_observation!.runway.localeCompare(y.runway_observation!.runway));
  const byHex = new Map(airborne.map(a => [a.hex, a]));
  const since = events.length ? events[events.length - 1].seen_at : data?.runway_events_since ?? null;
  const unmatched = airborne.filter(a => !a.board_flight);
  const counts = { landing: board?.flights.filter(f => f.operation === 'landing' && Date.parse(f.at) >= now && Date.parse(f.at) <= now + 3600_000).length ?? 0, departure: board?.flights.filter(f => f.operation === 'departure' && Date.parse(f.at) >= now && Date.parse(f.at) <= now + 3600_000).length ?? 0 };
  return <section className="glass air-traffic-panel" aria-label="Air traffic">
    <header><span aria-hidden="true" className="air-traffic-glyph">✈</span><h2>Air traffic</h2><span className="radar-split-chip">Live</span><button aria-label="Hide air traffic" onClick={onClose}>✕</button></header>
    <div className="air-traffic-counts"><span><b style={{ color: COLOR.landing }}>{counts.landing}</b> landings</span><span><b style={{ color: COLOR.departure }}>{counts.departure}</b> departures</span><span><b>{airborne.length}</b> {scope === 'fra' ? 'FRA traffic' : 'on radar'}</span><small>next 60 min · board times</small></div>
    <div className="segmented air-traffic-scope" role="group" aria-label="Which aircraft">{(['fra', 'all'] as const).map(v => <button key={v} className={scope === v ? 'is-active' : ''} aria-pressed={scope === v} onClick={() => onScope?.(v)}>{v === 'fra' ? 'FRA traffic' : `All airspace${total !== undefined ? ` (${total})` : ''}`}</button>)}</div>
    <div className="air-traffic-runways" aria-label="Runways seen in use, last 30 minutes"><span><b style={{ color: COLOR.departure }}>Take-offs</b>{inUse.departure}</span><span><b style={{ color: COLOR.landing }}>Landings</b>{inUse.landing}</span><small>Runways seen on ADS-B tracks · last 30 min</small></div>
    <div className="air-traffic-tabs" role="tablist">{(['runways', 'board'] as const).map(t => <button key={t} role="tab" aria-selected={tab === t} className={tab === t ? 'is-active' : ''} onClick={() => setTab(t)}>{t === 'runways' ? 'Runways' : 'Board'}</button>)}</div>
    {tab === 'runways' ? <div className="air-traffic-log">
      <h3>At the runways now</h3>
      <ol className="air-traffic-list">
        {atRunway.map(a => { const r = a.runway_observation!, op = r.movement ?? a.board_flight?.operation; return <li key={a.hex} className={a.hex === selected ? 'is-selected' : ''}><button onClick={() => onSelect(a)}>
          <span className="air-traffic-rwy is-big">{r.runway}</span>
          <span className="air-traffic-flight"><strong style={{ color: op ? COLOR[op] : undefined }}>{op === 'landing' ? '↘' : op === 'departure' ? '↗' : '·'} {a.board_flight?.number ?? a.callsign ?? a.registration ?? a.hex}</strong><em>{PHASE[r.phase]}{a.board_flight?.airport ? ` · ${a.board_flight.operation === 'landing' ? 'from' : 'to'} ${a.board_flight.airport}` : ''}</em></span>
          <span className="air-traffic-live"><i />{altitude(a)}</span></button></li>; })}
        {!atRunway.length && <li className="air-traffic-empty">{data ? 'No aircraft on a runway, on final or in the initial climb right now.' : 'Loading positions…'}</li>}
      </ol>
      <h3>Take-offs and landings{since ? <small> · since {frankfurtTime(since)}</small> : null}</h3>
      <ol className="air-traffic-list">
        {events.slice(0, 60).map(e => { const a = byHex.get(e.hex); return <li key={`${e.hex}-${e.kind}-${e.seen_at}`} className={a && a.hex === selected ? 'is-selected' : ''}><button onClick={() => a && onSelect(a)} disabled={!a} aria-label={`${e.kind} ${e.flight ?? e.callsign ?? e.hex} runway ${e.runway} at ${frankfurtTime(e.seen_at)}`}>
          <span className="air-traffic-time">{frankfurtTime(e.seen_at)}<small>seen</small></span>
          <span className="air-traffic-flight"><strong style={{ color: COLOR[e.kind] }}>{e.kind === 'landing' ? '↘' : '↗'} {e.flight ?? e.callsign ?? e.registration ?? e.hex}</strong><em>{e.airport ? `${e.kind === 'landing' ? 'from' : 'to'} ${e.airport}` : e.aircraft_type ?? 'not on the board'}</em></span>
          <span className="air-traffic-live"><span className="air-traffic-rwy">{e.runway}</span></span></button></li>; })}
        {!events.length && <li className="air-traffic-empty">No take-off or landing seen yet. The log fills while this view is open.</li>}
      </ol>
    </div> : <>
    <div className="segmented air-traffic-filter">{(['all', 'landing', 'departure'] as const).map(f => <button key={f} className={filter === f ? 'is-active' : ''} aria-pressed={filter === f} onClick={() => setFilter(f)}>{f === 'all' ? 'All' : f === 'landing' ? 'Landings' : 'Departures'}</button>)}</div>
    <ol className="air-traffic-list">
      {rows.slice(0, 40).map(({ flight, live: a }) => { const seen = byFlight.get(flight.id) ?? (a ? runways?.get(a.hex) : undefined); return <li key={flight.id} className={a && a.hex === selected ? 'is-selected' : ''}>
        <button onClick={() => { if (a) { setMissing(null); onSelect(a); } else setMissing(missing === flight.id ? null : flight.id); }} aria-label={`${flight.number} ${flight.operation} ${flight.airport} ${frankfurtTime(flight.at)}${a ? ', show position' : ', no live position'}`}>
          <span className="air-traffic-time">{frankfurtTime(flight.at)}<small>{flight.estimated ? 'est.' : 'sched.'}</small></span>
          <span className="air-traffic-flight"><strong style={{ color: COLOR[flight.operation] }}>{flight.operation === 'landing' ? '↘' : '↗'} {flight.number}</strong><em>{flight.operation === 'landing' ? 'from' : 'to'} {flight.airport}</em></span>
          <span className="air-traffic-live">{seen && <span className="air-traffic-rwy" title={runwayText(seen) ?? ''}>{seen.runway}</span>}{a ? <><i />{altitude(a)}</> : <small>{flight.status}</small>}</span>
        </button>
        {missing === flight.id && <p className="air-traffic-missing">No live position: not yet on ADS-B (at the gate, outside 60 NM or not received), or its registration and callsign do not match the board.</p>}
      </li>; })}
      {!rows.length && <li className="air-traffic-empty">{board ? 'No board movements in the next 3 h.' : failed ? 'Flight board unavailable.' : 'Loading flight board…'}</li>}
    </ol></>}
    {error && <p className="air-traffic-missing">{error}</p>}
    <details className="air-traffic-note"><summary>Sources and limits</summary>Times: Fraport passenger board (Frankfurt time), not wheels-off/touchdown. Positions: ADS-B via {data?.source.name ?? 'adsb.lol'} ({data?.source.licence ?? 'ODbL'}), {data?.radius_nm ?? 60} NM, every 5 s; between updates planes move on by speed and track (at most 20 s). Linked to the board by registration, else by callsign; {unmatched.length} shown unmatched (grey). Runways: seen on the aircraft's own track, not assignments. The take-off/landing log covers only the time this view has been open (here or for another user); it is not a complete movement record.</details>
  </section>;
}
