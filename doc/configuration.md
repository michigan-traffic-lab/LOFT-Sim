---
layout: page
title: Configuration Overview
nav_title: Configuration
permalink: /configuration/
---

## Scenario Files

The flagship, actively maintained sample lives under
`example/scenarios/sample_demo/` (`example/scenarios/default/` remains the
recommended-defaults showcase that the tutorials draw inputs from):

| Path | Purpose |
| --- | --- |
| `config/simulation_config.xml` | Input references, run time, physical/environment settings, visualization, and outputs |
| `config/demand_config.xml` | Demand streams and request defaults |
| `config/operation_strategy.xml` | Optional strategic, tactical, and contingency operation baseline |
| `network/airspace_network.osm` | 3D Digital Airspace Network authored in the editor (only legacy scenarios ship a separate `_enriched` file) |
| `network/infrastructure.osm` | Optional CNS infrastructure sites layer |
| `config/additional.xml` | Optional geometry smoothing and measured corridor overrides (vehicle types live in `demand_config.xml` `<vTypes>`) |

## Schemas

Every configuration file type has a W3C XML Schema under
[`schema/`](https://github.com/michigan-traffic-lab/LOFT-Sim/tree/main/schema):
`simulation_config.xsd`, `demand_config.xsd`, `additional.xsd` and
`operation_strategy.xsd`. Point an editor or `xmllint` at them for completion
and inline errors:

```bash
xmllint --noout --schema schema/simulation_config.xsd \
  example/scenarios/default/config/simulation_config.xml
```

They are generated from the loader's own definitions by
`tools/generate_xsd.py`, never hand-written, and CI fails both when a schema
falls behind the loader and when a shipped config disagrees with its schema.
The schemas encode the three vocabulary rules structurally: SI base units are
implicit so no attribute name carries a unit suffix, every value is an
attribute and never element text, and nesting only groups.

## Ownership Rules

| Concern | Authoritative input |
| --- | --- |
| Element identity, 3D geometry, topology, nominal physical/resource attributes | Network OSM |
| Request arrival process, rate, OD/route stream, service and priority defaults | Demand XML |
| Strategic operation, tactical element rules, contingency operation | Operation-strategy XML |
| Time, seed, physical models, environment, viewer, outputs | Simulation-config XML |
| Real-time intervention | ACI Python controller; never declared in XML |

This ownership keeps Simulation Core stable and makes network, demand, and
strategy independently reusable. Unknown/legacy keys are rejected instead of
silently creating compatibility aliases.

## Common Edits

| Task | Edit |
| --- | --- |
| Change network or input paths | `simulation_config.xml` |
| Change demand level or arrival process | `demand_config.xml` |
| Select 4D, DCB, following, junction, or contingency behavior | `operation_strategy.xml` |
| Add an exact local rule | `tactical.element_overrides` keyed by the element's semantic `element_id` (a `node_id` or `corridor_id`) |
| Add a reusable class rule | `tactical.class_defaults`, as a `<class name="..."/>` row |
| Change environment, physics or output settings, or the default vehicle type and cruise speed | `simulation_config.xml` |
| Change a vehicle type's performance or dynamics parameters | `demand_config.xml`, a `<vType>` row in `<vTypes>` |
| Add a custom vehicle type | `demand_config.xml`, in `<vTypes>` |
| Implement a real-time custom controller | Python ACI script |

## Minimal Simulation Configuration

`simulation_config.xml` is LOFT-Sim's `.sumocfg`: a section groups, and every
setting is its own element carrying a `value` attribute. Every OTHER
configuration document is attribute-style — one record is one element and its
values are that element's own attributes. Keys carry no unit suffix; SI base
units (s, m, m/s, kg, Hz, W, J, deg) are implicit and each configuration page
documents the unit of every key.

```xml
<simulation_config>
  <input>
    <network_file value="../network/airspace_network_enriched.osm"/>
    <demand_file value="demand_config.xml"/>
    <operation_strategy_file value="operation_strategy.xml"/>
  </input>
  <runtime>
    <gui value="false"/>
    <random_seed value="2002"/>
  </runtime>
  <time>
    <step value="0.2"/>
    <total_duration value="3600"/>
  </time>
</simulation_config>
```

Remove or empty `operation_strategy_file` when no declarative strategy is
needed. The simulator then uses no strategic model, Newell corridor/terminal
following, FCFS controlled-junction sequencing, and disabled network-level
contingency operation.

## Validate and Inspect

```bash
loft-sim validate -c example/scenarios/default/config/simulation_config.xml
loft-sim dump-effective-config -c example/scenarios/default/config/simulation_config.xml
```

For a running ACI session, use
`aci.simulation.getResolvedConfiguration()` to inspect the fully resolved
runtime baseline and use each element domain to inspect the source of an active
override.

## Reference

- [Simulation Configuration](./simulation-config/)
- [Demand Configuration](./demand-config/)
- [Operation Strategy Configuration](./operation-strategy/)
- [Additional Configuration](./vehicle-profile-config/)
- [Airspace Network](../airspace-network/)
- [ACI Reference](../aci/)
