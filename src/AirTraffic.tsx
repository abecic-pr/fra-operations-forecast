import { useEffect, useMemo, useState } from 'react';
import L from 'leaflet';
import type { TrafficBoard, TrafficFlight } from './data/traffic';
import { frankfurtTime } from './data/departures';

/** Live ADS-B positions from /api/aircraft (schema aircraft-0.1). Positions are observations, never runway assignments. */
export type BoardMatch = { id: string; number: string; operation: 'landing' | 'departure'; airport: string | null; at: string };
export type Aircraft = { hex: string; callsign: string | null; registration: string | null; aircraft_type: string | null; latitude: number; longitude: number; altitude_ft: number | null; on_ground: boolean; ground_speed_kt: number | null; track_deg: number | null; vertical_rate_fpm: number | null; observed_at: string; board_flight: BoardMatch | null };
export type AircraftData = { schema_version: string; generated_at: string; source: { name: string; url: string; licence: string; status: string; error?: string }; radius_nm: number; aircraft: Aircraft[] };

const COLOR = { landing: '#63d6ff', departure: '#ffb688', none: '#e9efe9' };
const PLANE = 'M12 2l2 7 7 5v2l-7-2v5l2 2v1l-4-1-4 1v-1l2-2v-5l-7 2v-2l7-5z';
const MAX_AGE = 90_000;

export function useAircraft(enabled: boolean) {
  const [data, setData] = useState<AircraftData | null>(null), [error, setError] = useState<string | null>(null);
  useEffect(() => {
    if (!enabled) return;
    const controller = new AbortController();
    const load = () => fetch('/api/aircraft', { signal: controller.signal, cache: 'no-store' })
      .then(r => { if (!r.ok) throw new Error(`Aircraft positions unavailable (${r.status})`); return r.json(); })
      .then((value: AircraftData) => { if (value.schema_version !== 'aircraft-0.1') throw new Error('Unsupported aircraft data'); setData(value); setError(value.source.status === 'available' ? null : 'ADS-B source unavailable'); })
      .catch(reason => { if (reason.name !== 'AbortError') setError(String(reason.message ?? reason)); });
    void load();
    const timer = window.setInterval(() => { if (!document.hidden) void load(); }, 10_000);
    return () => { controller.abort(); window.clearInterval(timer); };
  }, [enabled]);
  return { data, error };
}

const altitude = (a: Aircraft) => a.on_ground ? 'Ground' : a.altitude_ft === null ? '—' : a.altitude_ft >= 6000 ? `FL${Math.round(a.altitude_ft / 100).toString().padStart(3, '0')}` : `${Math.round(a.altitude_ft / 100) * 100} ft`;
const fresh = (a: Aircraft, now: number) => now - Date.parse(a.observed_at) <= MAX_AGE;

/** Plane markers on a map; colour from the matched board movement, grey when unmatched. */
export function AircraftPositions({ map, data, selected, onSelect, now }: { map: L.Map | null; data: AircraftData | null; selected: string | null; onSelect: (hex: string) => void; now: number }) {
  useEffect(() => {
    if (!map || !data) return;
    if (!map.getPane('aircraft')) { const pane = map.createPane('aircraft'); pane.style.zIndex = '640'; }
    const group = L.layerGroup().addTo(map);
    for (const a of data.aircraft) {
      if (!fresh(a, now)) continue;
      const color = COLOR[a.board_flight?.operation ?? 'none'], active = a.hex === selected;
      const icon = L.divIcon({ className: `live-plane${active ? ' is-selected' : ''}${a.on_ground ? ' is-ground' : ''}`, iconSize: [26, 26], iconAnchor: [13, 13],
        html: `<svg viewBox="0 0 24 24" style="transform:rotate(${a.track_deg ?? 0}deg)"><path d="${PLANE}" fill="${color}"/></svg>` });
      const label = document.createElement('span');
      label.textContent = `${a.board_flight?.number ?? a.callsign ?? a.hex} · ${altitude(a)}`;
      L.marker([a.latitude, a.longitude], { icon, pane: 'aircraft', keyboard: false, title: `${a.callsign ?? a.hex}` })
        .bindTooltip(label, { permanent: active || Boolean(a.board_flight), direction: 'right', className: 'live-plane-label', pane: 'aircraft' })
        .on('click', () => onSelect(a.hex)).addTo(group);
    }
    return () => { group.remove(); };
  }, [map, data, selected, onSelect, now]);
  return null;
}

