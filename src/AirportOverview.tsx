import { useEffect, useMemo, useRef, useState } from 'react';
import L from 'leaflet';
import type { Feature, FeatureCollection, LineString } from 'geojson';
import Icon from './Icon';
import { useWinter, winterHour, type WinterData } from './SnowLayer';
import { CROSSWIND_LIMIT_KT, DEPARTURE_LIMIT_KT, LANDING_LIMIT_KT, runwayComponents, runwayPresentation, windFromVector, type RunwayTone, type WindDataset, type WindFrame } from './data/wind';
import { WIND_SERIES, axisMax, seriesOf, ticks, type WindSeriesKey } from './data/windSeries';
import 'leaflet/dist/leaflet.css';

/** Airport-wide overview (design agreed in the canvas, 13 Dec 2026). Live data only; missing values stay "—". */
type Od = '07' | '25' | null;
type Slot = { time: string; frame: WindFrame | null; od: Od; observed: boolean };
type WinterKind = 'none' | 'possible' | 'expected' | 'order' | 'unknown';

const local = (time: string | number, opts: Intl.DateTimeFormatOptions) => new Intl.DateTimeFormat('en-GB', { timeZone: 'Europe/Berlin', ...opts }).format(new Date(time));
const clock = (time: string | number) => local(time, { hour: '2-digit', minute: '2-digit' });
const dayClock = (time: string | number) => local(time, { weekday: 'short', hour: '2-digit', minute: '2-digit' });
const sameDay = (a: string | number, b: string | number) => local(a, { day: '2-digit' }) === local(b, { day: '2-digit' });
const zone = (time: string | number) => local(time, { timeZoneName: 'short' }).split(' ').at(-1);
const one = (v: number | null | undefined) => v === null || v === undefined ? '—' : v.toFixed(1);
const pct = (p: number | null | undefined) => p === null || p === undefined ? '—' : `${Math.round(p * 100)} %`;
const speedOf = (f: WindFrame | null | undefined) => f && f.eastKt !== null && f.northKt !== null ? Math.hypot(f.eastKt, f.northKt) : null;
const fromOf = (f: WindFrame | null | undefined) => f && f.eastKt !== null && f.northKt !== null && Math.hypot(f.eastKt, f.northKt) > 0 ? windFromVector(f.eastKt, f.northKt) : null;
const COMPASS = ['N', 'NE', 'E', 'SE', 'S', 'SW', 'W', 'NW'];
const compass = (deg: number | null) => deg === null ? '—' : COMPASS[Math.round(deg / 45) % 8];
const TONE: Record<RunwayTone, { color: string; label: string }> = {
  green: { color: '#36c46b', label: 'Usable' }, yellow: { color: '#f3b234', label: 'Near limit' }, red: { color: '#f06a4a', label: 'Limit reached' }, unknown: { color: '#aab3c5', label: 'Check incomplete' },
};
const OD_COLOR = { '07': '#d7a8ea', '25': '#9cc6f2' };
const WINTER: Record<WinterKind, { color: string; label: string }> = {
  none: { color: '#e8ecf4', label: 'No service' }, possible: { color: '#a9e3da', label: 'Snow possible' }, expected: { color: '#14998a', label: 'Service expected' }, order: { color: '#1f2a44', label: 'Order deadline' }, unknown: { color: '#f4f6fa', label: 'No forecast' },
};
const PARALLEL = ['07C/25C', '07R/25L', '07L/25R'];

