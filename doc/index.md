---
layout: default
title: LOFT-Sim
permalink: /
---

<section class="landing-hero" id="top">
  <h1>Fast-time simulation platform<br class="landing-br"> for low-altitude air mobility</h1>
  <p class="landing-lead">Design structured airspace in <strong>LOFT-Edit</strong>, then run and compare operating policies in <strong>LOFT-Sim</strong>, in one reproducible environment.</p>
  <div class="landing-actions">
    <a class="landing-button landing-button-primary" href="{{ '/getting-started/' | relative_url }}">
      <span>Get started</span>
      <svg class="landing-button-icon" viewBox="0 0 24 24" aria-hidden="true">
        <path d="m13.16 22.19-1.66-3.84c1.6-.58 3.07-1.35 4.43-2.27l-2.78 6.11m-7.5-9.69-3.84-1.65 6.11-2.78a20 20 0 0 0-2.27 4.43M21.66 2.35S23.78 7.31 18.11 13c-2.2 2.17-4.58 3.5-6.73 4.34-.74.28-1.57.1-2.12-.46l-2.13-2.13c-.56-.56-.74-1.38-.47-2.13C7.5 10.5 8.83 8.09 11 5.89 16.69.22 21.66 2.35 21.66 2.35M6.25 22H4.84l4.09-4.1c.3.21.63.36.97.45zM2 22v-1.41l4.77-4.78 1.43 1.42L3.41 22zm0-2.84v-1.41l3.65-3.65c.09.35.24.68.45.97zM16 6a2 2 0 1 0 0 4 2 2 0 0 0 0-4"/>
      </svg>
    </a>
    <a class="landing-button" href="https://arxiv.org/abs/2612.27525">
      <svg class="landing-button-icon" aria-hidden="true"><use href="#i-book"/></svg>
      <span>Paper</span>
    </a>
    <a class="landing-button" href="https://github.com/michigan-traffic-lab/LOFT-Sim">
      <span>View source</span>
      <svg class="landing-button-icon" viewBox="0 0 24 24" aria-hidden="true">
        <path d="M12 .7a11.3 11.3 0 0 0-3.6 22c.6.1.8-.2.8-.5v-2.1c-3.3.7-4-1.4-4-1.4-.5-1.4-1.3-1.7-1.3-1.7-1.1-.7.1-.7.1-.7 1.2.1 1.8 1.2 1.8 1.2 1.1 1.8 2.8 1.3 3.5 1 .1-.8.4-1.3.8-1.6-2.7-.3-5.5-1.3-5.5-5.9 0-1.3.5-2.4 1.2-3.2-.1-.3-.5-1.5.1-3.2 0 0 1-.3 3.2 1.2a11 11 0 0 1 5.8 0c2.2-1.5 3.2-1.2 3.2-1.2.6 1.7.2 2.9.1 3.2.8.9 1.2 1.9 1.2 3.2 0 4.6-2.8 5.6-5.5 5.9.4.4.8 1.1.8 2.2v3.3c0 .3.2.7.8.5A11.3 11.3 0 0 0 12 .7Z"/>
      </svg>
    </a>
  </div>
  <figure class="landing-hero-visual">
    <img src="{{ '/figures/readme-overview.webp' | relative_url }}" alt="Four screenshots: an airspace network in LOFT-Edit, the LOFT-Sim browser viewer, and the editor's demand flow and CNS coverage overlays" width="2400" height="592" loading="eager" decoding="async">
    <figcaption>From left: an airspace network in LOFT-Edit, the LOFT-Sim browser viewer, and the editor's demand flow and CNS coverage overlays.</figcaption>
  </figure>
</section>

