# LOFT-Sim Examples

Two kinds of material live here, in two folders that answer two different
questions:

- [`scenarios/`](#scenarios) — complete, runnable worlds. *"What does a
  scenario look like?"* Copy one to start your own.
- [`tutorials/`](#tutorials) — teaching material. *"How do I use feature X?"*
  Each item exercises one feature against the `default` scenario's inputs and
  is not a scenario itself.

They share one viewer background map, [`basemap/`](basemap/README.md), which
is display data and not a simulation input.

## Scenarios

Every scenario is the same self-contained unit
[LOFT-Edit](https://github.com/michigan-traffic-lab/LOFT-Edit) produces:
`config/` holds the four input documents, `network/` the OSM layers, and
generated outputs land in a scenario-local `outputs/` directory that is never
committed.

| Scenario | Status | Use it for |
| --- | --- | --- |
| [`scenarios/default/`](scenarios/default/README.md) | Evolving | The recommended-defaults showcase. When a default improves, this scenario adopts it. |
| [`scenarios/case_study/`](scenarios/case_study/README.md) | Evolving | The paper's case study: its network, demand and operation strategy, run by the corrected simulator. Its numbers therefore differ from the published ones — for those, use the `archive/paper-reproduction` branch. |
| [`scenarios/sample_demo/`](scenarios/sample_demo/README.md) | Evolving | **What a bare `loft-sim run` executes.** The editor's flagship export: multi-route network with merging/diverging, all built-in UAV profiles, a declared CNS infrastructure layer, and contingency landing sites. The most feature-complete input set in the repo. |
| [`scenarios/m_air/`](scenarios/m_air/README.md) | Early | A long-corridor regional network (Ann Arbor → Willow Run → Dearborn → Detroit). Runs, but its inputs are still incomplete. |

`default`, `case_study` and `sample_demo` are fingerprinted by
`tests/golden/`; `m_air` is not (yet). The `sample_demo_1` editor export that used to
sit beside the scenarios is a test fixture and lives in
`tests/data/sample_demo_1/`.

Run any scenario headless from the repo root:

```bash
loft-sim run -c example/scenarios/sample_demo/config/simulation_config.xml --nogui
```

## Tutorials

- [`tutorials/cases/`](tutorials/cases/README.md) — config-only lessons: one
  `config_*.xml` per feature (stochastic demand, 4D volume reservation,
  capacity-limited departure, CNS-degraded environment, vehicle-type
  override, batch execution, smoke tests). Run each with
  `loft-sim run -c <file> --nogui`.
- [`tutorials/aci/`](tutorials/aci/) — Python lessons for ACI, the runtime
  override API. ACI is never selected as a strategic model and does not
  appear in Operation Strategy XML.

```bash
python example/tutorials/aci/01_basic_live_state.py
python example/tutorials/aci/02_request_override_strategy.py
python example/tutorials/aci/03_runtime_control_strategy.py
```

All three scripts use `tutorials/aci/config_aci.xml`, whose demand file is
intentionally empty and whose Operation Strategy input is omitted. The
resulting defaults are: no strategic operation, Newell corridor/terminal
following, FCFS junction sequencing, and no network-level contingency model.

### 01 — Basic live state

Submits one request through `aci.request`, advances the simulation, and reads
the resulting Vehicle from `aci.simulation.getSnapshot()` and through
`aci.vehicle` queries (flight phase, speed, route).

### 02 — Request decision overrides

Implements a small priority-first controller in Python. It submits demand as
individual requests, then calls `confirm()` or `delay()` before the requests
are released. The ACI decision overrides the default internal decision for
that request; ACI itself is not an internal model.

### 03 — Typed runtime control

Demonstrates Vehicle speed/headway commands, a Corridor speed restriction and
closure, and an Environment override. Typed `clear…()` methods restore the
underlying default or Operation Strategy value.

## Public ACI structure

```text
aci.start(...) / aci.simulationStep(...) / aci.close()
aci.simulation
aci.request
aci.vehicle
aci.corridor
aci.junction
aci.vertiport
aci.environment
```

Use the [ACI documentation](../doc/aci.md) for the complete method reference.
There are no separate Demand, Drone, Network, Operation, Contingency, Metrics,
Model, Event, WebSocket-policy, or policy-hook domains.

## Inputs

The examples separate four independent inputs:

- the airspace network defines geometry and resources;
- the demand file defines request arrivals;
- the optional Operation Strategy XML selects built-in strategic and tactical rules;
- the optional CNS infrastructure `.osm` layer (`input.infrastructure_file`)
  derives per-corridor communication / navigation / surveillance support.
