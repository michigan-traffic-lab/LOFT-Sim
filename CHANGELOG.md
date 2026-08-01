# Changelog

## Unreleased

- CNS infrastructure input moved into the canonical scenario files. Sites are
  authored as minimal network nodes (lat/lon + `node_id` + `node_type` in
  `communication_site` / `navigation_site` / `surveillance_site`) with their
  parameters in the additional configuration's `<communication_sites>` /
  `<navigation_sites>` / `<surveillance_sites>` sections — one attribute-style
  element per site, joined to the network node by `node_id` (a site element
  with explicit `lat`/`lon` attributes needs no network node). The support
  dimension derives from `node_type`; `object_type` / `infrastructure_type` /
  `support_dimension` / `support_level` are no longer part of the contract.
  Parameter spellings are the suffix-stripped canonical names
  (`coverage_radius`, `core_radius`, `status_link_bandwidth`,
  `max_update_rate`, `rtk_baseline_midpoint`, `remote_id_d50`,
  `source_position_error_std`, ...); vehicle-velocity error stds are retired
  as inputs (models use built-in defaults). `corridor_overrides` moved into
  the additional configuration as a `<corridor_overrides>` section of
  `<corridor corridor_id="..." .../>` elements. The
  `input.infrastructure_support_file` JSON sidecar input was REMOVED: the key
  is no longer part of the simulation-config schema (strict validation rejects
  it) and the sidecar document format is no longer read. Without site sections
  and overrides, behavior is unchanged.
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