<section class="landing-section landing-demo" id="demo" aria-labelledby="landing-demo-title">
  <div class="landing-section-heading">
    <p class="landing-kicker">Demo</p>
    <h2 id="landing-demo-title">From a study area to a running scenario</h2>
    <p>Build the network in LOFT-Edit, add demand and a policy, validate, export, and watch it run in LOFT-Sim.</p>
  </div>
  <figure class="landing-video-card">
    <button class="landing-video-facade" type="button" data-video-id="kgfXhsT57uc" aria-label="Play the LOFT-Sim demo video">
      <img src="{{ '/figures/landing/demo-poster.webp' | relative_url }}" alt="LOFT-Sim demo video title card" width="1600" height="900" loading="lazy" decoding="async">
      <span class="landing-video-play" aria-hidden="true"><svg viewBox="0 0 24 24"><path d="M8 5v14l11-7z"/></svg></span>
    </button>
  </figure>
</section>

<section class="landing-section" id="features" aria-labelledby="landing-features-title">
  <div class="landing-section-heading">
    <p class="landing-kicker">Key features</p>
    <h2 id="landing-features-title">Design airspace on real-world maps.<br class="landing-br"> Operate it as a network.</h2>
  </div>

  <article class="landing-spotlight">
    <figure class="landing-spotlight-media">
      <img src="{{ '/figures/editor/sample-demo-project.webp' | relative_url }}" alt="LOFT-Edit showing corridors, vertiports and routes drawn over the Ann Arbor base map" width="1800" height="1066" loading="lazy" decoding="async">
    </figure>
    <div class="landing-spotlight-copy">
      <p class="landing-kicker"><svg class="landing-inline-icon" aria-hidden="true"><use href="#i-map"/></svg>Georeferenced design</p>
      <h3>Airspace networks drawn on real-world maps</h3>
      <p>Networks are drawn in LOFT-Edit on an OpenStreetMap base map, so corridors, vertiports and contingency landing sites are placed with the buildings, land use and road network of the study area in view.</p>
      <ul class="landing-check-list">
        <li>Start from any study area by exporting an OpenStreetMap extract</li>
        <li>Draw corridors, vertiports, crossing points, CNS sites and contingency landing sites</li>
        <li>Smooth the geometry, validate the scenario and export it in one click</li>
      </ul>
    </div>
  </article>

  <article class="landing-spotlight landing-spotlight-reverse" id="network-operation">
    <figure class="landing-spotlight-media landing-layers-figure">
      <div class="landing-resource-illustration">
        <div class="landing-figure-heading"><span>Network operation layer</span><span class="landing-figure-tag">Resource view</span></div>
        <img src="{{ '/figures/landing/airspace-resources.svg' | relative_url }}" alt="Two air corridors meet at junction J1, with flight paths connecting a rooftop vertiport and a ground-level vertiport" width="720" height="310" loading="lazy" decoding="async">
        <div class="landing-resource-states" aria-label="Illustrative resource states">
          <div><span>Corridor C1</span><strong>04 <small>vehicles</small></strong><span class="landing-state-label">Open to traffic</span></div>
          <div><span>Junction J1</span><strong>01 <small>waiting</small></strong><span class="landing-state-label">FCFS sequencing</span></div>
          <div><span>Vertiport V1</span><strong>1 / 3 <small>pads</small></strong><span class="landing-state-label">Capacity available</span></div>
        </div>
      </div>
      <div class="landing-layer-feedback"><span>&darr; Instructions</span><span>&uarr; Reported states</span></div>
      <div class="landing-vehicle-illustration">
        <div class="landing-figure-heading"><span>Vehicle execution layer</span><span class="landing-figure-tag">Single-vehicle view</span></div>
        <div class="landing-vehicle-detail">
          <img src="{{ '/figures/landing/vehicle-execution.svg' | relative_url }}" alt="A single vehicle following a 3D route, with its position history, ground projection and velocity vector" width="380" height="340" loading="lazy" decoding="async">
          <div class="landing-state-exchange" aria-label="Vehicle reports state to the controller; the controller returns motion targets">
            <span>State</span><svg viewBox="0 0 64 32" aria-hidden="true"><path d="M3 8h54m-8-6 9 6-9 6M61 24H7m8-6-9 6 9 6"/></svg><span>Control</span>
          </div>
          <div class="landing-telemetry">
            <div class="landing-telemetry-title"><span class="landing-status-dot"></span>Vehicle 024</div>
            <dl>
              <div><dt>Position / x, y</dt><dd>128.4, 64.2 <small>m</small></dd></div>
              <div><dt>Altitude / z</dt><dd>60.0 <small>m</small></dd></div>
              <div><dt>Ground speed</dt><dd>12.5 <small>m/s</small></dd></div>
              <div><dt>Flight mode</dt><dd>Cruise</dd></div>
            </dl>
          </div>
        </div>
      </div>
      <figcaption>Estimator &middot; controller &middot; dynamics, per vehicle. <span>Illustrative states.</span></figcaption>
    </figure>
    <div class="landing-spotlight-copy">
      <p class="landing-kicker"><svg class="landing-inline-icon" aria-hidden="true"><use href="#i-layers"/></svg>Network operation layer</p>
      <h3>Airspace resources are simulation objects</h3>
      <p>A network operation layer runs above vehicle execution. Corridors, vertiports and junctions, defined in LOFT-Edit, are directly managed simulation objects: inside the simulation loop you retrieve their state and control it.</p>
      <ul class="landing-check-list">
        <li>Monitor occupancy, flow, queues and closures for every resource</li>
        <li>Apply policies to resources and turn them into per-flight instructions</li>
        <li>Control resources from XML strategies or from Python through the ACI</li>
      </ul>
    </div>
  </article>
