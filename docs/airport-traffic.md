# Parallel runway flight overview

Scope agreed 30 October 2026: the new landing/departure overview covers **07L/25R, 07C/25C and 07R/25L**, excluding departure-only RWY18. Runway 18 remains the primary application focus and leads the dashboard. The parallel-runway flight overview is secondary, under Other runways & flights. The map defaults to the original Runway 18 status and measured/forecast chart; Other runways is an optional view.

`GET /api/traffic` reads `data/traffic.json`, collected with `python -m fra_forecast.traffic`. Normal weather refresh also collects traffic unless `--no-departures` is used. The UI polls the saved snapshot once per minute; external data refresh follows the existing refresh action. The collector requests the official FRA passenger arrivals and departures boards for 48 hours using bounded pagination, excluding completed/cancelled/ground services. Sources include coverage and error metadata. This is not a complete private/cargo aircraft inventory.

The initial live collection contained 993 arrivals and 1,051 departures. **Neither runway assignments nor aircraft positions are supplied**. Real flights remain Unassigned. Published estimated/scheduled board times are not wheels-off/touchdown times. Airport-wide unassigned flights appear in a searchable, paginated fallback list; they are never called confirmed users of the selected runway.

## Future source boundary

Traffic schema 1.0: `generated_at`, `sources` (arrivals/departures with `status`), and `flights` with `id`, `number`, `operation` (`landing` / `departure`), `airport` (origin for arrivals, destination for departures), `scheduled_at`, optional `estimated_at`, `status`, `assigned_runway`, `assignment_status` and `position`.

A future source may set `assignment_status: confirmed` and an actual runway end (`07L`, `25R`, `07C`, `25C`, `07R`, `25L`) or its canonical pair. Only confirmed assignments participate in next-movement selection; snapshots older than 15 minutes or over five minutes in the future do not. Cancelled/completed/past flights are excluded. The exact runway end, when supplied, determines the wind projection, rather than silently substituting an airport forecast direction.

A future `position` object needs numeric `latitude`, `longitude`, `heading_deg_true`, an ISO `observed_at` and HTTPS `source_url`. The adapter validates coordinates against the airport region and numeric ranges. Map positions older than two minutes or more than five seconds in the future are hidden. No aircraft position is inferred from a flight time, airport name or assigned runway. RWY18 assignments are excluded from this feature.

## Presentation

Dashboard and map share the selected parallel runway and Live schedule / Design preview choice. Separate landing/departure cards show sample tailwind and gust crosswind, with thresholds **tailwind <10 kt for landing, <15 kt for departure; crosswind ≤40 kt including gusts**. Unknown gust or direction prevents a green result. Yellow is a visual caution from 4 kt below a limit (6 kt landing tailwind, 11 kt departure tailwind, 36 kt crosswind). These are wind suitability states, not ATC clearance or official runway availability.

By default the next fresh, known, confirmed assigned flight selects the applicable limit and active status card. Its published board time selects exact/bracketing hourly forecast samples (or a next-hour proxy within one hour); probabilities are not interpolated, gaps are not extrapolated and matching endpoints do not establish continuous suitability. With no next assignment, both limits stay visible and current observed weather is shown on reported OD. The map forecast uses the exact assigned runway end when known, otherwise the backend hourly operating direction.

Design preview is explicitly simulated and initially off. It provides illustrative assigned flights and moving aircraft for the three parallel runways; it demonstrates landing/departure automatic limits without pretending the public schedule has positions. Wind data remains the project forecast. Airport direction arrows continue to describe the challenge runway roles, rather than individual assignments.

Antonio handoff: add independently sourced, timestamped confirmed runway assignments and ADS-B/ground positions to this contract. Verify provider coverage, update cadence and positions before enabling real map markers. Preserve nulls and source provenance until then.

Runway 18 restriction planning now retains confirmed 18 departures in the shared adapter. The parallel-runway view still excludes them. See docs/frontend-wind.md for impact matching, draft alternatives and missing operational availability data.

