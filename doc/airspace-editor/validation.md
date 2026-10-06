---
layout: default
title: Validation Review
nav_title: Validation Review
permalink: /airspace-editor/validation/
---

# Validation Review

Use **Validation > Validate** from the LOFT-Edit menus. That action
runs only the LOFT hard checks, then writes the findings into JOSM's
**Validation Results** window.

## Run and Inspect

1. Open **Validation > Validate**, or press **Validate** inside **Validation
   Results**. Only these two entry points run the LOFT checks; JOSM's own
   Validation action (`Shift+V` by default) still runs JOSM's generic OSM
   validator.
2. Read errors, warnings, and informational rows in **Validation Results**.
3. Click an object-linked finding to locate it on the map.
4. Use JOSM's **Fix** button when that finding provides a quick fix, such as
   minting missing semantic IDs or removing retired tags.
5. Click **Open Report**, or use **Validation > Open Validation
   Report**, for the full scenario-wide HTML report and soft diagnostics.

![The top Validation menu open, showing Validate and Open Validation Report]({{ '/figures/editor/validation-menu.webp' | relative_url }})

One run checks the current scenario across the network, infrastructure, demand,
and referenced configuration files, so you do not need to validate every layer
separately. A few LOFT tag rules are checked only by JOSM's own validator
(`Shift+V`), which checks only the active layer; run it once on each project
layer before export as well (see
[Rules Only the JOSM Validator Checks]({{ '/airspace-editor/user-guide/validate/' | relative_url }}#rules-only-the-josm-validator-checks)).

## Severity

| Level | Meaning |
| --- | --- |
| Error | The current loader contract rejects the input, or a required CNS radius is absent and the site would silently provide no support. |
| Warning | The project loads, but a value you set, a topology condition, a capacity assumption, or a clearance deserves review. |
| Info | A simulator default, successful loader notice, scenario inventory item, or other non-blocking fact. |

The `H` and `S` in a `LOFT-V-*` code identify rule families, not severity.
Several `H` checks are warnings or info. Soft `S` diagnostics are never errors.

Examples such as a missing optional `pad_count`, `nominal_speed`, or
`vehicle_access` are informational because the simulator supplies defaults.
A present but malformed `pad_count`, `nominal_speed`, or `geofencing_buffer`
is a warning: the simulator ignores the value and uses the default an absent
tag would get.
Missing required IDs, invalid altitude, malformed demand, and broken
cross-file references are errors.

Capacity and corridor-spacing checks use review assumptions and are warnings,
not loader errors.

See [Validation Rules Reference]({{ '/airspace-editor/reference/validation-rules/' | relative_url }})
for the rule IDs and fixes.

## Defaults and Quick Fixes

Optional defaults normally stay absent from the saved file. The **Object
Schema** panel shows inherited simulator values without materializing them.
Some hard findings can add or re-mint semantic IDs, or remove retired tags
(`LOFT-V-H36`) and unknown flow attributes (`LOFT-V-H43`), through JOSM's
undoable **Fix** command. Tags that only restate a default (`LOFT-V-S33`) are
listed in the HTML report for manual removal: soft diagnostics stay in the
report because they are review judgements rather than one-click edits.
