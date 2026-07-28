---
layout: page
title: Configuration Files
permalink: /tutorials/configuration-files/
---

## Four Independent Inputs

A LOFT-Sim study keeps network, demand, operation strategy, and simulation
settings separate:

| File | Typical path | Owns |
| --- | --- | --- |
| Simulation configuration | `example/scenarios/default/config/simulation_config.xml` | Input references, run time, vehicle/environment/physical settings, viewer, and outputs |
| Airspace network | `example/scenarios/default/network/airspace_network_enriched.osm` | Element IDs, classes, 3D geometry, topology, physical/resource attributes, and vehicle eligibility |
| Demand configuration | `example/scenarios/default/config/demand_config.xml` | OD/route request streams, arrival processes, rates, time windows, and request defaults |
| Operation strategy | `example/scenarios/default/config/operation_strategy.xml` | Strategic model, local tactical rules, and contingency model |

Optional supporting inputs include background OSM context, smoothing settings,
and custom vehicle profiles. Paths are resolved relative to
`simulation_config.xml`.

## Run and Validate

```bash
loft-sim validate -c example/scenarios/default/config/simulation_config.xml
loft-sim run -c example/scenarios/default/config/simulation_config.xml
```

The runtime loads the network, applies optional geometry processing, loads
demand, resolves the optional operation strategy, advances Simulation Core,
and writes configured outputs.

## Bind an Operation Strategy

```xml
<input>
  <network_file>../network/airspace_network_enriched.osm</network_file>
  <demand_file>demand_config.xml</demand_file>
  <operation_strategy_file>operation_strategy.xml</operation_strategy_file>
</input>
```

The operation strategy uses the V2 hierarchy:

```xml
<operation_strategy>
  <strategy_id>tutorial_strategy_v2</strategy_id>
  <schema_version>2.0</schema_version>
  <tactical>
    <defaults>
      <corridor_model>newell</corridor_model>
      <vertiport_model>newell</vertiport_model>
      <intersection_model>fcfs</intersection_model>
    </defaults>
    <class_defaults>
      <arterial_corridor>
        <min_headway_m>50</min_headway_m>
      </arterial_corridor>
    </class_defaults>
    <element_overrides>
      <element>
        <element_id>priority_corridor_001</element_id>
        <min_headway_m>80</min_headway_m>
      </element>
    </element_overrides>
  </tactical>
</operation_strategy>
```

The file is optional. If omitted, the strategic layer has no model, while
simple Newell following and FCFS controlled-junction sequencing remain
available. Network-level contingency operation is disabled by default.

## Keep Demand and Strategy Separate

`poisson`, deterministic, and scheduled arrivals belong in
`demand_config.xml`. Admission, metering, 4D reservation, and DCB belong in
`operation_strategy.xml`. A strategy never becomes a demand generator.

Static OSM properties and local operational rules are separate too:

```text
network: geometry, topology, nominal speed/capacity, eligibility, pad count
strategy: following/sequencing, active headway, queues, reservations, DCB
```

The runtime rejects legacy policy tags in the network. Convert an old 2D map
once with `scripts/migrate_legacy_network.py` to materialize explicit 3D paths
and extract supported local rules.

## Attach ACI Without Configuration

ACI is not a configuration mode. A normal scenario can be controlled simply by
starting it from Python:

```python
import aci

aci.start(config_file="example/scenarios/default/config/simulation_config.xml")
try:
    aci.simulationStep()
finally:
    aci.close()
```

The XML/internal strategy remains the baseline; ACI commands are runtime
overrides. Continue with [ACI Runtime Control](../aci-runtime-control/)
and [Operation Strategy Configuration](../../configuration/operation-strategy/).
