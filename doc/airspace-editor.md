---
layout: default
title: LOFT-Edit
permalink: /airspace-editor/
---

<header class="docs-intro-header">
  <p class="docs-intro-tagline">Creating structured low-altitude airspace scenarios for LOFT-Sim</p>
  <h1 id="what-is-loft-edit"><svg class="docs-icon" aria-hidden="true"><use href="#i-pencil"/></svg>What is LOFT-Edit?</h1>
</header>

<section class="docs-intro-section" aria-labelledby="what-is-loft-edit">
  <p><strong>LOFT-Edit</strong> is the airspace-network and scenario editor of the LOFT-Sim platform. Built on <a href="https://josm.openstreetmap.de/">JOSM</a>, it gives you a map-based environment for drawing structured low-altitude airspace over a real base map, defining routes and traffic demand, writing the simulation configuration, reviewing the scenario with validation and visual overlays, and exporting a package that LOFT-Sim runs directly.</p>
  <p>A project keeps the airspace network, the CNS infrastructure layer, demand, smoothing settings and simulation configuration in separate files. The editor's menus, presets, side panels and overlays work on those files through one consistent interface, and the help buttons of the <strong>Object Schema</strong>, <strong>Demand Panel</strong> and <strong>Locate Object</strong> panels open the matching pages of this manual.</p>

  <figure class="docs-intro-figure">
    <img src="{{ '/figures/editor/sample-demo-project.webp' | relative_url }}" alt="LOFT-Edit showing the Ann Arbor North Campus sample scenario">
    <figcaption>LOFT-Edit with the sample scenario open: corridors, vertiports, routes, demand flows and CNS sites over the Ann Arbor North Campus base map.</figcaption>
  </figure>
</section>

<section class="docs-intro-section" aria-labelledby="loft-edit-workflow">
  <h2 id="loft-edit-workflow"><svg class="docs-icon" aria-hidden="true"><use href="#i-route"/></svg>Start here</h2>
  <div class="docs-user-links">
    <a href="{{ '/installation/' | relative_url }}#install-loft-edit"><strong><svg class="docs-icon" aria-hidden="true"><use href="#i-download"/></svg>Install</strong><span>Install LOFT-Edit from the <code>editor/</code> folder into the simulator's Python environment, and launch it.</span></a>
    <a href="{{ '/airspace-editor/user-guide/end-to-end/' | relative_url }}"><strong><svg class="docs-icon" aria-hidden="true"><use href="#i-rocket"/></svg>End-to-End Workflow</strong><span>The steps from a new project to an exported package and a LOFT-Sim run, each linked to its page.</span></a>
    <a href="{{ '/airspace-editor/user-guide/workflow-checklist/' | relative_url }}"><strong><svg class="docs-icon" aria-hidden="true"><use href="#i-check"/></svg>Workflow Checklist</strong><span>The editor window that marks which workflow steps the open project has done.</span></a>
    <a href="{{ '/airspace-editor/tutorials/real-world-project/' | relative_url }}"><strong><svg class="docs-icon" aria-hidden="true"><use href="#i-map"/></svg>Example Projects</strong><span>The Ann Arbor North Campus sample project, and the regional M-Air network.</span></a>
  </div>
</section>

