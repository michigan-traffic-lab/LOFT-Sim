---
layout: default
title: Network Authoring
nav_title: Network
permalink: /airspace-editor/network-authoring/
---

# Network Authoring

The editable network is stored in `network/airspace_network.osm`. JOSM nodes
represent point objects and waypoints; JOSM ways represent corridors and
vertiport terminal links; JOSM relations represent routes.

## Recommended Order

1. Place vertiports and other terminal nodes.
2. Draw corridor centerlines in their intended direction.
3. Apply the appropriate corridor and node presets.
4. Add intersections, diverging points, CNS infrastructure, or contingency
   landing sites where needed.
5. Press the **Auto-Split Corridors** button in JOSM's left sidebar.
6. Configure smoothing before creating routes.

## Direction

A way's node order determines corridor direction. Draw from origin toward destination, or reverse the way in JOSM before creating routes. Route relation member order then defines the route path.

## Editing Rules

- Keep the background map on a separate layer.
- Use typed identifiers: `node_id`, `corridor_id`, and `route_id`.
- Split a way when only one segment should be a vertiport terminal link or a different corridor class.
- Apply semantic tags through presets. Presets write only the required attributes, so use the `Object Schema` panel (`Windows > Object Schema`) to see and edit the rest; Tags/Memberships still works for tags that already exist.

## Related Pages

- [Airspace Objects]({{ '/airspace-editor/network-authoring/objects/' | relative_url }})
- [Routes and Smoothing]({{ '/airspace-editor/network-authoring/routes-and-smoothing/' | relative_url }})
- [Tags and Relations]({{ '/airspace-editor/reference/tags-and-relations/' | relative_url }})
