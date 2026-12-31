import { useEffect, useState } from 'react';
import type { Direction } from './ground';
import type { Outlook } from './directionChange';

/** /api/direction-past/YYYY-MM-DD (direction-past-0.1): the outlook as it stood that day at 09:00 UTC, beside what was measured and flown. */
export type Past = { date: string; forecastAt: string; direction: Direction; outlook: Outlook; score: { wind_hours: number; wind_off_kt: number | null; inside_80: number; direction_hours: number; direction_right: number } };
export const FIRST_PAST = '2026-12-01', DAY_MS = 86_400_000; // the model learned from November
export const isoDay = (t: number) => new Date(t).toISOString().slice(0, 10);
/** The newest day whose forecast is at least one hour old. */
export const lastPast = (now: number) => isoDay(now - 10 * 3600_000);
const kept = new Map<string, Past>();

export function usePast(date: string | null) {
  const [state, setState] = useState<{ date: string; past: Past | null; error: string | null } | null>(null), [attempt, setAttempt] = useState(0);
  useEffect(() => {
    if (!date) return;
    const old = kept.get(date);
    if (old) { setState({ date, past: old, error: null }); return; }
    const controller = new AbortController();
    fetch(`/api/direction-past/${date}`, { signal: controller.signal, cache: 'no-store' }).then(async r => {
      const raw = await r.json().catch(() => null);
      if (!r.ok || !raw?.outlook?.hours?.length) throw new Error(raw?.error ?? `HTTP ${r.status}`);
      const past: Past = { date, forecastAt: raw.forecast_at, direction: raw.direction, outlook: raw.outlook, score: raw.score };
      if (Date.parse(raw.generated_at) - Date.parse(raw.forecast_at) > 5 * DAY_MS) kept.set(date, past); // complete, will not change
      setState({ date, past, error: null });
    }).catch(e => { if (e.name !== 'AbortError') setState({ date, past: null, error: String(e.message ?? e) }); });
    return () => controller.abort();
  }, [date, attempt]);
  const current = state?.date === date ? state : null;
  return { past: current?.past ?? null, error: current?.error ?? null, retry: () => { setState(null); setAttempt(n => n + 1); } };
}
