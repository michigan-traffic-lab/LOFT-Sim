---
layout: default
title: ACI Reference
nav_title: ACI
permalink: /aci/
---

<header class="docs-intro-header">
  <p class="docs-intro-tagline">Runtime observation and control for LOFT-Sim</p>
  <h1 id="introduction-to-aci"><svg class="docs-icon" aria-hidden="true"><use href="#i-plug"/></svg>Introduction to ACI</h1>
</header>

<section class="docs-intro-section" aria-labelledby="introduction-to-aci">
  <p><strong>ACI</strong>, the Airspace Control Interface, is LOFT-Sim's Python interface for observing a running simulation and applying real-time control decisions. It connects an external controller to simulation state without replacing the scenario, airspace network, or strategic-layer configuration.</p>
  <p>The configured strategic layer provides the operating baseline. During a run, an ACI controller can inspect requests, vehicles, airspace resources, and environmental conditions, then override supported decisions or commands. If no ACI controller is connected, the scenario continues with its configured internal models.</p>

  <div class="docs-callout">
    <strong>Control boundary.</strong> ACI can override supported operational decisions, but route validity, vehicle compatibility, physical limits, and hard safety constraints remain enforced by LOFT-Sim. Clearing an override returns that property to its current configured or internally computed value.
  </div>

  <h2 id="aci-concepts"><svg class="docs-icon" aria-hidden="true"><use href="#i-grid"/></svg>Concepts</h2>
  <div class="aci-concept-list">
    <article>
      <h3>Control model</h3>
      <p>The optional operation-strategy file defines the internal baseline: a strategic model can propose admission, delay, or decline; tactical defaults and per-resource rules govern local movement; and a contingency model can change resource state. ACI can override those ordinary operational decisions at runtime, while hard route, vehicle-dynamics, resource-compatibility, and separation-safety constraints remain authoritative.</p>
      <p>For a runtime-controllable value, LOFT-Sim applies the built-in or XML baseline first, then the selected internal model, then an active ACI override, and finally all hard physical and safety constraints. Clearing an override restores the latest baseline or internally computed value; it does not force the opposite state.</p>
      <p>For corridor, junction, and vertiport properties, typed <code>get...Source()</code> methods and <code>getControlSources()</code> report whether the effective value came from <code>aci</code>, <code>internal</code>, <code>operation_strategy</code>, <code>network_representation</code>, <code>derived</code>, or <code>default</code>. The aggregate <code>getControlSource()</code> returns the common source only when every reported property shares one and returns <code>mixed</code> otherwise. <code>getClosure()</code> includes its source in the returned record, whereas <code>getTacticalRule()</code> returns only the effective rule value.</p>
    </article>
    <article>
      <h3 id="aci-conventions">IDs and method conventions</h3>
      <p>Corridors, junctions, and vertiports use semantic IDs from the Digital Airspace Network rather than raw JOSM/OSM numeric IDs. Requests and vehicles use runtime IDs, and each vehicle exposes its source request through <code>aci.vehicle.getRequestID(vehicleID)</code>.</p>
      <ul>
        <li><code>get...</code> methods are read-only and have no operational side effects.</li>
        <li>State-changing methods are typed commands that return structured results and explicitly reject invalid IDs, values, routes, or states.</li>
        <li>Values use SI base units unless documented otherwise; temperatures are in degrees Celsius. Unit suffixes are used only for non-SI-base quantities such as <code>capacity_veh_per_hour</code> and <code>density_veh_per_km</code>. The one exception is the record returned by <code>aci.environment.getSample()</code>, whose keys all name their units (<code>wind_mps</code>, <code>density_kgpm3</code>, <code>temperature_c</code>).</li>
        <li>Persistent parameter or decision overrides provide an explicit clear-to-baseline method. Route and destination changes are committed vehicle commands rather than reversible parameter overlays.</li>
        <li>In state-changing commands, required values, such as an ID, a speed, a rule or a capacity, are positional, and optional arguments, such as <code>reason</code>, <code>until</code>, <code>duration</code>, <code>delay</code> and <code>scheduled_departure_time</code>, are keyword-only; so are the arguments of <code>aci.environment.getSample()</code> after <code>x, y, z</code>. Write <code>aci.corridor.close(corridorID, duration=60)</code>, not <code>aci.corridor.close(corridorID, 60)</code>. The signatures on the domain pages mark keyword-only arguments with <code>*</code>.</li>
        <li>Errors: an unknown ID, or an invalid value, route or state, raises <code>ACIException</code>, from getters and commands alike, and a rejected command leaves the state as it was. Catch it as <code>aci.ACIException</code>, or import it with <code>from loft.aci import ACIException</code>. A positional value for a keyword-only argument, or an unknown keyword, raises Python's own <code>TypeError</code>.</li>
      </ul>
    </article>
    <article>
      <h3>Interface scope</h3>
      <p>ACI is a runtime override layer, not a model selected in configuration. Do not declare ACI in <code>operation_strategy.xml</code>; the same scenario configuration can run unattended or under an ACI controller.</p>
      <p>ACI is organized into typed domains rather than a generic parameter API. Demand is represented by request objects; network state comes from the airspace-resource domains or the simulation snapshot; and route information belongs to requests and vehicles. Strategic, tactical, and contingency models are observed or overridden through these object domains rather than exposed as separate command domains. There is no public network, operation, contingency, metrics, events, model, or generic parameter domain; their useful behavior is available through the typed domains, the simulation snapshot, and configured output files.</p>
      <p>Detailed offline metrics remain output-file products, while <code>aci.simulation.getStatistics()</code> provides compact live counters. ACI is the supported external real-time control interface; the browser visualization is a viewer, not another control surface.</p>
    </article>
  </div>
