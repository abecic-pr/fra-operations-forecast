import { useEffect, useReducer, useRef } from 'react';
import { Airport3DEngine } from './airport3d/engine';
import './airport3d/airport3d.css';

type Chip = { label: string; on: boolean; pick: () => void };
const Chips = ({ items }: { items: Chip[] }) => <div className="fra3d-chips">{items.map(c => <button key={c.label} className={c.on ? 'chip on' : 'chip'} aria-pressed={c.on} onClick={c.pick}>{c.label}</button>)}</div>;

// Experimental 3D airport: terrain, buildings, terrain-following wind and ICON-D2 precipitation and clouds.
// Forecast snapshot from scripts/airport3d; not live and not for operational decisions.
export default function Airport3D({ onBack }: { onBack: () => void }) {
  const host = useRef<HTMLDivElement>(null);
  const engine = useRef<Airport3DEngine | null>(null);
  const [, redraw] = useReducer((n: number) => n + 1, 0);
  if (!engine.current) engine.current = new Airport3DEngine();
  useEffect(() => {
    if (!engine.current) engine.current = new Airport3DEngine(); // StrictMode mounts twice
    const e = engine.current; e.host = host.current; e.onChange = redraw; e.componentDidMount(); redraw();
    return () => { e.onChange = null; e.componentWillUnmount(); engine.current = null; };
  }, []);
  const v = engine.current.renderVals();
  return <main className="fra3d" ref={host}>
    <canvas aria-label="3D model of Frankfurt Airport with terrain and wind flow. Drag to rotate, shift-drag to pan, scroll to zoom." role="img"/>
    <div className="fra3d-labels" aria-hidden="true"/>
    {v.showLoading && <div className="fra3d-loading"><div className="glass">{v.loadingText}</div></div>}

    <section className="fra3d-panel glass fra3d-left" aria-label="View">
      <button className="fra3d-back" onClick={onBack}>← Overview</button>
      <div className="fra3d-title"><h1>Frankfurt Airport · 3D</h1><span className="fra3d-badge">Experimental</span></div>
      <p className="fra3d-text">Real terrain with {v.bldCount} buildings and satellite image. Wind at four heights, precipitation and cloud ceiling from the DWD model ICON-D2; the wind is fitted to the terrain with WindNinja. Drag to rotate, scroll to zoom.</p>
      <div className="fra3d-group"><span>Wind field</span><Chips items={v.fields}/><small>{v.fieldNote}</small></div>
      <div className="fra3d-group"><span>Weather</span><Chips items={v.wxLayers}/></div>
      <div className="fra3d-group"><span>Height above ground</span><Chips items={v.levels}/></div>
      <div className="fra3d-group">
        <div className="fra3d-row"><label htmlFor="fra3d-hour">Time</label><strong>{v.timeLabel}</strong></div>
        <input id="fra3d-hour" type="range" min={0} max={v.hourMax} step={1} value={v.hour} onChange={v.onHour} aria-valuetext={v.timeLabel}/>
        <div className="fra3d-row fra3d-dim"><span>{v.timeFirst}</span><span>{v.timeLast}</span></div>
      </div>
      <div className="fra3d-pair">
        <div className="fra3d-group"><span>Exaggeration</span><Chips items={v.exags}/></div>
        <div className="fra3d-group"><span>Image</span><Chips items={v.looks}/></div>
      </div>
      <div className="fra3d-group"><span>View</span><Chips items={v.views}/></div>
    </section>

    <section className="fra3d-panel glass fra3d-right" aria-label="Wind profile at the airport">
      <div className="fra3d-head"><h2>Wind profile at the airport</h2><span>{v.profileTime}</span></div>
      <div role="table" aria-label="Wind by height" className="fra3d-profile">
        {v.profile.map((p: any) => <div role="row" key={p.h} style={{ background: p.bg }}>
          <span role="cell">{p.h}</span>
          <span role="cell" aria-label={p.dirText}><svg width="22" height="22" viewBox="-11 -11 22 22" aria-hidden="true" style={{ transform: p.rotT }}><path d="M0 -8 L5 4 L0 1.5 L-5 4 Z" fill={p.color}/></svg></span>
          <span role="cell" className="fra3d-bar"><span style={{ width: p.pct, background: p.color }}/></span>
          <span role="cell" className="fra3d-num"><strong>{p.kt}</strong><span> kt · {p.from}</span></span>
        </div>)}
      </div>
      <p className="fra3d-text">{v.shearText}</p>
      {v.hasWx && <div className="fra3d-wx">
        <div className="fra3d-head"><h3>Weather at the airport</h3><span>ICON-D2 forecast</span></div>
        <div role="table" aria-label="Weather at the airport" className="fra3d-wxrows">
          {v.wxRows.map((r: any) => <div role="row" key={r.k}><span role="cell">{r.k}</span><span role="cell"><strong>{r.v}</strong><span>{r.u}</span></span></div>)}
        </div>
        <div className="fra3d-group">
          <div className="fra3d-row fra3d-dim"><span>Precipitation per hour</span><span>{v.pMaxText}</span></div>
          <div role="group" aria-label="Precipitation per hour; bars select the hour" className="fra3d-bars">
            {v.pBars.map((b: any) => <button key={b.tip} title={b.tip} aria-label={b.tip} onClick={b.pick} style={{ background: b.bg, boxShadow: b.ring }}>
              <span style={{ height: b.hs, background: '#e3edf2', borderRadius: '2px 2px 0 0' }}/><span style={{ height: b.hr, background: '#4f9fd0', borderRadius: b.rr }}/>
            </button>)}
          </div>
          <div className="fra3d-row fra3d-dim"><span>{v.pFirst}</span><span className="fra3d-keys"><span><i style={{ background: '#4f9fd0' }}/>Rain</span><span><i style={{ background: '#e3edf2' }}/>Snow</span></span><span>{v.pLast}</span></div>
        </div>
      </div>}
      <details className="fra3d-sources">
        <summary>Sources and limits</summary>
        <p>Heights: Copernicus DEM GLO-30, 30 m grid, surface including forest and buildings (© DLR e.V. 2010–2014 and © Airbus Defence and Space GmbH 2014–2018, provided under COPERNICUS by the EU and ESA; imagery 2011–2015). Image: Esri World Imagery. Runways: OpenStreetMap. {v.bldSource} {v.wxSource} Terrain wind: WindNinja (US Forest Service, mass-conserving, 150 m grid), driven per hour and height by the ICON-D2 average.</p>
        <p>Experimental, not for operational decisions. This is a fixed forecast snapshot, not updated live. WindNinja runs without buildings, thermals or fronts and with one vegetation class (forest) for the whole area; particles follow the terrain at a fixed height. {v.bldLimits} WindNinja runs on the terrain model without forest and buildings (Terrain Tiles, 60 m). Falling precipitation and cloud patches illustrate the model values; speed and cloud shapes are not to scale.</p>
      </details>
    </section>

    <section className="fra3d-panel glass fra3d-legend" aria-label="Wind speed legend">
      <div className="fra3d-row"><strong>Wind speed</strong><span className="fra3d-dim">kt</span></div>
      <div className="fra3d-ramp"/>
      <div className="fra3d-row fra3d-ticks"><span>0</span><span>10</span><span>20</span><span>30</span><span>40+</span></div>
      <p>Particles in time-lapse (×600) · heights {v.exagText}</p>
      <p>Blue streaks rain, white dots snow, light sheet cloud ceiling</p>
    </section>
  </main>;
}
