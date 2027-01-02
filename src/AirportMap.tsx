import {forecastWindows,flightReviews} from './data/planning';
import RunwayPlan,{type PlanningControl} from './RunwayPlan';
import { useCallback, useEffect, useMemo, useRef, useState, type CSSProperties, type PointerEvent as ReactPointerEvent } from 'react';
import L from 'leaflet';
import type { FeatureCollection, Geometry } from 'geojson';
import Icon from './Icon';
import {type TrafficControl} from './Traffic';
import WindLayer from './WindLayer';
import WindSpeedLayer from './WindSpeedLayer';
import SnowLayer, { RadarSplit, SnowLegend, useWinter } from './SnowLayer';
import { AircraftPositions, RunwayTimeline, RunwayUseLayer, TrafficPanel, scoped, useAircraft, type Aircraft, type TrafficFilter } from './AirTraffic';
import { ObservationLayer } from './WinterLayers';
import WindForecast from './WindForecast';
import WindVectors from './WindVectors';
import { OperationsLiveRow, useOperationsLive } from './OperationsLive';
import { AirportDirectionLayer } from './AirportDirection';
import { airportDirection, formatUtc, frameAt, runwayPresentation, windFromVector, type WindView } from './data/wind';
import 'leaflet/dist/leaflet.css';

