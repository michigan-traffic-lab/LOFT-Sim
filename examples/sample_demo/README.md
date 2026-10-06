# Michigan Medicine to NCRC Sample

`sample_demo` is the maintained example project for LOFT-Edit. It keeps the
Ann Arbor North Campus geometry and tells one story: medical flights connect
Michigan Medicine with the NCRC east vertiport, and lower-priority research,
laboratory and shuttle traffic circulates among three NCRC vertiports. The
start screen's "Ann Arbor sample project" option starts a new project from its
network, CNS layer and base map, with empty demand and default
configuration.

## What the example demonstrates

- 4 vertiports (`vertiport_001` to `vertiport_004`), each with three pads
- 18 directed corridor ways (`corridor_001` to `corridor_018`): 8 of
  `way_type=corridor` and 10 vertiport terminals, with per-corridor
  `nominal_speed` and `vehicle_access` where the scenario needs them
- a merge at the intersection `node_031`, where `corridor_001` and
  `corridor_008` join `corridor_002`
- a branch at the diverging point `node_009`, where `corridor_006` splits into
  `corridor_003` and `corridor_007`
- 4 contingency landing sites (`cont_site_001` to `cont_site_004`)
- 6 route relations, each carrying one route demand flow
- all three built-in vehicle profiles: hybrid VTOL medical and research
  flights (with a `<vType>` row raising the hybrid's `hover_power` and
  `climb_power_coeff`, so the heavier cold-chain medical box costs more
  energy), fixed-wing scheduled laboratory cargo, and a quadrotor campus
  shuttle
- a CNS infrastructure layer with one simplified cellular communication site,
  one single-base RTK navigation site and one network Remote ID surveillance
  receiver
- NURBS corridor smoothing, tactical defaults in `operation_strategy.xml`,
  and all six standard simulator outputs

## Route story

| Route | Flow | Vehicle | Rate | Purpose |
| --- | --- | --- | --- | --- |
| `route_medical_um_to_ncrc` | `medical_outbound` | hybrid | 24/h, Poisson | Priority medical delivery, Michigan Medicine to NCRC East |
| `route_medical_ncrc_to_um` | `medical_return` | hybrid | 12/h, Poisson | Medical return flight |
| `route_ncrc_east_to_west` | `research_east_to_west` | hybrid | 18/h, Poisson | Research transfer |
| `route_ncrc_west_to_east` | `research_west_to_east` | hybrid | 18/h, Poisson | Research transfer |
| `route_ncrc_central_to_west` | `scheduled_lab_cargo` | fixed_wing | 8/h, uniform | Scheduled laboratory cargo |
| `route_ncrc_west_to_central` | `campus_quadrotor_shuttle` | quadrotor | 30/h, Poisson | Campus shuttle |

The two medical flows are `priority_class=medical` with `priority_rank=10`;
the rest are `regular`. The west merge combines traffic arriving from NCRC
East and NCRC Central; the diverging point sends west-origin traffic toward
either NCRC Central or NCRC East. The Michigan Medicine pair is a separate
two-way medical connection.

## Files

```text
sample_demo/
|-- scenario.json
|-- network/
|   |-- airspace_network.osm         the airspace network
|   |-- infrastructure.osm           the CNS sites
|   `-- ann_arbor_north_campus.osm   OpenStreetMap base map (ODbL)
`-- config/
    |-- demand_config.xml
    |-- additional.xml
    |-- operation_strategy.xml
    `-- simulation_config.xml
```

Simulator outputs go to `export/sim_outputs/`, which git ignores.

Every file listed above except the base map is maintained by
`python dev-tools/build_sample_demo.py`, run from the repository root. The
builder owns the content (routes, demand, CNS sites, contingency sites and the
optional attributes the scenario sets), refreshes the tags of the two network
layers and writes the config files through the editor's own writers. It never
touches node positions or way geometry. Regenerating must leave the tree
unchanged, which CI checks, so edit the builder rather than these files.
Following the editor's minimal-tagging rule, the network carries only required
tags plus the attributes the builder declares; everything else is a simulator
default.

## Open and verify

From the repository root, with the environment activated:

```bash
loft-edit-launch --josm --scenario examples/sample_demo

loft-edit validate examples/sample_demo/network/airspace_network.osm
loft-sim validate -c examples/sample_demo/config/simulation_config.xml
```

`loft-edit validate` checks the whole scenario the network belongs to, the
same inputs `simulation_config.xml` declares, and prints the findings; for
this sample it reports no errors and no warnings, only info messages.
`loft-sim validate` should report `Validation OK`. To run the scenario,
`loft-sim run -c examples/sample_demo/config/simulation_config.xml --nogui`.
