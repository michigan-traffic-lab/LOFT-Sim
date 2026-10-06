---
layout: default
title: Airspace Objects
permalink: /airspace-editor/network-editing/objects/
---

# Airspace Objects

## Where the Objects Come From

JOSM's `Presets` menu carries the `LOFT-Edit Objects` palette in three
categories. Nodes and ways are classified with presets; routes can also be
created directly from a map selection.

| Category | Holds |
| --- | --- |
| `Airspace` | Vertiports, contingency landing sites, branch nodes, corridors, and terminal links. |
| `Infrastructure` | Communication, navigation, and surveillance sites. |
| `Route` | Alternative preset-based route relation creation. |

The plugin finishes objects created from presets by minting `node_id` or
`corridor_id`, stamping required attributes, and normalizing a site's active
model block. For routes, select corridor ways and use the map context action
**Create Route** or **Create Route from Selection**.

Demand is not in the palette. A demand flow is a row in
`config/demand_config.xml`, not a map object, and it is created in the
`Demand Panel` with `Add` and removed with `Delete`; select a flow and edit its attributes in
JOSM's native `Tags/Memberships` panel.

## The Object Schema Panel

The help button in the panel's title bar (tooltip: *Open this panel's page on
the documentation website*) opens this section. Step-by-step use of the panel
is on the
[Object Schema Panel]({{ '/airspace-editor/user-guide/schema-panel/' | relative_url }})
page.

