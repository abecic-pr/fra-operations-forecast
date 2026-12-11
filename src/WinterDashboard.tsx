import { useMemo, useState } from 'react';
import { levelLabel, typeLabel, useWinter, type WinterData, type WinterHour } from './SnowLayer';

/** Winter-service dashboard (design agreed in the canvas), fed by /api/winter. Rule baseline: no probabilities. */
const RANK: Record<string, number> = { none: 0, leicht: 1, mittel: 2, schwer: 3 };
const COLOR: Record<string, string> = { leicht: '#9cc8ff', mittel: '#5a9bf0', schwer: '#f08a4b' };
const ROWS = ['leicht', 'mittel', 'schwer'] as const;
const REASON: Record<string, string> = {
  freezing_precipitation: 'freezing precipitation', heavy_snowfall: 'heavy snowfall', moderate_snowfall: 'moderate snowfall',
  wet_snow_or_sleet: 'wet snow or sleet', light_snowfall_or_sleet: 'light snow or sleet', precipitation_near_freezing: 'precipitation near 0 °C',
  frost_or_ice_risk: 'frost or ice risk', lying_snow: 'lying snow', radar_nowcast_precipitation: 'radar nowcast precipitation', forecast_unavailable: 'snow forecast unavailable',
};
const reason = (code: string) => REASON[code] ?? code.replace(/_/g, ' ');
const local = (time: string, opts: Intl.DateTimeFormatOptions) => new Intl.DateTimeFormat('en-GB', { timeZone: 'Europe/Berlin', ...opts }).format(new Date(time));
const dayTime = (time: string) => local(time, { weekday: 'short', hour: '2-digit', minute: '2-digit' });
const one = (v: number | null, unit: string) => v === null ? '—' : `${v.toFixed(1)} ${unit}`;

type Event = { start: number; end: number; peak: number; level: string; deadline: number; hours: WinterHour[] };

function events(hours: WinterHour[]): Event[] {
  const out: Event[] = [];
  hours.forEach((h, i) => {
    if (!RANK[h.level]) return;
    const last = out.at(-1);
    if (last && last.end === i - 1) last.end = i; else out.push({ start: i, end: i, peak: i, level: h.level, deadline: 0, hours: [] });
  });
  for (const e of out) {
    e.hours = hours.slice(e.start, e.end + 1);
    e.peak = e.start + e.hours.reduce((best, h, i) => RANK[h.level] > RANK[e.hours[best].level] ? i : best, 0);
    e.level = hours[e.peak].level;
    // Like the backend order: the first hour at moderate or above, minus 8 h lead time.
    const first = e.hours.findIndex(h => RANK[h.level] >= 2);
    e.deadline = Date.parse(hours[e.start + Math.max(0, first)].valid_time) - 8 * 3600_000;
  }
  return out;
}

function Hero({ data, now }: { data: WinterData; now: number }) {
  const o = data.order;
  const left = o.order_by ? (Date.parse(o.order_by) - now) / 3600_000 : null;
  const title = o.status === 'order_by' ? `${levelLabel(o.level ?? '')}: order by ${dayTime(o.order_by!)}`
    : o.status === 'too_late' ? `${levelLabel(o.level ?? '')}: order deadline passed, clarify now`
    : o.status === 'no_order_needed' ? 'No winter-service order needed' : 'Order decision unavailable';
  const text = o.event_start ? `First hour at ${levelLabel(o.level ?? '').toLowerCase()} or above: ${dayTime(o.event_start)}. The service needs ${data.order_lead_hours ?? 8} h lead time.`
    : o.status === 'no_order_needed' ? `No hour in the next 48 h reaches ${levelLabel(data.order_level ?? 'mittel').toLowerCase()}.` : 'The snow forecast is missing, so no level can be derived. The radar still runs.';
  const countdown = left === null ? '—' : left > 0 ? `${Math.floor(left)} h ${Math.round((left % 1) * 60)} min` : 'passed';
  return <section className="winter-hero" aria-label="Next winter-service order">
    <div><span>Next order · {data.order_lead_hours ?? 8} h lead time</span><strong>{title}</strong><p>{text}</p></div>
    <div className="winter-hero-boxes">
      <div><span>Deadline</span><strong style={{ color: left !== null && left > 2 ? '#e7f36d' : '#ffb38a' }}>{countdown}</strong></div>
      <div><span>Probability</span><strong>—</strong><small>rule baseline, not calibrated</small></div>
    </div>
  </section>;
}

