# Changelog

## 1.0.0 (2026-12-15)

First public release.

- Fast-time simulation core with two layers: a network operation layer that
  manages airspace resources (corridors, intersections and vertiports) and a
  vehicle execution layer in which each vehicle flies its route with state
  estimation, guidance, performance limits and reduced-order dynamics.
- LOFT-Edit, a JOSM-based editor for airspace networks and scenarios, in
  `editor/`. Each release carries its compiled JOSM plugin, `loft-edit.jar`.
- Airspace networks and scenarios are loaded from OSM-based scenario packages
  built with LOFT-Edit (`example/scenarios/`).
- Built-in strategic models: 4D volume reservation (`4d_volume`,
  `4d_volume_opt`), element-centric demand-capacity balancing
  (`element_centric_dcb`) and capacity-limited departure
  (`capacity_limited_departure`).
- Built-in tactical rules: Newell, IDM and constant-speed following in
  corridors and terminal zones; first-come, first-served or uncontrolled
  intersections.
- Airspace Control Interface (ACI) for reading states and applying controls
  while the simulation runs.
- Browser viewer (source in `ui/`), batch replication, XML outputs and safety
  metrics. The viewer is downloaded on first use from the `ui-v0.10.1` release
  of this repository.
- XSD schemas for every configuration file type (`schema/`).
- BSD 3-Clause License.

The development history before this release is in the Git log. The simulator
version used for the experiments in the paper is commit `c187ca0`.
