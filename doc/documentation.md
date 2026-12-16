---
layout: default
title: What is LOFT-Sim?
nav_title: Introduction
permalink: /documentation/
---

<header class="docs-intro-header">
  <p class="docs-intro-tagline">Open-source fast-time simulation for structured low-altitude UAM</p>
  <h1 id="what-is-loft-sim"><svg class="docs-icon" aria-hidden="true"><use href="#i-map"/></svg>What is LOFT-Sim?</h1>
</header>

<section class="docs-intro-section" aria-labelledby="what-is-loft-sim">
  <p><strong>LOFT-Sim</strong> (LOw-altitude Fast-time Traffic Simulator) is an open-source fast-time traffic simulation platform for structured low-altitude urban air mobility (UAM). It represents shared airspace resources, such as corridors, vertiports, crossing points and CNS support services, as managed objects with monitored states, alongside the individual vehicles that fly through them. That makes it possible to design an airspace network, attach demand and an operating policy, and evaluate how the whole system behaves under nominal and degraded conditions.</p>
  <p>The platform has two parts. <strong>LOFT-Edit</strong> is a JOSM-based editor for creating airspace networks and preparing scenario inputs. <strong>LOFT-Sim</strong> is the simulator that runs those scenarios and produces evaluation outputs. Network structure, traffic demand, operation strategy and simulation settings are separate files, so the same components can be reused across experiments.</p>

  <figure class="docs-intro-figure">
    <img src="{{ '/figures/simulator/sample-demo-web-viewer.webp' | relative_url }}" alt="LOFT-Sim running a structured low-altitude UAM scenario with vehicle, network, and simulation controls">
    <figcaption>LOFT-Sim's browser viewer running the sample scenario: vehicles in corridors over the base map, with live vehicle, network and run statistics.</figcaption>
  </figure>
</section>

<section class="docs-intro-section" aria-labelledby="what-can-it-do">
  <h2 id="what-can-it-do"><svg class="docs-icon" aria-hidden="true"><use href="#i-sliders"/></svg>What can it do?</h2>
  <p>LOFT-Sim supports the design, operation and evaluation of structured low-altitude airspace systems. Representative uses:</p>
  <ul class="docs-capability-list">
    <li><strong>Airspace network design</strong><span>Lay out corridors, altitude layers, controlled and diverging nodes and routes on a real-world map in LOFT-Edit, then compare alternative networks under the same demand and operating policy.</span></li>
    <li><strong>Infrastructure siting and sizing</strong><span>Select vertiport locations and pad counts, contingency landing sites, and communication, navigation and surveillance (CNS) sites, and evaluate vertiport queues and the navigation and communication quality along each corridor.</span></li>
    <li><strong>Operating-policy comparison</strong><span>Configure demand with priority and service classes, and compare strategic, tactical and contingency policies, from 4D volume reservation to demand-capacity balancing, on an unchanged network.</span></li>
    <li><strong>Uncertainty and degradation studies</strong><span>Evaluate operations under wind, degraded navigation and communication quality, surveillance coverage limits, vehicle-type differences and imperfect state information.</span></li>
    <li><strong>Capacity and scalability analysis</strong><span>Raise demand on a fixed network and policy to find the traffic level at which delay, queues and separation margins degrade, and which corridor, node or vertiport is the bottleneck.</span></li>
    <li><strong>Traffic management algorithm development</strong><span>Test scheduling, flow-management or learning-based control algorithms in closed loop: through the Airspace Control Interface (ACI), a Python runtime API, an algorithm reads the simulation state and applies its decisions while the simulation runs.</span></li>
  </ul>
  <p>Each use is evaluated with the same outputs: separation and geofence counts, throughput, delay, queues, closures and energy use, from a single run or from replicated runs with different random seeds.</p>
</section>

<section class="docs-intro-section" aria-labelledby="user-documentation">
  <h2 id="user-documentation"><svg class="docs-icon" aria-hidden="true"><use href="#i-book"/></svg>How the documentation is organized</h2>
  <p>The documentation has six sections, one per entry of the top navigation. Inside a section the left column lists its pages and the right column the outline of the current page. If you are new, read Installation and then Getting Started; the Glossary explains the terms the other pages use.</p>
  <div class="docs-user-links">
    <a href="{{ '/installation/' | relative_url }}"><strong><svg class="docs-icon" aria-hidden="true"><use href="#i-download"/></svg>Installation</strong><span>Introduction. Install LOFT-Sim, or LOFT-Sim and LOFT-Edit from the same repository into one Python environment, with Java and JOSM for the editor.</span></a>
    <a href="{{ '/getting-started/' | relative_url }}"><strong><svg class="docs-icon" aria-hidden="true"><use href="#i-rocket"/></svg>Getting Started</strong><span>Introduction. Run the sample scenario, see how a scenario is organized, and build your own.</span></a>
    <a href="{{ '/glossary/' | relative_url }}"><strong><svg class="docs-icon" aria-hidden="true"><use href="#i-list"/></svg>Glossary</strong><span>Introduction. Short definitions of the terms and abbreviations these pages use, such as CNS, DCB, FCFS, OD and AGL.</span></a>
    <a href="{{ '/troubleshooting/' | relative_url }}"><strong><svg class="docs-icon" aria-hidden="true"><use href="#i-check"/></svg>Troubleshooting &amp; FAQ</strong><span>Introduction. Installation problems and common questions about runs, outputs, the viewer and the editor, each with its fix.</span></a>
    <a href="{{ '/tutorials/' | relative_url }}"><strong><svg class="docs-icon" aria-hidden="true"><use href="#i-play"/></svg>Tutorials</strong><span>Runnable lessons: a first run, the configuration files, a toy ACI loop, an ACI controller, and a first scenario built in LOFT-Edit.</span></a>
    <a href="{{ '/airspace-editor/' | relative_url }}"><strong><svg class="docs-icon" aria-hidden="true"><use href="#i-pencil"/></svg>LOFT-Edit</strong><span>The editor manual: getting started with the end-to-end workflow, one how-to page per editor task, and reference pages for objects, tags, files and validation rules.</span></a>
    <a href="{{ '/simulation/' | relative_url }}"><strong><svg class="docs-icon" aria-hidden="true"><use href="#i-layers"/></svg>Simulation</strong><span>Running simulations: the command line, the browser viewer, example cases, batch replication and output files. Concepts: architecture, traffic model and the default model library.</span></a>
    <a href="{{ '/configuration/' | relative_url }}"><strong><svg class="docs-icon" aria-hidden="true"><use href="#i-wrench"/></svg>Configuration</strong><span>Reference for every input file: simulation, demand, operation strategy, additional settings, the airspace network and the CNS layer, and how to upgrade older scenarios.</span></a>
    <a href="{{ '/aci/' | relative_url }}"><strong><svg class="docs-icon" aria-hidden="true"><use href="#i-plug"/></svg>ACI</strong><span>Observe a running simulation and apply typed overrides from Python, domain by domain.</span></a>
  </div>
</section>
