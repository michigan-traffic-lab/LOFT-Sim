---
layout: default
title: LOFT-Sim
permalink: /
---

<section class="landing-hero" id="top">
  <div class="landing-hero-bg"></div>
  <div class="landing-hero-grid">
    <div class="landing-hero-copy">
      <p class="landing-kicker">Open source &middot; Urban air mobility &middot; Fast-time</p>
      <h1>Fast-time simulation platform for low-altitude air mobility</h1>
      <p class="landing-lead">Design structured airspace in <strong>LOFT-Edit</strong>, then run and compare operating policies in <strong>LOFT-Sim</strong>, in one reproducible environment.</p>
      <div class="landing-actions">
        <a class="landing-button landing-button-primary landing-button-with-icon" href="{{ '/documentation/' | relative_url }}">
          <span>Get started</span>
          <svg class="landing-button-icon" viewBox="0 0 24 24" aria-hidden="true">
            <path d="m13.16 22.19-1.66-3.84c1.6-.58 3.07-1.35 4.43-2.27l-2.78 6.11m-7.5-9.69-3.84-1.65 6.11-2.78a20 20 0 0 0-2.27 4.43M21.66 2.35S23.78 7.31 18.11 13c-2.2 2.17-4.58 3.5-6.73 4.34-.74.28-1.57.1-2.12-.46l-2.13-2.13c-.56-.56-.74-1.38-.47-2.13C7.5 10.5 8.83 8.09 11 5.89 16.69.22 21.66 2.35 21.66 2.35M6.25 22H4.84l4.09-4.1c.3.21.63.36.97.45zM2 22v-1.41l4.77-4.78 1.43 1.42L3.41 22zm0-2.84v-1.41l3.65-3.65c.09.35.24.68.45.97zM16 6a2 2 0 1 0 0 4 2 2 0 0 0 0-4"/>
          </svg>
        </a>
        <a class="landing-button landing-button-github" href="https://github.com/michigan-traffic-lab/LOFT-Sim">
          <span>View source</span>
          <svg class="landing-button-icon" viewBox="0 0 24 24" aria-hidden="true">
            <path d="M12 .7a11.3 11.3 0 0 0-3.6 22c.6.1.8-.2.8-.5v-2.1c-3.3.7-4-1.4-4-1.4-.5-1.4-1.3-1.7-1.3-1.7-1.1-.7.1-.7.1-.7 1.2.1 1.8 1.2 1.8 1.2 1.1 1.8 2.8 1.3 3.5 1 .1-.8.4-1.3.8-1.6-2.7-.3-5.5-1.3-5.5-5.9 0-1.3.5-2.4 1.2-3.2-.1-.3-.5-1.5.1-3.2 0 0 1-.3 3.2 1.2a11 11 0 0 1 5.8 0c2.2-1.5 3.2-1.2 3.2-1.2.6 1.7.2 2.9.1 3.2.8.9 1.2 1.9 1.2 3.2 0 4.6-2.8 5.6-5.5 5.9.4.4.8 1.1.8 2.2v3.3c0 .3.2.7.8.5A11.3 11.3 0 0 0 12 .7Z"/>
          </svg>
        </a>
      </div>
    </div>
    <figure class="landing-hero-visual">
      <img src="{{ '/figures/simulator/sample-demo-web-viewer.webp' | relative_url }}" alt="LOFT-Sim browser viewer running the Ann Arbor sample scenario" loading="eager" decoding="async">
      <figcaption>The LOFT-Sim browser viewer running the Ann Arbor North Campus sample scenario.</figcaption>
    </figure>
  </div>
</section>

<section class="landing-demo" id="demo" aria-labelledby="landing-demo-title">
  <div class="landing-demo-frame">
    <div class="landing-demo-intro">
      <p class="landing-kicker">Platform demo</p>
      <h2 id="landing-demo-title">From a study area to a running scenario.</h2>
      <p>Build the network in LOFT-Edit, add demand and a policy, validate, export, and watch it run in LOFT-Sim.</p>
    </div>
    <figure class="landing-video-card">
      <button class="landing-video-facade" type="button" data-video-id="kgfXhsT57uc" aria-label="Play the LOFT-Sim demo video">
        <img src="{{ '/figures/landing/demo-poster.webp' | relative_url }}" alt="LOFT-Sim demo video title card" width="1600" height="900" loading="lazy" decoding="async">
        <span class="landing-video-play" aria-hidden="true"><svg viewBox="0 0 24 24"><path d="M8 5v14l11-7z"/></svg></span>
      </button>
    </figure>
  </div>
</section>

