# LOFT-Sim Examples

## Scenarios

`scenarios/` holds exactly two maintained scenarios:

| Scenario | Status | Use it for |
| --- | --- | --- |
| [`scenarios/default/`](scenarios/default/README.md) | Evolving | The recommended-defaults showcase. Copy this one when you start your own. |
| [`scenarios/case_study/`](scenarios/case_study/README.md) | Evolving | The paper's case study: its network, demand and operation strategy, run by the corrected simulator. Its numbers therefore differ from the published ones — for those, use the `archive/paper-reproduction` branch. |

Both are fingerprinted by `tests/golden/`. They share one viewer background
map, [`basemap/`](basemap/README.md), which is display data and not a
simulation input.

`cases/` holds single-purpose configs that exercise one feature each; they are
not scenarios. The `sample_demo_1` editor export that used to sit beside the
scenarios is a test fixture and now lives in `tests/data/sample_demo_1/`.

## Inputs

The examples separate three independent inputs:

- the airspace network defines geometry and resources;
- the demand file defines request arrivals;
- the optional Operation Strategy XML selects built-in strategic and tactical rules.

ACI is a Python runtime override API. It is never selected as a strategic
model and does not appear in Operation Strategy XML.

## ACI examples

All three scripts use `config_aci.xml`, whose demand file is intentionally
empty and whose Operation Strategy input is omitted. The resulting defaults
are: no strategic operation, Newell corridor/terminal following, FCFS
junction sequencing, and no network-level contingency model.

```bash
python example/01_basic_live_state.py
python example/02_request_override_strategy.py
python example/03_runtime_control_strategy.py
```

### 01 — Basic live state

Submits one request through `aci.request`, advances the simulation, and reads
the resulting Vehicle through `aci.vehicle` and
`aci.simulation.getSnapshot()`.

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

## Config-driven cases

The `cases/` directory contains examples for demand-only defaults, 4D Volume,
capacity-limited departure, ACI-controlled demand, batch execution, and a
short smoke test. See [cases/README.md](cases/README.md).
