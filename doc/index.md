---
layout: default
title: LOFT-Sim
permalink: /
---

<section class="landing-hero" id="top">
  <div class="landing-hero-bg"></div>
  <div class="landing-hero-grid">
    <div class="landing-hero-copy">
      <p class="landing-kicker">Open source &middot; Python &middot; Fast-time</p>
      <h1>Network-aware fast-time simulation for low-altitude air mobility</h1>
      <p class="landing-lead">LOFT-Sim treats corridors, vertiports, crossing points and CNS services as managed airspace resources with monitored states, not just inputs to a flight plan. Design structured airspace in <strong>LOFT-Edit</strong>, then run and compare operating policies in <strong>LOFT-Sim</strong>, in one reproducible environment.</p>
      <div class="landing-actions">
        <a class="landing-button landing-button-primary" href="{{ '/getting-started/' | relative_url }}">Get started</a>
        <a class="landing-button" href="{{ '/documentation/' | relative_url }}">Read the docs</a>
        <a class="landing-button landing-button-github" href="https://github.com/michigan-traffic-lab/LOFT-Sim">
          <svg class="landing-button-icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 .7a11.3 11.3 0 0 0-3.6 22c.6.1.8-.2.8-.5v-2.1c-3.3.7-4-1.4-4-1.4-.5-1.4-1.3-1.7-1.3-1.7-1.1-.7.1-.7.1-.7 1.2.1 1.8 1.2 1.8 1.2 1.1 1.8 2.8 1.3 3.5 1 .1-.8.4-1.3.8-1.6-2.7-.3-5.5-1.3-5.5-5.9 0-1.3.5-2.4 1.2-3.2-.1-.3-.5-1.5.1-3.2 0 0 1-.3 3.2 1.2a11 11 0 0 1 5.8 0c2.2-1.5 3.2-1.2 3.2-1.2.6 1.7.2 2.9.1 3.2.8.9 1.2 1.9 1.2 3.2 0 4.6-2.8 5.6-5.5 5.9.4.4.8 1.1.8 2.2v3.3c0 .3.2.7.8.5A11.3 11.3 0 0 0 12 .7Z"/></svg>
          <span>GitHub</span>
        </a>
      </div>
    </div>
    <figure class="landing-hero-visual">
      <img src="{{ '/figures/simulator/sample-demo-web-viewer.webp' | relative_url }}" alt="LOFT-Sim browser viewer running the Ann Arbor sample scenario with live vehicle, network and simulation panels" loading="eager" decoding="async">
      <figcaption>The LOFT-Sim browser viewer running the Ann Arbor North Campus sample scenario.</figcaption>
    </figure>
  </div>
  <ul class="landing-stats" aria-label="At a glance">
    <li><strong>4</strong><span>scenario inputs: network, demand, operating policy, environment</span></li>
    <li><strong>2</strong><span>coupled layers: network operation and vehicle execution</span></li>
    <li><strong>5</strong><span>built-in strategic policies, from 4-D reservation to DCB</span></li>
    <li><strong>7</strong><span>ACI domains for external controllers in Python</span></li>
  </ul>
</section>

<section class="landing-demo" id="demo" aria-labelledby="landing-demo-title">
  <div class="landing-demo-frame">
    <div class="landing-demo-intro">
      <p class="landing-kicker">Platform demo</p>
      <h2 id="landing-demo-title">From an empty map to an evaluated scenario in one workflow.</h2>
      <p>Draw an airspace network over a real map in LOFT-Edit, attach demand and an operating policy, validate and export, then watch the scenario run in the LOFT-Sim viewer.</p>
    </div>
    <figure class="landing-video-card">
      <video controls preload="metadata" poster="{{ '/figures/landing/demo-poster.webp' | relative_url }}">
        <source src="https://cherryh2021.github.io/LOFT-Sim-Airspace-Editor/figures/airspace-ide/796e2f15227dce3f04883583ce00ec5f.mp4" type="video/mp4">
        Your browser does not support the video tag.
      </video>
    </figure>
  </div>
</section>