</section>

<section class="landing-section" id="architecture" aria-labelledby="landing-arch-title">
  <div class="landing-section-heading">
    <p class="landing-kicker">Architecture</p>
    <h2 id="landing-arch-title">From scenario inputs to evaluation outputs</h2>
    <p>Four scenario inputs feed a two-layer simulation core. The recorded states of airspace resources and vehicles support evaluation in four dimensions: safety, efficiency, resilience and external impact.</p>
  </div>
  <figure class="landing-arch-card">
    <img src="{{ '/figures/landing/architecture.png' | relative_url }}" alt="LOFT-Sim architecture: simulation inputs (airspace network, demand, operating policy, operating environment) feed the network operation layer and the vehicle execution layer, which produce evaluation outputs for safety, efficiency, resilience and external impact" loading="lazy" decoding="async">
  </figure>
  <div class="landing-pipeline">
    <div>
      <span>01</span>
      <h3>Create</h3>
      <p>Draw the network and write demand and configuration in LOFT-Edit.</p>
    </div>
    <div>
      <span>02</span>
      <h3>Validate</h3>
      <p>Scenario-wide checks with one-click fixes.</p>
    </div>
    <div>
      <span>03</span>
      <h3>Simulate</h3>
      <p>Headless, in the browser viewer, or as parallel replications.</p>
    </div>
    <div>
      <span>04</span>
      <h3>Evaluate</h3>
      <p>Compare delay, spacing, queues and energy across policies.</p>
    </div>
  </div>
</section>

<section class="landing-section" id="included" aria-labelledby="landing-included-title">
  <div class="landing-section-heading">
    <p class="landing-kicker">What is included</p>
    <h2 id="landing-included-title">Everything from airspace concept to controlled experiment</h2>
  </div>
  <div class="landing-included-grid">
    <a href="{{ '/airspace-editor/' | relative_url }}"><svg class="landing-included-icon" aria-hidden="true"><use href="#i-pencil"/></svg><h3>LOFT-Edit</h3><p>JOSM-based editor for networks, demand, validation and export.</p></a>
    <a href="{{ '/airspace-network/' | relative_url }}"><svg class="landing-included-icon" aria-hidden="true"><use href="#i-map"/></svg><h3>Digital airspace network</h3><p>A data model of 3D corridors, vertiports, waypoints, routes and CNS sites, stored as OSM files.</p></a>
    <a href="{{ '/configuration/demand-config/' | relative_url }}"><svg class="landing-included-icon" aria-hidden="true"><use href="#i-chart"/></svg><h3>Demand models</h3><p>Origin-destination or route flows, stochastic or scheduled.</p></a>
    <a href="{{ '/configuration/operation-strategy/' | relative_url }}"><svg class="landing-included-icon" aria-hidden="true"><use href="#i-sliders"/></svg><h3>Operation strategies</h3><p>4D reservation, capacity-limited departure, DCB, tactical rules.</p></a>
    <a href="{{ '/simulation/architecture/#environment-and-cns' | relative_url }}"><svg class="landing-included-icon" aria-hidden="true"><use href="#i-signal"/></svg><h3>Environment and CNS</h3><p>Wind, degraded navigation and communication, surveillance coverage.</p></a>
    <a href="{{ '/aci/' | relative_url }}"><svg class="landing-included-icon" aria-hidden="true"><use href="#i-plug"/></svg><h3>Airspace Control Interface</h3><p>Python API to observe and override a running simulation.</p></a>
    <a href="{{ '/simulation/runtime/' | relative_url }}"><svg class="landing-included-icon" aria-hidden="true"><use href="#i-eye"/></svg><h3>Browser viewer</h3><p>Live telemetry over the base map; the viewer downloads itself on first run.</p></a>
    <a href="{{ '/simulation/batch-replication/' | relative_url }}"><svg class="landing-included-icon" aria-hidden="true"><use href="#i-layers"/></svg><h3>Replication and outputs</h3><p>Parallel random seeds and SUMO-style XML outputs.</p></a>
  </div>
