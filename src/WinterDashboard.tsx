import { Fragment, useMemo, useState } from 'react';
import { levelLabel, typeLabel, useWinter, type WinterData, type WinterHour } from './SnowLayer';
import { useWinterExtra } from './WinterLayers';

/** Winter-service dashboard (design agreed in the canvas), fed by /api/winter. Rule baseline: no probabilities. */
const RANK: Record<string, number> = { none: 0, leicht: 1, mittel: 2, schwer: 3 };
const COLOR: Record<string, string> = { leicht: '#9cc8ff', mittel: '#5a9bf0', schwer: '#f08a4b' };
const ROWS = ['leicht', 'mittel', 'schwer'] as const;
const REASON: Record<string, string> = {
  freezing_precipitation: 'freezing precipitation', heavy_snowfall: 'heavy snowfall', moderate_snowfall: 'moderate snowfall',
  wet_snow_or_sleet: 'wet snow or sleet', light_snowfall_or_sleet: 'light snow or sleet', precipitation_near_freezing: 'precipitation near 0 °C',
  frost_or_ice_risk: 'frost or ice risk', hoar_frost_on_surface: 'hoar frost on surface', refreezing_wet_surface: 'refreezing wet surface', lying_snow: 'lying snow', radar_nowcast_precipitation: 'radar nowcast precipitation', forecast_unavailable: 'snow forecast unavailable',
};
const reason = (code: string) => REASON[code] ?? code.replace(/_/g, ' ');
const local = (time: string, opts: Intl.DateTimeFormatOptions) => new Intl.DateTimeFormat('en-GB', { timeZone: 'Europe/Berlin', ...opts }).format(new Date(time));
const dayTime = (time: string) => local(time, { weekday: 'short', hour: '2-digit', minute: '2-digit' });
const one = (v: number | null, unit: string) => v === null ? '—' : `${v.toFixed(1)} ${unit}`;

const share = (v: number) => `${Math.round(v * 100)} %`;
const pctOf = (v: number | null | undefined) => v === null || v === undefined ? '—' : `${Math.round(v)} %`;
const num = (v: number | null | undefined, digits = 2) => v === null || v === undefined ? '—' : v.toFixed(digits);

type Score = { n: number; events?: number; hits?: number; misses?: number; false_alarms?: number; pod?: number | null; far?: number | null; csi?: number | null; brier?: number; bss_vs_climatology?: number | null; event_rate?: number | null };
type Evaluation = { generated_at: string; label: string; coverage: { metar_reports: number; labelled_hours: number; event_hours: number; first: string | null; last: string | null; forecast_runs: number; matched_forecasts: number };
  models: Record<string, string>; leads: Record<string, Record<string, Score>>; warning: string | null };
const MODEL_LABEL: Record<string, string> = { ml: 'ML · snow-pp-v1', rule: 'Rule baseline (≥ light)', icon_type: 'ICON precipitation type', mosmix: 'DWD MOSMIX P(solid + freezing)', climatology: 'Climatology (sample rate)' };

type ModelEval = {
  model_version: string; generated_at: string;
  type_model: { split: { fit: string; selection: string; recalibration?: string; test: string; months: string; counts: Record<string, number> }; chosen_C: number; train_winter_rate: number;
    test_all: Record<string, Score>; test_wet_bulb_minus1_to_3: Record<string, Score>; curve: { wet_bulb_c: number; p_winter_if_precip: number }[]; reliability_test: { from: number; to: number; n: number; mean_forecast: number; observed_rate: number }[]; note: string };
  occurrence_fit: { pairs: number; precip_rate: number | null; period: string; temperature_sigma: { lead_max: number; sigma_c: number; bias_c: number; n: number }[] };
  forecast_time_test: { period: string; availability: string; inputs: string; leads: Record<string, Record<string, Score>>; warning: string | null };
};
type Score2 = Score & { log_loss?: number; bss?: number };
const TYPE_LABEL: Record<string, string> = { climatology: 'Climatology (training rate)', rule_wet_bulb_le_1_5: 'Rule: wet-bulb ≤ 1.5 °C', rule_t_le_1_0: 'Rule: air temperature ≤ 1.0 °C', hgb_comparison: 'Gradient boosting (comparison)', ml_without_recalibration: 'ML before recalibration', ml_logistic: 'ML · snow-pp-v1' };
const FC_LABEL: Record<string, string> = { climatology: 'Climatology (month)', rule: 'Rule baseline type', icon_snowfall: 'ICON snowfall > 0', ml: 'ML · snow-pp-v1' };

