---
layout: default
title: Demand Panel
permalink: /airspace-editor/user-guide/edit-demand/
---

# Edit Demand

Demand is stored in `config/demand_config.xml` as one `<flows>` list. Use an
OD flow when LOFT-Sim should resolve a path between an origin and destination.
Use a route flow when traffic must follow an authored route relation exactly.

## Add Flows

1. Open **Windows > Demand Panel** if the panel is hidden.
2. Click **Add**.
3. Choose **OD flow (origin/destination)** or **Route flow (existing route)**.
4. Select the path, choose the arrival model and source, and enter the demand
   value. The Editor automatically fills available IDs, supported choices, and
   common defaults from the current scenario.
5. Click **Save Demand**.
6. Repeat **Add** for each additional flow.

![Choose OD or route flow]({{ '/figures/editor/add-flow-dialog.png' | relative_url }})

### Route Flow

1. Select **Route flow (existing route)**.
2. Select a route, choose the arrival model and source, and enter its value.
3. Add more rows when needed, then click **Save Demand**.

The route list and common values are filled automatically. Leave **Flow ID**
blank to generate one, and change optional values only when the flow needs a
specific override.

![Edit route flow]({{ '/figures/editor/edit-flow-panel.png' | relative_url }})

### OD Flow

1. Select **OD flow (origin/destination)**.
2. Select origin and destination vertiports. The dialog uses their Vertiport
   IDs, stored as `node_id`, and highlights the selected endpoints on the map.
3. Choose the arrival model and source, enter its value, and click **Save
   Demand**.

The origin, destination, and common values are filled automatically from the
current network. Change optional values only when the flow requires a specific
override.

An OD flow does not create a route relation. LOFT-Sim resolves its path when it
loads or runs the scenario.

## Demand Panel

Use the panel to inspect, highlight, change, or remove saved flows.

The Demand Panel intentionally has only **Add** and **Delete** buttons.

1. Click a saved flow in the Demand Panel to select it and highlight its
   referenced route or OD endpoints.
2. Its attributes appear in JOSM's native **Tags/Memberships** panel.
3. Double-click a value there to change it.
4. The Editor validates the field, updates the in-memory mirror, and rewrites
   `config/demand_config.xml`.

The selected flow is represented by a temporary in-memory mirror so JOSM can
use its normal tag editor. It is not an OSM map object and the mirror is never
saved into `network/airspace_network.osm`.

To remove a flow, select it in the Demand Panel and click **Delete**.

![Demand Panel with a flow selected and its route highlighted]({{ '/figures/editor/demand-panel-flow-selected.webp' | relative_url }})

## Important Distinctions

- A route relation defines its identity with `route_id`; a route flow refers to
  it with the `route` attribute.
- A blank Flow ID is generated automatically. The dialog also supplies common
  values so optional fields normally need no manual editing.
- Route and OD flows may coexist in one `<flows>` list.
- **Demand Flow** visualization maps explicit route flows to corridors. It does
  not guess the runtime path of OD flows.
- Do not represent the same intended traffic once as route flow and again as OD
  flow unless the duplication is intentional.
