import { useLayoutEffect, useRef, useState, type CSSProperties, type ReactNode } from 'react';
import { barb, percent, stillHandled, type ChangeForecast, type DirectionChange, type Mark, type Outlook } from './data/directionChange';
import type { BoardFlight } from './data/ops';
import { boardTime } from './data/ops';
import { DAY_MS, FIRST_PAST, isoDay, lastPast, usePast, type Past } from './data/directionPast';
import { AMBER, GREEN, MUTED, RED, day, fx, hm } from './opsShared';

export type LimitCheck = { id: 'r18' | 'landing'; ok: boolean | null; title: string; note: string; open?: () => void };
export type Departure = { key: string; flight: string; place: string; a: number | null; b: number | null; on: boolean; pick: () => void };
type Props = { now: number; data: DirectionChange | null; error: string | null; mismatch: string | null; limits: LimitCheck[]; departures: Departure[]; board: BoardFlight[] | null; map: ReactNode };

const H = 3600_000, LONGER = 500, NEAR = 45 * 60_000, KEY = 'fra-ops-direction-decision';
const km = (m: number) => `${(m / 1000).toFixed(1)} km`;
const load = (): Mark | null => { try { return JSON.parse(window.localStorage.getItem(KEY) ?? 'null'); } catch { return null; } };

/** Height left for the chart, so that it fills the window when nothing stands below it. */
function useRoom() {
  const ref = useRef<HTMLDivElement>(null), [room, setRoom] = useState(0);
  useLayoutEffect(() => { const el = ref.current!, read = () => setRoom(el.clientHeight), seen = new ResizeObserver(read); read(); seen.observe(el); return () => seen.disconnect(); }, []);
  return [ref, room] as const;
}

