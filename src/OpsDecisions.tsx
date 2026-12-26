import { useState, type ReactNode } from 'react';
import { barb, percent, stillHandled, type ChangeForecast, type DirectionChange, type Mark } from './data/directionChange';
import type { BoardFlight } from './data/ops';
import { boardTime } from './data/ops';
import { AMBER, MUTED, RED, day, fx, hm } from './opsShared';

export type LimitCheck = { id: 'r18' | 'landing'; ok: boolean | null; title: string; note: string; open?: () => void };
export type Departure = { key: string; flight: string; place: string; a: number | null; b: number | null; on: boolean; pick: () => void };
type Props = { now: number; data: DirectionChange | null; error: string | null; mismatch: string | null; limits: LimitCheck[]; departures: Departure[]; board: BoardFlight[] | null; map: ReactNode };

const H = 3600_000, LONGER = 500, NEAR = 45 * 60_000, KEY = 'fra-ops-direction-decision';
const km = (m: number) => `${(m / 1000).toFixed(1)} km`;
const load = (): Mark | null => { try { return JSON.parse(window.localStorage.getItem(KEY) ?? 'null'); } catch { return null; } };

export default function OpsDecisions({ now, data, error, mismatch, limits, departures, board, map }: Props) {
  const [mark, setMark] = useState<Mark | null>(load);
  const save = (how: Mark['how'] | null) => { const next = how && data?.change ? { how, to: data.change.to, since: data.since, middle: data.change.middle } : null; setMark(next); try { window.localStorage.setItem(KEY, JSON.stringify(next)); } catch { /* the mark then lasts until the page closes */ } };
  const at = (t: string | number) => `${day(t) === day(now) ? '' : `${day(t)} `}${hm(t)}`, span = (c: ChangeForecast) => `${at(Math.max(now, Date.parse(c.from)))} to ${day(c.until) === day(Math.max(now, Date.parse(c.from))) ? hm(c.until) : at(c.until)} UTC`;
  const c = data?.change ?? null, alert = !!c?.alert, handled = alert && stillHandled(mark, data!), open = alert && !handled;
  const near = alert && Date.parse(c!.from) - now < NEAR, rows = near ? departures : [], longer = rows.filter(r => r.a !== null && r.b !== null && r.b - r.a >= LONGER).length;
  const start = c ? Math.max(now, Date.parse(c.middle)) : 0, planned = alert && board ? board.filter(f => f.operation === 'departure' && boardTime(f) >= start && boardTime(f) < start + 3 * H && !/cancel|departed/i.test(f.status)) : [];
  // an exceeded landing limit is the reason for a reported change, not a second decision
  const landing = limits.find(l => l.id === 'landing' && l.ok === false), broken = limits.filter(l => l.ok === false && !(alert && l === landing)), fine = limits.filter(l => l.ok), unchecked = limits.filter(l => l.ok === null), plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;
  const title = !data ? error ? 'Change forecast not available' : 'Loading' : !c ? 'Change forecast not available' : alert ? `Change to ${c.to}: ${percent(c.probability)}, likely ${span(c)}` : c.probability < .4 ? 'No direction change expected' : `Change to ${c.to} possible, not yet likely enough to report`;
  const text = !c ? data?.reason ?? error ?? '' : alert ? `Most likely from ${at(start)}.${near ? longer ? ` ${plural(longer, 'aircraft on the ground gets', 'aircraft on the ground get')} at least 0.5 km more taxi route: check the start-up times.` : ' No aircraft on the ground gets a clearly longer taxi route.' : ''}${board ? ` The flight board lists ${plural(planned.length, 'departure', 'departures')} in the 3 hours after that.` : ''}${landing ? ` ${landing.title}.` : ''}`
    : `The chance is ${percent(c.probability)} for a change from ${data!.direction} to ${c.to} in the next 24 hours. It becomes a decision at 70 %.`;
  // the ensemble stands beside the tested probability; amber only if the two point in different directions
  const e = c?.ensemble, odd = !!e && (alert ? e.to_change < e.runs / 2 : c!.probability < .4 && e.to_change >= e.runs / 2);
  return <div className="ops-decisions">
    <section className="ops-queue" aria-label="Decisions">
      <div className="ops-title"><h2>To decide <i>{broken.length + Number(open)}</i></h2></div>
      {open && <div className="ops-card is-open"><strong>Change to {c!.to}: {percent(c!.probability)}</strong><span>{span(c!)}</span>{longer > 0 && <span style={{ color: AMBER }}>{plural(longer, 'departure', 'departures')} to check now</span>}</div>}
      {broken.map(l => <button key={l.id} className="ops-card" onClick={l.open}><strong style={{ color: RED }}>{l.title}</strong><span>{l.note}</span><i>Show in All</i></button>)}
      {!open && !broken.length && <p className="ops-empty">{c ? 'Nothing open' : 'Not known, see right'}</p>}
      {handled && <><div className="ops-title"><h2>Done</h2><button onClick={() => save(null)}>Undo</button></div><div className="ops-card"><span>Change to {c!.to}</span><i>{mark!.how === 'checked' ? 'Checked' : 'Not relevant'}, comes back if the time moves by over 2 h</i></div></>}
      {unchecked.length > 0 && <><div className="ops-title"><h2>Not checked, data missing</h2></div>{unchecked.map(l => <div key={l.id} className="ops-card"><span style={{ color: AMBER }}>{l.title}</span><i>{l.note}</i></div>)}</>}
      {(fine.length > 0 || (c && !alert)) && <div className="ops-title"><h2>Checked, nothing to do</h2></div>}
      {c && !alert && <div className="ops-card"><span>{c.probability < .4 ? `Direction ${data!.direction} likely stays` : `Change to ${c.to} possible`}</span><i>Chance of a change: {percent(c.probability)} in 24 h</i></div>}
      {fine.map(l => <div key={l.id} className="ops-card"><span>{l.title}</span><i>{l.note}</i></div>)}
      {data && <div className="ops-card is-note"><i>Tested on 55 days not used for training: {data.tested.false} of {data.tested.alerts} alerts were false. {data.tested.inside} of {data.tested.changes} changes fell in the predicted span, which is {data.tested.spanHours} h long in the middle.</i></div>}
    </section>
    <section className="ops-case" aria-label="Direction change">
      <div className="ops-verdict"><div><h1>{title}</h1><p>{text}{e && <span style={{ color: odd ? AMBER : undefined }}> {e.to_change} of {e.runs} DWD ensemble runs point to a change.</span>}</p>{mismatch && <p style={{ color: AMBER }}>{mismatch}</p>}{data?.basis === 'adsb_movements' && <p style={{ color: AMBER }}>Direction not reported: taken from landings and take-offs seen in ADS-B.</p>}</div>
        {open && <div><button className="ops-quiet" onClick={() => save('not_relevant')}>Not relevant</button><button className="ops-main" onClick={() => save('checked')}>Checked</button></div>}</div>
      {c ? <Meteogram c={c} direction={data!.direction!} now={now}/> : <div/>}
      {alert && <div className="ops-affected">
        <div>{near ? <><div className="ops-title"><h2>Departures on the ground, route to the centre runway</h2><span>{rows.length}</span></div>
            <div className="ops-cols ops-dep"><span>Flight</span><span>Position</span><span>{data!.direction}C</span><span>{c!.to}C</span><span>Difference</span></div>
            <div className="ops-list">{rows.map(r => { const d = r.a !== null && r.b !== null ? r.b - r.a : null; return <button key={r.key} className="ops-row ops-dep" aria-pressed={r.on} onClick={r.pick}><b>{r.flight}</b><i>{r.place}</i><span>{r.a === null ? 'hardly used' : km(r.a)}</span><span>{r.b === null ? 'hardly used' : km(r.b)}</span><span style={{ color: d !== null && d >= LONGER ? AMBER : undefined }}>{d === null ? '–' : `${d > 0 ? '+' : d < 0 ? '−' : ''}${km(Math.abs(d))}`}</span></button>; })}
              {!rows.length && <p className="ops-empty">No departing aircraft with a route received right now</p>}</div></>
          : <><div className="ops-title"><h2>Planned departures from {at(start)}, 3 hours</h2><span>{board ? planned.length : ''}</span></div>
            <p className="ops-empty">Taxi routes appear 45 minutes before the change can start, for aircraft received on the ground.</p>
            <div className="ops-list">{planned.map(f => <div key={f.id} className="ops-row ops-plan"><span>{hm(boardTime(f))}</span><b>{f.number}</b><i>{f.airport}</i><i>{f.type ?? ''}</i></div>)}{!planned.length && <p className="ops-empty">{board ? 'No departures on the board' : 'Flight board not available'}</p>}</div></>}</div>
        {near ? map : <div/>}
      </div>}
    </section>
  </div>;
}