type AirportProperties = { aeroway: string; ref?: string; name?: string; osmUrl: string };
const airportBounds: L.LatLngBoundsExpression = [[49.996,8.505],[50.054,8.595]];
// Airport with all four runways filling the free map area while traffic is shown.
const approachBounds: L.LatLngBoundsExpression = [[49.997,8.495],[50.047,8.59]];
function fitRunway(map: L.Map, bounds: L.LatLngBoundsExpression = airportBounds, left = 100, bottom = 100, right = 540) {
  const size=map.getSize(), compact=size.x<=900;
  map.fitBounds(bounds,{paddingTopLeft:[compact?70:left,90],paddingBottomRight:[compact?40:Math.min(right,size.x*.4),compact?size.y*.56:bottom],maxZoom:15,animate:!window.matchMedia('(prefers-reduced-motion: reduce)').matches,duration:.45});
}
// focus/onFocus are kept for the callers but no longer used: the map shows the whole airport.
export default function AirportMap({onBack,traffic,focus:_focus,onFocus:_onFocus,planning,...view}:WindView&{planning:PlanningControl;onBack:()=>void;traffic:TrafficControl;focus?:'runway18'|'airport';onFocus?:(value:'runway18'|'airport')=>void}) {
  const {dataset,hour}=view;
  const frame=useMemo(()=>frameAt(dataset,hour),[dataset,hour]);
  const presentation=runwayPresentation(frame,view.connectionError);
  const container=useRef<HTMLDivElement>(null), map=useRef<L.Map|null>(null);
  const [mapInstance,setMapInstance]=useState<L.Map|null>(null);
  const runway=useRef<L.GeoJSON|null>(null), boundary=useRef<L.GeoJSON|null>(null),parallel=useRef<L.GeoJSON|null>(null);
  const [showRunway,setShowRunway]=useState(true), [showBoundary,setShowBoundary]=useState(false);
  const [windEnabled,setWindEnabled]=useState(true), [showWindSpeed,setShowWindSpeed]=useState(false), [showSnow,setShowSnow]=useState(false);
  const winter=useWinter(showSnow,dataset.generatedAt);
  const [showTraffic,setShowTraffic]=useState(false),[selectedAircraft,setSelectedAircraft]=useState<string|null>(null);
  const aircraft=useAircraft(showTraffic);
  const [scope,setScope]=useState<'fra'|'all'>('fra'),[filter,setFilter]=useState<TrafficFilter>('all');
  const shownAircraft=useMemo(()=>scoped(aircraft.data,scope),[aircraft.data,scope]);
  const [split,setSplit]=useState(50),[showObs,setShowObs]=useState(false);
  const observations=useWinter(showObs&&!showSnow,dataset.generatedAt);
  const selectAircraft=useCallback((hex:string)=>setSelectedAircraft(current=>current===hex?null:hex),[]);
  const focusAircraft=useCallback((a:Aircraft)=>{setSelectedAircraft(a.hex);map.current?.flyTo([a.latitude,a.longitude],Math.max(map.current.getZoom(),11),{duration:.6});},[]);
  const windBeforeTraffic=useRef(true);
  // The wind overlay tints the whole map; it is switched off while traffic is shown (the button brings it back) and restored afterwards.
  function toggleTraffic(next:boolean){if(next===showTraffic)return;if(next){windBeforeTraffic.current=windEnabled;setWindEnabled(false);}else setWindEnabled(windBeforeTraffic.current);setShowTraffic(next);setSelectedAircraft(null);if(next&&map.current)fitRunway(map.current,approachBounds,430,200,410);}  // room for the traffic panel (left) and the runway timeline (bottom)
  function dragSplit(event:ReactPointerEvent<HTMLDivElement>){
    const host=(event.currentTarget.parentElement as HTMLElement).getBoundingClientRect(),stacked=host.width<=900;
    event.currentTarget.setPointerCapture(event.pointerId);
    const move=(e:PointerEvent)=>setSplit(Math.round(Math.min(78,Math.max(22,stacked?(host.bottom-e.clientY)/host.height*100:(host.right-e.clientX)/host.width*100))));
    const target=event.currentTarget,up=()=>{target.removeEventListener('pointermove',move);target.removeEventListener('pointerup',up);target.removeEventListener('pointercancel',up);};
    target.addEventListener('pointermove',move);target.addEventListener('pointerup',up);target.addEventListener('pointercancel',up);
  }
  const [animated,setAnimated]=useState(()=>!window.matchMedia('(prefers-reduced-motion: reduce)').matches);
  const [status,setStatus]=useState<'loading'|'ready'|'error'>('loading'), [tileError,setTileError]=useState(false);
  const [basemap,setBasemap]=useState<'satellite'|'street'>('satellite'), [showLayers,setShowLayers]=useState(false);
  useEffect(()=>{
    if(!container.current)return;
    const controller=new AbortController();
    const instance=L.map(container.current,{zoomControl:false,zoomSnap:.25,attributionControl:false});map.current=instance;
    L.control.attribution({position:'bottomleft',prefix:false}).addAttribution('&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors').addTo(instance);
    fitRunway(instance);setMapInstance(instance);
    fetch('/data/frankfurt-airport.geojson',{signal:controller.signal}).then(response=>{if(!response.ok)throw new Error('Airport geometry unavailable');return response.json();}).then((data:FeatureCollection<Geometry,AirportProperties>)=>{
      if(controller.signal.aborted)return;
      runway.current=L.geoJSON(data,{filter:f=>f.properties.aeroway==='runway'&&f.properties.ref==='18',style:{color:'#a8b3bd',weight:12,opacity:.9,className:'runway-highlight'},onEachFeature:(feature,layer)=>layer.bindTooltip(String(feature.properties.ref),{permanent:true,direction:'center',className:'runway-label is-selected'})}).addTo(instance);
      parallel.current=L.geoJSON(data,{filter:f=>f.properties.aeroway==='runway'&&f.properties.ref!=='18',style:{color:'#9db8bf',weight:4,opacity:.7}});
      boundary.current=L.geoJSON(data,{filter:f=>f.properties.aeroway==='aerodrome',style:{color:'#f5f5e0',weight:1.5,dashArray:'5 7',fillOpacity:.02}});
      fitRunway(instance);
      setStatus('ready');
    }).catch(error=>{if(error.name!=='AbortError')setStatus('error');});
    const resize=new ResizeObserver(()=>instance.invalidateSize());resize.observe(container.current);
    return()=>{controller.abort();resize.disconnect();instance.remove();map.current=null;runway.current=null;boundary.current=null;parallel.current=null;};
  },[]);
  useEffect(()=>{
    if(!mapInstance)return;setTileError(false);
    const tile=L.tileLayer(basemap==='satellite'?'https://services.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}':'https://tile.openstreetmap.org/{z}/{x}/{y}.png',{maxZoom:19,attribution:basemap==='satellite'?'Imagery &copy; Esri, Vantor, Earthstar Geographics, GIS User Community':''}).on('tileerror',()=>setTileError(true)).addTo(mapInstance);
    return()=>{tile.remove();tile.off();};
  },[mapInstance,basemap]);
  useEffect(()=>{if(!map.current||status!=='ready')return;for(const [layer,enabled]of [[runway.current,showRunway&&!showTraffic],[parallel.current,false],[boundary.current,showBoundary]] as const){if(layer){if(enabled)layer.addTo(map.current);else layer.remove();}}},[showRunway,showBoundary,status,showTraffic]);
  const windows=forecastWindows(dataset,view.now??Date.now()).windows;
  const selectedRisk=windows.find(w=>w.id===planning.selected)??windows.find(w=>w.kind==='restricted')??windows[0]??null;
  const proposedEnds=flightReviews(dataset,planning.board,selectedRisk,view.now??Date.now()).filter(r=>planning.proposals.includes(r.flight.id)&&r.candidate).map(r=>r.candidate).join(',');
  useEffect(()=>{
    if(!mapInstance||!proposedEnds)return;
    const controller=new AbortController();let layer:L.GeoJSON|undefined;
    fetch('/data/frankfurt-airport.geojson',{signal:controller.signal}).then(r=>r.json()).then((data:FeatureCollection<Geometry,AirportProperties>)=>{if(controller.signal.aborted)return;layer=L.geoJSON(data,{filter:f=>f.properties.aeroway==='runway'&&Boolean(f.properties.ref?.includes('C')),style:{color:'#7bb8ff',weight:10,opacity:.9,dashArray:'8 8'}}).bindTooltip(`Draft: ${proposedEnds} · wind suitable · availability unverified`,{permanent:true,direction:'center',className:'runway-label'}).addTo(mapInstance);}).catch(()=>{});
    return()=>{controller.abort();layer?.remove();};
  },[mapInstance,proposedEnds]);
  const speed=frame.eastKt===null||frame.northKt===null?null:Math.hypot(frame.eastKt,frame.northKt);
  const from=speed===null?null:windFromVector(frame.eastKt!,frame.northKt!);
  // Whole-airport focus (Philipp, 14 Dec 2026): one panel with the operating direction, runway 18 and the wind forecast.
  const opsLive=useOperationsLive();
  const forecastDirection=airportDirection(dataset,hour,view.connectionError);
  // Now: the live DFS-reported state (polled every 20 s) replaces the snapshot's, which can be hours old.
  const liveReported=hour===0&&dataset.mode!=='demo'?opsLive.data?.reported?.operating_direction:undefined;
  const direction=liveReported?{...forecastDirection,direction:liveReported,certainty:null}:forecastDirection;
  const odBasis=liveReported?'reported live':view.connectionError?'connection lost':hour===0?'reported':direction.source==='Independent OD model'?'learned model':'weather rule';
  const odChange=direction.direction?dataset.frames.find(f=>Date.parse(f.validTime)>Date.parse(frame.validTime)&&f.operatingDirection&&f.operatingDirection!==direction.direction)??null:null;
  const next=frame.weatherState==='unknown'?undefined:(dataset.planningFrames??dataset.frames).find(point=>Date.parse(point.validTime)>Date.parse(frame.validTime)&&point.weatherState!==frame.weatherState&&point.weatherState!=='unknown');
  useEffect(()=>{
    if(status!=='ready'||!runway.current)return;
    runway.current.setStyle({color:presentation.color,weight:9,opacity:.9});
    runway.current.eachLayer(layer=>{layer.getTooltip()?.getElement()?.style.setProperty('--runway-color',presentation.color);});
    parallel.current?.eachLayer(layer=>{const path=layer as L.Path & {feature?:{properties?:{ref?:string}}};path.setStyle({color:path.feature?.properties?.ref===traffic.runway?'#f3d36d':'#9db8bf',weight:path.feature?.properties?.ref===traffic.runway?11:4});});
  },[status,presentation.color,traffic.runway,showRunway]);
  useEffect(()=>{if(mapInstance&&status==='ready')fitRunway(mapInstance,airportBounds);},[mapInstance,status]);
  return <main className={`map-experience ${basemap}${showSnow?' is-split':''}${showTraffic?' has-traffic':''}`} data-runway-tone={presentation.tone} style={{'--split':`${split}%`} as CSSProperties}>
    <div ref={container} className="map-canvas" aria-label="Interactive Frankfurt Airport runway and aircraft map"/>
    <WindLayer map={mapInstance} dataset={dataset} frame={frame} enabled={windEnabled} animated={animated}/>
    <WindSpeedLayer map={mapInstance} frame={frame} enabled={showWindSpeed} measured={hour===0&&Boolean(dataset.currentObservation)}/>
    <SnowLayer map={mapInstance} data={winter.data} frame={frame} enabled={showSnow} cells={false}/>
    <ObservationLayer map={mapInstance} data={showSnow?winter.data:observations.data} enabled={showObs}/>
    {!showTraffic&&<AirportDirectionLayer map={mapInstance} view={view}/>}
    {!showTraffic&&<WindVectors frame={frame}/>}
    {showTraffic&&<RunwayUseLayer map={mapInstance} events={aircraft.events} now={traffic.now} filter={filter}/>}
    {showTraffic&&<AircraftPositions map={mapInstance} data={shownAircraft} selected={selectedAircraft} onSelect={selectAircraft} now={traffic.now} runways={aircraft.runways} filter={filter}/>}
    <div className="map-vignette"/>
    <button className="glass back-button" onClick={onBack}><Icon name="back" size={19}/>Dashboard</button>
    <div className="map-tools glass" aria-label="Map controls"><button aria-label="Zoom in" onClick={()=>map.current?.zoomIn()}><Icon name="plus"/></button><button aria-label="Zoom out" onClick={()=>map.current?.zoomOut()}><Icon name="minus"/></button><span className="tool-divider"/><button aria-label="Show the airport" onClick={()=>{if(map.current)fitRunway(map.current,showTraffic?approachBounds:airportBounds,showTraffic?430:100,showTraffic?200:100,showTraffic?410:540);}}><Icon name="locate"/></button><span className="tool-divider"/><button aria-label="Wind layer" aria-pressed={windEnabled} className={windEnabled?'tool-active':''} onClick={()=>setWindEnabled(!windEnabled)}><Icon name="wind"/></button><button aria-label="Wind speed label" aria-pressed={showWindSpeed} className={`wind-speed-toggle${showWindSpeed?' tool-active':''}`} onClick={()=>setShowWindSpeed(!showWindSpeed)}>kt</button><button aria-label="Air traffic" aria-pressed={showTraffic} className={showTraffic?'tool-active':''} onClick={()=>toggleTraffic(!showTraffic)}><Icon name="takeoff"/></button><button aria-label="Snow radar and winter service" aria-pressed={showSnow} className={showSnow?'tool-active':''} onClick={()=>setShowSnow(!showSnow)}><Icon name="snow"/></button><button aria-label="Map layers" aria-expanded={showLayers} aria-controls="layer-options" onClick={()=>setShowLayers(!showLayers)}><Icon name="layers"/></button></div>
    <section id="layer-options" className="glass layer-popover" data-open={showLayers} aria-hidden={!showLayers} inert={!showLayers}><div className="popover-heading"><h2>Map layers</h2><button aria-label="Close map layers" onClick={()=>setShowLayers(false)}><Icon name="close" size={17}/></button></div><div className="segmented"><button className={basemap==='satellite'?'is-active':''} aria-pressed={basemap==='satellite'} onClick={()=>setBasemap('satellite')}>Satellite</button><button className={basemap==='street'?'is-active':''} aria-pressed={basemap==='street'} onClick={()=>setBasemap('street')}>Street map</button></div><div className="layer-options"><label>Wind speed & flow<input type="checkbox" checked={windEnabled} onChange={e=>setWindEnabled(e.target.checked)}/></label><label>Wind speed at airport<input type="checkbox" checked={showWindSpeed} onChange={e=>setShowWindSpeed(e.target.checked)}/></label><label>Air traffic (live)<input type="checkbox" checked={showTraffic} onChange={e=>toggleTraffic(e.target.checked)}/></label><label>Observations (METAR · DWD)<input type="checkbox" checked={showObs} onChange={e=>setShowObs(e.target.checked)}/></label><label>Snow radar & winter service<input type="checkbox" checked={showSnow} onChange={e=>setShowSnow(e.target.checked)}/></label><label>Animate wind<input type="checkbox" checked={animated} onChange={e=>setAnimated(e.target.checked)}/></label><label>Runway highlights<input type="checkbox" checked={showRunway} onChange={e=>setShowRunway(e.target.checked)}/></label><label>Airport boundary<input type="checkbox" checked={showBoundary} onChange={e=>setShowBoundary(e.target.checked)}/></label></div><p>{dataset.mode==='demo'?'Synthetic spatial field for design review.':dataset.source} Runway highlight identifies location.</p></section>
    <section className="glass wind-legend" aria-label="Wind layer legend"><div className="wind-legend-heading"><Icon name="wind" size={18}/><strong>Wind speed</strong><span className="wind-mode">{dataset.mode==='demo'?'Demo':'Airport'}</span><span>kt</span></div><div className="wind-scale"/><div className="wind-scale-labels"><span>0</span><span>10</span><span>20</span><span>30</span><span>40+</span></div><p>{speed===null?'Wind unavailable':`${speed.toFixed(1)} kt · from ${Math.round(from!)}°T`}<span>{formatUtc(frame.validTime)} UTC</span></p><small>{windEnabled?'Particles travel with the wind':'Wind layer hidden'}</small></section>
    {showSnow&&<SnowLegend data={winter.data} error={winter.error} frame={frame}/>}
    {showTraffic&&<TrafficPanel board={traffic.preview?null:traffic.board} failed={traffic.failed} data={shownAircraft} error={aircraft.error} events={aircraft.events} scope={scope} onScope={setScope} total={aircraft.data?.aircraft.length} now={traffic.now} selected={selectedAircraft} onSelect={focusAircraft} onClose={()=>toggleTraffic(false)} runways={aircraft.runways} filter={filter} onFilter={setFilter} onPickEvent={selectAircraft}/>}
    {showTraffic&&!showSnow&&<RunwayTimeline events={aircraft.events} now={traffic.now} filter={filter} selected={selectedAircraft} onPick={selectAircraft}/>}
    {showSnow&&<RadarSplit data={winter.data} error={winter.error} validTime={frame.validTime} onClose={()=>setShowSnow(false)}/>}
    {showSnow&&<div className="split-handle" role="separator" aria-orientation="vertical" aria-label="Resize split view" aria-valuemin={22} aria-valuemax={78} aria-valuenow={split} tabIndex={0} onPointerDown={dragSplit} onDoubleClick={()=>setSplit(50)} onKeyDown={e=>{if(e.key==='ArrowLeft'||e.key==='ArrowUp')setSplit(v=>Math.min(78,v+4));if(e.key==='ArrowRight'||e.key==='ArrowDown')setSplit(v=>Math.max(22,v-4));}}><span/></div>}
    <div className="map-inspector primary-inspector">
      <section className="glass airport-panel" aria-label="Frankfurt Airport" data-tone={presentation.tone}>
        <div className="runway-summary-heading"><h1>Frankfurt Airport</h1><div className="source-actions"><span className="demo-badge">{view.connectionError?'Connection lost':dataset.mode==='demo'?'Demo':hour===0&&dataset.currentObservationSource?'DWD · provisional':hour===0?'Live':'Forecast'}</span>{view.onRefresh&&<button className="refresh-data" aria-label="Refresh weather" disabled={view.refreshing} onClick={view.onRefresh}><Icon name="refresh" size={16}/></button>}</div></div>
        <div className="airport-direction-row" aria-label="Operating direction">
          <strong className="od-number">{direction.direction??'—'}</strong>
          <span className="od-text" title={`${direction.basis} · ${direction.source}`}><b>{direction.direction?`Operating direction ${direction.direction}`:'Operating direction unavailable'}</b> · {odBasis}{direction.certainty!=null?` · ${Math.round(direction.certainty*100)} %`:''}</span>
          <span className="od-next"><span>{odChange?`Change to ${odChange.operatingDirection} at ${formatUtc(odChange.validTime)} UTC`:direction.direction?'No change in the forecast':'—'}</span><span className="od-key"><span className="is-departure">↗ dep</span> <span className="is-landing">↘ ldg</span></span></span>
        </div>
        {dataset.mode!=='demo'&&<OperationsLiveRow live={opsLive.data} error={opsLive.error}/>}
        <div className={`rwy18-row runway-status tone-${presentation.tone}`} title={presentation.detail+(hour===0?` ${dataset.currentObservationNote??''}`:'')}>
          <span className="rwy18-pill">18</span>
          <span className="rwy18-text"><span className="rwy18-label"><span className="status-dot"/><span key={presentation.label} className="status-copy">{presentation.label}</span></span><small>{next?`Changes at ${formatUtc(next.validTime)} UTC`:'No change in the forecast'} · {dataset.mode==='demo'?'simulated':'weather only'}</small></span>
          <dl><div><dt><i style={{background:'#338ced'}}/>Tail</dt><dd>{frame.tailwindKt===null?'—':frame.tailwindKt.toFixed(1)}</dd></div><div><dt><i style={{background:'#d28e05'}}/>Gust cross</dt><dd>{frame.gustCrosswindKt===null?'—':frame.gustCrosswindKt.toFixed(1)}</dd></div></dl>
        </div>
        <details className="map-planning"><summary>Restriction windows & flights{planning.proposals.length?` · ${planning.proposals.length} drafts`:""}</summary><RunwayPlan view={view} planning={planning} compact/></details>
        <WindForecast {...view}/>
      </section>
    </div>
    {status==='loading'&&<div className="map-notice glass" role="status">Loading airport runways…</div>}{status==='error'&&<div className="map-notice glass" role="alert">Runway overlay unavailable. Reload to try again.</div>}{tileError&&<div className="map-notice glass" role="status">Some map tiles did not load. <button onClick={()=>setBasemap(basemap==='satellite'?'street':'satellite')}>Try another map</button></div>}
  </main>;
}
