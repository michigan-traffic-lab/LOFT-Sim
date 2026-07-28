# Changelog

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
- Optional VisPy desktop viewer (`[viz]` extra) and browser telemetry viewer
  (`[webui]` extra).
- Paper case-study experiment pipeline under `experiments/`.
