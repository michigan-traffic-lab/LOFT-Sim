---
layout: page
title: ACI Reference
permalink: /aci/
---

## Airspace Control Interface

The Airspace Control Interface (ACI) is LOFT-Sim's Python interface for
observing a running simulation and applying real-time decisions. ACI is a
runtime override layer. It is not a strategic model, and it is never selected
or declared in the operation-strategy XML file.

The optional operation-strategy file establishes the internal baseline. An ACI
controller can then override an individual request decision, a vehicle command,
or an airspace-element rule while the run is in progress. A scenario runs
normally when no ACI controller is attached.

```python
import aci

aci.start(config_file="example/scenarios/default/config/simulation_config.xml")
try:
    for _ in range(500):
        for request_id in aci.request.getPendingIDList():
            if aci.request.getDecisionOverride(request_id) is None:
                aci.request.confirm(request_id)
        aci.simulationStep()
finally:
    aci.close()
```

## Interface Structure

ACI deliberately exposes a small set of object-oriented domains. Network-wide
state is assembled from these domains or retrieved from
`aci.simulation.getSnapshot()`; there is no separate public `network` domain.

<div class="docs-grid docs-grid-three">
  <div class="docs-card">
    <h3><a href="./lifecycle/">Session Lifecycle</a></h3>
    <p>Start, advance, and close one ACI-owned session.</p>
  </div>
  <div class="docs-card">
    <h3><a href="./simulation-domain/">Simulation</a></h3>
    <p>Read time, run state, a consistent snapshot, statistics, and resolved configuration.</p>
  </div>
  <div class="docs-card">
    <h3><a href="./request-domain/">Request</a></h3>
    <p>Observe demand requests and override admission or scheduling decisions.</p>
    <p><a href="./request-retrieval/">Retrieve information</a> · <a href="./request-state/">Change state</a></p>
  </div>
  <div class="docs-card">
    <h3><a href="./vehicle-domain/">Vehicle</a></h3>
    <p>Observe each execution instance and issue supported motion or route commands.</p>
    <p><a href="./vehicle-retrieval/">Retrieve information</a> · <a href="./vehicle-state/">Change state</a></p>
  </div>
  <div class="docs-card">
    <h3><a href="./corridor-domain/">Corridor</a></h3>
    <p>Observe corridor state and override closures, restrictions, capacity, or tactical rules.</p>
    <p><a href="./corridor-retrieval/">Retrieve information</a> · <a href="./corridor-state/">Change state</a></p>
  </div>
  <div class="docs-card">
    <h3><a href="./junction-domain/">Junction</a></h3>
    <p>Observe controlled crossing/merging points and override their state or local rule.</p>
  </div>
  <div class="docs-card">
    <h3><a href="./vertiport-domain/">Vertiport</a></h3>
    <p>Observe pads, queues, reservations, terminal zones, and resource state.</p>
  </div>
  <div class="docs-card">
    <h3><a href="./environment-domain/">Environment</a></h3>
    <p>Sample environmental/CNS conditions and update supported runtime inputs.</p>
  </div>
</div>

The longer request, vehicle, and corridor references are split into separate
**Retrieve information** and **Change state** pages. This keeps each method
table focused while preserving a single domain entry point.

## Baseline, Override, and Safety

For a value that can be controlled at runtime, the effective value follows this
precedence:

1. built-in default or operation-strategy XML baseline;
2. decision produced by the selected internal model;
3. active ACI override;
4. hard physical and safety constraints.

Consequently, ACI can replace an internal operational decision, but it cannot
disable route validity, vehicle compatibility, collision-prevention limits, or
other hard simulator invariants. Clearing an override restores the current
internal/XML result; it does not force the opposite value.

Corridor, junction, and vertiport provenance is reported per controllable
property. Use each typed `get...Source()` method or `getControlSources()` when
the distinction matters. `getClosure()` also includes a `source` field, while
`getTacticalRule()` intentionally returns only the effective rule value.

Source values describe where the effective property came from: `aci`,
`internal`, `operation_strategy`, `network_representation`, `derived`, or
`default`. The compatibility method `getControlSource()` is only an aggregate:
it returns the common source when every reported property shares one, and
`mixed` otherwise. It must not be used to infer the source of a specific
property.

## Element IDs

Corridor, junction, and vertiport IDs are the semantic IDs from the authored
Digital Airspace Network (`corridor_id` for corridors, `node_id` for junctions
and vertiports), not raw JOSM/OSM numeric IDs. Request and
vehicle IDs are runtime identifiers. A vehicle exposes the request that caused
it to be created through `aci.vehicle.getRequestID(vehicleID)`.

## Method Conventions

- `get...` methods are read-only and have no operational side effects.
- State-changing methods are typed commands and return a structured result
  dictionary; invalid IDs, states, routes, units, or values fail explicitly.
- **Read-model field names carry no SI unit suffix.** Every field of a
  snapshot, response, or decision record is in SI base units (seconds, metres,
  m/s, m/s^2, radians, joules, watts, kilograms, hertz), and the field name
  omits them: `position`, `speed`, `eta`, `closed_until`, `space_headway`,
  `energy_consumed`. A name spells out its unit only when the quantity is
  *not* in an SI base unit -- `capacity_veh_per_hour`, `density_veh_per_km`.
  The units themselves are documented per field, not encoded in the key.
  `tools/check_conventions.py` enforces this.
- **Method argument names keep their unit suffix** -- `speed_mps`,
  `duration_s`, `max_delay_s`. An argument is read at the call site with no
  surrounding document to consult, so the redundancy earns its place there;
  a field is read from a document that names its own units.
- Every persistent parameter/decision override has an explicit
  clear-to-baseline method. Route and destination methods are committed
  Vehicle commands rather than reversible parameter overlays. `open()` is
  itself an override and is therefore different from clearing a closure
  override.

## What Is Not a Public Domain

- Demand is represented by individual objects in `aci.request`; request-list
  and summary methods provide aggregate demand information.
- Network information is available through the element domains and the
  simulation snapshot.
- Operational models and contingency management are not special command
  domains. Their effects are observed or overridden through request, vehicle,
  corridor, junction, vertiport, and environment methods.
- Offline performance metrics remain output-file products. A small set of
  live counters is available from `aci.simulation.getStatistics()`.
- Route information and supported route changes are attached to requests and
  vehicles; there is no separate route domain in the initial API.

## Connection Model

ACI is the only supported external real-time control interface. Browser
visualization is a viewer, not another public control surface.
