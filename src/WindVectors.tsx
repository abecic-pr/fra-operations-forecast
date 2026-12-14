import { formatUtc, type WindFrame } from './data/wind';
import { seriesOf, useWindSeries, type WindSeriesKey } from './data/windSeries';

const SIZE = 168, C = SIZE / 2, REACH = C - 16;

type Arrow = { key: WindSeriesKey; dx: number; dy: number; value: number; dashed: boolean };

/** Screen direction (x east, y south) each selected quantity points to: where the air pushes an aircraft on runway 18. */
function arrows(frame: WindFrame, keys: WindSeriesKey[]): Arrow[] {
  const east = frame.eastKt ?? 0, north = frame.northKt ?? 0, speed = Math.hypot(east, north) || 1, side = east >= 0 ? 1 : -1;
  const dir: Record<WindSeriesKey, [number, number]> = {
    tailwind: [0, 1], headwind: [0, -1], crosswind: [side, 0], gustCrosswind: [side, 0], speed: [east / speed, -north / speed], gust: [east / speed, -north / speed],
  };
  return keys.flatMap(key => {
    const value = seriesOf(key).value(frame);
    return value === null ? [] : [{ key, dx: dir[key][0], dy: dir[key][1], value, dashed: key === 'gust' || key === 'gustCrosswind' }];
  });
}

/** The selected wind quantities (same choice and colours as the forecast chart) as arrows around runway 18, in a card in the lower-left corner of the map. */
export default function WindVectors({ frame }: { frame: WindFrame }) {
  const [keys] = useWindSeries();
  const list = frame.eastKt === null ? [] : arrows(frame, keys);
  const drawn = list.filter(a => a.value >= 0.5).sort((a, b) => Number(b.dashed) - Number(a.dashed)); // gusts first, under the mean wind
  const scale = REACH / Math.max(6, ...drawn.map(a => a.value)); // longest arrow reaches the edge; below 6 kt lengths stay comparable
  return <section className="glass wind-vectors-card" aria-label="Wind at runway 18">
    <h3>Wind at runway 18<small>{formatUtc(frame.validTime)} UTC</small></h3>
    {frame.eastKt === null ? <p className="wind-vectors-empty">Wind unavailable for this hour.</p> : <>
      <div className="wind-vectors-body">
      <svg viewBox={`0 0 ${SIZE} ${SIZE}`} role="img" aria-label={list.map(a => `${seriesOf(a.key).label} ${a.value.toFixed(1)} knots`).join(', ')}>
        <circle cx={C} cy={C} r={REACH} className="ring" />
        <line x1={C} y1={10} x2={C} y2={SIZE - 10} className="runway" />
        <text x={C + 7} y={18} className="rwy">18</text><text x={SIZE - 4} y={C - 5} textAnchor="end" className="compass">E</text><text x={4} y={C - 5} className="compass">W</text>
        {drawn.map(a => {
          const len = a.value * scale, x = C + a.dx * len, y = C + a.dy * len, color = seriesOf(a.key).dark, angle = Math.atan2(a.dy, a.dx);
          const hx = (r: number) => x - 9 * Math.cos(angle + r), hy = (r: number) => y - 9 * Math.sin(angle + r);
          return <g key={a.key}>
            <line x1={C} y1={C} x2={x} y2={y} className="halo" />
            <line x1={C} y1={C} x2={x} y2={y} stroke={color} strokeWidth={3} strokeLinecap="round" strokeDasharray={a.dashed ? '5 4' : undefined} />
            <path d={`M${hx(0.45)} ${hy(0.45)} L${x} ${y} L${hx(-0.45)} ${hy(-0.45)}`} fill="none" stroke={color} strokeWidth={3} strokeLinecap="round" strokeLinejoin="round" />
          </g>;
        })}
        <circle cx={C} cy={C} r={4} fill="#fff" stroke="#0b1630" strokeWidth={1.5} />
      </svg>
      <dl className="wind-vectors-values">{keys.map(key => { const v = seriesOf(key).value(frame); return <div key={key}><dt><i style={{ background: seriesOf(key).dark }} />{seriesOf(key).label}</dt><dd>{v === null ? <span title="Not reported for this hour">—</span> : <>{v.toFixed(1)}<small> kt</small></>}</dd></div>; })}</dl>
      </div>
      <small className="wind-vectors-note">Where the air pushes an aircraft on 18 · gusts dashed · same choice as the chart</small>
    </>}
  </section>;
}
