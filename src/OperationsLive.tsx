import { useEffect, useState } from 'react';
import { formatUtc } from './data/wind';

// /api/operations-live (operations-live-0.1): DFS-reported direction (via UNH) next to the direction
// seen in ADS-B runway movements. The two stay separate; neither is inferred from the other.
export type OperationsLive = {
  generated_at: string;
  reported: null | { operating_direction: '07' | '25'; since: string; observed_at: string; source: string; url: string; status: 'live' | 'stale' };
  reported_error: string | null;
  observed: { direction: '07' | '25' | null; status: 'observed' | 'mixed' | 'too_few_movements' | 'adsb_unavailable'; counts: { '07': number; '25': number }; movements: number; window_minutes: number; events_since: string | null };
  agreement: 'agree' | 'differ' | 'unknown';
  limitations: string[];
};

export function useOperationsLive(intervalMs = 20000) {
  const [data, setData] = useState<OperationsLive | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    const controller = new AbortController(); let stop = false, busy = false;
    const load = () => {
      if (busy) return; // a slow answer is waited for, not replaced
      busy = true;
      fetch('/api/operations-live', { signal: controller.signal, cache: 'no-store' })
        .then(r => { if (!r.ok) throw new Error(`HTTP ${r.status}`); return r.json(); })
        .then((value: OperationsLive) => { if (!stop) { setData(value); setError(null); } })
        .catch(e => { if (!stop && e.name !== 'AbortError') setError(String(e.message ?? e)); })
        .finally(() => { busy = false; });
    };
    load();
    const visible = () => { if (document.visibilityState === 'visible') load(); }, timer = window.setInterval(visible, intervalMs);
    document.addEventListener('visibilitychange', visible);
    return () => { stop = true; controller.abort(); window.clearInterval(timer); document.removeEventListener('visibilitychange', visible); };
  }, [intervalMs]);
  return { data, error };
}

const sameDay = (a: string, b: string) => a.slice(0, 10) === b.slice(0, 10);
const since = (at: string, now: string) => sameDay(at, now) ? `${formatUtc(at)}` : `${new Date(at).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', timeZone: 'UTC' })} ${formatUtc(at)}`;

const observedNote: Record<OperationsLive['observed']['status'], string> = {
  observed: '', mixed: 'mixed', too_few_movements: 'too few moves', adsb_unavailable: 'ADS-B unavailable',
};

export function OperationsLiveRow({ live, error }: { live: OperationsLive | null; error: string | null }) {
  if (!live) return <div className="od-live is-loading" aria-live="polite"><span className="od-live-dot"/><span>{error ? 'Live check unavailable' : 'Checking live direction…'}</span></div>;
  const r = live.reported, o = live.observed;
  const verdict = live.agreement === 'agree' ? 'Match' : live.agreement === 'differ' ? 'Differs' : '—';
  const title = [r ? `Reported: ${r.source}, checked ${formatUtc(r.observed_at)} UTC${r.status === 'stale' ? ' (last poll failed)' : ''}` : `Reported: unavailable${live.reported_error ? ` (${live.reported_error})` : ''}`,
    `Observed: ${o.counts['25']} × 25 and ${o.counts['07']} × 07 movements on the parallel runways in ${o.window_minutes} min (ADS-B)`, ...live.limitations].join('\n');
  return <div className="od-live" data-agreement={live.agreement} title={title} aria-label="Live operating direction check">
    <span className="od-live-dot"/>
    <span className="od-live-cell"><small>DFS</small><b>{r?.operating_direction ?? '—'}</b><em>{r ? `${r.status === 'stale' ? 'stale · ' : ''}since ${since(r.since, live.generated_at)} UTC` : 'unavailable'}</em></span>
    <span className="od-live-cell"><small>ADS-B</small><b>{o.direction ?? '—'}</b><em>{o.direction ? `${o.counts[o.direction]} of ${o.movements} moves · ${o.window_minutes} min` : observedNote[o.status]}</em></span>
    <span className={`od-live-verdict is-${live.agreement}`}>{verdict}</span>
  </div>;
}