function Curve({ points }: { points: { wet_bulb_c: number; p_winter_if_precip: number }[] }) {
  const W = 320, H = 150, x = (t: number) => 34 + ((t + 4) / 9) * (W - 44), y = (p: number) => 12 + (1 - p) * (H - 40);
  const path = points.map((p, i) => `${i ? 'L' : 'M'}${x(p.wet_bulb_c).toFixed(1)},${y(p.p_winter_if_precip).toFixed(1)}`).join(' ');
  return <svg className="winter-curve" viewBox={`0 0 ${W} ${H}`} role="img" aria-label="Probability of snow or ice if precipitation falls, by wet-bulb temperature">
    {[0, .5, 1].map(p => <g key={p}><line x1={34} x2={W - 10} y1={y(p)} y2={y(p)} className="grid"/><text x={28} y={y(p) + 4} textAnchor="end">{p * 100}%</text></g>)}
    {[-4, -2, 0, 2, 4].map(t => <text key={t} x={x(t)} y={H - 12} textAnchor="middle">{t}°</text>)}
    <path d={`M${x(-4)},${y(1)} H${x(1.5)} V${y(0)} H${x(5)}`} className="rule"/>
    <path d={path} className="ml"/>
    <text x={W - 10} y={H - 1} textAnchor="end">wet-bulb temperature</text>
  </svg>;
}

function ScoreRows({ rows, labels, order }: { rows: Record<string, Score2>; labels: Record<string, string>; order: string[] }) {
  return <>{order.filter(k => rows[k]).map(k => { const r = rows[k]; return <tr key={k} className={k.startsWith('ml') ? 'is-ml' : ''}>
    <td>{labels[k] ?? k}</td><td>{r.n}</td><td>{r.events ?? '—'}</td><td>{num(r.pod)}</td><td>{num(r.far)}</td><td>{num(r.csi)}</td><td>{num(r.brier, 3)}</td><td>{k === 'climatology' ? 'ref.' : r.events ? num(r.bss) : '—'}</td></tr>; })}</>;
}

