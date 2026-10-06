---
layout: default
title: CNS Infrastructure Structure
permalink: /airspace-editor/cns-infrastructure-structure/
---

# CNS Infrastructure Structure

This page summarizes the CNS infrastructure layer. A CNS site is a
GEOGRAPHIC OBJECT, so its position and every vendor-level device parameter
live together on one `<node>` of `network/infrastructure.osm` — an ordinary
`.osm` layer that JOSM opens next to the airspace network. The scenario wires
it up as `input.infrastructure_file` in `simulation_config.xml`, and LOFT-Sim
reads that layer directly and derives the support conditions at session start
(`loft.environment.infrastructure`).

From placing a site in the editor to its effect in the simulation:

1. **Place a site in LOFT-Edit** from **Presets > LOFT-Edit Objects >
   Infrastructure**, or right-click an isolated node on the infrastructure
   layer and choose **Create from LOFT Preset**. The three site presets are:
   - Communication Site (`node_type=comm_site`)
   - Navigation Site (`node_type=nav_site`)
   - Surveillance Site (`node_type=surv_site`)
2. **The site is stored on `network/infrastructure.osm`** (one JOSM layer):
   one node per site with lat/lon, `node_id`, and `node_type`, plus every
   device parameter as an ordinary node tag.
3. **LOFT-Sim reads the layer at session start** through
   `input.infrastructure_file`, directly and with no join against any other
   file.
4. **The site's model evaluates it**, which produces the simulation effect:

| Site | Model | Simulation effect |
| --- | --- | --- |
| Communication (`comm_site`) | PPP 2D SINR + simplified cellular C2 | Message delay, message loss, state update frequency |
| Navigation (`nav_site`) | Single-base RTK-like correction | Ownship position, velocity, and altitude uncertainty |
| Surveillance (`surv_site`) | Remote ID receiver + UTM forwarding | Traffic track availability, track delay, track uncertainty |

Core flow:

```text
LOFT-Edit site (node on network/infrastructure.osm, canonical SI-implicit keys)
  -> simulation_config.xml input.infrastructure_file
  -> LOFT-Sim derives support at session start (per-corridor quality +
     network-aggregate uncertainty)
  -> LOFT-Sim uncertainty effects
```

`airspace_network.osm` carries ZERO infrastructure content, `additional.xml`
has no site sections, and there is no join with any other file. The former
two-file contract (minimal site nodes in the network plus
`<communication_sites>` / `<navigation_sites>` / `<surveillance_sites>`
sections in `additional.xml`) is retired, as are the point-level
`infrastructure_support_points.json` sidecar and
`input.infrastructure_support_file`; strict simulator config validation
rejects them. LOFT-Edit does not convert a project written in that layout:
re-create its sites in `network/infrastructure.osm` with
**Presets > LOFT-Edit Objects > Infrastructure** and remove the retired site
sections and keys.

Parameter keys carry no unit suffix; each key has one fixed unit (metres,
seconds, dBm, dB, Hz and so on), listed under
[CNS Site Tags]({{ '/airspace-editor/reference/tags-and-relations/' | relative_url }}#cns-site-tags)
rather than encoded in its name.

Short distinction:

| Site | Main Question | Main Effect |
| --- | --- | --- |
| Communication (`comm_site`) | Are messages transmitted well? | Message delay, loss, and update frequency |
| Navigation (`nav_site`) | Is ownship positioning accurate? | Position, velocity, and altitude uncertainty |
| Surveillance (`surv_site`) | Can other UAV tracks be observed? | Track availability, delay, and uncertainty |
