---
layout: page
title: Junction Domain
permalink: /aci/junction-domain/
---

The junction domain represents controlled crossing, merging, and diverging
points. The public term is **junction**; the broader internal network-node type
is not exposed as an ACI domain.

## Retrieve Information

| Information | Python method |
| --- | --- |
| Junction IDs | `aci.junction.getIDList()` |
| Junction count | `aci.junction.getCount()` |
| Complete JSON-compatible state | `aci.junction.getSnapshot(junctionID)` |
| Junction type | `aci.junction.getType(junctionID)` |
| 3D position | `aci.junction.getPosition3D(junctionID)` |
| Incoming corridors | `aci.junction.getIncomingCorridorIDs(junctionID)` |
| Outgoing corridors | `aci.junction.getOutgoingCorridorIDs(junctionID)` |
| Vehicles in the control zone | `aci.junction.getVehicleIDs(junctionID)` |
| Current queue | `aci.junction.getQueue(junctionID)` |
| Occupancy | `aci.junction.getOccupancy(junctionID)` |
| Effective closure state, reason, and source | `aci.junction.getClosure(junctionID)` |
| Closure source only | `aci.junction.getClosureSource(junctionID)` |
| Effective tactical rule | `aci.junction.getTacticalRule(junctionID)` |
| Tactical-rule source | `aci.junction.getTacticalRuleSource(junctionID)` |
| All property sources | `aci.junction.getControlSources(junctionID)` |
| Aggregate source (`mixed` when they differ) | `aci.junction.getControlSource(junctionID)` |

## Change State

| Command | Python method |
| --- | --- |
| Set an ACI closed override | `aci.junction.close(junctionID, duration=None, reason="aci")` |
| Set an ACI open override | `aci.junction.open(junctionID, reason="aci")` |
| Return to baseline closure state | `aci.junction.clearClosureOverride(junctionID)` |
| Override the local tactical rule | `aci.junction.setTacticalRule(junctionID, rule)` |
| Return to the operation-strategy/internal rule | `aci.junction.clearTacticalRule(junctionID)` |

As with corridors, `open()` creates an explicit open override;
`clearClosureOverride()` restores the current baseline.

`duration=None` keeps a closure override active until it is cleared; a
finite positive duration expires automatically, and a zero, negative, or
non-finite duration is rejected. Tactical `rule` is either
`fcfs` or `uncontrolled`. The uncontrolled baseline removes ordinary FCFS
sequencing but retains the non-bypassable hard node-conflict guard.

The property-source map has separate `closure` and `tactical_rule` entries, so
a tactical-rule override never makes an internal closure appear to come from
ACI.

Successful commands return `ok`, `action`, `target_id`, and `time` together
with command-specific values. Invalid commands raise `ACIException` without a
partial state change.