## Live air-traffic layer (11 December 2026)

Requested by Philipp: show air traffic as a map layer, which flights land or depart when, and where they are now.

- `GET /api/aircraft` (schema `aircraft-0.1`, `fra_forecast/aircraft.py`) fetches ADS-B positions within 60 NM of FRA from adsb.lol (`https://api.adsb.lol/v2/point/50.0333/8.5706/60`, open data under ODbL 1.0, no key) on request, cached 10 s and not stored. It carries source URL, fetch time, licence and status. A failed fetch returns `status: unavailable` and no aircraft. Positions older than 60 s are dropped.
- Board match: a position is linked to a board flight only when its callsign is the flight number in ICAO form (IATA→ICAO airline table, e.g. `EY 124` ↔ `ETD124`), within ±6 h of now. Many Lufthansa and other callsigns are alphanumeric (`DLH7PV`) and stay unmatched (grey). Nothing infers a runway, a movement time or a flight from a position; `assigned_runway` stays unavailable.
- Map: plane button in the tools or "Air traffic (live)" under Map layers. Planes rotate with their track; blue = matched landing, orange = matched departure, grey = unmatched. The panel lists board movements from 30 min ago to +3 h (Frankfurt time, published board times) with landings/departures counts for the next hour; a live row pans the map to the aircraft. RWY18 status and forecast panels stay in place.
- Network: `api.adsb.lol` was added to this cloud environment's allowlist; Vercel has no such restriction.

## Registration match, smoother positions and observed runways (14 December 2026)

Requested by Philipp: not all aircraft were selectable, positions felt stale, a flight selected in the panel should show on the map, and which runways aircraft take off from.

- **Why fewer aircraft than on commercial trackers:** adsb.lol is one volunteer receiver network (ADS-B and some MLAT, no estimated or satellite positions). On 14 Dec 2026 at 08:24 UTC it had 68 aircraft within 60 NM, 129 within 100 NM. The panel's "on radar" counts all of them, overflights included. More complete feeds (other community networks, commercial APIs) are non-commercial-only or paid; Fraport/DFS data is the plan for the live product. Not changed here.
- **Board match by registration:** `traffic.json` flights carry the board's `registration` (Fraport field `reg`, e.g. `DAIRY`), additive. `/api/aircraft` matches the ADS-B registration (`r`, `D-AIRY`) first and the exact callsign second; `board_flight.matched_by` says which. One registration flies in and out again, so a match also needs the aircraft's state: landing (descending or on final) only matches a landing, departing only a departure, each within a board-time window (airborne landing −60…+90 min, airborne departure −90…+30 min, on the ground departure −60…+240 min or landing −90…+10 min). Departed and landed flights leave the board, so a climbing aircraft never takes its next rotation. Live check: 4 matches by callsign alone, 13 with registration and state (71 aircraft, most of the rest overflights).
- **`runway_observation`** (additive, per aircraft): `{runway, phase, movement, basis: "adsb_position_and_track"}`, read from the aircraft's own position and track at that moment: rolling on the runway (≥ 40 kt, track within 20°), on the extended centre line up to 15 km before it below 4,500 ft and not climbing (`final_approach`), or up to 12 km beyond it below 6,000 ft and not descending (`initial_climb`). Among parallel runways the nearest centre line wins. Centre lines come from the OpenStreetMap runway geometry. It is an observation, not an assignment, and is null whenever the aircraft is not in one of these zones or not received. It is never inferred from the operating direction or the schedule.
- **Freshness:** server cache 4 s (was 10 s), browser poll 5 s (was 10 s). Markers persist and move on every second by ground speed and track since the observation, at most 20 s; the panel says so.
- **Panel:** every row is clickable; with a live position the map flies to the aircraft and highlights its label, otherwise the row says why there is no position. Rows show the observed runway. "Take-offs / Landings" lists the runways seen on ADS-B tracks in the last 30 min while the view is open (kept in the browser, not stored).
- Tests: `tests/test_aircraft.py` (registration and state windows, runway observation on 25C/25L/final/18 climb, crossing, taxiing, overflight).

