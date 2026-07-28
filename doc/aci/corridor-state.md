---
layout: page
title: Corridor Domain — Change State
permalink: /aci/corridor-state/
---

[Corridor domain overview](../corridor-domain/) · [Retrieve corridor information](../corridor-retrieval/)

| Command | Python method |
| --- | --- |
| Set an ACI closed override | `aci.corridor.close(corridorID, duration_s=None, reason="aci")` |
| Set an ACI open override | `aci.corridor.open(corridorID, reason="aci")` |
| Return to baseline closure state | `aci.corridor.clearClosureOverride(corridorID)` |
| Set a speed restriction | `aci.corridor.setSpeedRestriction(corridorID, speed_mps)` |
| Return to baseline speed restriction | `aci.corridor.clearSpeedRestriction(corridorID)` |
| Override capacity (`vehicle/hour`) | `aci.corridor.setCapacity(corridorID, capacity_veh_per_hour)` |
| Return to baseline capacity | `aci.corridor.clearCapacity(corridorID)` |
| Override the local tactical rule | `aci.corridor.setTacticalRule(corridorID, rule)` |
| Return to the operation-strategy/internal rule | `aci.corridor.clearTacticalRule(corridorID)` |

Typed methods make the scope, units, validation, and clearing behavior explicit.
There is no generic corridor parameter store in the public ACI.

`duration_s=None` creates an override that remains until
`clearClosureOverride()`; a finite positive duration expires automatically and
reveals the latest internal closure state. `open()` likewise remains an ACI
open override until it is cleared. Speed restrictions and capacity overrides
must be finite and greater than zero. Tactical `rule` is one of `newell`,
`idm`, or `constant_speed`; hard separation remains active for every rule.

Successful state-changing calls return a dictionary containing at least
`ok`, `action`, `target_id`, and `time_s`, plus command-specific effective
values. Invalid IDs, values, or rules raise `ACIException` without partially
changing the target.
