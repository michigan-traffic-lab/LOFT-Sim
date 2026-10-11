---
layout: default
title: Airspace Objects
permalink: /airspace-editor/network-editing/objects/
---

# Airspace Objects

The editable network is stored in `network/airspace_network.osm`. JOSM nodes
represent point objects and waypoints; JOSM ways represent corridors and
vertiport terminal links; JOSM relations represent routes. CNS sites are nodes
of a separate layer, `network/infrastructure.osm`.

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
**Create Route** or **Create Route from Selection** (see
[Create Routes]({{ '/airspace-editor/user-guide/create-routes/' | relative_url }})).

Demand is not in the palette. A demand flow is a row in
`config/demand_config.xml`, not a map object, and it is created in the
`Demand Panel` with `Add` and removed with `Delete`; select a flow and edit its attributes in
JOSM's native `Tags/Memberships` panel.

## The Object Schema Panel

The panel that lists every attribute of the selected object, inherited
simulator values included, has its own page:
[Object Schema Panel]({{ '/airspace-editor/user-guide/schema-panel/' | relative_url }}).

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

A way's node order is the corridor's direction. The older `corridor_type`,
`priority_corridor`, and `direction` tags are retired. Use `way_type` for
structural class and OSM way node order for direction.

## Shared Attributes

Presets and the Object Schema panel expose nominal speed, vehicle access,
geofencing buffer, altitude, smoothing controls, and the model-specific fields
the current schema permits.

Creation writes the minimum: the class discriminator plus the attributes the schema marks required. A new vertiport carries exactly `node_type=vertiport`, an auto-minted `node_id` (`n0`, `n1`, ... in creation order) and `altitude=0`. A contingency landing site carries `node_type=cont_site`, `node_id`, `altitude=0`, `vehicle_access=all`, and `max_landing_rate_per_hour=10`; it is landing-only and should not be used as an ordinary OD origin. A new corridor carries exactly `way_type=corridor` and an auto-minted `corridor_id` (`c0`, `c1`, ...). Corridors have no altitude attribute at all; altitude lives on the way's nodes.

Every other attribute stays unwritten and the simulator applies its own value at load time. A network carrying only the required tags loads without a single warning and simulates identically to one that spells every default out.

An attribute you do set is written even when its value equals the simulator default. OSM tags carry no "explicitly set" bit, so the editor never infers intent: a tag in the file was chosen by someone.

## Infrastructure Storage

A CNS site is a geographic object, so its position and its device parameters
live together on one `<node>` of `network/infrastructure.osm`, an ordinary
`.osm` layer wired up as `input.infrastructure_file`. Site node types are
`comm_site`, `nav_site`, and `surv_site`; `airspace_network.osm` carries no
infrastructure content. Creating a site writes `node_type`, the generated
`node_id`, the model key and `coverage_radius`, and nothing else.

See [CNS Infrastructure]({{ '/airspace-editor/configuration/cns-infrastructure/' | relative_url }})
for the storage model, how a site reaches the simulation, and the parameter
vocabulary.