export default function WinterDashboard({ version, now }: { version: string; now: number }) {
  const { data, error } = useWinter(true, version);
  const [picked, setPicked] = useState<number | null>(null);
  const list = useMemo(() => data ? events(data.hours) : [], [data]);
  if (!data) return <p className="winter-loading">{error ?? 'Loading winter forecast…'}</p>;
  const hours = data.hours, n = hours.length || 48;
  const hero = list.find(e => RANK[e.level] >= 2) ?? list[0];
  const hour = picked ?? hero?.peak ?? 0, h = hours[hour];
  const leadIndex = Math.min(n, Math.max(0, (now + 8 * 3600_000 - Date.parse(hours[0].valid_time)) / 3600_000));
  const ticks = [0, 6, 12, 18, 24, 30, 36, 42, 48].filter(t => t <= n);
  const unknown = hours.filter(x => x.level === 'unknown').length;
  const radarOk = data.radar.status === 'ok', forecastOk = unknown < hours.length;
  const sources = [
    { name: 'DWD radar RV + RY', detail: '5-min precipitation, nowcast to +2 h, past hour measured', color: '#7c5cff', status: radarOk ? 'live' : 'unavailable' },
    { name: 'DWD station 01420', detail: 'Airport measurement, 10 min (forecast app)', color: '#1f9d8a', status: 'live' },
    { name: 'METAR / TAF EDDF', detail: 'Reports; SN/FZRA as a hint', color: '#47b8d8', status: 'live' },
    { name: 'ICON-D2 → ICON-EU', detail: 'Open-Meteo icon_seamless: snowfall, wet-bulb, freezing level', color: '#0b1f4d', status: forecastOk ? 'live' : 'unavailable' },
    { name: 'ICON-EPS ensemble', detail: 'Member spread → probabilities', color: '#b9d3f5', status: 'planned' },
    { name: 'Fraport winter-service records', detail: 'Light/moderate/heavy as training labels', color: '#c3c8d2', status: 'missing' },
  ];
  const weights = [
    { label: '0–1 h', w: [40, 30, 15, 10, 5] }, { label: '1–3 h', w: [45, 10, 5, 35, 5] }, { label: '3–6 h', w: [15, 5, 5, 65, 10] },
    { label: '6–12 h', w: [0, 0, 5, 75, 20] }, { label: '12–24 h', w: [0, 0, 0, 75, 25] }, { label: '24–48 h', w: [0, 0, 0, 70, 30] },
  ];
  const bucket = hour < 1 ? 0 : hour < 3 ? 1 : hour < 6 ? 2 : hour < 12 ? 3 : hour < 24 ? 4 : 5;
  const pct = (i: number) => `${(i / n) * 100}%`;
  return <div className="winter-dashboard">
    <div className="dashboard-context"><h2>Winter-service forecast · 48 hours</h2><span>{data.ruleset} · generated {dayTime(data.generated_at)} · Frankfurt time</span></div>
    <Hero data={data} now={now}/>

    <section className="winter-events" aria-label="Events in the next 48 hours">
      <h2>{list.length === 1 ? '1 event' : `${list.length} events`} in the next 48 h</h2>
      <div className="winter-event-grid">
        {list.map((e, i) => { const left = (e.deadline - now) / 3600_000, p = hours[e.peak]; return <button key={e.start} aria-pressed={hour >= e.start && hour <= e.end} onClick={() => setPicked(e.peak)}>
          <span className="winter-event-name"><i style={{ background: COLOR[e.level] }}/>Event {i + 1} · {dayTime(hours[e.start].valid_time)} – {local(new Date(Date.parse(hours[e.end].valid_time) + 3600_000).toISOString(), { hour: '2-digit', minute: '2-digit' })}</span>
          <strong>{levelLabel(e.level)}</strong>
          <span>{RANK[e.level] >= 2 ? `Order by ${dayTime(new Date(e.deadline).toISOString())} · ` : ''}<b className={left > 2 ? 'is-ok' : 'is-late'}>{RANK[e.level] < 2 ? 'below order level' : left > 0 ? `${Math.floor(left)} h left` : 'deadline passed'}</b></span>
          <small>Peak {dayTime(p.valid_time)} · {typeLabel(p.precip_type)} · {one(p.temperature_c, '°C')} · {p.reason_codes.map(reason).join(', ')}</small>
        </button>; })}
        {!list.length && <p className="winter-empty">{unknown === hours.length ? 'No level can be derived: the snow forecast is unavailable.' : 'No hour reaches light winter service.'}</p>}
      </div>
    </section>

    <section className="winter-timeline" aria-label="Timeline">
      <div className="winter-timeline-heading"><h2>Timeline · level per hour</h2><span>Rule baseline: a level is reached or not. Hatched = unknown. Click an hour for details.</span></div>
      <div className="winter-timeline-body">
        <div className="winter-rows" aria-hidden="true">{ROWS.map(r => <span key={r}>{levelLabel(r)}</span>)}</div>
        <div className="winter-grid-wrap">
          <div className="winter-event-bands">{list.map((e, i) => <span key={e.start} style={{ left: pct(e.start), width: pct(e.end + 1 - e.start) }}>Event {i + 1} · {levelLabel(e.level)}</span>)}</div>
          <div className="winter-grid">{hours.map((x, i) => <button key={x.valid_time} className={i === hour ? 'is-picked' : ''} aria-label={`${dayTime(x.valid_time)}: ${levelLabel(x.level)}`} title={`${dayTime(x.valid_time)}: ${levelLabel(x.level)}`} onClick={() => setPicked(i)}>
            {ROWS.map(r => <span key={r} className={x.level === 'unknown' ? 'is-unknown' : ''} style={x.level === 'unknown' ? undefined : { background: RANK[x.level] >= RANK[r] ? COLOR[r] : `${COLOR[r]}1f` }}/>)}
          </button>)}</div>
          <div className="winter-lead" style={{ width: pct(leadIndex) }} aria-hidden="true"/><span className="winter-lead-label" style={{ left: pct(leadIndex) }} aria-hidden="true">Order limit +8 h</span>
          <div className="winter-ticks" aria-hidden="true">{ticks.map(t => <span key={t} style={{ left: pct(t), transform: t === 0 ? 'none' : t === n ? 'translateX(-100%)' : 'translateX(-50%)' }}>{t === 0 ? 'Now' : hours[Math.min(t, n - 1)] ? dayTime(t === n ? new Date(Date.parse(hours[n - 1].valid_time) + 3600_000).toISOString() : hours[t].valid_time) : ''}</span>)}</div>
        </div>
      </div>
      {h && <div className="winter-hour"><strong>{dayTime(h.valid_time)} · {levelLabel(h.level)}</strong>
        <span>{typeLabel(h.precip_type)}</span><span>{one(h.temperature_c, '°C')}</span><span>wet-bulb {one(h.wet_bulb_c, '°C')}</span><span>{one(h.precipitation_mm, 'mm/h')}</span><span>snow {one(h.snowfall_cm, 'cm/h')}</span>{h.radar_nowcast_mm_h !== null && <span>radar {h.radar_nowcast_mm_h.toFixed(2)} mm/h</span>}
        <em>{h.reason_codes.length ? h.reason_codes.map(reason).join(' · ') : 'no rule triggered'}</em></div>}
    </section>

    <section className="winter-sources" aria-label="Data sources and weighting">
      <div className="winter-timeline-heading"><h2>Data sources and weighting</h2><span>Proposal · weights not learned and not used by the rule baseline</span></div>
      <ol className="winter-pipeline">{['Sources', 'Features: wet-bulb, precipitation rate, distance of snow cells', 'ML model per level', 'Calibration', 'Order yes/no'].map((s, i, a) => <li key={s} className={i === 2 ? 'is-model' : i === a.length - 1 ? 'is-decision' : ''}>{s}</li>)}</ol>
      <div className="winter-sources-grid">
        <ul>{sources.map(s => <li key={s.name}><i style={{ background: s.color }}/><span><strong>{s.name}</strong><small>{s.detail}</small></span><b className={`is-${s.status}`}>{s.status}</b></li>)}</ul>
        <div className="winter-weights"><span>Share of each source by lead time (assumption)</span>
          {weights.map((b, i) => <div key={b.label} className={i === bucket ? 'is-current' : ''}><span>{b.label}</span>
            <div role="img" aria-label={`${b.label}: ${b.w.flatMap((w, j) => w ? [`${sources[j].name} ${w} %`] : []).join(', ')}`}>{b.w.map((w, j) => w ? <i key={j} style={{ width: `${w}%`, background: sources[j].color, color: j >= 4 ? '#0b1f4d' : '#fff' }} title={`${sources[j].name}: ${w} %`}>{w >= 15 ? `${w} %` : ''}</i> : null)}</div>
            <small>{i === bucket ? 'selected hour' : ''}</small></div>)}
          <p>Radar and measurements count first, then the weather models; the ensemble adds uncertainty. A stacking model would learn these weights from Fraport records. Today the decision is the rule baseline below.</p>
        </div>
      </div>
    </section>

    <details className="winter-rules"><summary>Levels and assumptions</summary>
      <p><strong>Heavy:</strong> freezing precipitation or ≥ 1 cm/h snow. <strong>Moderate:</strong> ≥ 0.3 cm/h snow, or snow/sleet with ≥ 0.5 mm/h. <strong>Light:</strong> light snow or sleet, precipitation at ≤ 0.5 °C, frost or ice risk, lying snow, or radar precipitation with wet-bulb ≤ 1.5 °C.</p>
      <p>{data.limitations.join(' ')} Placeholders until Fraport's level definitions and records are available.</p>
    </details>
  </div>;
}