function visibility(raw: string | null | undefined) {
  if (!raw) return '—';
  const plus = raw.endsWith('+'), text = raw.replace('+', '').trim();
  const parts = text.split(' ').reduce((sum, part) => { const [a, b] = part.split('/').map(Number); return sum + (b ? a / b : a); }, 0);
  if (!Number.isFinite(parts)) return raw;
  const km = parts * 1.609;
  return plus ? `≥ ${Math.round(km)} km` : km < 5 ? `${km.toFixed(1)} km` : `${Math.round(km)} km`;
}
const WX: Record<string, string> = { SN: 'snow', RA: 'rain', DZ: 'drizzle', PL: 'ice pellets', GS: 'small hail', GR: 'hail', SG: 'snow grains', BR: 'mist', FG: 'fog', HZ: 'haze', TS: 'thunderstorm' };
/** Present weather from the METAR body (trend groups after TEMPO/BECMG are ignored). */
function weatherText(raw: string | undefined) {
  if (!raw) return null;
  const body = raw.split(/\s(?:TEMPO|BECMG|NOSIG|RMK)\b/)[0].split(/\s+/);
  const groups = body.filter(t => /^(\+|-|VC)?(MI|BC|PR|DR|BL|SH|TS|FZ)?(DZ|RA|SN|SG|PL|GR|GS|BR|FG|HZ)+$/.test(t) || t === 'TS');
  if (!groups.length) return 'No precipitation';
  const g = groups[0], intensity = g.startsWith('-') ? 'Light ' : g.startsWith('+') ? 'Heavy ' : '';
  const kinds = (g.match(/DZ|RA|SN|SG|PL|GR|GS|BR|FG|HZ|TS/g) ?? []).map(k => WX[k]);
  const text = `${g.includes('FZ') ? 'freezing ' : ''}${g.includes('SH') ? 'showers of ' : ''}${kinds.join(' and ')}`;
  return (intensity + text).replace(/^./, c => c.toUpperCase());
}
function winterKind(data: WinterData | null, slot: Slot, now: number): { kind: WinterKind; p: number | null } {
  if (!data) return { kind: 'unknown', p: null };
  const order = data.order?.order_by ? Date.parse(data.order.order_by) : null, at = Date.parse(slot.time);
  if (order !== null && order >= at && order < at + 3600000) return { kind: 'order', p: null };
  const hour = slot.observed ? data.hours[0] : winterHour(data, slot.time);
  if (!hour) return { kind: 'unknown', p: null };
  const p = hour.ml?.p_winter_6h ?? null;
  const thresholds = (data.ml?.window_model?.best_threshold ?? {}) as Record<string, number>;
  const threshold = thresholds[String(Math.min(2, Math.floor(Math.max(0, at - now) / 86400000)))] ?? 0.2;
  if (hour.level === 'mittel' || hour.level === 'schwer' || (p !== null && p >= threshold)) return { kind: 'expected', p };
  if (hour.level === 'leicht' || (p !== null && p >= 0.1)) return { kind: 'possible', p };
  return { kind: hour.level === 'unknown' && p === null ? 'unknown' : 'none', p };
}
function Arrow({ deg, size = 22, color = '#3b82e0' }: { deg: number | null; size?: number; color?: string }) {
  if (deg === null) return <span className="ov-arrow-missing">—</span>;
  return <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke={color} strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" style={{ transform: `rotate(${deg}deg)` }} aria-hidden="true"><path d="M12 21V3M6 9l6-6 6 6" /></svg>;
}