</section>

<section class="docs-intro-section" aria-labelledby="aci-commands">
  <h2 id="aci-commands"><svg class="docs-icon" aria-hidden="true"><use href="#i-list"/></svg>ACI Commands</h2>
  <p>Select a command domain below. Each domain page contains both the available retrieval methods and its supported state-changing commands, so every concrete instruction is one step away from this directory.</p>

  <div class="aci-command-directory">
    <section class="aci-command-group" aria-labelledby="aci-session-control">
      <h3 id="aci-session-control">Session and simulation</h3>
      <div class="aci-command-list">
        <a href="{{ '/aci/lifecycle/' | relative_url }}">
          <strong>Session lifecycle</strong>
          <span>Start an ACI-owned simulation, advance it one step at a time, and close the session.</span>
        </a>
        <a href="{{ '/aci/simulation-domain/' | relative_url }}">
          <strong>Simulation</strong>
          <span>Retrieve simulation time, run state, configuration, live statistics, and a consistent network snapshot.</span>
        </a>
      </div>
    </section>

    <section class="aci-command-group" aria-labelledby="aci-traffic-demand">
      <h3 id="aci-traffic-demand">Traffic and demand commands</h3>
      <div class="aci-domain-list">
        <a class="aci-domain-row" href="{{ '/aci/request-domain/' | relative_url }}">
          <div>
            <strong class="aci-domain-name">Request</strong>
            <span>Observe demand requests and control admission or scheduling decisions.</span>
          </div>
          <span class="aci-domain-action">Open command reference →</span>
        </a>
        <a class="aci-domain-row" href="{{ '/aci/vehicle-domain/' | relative_url }}">
          <div>
            <strong class="aci-domain-name">Vehicle</strong>
            <span>Observe vehicle execution and issue supported motion, route, or destination commands.</span>
          </div>
          <span class="aci-domain-action">Open command reference →</span>
        </a>
      </div>
    </section>

    <section class="aci-command-group" aria-labelledby="aci-airspace-network">
      <h3 id="aci-airspace-network">Airspace network commands</h3>
      <div class="aci-domain-list">
        <a class="aci-domain-row" href="{{ '/aci/corridor-domain/' | relative_url }}">
          <div>
            <strong class="aci-domain-name">Corridor</strong>
            <span>Inspect corridor traffic and override closures, capacity, restrictions, or tactical rules.</span>
          </div>
          <span class="aci-domain-action">Open command reference →</span>
        </a>
        <a class="aci-domain-row" href="{{ '/aci/junction-domain/' | relative_url }}">
          <div>
            <strong class="aci-domain-name">Junction</strong>
            <span>Observe controlled merging or crossing points and change their local state or rule.</span>
          </div>
          <span class="aci-domain-action">Open command reference →</span>
        </a>
        <a class="aci-domain-row" href="{{ '/aci/vertiport-domain/' | relative_url }}">
          <div>
            <strong class="aci-domain-name">Vertiport</strong>
            <span>Inspect pads, queues, reservations and terminal zones; override closure, pad capacity or terminal rule.</span>
          </div>
          <span class="aci-domain-action">Open command reference →</span>
        </a>
      </div>
    </section>

    <section class="aci-command-group" aria-labelledby="aci-operating-conditions">
      <h3 id="aci-operating-conditions">Operating-condition commands</h3>
      <div class="aci-command-list">
        <a href="{{ '/aci/environment-domain/' | relative_url }}">
          <strong>Environment</strong>
          <span>Sample environmental and CNS conditions and update supported runtime inputs.</span>
        </a>
      </div>
    </section>
  </div>
</section>

<section class="docs-intro-section" aria-labelledby="minimal-example" markdown="1">
<h2 id="minimal-example"><svg class="docs-icon" aria-hidden="true"><use href="#i-play"/></svg>Minimal example</h2>

A complete session: start the bundled `default` scenario headless, confirm every pending
request that no controller has decided yet, advance the clock, and close.
Run it from the repository root.

```python
from loft import aci

aci.start(
    config_file="example/scenarios/default/config/simulation_config.xml",
    gui=False,
)
try:
    for _ in range(500):
        for request_id in aci.request.getPendingIDList():
            if aci.request.getDecisionOverride(request_id) is None:
                aci.request.confirm(request_id)
        aci.simulationStep()
    print(aci.simulation.getStatistics())
finally:
    aci.close()
```

The controller reads one consistent simulation instant, applies typed
overrides, and then advances the clock. File-based and ACI-submitted demand use
the same request ledger, and a new request is observable before its vehicle is
created, which gives the controller a decision opportunity. A controller can
also decide per request, for example confirm only the requests whose
`aci.request.getPriority(request_id)["rank"]` is above 0 and
`aci.request.delay(request_id, delay=30)` the others.

The [Session Lifecycle]({{ '/aci/lifecycle/' | relative_url }}) page explains
the start options, and the [Build an ACI Controller]({{ '/tutorials/aci-runtime-control/' | relative_url }})
tutorial grows this loop into a controller that also acts on vehicles and
airspace resources.
</section>
