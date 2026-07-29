---
layout: default
title: LOFT-Sim Documentation
permalink: /
---

<div class="docs-hero">
  <div class="docs-hero-heading">
    <img class="docs-hero-icon" src="{{ '/assets/img/loft-sim-icon.png' | relative_url }}" alt="LOFT-Sim icon">
    <div>
      <p class="docs-kicker">Open-source fast-time simulation for structured low-altitude UAM</p>
      <h1>LOFT-Sim Documentation</h1>
    </div>
  </div>
  <p>LOFT-Sim connects reusable JOSM-authored digital airspace networks with independent operation-strategy profiles, a coupled network-operation and vehicle-execution simulation core, environment/CNS effects, operational outputs, and parallel random-seed batch replication.</p>
  <div class="docs-hero-actions">
    <a class="docs-button" href="./getting-started/">Start Running</a>
    <a class="docs-button" href="./airspace-network/">Author a Network</a>
    <a class="docs-button" href="./configuration/operation-strategy/">Define a Strategy</a>
    <a class="docs-button" href="./simulation/architecture/">Review Architecture</a>
  </div>
</div>

## Where to Start

<div class="docs-grid docs-grid-three">
  <div class="docs-card">
    <h3><a href="./getting-started/">Getting Started</a></h3>
    <p>Follow the hands-on path from OSM context export and Airspace Network Editor scenario authoring to a Web UI simulation run.</p>
  </div>
  <div class="docs-card">
    <h3><a href="./airspace-network/">Digital Airspace Network</a></h3>
    <p>Build and validate the static element identity, geometry, topology, capacity, access, and baseline properties used across experiments.</p>
  </div>
  <div class="docs-card">
    <h3><a href="./configuration/operation-strategy/">Operation Strategy</a></h3>
    <p>Define strategic, tactical, and contingency behavior with class defaults and object-specific overrides outside the network file.</p>
  </div>
  <div class="docs-card">
    <h3><a href="./simulation/model-library/">Default Model Library</a></h3>
    <p>Review built-in strategic, tactical, and contingency models, plus how ACI can override selected runtime decisions.</p>
  </div>
</div>

## User Documentation

This page is the full documentation map. Across the site, the left rail shows
only the current page's local outline.

<div class="docs-manual-list">
  {% for section in site.data.docs_nav.sections %}
    <section class="docs-manual-row">
      <h3>{{ section.title }}</h3>
      <ul class="docs-manual-links">
        {% for link in section.links %}
          <li><a href="{{ link.url | relative_url }}">{{ link.title }}</a></li>
        {% endfor %}
      </ul>
    </section>
  {% endfor %}
</div>

## Standard Workflow

<ol class="docs-sequence">
  <li>Install the package and dependencies with <code>pip install -e .</code>.</li>
  <li>Start from the maintained default scenario in <code>example/scenarios/default/</code>, or use the standalone LOFT-Sim Airspace Network Editor to create a static network and scenario package.</li>
  <li>Optionally choose or edit <code>config/operation_strategy.xml</code>, then reference it with <code>input.operation_strategy_file</code> in the simulation config.</li>
  <li>Run <code>loft-sim run</code>, <code>loft-sim run --webui</code>, or <code>loft-sim batch</code>. Attach ACI from Python when a real-time controller should observe and override the baseline.</li>
</ol>

<div class="docs-callout">
  <strong>Separate structure from behavior.</strong>
  The network defines the airspace resources and their stable baseline
  properties. Demand, operation-strategy modules, and environment/support
  conditions are independent scenario inputs, so strategy comparisons can reuse
  the same network and demand assumptions.
</div>

<div class="docs-callout">
  <strong>Programmable ACI override interface.</strong>
  Seven typed domains expose simulation, request, vehicle, corridor, junction,
  vertiport, and environment state. Python ACI is the sole public external
  real-time control entry point; it needs no XML model selection and cannot
  bypass hard physical or safety constraints.
</div>

<div class="docs-callout">
  <strong>Default model library.</strong>
  Demand inputs support stochastic and scheduled arrivals. Built-in operation
  choices include capacity-limited departure, element-centric DCB, 4-D and
  optimized 4-D reservation,
  Newell/IDM/constant-speed following,
  FCFS or uncontrolled protected-node behavior, and threshold-based
  contingency closures.
</div>

<div class="docs-callout">
  <strong>Visualization modes.</strong>
  The default simulator viewer is the browser web viewer: <code>loft-sim
  run</code> serves it locally and streams live telemetry into a sidebar with
  run metrics and selected-vehicle details. The legacy VisPy desktop viewer is
  selected with <code>loft-sim run --visualization vispy</code> (requires
  <code>pip install loft-sim[viz]</code>). Both viewers use the same
  simulation core and state sequence for a fixed configuration.
</div>

<div class="docs-callout">
  <strong>Batch replication.</strong>
  For statistical analysis and strategy sweeps, run headless independent seeds
  with <code>loft-sim batch -c example/scenarios/default/config/sim_config_preflight.xml --batch-runs 100 --batch-workers 16</code>.
  Each run writes per-seed metrics, and the batch summary reports means,
  standard deviations, and aggregate fast-time throughput.
</div>

## User-Facing Scope

LOFT-Sim is intended for airspace-network authoring, structured-operation
simulation, ACI controller coupling, output inspection, and replicated
fast-time experiments. The checked-in North Campus files are an executable
example for learning the workflow; they should be treated as starter data for
new scenarios rather than as the center of the documentation.
