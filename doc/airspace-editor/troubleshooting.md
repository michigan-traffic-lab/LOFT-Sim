---
layout: default
title: Troubleshooting
permalink: /airspace-editor/troubleshooting/
---

# Troubleshooting

## JOSM Jar Not Found

Install JOSM, or set `JOSM_JAR` to its jar. This error concerns JOSM itself,
not the already-built plugin jar.

## LOFT-Sim Import or Contract Error

The Editor and LOFT-Sim share one Python vocabulary and must be updated
together. Pull both repositories, install the current simulator checkout into
the launcher's Python environment, and run:

```powershell
python tools/check_setup.py
```

Do not add fallback spellings when a simulator import fails. An old binding can
otherwise make the Editor write files the current simulator rejects.

## Existing Project Is Rejected

Choose the project folder, not a file. It must contain `scenario.json` and
`network/airspace_network.osm`. Use JOSM's **File > Open** for a standalone OSM
document.

## Imagery Menu Is Empty

Refresh providers in JOSM's imagery preferences and check network/proxy access.
A background OSM is vector context, not aerial imagery.

## An Old Enriched Layer Is Open

Current workflows use `airspace_network.osm` directly. Close generated enriched
layers from old projects and use the **Auto-Split Corridors** sidebar action for
topology normalization. No Enrich step is required.

## Save Reports an Incomplete Upload

For local project layers, select **Save** and clear **Upload** in JOSM's exit
dialog. A local file may save successfully while JOSM separately fails to upload
its negative-ID objects to an OSM server.

## Validation Report Does Not Open

Run **Validation > Validate** first. Then click **Open Report** in
**Validation Results**, or use **Validation > Open Validation Report**. Check the
reported file path and the operating system's browser association if no browser
opens.

## Demand Does Not Highlight a Route

The flow's `route` value must equal one unique relation's `route_id`. OD flows
has no fixed authored route until LOFT-Sim resolves it, so it cannot highlight a
route relation in the same way.

## A Flow Uses `route_id`

Change the flow attribute to `route`. `route_id` belongs on the OSM relation;
the current demand loader rejects the retired flow-side spelling.

## An Overlay Is Missing or Grey

Confirm the source project layer is open and active, then regenerate the overlay
from **Visualization**. Only the topmost visible corridor line overlay controls
the corridor colors and legend. A background OSM layer is not a satellite layer.