function ModelPanel({ version }: { version: string }) {
  const { data, error } = useWinterExtra<ModelEval>(true, '/api/winter-model', version);
  if (!data) return <section className="winter-eval" aria-label="Snow model"><p className="winter-empty">{error ?? 'Loading model…'}</p></section>;
  const t = data.type_model, f = data.forecast_time_test, head = <thead><tr><th>Model</th><th>n</th><th>Events</th><th>POD</th><th>FAR</th><th>CSI</th><th>Brier</th><th>BSS</th></tr></thead>;
  const typeOrder = ['climatology', 'rule_t_le_1_0', 'rule_wet_bulb_le_1_5', 'hgb_comparison', 'ml_without_recalibration', 'ml_logistic'];
  return <section className="winter-eval winter-model" aria-label="Snow model">
    <div className="winter-timeline-heading"><h2>Snow model · {data.model_version}</h2><span>Predicts winter precipitation at DWD 01420 (snow, sleet, graupel, ice pellets, freezing rain): a weather event, not a Fraport service order.</span></div>
    <div className="winter-model-intro">
      <div><Curve points={t.curve}/><small><b className="swatch ml"/> ML: P(snow/ice if precipitation falls), humid air <b className="swatch rule"/> rule: wet-bulb ≤ 1.5 °C</small></div>
      <ol>
        <li><strong>Precipitation type</strong> · logistic regression on wet-bulb, air temperature, dew point and amount. Learned from {(t.split.counts.fit + t.split.counts.selection).toLocaleString('en-GB')} precipitation hours at DWD 01420, winters 2000/01–2020/21, then recalibrated on {t.split.recalibration ?? '2021/22–2022/23'}.</li>
        <li><strong>Will it precipitate?</strong> · ICON-EU precipitation calibrated against the station gauge on {data.occurrence_fit.pairs.toLocaleString('en-GB')} forecast hours ({data.occurrence_fit.period}).</li>
        <li><strong>Temperature uncertainty</strong> · ICON's 2 m temperature error widens the type probability: {data.occurrence_fit.temperature_sigma.map(b => `±${b.sigma_c} °C to ${b.lead_max} h`).join(' · ')}.</li>
        <li><strong>Result</strong> · P(winter precipitation) = P(precipitation) × P(snow/ice | temperature). Freezing rain is still detected by the rule's warm-layer check.</li>
      </ol>
    </div>
    <h3>Precipitation type on unseen winters · {t.split.test}</h3>
    <p className="winter-eval-coverage">{t.split.counts.test.toLocaleString('en-GB')} precipitation hours, {t.split.counts.test_winter_type} with snow or ice · {t.note}</p>
    <div className="winter-eval-table"><table>{head}<tbody>
      <tr className="group"><td colSpan={8}>All cold-season precipitation hours</td></tr><ScoreRows rows={t.test_all} labels={TYPE_LABEL} order={typeOrder}/>
      <tr className="group"><td colSpan={8}>Only wet-bulb −1 to 3 °C (where the decision is hard)</td></tr><ScoreRows rows={t.test_wet_bulb_minus1_to_3} labels={TYPE_LABEL} order={typeOrder}/>
    </tbody></table></div>
    <h3>Forecast-time test · {f.period}</h3>
    <p className="winter-eval-coverage">{f.inputs} · availability {f.availability} · lead measured from availability</p>
    {f.warning && <p className="winter-eval-warning">{f.warning} The ICON run archive starts in April 2026, so this is the only winter with forecast-time inputs.</p>}
    <div className="winter-eval-table"><table>{head}<tbody>{Object.entries(f.leads).map(([lead, rows]) => <Fragment key={lead}>
      <tr className="group"><td colSpan={8}>+{lead} h{lead === '8' ? ' · order lead time' : ''}</td></tr>
      <ScoreRows rows={rows as Record<string, Score2>} labels={FC_LABEL} order={['climatology', 'rule', 'icon_snowfall', 'ml']}/></Fragment>)}</tbody></table></div>
    <p className="winter-eval-note">POD/FAR/CSI use 50 % as the yes/no threshold. Brier: lower is better. BSS: skill against climatology, 0 = no better, 1 = perfect; not shown without events.</p>
  </section>;
}

type Thresh = { threshold: number; hits: number; misses: number; false_alarms: number; pod: number | null; far: number | null; csi: number | null };
type MosBlock = Record<string, Score2> & { thresholds_mos?: Thresh[]; best_threshold_mos?: number };
type MosEval = { model_version: string; target: string; inputs: string; lead_assumption: string; method: string;
  stations: { id: string; name: string; blocks: number; event_blocks: number }[]; training_blocks: number; training_event_blocks: number;
  fra_pooled: Record<string, MosBlock>; folds: Record<string, { winter: string; scores: Record<string, MosBlock> }> };
const MOS_LABEL: Record<string, string> = { climatology: 'Climatology (month)', rule: 'Rule baseline type', icon_snowfall: 'ICON snowfall with precipitation', snow_pp_v1: 'ML · snow-pp-v1 (physics)', mos: 'ML · snow-mos-v2 (trained on forecasts)' };
const DAY_LABEL: Record<string, string> = { '0': 'Newest run · about 0–3 h ahead', '1': 'Run 1 day earlier · about 24 h ahead', '2': 'Run 2 days earlier · about 48 h ahead' };

