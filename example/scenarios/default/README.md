# Default LOFT-Sim Scenario

This directory is the showcase for the **recommended defaults**: when a
default improves, this scenario adopts it. It is the older exemplar -- the
actively maintained flagship, and what a bare `loft-sim run` executes, is
`example/scenarios/sample_demo/` -- but it stays maintained because the
tutorials under `example/tutorials/` and a number of tests draw their network
and demand inputs from here. It mirrors the Airspace Editor workspace
layout so network and simulation inputs live together instead of being split
between top-level `configs/` and `map/output/` directories.

It is deliberately NOT the paper's case study. That is
`example/scenarios/case_study/`, which keeps the paper's network, demand and
operation strategy and therefore does not adopt every recommended default. Both
scenarios carry a golden fingerprint under `tests/golden/`, and both are
expected to move when a default or a behaviour changes intentionally — they
exist so the move is deliberate rather than accidental. This one's fingerprint
is `defaults_showcase_600s.json`.

```text
example/scenarios/default/
  config/
    simulation_config.xml       # declares every input, incl. the (empty)
                                # infrastructure_file — the current contract
    demand_config.xml
    additional.xml
    sim_config_*.xml            # variant configs for the docs and tests
    operation_strategy.xml

  network/
    airspace_network.osm
    airspace_network_enriched.osm
```

Two current-contract inputs this scenario declares but does not populate,
because it has no authored content for them yet — the input rows say so
explicitly rather than being absent, so "deliberately not loaded" and
"forgotten" stay distinguishable:

- `infrastructure_file` (CNS sites) is declared empty; nominal comm/nav/surv
  support applies everywhere. `example/scenarios/sample_demo/` shows the
  populated form.
- the network carries no `cont_site` (contingency landing site) nodes;
  `sample_demo` has four.

Use paths under this folder for the default CLI, examples, case configs, and
tests. Config paths are package-relative, so the scenario folder can be copied
as a unit. Scenario-local generated outputs belong under this folder's
`outputs/` directory and should not be committed.

The viewers' background map is the shared
[`example/basemap/ann_arbor_north_campus.osm`](../../basemap/README.md), which
both maintained scenarios point at through `background_osm_file`. It is
display data only and is not read by the simulation. Copying this folder
elsewhere without it costs you the drawn buildings and nothing else.
