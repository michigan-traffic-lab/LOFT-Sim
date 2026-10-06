---
layout: default
title: User Guide
nav_title: User Guide
permalink: /airspace-editor/user-guide/
---

# User Guide

The User Guide groups LOFT-Edit's day-to-day functions by task.

## Main Workflow

<div class="docs-grid">
  <article class="docs-card">
    <h3>End-to-End Workflow</h3>
    <p>Follow the full path from project creation to a LOFT-Sim-ready export package.</p>
    <a href="{{ '/airspace-editor/user-guide/end-to-end/' | relative_url }}">Open the end-to-end workflow</a>
  </article>
</div>

## Build the Network

<div class="docs-grid">
  <article class="docs-card">
    <h3>Drawing</h3>
    <p>Draw raw nodes and ways, control direction, split segments, and combine geometry.</p>
    <a href="{{ '/airspace-editor/user-guide/draw-network/' | relative_url }}">Open draw network</a>
  </article>
  <article class="docs-card">
    <h3>Presets</h3>
    <p>Turn selected geometry into corridors, vertiports, branch nodes, terminal links, and infrastructure objects.</p>
    <a href="{{ '/airspace-editor/user-guide/presets/' | relative_url }}">Open presets</a>
  </article>
  <article class="docs-card">
    <h3>Airspace Objects</h3>
    <p>Understand vertiports, contingency landing sites, corridors, terminal links, branch nodes, and CNS sites.</p>
    <a href="{{ '/airspace-editor/network-editing/objects/' | relative_url }}">Open airspace objects</a>
  </article>
</div>

## Prepare the Scenario

<div class="docs-grid">
  <article class="docs-card">
    <h3>Create Routes</h3>
    <p>Create ordered route relations, check direction, and keep route IDs stable.</p>
    <a href="{{ '/airspace-editor/user-guide/create-routes/' | relative_url }}">Open create routes</a>
  </article>
  <article class="docs-card">
    <h3>Demand Panel</h3>
    <p>Add and delete demand flows, then review or change their attributes through JOSM's Tags/Memberships panel.</p>
    <a href="{{ '/airspace-editor/user-guide/edit-demand/' | relative_url }}">Open the Demand Panel page</a>
  </article>
</div>

## Review the Project

<div class="docs-grid">
  <article class="docs-card">
    <h3>Validation</h3>
    <p>Interpret strict errors, soft warnings, informational defaults, and reports.</p>
    <a href="{{ '/airspace-editor/user-guide/validate/' | relative_url }}">Open validate</a>
  </article>
  <article class="docs-card">
    <h3>Filter Objects</h3>
    <p>Use JOSM's native Filter panel with common LOFT tag queries.</p>
    <a href="{{ '/airspace-editor/user-guide/filter-objects/' | relative_url }}">Open filter objects</a>
  </article>
  <article class="docs-card">
    <h3>Visualization</h3>
    <p>Inspect altitude, route-demand flow, CNS coverage, and the smoothing preview.</p>
    <a href="{{ '/airspace-editor/visualization/' | relative_url }}">Open visualization</a>
  </article>
</div>

## Export

After configuration and validation, export one self-contained simulation
package. See [Export Package]({{ '/airspace-editor/user-guide/export-package/' | relative_url }})
for the operation steps and [Project Structure]({{ '/airspace-editor/reference/project-structure/' | relative_url }})
for the files passed to LOFT-Sim.