<section class="docs-intro-section" aria-labelledby="loft-edit-documentation">
  <h2 id="loft-edit-documentation"><svg class="docs-icon" aria-hidden="true"><use href="#i-grid"/></svg>How-to</h2>
  <p>One page per editor task, in the order you typically do them. Each page covers the steps, the fields, screenshots and practical notes.</p>
  <div class="docs-user-links">
    <a href="{{ '/airspace-editor/user-guide/create-project/' | relative_url }}"><strong>Create a Project</strong><span>Start the launcher, create a project on a blank canvas, a real-world base map or the sample, and open it in JOSM.</span></a>
    <a href="{{ '/airspace-editor/user-guide/draw-network/' | relative_url }}"><strong>Drawing</strong><span>Draw the raw network, control way direction, split segments and combine geometry.</span></a>
    <a href="{{ '/airspace-editor/user-guide/presets/' | relative_url }}"><strong>Presets</strong><span>Turn selected geometry into corridors, vertiports, controlled and diverging nodes, terminal links and CNS sites.</span></a>
    <a href="{{ '/airspace-editor/user-guide/schema-panel/' | relative_url }}"><strong>Object Schema Panel</strong><span>Inspect and edit the complete attribute set of a selected object, including inherited simulator defaults.</span></a>
    <a href="{{ '/airspace-editor/configuration/cns-infrastructure/' | relative_url }}"><strong>CNS Infrastructure</strong><span>Place communication, navigation and surveillance sites and set their coverage models.</span></a>
    <a href="{{ '/airspace-editor/configuration/smoothing/' | relative_url }}"><strong>Smoothing</strong><span>Configure and preview operational corridor geometry without changing the source network.</span></a>
    <a href="{{ '/airspace-editor/user-guide/create-routes/' | relative_url }}"><strong>Create Routes</strong><span>Create ordered route relations from corridor ways and keep route IDs stable.</span></a>
    <a href="{{ '/airspace-editor/user-guide/edit-demand/' | relative_url }}"><strong>Demand Panel</strong><span>Create, inspect, highlight and delete origin-destination and route flows.</span></a>
    <a href="{{ '/airspace-editor/configuration/simulation-config/' | relative_url }}"><strong>Simulation Configuration</strong><span>Choose the strategic layer, run length, seed and outputs; the editor writes the configuration files.</span></a>
    <a href="{{ '/airspace-editor/user-guide/validate/' | relative_url }}"><strong>Validation</strong><span>Run scenario-wide checks, apply quick fixes and read the full report.</span></a>
    <a href="{{ '/airspace-editor/user-guide/export-package/' | relative_url }}"><strong>Export Package</strong><span>Create a self-contained scenario package and run it in LOFT-Sim.</span></a>
    <a href="{{ '/airspace-editor/visualization/' | relative_url }}"><strong>Visualization</strong><span>Altitude coloring, demand flow, CNS coverage and the smoothing preview overlays.</span></a>
    <a href="{{ '/airspace-editor/user-guide/locate/' | relative_url }}"><strong>Locate</strong><span>Find network objects, routes, infrastructure sites and demand flows by ID.</span></a>
    <a href="{{ '/airspace-editor/user-guide/filter-objects/' | relative_url }}"><strong>Filter Objects</strong><span>Hide, disable or isolate objects with JOSM search expressions.</span></a>
  </div>
</section>

<section class="docs-intro-section" aria-labelledby="loft-edit-reference">
  <h2 id="loft-edit-reference"><svg class="docs-icon" aria-hidden="true"><use href="#i-list"/></svg>Reference</h2>
  <div class="docs-user-links">
    <a href="{{ '/airspace-editor/network-editing/objects/' | relative_url }}"><strong>Airspace Objects</strong><span>Every object kind the editor creates, its tags and its role in the simulator.</span></a>
    <a href="{{ '/airspace-editor/reference/tags-and-relations/' | relative_url }}"><strong>Tags and Relations</strong><span>Semantic IDs, canonical tags, retired tags and the OSM representation.</span></a>
    <a href="{{ '/airspace-editor/configuration/demand/' | relative_url }}"><strong>Demand Configuration</strong><span>Vehicle types and route and OD flows in <code>demand_config.xml</code>.</span></a>
    <a href="{{ '/airspace-editor/reference/project-structure/' | relative_url }}"><strong>Project Structure</strong><span>Folders and files in a project and which tool owns each of them.</span></a>
    <a href="{{ '/airspace-editor/reference/validation-rules/' | relative_url }}"><strong>Validation Rules</strong><span>Rule IDs, severities, triggers and fixes.</span></a>
    <a href="{{ '/airspace-editor/troubleshooting/' | relative_url }}"><strong>Troubleshooting</strong><span>Common setup and workflow failures and how to resolve them.</span></a>
  </div>
</section>