`Object Schema` is the sidebar panel that lists the **complete** attribute set of
whatever is selected - not just the tags the file happens to carry, but every
attribute the object has, with the value the simulator would use for each one
that is unset. This is what makes the
[minimal-tagging rule]({{ '/airspace-editor/reference/tags-and-relations/' | relative_url }}#minimal-tagging-rule)
usable: a file that
carries only its required tags is not a file that hides its options, because the
panel shows them all. Leaving defaults unwritten would hide them if
Tags/Memberships were the only place to look, because that panel can only show
tags that exist.

Open it from **Windows > Object Schema**; it docks alongside Tags/Memberships,
Selection, and Relations. The panel follows the current selection rather than
object creation, so an object created last week inspects exactly like one
created a second ago.

Each row states where its value comes from:

| Source | Meaning |
| --- | --- |
| `required` | Always written, and it cannot be cleared. |
| `set by you` | Present in the file, and kept verbatim - including when it equals the simulator's own value. |
| `simulator default` | Not in the file. The value shown is inherited from the simulator, which supplies it silently at load time. Rendered grey and italic, the way the panel greys a row nothing is written for. |

Type a value into a `simulator default` row and it becomes yours: the panel writes
it out, and the row turns into `set by you`. Editing a row writes the tag through
an undoable command; blanking a row deletes the tag and the row goes back to
`simulator default`. Selecting several objects of the same type shows the shared
schema, renders disagreeing values as `<differs>`, and applies an edit to the
whole selection. An empty selection and a mixed-type selection each show an
explicit message.

This is also the surface for a corridor's intermediate nodes - the waypoints,
which the palette does not offer as an object because they are the corridor's
geometry - and for CNS sites on the infrastructure layer.

Every row is a real OSM tag of the selected object. Operation strategy is not
part of the airspace network and this editor has no vocabulary for it. It lives
in `config/operation_strategy.xml`, which **Configuration > Write Simulation
Config** rewrites every time it runs, so hand edits to that file are overwritten
the next time the dialog is used.

The preset creation dialog is a second discovery surface: it still lists the
complete schema, with each optional field labelled `[unset = X]`. Leaving those
fields blank and clicking **Apply Preset** is the normal path and produces a
valid object with the minimal tag set.

## Node Objects

Point assets use `node_type` and `node_id`.

| Object | Purpose |
| --- | --- |
| `vertiport` | Route origin or destination and takeoff/landing facility. |
| `cont_site` | Emergency-only landing location. It is not a normal OD origin. |
| `intersection` | Multi-branch connection in the corridor graph. Created with the **Controlled Node** preset; in ACI a controlled node is a *junction* (`aci.junction`). |
| `diverging_point` | A branch point where traffic can split. |
| `waypoint` | A corridor's intermediate shape point. Never created on its own; see below. |

Only the object roles other than `waypoint` are in the palette. `waypoint` is not, because it is
geometry rather than an object: you draw a corridor and its intermediate nodes
**are** its waypoints. It stays in the vocabulary for two reasons - it is the
value the simulator reads when a node carries no `node_type` at all, and the
`Object Schema` panel renders its attribute table when you select one - but
"create a waypoint" would only produce a node that means nothing by itself.

CNS infrastructure does not appear in this list. A comm, nav, or surv site is a
node of a different layer entirely; see [Infrastructure Storage](#infrastructure-storage) below.

## Way Objects

Corridor ways carry `corridor_id` and are classified by `way_type`, the canonical structural class and the only way classification anything is keyed on.

| `way_type` | Purpose |
| --- | --- |
| `corridor` | En-route airspace corridor. The default class. |
| `vertiport_terminal` | Arrival/departure segment adjacent to a vertiport. |

Set `way_type` explicitly on every way: a way that omits it silently loads as a plain `corridor`.

The older `corridor_type`, `priority_corridor`, and `direction` tags are retired.
Use `way_type` for structural class and OSM way node order for direction.

## Shared Attributes

Presets and the Object Schema panel expose nominal speed, vehicle access,
geofencing buffer, altitude, smoothing controls, and the model-specific fields
the current schema permits.

Creation writes the minimum: the class discriminator plus the attributes the schema marks required. A new vertiport carries exactly `node_type=vertiport`, an auto-minted `node_id` (`n0`, `n1`, ... in creation order) and `altitude=0`. A contingency landing site carries `node_type=cont_site`, `node_id`, `altitude=0`, `vehicle_access=all`, and `max_landing_rate_per_hour=10`; it is landing-only and should not be used as an ordinary OD origin. A new corridor carries exactly `way_type=corridor` and an auto-minted `corridor_id` (`c0`, `c1`, ...). Corridors have no altitude attribute at all; altitude lives on the way's nodes.

Every other attribute stays unwritten and the simulator applies its own value at load time. A network carrying only the required tags loads without a single warning and simulates identically to one that spells every default out.

An attribute you do set is written even when its value equals the simulator default. OSM tags carry no "explicitly set" bit, so the editor never infers intent: a tag in the file was chosen by someone.

## Infrastructure Storage

A CNS site is a geographic object, so its position and its vendor-level device parameters live together on one `<node>` of `network/infrastructure.osm`. That is an ordinary `.osm` layer, opened next to the airspace network, wired up as `input.infrastructure_file` and read directly by the simulator. Site node types are `comm_site`, `nav_site`, and `surv_site`.

`airspace_network.osm` carries zero infrastructure content, and there is no join with any other file: everything about a site is on the site's own node, where the tag panel can show and edit it.

Sites follow the same minimal-tagging rule as the airspace network. Creating one writes `node_type`, the generated `node_id`, the model key (`comm_model` / `nav_model` / `surv_model`, which selects the parameter block the simulator evaluates) and `coverage_radius` — nothing else. Every other device parameter is left unwritten and the simulator applies its own value at load time; the `Object Schema` panel covers the infrastructure layer, so unwritten parameters stay visible and editable there.

`coverage_radius` is required rather than optional because the simulator defaults it to 0, and under `radius_decay` a radius of 0 means zero quality at every distance. Leaving it out would switch the site off, not inherit anything, so the editor always writes it and the validator treats its absence as an error.

See [CNS Infrastructure]({{ '/airspace-editor/configuration/cns-infrastructure/' | relative_url }}) for the parameter vocabulary.
