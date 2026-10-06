# Sample Demo Scenario (editor flagship export)

"Michigan Medicine to NCRC Medical and Research Network": a compact
multi-route scenario with merging and diverging corridors, all three built-in
UAV profiles flying at once, medical-priority flows, a declared CNS
infrastructure layer, and standalone contingency landing sites. Of the
maintained scenarios it exercises the most input features, so it is the one
to read when you want to see every document kind in use.

Created in LOFT-Edit; its editable project lives in the
[LOFT-Edit repository](https://github.com/michigan-traffic-lab/LOFT-Edit) under
`examples/sample_demo/`. This copy is the simulator-side import: the
editor-only project files (`scenario.json`, the `export/` tree) are not part
of the simulator input contract and are not imported, and
`background_osm_file` points at the shared
[`example/basemap/`](../../basemap/README.md) map instead of carrying its own
14 MB copy.

```text
example/scenarios/sample_demo/
  config/
    simulation_config.xml     # declares ALL inputs below, incl. the CNS layer
    demand_config.xml         # six flows, vType override, medical priority
    additional.xml            # network smoothing (nurbs, resolution 70)
    operation_strategy.xml    # tactical defaults only; contingency empty
  network/
    airspace_network.osm      # 18 corridors, 4 vertiports, 4 cont_site nodes
    infrastructure.osm        # CNS layer: 1 comm + 1 nav + 1 surv site
```

Two things this scenario demonstrates that `default` does not:

- **`input.infrastructure_file`** — the three CNS sites derive per-corridor
  comm/nav/surv support at load time (coverage fractions from 0 to 1 across
  the 18 corridors), instead of every corridor assuming nominal support.
- **`node_type=cont_site`** — four standalone contingency landing sites.
  They are passive airspace-network nodes: visualized, but not participating
  in OD demand, pad behavior, or operation/ACI control.

This scenario is what a bare `loft-sim run` executes, and it carries a
golden fingerprint (`tests/golden/sample_demo_600s.json`): a behavior change
that moves its numbers fails the suite until the move is made deliberately
with `LOFT_UPDATE_GOLDEN=1`.

Run it headless from the repo root:

```bash
loft-sim run -c example/scenarios/sample_demo/config/simulation_config.xml --nogui
```

Generated outputs land in this folder's `outputs/` directory and are never
committed.

## Import notes (differences from the editor copy at import time)

The editor's copy could not be loaded by the simulator as of its
import (2026-08-19); the loader rejects it with *"Duplicate OSM semantic id
'node_051'"*. Three data defects were fixed here at import, and LOFT-Edit's
`examples/sample_demo/` has since adopted the same renames:

- two waypoints (OSM `-29050`, `-29059`) both carried `node_id=node_051`;
  the second is renamed `node_056`.
- one waypoint's id was `node 047`, with a space; renamed `node_057`
  (`node_047` proper already exists).
- the contingency sites were named `n0`–`n3`; renamed `cont_site_001`–`004`
  to match the project's `waypoint_001`-style naming.

Which node was *meant* to carry which number (the numbering has a gap at
`node_043`) is for whoever created the editor project to decide; these renames only restore
uniqueness and well-formedness. Ways reference nodes by OSM ref and no demand
or strategy document names a waypoint, so the renames change no topology and
no behavior.
