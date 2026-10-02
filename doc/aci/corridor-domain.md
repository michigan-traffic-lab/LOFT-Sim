---
layout: page
title: Corridor Domain
permalink: /aci/corridor-domain/
---

The corridor domain exposes authored 3D paths and their current operational
state. IDs are semantic `corridor_id` values from the network file.

## Baseline and Override

Closures, speed restrictions, capacity, and tactical rules may have an
operation-strategy or internal-model baseline and an ACI override. Retrieval
methods report the effective value and its source where applicable.

`open(corridorID)` is an explicit ACI **open override**. It differs from
`clearClosureOverride(corridorID)`, which removes ACI's opinion and restores the
current internal/XML closure state. The same clear-to-baseline principle
applies to restrictions, capacity, and tactical rules.

## Retrieve Information

| Information | Python method |
| --- | --- |
| Corridor IDs | `aci.corridor.getIDList()` |
| Corridor count | `aci.corridor.getCount()` |
| Complete JSON-compatible state | `aci.corridor.getSnapshot(corridorID)` |
| 3D path length | `aci.corridor.getLength(corridorID)` |
| 3D waypoint shape | `aci.corridor.getShape3D(corridorID)` |
| Start element | `aci.corridor.getFromElementID(corridorID)` |
| End element | `aci.corridor.getToElementID(corridorID)` |
| Vehicles currently on the corridor | `aci.corridor.getVehicleIDs(corridorID)` |
| Current vehicle occupancy/count | `aci.corridor.getOccupancy(corridorID)` |
| Density (`vehicle/km`) | `aci.corridor.getDensity(corridorID)` |
| Flow (`vehicle/hour`) | `aci.corridor.getFlow(corridorID)` |
| Effective speed limit | `aci.corridor.getSpeedLimit(corridorID)` |
| Speed-limit source | `aci.corridor.getSpeedLimitSource(corridorID)` |
| Effective operational restriction | `aci.corridor.getEffectiveRestriction(corridorID)` |
| Effective capacity (`vehicle/hour`) | `aci.corridor.getCapacity(corridorID)` |
| Capacity source | `aci.corridor.getCapacitySource(corridorID)` |
| Effective closure state, reason, and source | `aci.corridor.getClosure(corridorID)` |
| Closure source only | `aci.corridor.getClosureSource(corridorID)` |
| Effective tactical rule | `aci.corridor.getTacticalRule(corridorID)` |
| Tactical-rule source | `aci.corridor.getTacticalRuleSource(corridorID)` |
| All property sources | `aci.corridor.getControlSources(corridorID)` |
| Aggregate source (`mixed` when they differ) | `aci.corridor.getControlSource(corridorID)` |

The 3D shape is the flight path used by vehicle execution. Vertical motion is
derived from this geometry; it is not inferred from any special corridor tag.

`getControlSources()` returns separate entries for `closure`, `speed_limit`,
`capacity`, and `tactical_rule`. Changing one property through ACI does not
change the reported source of the other properties.

## Change State

| Command | Python method |
| --- | --- |
| Set an ACI closed override | `aci.corridor.close(corridorID, duration=None, reason="aci")` |
| Set an ACI open override | `aci.corridor.open(corridorID, reason="aci")` |
| Return to baseline closure state | `aci.corridor.clearClosureOverride(corridorID)` |
| Set a speed restriction | `aci.corridor.setSpeedRestriction(corridorID, speed)` |
| Return to baseline speed restriction | `aci.corridor.clearSpeedRestriction(corridorID)` |
| Override capacity (`vehicle/hour`) | `aci.corridor.setCapacity(corridorID, capacity_veh_per_hour)` |
| Return to baseline capacity | `aci.corridor.clearCapacity(corridorID)` |
| Override the local tactical rule | `aci.corridor.setTacticalRule(corridorID, rule)` |
| Return to the operation-strategy/internal rule | `aci.corridor.clearTacticalRule(corridorID)` |

Typed methods make the scope, units, validation, and clearing behavior explicit.
There is no generic corridor parameter store in the public ACI.

`duration=None` closes the corridor for the rest of the run
(`getClosure()["closed_until"]` reports the run end time) until
`clearClosureOverride()`; a finite positive duration expires automatically and
reveals the latest internal closure state. `open()` likewise remains an ACI
open override until it is cleared. Closure durations, speed restrictions, and
capacity overrides must be finite and greater than zero. Tactical `rule` is one of `newell`,
`idm`, or `constant_speed`; hard separation remains active for every rule.

Successful state-changing calls return a dictionary containing at least `ok`,
`action`, `target_id`, and `time`, plus command-specific effective values.
Invalid IDs, values, or rules raise `ACIException` without partially changing
the target.
