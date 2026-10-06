---
layout: default
title: Routes and Smoothing
permalink: /airspace-editor/network-editing/routes-and-smoothing/
---

# Routes and Smoothing

## Draw the Raw Network

1. Select the editable `airspace_network.osm` layer.
2. Click the JOSM drawing tool.
3. Click each waypoint location on the map.
4. Double-click or press `Esc` to finish the line.
5. Save the layer.

At this stage the nodes and ways are raw JOSM geometry. Apply LOFT presets to
turn them into corridors, vertiports, and other airspace objects.

![Draw waypoint geometry]({{ '/figures/editor/draw-waypoints.webp' | relative_url }})

## Create Corridors and Vertiports

1. Select a drawn way.
2. Right-click the map and choose **Create from LOFT Preset > Corridor**.
3. Fill or accept the preset fields.
4. Click **Apply Preset**.
5. Select the terminal nodes.
6. Right-click and choose **Create from LOFT Preset > Vertiport**.
7. Save the layer.

You can also reach these presets from
**Presets > LOFT-Edit Objects > Airspace** in the top menu.

![Create corridors and vertiports]({{ '/figures/editor/create-corridors.webp' | relative_url }})

## Preview Smoothing

1. Open **Configuration > Configure Corridor Smoothing**.
2. Select the smoothing method.
3. Enter the smoothing parameters.
4. Click **OK**. LOFT-Edit writes `config/additional.xml` and opens the
   smoothing preview (the **Smoothed Corridor Overlay** layer); with **Enable
   smoothing** unticked it closes the preview instead.
5. Use **Visualization > Smoothing Preview** to close the preview or bring it
   back.
6. Inspect the generated preview layer.

![Open the smoothing preview]({{ '/figures/editor/smoothing-preview.webp' | relative_url }})

## Create a Route

1. Select the corridor ways in travel order: click the first one, then
   Ctrl+click the rest. The members of the relation are the selection, in that
   order.
2. Right-click the selected corridor geometry. Choose **Create Route** for one
   corridor or **Create Route from Selection** for multiple corridors.
3. Enter or keep the generated `route_id`.
4. Click **OK**.
5. Confirm that the new relation appears in the JOSM **Relations** panel, and
   that its members are the corridors you selected, in order.

![Right-click menu over two selected corridors, with Create Route from Selection highlighted between Create from LOFT Preset and Combine Ways]({{ '/figures/editor/create-route-menu.webp' | relative_url }})

Select the new relation in the **Relations** panel to preview its complete
corridor sequence on the map.

![Preview the selected route relation]({{ '/figures/editor/route-relation-selected.webp' | relative_url }})
