---
layout: default
title: LOFT-Edit Configuration Files
nav_title: Configuration
permalink: /airspace-editor/configuration/
---

# Configuration Files

Use these pages to understand the files LOFT-Edit writes. For click-by-click
operations, use the [User Guide]({{ '/airspace-editor/user-guide/' | relative_url }}).

## Pages

<div class="docs-grid">
  <article class="docs-card"><h3>Demand</h3><p>Vehicle types and route/OD flows in <code>demand_config.xml</code>.</p><a href="{{ '/airspace-editor/configuration/demand/' | relative_url }}">Demand configuration</a></article>
  <article class="docs-card"><h3>Simulation Config</h3><p>Strategic layer, tactical defaults, contingency settings, inputs, runtime, outputs, intervals, and seeds.</p><a href="{{ '/airspace-editor/configuration/simulation-config/' | relative_url }}">Simulation configuration</a></article>
  <article class="docs-card"><h3>CNS Infrastructure</h3><p>Communication, navigation, and surveillance site nodes in <code>infrastructure.osm</code>.</p><a href="{{ '/airspace-editor/configuration/cns-infrastructure/' | relative_url }}">CNS infrastructure</a></article>
  <article class="docs-card"><h3>Smoothing</h3><p>Global smoothing in <code>additional.xml</code> and optional node controls.</p><a href="{{ '/airspace-editor/configuration/smoothing/' | relative_url }}">Smoothing configuration</a></article>
</div>

## File Ownership

| File | Main responsibility |
| --- | --- |
| `config/demand_config.xml` | `<vTypes>` plus route and OD `<flow>` records. |
| `config/simulation_config.xml` | Planning mode, input references, runtime, and output definitions. |
| `config/additional.xml` | Global network smoothing and supported additional records. |
| `network/infrastructure.osm` | CNS site locations, model selectors, and model parameters. |
| `config/operation_strategy.xml` | Optional operational/planning strategy. |

Current projects do not define vehicle types in `additional.xml` or
`vehicle_profiles.json`, and CNS sites do not belong in `additional.xml`.
