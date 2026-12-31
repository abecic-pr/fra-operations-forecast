import type { Direction } from './ground';

/** /api/direction-change (direction-change-0.1): when the operating direction is likely to change, and the wind behind it. */
type Wind = { wind_speed_kt: number; wind_from_deg_true: number; tailwind_kt: number };
export type ChangeHour = { from: string; operating: boolean; measured: Wind | null; /** past hours only: the forecast as it stood at `ChangeForecast.earlier.forecast_at` */ earlier?: { tailwind_kt: number; low_kt: number; high_kt: number } | null; forecast: (Wind & { low_kt: number; high_kt: number; ensemble_kt?: number[] | null }) | null; change_probability: number | null };
export type ChangeForecast = { to: Direction; probability: number; alert: boolean; from: string; middle: string; until: string; tipping_point_kt: number | null; ensemble?: { runs: number; to_change: number } | null; earlier?: { forecast_at: string; run: string; hours: number; off_kt: number | null; inside: number } | null; hours: ChangeHour[] };
/** 4-day outlook from ECMWF: chance per hour that 07 is in use, and the tailwind on 25 with the ranges that held 5 and 8 of 10 hours in the test. They widen where the 51 ensemble runs lie apart. */
export type OutlookHour = { from: string; operating: boolean; chance_07: number | null; tailwind_25_kt: number; range_80_kt: [number, number]; range_50_kt: [number, number]; previous_chance_07?: number | null; /** only when looking back */ measured_25_kt?: number | null; used?: Direction | null };
/** `shift`: the hour that moved most since the run before, only if it moved more than 9 of 10 hours did in the test. */
export type OutlookPrevious = { run: string; shift: { from: string; chance_07: number; previous_chance_07: number } | null };
export type Outlook = { previous?: OutlookPrevious | null; run: string; published_at: string; ensemble_run: string | null; /** last reading of the station that corrects the next hours */ measured_until?: string | null; hours: OutlookHour[]; tested: { day: number; right: number }[] };
export type DirectionChange = {
  outlook: Outlook | null; outlookPublishedAt: string | null; outlookEnsembleAt: string | null;
  generatedAt: string; status: 'available' | 'unavailable'; reason: string | null; direction: Direction | null; basis: 'reported' | 'adsb_movements' | null; since: string | null;
  change: ChangeForecast | null; windFetchedAt: string | null; windError: string | null; ensembleFetchedAt: string | null; stationLatest: string | null; stationError: string | null;
  tested: { alerts: number; false: number; changes: number; inside: number; spanHours: number };
};

export function adaptDirectionChange(raw: any): DirectionChange {
  if (!String(raw?.schema_version).startsWith('direction-change-0.') || !Number.isFinite(Date.parse(raw.generated_at))) throw new Error('Invalid change forecast');
  const c = raw.change, e = raw.model.evaluation;
  if (c && (!Array.isArray(c.hours) || ![c.from, c.middle, c.until].every((t: string) => Number.isFinite(Date.parse(t))))) throw new Error('Invalid change forecast');
  return { generatedAt: raw.generated_at, status: c ? 'available' : 'unavailable', reason: raw.reason ?? null, direction: raw.direction, basis: raw.direction_basis, since: raw.direction_since ?? null, change: c ?? null, outlook: raw.outlook?.hours?.length ? raw.outlook : null, outlookPublishedAt: raw.sources.outlook?.published_at ?? null, outlookEnsembleAt: raw.sources.outlook_ensemble?.published_at ?? null,
    windFetchedAt: raw.sources.wind_forecast.fetched_at, windError: raw.sources.wind_forecast.error, ensembleFetchedAt: raw.sources.ensemble?.fetched_at ?? null, stationLatest: raw.sources.station_wind.latest, stationError: raw.sources.station_wind.error,
    tested: { alerts: e.model.alerts, false: e.model.false, changes: e.changes_3h_ahead.scored, inside: e.changes_3h_ahead.inside_model_span, spanHours: e.changes_3h_ahead.median_span_h } };
}

/** Wind barb pointing north, calm below 3 kt: half barb 5 kt, full barb 10 kt, pennant 50 kt. */
export function barb(kt: number) {
  if (kt < 3) return '';
  let n = Math.round(kt / 5) * 5, y = -11, p = 'M0 0V-11';
  if (n < 10) return `${p}M0 -8.5L3.5 -10`;
  for (; n >= 50; n -= 50) { p += `M0 ${y}L7 ${y + 1.5}L0 ${y + 3}`; y += 4; }
  for (; n >= 10; n -= 10) { p += `M0 ${y}L7 ${y - 2.5}`; y += 3; }
  return n >= 5 ? `${p}M0 ${y}L3.5 ${y - 1.3}` : p;
}

export const percent = (p: number) => p >= .985 ? 'over 98 %' : p < .01 ? 'under 1 %' : `${Math.round(p * 100)} %`;

/** A handled decision comes back when the likely time has moved by more than 2 hours. */
export type Mark = { how: 'checked' | 'not_relevant'; to: Direction; since: string | null; middle: string };
export const stillHandled = (mark: Mark | null, d: DirectionChange) => !!mark && !!d.change && mark.to === d.change.to && mark.since === d.since && Math.abs(Date.parse(mark.middle) - Date.parse(d.change.middle)) <= 2 * 3600_000;
