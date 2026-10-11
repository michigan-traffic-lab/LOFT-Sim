---
layout: page
title: Vertiport Domain
permalink: /aci/vertiport-domain/
---

The vertiport domain exposes terminal resources: pads, departure release,
arrival sequencing, queues, reservations, and automatically derived terminal
zones. No special corridor tag is required.

## Retrieve Information

| Information | Python method |
| --- | --- |
| Vertiport IDs | `aci.vertiport.getIDList()` |
| Vertiport count | `aci.vertiport.getCount()` |
| Complete JSON-compatible state | `aci.vertiport.getSnapshot(vertiportID)` |
| 3D position | `aci.vertiport.getPosition3D(vertiportID)` |
| Effective pad capacity | `aci.vertiport.getPadCapacity(vertiportID)` |
| Pad-capacity source | `aci.vertiport.getPadCapacitySource(vertiportID)` |
| Occupied pads | `aci.vertiport.getOccupiedPads(vertiportID)` |
| Departure queue | `aci.vertiport.getDepartureQueue(vertiportID)` |
| Arrival queue | `aci.vertiport.getArrivalQueue(vertiportID)` |
| Active reservations | `aci.vertiport.getReservations(vertiportID)` |
| Available release/arrival slots | `aci.vertiport.getAvailableSlots(vertiportID)` |
| Derived departure and arrival terminal zones | `aci.vertiport.getTerminalZones(vertiportID)` |
| Effective closure: `closed`, `closed_until`, `reason`, and `source` | `aci.vertiport.getClosure(vertiportID)` |
| Closure source only | `aci.vertiport.getClosureSource(vertiportID)` |
| Effective tactical rule | `aci.vertiport.getTacticalRule(vertiportID)` |
| Tactical-rule source | `aci.vertiport.getTacticalRuleSource(vertiportID)` |
| All property sources | `aci.vertiport.getControlSources(vertiportID)` |
| Aggregate source (`mixed` when they differ) | `aci.vertiport.getControlSource(vertiportID)` |

## Change State

| Command | Python method |
| --- | --- |
| Set an ACI closed override | `aci.vertiport.close(vertiportID, *, duration=None, reason="aci")` |
| Set an ACI open override | `aci.vertiport.open(vertiportID, *, reason="aci")` |
| Return to baseline closure state | `aci.vertiport.clearClosureOverride(vertiportID)` |
| Override pad capacity | `aci.vertiport.setPadCapacity(vertiportID, capacity)` |
| Return to baseline pad capacity | `aci.vertiport.clearPadCapacity(vertiportID)` |
| Override the local tactical/resource rule | `aci.vertiport.setTacticalRule(vertiportID, rule)` |
| Return to the operation-strategy/internal rule | `aci.vertiport.clearTacticalRule(vertiportID)` |

`open()` is an explicit ACI open override. Clearing the closure override
restores the internal/XML state, which may still be closed.

`duration=None` keeps a closure override active until it is cleared, through
the final step of the run; a finite positive duration expires automatically
(an expiry is not logged as an ACI intervention), and a zero, negative, or
non-finite duration is rejected. Pad capacity must be a
positive integer. Tactical `rule` is one of `newell`, `idm`, or
`constant_speed` and applies inside automatically derived terminal zones;
resource admission and hard safety constraints remain active for every rule.

`getControlSources()` reports `closure`, `pad_capacity`, and `tactical_rule`
independently. For example, an ACI pad-capacity override does not relabel the
closure or terminal tactical rule. The three normally come from different
sources, so the aggregate `getControlSource()` is usually `mixed` even before
any ACI command; check for `"aci"` in `getControlSources(vertiportID).values()`
instead.

`getReservations()` returns one record per active pad reservation:
`request_id`, `vehicle_id`, `resource_id`, `role`, `start`, `end`,
`protected_start` and `protected_end` (times in s). `getTerminalZones()`
returns one record per derived terminal zone: `corridor_id`, `role`
(`departure` or `arrival`), `start_distance` and `end_distance` (m along that
corridor).

Successful commands return `ok`, `action`, `target_id`, and `time` together
with command-specific values. Invalid commands raise `ACIException` without a
partial state change.