function SatelliteMap({ slot, tone, onOpenMap }: { slot: Slot; tone: RunwayTone; onOpenMap: () => void }) {
  const host = useRef<HTMLDivElement>(null), layer = useRef<L.LayerGroup | null>(null);
  const [map, setMap] = useState<L.Map | null>(null), [runways, setRunways] = useState<Feature<LineString>[]>([]), [error, setError] = useState(false);
  useEffect(() => {
    if (!host.current) return;
    const controller = new AbortController();
    const instance = L.map(host.current, { zoomControl: false, scrollWheelZoom: false, attributionControl: true }).setView([50.035, 8.545], 14);
    L.control.zoom({ position: 'bottomleft' }).addTo(instance);
    L.tileLayer('https://services.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}', { maxZoom: 18, attribution: 'Imagery © Esri, Vantor, Earthstar Geographics' }).on('tileerror', () => setError(true)).addTo(instance);
    instance.attributionControl.addAttribution('Runways © <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors');
    layer.current = L.layerGroup().addTo(instance);
    setMap(instance);
    fetch('/data/frankfurt-airport.geojson', { signal: controller.signal }).then(r => { if (!r.ok) throw Error(); return r.json(); })
      .then((data: FeatureCollection) => { if (controller.signal.aborted) return; const list = data.features.filter((f): f is Feature<LineString> => f.properties?.aeroway === 'runway' && f.geometry.type === 'LineString'); setRunways(list);
        const bounds = L.latLngBounds(list.flatMap(f => f.geometry.coordinates.map(([lon, lat]) => L.latLng(lat, lon)))); if (bounds.isValid()) instance.fitBounds(bounds.pad(.06)); })
      .catch(() => { if (!controller.signal.aborted) setError(true); });
    const resize = new ResizeObserver(() => instance.invalidateSize()); resize.observe(host.current);
    return () => { controller.abort(); resize.disconnect(); instance.remove(); layer.current = null; };
  }, []);
  useEffect(() => {
    const group = layer.current; if (!map || !group) return;
    group.clearLayers();
    for (const f of runways) {
      const ref = String(f.properties?.ref ?? ''), line = f.geometry.coordinates.map(([lon, lat]) => L.latLng(lat, lon));
      const is18 = ref === '18', color = is18 ? TONE[tone].color : '#4ab3ff';
      L.polyline(line, { color: '#0b1630', weight: 11, opacity: .5, interactive: false }).addTo(group);
      L.polyline(line, { color, weight: 6, opacity: 1, interactive: false }).addTo(group);
      const heading = is18 ? 180 : slot.od === '07' ? 70 : slot.od === '25' ? 250 : null;
      const mid = line[Math.floor(line.length / 2)], label = line.reduce((a, b) => (is18 ? b.lat > a.lat : b.lat > a.lat) ? b : a);
      if (heading !== null && (is18 || PARALLEL.includes(ref))) L.marker(mid, { interactive: false, icon: L.divIcon({ className: 'ov-map-arrow', iconSize: [28, 28], html: `<svg viewBox="0 0 24 24" width="28" height="28" style="transform:rotate(${heading - 90}deg)"><path d="M4 7l7 5-7 5M11 7l7 5-7 5" fill="none" stroke="#fff" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/></svg>` }) }).addTo(group);
      L.marker(label, { interactive: false, icon: L.divIcon({ className: 'ov-map-label', iconSize: undefined, html: `<span>${ref}</span>` }) }).addTo(group);
    }
  }, [map, runways, slot.od, tone]);
  const speed = speedOf(slot.frame), from = fromOf(slot.frame);
  return <section className="ov-card ov-map-card" aria-label="Airport map">
    <div className="ov-card-head"><h2>Airport · {slot.observed ? 'Now' : dayClock(slot.time)}</h2><button className="ov-link" onClick={onOpenMap}>Open map<Icon name="arrow" size={14} /></button></div>
    <div className="ov-map">
      <div ref={host} className="ov-map-canvas" />
      <div className="ov-map-chips">
        <span className="ov-chip"><Arrow deg={from === null ? null : from + 180} size={20} />Wind {speed === null ? '—' : `${Math.round(speed)} kt from ${compass(from)}`}{slot.frame?.gustKt != null ? ` · gusts ${Math.round(slot.frame.gustKt)} kt` : ''}</span>
        <span className="ov-chip ov-chip-strong">{slot.od ? `Operating direction ${slot.od}` : 'Operating direction unknown'}</span>
      </div>
      <div className="ov-map-legend">
        <span><i style={{ background: '#4ab3ff' }} />Parallel runways · arrow = direction of travel</span>
        <span><i style={{ background: TONE.green.color }} />Runway 18 usable</span>
        <span><i style={{ background: TONE.yellow.color }} />Near limit · <i style={{ background: TONE.red.color }} />Limit reached</span>
      </div>
      {error && <p className="ov-map-error">Some map imagery could not load.</p>}
    </div>
  </section>;
}

type OvKey = WindSeriesKey | 'landing';
const LANDING_SERIES = { key: 'landing' as const, label: 'Landing tailwind 07/25', light: '#008a17' };
const OV_SERIES: { key: OvKey; label: string; light: string }[] = [...WIND_SERIES.map(s => ({ key: s.key, label: s.key === 'tailwind' ? 'Tailwind 18' : `${s.label} 18`, light: s.light })), LANDING_SERIES];
const OV_KEYS = OV_SERIES.map(s => s.key), OV_STORE = 'fra.overviewWindSeries';
function storedOv(): OvKey[] { try { const v = JSON.parse(localStorage.getItem(OV_STORE) ?? '[]'); const k = Array.isArray(v) ? OV_KEYS.filter(x => v.includes(x)) : []; return k.length ? k : ['tailwind', 'landing']; } catch { return ['tailwind', 'landing']; } }
const ovValue = (key: OvKey, s: Slot) => key === 'landing' ? (s.od && s.frame ? runwayComponents(s.frame, s.od === '07' ? 70 : 250).tailwind : null) : s.frame ? seriesOf(key).value(s.frame) : null;
function ovLimits(keys: OvKey[]) {
  const out: { kt: number; label: string }[] = [];
  if (keys.includes('tailwind')) out.push({ kt: DEPARTURE_LIMIT_KT, label: 'Take-off 15 kt' });
  if (keys.includes('landing')) out.push({ kt: LANDING_LIMIT_KT, label: 'Landing 10 kt' });
  if (keys.includes('crosswind') || keys.includes('gustCrosswind')) out.push({ kt: CROSSWIND_LIMIT_KT, label: 'Crosswind 40 kt' });
  return out;
}

