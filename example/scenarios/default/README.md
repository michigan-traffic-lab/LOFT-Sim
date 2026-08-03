# Default LOFT-Sim Scenario

This directory is the canonical reusable example scenario for the simulation
repository, and the showcase for the **recommended defaults**: when a default
improves, this scenario adopts it. It mirrors the Airspace Editor workspace
layout so network and simulation inputs live together instead of being split
between top-level `configs/` and `map/output/` directories.

It is deliberately NOT the paper reproduction artifact. That is
`example/scenarios/paper_case_study/`, which is frozen so published numbers
stay reproducible; improvements never go there. Both scenarios carry a golden
fingerprint under `tests/golden/`. This one's fingerprint
(`defaults_showcase_600s.json`) is expected to move when a default changes
intentionally — it exists so the move is deliberate rather than accidental.

```text
example/scenarios/default/
  config/
    simulation_config.xml
    demand_config.xml
    additional.xml
    sim_config_*.xml
    operation_strategy.xml

  network/
    airspace_network.osm
    airspace_network_enriched.osm
```

Use paths under this folder for the default CLI, examples, case configs, and
tests. Config paths are package-relative, so the scenario folder can be copied
as a unit. Scenario-local generated outputs belong under this folder's
`outputs/` directory and should not be committed.

The viewers' background map is the shared
[`example/basemap/ann_arbor_north_campus.osm`](../../basemap/README.md), which
both maintained scenarios point at through `background_osm_file`. It is
display data only and is not read by the simulation. Copying this folder
elsewhere without it costs you the drawn buildings and nothing else.