<section class="landing-section" id="features" aria-labelledby="landing-features-title">
  <div class="landing-section-heading landing-section-heading-center">
    <p class="landing-kicker">Key features</p>
    <h2 id="landing-features-title">Built on real geography. Operated as a network.</h2>
  </div>

  <article class="landing-spotlight">
    <figure class="landing-spotlight-media">
      <img src="{{ '/figures/editor/sample-demo-project.webp' | relative_url }}" alt="LOFT-Edit showing corridors, vertiports and routes drawn over the Ann Arbor base map" loading="lazy" decoding="async">
    </figure>
    <div class="landing-spotlight-copy">
      <p class="landing-kicker"><svg class="landing-inline-icon" aria-hidden="true"><use href="#i-map"/></svg>Geospatial anchor</p>
      <h3>Airspace designed over the real world</h3>
      <p>Networks are drawn in LOFT-Edit directly on OpenStreetMap. Land use, buildings and the road network underneath tell you where corridors, vertiports and contingency sites belong.</p>
      <ul class="landing-check-list">
        <li>Any study area: export a map extract and start drawing</li>
        <li>Corridors, vertiports, crossing points, CNS sites, contingency sites</li>
        <li>Smoothed geometry, validation and one-click export</li>
      </ul>
    </div>
  </article>

  <article class="landing-spotlight landing-spotlight-reverse">
    <figure class="landing-spotlight-media landing-spotlight-media-dark">
      <svg class="landing-layers-svg" viewBox="0 0 560 360" role="img" aria-labelledby="layers-title" xmlns="http://www.w3.org/2000/svg">
        <title id="layers-title">Network operation layer above the vehicle execution layer</title>
        <defs>
          <marker id="lm-b" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0 0L10 5 0 10z" fill="#7dd3fc"/></marker>
          <marker id="lm-o" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0 0L10 5 0 10z" fill="#fbbf24"/></marker>
        </defs>
        <g class="ls-layer ls-net">
          <rect x="20" y="22" width="520" height="138" rx="14"/>
          <text class="ls-title" x="40" y="52">Network operation layer</text>
          <g class="ls-chip"><rect x="40" y="72" width="150" height="68" rx="9"/><text class="ls-chip-title" x="56" y="98">Corridor</text><text class="ls-chip-sub" x="56" y="122">occupancy 4 &middot; open</text></g>
          <g class="ls-chip"><rect x="205" y="72" width="150" height="68" rx="9"/><text class="ls-chip-title" x="221" y="98">Vertiport</text><text class="ls-chip-sub" x="221" y="122">queue 2 &middot; pads 1/3</text></g>
          <g class="ls-chip"><rect x="370" y="72" width="150" height="68" rx="9"/><text class="ls-chip-title" x="386" y="98">Junction</text><text class="ls-chip-sub" x="386" y="122">FCFS &middot; 1 waiting</text></g>
        </g>
        <g class="ls-arrows">
          <path d="M200 160 V214" marker-end="url(#lm-b)"/>
          <text class="ls-label ls-label-b" x="190" y="192" text-anchor="end">instructions</text>
          <path d="M360 214 V160" marker-end="url(#lm-o)"/>
          <text class="ls-label ls-label-o" x="370" y="192">reported states</text>
        </g>
        <g class="ls-layer ls-veh">
          <rect x="20" y="216" width="520" height="122" rx="14"/>
          <text class="ls-title" x="40" y="246">Vehicle execution layer</text>
          <path class="ls-path" d="M48 300 C 140 250, 240 330, 330 290 S 480 270, 520 296"/>
          <g class="ls-veh-dot"><circle cx="110" cy="279" r="7"/></g>
          <g class="ls-veh-dot"><circle cx="246" cy="302" r="7"/></g>
          <g class="ls-veh-dot"><circle cx="402" cy="283" r="7"/></g>
          <text class="ls-chip-sub" x="40" y="330">estimator &middot; controller &middot; dynamics, per vehicle</text>
        </g>
      </svg>
    </figure>
    <div class="landing-spotlight-copy">
      <p class="landing-kicker"><svg class="landing-inline-icon" aria-hidden="true"><use href="#i-layers"/></svg>Network operation layer</p>
      <h3>Airspace resources are simulation objects</h3>
      <p>A network operation layer runs above vehicle execution. Corridors, vertiports and junctions, defined in LOFT-Edit, are directly managed simulation objects: inside the simulation loop you retrieve their state and control it.</p>
      <ul class="landing-check-list">
        <li>Monitored states: occupancy, flow, queues, closures</li>
        <li>Policies act on resources and translate into per-flight instructions</li>
        <li>Same access from XML strategies or from Python through the ACI</li>
      </ul>
    </div>
  </article>
</section>

