---
layout: page
title: Configuration Overview
permalink: /configuration/
---

## Scenario Files

The maintained example lives under `example/scenarios/default/`:

| Path | Purpose |
| --- | --- |
| `config/simulation_config.xml` | Input references, run time, physical/environment settings, visualization, and outputs |
| `config/demand_config.xml` | Demand streams and request defaults |
| `config/operation_strategy.xml` | Optional strategic, tactical, and contingency operation baseline |
| `network/airspace_network_enriched.osm` | Simulation-ready 3D Digital Airspace Network |
| `config/vehicle_profiles.example.xml` | Optional profile overrides and custom vehicle types |
| `config/additional.xml` | Optional canonical geometry smoothing |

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
| Add a reusable class rule | `tactical.class_defaults` |
| Change vehicle/environment/physics/output settings | `simulation_config.xml` |
| Add a custom vehicle type | referenced vehicle-profile file |
| Implement a real-time custom controller | Python ACI script |

## Minimal Simulation Configuration

```xml
<simulation_config>
  <input>
    <network_file>../network/airspace_network_enriched.osm</network_file>
    <demand_file>demand_config.xml</demand_file>
    <operation_strategy_file>operation_strategy.xml</operation_strategy_file>
  </input>
  <runtime>
    <gui>false</gui>
    <random_seed>2002</random_seed>
  </runtime>
  <time>
    <step_s>0.2</step_s>
    <total_duration_s>3600</total_duration_s>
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
- [Vehicle Profile Configuration](./vehicle-profile-config/)
- [Airspace Network](../airspace-network/)
- [ACI Reference](../aci/)
