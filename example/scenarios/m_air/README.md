# M-Air Regional Corridor Scenario (early)

A long-corridor regional network: Ann Arbor → Willow Run → Dearborn →
Detroit, 10 corridors over 32 nodes, flown at a 14 m/s nominal speed. Where
`sample_demo` is compact and feature-dense, this scenario is about *distance*
— trips are long relative to the observation window, which makes it the
natural testbed for en-route behavior over sustained cruise.

Created in LOFT-Edit. Its editable project is not shipped; this exported
package is the only copy. Its `background_osm_file` points at the shared
[`example/basemap/`](../../basemap/README.md) map.

**Status: early.** The scenario loads and runs headless (vehicles depart,
cruise and consume energy), but its inputs are incomplete:

- it has no CNS infrastructure layer, so every corridor assumes nominal
  communication, navigation and surveillance support.
- no corridor sets an `altitude` tag yet (the loader's default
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
