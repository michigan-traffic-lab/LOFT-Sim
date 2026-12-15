# Sample Demo Scenario (editor flagship export)

"Michigan Medicine to NCRC Medical and Research Network": a compact
multi-route scenario with merging and diverging corridors, all three built-in
UAV profiles flying at once, medical-priority flows, a declared CNS
infrastructure layer, and standalone contingency landing sites. Of the
maintained scenarios it exercises the most input features, so it is the one
to read when you want to see every document kind in use.

Created in LOFT-Edit; its editable project is
[`editor/examples/sample_demo/`](../../../editor/examples/sample_demo/README.md).
This folder holds the files the simulator reads. Its `background_osm_file`
points at the shared [`example/basemap/`](../../basemap/README.md) map.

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
