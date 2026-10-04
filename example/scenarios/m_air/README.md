# M-Air Regional Corridor Scenario (early)

A long-corridor regional network: Ann Arbor → Willow Run → Dearborn →
Detroit, 10 corridors over 32 nodes, flown at a 14 m/s nominal speed. Where
`sample_demo` is compact and feature-dense, this scenario is about *distance*
— trips are long relative to the observation window, which makes it the
natural testbed for en-route behavior over sustained cruise.

Authored in LOFT-Edit. Its editable project is not shipped with the
[LOFT-Edit repository](https://github.com/michigan-traffic-lab/LOFT-Edit), so this copy,
the simulator-side import, is the only one. Its `background_osm_file` points
at the shared [`example/basemap/`](../../basemap/README.md) map.

**Status: early.** The scenario loads and runs headless (vehicles depart,
cruise and consume energy), but its inputs are incomplete:

- the editor project it was imported from had an `infrastructure.osm`
  containing **zero sites**, and its config never declared it — an empty
  undeclared layer is exactly the on-disk-but-never-loaded shape this
  project treats as a defect, so the file was deliberately **not
  imported**. When the scenario gets real CNS sites, add the layer and
  declare it in one commit.
- corridors carry no authored `altitude` tag yet (the loader's default
  applies).
- the background map is the North Campus extract, which does not cover the
  Willow Run–Detroit extent; the viewers draw no buildings east of Ann Arbor.

```text
example/scenarios/m_air/
  config/
    simulation_config.xml
    demand_config.xml
    additional.xml
    operation_strategy.xml
  network/
    airspace_network.osm
```

Run it headless from the repo root:

```bash
loft-sim run -c example/scenarios/m_air/config/simulation_config.xml --nogui
```

Generated outputs land in this folder's `outputs/` directory and are never
committed.