</section>

<section class="landing-section landing-start" id="get-started" aria-labelledby="landing-start-title">
  <div class="landing-section-heading">
    <p class="landing-kicker">Get started</p>
    <h2 id="landing-start-title">Run a sample simulation</h2>
  </div>
  <div class="landing-start-cards">
    <div class="landing-terminal">
      <div class="landing-terminal-bar"><span></span><span></span><span></span><em>terminal</em></div>
      <pre><code><span class="t-c"># Get LOFT-Sim</span>
git clone https://github.com/michigan-traffic-lab/LOFT-Sim.git
cd LOFT-Sim

<span class="t-c"># Install</span>
pip install -e .

<span class="t-c"># Run the sample scenario</span>
loft-sim run</code></pre>
    </div>
    <div class="landing-next">
      <h3>Then continue with</h3>
      <a href="{{ '/getting-started/' | relative_url }}"><svg class="landing-inline-icon" aria-hidden="true"><use href="#i-rocket"/></svg><span><strong>Getting started</strong><small>Run the sample, understand a scenario, build your own</small></span></a>
      <a href="{{ '/installation/' | relative_url }}"><svg class="landing-inline-icon" aria-hidden="true"><use href="#i-download"/></svg><span><strong>Installation</strong><small>LOFT-Sim and LOFT-Edit from one repository, Java and JOSM</small></span></a>
      <a href="{{ '/tutorials/' | relative_url }}"><svg class="landing-inline-icon" aria-hidden="true"><use href="#i-play"/></svg><span><strong>Tutorials</strong><small>Configuration files, ACI control, batch runs</small></span></a>
      <a href="{{ '/documentation/' | relative_url }}"><svg class="landing-inline-icon" aria-hidden="true"><use href="#i-book"/></svg><span><strong>Documentation</strong><small>The full manual for both tools</small></span></a>
    </div>
  </div>
</section>

<section class="landing-section landing-cite" id="cite" aria-labelledby="landing-cite-title">
  <p class="landing-kicker">Citation</p>
  <h2 id="landing-cite-title">Cite LOFT-Sim</h2>
  <p>If you use LOFT-Sim or LOFT-Edit in your research, please cite the paper, available as <a href="https://arxiv.org/abs/2612.27525">arXiv:2612.27525</a>.</p>
{% raw %}<pre class="landing-bibtex"><code>@misc{he2026loftsim,
  title         = {{LOFT-Sim}: A Fast-Time Traffic Simulator for Aggregate-Based
                   Urban Air Mobility Operations over Structured Airspace},
  author        = {He, Xingyi and Wang, Xingmin and Wang, Zihao and
                   Zhao, Zhongwei and Li, Max Z. and Liu, Henry X.},
  year          = {2026},
  eprint        = {2612.27525},
  archivePrefix = {arXiv},
  primaryClass  = {cs.RO},
  url           = {https://arxiv.org/abs/2612.27525}
}</code></pre>{% endraw %}
</section>
