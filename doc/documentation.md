---
layout: default
title: LOFT-Sim Documentation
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
    <li><strong>Airspace network design</strong><span>Draw and validate networks with vertiports, corridors, controlled and diverging nodes, route relations, CNS infrastructure and contingency landing sites in LOFT-Edit.</span></li>
    <li><strong>Operating-policy comparison</strong><span>Configure demand and compare strategic, tactical and contingency policies, from 4-D volume reservation to demand-capacity balancing, on an unchanged network.</span></li>
    <li><strong>Uncertainty and degradation studies</strong><span>Evaluate operations under wind, degraded navigation and communication quality, surveillance coverage limits, vehicle-type differences and imperfect state information.</span></li>
    <li><strong>External controller integration</strong><span>Connect traffic-management, optimization or learning algorithms through the Airspace Control Interface (ACI), a Python runtime API.</span></li>
    <li><strong>Quantitative evaluation</strong><span>Measure safety margins, throughput, delay, queues, closures, energy use and computation across single runs or replicated experiments.</span></li>
  </ul>
</section>

<section class="docs-intro-section" aria-labelledby="user-documentation">
  <h2 id="user-documentation"><svg class="docs-icon" aria-hidden="true"><use href="#i-book"/></svg>How the documentation is organized</h2>
  <p>Use the top navigation, or start from one of the entries below. Inside each section the left column lists that section's pages and the right column the outline of the current page.</p>
  <div class="docs-user-links">
    <a href="{{ '/getting-started/' | relative_url }}"><strong><svg class="docs-icon" aria-hidden="true"><use href="#i-rocket"/></svg>Getting Started</strong><span>Install the simulator, run the sample scenario, understand a scenario folder, build your own.</span></a>
    <a href="{{ '/installation/' | relative_url }}"><strong><svg class="docs-icon" aria-hidden="true"><use href="#i-download"/></svg>Installation</strong><span>Install LOFT-Sim and LOFT-Edit side by side, with Java and JOSM, and verify the shared environment.</span></a>
    <a href="{{ '/tutorials/' | relative_url }}"><strong><svg class="docs-icon" aria-hidden="true"><use href="#i-play"/></svg>Tutorials</strong><span>Runnable lessons: a first run, the configuration files, a toy simulation and runtime control through ACI.</span></a>
    <a href="{{ '/airspace-editor/' | relative_url }}"><strong><svg class="docs-icon" aria-hidden="true"><use href="#i-pencil"/></svg>LOFT-Edit</strong><span>The editor manual: drawing, presets, routes, demand, validation, visualization and package export.</span></a>
    <a href="{{ '/simulation/' | relative_url }}"><strong><svg class="docs-icon" aria-hidden="true"><use href="#i-layers"/></svg>Simulation</strong><span>Architecture, the default model library, the command line, viewers, batch replication and output files.</span></a>
    <a href="{{ '/configuration/' | relative_url }}"><strong><svg class="docs-icon" aria-hidden="true"><use href="#i-wrench"/></svg>Configuration</strong><span>Reference for every input file: simulation, demand, operation strategy and additional settings.</span></a>
    <a href="{{ '/aci/' | relative_url }}"><strong><svg class="docs-icon" aria-hidden="true"><use href="#i-plug"/></svg>ACI</strong><span>Observe a running simulation and apply typed overrides from Python, domain by domain.</span></a>
  </div>
</section>