export default function OpsDecisions({ now, data, error, mismatch, limits, departures, board, map }: Props) {
  const [mark, setMark] = useState<Mark | null>(load);
  const [plot, room] = useRoom();
  const [chart, setChart] = useState<'day' | 'days' | 'past' | null>(null), [wanted, setWanted] = useState<string | null>(null);
  const newest = lastPast(now), date = wanted ?? isoDay(now - 4 * DAY_MS), back = usePast(chart === 'past' ? date : null), turn = (days: number) => { const next = isoDay(Date.parse(date) + days * DAY_MS); if (next >= FIRST_PAST && next <= newest) setWanted(next); };
  const save = (how: Mark['how'] | null) => { const next = how && data?.change ? { how, to: data.change.to, since: data.since, middle: data.change.middle } : null; setMark(next); try { window.localStorage.setItem(KEY, JSON.stringify(next)); } catch { /* the mark then lasts until the page closes */ } };
  const at = (t: string | number) => `${day(t) === day(now) ? '' : `${day(t)} `}${hm(t)}`, span = (c: ChangeForecast) => `${at(Math.max(now, Date.parse(c.from)))} to ${day(c.until) === day(Math.max(now, Date.parse(c.from))) ? hm(c.until) : at(c.until)} UTC`;
  const c = data?.change ?? null, alert = !!c?.alert, handled = alert && stillHandled(mark, data!), open = alert && !handled;
  const near = alert && Date.parse(c!.from) - now < NEAR, rows = near ? departures : [], longer = rows.filter(r => r.a !== null && r.b !== null && r.b - r.a >= LONGER).length;
  const start = c ? Math.max(now, Date.parse(c.middle)) : 0, planned = alert && board ? board.filter(f => f.operation === 'departure' && boardTime(f) >= start && boardTime(f) < start + 3 * H && !/cancel|departed/i.test(f.status)) : [];
  // an exceeded landing limit is the reason for a reported change, not a second decision
  const landing = limits.find(l => l.id === 'landing' && l.ok === false), broken = limits.filter(l => l.ok === false && !(alert && l === landing)), fine = limits.filter(l => l.ok), unchecked = limits.filter(l => l.ok === null), plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;
  const title = !data ? error ? '24-hour change forecast not available' : 'Loading' : !c ? '24-hour change forecast not available' : alert ? `Change to ${c.to}: ${percent(c.probability)}, likely ${span(c)}` : c.probability < .4 ? 'No direction change expected' : `Change to ${c.to} possible, not yet likely enough to report`;
  const text = !c ? data?.reason ?? error ?? '' : alert ? `Most likely from ${at(start)}.${near ? longer ? ` ${plural(longer, 'aircraft on the ground gets', 'aircraft on the ground get')} at least 0.5 km more taxi route: check the start-up times.` : ' No aircraft on the ground gets a clearly longer taxi route.' : ''}${board ? ` The flight board lists ${plural(planned.length, 'departure', 'departures')} in the 3 hours after that.` : ''}${landing ? ` ${landing.title}.` : ''}`
    : `The chance is ${percent(c.probability)} for a change from ${data!.direction} to ${c.to} in the next 24 hours. It becomes a decision at 70 %.`;
  // the ensemble stands beside the tested probability; amber only if the two point in different directions
  const e = c?.ensemble, odd = !!e && (alert ? e.to_change < e.runs / 2 : c!.probability < .4 && e.to_change >= e.runs / 2);
  // the outlook: what it says beyond the tested 24 hours, and where it contradicts them
  const o = data?.outlook ?? null, used = data?.direction ?? null, away = (h: Outlook['hours'][number]) => h.chance_07 === null ? null : used === '07' ? 1 - h.chance_07 : h.chance_07, other = used === '07' ? '25' : '07';
  const flown = o?.hours.filter(h => h.operating) ?? [], lasting = (from: number, until: number) => flown.find((h, i) => { const t = Date.parse(h.from); return t >= from && t < until && away(h)! >= .7 && !!flown[i + 1] && away(flown[i + 1])! >= .7; });
  const next = o && used ? lasting(alert ? Infinity : now + 24 * H - H, Infinity) : undefined, early = o && c && c.probability < .4 ? lasting(now - H, now + 24 * H - H) : undefined, end = o ? Date.parse(o.hours[o.hours.length - 1].from) + H : 0;
  const outlookText = !o || !used || alert ? '' : next ? `Outlook: ${other} likely on ${at(next.from)} UTC.` : flown.some(h => away(h)! > .3) ? `Outlook to ${at(end)} UTC: direction open at times.` : `Outlook to ${at(end)} UTC: ${used} stays likely.`;
  const past = o?.previous, shift = past?.shift, toOther = (p: number) => used === '07' ? 1 - p : p, was = shift && toOther(shift.previous_chance_07), is = shift && toOther(shift.chance_07);
  const since = !past ? null : !shift ? `No unusual change since the run of ${at(past.run)}` : `Since the run of ${at(past.run)}: chance of ${other} on ${at(shift.from)} ${is! > was! ? 'up' : 'down'} from ${rough(was!)} to ${rough(is!)}`;
  const shown = chart === 'past' ? 'past' : o && (!c || (chart ?? (alert ? 'day' : 'days')) === 'days') ? 'days' : 'day';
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
    <section className={`ops-case${alert ? '' : ' is-calm'}`} aria-label="Direction change">
      <div className="ops-verdict"><div><h1>{title}</h1><p>{text}{e && <span style={{ color: odd ? AMBER : undefined }}> {e.to_change} of {e.runs} DWD ensemble runs point to a change.</span>}</p>{outlookText && <p>{outlookText}{early && <span style={{ color: AMBER }}> It sees {other} already on {at(early.from)}, unlike the 24-hour forecast.</span>}</p>}{mismatch && <p style={{ color: AMBER }}>{mismatch}</p>}{data?.basis === 'adsb_movements' && <p style={{ color: AMBER }}>Direction not reported: taken from landings and take-offs seen in ADS-B.</p>}</div>
        {open && <div><button className="ops-quiet" onClick={() => save('not_relevant')}>Not relevant</button><button className="ops-main" onClick={() => save('checked')}>Checked</button></div>}</div>
      <div className="ops-title ops-chart-title"><h2>{shown === 'past' ? <>Forecast of {day(date)}, 09:00 UTC<small style={{ color: AMBER }}>Past, not live</small></> : shown === 'days' ? 'Next 4 days' : 'Next 24 hours'}{shown === 'day' && (c?.earlier?.off_kt != null ? <small>Past hours: forecast of {hm(c.earlier.forecast_at)} was off by {fx(c.earlier.off_kt, 1)} kt on average</small> : c && <small>Past hours: earlier forecast not available</small>)}{shown === 'days' && since && <small style={{ color: shift && is! > was! ? AMBER : undefined }}>{since}</small>}</h2>{data && <div className="ops-period">{shown === 'past' && <div className="ops-day"><button aria-label="Day before" disabled={date <= FIRST_PAST} onClick={() => turn(-1)}>‹</button><input type="date" aria-label="Day of the forecast" min={FIRST_PAST} max={newest} value={date} onChange={e => { const v = e.target.value; if (v >= FIRST_PAST && v <= newest) setWanted(v); }}/><button aria-label="Day after" disabled={date >= newest} onClick={() => turn(1)}>›</button></div>}
        <nav className="ops-views" aria-label="Period">{c && <button aria-pressed={shown === 'day'} onClick={() => setChart('day')}>24 hours</button>}{o && <button aria-pressed={shown === 'days'} onClick={() => setChart('days')}>4 days</button>}<button aria-pressed={shown === 'past'} onClick={() => setChart('past')}>Look back</button></nav></div>}</div>
      <div ref={plot} className="ops-room">{shown === 'past' ? back.past ? <><PastScore past={back.past}/><OutlookChart o={back.past.outlook} direction={back.past.direction} now={now} room={alert ? null : room - 34} past/></> : <p className="ops-empty ops-past-wait">{back.error ? <>{back.error} <button onClick={back.retry}>Try again</button></> : `Loading the forecast of ${day(date)}`}</p> : shown === 'days' ? <OutlookChart o={o!} direction={used!} now={now} room={alert ? null : room}/> : c && <Meteogram c={c} direction={data!.direction!} now={now} room={alert ? null : room}/>}</div>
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

/** How far the forecast was off, in one line. */
function PastScore({ past: { score: s } }: { past: Past }) {
  if (!s.wind_hours) return <p className="ops-past-score">No measurements for this forecast yet</p>;
  return <p className="ops-past-score">Wind off by <b>{fx(s.wind_off_kt!, 1)} kt</b> on average, <b>{s.inside_80} of {s.wind_hours}</b> hours inside the band.{s.direction_hours > 0 && <> Direction right in <b>{s.direction_right} of {s.direction_hours}</b> hours.</>}</p>;
}

/** 4 days in words: which direction is likely per operating day, and below it whether the wind speaks for the one or the other. */
/** 55 test days cannot tell 1 % from 4 %, so the outlook names nothing finer than 5 %. */
const SURE = .05, rough = (p: number) => p < SURE ? 'under 5 %' : p > 1 - SURE ? 'over 95 %' : `${Math.round(p * 100)} %`;
function OutlookChart({ o, direction, now, room, past = false }: { o: Outlook; direction: '07' | '25'; now: number; room: number | null; past?: boolean }) {
  const hours = o.hours, n = hours.length, w = 100 / n, sign = direction === '25' ? 1 : -1, other = direction === '25' ? '07' : '25', first = Date.parse(hours[0].from);
  const chance = (h: Outlook['hours'][number]) => h.chance_07 === null ? null : direction === '25' ? h.chance_07 : 1 - h.chance_07, tail = (h: Outlook['hours'][number]) => sign * h.tailwind_25_kt, side = (v: number) => `${fx(Math.abs(v), 0)} kt ${v > 0 ? 'tailwind' : 'headwind'}`;
  // hours of one operating day with the same answer become one block
  const blocks: { kind: 'stays' | 'open' | 'other' | 'night'; from: number; to: number; low: number; high: number }[] = [];
  const kinds = hours.map(h => { const p = chance(h); return p === null ? 'night' as const : p >= .7 ? 'other' as const : p > .3 ? 'open' as const : 'stays' as const; });
  // up to 5 calmer hours between open ones belong to an open day, otherwise it falls into pieces too small to read
  for (let i = 1, start = 0; i <= n; i++) if (i === n || kinds[i] !== kinds[start]) { if (kinds[start] === 'stays' && i - start <= 5 && [kinds[start - 1], kinds[i]].every(k => k === 'open' || k === 'other')) kinds.fill('open', start, i); start = i; }
  hours.forEach((h, i) => { const q = chance(h) ?? 0, last = blocks[blocks.length - 1];
    if (last?.kind === kinds[i]) { last.to = i + 1; last.low = Math.min(last.low, q); last.high = Math.max(last.high, q); } else blocks.push({ kind: kinds[i], from: i, to: i + 1, low: q, high: q }); });
  // how far the wind can be off, for each day of operation: half the band's width
  const spans: { from: number; to: number; off: number[] }[] = [];
  hours.forEach((h, i) => { if (!h.operating) return; const off = (h.range_80_kt[1] - h.range_80_kt[0]) / 2, last = spans[spans.length - 1]; if (last?.to === i) { last.to = i + 1; last.off.push(off); } else spans.push({ from: i, to: i + 1, off: [off] }); });
  const range = (off: number[]) => { const a = Math.round(Math.min(...off)), b = Math.round(Math.max(...off)); return `± ${a === b ? a : `${a} to ${b}`} kt`; };
  // the chance hour by hour, one curve for each day of operation
  const spare = Math.max(0, (room ?? 0) - 486), ODDS = 114, HIGH = 56 + Math.min(64, Math.round(spare / 3)), up1 = (p: number) => HIGH * (1 - p), curves = spans.map(s => { const at = hours.slice(s.from, s.to).map((h, k) => `${((s.from + k + .5) / n * 1000).toFixed(1)} ${up1(chance(h)!).toFixed(1)}`), a = s.from / n * 1000, b = s.to / n * 1000, y0 = at[0].split(' ')[1], y1 = at[at.length - 1].split(' ')[1]; return { key: s.from, line: `M${a} ${y0}L${at.join('L')}L${b} ${y1}`, area: `M${a} ${HIGH}L${a} ${y0}L${at.join('L')}L${b} ${y1}L${b} ${HIGH}Z` }; });
  const old = (h: Outlook['hours'][number]) => h.previous_chance_07 == null ? null : direction === '25' ? h.previous_chance_07 : 1 - h.previous_chance_07;
  const oldLine = o.previous ? spans.map(s => hours.slice(s.from, s.to).flatMap((h, k) => old(h) === null ? [] : [`${((s.from + k + .5) / n * 1000).toFixed(1)} ${up1(old(h)!).toFixed(1)}`]).join('L')).filter(Boolean).map(l => `M${l}`).join('') : '';
  const TOP = 138 + HIGH, FAN = room === null ? 140 : 250 + spare - (HIGH - 56), END = TOP + FAN, values = hours.flatMap(h => [...h.range_80_kt, ...(h.measured_25_kt == null ? [] : [h.measured_25_kt])].map(v => sign * v));
  // zero stays far enough from both edges for its two labels
  let up = Math.max(5, ...values) + 1, down = Math.max(5, ...values.map(v => -v)) + 1;
  up = Math.max(up, down * 42 / (FAN - 42)); down = Math.max(down, up * 58 / (FAN - 58));
  const y = (v: number) => (up - v) / (up + down) * FAN, zero = y(0), step = up + down > 22 ? 10 : 5, ticks = [-2, -1, 1, 2].map(k => k * step).filter(v => v < up && v > -down);
  const line = (value: (h: Outlook['hours'][number]) => number, list = hours) => list.map(h => `${((hours.indexOf(h) + .5) / n * 1000).toFixed(1)} ${y(sign * value(h)).toFixed(1)}`).join('L');
  const wind = line(h => h.tailwind_25_kt), area = `M${500 / n} ${zero}L${wind}L${1000 - 500 / n} ${zero}Z`;
  // looking back: the measured wind, broken where a value is missing, and the direction that was really in use
  const measured = hours.map((h, i) => h.measured_25_kt == null ? '' : `${i && hours[i - 1].measured_25_kt != null ? 'L' : 'M'}${((i + .5) / n * 1000).toFixed(1)} ${y(sign * h.measured_25_kt).toFixed(1)}`).join('');
  const flown: { from: number; to: number; used: string }[] = [];
  hours.forEach((h, i) => { if (!h.used) return; const last = flown[flown.length - 1]; if (last?.to === i && last.used === h.used) last.to = i + 1; else flown.push({ from: i, to: i + 1, used: h.used }); });
  const peak = hours.reduce((best, h, i) => h.operating && (best < 0 || tail(h) > tail(hours[best])) ? i : best, -1), top = peak < 0 ? null : hours[peak], left = (peak + .5) * w;
  const nowAt = Math.max(0, (now - first) / (n * H) * 100), clear = past ? {} : { paddingLeft: `calc(${nowAt}% + 10px)` }; // the first words start right of the now line
  const right = (d: { right: number }) => `${Math.round(d.right * 100)} %`, days = o.tested, when = (t: string) => `${day(t)} ${hm(t)}`;
  return <div className="ops-meteo ops-outlook" style={{ height: END + 34 }}><div className="ops-meteo-labels" aria-hidden="true"><i style={{ top: 6 }}>Time, UTC</i><b style={{ top: 40 }}>{past ? 'Direction forecast' : 'Direction in use'}</b>
      <b style={{ top: 82, color: past ? GREEN : undefined }}>{past ? 'Actually in use' : 'Wind uncertain by'}</b><b style={{ top: ODDS }}>Chance of {other}</b><i style={{ top: ODDS + 20 }}>hour by hour{oldLine && <><br/>Dashed: run before</>}</i><b style={{ top: TOP }}>Wind</b><i style={{ top: TOP + zero - 21 }}>Tailwind: favours {other}</i><i style={{ top: TOP + zero + 5 }}>Headwind: favours {direction}</i><i style={{ top: TOP + zero + 26 }}>{past && <><span style={{ color: GREEN }}>Green: measured</span><br/></>}{past ? 'White' : 'Line'}: forecast<br/>Band: 8 of 10 hours</i>
      <i style={{ top: END + 8 }}>ECMWF run {when(o.run)}{o.ensemble_run ? ', 51 ensemble runs' : ', ensemble not available'}{o.measured_until && `, measured until ${hm(o.measured_until)}`}. Direction right in the test: {right(days[0])} on day 1, {right(days[days.length - 1])} on day {days.length}</i></div>
    <div className="ops-meteo-plot" role="img" aria-label={`Next 4 days: ${blocks.filter(b => b.kind !== 'night').map(b => `${when(hours[b.from].from)} ${b.kind === 'open' ? 'open' : `${b.kind === 'other' ? other : direction} likely`}`).join(', ')}`}>
      <svg viewBox={`0 0 1000 ${FAN}`} preserveAspectRatio="none" style={{ top: TOP, height: FAN }}>
        <clipPath id="ops-outlook-up"><rect width="1000" height={zero}/></clipPath><clipPath id="ops-outlook-down"><rect y={zero} width="1000" height={FAN - zero}/></clipPath>
        <path d={`M${line(h => h.range_80_kt[1])}L${line(h => h.range_80_kt[0], [...hours].reverse())}Z`} fill={MUTED} fillOpacity=".3"/>
        <path d={area} fill={AMBER} fillOpacity=".55" clipPath="url(#ops-outlook-up)"/><path d={area} fill={MUTED} fillOpacity=".16" clipPath="url(#ops-outlook-down)"/>
        <path d={`M${wind}`} fill="none" stroke="#eef0f3" strokeWidth="2" vectorEffect="non-scaling-stroke"/>{measured && <path d={measured} fill="none" stroke={GREEN} strokeWidth="2.5" strokeLinejoin="round" vectorEffect="non-scaling-stroke"/>}</svg>
      <span className="ops-meteo-grid is-zero" style={{ top: TOP + zero }}><i>0</i></span>{ticks.map(v => <span key={v} className="ops-meteo-grid" style={{ top: TOP + y(v) }}><i>{Math.abs(v)} kt</i></span>)}
      {blocks.map(b => <span key={b.from} className={`ops-outlook-block is-${b.kind}`} style={{ left: `${b.from * w}%`, width: `${(b.to - b.from) * w}%`, ...(!b.from && b.kind !== 'night' && b.to > 3 ? clear : {}) }}>
        {b.kind === 'night' ? <i>night</i> : <><b>{b.kind === 'open' ? 'Open' : <>{b.kind === 'other' ? other : direction}<span> likely</span></>}</b>
          <i>{b.kind === 'open' ? `${other}: ${Math.round(b.low * 100)} to ${Math.round(b.high * 100)} %` : b.kind === 'other' ? `${b.high > 1 - SURE ? '' : 'up to '}${rough(b.high)}` : `${other}: ${b.high < SURE ? '' : 'at most '}${rough(b.high)}`}</i></>}</span>)}
      {[0, .5, 1].map(p => <span key={p} className="ops-meteo-grid" style={{ top: ODDS + up1(p) }}><i>{p * 100} %</i></span>)}
      <svg viewBox={`0 0 1000 ${HIGH}`} preserveAspectRatio="none" style={{ top: ODDS, height: HIGH }}>
        <clipPath id="ops-outlook-open"><rect width="1000" height={up1(.3)}/></clipPath>
        {curves.map(c => <g key={c.key}><path d={c.area} fill={MUTED} fillOpacity=".3"/><path d={c.area} fill={AMBER} fillOpacity=".55" clipPath="url(#ops-outlook-open)"/><path d={c.line} fill="none" stroke="#eef0f3" strokeWidth="2" vectorEffect="non-scaling-stroke"/></g>)}{oldLine && <path d={oldLine} fill="none" stroke={MUTED} strokeWidth="1.5" strokeDasharray="4 3" vectorEffect="non-scaling-stroke"/>}</svg>
      {past && flown.map(f => <span key={f.from} className="ops-outlook-flown" style={{ left: `${f.from * w}%`, width: `${(f.to - f.from) * w}%` }}>{f.to - f.from > 2 && f.used}</span>)}{!past && spans.map(s => <span key={s.from} className="ops-outlook-off" style={{ left: `${s.from * w}%`, width: `${(s.to - s.from) * w}%`, ...(!s.from ? clear : {}) }}><i>{range(s.off)}</i></span>)}
      {hours.map((h, i) => { const hour = new Date(h.from).getUTCHours(), p = chance(h); return <span key={h.from} className={`ops-outlook-hour${hour === 0 && i ? ' is-day' : ''}`} style={{ left: `${i * w}%`, width: `${w}%`, height: END }}
        title={`${when(h.from)} UTC: ${p === null ? 'night closure' : `${other} ${rough(p)}, ${direction} ${rough(1 - p)}`}, ${side(tail(h))} on ${direction}, ± ${Math.round((h.range_80_kt[1] - h.range_80_kt[0]) / 2)} kt${h.measured_25_kt == null ? '' : `. Measured: ${side(sign * h.measured_25_kt)}`}${h.used ? `, ${h.used} in use` : ''}`}>
        {(!i ? hour < 16 : hour === 0 || (hour % 6 === 0 && i > 7 && i < n - 3)) && <em className={i && hour % 12 ? 'is-minor' : undefined}>{!i || hour === 0 ? day(h.from) : hm(h.from)}</em>}</span>; })}
      {top && <><span className="ops-outlook-dot" style={{ left: `${left}%`, top: TOP + y(tail(top)) }}/><span className={`ops-outlook-peak${left > 72 ? ' is-left' : left < 22 ? ' is-right' : ''}`} style={{ left: `${left}%`, top: TOP + Math.max(-16, y(Math.max(...top.range_80_kt.map(v => sign * v))) - 21) }}>{Math.abs(tail(top)) < .5 ? `Closest to a change: ${hm(top.from)}, wind even` : tail(top) > 0 ? `Strongest tailwind: ${hm(top.from)}, ${fx(tail(top), 0)} kt` : `Closest to a change: ${hm(top.from)}, ${side(tail(top))}`}</span></>}
      {nowAt < 100 && <span className="ops-meteo-now" style={{ left: `${nowAt}%`, top: past ? 78 : 30, height: END - (past ? 78 : 30) }}/>}
    </div></div>;
}

/** Wind, tailwind on the direction in use, chance of a change and operating direction on one time axis (UTC). */
function Meteogram({ c, direction, now, room }: { c: ChangeForecast; direction: '07' | '25'; now: number; room: number | null }) {
  const hours = c.hours, first = Date.parse(hours[0].from), total = hours.length * H, x = (t: number) => Math.max(0, Math.min(100, (t - first) / total * 100)), w = 100 / hours.length, mid = (i: number) => (i + .5) / hours.length * 1000;
  const top = Math.max(6, ...hours.flatMap(h => [h.measured?.tailwind_kt ?? 0, h.earlier?.low_kt ?? 0, h.earlier?.high_kt ?? 0, h.forecast?.low_kt ?? 0, h.forecast?.high_kt ?? 0, c.tipping_point_kt ?? 0].map(Math.abs))), step = top >= 10 ? 10 : 5, GROW = Math.max(0, (room ?? 0) - 276), HALF = 48 + GROW / 2, y = (v: number) => HALF - v * HALF / top, TOP = 92;
  const ahead = hours.flatMap((h, i) => h.forecast ? [{ i, ...h.forecast }] : []), before = hours.flatMap((h, i) => h.earlier ? [{ i, ...h.earlier }] : []), path = (points: [number, number][]) => points.map(([a, b], i) => `${i ? 'L' : 'M'}${a.toFixed(1)} ${b.toFixed(1)}`).join('');
  const band = (list: typeof before) => path([...list.map(h => [mid(h.i), y(h.high_kt)] as [number, number]), ...[...list].reverse().map(h => [mid(h.i), y(h.low_kt)] as [number, number])]);
  const pastLow = before.reduce((sum, h) => sum + h.tailwind_kt, 0) > 0; // the word stands where the lines are not
  const biggest = Math.max(...hours.map(h => h.change_probability ?? 0)), from = Math.max(now, Date.parse(c.from)), until = Date.parse(c.until);
  // operating direction: in use until now, then expected; the night closure stays empty
  const strip: { from: number; to: number; kind: string; text: string }[] = [];
  const add = (a: number, b: number, kind: string, text: string) => { let start: number | null = null; hours.forEach((h, i) => { const s = Math.max(a, Date.parse(h.from)), e = Math.min(b, Date.parse(h.from) + H); if (h.operating && s < e) start ??= s; const next = hours[i + 1]; if (start !== null && (!next?.operating || Date.parse(next.from) >= b)) { strip.push({ from: start, to: Math.min(e, b), kind, text }); start = null; } }); };
  add(first, now, 'used', direction);
  if (c.alert) { add(now, from, 'expected', `${direction} expected`); add(from, until, 'change', 'Change expected'); add(until, first + total, 'expected', `${c.to} expected`); } else add(now, first + total, 'expected', `${direction} expected`);
  return <div className="ops-meteo" style={{ '--grow': `${GROW}px` } as CSSProperties}><div className="ops-meteo-labels" aria-hidden="true"><i style={{ top: 6 }}>Time, UTC</i><b style={{ top: 30 }}>Wind</b><i style={{ top: 56 }}>From, °<br/>Speed, kt</i><b style={{ top: 94 }}>Tailwind on {direction}, kt</b><i style={{ top: 112 }}><span style={{ color: GREEN }}>Green: measured</span><br/>White: forecast<br/>Area: holds 7 of 10 hours<br/>Dashed: usually changed</i><b style={{ top: 206 + GROW }}>Change per hour, %</b><b style={{ top: 237 + GROW }}>Operating direction</b></div>
    <div className="ops-meteo-plot" role="img" aria-label={`Wind, tailwind on ${direction}, chance of a change and operating direction by hour`}>
      <span className="ops-meteo-past" style={{ width: `${x(now)}%` }}><i style={pastLow ? { bottom: 4 } : { top: 4 }}>Past</i></span>
      {c.alert && <span className="ops-meteo-span" style={{ left: `${x(from)}%`, width: `${x(until) - x(from)}%` }}/>}
      {[step, 0, -step].map(v => <span key={v} className={`ops-meteo-grid${v ? '' : ' is-zero'}`} style={{ top: TOP + y(v) }}><i>{v > 0 ? `+${v}` : v < 0 ? `−${-v}` : 0}</i></span>)}
      {c.tipping_point_kt !== null && <span className="ops-meteo-tip" style={{ top: TOP + y(c.tipping_point_kt) }}/>}
      <svg viewBox={`0 0 1000 ${HALF * 2}`} preserveAspectRatio="none" style={{ top: TOP, height: HALF * 2 }}><path d={band(before)} fill={MUTED} fillOpacity=".2"/><path d={path(before.map(h => [mid(h.i), y(h.tailwind_kt)]))} fill="none" stroke="#eef0f3" strokeOpacity=".6" strokeWidth="2" vectorEffect="non-scaling-stroke"/><path d={band(ahead)} fill={MUTED} fillOpacity=".28"/><path d={path(ahead.map(h => [mid(h.i), y(h.tailwind_kt)]))} fill="none" stroke="#eef0f3" strokeWidth="2" vectorEffect="non-scaling-stroke"/><path d={path(hours.flatMap((h, i) => h.measured ? [[mid(i), y(h.measured.tailwind_kt)] as [number, number]] : []))} fill="none" stroke={GREEN} strokeWidth="2.5" vectorEffect="non-scaling-stroke"/></svg>
      <span className="ops-meteo-base"/>
      {biggest < .01 && <i className="ops-meteo-few" style={{ left: `calc(${x(now)}% + 8px)` }}>under 1 % in every hour</i>}
      {hours.map((h, i) => { const v = h.measured ?? h.forecast, p = h.change_probability ?? 0, t = Date.parse(h.from), hour = new Date(t).getUTCHours(); return <span key={h.from} className={`ops-meteo-hour${i % 2 ? ' is-odd' : ''}`} style={{ left: `${i * w}%`, width: `${w}%`, color: h.measured ? MUTED : undefined }}
        title={v ? `${at(t)} UTC, ${h.measured ? 'measured' : 'forecast'}: ${String(v.wind_from_deg_true || 360).padStart(3, '0')}° ${fx(v.wind_speed_kt)} kt, ${fx(Math.abs(v.tailwind_kt), 1)} kt ${v.tailwind_kt > 0 ? 'tailwind' : 'headwind'}${h.earlier && c.earlier ? `. Forecast of ${hm(c.earlier.forecast_at)}: ${fx(Math.abs(h.earlier.tailwind_kt), 1)} kt ${h.earlier.tailwind_kt > 0 ? 'tailwind' : 'headwind'}` : ''}` : undefined}>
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
