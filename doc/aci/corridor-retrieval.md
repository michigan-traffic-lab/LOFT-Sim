---
layout: page
title: Corridor Domain — Retrieve Information
permalink: /aci/corridor-retrieval/
---

[Corridor domain overview](../corridor-domain/) · [Change corridor state](../corridor-state/)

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
derived from this geometry; it is not inferred from a special
`vertiport_interface` corridor type.

`getControlSources()` returns separate entries for `closure`, `speed_limit`,
`capacity`, and `tactical_rule`. Changing one property through ACI does not
change the reported source of the other properties.
