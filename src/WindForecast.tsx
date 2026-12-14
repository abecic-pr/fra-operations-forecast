import { useEffect, useRef, useState } from 'react';
import Icon from './Icon';
import { comparisonPairs, formatUtc, frameAt, type WindView } from './data/wind';
import { ALL_SERIES, WIND_SERIES, axisMax, limitsFor, seriesOf, ticks, toggleSeries, type WindSeriesKey } from './data/windSeries';

const STORE = 'fra.windSeries';
function storedSeries(): WindSeriesKey[] { try { const v = JSON.parse(localStorage.getItem(STORE) ?? '[]'); const keys = Array.isArray(v) ? ALL_SERIES.filter(k => v.includes(k)) : []; return keys.length ? keys : ['tailwind']; } catch { return ['tailwind']; } }

type PlotPoint = { time: number; value: number; resolution?:number };
function segments(points: PlotPoint[], maxGap: number) {
  const result: PlotPoint[][]=[];
  points.forEach(point=>{const last=result.at(-1);if(!last||point.time-last.at(-1)!.time>Math.min(maxGap,Math.min(point.resolution??60,last.at(-1)!.resolution??60)*60000*1.1))result.push([point]);else last.push(point);});
  return result;
}
export default function WindForecast({dataset,hour,horizon,playing,onHour,onHorizon,onPlaying,now=Date.now(),connectionError,hideHorizon=false}:WindView&{hideHorizon?:boolean}) {
  const chartContainer=useRef<HTMLDivElement>(null);
  const [size,setSize]=useState({width:360,height:260});
  const [selected,setSelectedState]=useState<WindSeriesKey[]>(storedSeries), [hover,setHover]=useState<number|null>(null);
  const setSelected=(keys:WindSeriesKey[])=>{setSelectedState(keys);try{localStorage.setItem(STORE,JSON.stringify(keys));}catch{/* private mode */}};
  useEffect(()=>{if(!chartContainer.current)return;const observer=new ResizeObserver(([entry])=>{const{width,height}=entry.contentRect;if(width>0&&height>0)setSize({width,height});});observer.observe(chartContainer.current);return()=>observer.disconnect();},[]);
  const frame=frameAt(dataset,hour), origin=Date.parse(dataset.generatedAt), start=origin-6*3600000, end=origin+horizon*3600000;
  const observations=(dataset.observations??[]).filter(p=>Date.parse(p.validTime)>=start&&Date.parse(p.validTime)<=Math.min(now,end));
  const historical=new Map<number, {time:number;value:number;issued:number}>();
  for(const point of dataset.issuedForecasts??[]){const time=Date.parse(point.validTime),issued=Date.parse(point.issuedAt);if(time>=start&&time<=now&&issued<time&&(!historical.has(time)||historical.get(time)!.issued<issued))historical.set(time,{time,value:point.tailwindKt,issued});}
  const future=(dataset.planningFrames??dataset.frames).filter(p=>Date.parse(p.validTime)>now&&Date.parse(p.validTime)<=end);
  // Past issued forecasts and measurements exist for tailwind only; the other quantities start at now.
  const plotted=selected.map(key=>{const series=seriesOf(key);const points:PlotPoint[]=[...(key==='tailwind'?historical.values():[]),...future.flatMap(p=>{const value=series.value(p);return value===null?[]:[{time:Date.parse(p.validTime),value,resolution:p.resolutionMinutes}];})].sort((a,b)=>a.time-b.time);return {series,points};});
  const showMeasured=selected.includes('tailwind'), single=plotted.length===1?plotted[0]:null;
  const measuredPoints=showMeasured?observations.map(p=>({time:Date.parse(p.validTime),value:p.tailwindKt})):[];
  const limits=limitsFor(selected);
  const pairs=comparisonPairs(observations,dataset.issuedForecasts??[],now),mae=pairs.length?pairs.reduce((sum,p)=>sum+Math.abs(p.error),0)/pairs.length:null;
  const max=axisMax([...plotted.flatMap(p=>p.points.map(q=>q.value)),...measuredPoints.map(p=>p.value)],limits.map(l=>l.kt));
  const {width,height}=size,left=28,right=10,top=30,bottom=28;
  const x=(time:number)=>left+(time-start)/(end-start)*(width-left-right),y=(value:number)=>height-bottom-value/max*(height-top-bottom);
  const line=(points:PlotPoint[])=>points.map(p=>`${x(p.time)},${y(p.value)}`).join(' ');
  const latest=observations.at(-1);
  const readTime=hover??origin+hour*3600000, readHour=(readTime-origin)/3600000, readFrame=readHour>=0?frameAt(dataset,Math.min(horizon,readHour)):null;
  const readout=plotted.map(({series})=>({series,value:readFrame?series.value(readFrame):null}));
  const primary=seriesOf(selected.includes('tailwind')?'tailwind':selected[0]), primaryValue=primary.value(frame);
  const title=single?`${single.series.label} forecast`:'Wind forecast';
  const timeAt=(clientX:number,svg:SVGSVGElement)=>{const rect=svg.getBoundingClientRect();const position=(clientX-rect.left)/rect.width*width;return start+(position-left)/(width-left-right)*(end-start);};
  return <section className="glass forecast-panel" aria-label="Runway 18 wind forecast">
    <div className="panel-heading"><h2>{title}</h2><Icon name="wind" size={21}/></div>
    {!hideHorizon&&<div className="forecast-toolbar"><div className="segmented" aria-label="Forecast horizon">{[6,12,24,48].map(value=><button key={value} aria-pressed={horizon===value} className={horizon===value?'is-active':''} onClick={()=>onHorizon(value)}>{value} hours</button>)}</div></div>}
    <div className="series-picker" role="group" aria-label="Wind quantities shown, runway 18">
      <button className={selected.length===WIND_SERIES.length?'is-active':''} aria-pressed={selected.length===WIND_SERIES.length} onClick={()=>setSelected(selected.length===WIND_SERIES.length?['tailwind']:ALL_SERIES)}>All</button>
      {WIND_SERIES.map(s=><button key={s.key} className={selected.includes(s.key)?'is-active':''} aria-pressed={selected.includes(s.key)} onClick={()=>setSelected(toggleSeries(selected,s.key))}><i style={{background:s.dark}}/>{s.label}</button>)}
    </div>
    <div className="chart-key">{single?<span><i style={{background:single.series.dark}}/>Forecast</span>:null}{showMeasured&&<span><i className="measured-key"/>Measured tailwind <small>provisional</small></span>}<span className="chart-unit">kt · RWY 18</span></div>
    <div className="chart-container" ref={chartContainer}>
      <svg key={horizon} className="wind-chart" viewBox={`0 0 ${width} ${height}`} role="img" aria-label={`Runway 18 ${selected.map(k=>seriesOf(k).label.toLowerCase()).join(', ')} forecast${showMeasured?` and ${observations.length} checked provisional measured tailwind values in green`:''}; current time ${formatUtc(new Date(now).toISOString())} UTC`}>
        <defs><linearGradient id="wind-fill" x1="0" y1="0" x2="0" y2="1"><stop stopColor={single?.series.dark??'#55a7ff'} stopOpacity=".2"/><stop offset="1" stopColor={single?.series.dark??'#55a7ff'} stopOpacity="0"/></linearGradient>{single?.series.limit&&<clipPath id="above-limit"><rect x={left} y={top} width={width-left-right} height={Math.max(0,y(single.series.limit.kt)-top)}/></clipPath>}</defs>
        {limits.map(l=><rect key={l.kt} x={left} y={y(l.kt)} width={width-left-right} height={y(l.kt-4)-y(l.kt)} fill="#e4bd58" fillOpacity=".1"/>)}
        {ticks(max).map(value=><g key={value}><line x1={left} x2={width-right} y1={y(value)} y2={y(value)} className="chart-grid"/><text x={left-7} y={y(value)+3} textAnchor="end">{value}</text></g>)}
        {[0,.25,.5,.75,1].map(ratio=>{const time=start+ratio*(end-start);return <text key={ratio} x={x(time)} y={height-7} textAnchor={ratio===0?'start':ratio===1?'end':'middle'}>{formatUtc(new Date(time).toISOString())}</text>;})}
        {limits.map(l=><g key={l.kt}><line x1={left} x2={width-right} y1={y(l.kt)} y2={y(l.kt)} className="limit-line"/><text x={width-right} y={y(l.kt)-7} textAnchor="end" className="limit-label">{l.label}</text></g>)}
        {plotted.map(({series,points})=><g key={series.key}>{segments(points,90*60000).map((part,i)=>{const area=`M ${x(part[0].time)} ${y(0)} L ${line(part).replaceAll(' ',' L ')} L ${x(part.at(-1)!.time)} ${y(0)} Z`;return <g key={i}>{single&&<><path d={area} fill="url(#wind-fill)"/>{series.limit&&<path d={area} fill="#ff6b5d" fillOpacity=".18" clipPath="url(#above-limit)"/>}</>}<polyline points={line(part)} className="wind-line" style={{stroke:series.dark,strokeWidth:single?2.5:2}}/></g>;})}</g>)}
        {segments(measuredPoints,20*60000).map((points,i)=><polyline key={i} points={line(points)} className="measured-line"/>)}
        {measuredPoints.map(point=><circle key={point.time} cx={x(point.time)} cy={y(point.value)} r="2" className="measured-point"><title>{formatUtc(new Date(point.time).toISOString())} UTC · {point.value.toFixed(1)} kt measured · DWD 01420 provisional</title></circle>)}
        {now>=start&&now<=end&&<g aria-label={`Current time ${formatUtc(new Date(now).toISOString())} UTC`}><line x1={x(now)} x2={x(now)} y1={top-5} y2={height-bottom} className="now-line"/><text x={Math.max(left+42,Math.min(width-right-42,x(now)))} y={14} textAnchor="middle" className="now-label">Now {formatUtc(new Date(now).toISOString())}</text></g>}
        {(hover!==null||hour>0)&&readTime>=start&&readTime<=end&&<g><line x1={x(readTime)} x2={x(readTime)} y1={top} y2={height-bottom} className="hover-line"/>{readout.map(r=>r.value===null?null:<circle key={r.series.key} cx={x(readTime)} cy={y(r.value)} r="4" fill={r.series.dark} stroke="#34413f" strokeWidth="2"/>)}</g>}
        <rect x={left} y={top} width={width-left-right} height={height-top-bottom} fill="transparent" style={{cursor:'crosshair'}} onMouseMove={event=>setHover(Math.max(start,Math.min(end,timeAt(event.clientX,event.currentTarget.ownerSVGElement!))))} onMouseLeave={()=>setHover(null)} onClick={event=>{const chosen=(timeAt(event.clientX,event.currentTarget.ownerSVGElement!)-origin)/3600000;if(chosen>=0){onPlaying(false);onHour(Math.max(0,Math.min(horizon,Math.round(chosen*4)/4)));}}}/>
      </svg>
    </div>
    <div className="series-readout" aria-live="polite"><span className="series-readout-time">{formatUtc(new Date(readTime).toISOString())} UTC</span>{readout.map(r=><span key={r.series.key}><i style={{background:r.series.dark}}/>{r.series.label} <b>{r.value===null?'—':r.value.toFixed(1)}</b></span>)}</div>
    <div className="comparison-status"><span className="live-clock">{formatUtc(new Date(now).toISOString())} UTC</span><span>{mae===null?'Awaiting forecast matches':`MAE ${mae.toFixed(1)} kt · ${pairs.length} matches`}</span></div>
    <div className="forecast-timeline"><button className="play-forecast" aria-label={playing?'Pause forecast':'Play forecast'} onClick={()=>onPlaying(!playing)}><span key={String(playing)} className="control-glyph"><Icon name={playing?'pause':'play'} size={16}/></span></button><div className="timeline-content"><label htmlFor="forecast-time">{hour===0?'Latest reading':`+${Number(hour.toFixed(2))}h`}<span>{formatUtc(frame.validTime)} UTC</span></label><input id="forecast-time" aria-label="Forecast time" type="range" min="0" max={horizon} step="0.25" value={hour} onChange={event=>{onPlaying(false);onHour(Number(event.target.value));}}/></div><output className="timeline-value" title={primary.label}>{primaryValue===null?'—':primaryValue.toFixed(1)}<small> kt</small></output></div>
    <div className="chart-footer"><span>{connectionError?'Connection lost · showing last received data':latest?`DWD 01420 · measured ${formatUtc(latest.validTime)} UTC`:'No checked measurements available'}</span><span>{latest?'Provisional':'UTC'}</span></div>
  </section>;
}