<section class="landing-section" id="why" aria-labelledby="landing-why-title">
  <div class="landing-section-heading">
    <p class="landing-kicker">Why LOFT-Sim</p>
    <h2 id="landing-why-title">Built for the shift from flight-by-flight coordination to shared-resource management.</h2>
    <p>Existing airspace simulators are flight-centric: the aircraft and its trajectory are the only first-class objects. As urban air mobility moves toward dense, high-tempo service, management shifts toward the capacity and state of shared airspace resources. LOFT-Sim makes that resource layer explicit, the way road-traffic simulators model edges and junctions and not only vehicles.</p>
  </div>
  <div class="landing-card-grid">
    <article class="landing-card">
      <svg class="landing-card-icon" viewBox="0 0 48 48" aria-hidden="true"><circle cx="10" cy="14" r="4"/><circle cx="38" cy="12" r="4"/><circle cx="24" cy="30" r="4"/><circle cx="40" cy="38" r="4"/><circle cx="8" cy="38" r="4"/><path d="M13 16l8 11M35 14l-8 13M27 33l10 4M21 33l-10 3" fill="none" stroke="currentColor" stroke-width="2"/></svg>
      <h3>Airspace resources are first-class objects</h3>
      <p>Corridors, vertiports with approach and departure paths, crossing and merging points, contingency landing sites and CNS support services are editable, reusable objects with stable identifiers and persistent monitored states: occupancy, flow, queues, closures and capacity use.</p>
    </article>
    <article class="landing-card">
      <svg class="landing-card-icon" viewBox="0 0 48 48" aria-hidden="true"><rect x="6" y="8" width="36" height="12" rx="2" fill="none" stroke="currentColor" stroke-width="2"/><rect x="6" y="28" width="36" height="12" rx="2" fill="none" stroke="currentColor" stroke-width="2"/><path d="M16 20v8M32 28v-8" fill="none" stroke="currentColor" stroke-width="2"/><path d="M13 25l3 3 3-3M29 23l3-3 3 3" fill="none" stroke="currentColor" stroke-width="2"/></svg>
      <h3>Two layers, one closed loop</h3>
      <p>A network operation layer monitors element states and applies policy decisions as per-flight instructions. A vehicle execution layer realizes them as motion under local rules, traffic awareness, CNS conditions and vehicle limits, then reports states back. Decisions flow down, realized operations flow up.</p>
    </article>
    <article class="landing-card">
      <svg class="landing-card-icon" viewBox="0 0 48 48" aria-hidden="true"><path d="M8 14h32M8 24h32M8 34h32" fill="none" stroke="currentColor" stroke-width="2"/><circle cx="18" cy="14" r="3.5"/><circle cx="30" cy="24" r="3.5"/><circle cx="14" cy="34" r="3.5"/></svg>
      <h3>Policies are data, not code</h3>
      <p>Trajectory-based 4-D reservation and aggregate-based demand-capacity balancing ship as built-in strategies selected in XML. Tactical following and sequencing rules, contingency closures and per-element overrides live in the same file. External controllers plug in through the Python ACI without touching the core.</p>
    </article>
  </div>
</section>

<section class="landing-section" id="architecture">
  <div class="landing-section-heading">
    <p class="landing-kicker">Architecture</p>
    <h2>From scenario inputs to evaluation outputs.</h2>
    <p>Four independent scenario inputs feed a two-layer fast-time core. The network operation layer manages shared airspace resources and issues per-flight instructions; the vehicle execution layer realizes them as motion and reports states back. Element and vehicle histories support evaluation in four dimensions.</p>
  </div>
  {% include architecture-figure.html %}
  <div class="landing-arch-notes">
    <article>
      <h3>Inputs are reusable files</h3>
      <p>The airspace network (OSM), demand, operation strategy and simulation configuration are separate documents. Change one and hold the others fixed, so comparisons across policies reuse the same network and demand assumptions.</p>
    </article>
    <article>
      <h3>Two layers, one loop</h3>
      <p>The policy manager applies strategic, tactical and contingency decisions to monitored element states and translates them into assignments, holds and routing. Each vehicle closes its own estimator, controller and dynamics loop at configurable update intervals.</p>
    </article>
    <article>
      <h3>Outputs are comparable</h3>
      <p>SUMO-style XML outputs and batch summaries record vehicle, trip, element and safety histories, so the same scenario can be evaluated for safety, efficiency, resilience and external impact across runs and random seeds. <a href="{{ '/simulation/architecture/' | relative_url }}">Read the architecture guide &rarr;</a></p>
    </article>
  </div>
  <div class="landing-pipeline">
    <div>
      <span>01</span>
      <h3>Create</h3>
      <p>Draw the airspace network over an OpenStreetMap base map in LOFT-Edit, place support services, smooth the geometry and write demand and configuration files.</p>
    </div>
    <div>
      <span>02</span>
      <h3>Validate</h3>
      <p>Run scenario-wide checks on tags, topology, routes, demand references and simulation settings, with one-click fixes for the common cases.</p>
    </div>
    <div>
      <span>03</span>
      <h3>Simulate</h3>
      <p>Run the exported package headless, in the browser viewer, or as parallel random-seed replications. Attach an ACI controller when a policy lives outside the simulator.</p>
    </div>
    <div>
      <span>04</span>
      <h3>Evaluate</h3>
      <p>Compare delay, spacing margins, queues, closures, energy and computation across policies from SUMO-style XML outputs and batch summaries.</p>
    </div>
  </div>