<section class="landing-section" id="architecture" aria-labelledby="landing-arch-title">
  <div class="landing-section-heading landing-section-heading-center">
    <p class="landing-kicker">Architecture</p>
    <h2 id="landing-arch-title">From scenario inputs to evaluation outputs</h2>
    <p>Four scenario inputs feed a two-layer fast-time core. Element and vehicle histories support evaluation in four dimensions.</p>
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
  <div class="landing-section-heading landing-section-heading-center">
    <p class="landing-kicker">What is included</p>
    <h2 id="landing-included-title">Everything from airspace concept to controlled experiment</h2>
  </div>
  <div class="landing-included-grid">
    <article><svg class="landing-included-icon" aria-hidden="true"><use href="#i-pencil"/></svg><h3>LOFT-Edit</h3><p>JOSM-based editor for networks, demand, validation and export.</p></article>
    <article><svg class="landing-included-icon" aria-hidden="true"><use href="#i-map"/></svg><h3>Digital airspace network</h3><p>Plain OSM files: 3-D corridors, vertiports, nodes, routes, CNS sites.</p></article>
    <article><svg class="landing-included-icon" aria-hidden="true"><use href="#i-chart"/></svg><h3>Demand models</h3><p>Origin-destination or route flows, stochastic or scheduled.</p></article>
    <article><svg class="landing-included-icon" aria-hidden="true"><use href="#i-sliders"/></svg><h3>Operation strategies</h3><p>4-D reservation, capacity-limited departure, DCB, tactical rules.</p></article>
    <article><svg class="landing-included-icon" aria-hidden="true"><use href="#i-signal"/></svg><h3>Environment and CNS</h3><p>Wind, degraded navigation and communication, surveillance coverage.</p></article>
    <article><svg class="landing-included-icon" aria-hidden="true"><use href="#i-plug"/></svg><h3>Airspace Control Interface</h3><p>Python API to observe and override a running simulation.</p></article>
    <article><svg class="landing-included-icon" aria-hidden="true"><use href="#i-eye"/></svg><h3>Browser viewer</h3><p>Live telemetry over the base map, nothing to install beyond pip.</p></article>
    <article><svg class="landing-included-icon" aria-hidden="true"><use href="#i-layers"/></svg><h3>Replication and outputs</h3><p>Parallel random seeds and SUMO-style XML outputs.</p></article>
  </div>
</section>

<section class="landing-section landing-start" id="get-started" aria-labelledby="landing-start-title">
  <div class="landing-section-heading landing-section-heading-center">
    <p class="landing-kicker">Get started</p>
    <h2 id="landing-start-title">Up and running in three commands</h2>
    <p>Python 3.12 or newer. The first viewer run downloads the browser bundle once; headless runs never need it.</p>
  </div>
  <div class="landing-start-cards">
    <div class="landing-terminal">
      <div class="landing-terminal-bar"><span></span><span></span><span></span><em>terminal</em></div>
      <pre><code><span class="t-c"># install</span>
git clone https://github.com/michigan-traffic-lab/LOFT-Sim.git
cd LOFT-Sim
pip install -e .

<span class="t-c"># run the sample scenario in the browser viewer</span>
loft-sim run

<span class="t-c"># or headless, writing outputs only</span>
loft-sim run --nogui</code></pre>
    </div>
    <div class="landing-next">
      <h3>Then continue with</h3>
      <a href="{{ '/getting-started/' | relative_url }}"><svg class="landing-inline-icon" aria-hidden="true"><use href="#i-rocket"/></svg><span><strong>Getting started</strong><small>Run the sample, understand a scenario, build your own</small></span></a>
      <a href="{{ '/installation/' | relative_url }}"><svg class="landing-inline-icon" aria-hidden="true"><use href="#i-download"/></svg><span><strong>Installation</strong><small>LOFT-Sim and LOFT-Edit side by side, Java and JOSM</small></span></a>
      <a href="{{ '/tutorials/' | relative_url }}"><svg class="landing-inline-icon" aria-hidden="true"><use href="#i-play"/></svg><span><strong>Tutorials</strong><small>Configuration files, ACI control, batch runs</small></span></a>
      <a href="{{ '/documentation/' | relative_url }}"><svg class="landing-inline-icon" aria-hidden="true"><use href="#i-book"/></svg><span><strong>Documentation</strong><small>The full manual for both tools</small></span></a>
    </div>
  </div>
</section>

<section class="landing-section landing-cite" id="cite" aria-labelledby="landing-cite-title">
  <div class="landing-cite-grid">
    <div>
      <p class="landing-kicker">Citation</p>
      <h2 id="landing-cite-title">Paper in preparation</h2>
      <p>A paper describing LOFT-Sim is being written. Citation details will appear here when it is published; until then, please cite the repository.</p>
    </div>
    <div class="landing-repo-grid">
      <a href="https://github.com/michigan-traffic-lab/LOFT-Sim"><strong>LOFT-Sim</strong><span>Simulator, ACI, example scenarios, documentation</span></a>
      <a href="https://github.com/cherryh2021/LOFT-Sim-Airspace-Editor"><strong>LOFT-Edit</strong><span>JOSM-based airspace network editor</span></a>
      <a href="https://github.com/zihaooo/LOFT-Sim-UI"><strong>LOFT-Sim-UI</strong><span>Browser telemetry viewer</span></a>
    </div>
  </div>
</section>