function WindChart({ slots, selected, keys, hover, onHover }: { slots: Slot[]; selected: number; keys: OvKey[]; hover: number | null; onHover: (i: number | null) => void }) {
  const W = 600, H = 260, l = 34, r = 12, t = 16, b = 28;
  const series = OV_SERIES.filter(s => keys.includes(s.key)).map(s => ({ ...s, values: slots.map(slot => ovValue(s.key, slot)) }));
  const limits = ovLimits(keys);
  const max = axisMax(series.flatMap(s => s.values.filter((v): v is number => v !== null)), limits.map(x => x.kt));
  const x = (i: number) => l + i / Math.max(1, slots.length - 1) * (W - l - r), y = (v: number) => H - b - v / max * (H - t - b);
  const path = (values: (number | null)[]) => { let d = '', open = false; values.forEach((v, i) => { if (v === null) { open = false; return; } d += `${open ? 'L' : 'M'}${x(i).toFixed(1)},${y(v).toFixed(1)}`; open = true; }); return d; };
  const days = slots.map((s, i) => ({ s, i })).filter(({ s, i }) => i > 0 && !sameDay(s.time, slots[i - 1].time));
  const mark = hover ?? selected;
  const allZero = series.every(s => s.values.every(v => !v));
  return <svg className="ov-chart" viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`${series.map(s => s.label).join(', ')} for the next 48 hours, limits dashed`}
    onMouseMove={e => { const rect = e.currentTarget.getBoundingClientRect(); const px = (e.clientX - rect.left) / rect.width * W; onHover(Math.max(0, Math.min(slots.length - 1, Math.round((px - l) / (W - l - r) * (slots.length - 1))))); }} onMouseLeave={() => onHover(null)}>
    {ticks(max).map(v => <g key={v}><line x1={l} x2={W - r} y1={y(v)} y2={y(v)} className="ov-grid" /><text x={l - 6} y={y(v) + 4} textAnchor="end">{v}</text></g>)}
    {limits.filter(lim => lim.kt > max).map((lim, i) => <text key={lim.kt} x={W - r} y={t + 10 + i * 14} textAnchor="end">↑ {lim.label} (off scale)</text>)}
    {limits.filter(lim => lim.kt <= max).map(lim => <g key={lim.kt}><line x1={l} x2={W - r} y1={y(lim.kt)} y2={y(lim.kt)} className="ov-limit" /><text x={W - r} y={y(lim.kt) - 5} textAnchor="end">{lim.label}</text></g>)}
    {days.map(({ s, i }) => <g key={s.time}><line x1={x(i)} x2={x(i)} y1={t} y2={H - b} className="ov-grid" /><text x={x(i)} y={H - 8} textAnchor="middle">{local(s.time, { weekday: 'short' })} 00:00</text></g>)}
    <text x={l} y={H - 8}>Now</text>
    {allZero && <text x={(l + W - r) / 2} y={y(max * .8) + 4} textAnchor="middle" className="ov-chart-note">{keys.every(k => k === 'tailwind' || k === 'landing') ? `No tailwind on ${[keys.includes('tailwind') ? 'runway 18' : '', keys.includes('landing') ? slots.find(s => s.od)?.od ?? '07/25' : ''].filter(Boolean).join(' or on ')} in the next 48 h` : 'All selected values stay at 0 kt for the next 48 h'}</text>}
    {series.map(s => <path key={s.key} d={path(s.values)} fill="none" stroke={s.light} strokeWidth="2" strokeLinejoin="round" strokeLinecap="round" />)}
    <line x1={x(mark)} x2={x(mark)} y1={t} y2={H - b} className="ov-selected" />
    {series.map(s => s.values[mark] === null ? null : <circle key={s.key} cx={x(mark)} cy={y(s.values[mark]!)} r="4" fill={s.light} stroke="#fff" strokeWidth="2" />)}
    <rect x={l} y={t} width={W - l - r} height={H - t - b} fill="transparent" style={{ cursor: 'crosshair' }} />
  </svg>;
}

