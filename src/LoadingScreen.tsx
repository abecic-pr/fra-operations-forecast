import { useEffect, useState } from 'react';
import './loading.css';

/** One request and what really came of it. `at` is the time stamp of the data, in UTC. */
export type LoadingSource = { name: string; from: string; state: 'waiting' | 'ready' | 'missing'; at?: string | null };
/** What the console asks for, in the order an operator needs it; also shown while its code still loads. */
export const CONSOLE_SOURCES: LoadingSource[] = [
  { name: 'Operating direction', from: 'DFS via UNH', state: 'waiting' }, { name: 'Direction forecast', from: 'DWD, ECMWF', state: 'waiting' },
  { name: 'Weather and runways', from: 'METAR, DWD', state: 'waiting' }, { name: 'Aircraft positions', from: 'ADS-B, adsb.lol', state: 'waiting' },
  { name: 'Taxi routes', from: 'own model', state: 'waiting' }, { name: 'Flight board', from: 'Frankfurt Airport', state: 'waiting' }];
const SLOW_S = 6;

/** Shown until there is something to read. Progress counts answered requests; without `sources` (the light overview) there is a single request and no share to show. */
export default function LoadingScreen({ sources, error = false }: { sources?: LoadingSource[]; error?: boolean }) {
  const [waited, setWaited] = useState(0);
  useEffect(() => { const timer = window.setInterval(() => setWaited(s => s + 1), 1000); return () => window.clearInterval(timer); }, []);
  const answered = sources?.filter(s => s.state !== 'waiting').length ?? 0;
  return <main className={`loading${sources ? '' : ' is-light'}`} aria-busy={!error}>
    <header>Frankfurt EDDF</header>
    <section>
      <div role={error ? 'alert' : 'status'}>
        <h1>{error ? 'Live data not available' : 'Loading live data'}</h1>
        <p>{error ? `The service did not respond. The connection may be down, or the service is restarting.${sources ? ' This page keeps trying.' : ''}` : sources ? `${answered} of ${sources.length} sources answered` : 'Weather, forecast and operating direction'}</p>
      </div>
      {error ? <button onClick={() => window.location.reload()}>Try again</button> : <>
        <div className={`loading-bar${sources ? '' : ' is-open'}`} aria-hidden="true"><i style={sources && { transform: `scaleX(${answered / sources.length})` }}/></div>
        {sources && <ul>{sources.map(s => <li key={s.name} className={`is-${s.state}`}><b>{s.name}</b><span>{s.from}</span><em>{s.state === 'waiting' ? 'waiting' : s.state === 'missing' ? 'not available' : s.at ? `${new Date(s.at).toISOString().slice(11, 16)} UTC` : 'ready'}</em></li>)}</ul>}
        <p className="loading-note">{waited >= SLOW_S ? `${waited} s so far. After a quiet period it can take up to 90\u00a0s.` : ''}</p>
      </>}
    </section>
  </main>;
}
