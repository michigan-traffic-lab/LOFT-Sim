# Shared base map

`ann_arbor_north_campus.osm` is an OpenStreetMap extract of North Campus,
Ann Arbor. It is **display data only**: buildings, roads and trees drawn
underneath the airspace network by the viewers.

It is not a simulation input. `AirspaceNetwork.load_osm()` reads it through
`context_osm_file` and turns it into a `buildings` list; that list reaches
only `loft/ui/visualization.py` (the VisPy viewer) and, as raw text, the
browser viewer's background layer. The simulation frame, the map extent and
every model input come from the scenario's own
`network/airspace_network_enriched.osm`. Deleting this file changes nothing a
simulation computes — the viewers simply draw no buildings.

Scenarios point at it with `background_osm_file` in their
`simulation_config.xml`:

```xml
<input>
  <network_file value="../network/airspace_network_enriched.osm"/>
  <background_osm_file value="../../../basemap/ann_arbor_north_campus.osm"/>
</input>
```

It lives here rather than inside each scenario because it is 14 MB and both
maintained scenarios cover the same geography. A scenario that needs a
different base map should ship its own next to its network and point
`background_osm_file` at that instead; the option takes any path.