</section>

<section class="landing-section" id="features" aria-labelledby="landing-features-title">
  <div class="landing-section-heading">
    <p class="landing-kicker">What is included</p>
    <h2 id="landing-features-title">Everything needed to go from an airspace concept to a controlled experiment.</h2>
  </div>
  <div class="landing-feature-grid">
    <article>
      <h3>LOFT-Edit</h3>
      <p>A JOSM-based editor with airspace presets, map styling, geometry smoothing (Catmull-Rom, B-spline, NURBS, Chaikin), a demand panel, validation with quick fixes and one-click package export.</p>
    </article>
    <article>
      <h3>Digital airspace network</h3>
      <p>Plain OpenStreetMap files with 3-D waypoints, directed corridors, vertiports and pads, controlled and diverging nodes, contingency sites, route relations and a CNS infrastructure layer.</p>
    </article>
    <article>
      <h3>Demand models</h3>
      <p>Origin-destination or route-bound flows with Poisson, uniform, probability and fixed-count arrivals, vehicle types, service classes and priorities.</p>
    </article>
    <article>
      <h3>Operation strategy library</h3>
      <p>4-D volume reservation (first-come-first-served and optimized), capacity-limited departure and element-centric DCB, plus Newell or IDM following, FCFS node sequencing and threshold-based contingency closures.</p>
    </article>
    <article>
      <h3>Environment and CNS effects</h3>
      <p>Wind and atmosphere, navigation and communication quality, surveillance coverage from the infrastructure layer, and degraded-condition scenarios that reach estimation, control and policy.</p>
    </article>
    <article>
      <h3>Airspace Control Interface</h3>
      <p>A Python runtime API with typed domains for simulation, requests, vehicles, corridors, junctions, vertiports and environment. Observe state, override decisions, step the clock.</p>
    </article>
    <article>
      <h3>Browser viewer</h3>
      <p>A local web viewer streams live telemetry: the network over the base map, vehicles, route envelopes, run metrics and per-vehicle details. Headless mode needs none of it.</p>
    </article>
    <article>
      <h3>Replication and outputs</h3>
      <p>Parallel random-seed batches with per-run metrics and aggregate summaries, and optional XML outputs for vehicles, trips, elements, reservations, safety diagnostics and run-level time series.</p>
    </article>
  </div>
</section>

<section class="landing-section landing-start" id="get-started" aria-labelledby="landing-start-title">
  <div class="landing-start-grid">
    <div>
      <p class="landing-kicker">Get started</p>
      <h2 id="landing-start-title">Three commands to a first run.</h2>
      <p>LOFT-Sim needs Python 3.12 or newer. The first run with the viewer downloads the browser bundle once; headless runs never need it.</p>
      <div class="landing-doc-links">
        <a href="{{ '/installation/' | relative_url }}"><strong>Installation</strong><span>Simulator, LOFT-Edit, Java and JOSM</span></a>
        <a href="{{ '/getting-started/' | relative_url }}"><strong>Getting started</strong><span>Run the sample, then build your own scenario</span></a>
        <a href="{{ '/tutorials/' | relative_url }}"><strong>Tutorials</strong><span>Configuration files, ACI control, batch runs</span></a>
      </div>
    </div>
    <pre class="landing-code"><code>git clone https://github.com/michigan-traffic-lab/LOFT-Sim.git
cd LOFT-Sim
pip install -e .

loft-sim run            # sample scenario in the browser viewer
loft-sim run --nogui    # headless, outputs under outputs/</code></pre>
  </div>
</section>

<section class="landing-section landing-cite" id="cite" aria-labelledby="landing-cite-title">
  <p class="landing-kicker">Citation</p>
  <h2 id="landing-cite-title">Paper and related repositories</h2>
  <blockquote>Xingyi He, Xingmin Wang, Zihao Wang, Zhongwei Zhao, Max Z. Li, and Henry X. Liu. <em>LOFT-Sim: A Fast-Time Traffic Simulator for Aggregate-Based Urban Air Mobility Operations.</em> Manuscript in preparation, University of Michigan.</blockquote>
  <div class="landing-repo-grid">
    <a href="https://github.com/michigan-traffic-lab/LOFT-Sim"><strong>LOFT-Sim</strong><span>Simulator, ACI, example scenarios and this documentation</span></a>
    <a href="https://github.com/cherryh2021/LOFT-Sim-Airspace-Editor"><strong>LOFT-Edit</strong><span>JOSM-based airspace network editor and scenario packager</span></a>
    <a href="https://github.com/zihaooo/LOFT-Sim-UI"><strong>LOFT-Sim-UI</strong><span>Browser telemetry viewer, fetched automatically on first use</span></a>
  </div>
</section>
