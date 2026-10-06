---
layout: page
title: Simulation Overview
nav_title: Simulation
permalink: /simulation/
---

## Overview

The simulation platform loads a static airspace network built in LOFT-Edit, binds an
independent operation-strategy profile, generates or schedules flights from the
configured demand model, and advances the scenario in time. Its coupled
network-operation and vehicle-execution layers exchange element assignments,
local rules, and reported vehicle states. Strategic, tactical, and contingency
modules operate on monitored network state, while the performance model
filters raw references before low-level tracking and supplies envelope and
energy parameters used during true-state propagation. The environment/CNS
interfaces provide wind, atmosphere, temperature, navigation quality,
communication quality, and traffic-awareness conditions used by guidance,
estimation, dynamics, tactical rules, contingency logic, and outputs. For
statistical studies, the same entry point can run independent random-seed
replications across multiple worker processes and aggregate per-seed metrics.
The runtime also exposes ACI, a programmable Python override layer. Controllers
can query requests, vehicles, and airspace elements; submit demand; apply typed
state changes; and advance the scenario without changing simulator internals or
selecting a special configuration mode.

## What This Section Covers

- [Architecture](./architecture/): scenario input contracts, coupled network-operation and vehicle-execution layers, policy cycle, closed-loop vehicle model, and environment/CNS interfaces.
- [Default Model Library](./model-library/): built-in strategic, tactical, and contingency models and how they relate to ACI overrides.
- [Simulation CLI](./cli/): stable `loft-sim` commands for runs, batches, validation, and effective configs.
- [Runtime and Viewer](./runtime/): how to run the simulator, choose a visualization backend, run headless, and where the browser viewer's files come from (pinned download, `LOFT_UI_DIR`, building `ui/` from source).
- [Example Cases](./example-cases/): canonical simulator-only cases for core operating modes.
- [ACI Runtime Control](./aci-runtime-control/): how an external controller observes, acts, and steps the simulator through ACI.
- [Batch Replication](./batch-replication/): how to run independent random seeds in parallel and interpret the batch metrics.
- [Output Files](./output-files/): optional vehicle, trip, corridor, monitored-element, summary, and risk/queueing XML outputs.
- [Traffic Model](./traffic-model/): the reduced-order network, queueing, and access-control assumptions behind the simulation.
- [Airspace Network](../airspace-network/): the OSM network format the simulator loads (element IDs, `way_type`, tag units and tag policy).

## Runtime Inputs

The simulation combines:

- a saved network file such as `example/scenarios/sample_demo/network/airspace_network.osm`
- a demand configuration such as `example/scenarios/sample_demo/config/demand_config.xml`
- an operation strategy such as `example/scenarios/sample_demo/config/operation_strategy.xml`
- a simulation configuration such as `example/scenarios/sample_demo/config/simulation_config.xml`
- optionally, a CNS infrastructure layer such as `example/scenarios/sample_demo/network/infrastructure.osm`
- optionally, a background OSM context file such as the shared basemap `example/basemap/ann_arbor_north_campus.osm`
- optionally, an additional post-processing file such as `example/scenarios/sample_demo/config/additional.xml`

## Typical Entry Points

```bash
loft-sim run
```

A bare `loft-sim run` executes the flagship `sample_demo` scenario and opens
the browser web viewer, the default GUI. Select a backend explicitly with
`--visualization web|none`, or run headless with `--nogui`
(`--webui` survives only as a legacy alias for `--visualization web`):

```bash
loft-sim run --visualization web
loft-sim run --nogui
```

Strategic 4D example:

```bash
loft-sim run -c example/scenarios/default/config/sim_config_preflight.xml --nogui
```

Parallel random-seed batch:

```bash
loft-sim batch -c example/scenarios/default/config/sim_config_preflight.xml --batch-runs 100 --batch-workers 16
```

Runtime control through ACI:

```python
from loft import aci
aci.start(config_file="example/scenarios/default/config/simulation_config.xml", gui=False)
```

## Scope

LOFT-Sim is currently best suited to:

- airspace design and corridor-network studies
- strategic admission, routing, and reservation-policy testing
- tactical airspace-unit rule testing for corridors, protected nodes, and derived Vertiport terminal zones
- wind, CNS-quality, vehicle-profile, and energy sensitivity studies
- optimizer, traffic-manager, or learning-agent coupling through Python ACI
- parameter studies on demand, spacing, containment buffers, and contingency thresholds
- statistical replications and policy sweeps over independent random seeds