## FRA traffic filter and runway log (14 December 2026)

Philipp asked for a focus on aircraft at Fraport: when and from which runway aircraft take off, and where and when they land. Other airspace traffic is secondary.

- `/api/aircraft` rows gain `distance_nm` and `fra_related`. An aircraft is FRA traffic if it is:
  - inside the airport box (lat 49.99–50.065, lon 8.48–8.61);
  - at a runway (`runway_observation`);
  - matched to the FRA board;
  - or airborne within 25 NM below 8,000 ft.
- The map and the panel show FRA traffic by default. "All airspace" brings back the full 60 NM picture.
- The snapshot gains `runway_events` (newest first) and `runway_events_since`. Each event has:
  - `hex`, `kind` (`departure` or `landing`), `runway`, `phase`, `seen_at`;
  - `callsign`, `registration`, `aircraft_type`;
  - from the board, when matched: `flight`, `airport`, `board_at`.
- Event rules (read from the aircraft's own ADS-B position and track, never from the operating direction or the schedule):
  - A **take-off** is logged at the take-off roll or the initial climb.
  - A **landing** is logged at the landing roll or on final at or below 1,200 ft.
  - Each aircraft gets one event per kind within 60 minutes. Events are kept for 3 hours.
- The panel has two tabs:
  - **Runways:** aircraft at the runways now, plus the take-off/landing log ("time · flight · to/from · RWY").
  - **Board:** upcoming movements, as before.
  - The browser merges the server log with what it has seen itself.
- **Limitation:** the log is held in the memory of the serverless instance and filled only while someone polls `/api/aircraft`. It is not a complete movement record. A product-grade log needs a collector that polls continuously and stores the events, for example a cron job writing to a database.
- Aircraft whose callsign is not the board flight number and whose registration is missing from the board stay unmatched. The log then shows the callsign and type instead of the destination.
- An aircraft airborne over the runway is classed as initial climb (departure) or final approach (landing), not as a take-off or landing roll.

## Map traffic view from the canvas design (14 December 2026)

Philipp's canvas artboard "Map View · Flugverkehr" is now the app's map view when air traffic is switched on (desktop, at least 901 px wide).

- **Layout:**
  - The traffic panel runs down the left side.
  - The map tools become a row at the top right of the map.
  - The "Who takes off and lands where · last 30 min" timeline sits at the bottom (from 1280 px wide).
  - Runway 18 status and the wind forecast stay on the right, unchanged.
  - The map fits the four runways between the panels.
- **Panel:**
  - Header with a Live chip and the Frankfurt time.
  - FRA traffic / All airspace, with counts.
  - Departures and landings in the last 30 min, by runway.
  - Next departure from the board.
  - Filter All / Departures / Landings, which also dims map planes, runway colours and timeline marks.
  - "At the runways now", then the Log and Board tabs. Sources and limits are collapsed.
- **Runway colours:**
  - While traffic is shown, all four runways are coloured by what the aircraft's own tracks showed in the last 30 min: departures orange, landings light blue.
  - A runway with no movement seen is dashed grey and labelled "none seen".
  - Chevrons show the direction of travel, taken from the runway number.
  - This is observed use. It is not an assignment and not official runway status.
  - Runway 18's weather colour returns when traffic is switched off. Its weather status stays in the Runway 18 panel.
- **Layers hidden while traffic is shown:**
  - The operating-direction labels, which come from the configuration rule, not observation.
  - The wind arrows.
  - The wind overlay. It is restored when traffic is switched off and can be turned back on with its button.
- **Timeline:**
  - One lane per runway; marks come from the runway log.
  - The time before the log started is shaded "log not yet running".
  - Selecting a mark or a log row highlights that aircraft.
- **No backend or JSON change.**
