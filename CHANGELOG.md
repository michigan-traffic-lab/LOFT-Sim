# Changelog

## Unreleased

- The CNS infrastructure "device parameters -> service quality" mapping moved
  from the Airspace Network Editor's export step into the simulator
  (`loft/environment/infrastructure.py`). A new optional
  `input.infrastructure_support_file` names the editor's site-only
  `infrastructure_support_points.json` sidecar; at session start the simulator
  evaluates the site models (radius_decay, rtk_single_base, ppp_2d_sinr with
  finite_blocklength_direct/cellular_c2_simplified protocols,
  remote_id_network_receiver) along the loaded network's corridors and derives
  the effective `uncertainty` support conditions itself. Uncertainty keys
  explicitly set in `simulation_config.xml` always win over derived values.
  Without the input, behavior is unchanged.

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