/** Wind, tailwind on the direction in use, chance of a change and operating direction on one time axis (UTC). */
function Meteogram({ c, direction, now }: { c: ChangeForecast; direction: '07' | '25'; now: number }) {
  const hours = c.hours, first = Date.parse(hours[0].from), total = hours.length * H, x = (t: number) => Math.max(0, Math.min(100, (t - first) / total * 100)), w = 100 / hours.length, mid = (i: number) => (i + .5) / hours.length * 1000;
  const top = Math.max(12, ...hours.flatMap(h => [h.measured?.tailwind_kt ?? 0, h.forecast?.low_kt ?? 0, h.forecast?.high_kt ?? 0, h.forecast?.tailwind_kt ?? 0, ...(h.forecast?.ensemble_kt ?? [])].map(Math.abs))), y = (v: number) => 48 - v * 48 / top, TOP = 92;
  const ahead = hours.flatMap((h, i) => h.forecast ? [{ i, ...h.forecast }] : []), path = (points: [number, number][]) => points.map(([a, b], i) => `${i ? 'L' : 'M'}${a.toFixed(1)} ${b.toFixed(1)}`).join('');
  const band = path([...ahead.map(h => [mid(h.i), y(h.high_kt)] as [number, number]), ...[...ahead].reverse().map(h => [mid(h.i), y(h.low_kt)] as [number, number])]);
  const members = ahead.filter(h => h.ensemble_kt), runs = Array.from({ length: c.ensemble?.runs ?? 0 }, (_, n) => path(members.map(h => [mid(h.i), y(h.ensemble_kt![n])]))).join('');
  const biggest = Math.max(...hours.map(h => h.change_probability ?? 0)), from = Math.max(now, Date.parse(c.from)), until = Date.parse(c.until);
  // operating direction: in use until now, then expected; the night closure stays empty
  const strip: { from: number; to: number; kind: string; text: string }[] = [];
  const add = (a: number, b: number, kind: string, text: string) => { let start: number | null = null; hours.forEach((h, i) => { const s = Math.max(a, Date.parse(h.from)), e = Math.min(b, Date.parse(h.from) + H); if (h.operating && s < e) start ??= s; const next = hours[i + 1]; if (start !== null && (!next?.operating || Date.parse(next.from) >= b)) { strip.push({ from: start, to: Math.min(e, b), kind, text }); start = null; } }); };
  add(first, now, 'used', direction);
  if (c.alert) { add(now, from, 'expected', `${direction} expected`); add(from, until, 'change', 'Change expected'); add(until, first + total, 'expected', `${c.to} expected`); } else add(now, first + total, 'expected', `${direction} expected`);
  return <div className="ops-meteo"><div className="ops-meteo-labels" aria-hidden="true"><i style={{ top: 6 }}>Time, UTC</i><b style={{ top: 30 }}>Wind</b><i style={{ top: 56 }}>From, °<br/>Speed, kt</i><b style={{ top: 94 }}>Tailwind on {direction}, kt</b><i style={{ top: 112 }}>Dots: measured<br/>Line: forecast<br/>Area: holds 7 of 10 hours<br/>{c.ensemble && <>Thin: {c.ensemble.runs} ensemble runs<br/></>}Dashed: usually changed</i><b style={{ top: 206 }}>Change per hour, %</b><b style={{ top: 237 }}>Operating direction</b></div>
    <div className="ops-meteo-plot" role="img" aria-label={`Wind, tailwind on ${direction}, chance of a change and operating direction by hour`}>
      {c.alert && <span className="ops-meteo-span" style={{ left: `${x(from)}%`, width: `${x(until) - x(from)}%` }}/>}
      {[10, 0, -10].map(v => <span key={v} className={`ops-meteo-grid${v ? '' : ' is-zero'}`} style={{ top: TOP + y(v) }}><i>{v > 0 ? `+${v}` : v < 0 ? `−${-v}` : 0}</i></span>)}
      {c.tipping_point_kt !== null && <span className="ops-meteo-tip" style={{ top: TOP + y(c.tipping_point_kt) }}/>}
      <svg viewBox="0 0 1000 96" preserveAspectRatio="none" style={{ top: TOP }}><path d={band} fill={MUTED} fillOpacity=".28"/><path d={runs} fill="none" stroke="#c3c9d1" strokeOpacity=".45" strokeWidth="1" vectorEffect="non-scaling-stroke"/><path d={path(ahead.map(h => [mid(h.i), y(h.tailwind_kt)]))} fill="none" stroke="#eef0f3" strokeWidth="2" vectorEffect="non-scaling-stroke"/></svg>
      <span className="ops-meteo-base"/>
      {biggest < .01 && <i className="ops-meteo-few" style={{ left: `calc(${x(now)}% + 8px)` }}>under 1 % in every hour</i>}
      {hours.map((h, i) => { const v = h.measured ?? h.forecast, p = h.change_probability ?? 0, t = Date.parse(h.from), hour = new Date(t).getUTCHours(); return <span key={h.from} className={`ops-meteo-hour${i % 2 ? ' is-odd' : ''}`} style={{ left: `${i * w}%`, width: `${w}%`, color: h.measured ? MUTED : undefined }}
        title={v ? `${at(t)} UTC, ${h.measured ? 'measured' : 'forecast'}: ${String(v.wind_from_deg_true || 360).padStart(3, '0')}° ${fx(v.wind_speed_kt)} kt, ${fx(Math.abs(v.tailwind_kt), 1)} kt ${v.tailwind_kt > 0 ? 'tailwind' : 'headwind'}` : undefined}>
        {hour % 3 === 0 && <em>{hour === 0 ? day(t) : hm(t)}</em>}
        {v && <><svg viewBox="-13 -13 26 26" style={{ transform: `rotate(${v.wind_from_deg_true}deg)` }}>{v.wind_speed_kt < 3 ? <circle r="4"/> : <path d={barb(v.wind_speed_kt)}/>}</svg><b>{v.wind_speed_kt < .5 ? '–' : String(v.wind_from_deg_true || 360).padStart(3, '0')}<br/>{fx(v.wind_speed_kt)}</b></>}
        {h.measured && <s style={{ top: TOP + y(h.measured.tailwind_kt) }}/>}
        {p >= .001 && <u style={{ height: Math.max(1, Math.min(24, p * 40)), background: c.alert ? AMBER : MUTED }}/>}{p >= .01 && <q style={{ bottom: 33 + Math.max(1, Math.min(24, p * 40)) }}>{Math.round(p * 100)}</q>}
      </span>; })}
      {strip.map(s => { const wide = x(s.to) - x(s.from); return <span key={`${s.from}${s.kind}`} className={`ops-meteo-od is-${s.kind}`} style={{ left: `${x(s.from)}%`, width: `${wide}%` }}>{wide > 13 ? s.text : s.kind === 'change' ? wide > 6 ? 'Change' : '' : wide > 4 ? s.text.slice(0, 2) : ''}</span>; })}
      <span className="ops-meteo-now" style={{ left: `${x(now)}%` }}/>
    </div></div>;
}
const at = (t: number) => `${day(t)} ${hm(t)}`;