function MosPanel({ version }: { version: string }) {
  const { data, error } = useWinterExtra<MosEval>(true, '/api/winter-model-mos', version);
  const head = <thead><tr><th>Model</th><th>n</th><th>Events</th><th>POD</th><th>FAR</th><th>CSI</th><th>Brier</th><th>BSS</th></tr></thead>;
  if (!data) return <section className="winter-eval winter-model" aria-label="Forecast-trained snow model">
    <div className="winter-timeline-heading"><h2>Forecast-trained 6-hour snow model</h2><span>Snow or ice within 6-hour blocks, learned from what the weather models really forecast 0–2 days ahead at 25 DWD stations.</span></div>
    <p className="winter-empty">{error === 'Not built yet' ? 'Not trained yet. Run python -m fra_forecast.snow_mos --data-dir data on a machine that can reach the Open-Meteo Previous Runs API.' : error ?? 'Loading…'}</p></section>;
  const fra = data.stations.find(st => st.id === '01420');
  return <section className="winter-eval winter-model" aria-label="Forecast-trained snow model">
    <div className="winter-timeline-heading"><h2>Forecast-trained model · {data.model_version}</h2><span>{data.inputs}. {data.lead_assumption}.</span></div>
    <p className="winter-eval-coverage">Target: {data.target}. Trained on {data.training_blocks.toLocaleString('en-GB')} blocks at {data.stations.length} stations ({data.training_event_blocks.toLocaleString('en-GB')} with snow or ice{fra ? `; FRA ${fra.event_blocks}` : ''}). <b>{data.method}</b></p>
    <div className="winter-eval-table"><table>{head}<tbody>{Object.entries(data.fra_pooled).map(([day, rows]) => { const best = rows.thresholds_mos?.find(r => r.threshold === rows.best_threshold_mos); return <Fragment key={day}>
      <tr className="group"><td colSpan={8}>{DAY_LABEL[day] ?? `day ${day}`} · FRA, all winters</td></tr>
      <ScoreRows rows={rows as Record<string, Score2>} labels={{ ...MOS_LABEL, mos: `ML · ${data.model_version} (trained on forecasts)` }} order={['climatology', 'rule', 'icon_snowfall', 'snow_pp_v1', 'mos']}/>
      {best && <tr className="is-ml"><td>ML at threshold {Math.round(best.threshold * 100)} % (best CSI)</td><td/><td>{best.hits + best.misses}</td><td>{num(best.pod)}</td><td>{num(best.far)}</td><td>{num(best.csi)}</td><td/><td/></tr>}
    </Fragment>; })}</tbody></table></div>
    <p className="winter-eval-coverage">Per winter, ML BSS ({Object.keys(DAY_LABEL).map(d => `day ${d}`).join(' / ')}): {Object.values(data.folds).map(f => `${f.winter}: ${Object.values(f.scores).map(b => num(b.mos?.bss)).join(' / ')}`).join(' · ')}</p>
    <p className="winter-eval-note">The yes/no threshold is a choice: a lower one catches more snow and orders more often in vain. The final value needs Fraport's cost of a missed against an unnecessary order. Same label as above: a weather event, not a service order.</p>
  </section>;
}

function Observed({ data }: { data: WinterData }) {
  const o = data.observed, m = o?.metar, st = o?.station?.latest, last = o?.metar_last_24h ?? [];
  const winter = last.filter(x => x.winter_weather);
  return <section className="winter-observed" aria-label="Observed now">
    <div className="winter-timeline-heading"><h2>Observed now</h2><span>Measurements, not forecasts · DWD station data is provisional (not quality-controlled)</span></div>
    <div className="winter-observed-grid">
      <div><span>METAR EDDF {m ? `· ${dayTime(m.time)}` : ''}</span><strong>{m ? (m.wx ?? 'no weather') : '—'}</strong><small>{m ? `${one(m.temp_c, '°C')} · dew point ${one(m.dew_c, '°C')}` : 'unavailable'}</small>{m && <code>{m.raw}</code>}</div>
      <div><span>DWD station {o?.station?.station ?? '01420'} {st ? `· ${dayTime(st.time)}` : ''}</span><strong>{st ? one(st.t2m_c, '°C') : '—'}</strong><small>{st ? `5 cm above ground ${one(st.t5cm_c, '°C')} · dew point ${one(st.dew_c, '°C')} · ${one(st.precip_mm, 'mm')} /10 min` : 'unavailable'}</small></div>
      <div><span>METAR last 24 h</span><strong>{last.length ? `${winter.length} of ${last.length}` : '—'}</strong><small>{last.length ? (winter.length ? `reports with winter weather: ${[...new Set(winter.map(x => x.wx))].join(', ')}` : 'reports with winter weather: none') : 'unavailable'}</small></div>
    </div>
  </section>;
}

