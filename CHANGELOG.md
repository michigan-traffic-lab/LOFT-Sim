# Changelog

## Unreleased

- CNS infrastructure moved into its own OSM layer. A CNS site is a geographic
  object, so its position and its parameters now live together on ONE element
  of ONE file: the new optional `input.infrastructure_file` (for example
  `network/infrastructure.osm`), a normal `.osm` document JOSM opens as another
  layer. Each site is one `<node>` with `lat`/`lon`, a `node_id` tag, a
  `node_type` tag in `communication_site` / `navigation_site` /
  `surveillance_site` (which selects the support dimension), and every device
  parameter as an ordinary node tag. There is no join with any other file:
  the airspace network `.osm` carries ZERO infrastructure content (the loader's
  `network.infrastructure_site_nodes` collection is gone, and a stray site node
  left in an old network file is simply an unreferenced node the loader
  ignores), and the additional configuration's `<communication_sites>` /
  `<navigation_sites>` / `<surveillance_sites>` sections were REMOVED. Ways and
  relations in the infrastructure file are ignored with one warning. Parameter
  spellings are the suffix-stripped canonical names (`coverage_radius`,
  `core_radius`, `status_link_bandwidth`, `max_update_rate`,
  `rtk_baseline_midpoint`, `remote_id_d50`, `source_position_error_std`, ...);
  vehicle-velocity error stds are not authorable (models use built-in
  defaults). `corridor_overrides` STAYS in the additional configuration — it is
  a non-geographic table keyed by `corridor_id`. The
  `input.infrastructure_support_file` JSON sidecar input remains REMOVED.
  Without an infrastructure file and without overrides, nothing is derived and
  behavior is bit-identical.
- Demand is authored as SUMO-style FLOWS. `<od_demand>`/`<od_pair>` and
  `<route_demand>`/`<route>` are replaced by ONE `<flows>` section of
  attribute-style `<flow>` records; the singleton `<traffic>` and
  `<demand_defaults>` blocks keep their child-element form. Both retired
  sections, and child elements inside a `<flow>`, are rejected with the
  canonical spelling. A flow declares its path in exactly one of two ways —
  `origin` + `destination` (OD flow, optional `routing_mode`) or `route_id`
  (route flow) — and neither form, or both, is a hard error naming the flow. A
  route is a standalone path and carries its own endpoints, so a route flow no
  longer authors `origin`/`destination`, and `routing_mode` on a route flow
  warns once and is ignored.
- Demand flow ids became functional. `id` is an optional `<flow>` attribute
  that defaults to the document-order auto name `f0`, `f1`, ... over the single
  `<flows>` list; ids must be unique and a duplicate (authored or colliding
  with an auto name) fails the load. Several flows may share one `route_id`,
  each with its own arrival process, so every demand diagnostic now names the
  flow, every generated request carries its `demand_id` (also on the request
  ledger record and its ACI snapshot), and the preflight-schedule output writes
  it as the `demand_id` attribute of each `<flight>` row (the positional `id`
  attribute is unchanged).
- `scripts/migrate_legacy_network.py` migrates a legacy demand sidecar to the
  `<flows>` shape (records become attribute rows, route records drop their
  redundant `origin`/`destination`) in addition to rewriting its identity
  fields, and now rewrites those fields on attribute-style rows.
- Network schema minimization. `way_type` (`corridor` /
  `vertiport_terminal`) is the canonical structural classification of an
  airspace way; `corridor_type` remains supported as an optional semantic
  label and derives the way_type silently for legacy files
  (`vertiport_interface` -> `vertiport_terminal`). A way is ingested iff it
  carries any of `way_type`, `corridor_id`, or `corridor_type`, so a way
  with only a `corridor_id` no longer vanishes silently. The per-label
  nominal-speed defaults are retained as a deprecated compatibility layer.
- Loader validation is scoped to ingested elements only (nodes referenced by
  an airspace way, airspace ways, route relations). Editor infrastructure
  sites and other inert elements may carry arbitrary ids and tags. Node and
  way structural-id duplicates stay document-wide hard errors because
  `<nd ref>`/`<member ref>` resolution is document-wide.