function WindCard({ slots, selected }: { slots: Slot[]; selected: number }) {
  const [keys, setKeysState] = useState<OvKey[]>(storedOv), [hover, setHover] = useState<number | null>(null);
  const setKeys = (k: OvKey[]) => { setKeysState(k); try { localStorage.setItem(OV_STORE, JSON.stringify(k)); } catch { /* private mode */ } };
  const toggle = (key: OvKey) => { const next = keys.includes(key) ? keys.filter(k => k !== key) : [...keys, key]; if (next.length) setKeys(OV_KEYS.filter(k => next.includes(k))); };
  const all = keys.length === OV_KEYS.length, at = hover ?? selected, slot = slots[Math.min(at, slots.length - 1)];
  const title = keys.length === 1 ? OV_SERIES.find(s => s.key === keys[0])!.label : keys.length === 2 && keys.includes('tailwind') && keys.includes('landing') ? 'Tailwind' : 'Wind';
  return <section className="ov-card" aria-label="Wind next 48 hours">
    <div className="ov-card-head"><h2>{title} · 48 h</h2><span className="ov-muted">kt · limits dashed</span></div>
    <div className="ov-series" role="group" aria-label="Wind quantities shown">
      <button className={all ? 'is-active' : ''} aria-pressed={all} onClick={() => setKeys(all ? ['tailwind', 'landing'] : OV_KEYS)}>All</button>
      {OV_SERIES.map(s => <button key={s.key} className={keys.includes(s.key) ? 'is-active' : ''} aria-pressed={keys.includes(s.key)} onClick={() => toggle(s.key)}><i style={{ background: s.light }} />{s.label}</button>)}
    </div>
    <WindChart slots={slots} selected={selected} keys={keys} hover={hover} onHover={setHover} />
    <div className="ov-legend ov-readout"><span className="ov-readout-time">{slot ? dayClock(slot.time) : '—'}</span>{OV_SERIES.filter(s => keys.includes(s.key)).map(s => { const v = slot ? ovValue(s.key, slot) : null; return <span key={s.key}><i style={{ background: s.light }} />{s.key === 'landing' && slot?.od ? `Landing tailwind ${slot.od}` : s.label} <b>{v === null ? '—' : v.toFixed(1)}</b></span>; })}</div>
  </section>;
}