function EvaluationPanel({ version }: { version: string }) {
  const { data, error } = useWinterExtra<Evaluation>(true, '/api/winter-evaluation', version);
  return <section className="winter-eval" aria-label="Evaluation">
    <div className="winter-timeline-heading"><h2>Live log evaluation · 1 / 6 / 24 h</h2><span>Label: METAR winter weather at EDDF (proxy, not a Fraport service record). Only forecasts issued before the hour count.</span></div>
    {!data ? <p className="winter-empty">{error ?? 'Loading evaluation…'}</p> : <>
      <p className="winter-eval-coverage">{data.coverage.metar_reports} METAR · {data.coverage.labelled_hours} labelled hours · <b>{data.coverage.event_hours} winter-weather hours</b> · {data.coverage.forecast_runs} forecast runs · {data.coverage.matched_forecasts} matched forecasts{data.coverage.first && ` · ${dayTime(data.coverage.first)} – ${dayTime(data.coverage.last!)}`}</p>
      {data.warning && <p className="winter-eval-warning">{data.warning} {data.coverage.matched_forecasts === 0 ? 'Still collecting: scores appear once logged forecasts reach their valid time.' : ''}</p>}
      <div className="winter-eval-table"><table>
        <thead><tr><th>Lead</th><th>Model</th><th>n</th><th>Events</th><th>POD</th><th>FAR</th><th>CSI</th><th>Brier</th><th>BSS</th></tr></thead>
        <tbody>{Object.entries(data.leads).flatMap(([lead, models]) => Object.entries(models).map(([model, s], i) => <tr key={lead + model} className={i === 0 ? 'is-first' : ''}>
          <td>{i === 0 ? `+${lead} h` : ''}</td><td>{MODEL_LABEL[model] ?? model}</td><td>{s.n}</td>
          {model === 'climatology' ? <td colSpan={6}>{s.event_rate === null || s.event_rate === undefined ? '—' : `event rate ${(s.event_rate * 100).toFixed(1)} %`}</td>
            : <><td>{s.events ?? '—'}</td><td>{num(s.pod)}</td><td>{num(s.far)}</td><td>{num(s.csi)}</td><td>{num(s.brier, 3)}</td><td>{num(s.bss_vs_climatology)}</td></>}
        </tr>))}</tbody>
      </table></div>
      <p className="winter-eval-note">POD = hits / events · FAR = false alarms / warnings · CSI = hits / (hits + misses + false alarms) · Brier and BSS against the in-sample event rate. Fewer than 20 event hours: not reliable.</p>
    </>}
  </section>;
}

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
  const windowed = data.hours.some(h => h.ml?.p_winter_6h != null);
  const value = (h: WinterHour) => (windowed ? h.ml?.p_winter_6h : h.ml?.p_winter_precip) ?? -1;
  const peak = data.hours.filter(h => value(h) >= 0).reduce<WinterHour | null>((best, h) => !best || value(h) > value(best) ? h : best, null);
  const countdown = left === null ? '—' : left > 0 ? `${Math.floor(left)} h ${Math.round((left % 1) * 60)} min` : 'passed';
  return <section className="winter-hero" aria-label="Next winter-service order">
    <div><span>Next order · {data.order_lead_hours ?? 8} h lead time</span><strong>{title}</strong><p>{text}</p></div>
    <div className="winter-hero-boxes">
      <div><span>Deadline</span><strong style={{ color: left !== null && left > 2 ? '#e7f36d' : '#ffb38a' }}>{countdown}</strong></div>
      <div><span>{windowed ? 'Snow/ice within 6 h · ML' : 'Winter precipitation · ML'}</span><strong>{peak ? `${Math.round(value(peak) * 100)} %` : '—'}</strong><small>{peak ? `highest in 48 h · ${windowed ? 'from ' : ''}${dayTime(peak.valid_time)} · weather, not an order` : data.ml?.status === 'unavailable' ? 'model unavailable' : 'no forecast inputs'}</small></div>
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
    { name: 'DWD station 01420 + METAR', detail: `10-min T, 5 cm T, precipitation; METAR SN/FZRA/PL/GS (${data.observed?.station ? 'station ok' : 'station unavailable'}, ${data.observed?.metar ? 'METAR ok' : 'METAR unavailable'})`, color: '#1f9d8a', status: data.observed?.station || data.observed?.metar ? 'live' : 'unavailable' },
    { name: 'DWD MOSMIX 10637', detail: 'Station forecast: P(snow), P(freezing), T 5 cm · benchmark', color: '#47b8d8', status: data.mosmix?.issued_at ? 'live' : 'unavailable' },
    { name: 'ICON-D2 → ICON-EU', detail: 'Open-Meteo icon_seamless: snowfall, wet-bulb, 850/925 hPa, ground temperature', color: '#0b1f4d', status: forecastOk ? 'live' : 'unavailable' },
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
    <Observed data={data}/>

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
      <div className="winter-timeline-heading"><h2>Timeline · level per hour</h2><span>Rule baseline: a level is reached or not. Hatched = unknown. ML = our model's probability of winter precipitation; DWD MOSMIX rows are an independent benchmark. Click an hour for details.</span></div>
      <div className="winter-timeline-body">
        <div className="winter-rows" aria-hidden="true">{ROWS.map(r => <span key={r}>{levelLabel(r)}</span>)}{hours.some(x => x.ml) && <span className="is-mos is-ml">{hours.some(x => x.ml?.p_winter_6h != null) ? 'ML snow/ice 6 h' : 'ML P(snow/ice)'}</span>}{hours.some(x => x.mosmix) && <><span className="is-mos">DWD P(snow)</span><span className="is-mos">DWD P(freezing)</span></>}</div>
        <div className={`winter-grid-wrap${hours.some(x => x.mosmix) ? ' has-mos' : ''}${hours.some(x => x.ml) ? ' has-ml' : ''}`}>
          <div className="winter-event-bands">{list.map((e, i) => <span key={e.start} style={{ left: pct(e.start), width: pct(e.end + 1 - e.start) }}>Event {i + 1} · {levelLabel(e.level)}</span>)}</div>
          <div className="winter-grid">{hours.map((x, i) => <button key={x.valid_time} className={i === hour ? 'is-picked' : ''} aria-label={`${dayTime(x.valid_time)}: ${levelLabel(x.level)}`} title={`${dayTime(x.valid_time)}: ${levelLabel(x.level)}`} onClick={() => setPicked(i)}>
            {ROWS.map(r => <span key={r} className={x.level === 'unknown' ? 'is-unknown' : ''} style={x.level === 'unknown' ? undefined : { background: RANK[x.level] >= RANK[r] ? COLOR[r] : `${COLOR[r]}1f` }}/>)}
          </button>)}</div>
          {hours.some(x => x.ml) && <div className="winter-mos is-ml" aria-label="Our model: probability of winter precipitation per hour"><div>{hours.map(x => { const six = hours.some(y => y.ml?.p_winter_6h != null); const v = (six ? x.ml?.p_winter_6h : x.ml?.p_winter_precip) ?? undefined; return <i key={x.valid_time} title={`${dayTime(x.valid_time)}: ML ${v === undefined ? '—' : `${Math.round(v * 100)} %`}${six ? ' within the next 6 h' : ''}`} style={{ background: v === undefined ? 'transparent' : `rgba(231,243,109,${Math.min(1, 0.06 + v * 1.6)})` }}/>; })}</div></div>}
          {hours.some(x => x.mosmix) && <div className="winter-mos" aria-label="DWD MOSMIX probabilities per hour">
            {(['p_solid', 'p_freezing'] as const).map(k => <div key={k}>{hours.map(x => { const v = x.mosmix?.[k]; return <i key={x.valid_time} title={`${dayTime(x.valid_time)}: ${pctOf(v)}`} style={{ background: v === null || v === undefined ? 'transparent' : `rgba(${k === 'p_solid' ? '159,182,255' : '240,138,75'},${Math.min(1, 0.08 + v / 60)})` }}/>; })}</div>)}
          </div>}
          <div className="winter-lead" style={{ width: pct(leadIndex) }} aria-hidden="true"/><span className="winter-lead-label" style={{ left: pct(leadIndex) }} aria-hidden="true">Order limit +8 h</span>
          <div className="winter-ticks" aria-hidden="true">{ticks.map(t => <span key={t} style={{ left: pct(t), transform: t === 0 ? 'none' : t === n ? 'translateX(-100%)' : 'translateX(-50%)' }}>{t === 0 ? 'Now' : hours[Math.min(t, n - 1)] ? dayTime(t === n ? new Date(Date.parse(hours[n - 1].valid_time) + 3600_000).toISOString() : hours[t].valid_time) : ''}</span>)}</div>
        </div>
      </div>
      {h && <div className="winter-hour"><strong>{dayTime(h.valid_time)} · {levelLabel(h.level)}</strong>
        <span>{typeLabel(h.precip_type)}</span><span>{one(h.temperature_c, '°C')}</span><span>wet-bulb {one(h.wet_bulb_c, '°C')}</span><span>{one(h.precipitation_mm, 'mm/h')}</span><span>snow {one(h.snowfall_cm, 'cm/h')}</span>{h.radar_nowcast_mm_h !== null && <span>radar {h.radar_nowcast_mm_h.toFixed(2)} mm/h</span>}
        {(h.t850_c !== undefined || h.surface_temp_c !== undefined) && <span>850 hPa {one(h.t850_c ?? null, '°C')} · 925 hPa {one(h.t925_c ?? null, '°C')} · ground {one(h.surface_temp_c ?? null, '°C')}{h.warm_layer ? ' · warm layer aloft' : ''}</span>}
        {h.ml && <span className="is-ml">ML: {h.ml.p_winter_6h != null ? `snow/ice within 6 h ${share(h.ml.p_winter_6h)} (forecast-trained) · ` : ''}this hour {share(h.ml.p_winter_precip)} = precipitation {share(h.ml.p_precip)} × snow/ice if it falls {share(h.ml.p_winter_if_precip)}</span>}
        {h.mosmix && <span className="is-mos">DWD MOSMIX: P(precip) {pctOf(h.mosmix.p_precip)} · P(snow) {pctOf(h.mosmix.p_solid)} · P(freezing) {pctOf(h.mosmix.p_freezing)} · {one(h.mosmix.t2m_c, '°C')} · 5 cm {one(h.mosmix.t5cm_c, '°C')}</span>}
        <em>{h.reason_codes.length ? h.reason_codes.map(reason).join(' · ') : 'no rule triggered'}</em></div>}
    </section>

    <ModelPanel version={version}/>
    <MosPanel version={version}/>
    <EvaluationPanel version={version}/>

    <section className="winter-sources" aria-label="Data sources and weighting">
      <div className="winter-timeline-heading"><h2>Data sources and weighting</h2><span>Proposal · weights not learned and not used by the rule baseline</span></div>
      <ol className="winter-pipeline">{['ICON T, dew point, precipitation', 'P(precipitation) · calibrated', 'P(snow/ice | T, dew point) · ML', 'P(winter precipitation)', 'Rule level → order yes/no'].map((s, i, a) => <li key={s} className={i === 2 ? 'is-model' : i === a.length - 1 ? 'is-decision' : ''}>{s}</li>)}</ol>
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