- Registered non-network tags (operation-strategy rules, way-level altitude,
  retired geometry flags, legacy static aliases, `object_id`) now produce
  one warning per ingested element and are ignored instead of failing the
  load. Genuinely unknown tags stay silently ignored.
- Malformed `nominal_speed` / `geofencing_buffer` values warn and fall back
  to the same default as an absent tag instead of failing the load.
- Vertiport `pad_counts` default (absent tag) changed from 3 to 1. All
  shipped example networks author `pad_counts` explicitly and are
  unaffected.
- Multi-stop route rejection message reworded: interior vertiport stops are
  not supported yet; split the itinerary into route legs (landing at
  intermediate vertiports is a planned feature). Loop routes (same start and
  end vertiport) remain supported.
- The CNS infrastructure "device parameters -> service quality" mapping moved
  from the Airspace Network Editor's export step into the simulator
  (`loft/environment/infrastructure.py`): at session start the simulator
  evaluates the site models (radius_decay, rtk_single_base, ppp_2d_sinr with
  finite_blocklength_direct/cellular_c2_simplified protocols,
  remote_id_network_receiver) along the loaded network's corridors and derives
  the effective `uncertainty` support conditions itself (sites are authored in
  the network + additional configuration; see the entry above). Uncertainty
  keys explicitly set in `simulation_config.xml` always win over derived
  values. Without the input, behavior is unchanged.
- Infrastructure support Stage 2: the comm/nav QUALITY channel is now
  corridor-resolved. Each runtime corridor gets its own support record
  (`corridor.infrastructure_support`, derived from the sites along that
  corridor) that the environment model uses as the base `comm_quality` /
  `nav_quality` for vehicles flying it — a corridor outside a device's
  coverage keeps the no-coverage baseline instead of being diluted into a
  network-wide average. Environment modifiers (altitude, traffic density,
  wind) still degrade the corridor baseline at runtime. The
  `uncertainty.navigation.*` error stds and `uncertainty.communication.*`
  latency/loss/update-rate parameter blocks remain ONE network-wide aggregate
  (per-corridor error parameters are deferred to Stage 3).
- The additional configuration accepts an optional `<corridor_overrides>`
  section of authored per-corridor measurements
  (`<corridor corridor_id="c3" comm_quality="0.9" .../>`). Overrides take
  highest precedence for their corridor and are never degraded by other
  sites' derivation; an additional configuration with only
  `corridor_overrides` and no site sections is valid (pure measured mode).
  Unknown corridor ids or metric keys warn and are ignored. Overrides key on
  runtime corridor ids: an override naming an auto-split way applies to
  segment 1 only and prints a note listing the `__sN` sibling ids.

## 1.0.0rc1 (2026-07-28)

First public release candidate.

- Two-layer fast-time simulation core: a network operation layer that manages
  airspace elements (corridors, vertiports, crossing/merging points) under
  configurable operating policies, and a vehicle execution layer with
  estimator, controller, performance-envelope filtering, and reduced-order
  rigid-body dynamics.
- Digital airspace network representation loaded from OSM-based scenario
  packages (`example/scenarios/`); networks are authored with the separate
  LOFT-Sim Airspace Network Editor.
- Strategic operating policies: 4-D volume reservation (FCFS and optimized
  booking) and element-centric demand-capacity balancing (FCFS and
  flow-spreading heuristic release).
- Airspace Control Interface (ACI) for runtime observation and control.
- Batch replication runner, XML output writers, safety metrics.
- Browser web viewer as the default GUI (server-side dependencies included
  in the core install; the viewer bundle is fetched once from the pinned
  LOFT-Sim-UI release). ACI sessions can open it via `aci.start(gui=True)`.
- Legacy VisPy desktop viewer available as the `[viz]` extra.
- Paper case-study experiment pipeline under `experiments/`.