type Row = { flight: TrafficFlight; live: Aircraft | null };

/** Upcoming board movements (next 3 h) with live position where an ADS-B callsign matches exactly. */
export function TrafficPanel({ board, failed, data, error, now, selected, onSelect, onClose }: { board: TrafficBoard | null; failed: boolean; data: AircraftData | null; error: string | null; now: number; selected: string | null; onSelect: (a: Aircraft) => void; onClose: () => void }) {
  const [filter, setFilter] = useState<'all' | 'landing' | 'departure'>('all');
  const live = useMemo(() => new Map((data?.aircraft ?? []).filter(a => a.board_flight && fresh(a, now)).map(a => [a.board_flight!.id, a])), [data, now]);
  const rows: Row[] = useMemo(() => (board?.flights ?? [])
    .filter(f => Date.parse(f.at) >= now - 30 * 60_000 && Date.parse(f.at) <= now + 3 * 3600_000 && (filter === 'all' || f.operation === filter))
    .map(f => ({ flight: f, live: live.get(f.id) ?? null }))
    .sort((a, b) => Number(Boolean(b.live)) - Number(Boolean(a.live)) || Date.parse(a.flight.at) - Date.parse(b.flight.at)), [board, now, filter, live]);
  const airborne = (data?.aircraft ?? []).filter(a => fresh(a, now));
  const unmatched = airborne.filter(a => !a.board_flight);
  const counts = { landing: board?.flights.filter(f => f.operation === 'landing' && Date.parse(f.at) >= now && Date.parse(f.at) <= now + 3600_000).length ?? 0, departure: board?.flights.filter(f => f.operation === 'departure' && Date.parse(f.at) >= now && Date.parse(f.at) <= now + 3600_000).length ?? 0 };
  return <section className="glass air-traffic-panel" aria-label="Air traffic">
    <header><span aria-hidden="true" className="air-traffic-glyph">✈</span><h2>Air traffic</h2><span className="radar-split-chip">Live</span><button aria-label="Hide air traffic" onClick={onClose}>✕</button></header>
    <div className="air-traffic-counts"><span><b style={{ color: COLOR.landing }}>{counts.landing}</b> landings</span><span><b style={{ color: COLOR.departure }}>{counts.departure}</b> departures</span><span><b>{airborne.length}</b> on radar</span><small>next 60 min · board times</small></div>
    <div className="segmented air-traffic-filter">{(['all', 'landing', 'departure'] as const).map(f => <button key={f} className={filter === f ? 'is-active' : ''} aria-pressed={filter === f} onClick={() => setFilter(f)}>{f === 'all' ? 'All' : f === 'landing' ? 'Landings' : 'Departures'}</button>)}</div>
    <ol className="air-traffic-list">
      {rows.slice(0, 40).map(({ flight, live: a }) => <li key={flight.id} className={a && a.hex === selected ? 'is-selected' : ''}>
        <button disabled={!a} onClick={() => a && onSelect(a)} aria-label={`${flight.number} ${flight.operation} ${flight.airport} ${frankfurtTime(flight.at)}${a ? ', show position' : ''}`}>
          <span className="air-traffic-time">{frankfurtTime(flight.at)}<small>{flight.estimated ? 'est.' : 'sched.'}</small></span>
          <span className="air-traffic-flight"><strong style={{ color: COLOR[flight.operation] }}>{flight.operation === 'landing' ? '↘' : '↗'} {flight.number}</strong><em>{flight.operation === 'landing' ? 'from' : 'to'} {flight.airport}</em></span>
          <span className="air-traffic-live">{a ? <><i />{altitude(a)}</> : <small>{flight.status}</small>}</span>
        </button></li>)}
      {!rows.length && <li className="air-traffic-empty">{board ? 'No board movements in the next 3 h.' : failed ? 'Flight board unavailable.' : 'Loading flight board…'}</li>}
    </ol>
    <p className="air-traffic-note">{error ? `${error}. ` : ''}Times: Fraport passenger board (Frankfurt time), not wheels-off/touchdown. Positions: ADS-B via {data?.source.name ?? 'adsb.lol'} ({data?.source.licence ?? 'ODbL'}), {data?.radius_nm ?? 60} NM. A position is linked only when its callsign equals the flight number; {unmatched.length} aircraft unmatched (grey). No runway is inferred.</p>
  </section>;
}
