import { useEffect, useRef } from 'react';
import L from 'leaflet';
import { windColor } from './WindLayer';
import { formatUtc, windFromVector, type WindFrame } from './data/wind';

// DWD station 01420 (Frankfurt/Main): the single point the airport wind describes.
const STATION = L.latLng(50.0259, 8.5213);

/**
 * Optional map label with the actual wind speed, gust and direction at the airport point.
 * It sits above the wind particle overlay, so it is attached to the map container
 * and follows the station position on pan and zoom.
 */
export default function WindSpeedLayer({ map, frame, enabled, measured }: { map: L.Map | null; frame: WindFrame; enabled: boolean; measured: boolean }) {
  const host = useRef<HTMLDivElement | null>(null);
  useEffect(() => {
    if (!map || !enabled) return;
    const element = document.createElement('div');
    element.className = 'wind-speed-marker';
    element.setAttribute('role', 'status');
    map.getContainer().append(element);
    host.current = element;
    const place = () => { const point = map.latLngToContainerPoint(STATION); element.style.transform = `translate(${point.x}px, ${point.y}px)`; };
    place();
    map.on('move zoom resize viewreset', place);
    return () => { map.off('move zoom resize viewreset', place); element.remove(); host.current = null; };
  }, [map, enabled]);
  useEffect(() => {
    const element = host.current;
    if (!element) return;
    const speed = frame.eastKt === null || frame.northKt === null ? null : Math.hypot(frame.eastKt, frame.northKt);
    if (speed === null) {
      element.setAttribute('aria-label', 'Wind unavailable');
      element.innerHTML = '<span class="wind-speed-dot"></span><div class="wind-speed-card is-missing"><strong>Wind unavailable</strong></div>';
      return;
    }
    const from = Math.round(windFromVector(frame.eastKt!, frame.northKt!)) % 360;
    const [r, g, b] = windColor(speed);
    const gust = frame.gustKt === null ? 'Gusts not reported' : `Gusts ${frame.gustKt.toFixed(0)} kt`;
    const time = `${measured ? 'Measured' : 'Forecast'} · ${formatUtc(frame.validTime)} UTC`;
    element.setAttribute('aria-label', `Wind ${speed.toFixed(1)} knots from ${from} degrees, ${gust}, ${time}`);
    // The arrow points where the air travels: 180° from the reported "from" direction.
    element.innerHTML = `<span class="wind-speed-dot"></span><div class="wind-speed-card" style="--wind-color:rgb(${r},${g},${b})">`
      + `<span class="wind-speed-arrow" style="transform:rotate(${from + 180}deg)">↑</span>`
      + `<span><strong>${speed.toFixed(1)}<small> kt</small></strong>`
      + `<em>${gust} · from ${from}°</em><em>${time}</em></span></div>`;
  }, [frame, enabled, map, measured]);
  return null;
}