export default function AirportOverview({ dataset, now, connectionError, onOpenMap, onWinter }: { dataset: WindDataset; now: number; connectionError: boolean; onOpenMap: () => void; onWinter: () => void }) {
  const { data: winter, error: winterError } = useWinter(true, dataset.generatedAt);
  const [selected, setSelected] = useState(0);
  const slots = useMemo<Slot[]>(() => {
    const current = dataset.currentObservation ?? null, start = current?.validTime ?? dataset.generatedAt;
    const future = dataset.frames.filter(f => Date.parse(f.validTime) > Date.parse(start)).slice(0, 47);
    return [{ time: start, frame: current, od: dataset.operations?.direction ?? future[0]?.operatingDirection ?? null, observed: true }, ...future.map(f => ({ time: f.validTime, frame: f, od: f.operatingDirection ?? null, observed: false }))];
  }, [dataset]);
  const pick = Math.min(selected, slots.length - 1), slot = slots[pick];
  const tones = slots.map(s => s.frame ? runwayPresentation(s.frame, connectionError).tone : 'unknown' as RunwayTone);
  const winters = slots.map(s => winterKind(winter, s, now));
  const nowSlot = slots[0], nowFrame = nowSlot.frame, nowTone = tones[0];
  const speed = speedOf(nowFrame), from = fromOf(nowFrame), wx = dataset.currentWeather;
  const order = winter?.order, orderBy = order?.order_by ?? null;
  const change = dataset.nextDirectionChange, nextOd = slots.find(s => s.od && s.od !== nowSlot.od)?.od ?? null;
  const chip = connectionError ? { text: 'Connection lost', bg: '#eef1f6', fg: '#5b6680' }
    : orderBy ? { text: `Order winter service by ${clock(orderBy)}`, bg: '#fdf3e0', fg: '#9a5a08' }
    : nowTone === 'red' ? { text: 'Runway 18 at wind limit', bg: '#fde8e4', fg: '#b2391f' }
    : nowTone === 'unknown' ? { text: 'Runway 18 check incomplete', bg: '#eef1f6', fg: '#5b6680' }
    : { text: 'Normal operations', bg: '#e4f6ea', fg: '#1d7a43' };
  const snowNow = winters[0].p;
  const tiles = [
    { name: 'Wind', value: speed === null ? '—' : `${Math.round(speed)} kt`, sub: speed === null ? 'No report' : `from ${compass(from)}${nowFrame?.gustKt != null ? ` · gusts ${Math.round(nowFrame.gustKt)}` : ' · no gusts'} · ${dataset.currentObservationSource?.startsWith('DWD') ? `DWD 01420 ${clock(nowFrame!.validTime)}` : 'METAR'}` },
    { name: 'Temperature', value: wx?.temperatureC == null ? '—' : `${wx.temperatureC} °C`, sub: wx?.dewPointC == null ? 'Dew point —' : `Dew point ${wx.dewPointC} °C` },
    { name: 'Visibility', value: visibility(wx?.visibilityRaw), sub: wx?.qnhHpa == null ? 'QNH —' : `QNH ${wx.qnhHpa} hPa${wx.ceilingFt ? ` · ceiling ${wx.ceilingFt} ft` : ''}` },
    { name: 'Weather', value: weatherText(dataset.rawMetar) ?? '—', sub: `Snow next 6 h: ${pct(snowNow)}` },
  ];
  const rows = [
    { name: 'Parallel runways 07C/25C · 07R/25L', value: nowSlot.od ? `Direction ${nowSlot.od}` : '—', dot: '#4ab3ff', color: '#1f2a44' },
    { name: 'Northwest runway 07L/25R', value: nowSlot.od ? `Landings ${nowSlot.od === '07' ? '07L' : '25R'}` : '—', dot: '#4ab3ff', color: '#1f2a44' },
    { name: 'Runway 18', value: TONE[nowTone].label, dot: TONE[nowTone].color, color: nowTone === 'green' ? '#1d7a43' : nowTone === 'red' ? '#b2391f' : nowTone === 'yellow' ? '#9a5a08' : '#5b6680' },
    { name: 'Next direction change', value: change?.latest ? `${dayClock(change.latest)}${nextOd ? ` → ${nextOd}` : ''}` : change?.status === 'no_change_within_horizon' ? 'None in 48 h' : '—', dot: '#d7a8ea', color: '#1f2a44' },
    { name: 'Winter service', value: !winter ? (winterError ? 'Unavailable' : 'Loading…') : orderBy ? `Order by ${dayClock(orderBy)}` : winters.some(w => w.kind === 'expected') ? 'Snow expected' : 'Not needed in 48 h', dot: '#14998a', color: orderBy ? '#9a5a08' : '#1f2a44' },
  ];
  const tileSlots = slots.map((s, i) => ({ s, i })).filter(({ i }) => i % 6 === 0).slice(0, 8);
  const bands = [
    { label: 'Operating direction', cells: slots.map((s, i) => ({ color: s.od ? OD_COLOR[s.od] : '#eef1f6', title: `${dayClock(s.time)} · ${s.od ? `direction ${s.od}` : 'direction unknown'}`, i })) },
    { label: 'Runway 18', cells: slots.map((s, i) => ({ color: TONE[tones[i]].color === TONE.green.color ? '#7fd39b' : TONE[tones[i]].color, title: `${dayClock(s.time)} · ${TONE[tones[i]].label}`, i })) },
    { label: 'Winter service', cells: slots.map((s, i) => ({ color: WINTER[winters[i].kind].color, title: `${dayClock(s.time)} · ${WINTER[winters[i].kind].label}${winters[i].p !== null ? ` · snow in 6 h ${pct(winters[i].p)}` : ''}`, i })) },
  ];
  const sel = slot.frame, selTone = tones[pick], selWinter = winters[pick];
  const selLanding = slot.od ? runwayComponents(sel ?? undefined, slot.od === '07' ? 70 : 250) : null;
  const detail = [
    { name: 'Wind', icon: 'wind' as const, value: speedOf(sel) === null ? '—' : `${Math.round(speedOf(sel)!)} kt from ${String(Math.round(fromOf(sel) ?? 0)).padStart(3, '0')}°` },
    { name: 'Gusts', icon: 'wind' as const, value: sel?.gustKt == null ? 'Not reported' : `${Math.round(sel.gustKt)} kt` },
    { name: 'Tailwind runway 18', icon: 'arrow' as const, value: `${one(sel?.tailwindKt)} kt`, strong: true },
    { name: 'Crosswind with gusts', icon: 'arrow' as const, value: `${one(sel?.gustCrosswindKt)} kt` },
    { name: 'Runway 18', icon: 'takeoff' as const, value: TONE[selTone].label },
    { name: `Landing tailwind ${slot.od ?? '07/25'}`, icon: 'arrow' as const, value: `${one(selLanding?.tailwind)} kt` },
    { name: 'Operating direction', icon: 'locate' as const, value: slot.od ?? '—' },
    { name: 'Snow in the next 6 h', icon: 'snow' as const, value: pct(selWinter.p) },
    { name: 'Winter service', icon: 'snow' as const, value: WINTER[selWinter.kind].label },
  ];
  const windows = winter ? Array.from({ length: 8 }, (_, k) => winter.hours[k * 6]).filter(Boolean).map(h => ({ h, p: h.ml?.p_winter_6h ?? null, label: `${local(h.valid_time, { weekday: 'short' })} ${clock(h.valid_time)}–${clock(Date.parse(h.valid_time) + 6 * 3600000)}` })) : [];
  const threshold = ((winter?.ml?.window_model?.best_threshold ?? {}) as Record<string, number>)['0'] ?? 0.2;
  const tz = zone(now);
  return <div className="ov">
    <div className="ov-top">
      <section className="ov-card ov-now" aria-label="Airport now">
        <div className="ov-now-head"><h2>Airport now</h2><span className="ov-status" style={{ background: chip.bg, color: chip.fg }}><i />{chip.text}</span></div>
        <div className="ov-direction">
          <div><span className="ov-muted">Operating direction</span><strong>{nowSlot.od ?? '—'}</strong><span className="ov-muted">{nowSlot.od === '07' ? 'Landings and take-offs to the east' : nowSlot.od === '25' ? 'Landings and take-offs to the west' : 'No reported direction'}</span></div>
          <div className="ov-direction-since"><span>{dataset.operations?.direction ? 'Reported' : 'Forecast rule'}</span><strong>{dataset.operations?.since ? `since ${local(dataset.operations.since, { weekday: 'short', day: 'numeric', month: 'short' })}` : '—'}</strong><small>{dataset.operations?.source ?? 'Challenge weather rules'}</small></div>
        </div>
        <div className="ov-tiles">{tiles.map(t => <div key={t.name}><span>{t.name}</span><strong>{t.value}</strong><small>{t.sub}</small></div>)}</div>
        <div className="ov-rows">{rows.map(r => <div key={r.name}><i style={{ background: r.dot }} /><span>{r.name}</span><strong style={{ color: r.color }}>{r.value}</strong></div>)}</div>
        <p className="ov-source">METAR EDDF {wx ? clock(wx.observedAt) : '—'}{dataset.currentObservationSource?.startsWith('DWD') ? ` · wind DWD 01420 ${clock(nowFrame!.validTime)}` : ''} · forecast {dataset.forecastModel?.replace('_', '-').toUpperCase() ?? '—'} {dataset.forecastReferenceTime ? clock(dataset.forecastReferenceTime) : ''} · updated {clock(dataset.generatedAt)} {tz}</p>
      </section>
      <section className="ov-card ov-next" aria-label="Next 48 hours">
        <div className="ov-card-head"><h2>Next 48 hours</h2><span className="ov-muted">Select a time · map and values follow</span></div>
        <div className="ov-hour-tiles">{tileSlots.map(({ s, i }) => { const sp = speedOf(s.frame), fr = fromOf(s.frame), w = winters[i]; const active = Math.floor(pick / 6) * 6 === i; return <button key={s.time} className={active ? 'is-active' : ''} aria-pressed={active} onClick={() => setSelected(i)}>
          <span>{i === 0 ? 'Now' : !sameDay(s.time, tileSlots[Math.max(0, i / 6 - 1)].s.time) ? dayClock(s.time) : clock(s.time)}</span>
          <strong>{sp === null ? '—' : Math.round(sp)}<small> kt</small></strong>
          <Arrow deg={fr === null ? null : fr + 180} />
          <em style={{ background: s.od === '07' ? '#f4e8fb' : '#e6f0fc', color: s.od === '07' ? '#8a2fa6' : '#1f5fa8' }}>{s.od ? `Direction ${s.od}` : '—'}</em>
          <span className="ov-snow"><Icon name="snow" size={14} />{pct(w.p)}</span>
        </button>; })}</div>
        <div className="ov-bands">
          {bands.map(b => <div key={b.label} className="ov-band"><span>{b.label}</span><span className="ov-cells" role="img" aria-label={`${b.label}, hourly for 48 hours`}>{b.cells.map(c => <button key={c.i} title={c.title} aria-label={c.title} style={{ background: c.color }} className={c.i === pick ? 'is-selected' : ''} onClick={() => setSelected(c.i)} />)}</span></div>)}
          <div className="ov-legend">
            <span><i style={{ background: OD_COLOR['25'] }} />Direction 25</span><span><i style={{ background: OD_COLOR['07'] }} />Direction 07</span>
            <span><i style={{ background: '#7fd39b' }} />RWY 18 usable</span><span><i style={{ background: TONE.yellow.color }} />Near limit</span><span><i style={{ background: TONE.red.color }} />Limit reached</span>
            <span><i style={{ background: WINTER.possible.color }} />Snow possible</span><span><i style={{ background: WINTER.expected.color }} />Service expected</span><span><i style={{ background: WINTER.order.color }} />Order deadline</span>
          </div>
        </div>
      </section>
    </div>
    <div className="ov-middle">
      <SatelliteMap slot={slot} tone={selTone} onOpenMap={onOpenMap} />
      <section className="ov-card ov-detail" aria-label="Values for the selected time">
        <div className="ov-card-head ov-detail-head"><h2>{slot.observed ? 'Now' : dayClock(slot.time)}</h2><span className="ov-muted">{slot.observed ? 'Observation' : 'Forecast'}</span></div>
        <div className="ov-detail-rows">{detail.map(d => <div key={d.name} className={d.strong ? 'is-strong' : ''}><Icon name={d.icon} size={17} /><span>{d.name}</span><strong>{d.value}</strong></div>)}</div>
      </section>
    </div>
    <div className="ov-bottom">
      <WindCard slots={slots} selected={pick} />
      <section className="ov-card" aria-label="Snow per 6-hour window">
        <div className="ov-card-head"><h2>Snow per 6-hour window</h2><button className="ov-link" onClick={onWinter}>Winter service<Icon name="arrow" size={14} /></button></div>
        {windows.length ? <div className="ov-windows">{windows.map(w => <div key={w.h.valid_time}><span>{w.label}</span><span className="ov-bar"><i style={{ width: `${Math.round((w.p ?? 0) * 100)}%`, background: w.p !== null && w.p >= threshold ? '#2c6bc4' : '#9cc6f2' }} /><b style={{ left: `${threshold * 100}%` }} /></span><strong>{pct(w.p)}</strong></div>)}</div>
          : <p className="ov-muted">{winterError ?? 'Loading winter forecast…'}</p>}
        <p className="ov-source">Dashed: alert threshold {Math.round(threshold * 100)} %. Probability of winter precipitation at DWD station 01420 (snow-mos-v3) · not a service order.</p>
      </section>
    </div>
    <p className="ov-footnote">Times in {tz}. Runway values: challenge rules (take-off tailwind &lt; 15 kt, landing &lt; 10 kt, crosswind with gusts ≤ 40 kt) · weather suitability, not official runway status. Operating direction now: {dataset.operations?.source ?? 'unavailable'}; later hours from the weather-rule forecast.</p>
  </div>;
}
