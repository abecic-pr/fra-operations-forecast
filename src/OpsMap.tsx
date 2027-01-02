import { useEffect, useMemo, useRef, useState } from 'react';
import L from 'leaflet';
import 'leaflet/dist/leaflet.css';
import { advanced, type Aircraft } from './AirTraffic';
import { toLine, type TaxiRoute, type Taxiways } from './data/ground';
import { BLUE, MUTED, PLANE, RED, TEXT, altitude, fx, ident, runwayInfo, type Geometry, type Sample, type Selection } from './opsShared';

export type RouteLine = { hex: string; runway: string; route: TaxiRoute; label: string; on: boolean };
export type Focus = { hex: string; n: number } | null;
type Props = { kind: 'ground' | 'air'; geometry: Geometry | null; sample: Sample | null; aircraft: Aircraft[]; qnh: number | null; now: number; selection: Selection; onSelect: (s: Selection) => void; focus: Focus; track: [number, number, number][];
  taxiways?: Taxiways | null; routes?: RouteLine[]; layersOn?: boolean; children?: React.ReactNode };
const LAYERS = [['taxiways', 'Taxiways'], ['stands', 'Stands'], ['routes', 'Predicted routes']] as const;

/** Satellite map of the console. Ground: runways, taxiways and predicted routes. Air: the area up to about 25 NM. */
export default function OpsMap({ kind, geometry, sample, aircraft, qnh, now, selection, onSelect, focus, track, taxiways = null, routes = [], layersOn = false, children }: Props) {
  const host = useRef<HTMLDivElement>(null), [map, setMap] = useState<L.Map | null>(null), [tileError, setTileError] = useState(false), [moved, setMoved] = useState(false), [zoomed, setZoomed] = useState(13);
  const [layers, setLayers] = useState({ taxiways: layersOn, stands: false, routes: true });
  const planes = useRef(new Map<string, { marker: L.Marker; key: string }>()), select = useRef(onSelect), latest = useRef(aircraft), auto = useRef(true);
  select.current = onSelect; latest.current = aircraft;
  const bounds = useMemo(() => geometry ? L.latLngBounds(geometry.runways.flatMap(r => r.line)) : null, [geometry]);
  const home = () => { if (!map || !bounds) return; auto.current = true; if (kind === 'ground') map.fitBounds(bounds, { paddingTopLeft: [70, 60], paddingBottomRight: [layersOn ? 90 : 150, 40], animate: false }); else map.fitBounds(L.latLng(50.0333, 8.5706).toBounds(64_000), { animate: false }); setMoved(false); };
  useEffect(() => {
    if (!host.current) return;
    const instance = L.map(host.current, { zoomControl: false, zoomSnap: .25, minZoom: 8, attributionControl: false }).setView([50.035, 8.55], 13);
    L.control.attribution({ prefix: false }).addTo(instance);
    L.tileLayer('https://services.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}', { maxZoom: 18, attribution: 'Imagery © Esri, Vantor, Earthstar Geographics · © OpenStreetMap · adsb.lol' }).on('tileerror', () => setTileError(true)).on('tileload', () => setTileError(false)).addTo(instance);
    for (const [name, z] of [['taxiways', 350], ['routes', 420]] as const) { const pane = instance.createPane(name); pane.style.zIndex = String(z); pane.style.pointerEvents = 'none'; }
    const touched = () => { auto.current = false; setMoved(true); }, element = host.current;
    instance.on('dragstart', touched).on('zoomend', () => setZoomed(instance.getZoom()));
    element.addEventListener('wheel', touched, { passive: true });
    const observer = new ResizeObserver(() => instance.invalidateSize({ animate: false })); observer.observe(element);
    setMap(instance);
    return () => { observer.disconnect(); element.removeEventListener('wheel', touched); planes.current.clear(); instance.remove(); setMap(null); };
  }, []);
  useEffect(() => { if (!map || !bounds) return; home(); const again = () => { if (auto.current) home(); }; map.on('resize', again); return () => { map.off('resize', again); }; }, [map, bounds]);

  const od = sample?.od ?? null, state18 = sample?.r18, state = od === '07' ? sample?.s07 : sample?.s25, chosen = selection?.kind === 'runway' ? selection.id : null, named = kind === 'ground' || zoomed >= 12;
  useEffect(() => {
    if (!map || !geometry || !sample) return;
    const group = L.layerGroup().addTo(map);
    for (const { ref, line } of geometry.runways) {
      const info = runwayInfo(ref, sample), known = ref === '18' || !!od, bad = info.state === 'not_usable', color = bad ? RED : chosen === ref ? BLUE : TEXT;
      const ends = [line[0], line[line.length - 1]], along = (p: [number, number]) => ref === '18' ? -p[0] : od === '07' ? p[1] : -p[1];
      const [from, to] = along(ends[0]) < along(ends[1]) ? ends : [ends[1], ends[0]], pick = () => select.current({ kind: 'runway', id: ref });
      L.polyline([from, to], { color, weight: 2.5, opacity: 1 }).on('click', pick).addTo(group);
      if (known) {
        const angle = Math.atan2((to[1] - from[1]) * Math.cos(from[0] * Math.PI / 180), to[0] - from[0]) * 180 / Math.PI, size = named ? 16 : 10;
        L.marker(to, { interactive: false, keyboard: false, icon: L.divIcon({ className: '', iconSize: [size, size], iconAnchor: [size / 2, size / 2], html: `<svg width="${size}" height="${size}" viewBox="-8 -8 16 16" style="overflow:visible;transform:rotate(${angle}deg)"><path d="M-6 7L0 0L6 7" fill="none" stroke="${color}" stroke-width="2.5"/></svg>` }) }).addTo(group);
      }
      if (!named) continue;
      const side = ref === '18' ? 'top' : od === '07' ? 'left' : 'right', use = bad ? 'not usable' : info.landing ? 'Landing' : 'Departure';
      L.marker(from, { keyboard: true, title: `Runway ${ref}`, zIndexOffset: 500, icon: L.divIcon({ className: `ops-label is-${side}`, iconSize: [0, 0], html: `<span style="color:${color}"><b>${info.end}</b>${known ? ` ${use}` : ''}</span>` }) }).on('click', pick).addTo(group);
    }
    return () => { group.remove(); };
  }, [map, geometry, od, state18, state, chosen, named]);

  // taxiways and stands from OpenStreetMap
  const detail = zoomed >= 15.5 ? 2 : zoomed >= 13.25 ? 1 : 0;
  useEffect(() => {
    if (!map || !taxiways || (!layers.taxiways && !layers.stands)) return;
    const group = L.layerGroup().addTo(map), renderer = L.canvas({ pane: 'taxiways', padding: .3 });
    const text = (at: [number, number], value: string, name: string) => { const span = document.createElement('span'); span.textContent = value; L.marker(at, { interactive: false, keyboard: false, icon: L.divIcon({ className: name, iconSize: [0, 0], html: span }) }).addTo(group); };
    if (layers.taxiways) {
      const longest = new Map<string, { n: number; at: [number, number] }>();
      for (const [ref, line] of taxiways.taxiways) {
        L.polyline(line, { renderer, pane: 'taxiways', interactive: false, color: '#c9d2dc', weight: detail === 2 ? 3 : 1.5, opacity: .6 }).addTo(group);
        const n = map.distance(line[0], line[line.length - 1]);
        if (ref && (ref.length === 1 ? detail > 0 : detail === 2) && n > (longest.get(ref)?.n ?? 0)) longest.set(ref, { n, at: line[line.length >> 1] });
      }
      for (const [ref, { at }] of longest) text(at, ref, 'ops-taxiway');
    }
    if (layers.stands) for (const [name, lat, lon] of taxiways.stands) { if (detail === 2) text([lat, lon], name, 'ops-stand'); else L.circleMarker([lat, lon], { renderer, pane: 'taxiways', interactive: false, radius: 2, stroke: false, fillColor: TEXT, fillOpacity: .9 }).addTo(group); }
    return () => { group.remove(); renderer.remove(); };
  }, [map, taxiways, layers.taxiways, layers.stands, detail]);

  // predicted routes (dotted) and the received track of the selected aircraft (solid; dashed over reception gaps)
  const shown = layers.routes ? routes : [], routeKey = shown.map(r => `${r.hex}${r.runway}${r.on}${r.label}${r.route.length_m}`).join('|') + shown.map(r => { const a = aircraft.find(x => x.hex === r.hex); return a ? `${a.latitude},${a.longitude}` : ''; }).join('|');
  useEffect(() => {
    if (!map || !shown.length) return;
    const group = L.layerGroup().addTo(map);
    for (const r of shown) {
      const a = latest.current.find(x => x.hex === r.hex);
      if (!a) continue;
      const { d, end } = toLine(a.latitude, a.longitude, r.route.path), line: [number, number][] = d < 150 ? [[a.latitude, a.longitude], ...r.route.path.slice(end)] : r.route.path;
      L.polyline(line, { pane: 'routes', interactive: false, color: r.on ? '#5b9cf5' : '#a9cbff', weight: r.on ? 4 : 3, opacity: 1, dashArray: '0 7', lineCap: 'round' }).addTo(group);
      if (r.on) { const span = document.createElement('span'); span.textContent = r.label; L.marker(line[line.length - 1], { interactive: false, keyboard: false, zIndexOffset: 2000, icon: L.divIcon({ className: `ops-goal${r.runway === '07C' || map.latLngToContainerPoint(line[line.length - 1]).x < 220 ? ' is-right' : r.runway === '18' ? ' is-below' : ''}`, iconSize: [0, 0], html: span }) }).addTo(group); }
    }
    return () => { group.remove(); };
  }, [map, routeKey]);
  const trackKey = `${track.length}|${track[track.length - 1]?.[0] ?? ''}`;
  useEffect(() => {
    if (!map || track.length < 2) return;
    const group = L.layerGroup().addTo(map);
    for (let i = 1; i < track.length; i++) L.polyline([[track[i - 1][1], track[i - 1][2]], [track[i][1], track[i][2]]], { pane: 'routes', interactive: false, color: BLUE, weight: 2.5, dashArray: track[i][0] - track[i - 1][0] > 45_000 ? '8 6' : undefined }).addTo(group);
    return () => { group.remove(); };
  }, [map, trackKey, selection]);

  useEffect(() => {
    if (!map) return;
    const seen = new Set<string>();
    for (const a of aircraft) {
      seen.add(a.hex);
      const on = selection?.kind === 'aircraft' && selection.id === a.hex, old = planes.current.get(a.hex), stands = a.on_ground && (a.ground_speed_kt ?? 0) < 3, late = a.on_ground && now - Date.parse(a.observed_at) > 45_000;
      const at = advanced(a, now), color = on ? BLUE : stands ? MUTED : TEXT, key = `${Math.round(a.track_deg ?? 0)}|${ident(a)}|${a.on_ground ? '' : altitude(a, qnh)}|${color}|${late}`;
      const icon = () => { const element = document.createElement('span'); element.style.color = color; if (late) element.style.opacity = '.55'; element.innerHTML = `<svg width="20" height="20" viewBox="-12 -12 24 24" style="transform:rotate(${Number(a.track_deg ?? 0)}deg)"><path d="${PLANE}" fill="currentColor" stroke="#0d0f11" stroke-width="1.4"/></svg>`; const label = document.createElement('i'); label.textContent = `${ident(a)}${a.on_ground ? '' : ` ${altitude(a, qnh)}`}`; element.append(label); return L.divIcon({ className: 'ops-plane', iconSize: [20, 20], iconAnchor: [10, 10], html: element }); };
      if (old) { old.marker.setLatLng(at); if (old.key !== key) { old.marker.setIcon(icon()); old.key = key; } }
      else planes.current.set(a.hex, { key, marker: L.marker(at, { icon: icon(), title: ident(a), zIndexOffset: 1000 }).on('click', () => select.current({ kind: 'aircraft', id: a.hex })).addTo(map) });
    }
    for (const [hex, item] of planes.current) if (!seen.has(hex)) { item.marker.remove(); planes.current.delete(hex); }
  }, [map, aircraft, qnh, now, selection]);

  useEffect(() => { // a list selection moves the map only if needed: closer on the ground, into view in the air
    const a = focus && latest.current.find(x => x.hex === focus.hex);
    if (!map || !a || a.on_ground !== (kind === 'ground')) return;
    const at = advanced(a, Date.now());
    if (kind === 'air' ? map.getBounds().pad(-.05).contains(at) : !layersOn && map.getBounds().contains(at)) return;
    auto.current = false; setMoved(true); map.setView(at, kind === 'ground' ? Math.max(map.getZoom(), 14.25) : map.getZoom(), { animate: true });
  }, [map, focus]);

  const zoom = (by: number) => { auto.current = false; setMoved(true); map?.setZoom(map.getZoom() + by); };
  return <section className="ops-map" aria-label={kind === 'ground' ? 'Ground map' : 'Air map'}>
    <div ref={host} className="ops-map-host"/>
    {kind === 'air' && sample && sample.wd !== null && <div className="ops-wind"><svg width="20" height="20" viewBox="-10 -10 20 20" aria-hidden="true" style={{ transform: `rotate(${sample.wd}deg)` }}><path d="M0 -8V8M-4 3L0 8L4 3" fill="none" stroke="currentColor" strokeWidth="1.6"/></svg>Wind {fx(sample.wd)}° {fx(sample.ws)} kt</div>}
    {kind === 'ground' && <div className="ops-layers" role="group" aria-label="Map layers">{LAYERS.map(([id, label]) => <button key={id} aria-pressed={layers[id]} onClick={() => setLayers(v => ({ ...v, [id]: !v[id] }))}><span/>{label}</button>)}</div>}
    <div className="ops-zoom"><button aria-label="Zoom in" onClick={() => zoom(1)}>+</button><button aria-label="Zoom out" onClick={() => zoom(-1)}>−</button>
      {moved && <button aria-label="Reset the map" title="Reset the map" onClick={home}><svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true"><path d="M1 5V1h4M9 1h4v4M13 9v4H9M5 13H1V9" fill="none" stroke="currentColor" strokeWidth="1.5"/></svg></button>}</div>
    {tileError && <p className="ops-map-note">Satellite image not loading</p>}
    {children}
  </section>;
}
