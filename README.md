<p align="center">
  <img src="doc/assets/img/loft-sim-icon.png" alt="LOFT-Sim icon" width="140">
</p>

# LOFT-Sim

LOFT-Sim (**LO**w-altitude **F**ast-time **T**raffic **Sim**ulator) is an
open-source fast-time simulator for structured low-altitude UAM operations.
It combines a digital 3D airspace network, request demand, layered operation
management, and closed-loop Vehicle execution.

Airspace networks are built in
[LOFT-Edit](https://github.com/michigan-traffic-lab/LOFT-Edit), a separate
JOSM-based editor that exports the scenario packages this simulator
consumes (see `example/scenarios/`). To build or edit networks, install LOFT-Edit
next to this checkout as described in [Installation](doc/installation.md).

## Architecture

The simulation core contains two stable runtime layers:

- the **Network Operation Layer** evaluates strategic, local tactical, and
  contingency decisions against demand, environment, and monitored element
  state;
- the **Vehicle Execution Layer** follows a three-dimensional waypoint route
  through estimation, intent, guidance, performance limits, dynamics, and
  hard safety constraints.

Operation strategies are data inputs. Testing another built-in strategy should
not require changes to the simulation core.

```text
Simulation Configuration ─┐
Airspace Network ─────────┼─> Simulation Core ─> Outputs
Demand ───────────────────┤
Operation Strategy (opt.) ┘
                           ↑
                     ACI runtime overrides
```

## Input separation

### Simulation Configuration

`simulation_config.xml` defines runtime, time window, Vehicle/environment
parameters, output paths, and references to the other input modules.

### Airspace Network

The OSM/JOSM network contains static geometry and resource representation:
three-dimensional waypoints, topology, element class, nominal speed, Vehicle
access, vertiport pads, and control-region geometry. It does not contain
operation-policy rules.

Vertical flight is represented directly by the 3D path. A user does not need
to draw or label a special `vertiport_interface` Corridor; that value is only
accepted as an advanced compatibility override. Terminal zones are derived
from route endpoints and configurable distance/time/clearance-altitude rules.

### Demand

The demand XML defines request streams. Supported arrival models include
Poisson rate, uniform volume, fixed period, per-second probability, and a fixed
number over a time window. Demand generation is independent of strategic
operation management.

### Operation Strategy

`operation_strategy.xml` is optional and is referenced by:

<!-- loft-xml: inside <simulation_config> -->
```xml
<input>
  <operation_strategy_file value="operation_strategy.xml" />
</input>
```

It may select one internal strategic model, tactical defaults, class defaults,
per-element tactical overrides, and a contingency model. If it is omitted:

- Strategic Operation: none;
- Corridor and terminal-zone following: Newell;
- controlled Junction sequencing: FCFS;
- network-level contingency model: disabled.

Built-in strategic models are:

| Model | Purpose |
| --- | --- |
| `4d_volume` | Buffered 4D resource reservation |
| `4d_volume_opt` | Rolling-horizon optimized 4D reservation |
| `capacity_limited_departure` | Capacity-based ground hold and release |
| `element_centric_dcb` | Element-centric demand-capacity balancing |

Poisson is a Demand arrival model, not a strategic model. ACI is a runtime
interface, not a strategic model, and is never declared in XML.

## Airspace Control Interface (ACI)

ACI is the sole public Python interface for real-time control. It reads current
state and places typed overrides above default/internal operation decisions.
Hard physical and safety constraints remain authoritative.

The public surface contains only:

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

`aci.request` represents both demand observation and request-level strategic
decisions. For example:

```python
import aci

aci.start(["loft", "-c", "example/tutorials/aci/config_aci.xml", "--nogui"])

result = aci.request.submit("M-Air", "Michigan Medicine")
request_id = result["request_id"]
aci.request.confirm(request_id)       # overrides the internal/default decision

aci.simulationStep()
vehicle_ids = aci.vehicle.getIDList()
print(aci.vehicle.getSnapshot(vehicle_ids[0]))

aci.close()
```

Request `release` is an internal lifecycle transition; it is not a Vehicle
command. `confirm`, `hold`, `delay`, and `decline` are operator decisions,
while `cancel` is limited to withdrawal of a request submitted through ACI.

There are no public Demand, Drone, Network, Operation, Contingency, Metrics,
Model, Event, WebSocket-policy, policy-hook, generic `applyAction`, or generic
`setParameter` interfaces. Runtime statistics are available through
`aci.simulation.getStatistics()`; detailed analysis remains output-file based.

See [the ACI guide](doc/aci.md) for domain-by-domain retrieval and state-change
methods.

## Installation and quick start

LOFT-Sim requires Python 3.12 or newer. The core install includes the
simulation engine and the browser-based web viewer (the default GUI);
the legacy desktop viewer and experiment plotting are optional extras.

```bash
git clone https://github.com/michigan-traffic-lab/LOFT-Sim.git
cd LOFT-Sim
python3 -m venv .venv           # Python 3.12+; Windows: py -3.13 -m venv .venv
source .venv/bin/activate       # Windows PowerShell: .\.venv\Scripts\Activate.ps1
pip install -e .                # core + web viewer (default GUI)
pip install -e .[viz]           # + legacy desktop VisPy/Qt viewer
pip install -e .[experiments]   # + plotting for experiments/
pip install -e .[all]           # everything

loft-sim validate -c example/scenarios/sample_demo/config/simulation_config.xml
loft-sim run            # runs example/scenarios/sample_demo in the browser web viewer
loft-sim run --nogui    # headless
```

The first GUI run downloads the pinned web-viewer bundle (one time,
cached); headless runs never need it. The viewer's source is in
[`ui/`](ui/README.md); with Node.js 20.19+ or 22.12+ (Node 22 LTS
recommended), `loft-sim ui build` builds it from this checkout instead (see
[Runtime and Viewer](doc/simulation/runtime.md#web-viewer-files)).

Bundled scenarios and example configs are referenced relative to the
repository root, so run `loft-sim` from the repository checkout (or pass an
absolute path with `-c`).

Useful commands:

```bash
# Headless run
loft-sim run --nogui

# Explicit visualization backend
loft-sim run --visualization web    # browser viewer (default GUI)
loft-sim run --visualization none   # headless
loft-sim run --visualization vispy  # legacy desktop viewer, needs loft-sim[viz]

# Inspect all effective defaults and resolved inputs
loft-sim dump-effective-config \
  -c example/scenarios/default/config/simulation_config.xml

# Parallel replications
loft-sim batch \
  -c example/tutorials/cases/config_batch_smoke.xml \
  --batch-runs 4 --batch-workers 2 \
  --batch-output-dir outputs/examples/batch_smoke
```

`python run_sim.py` remains a compatibility wrapper for the CLI. The browser
web viewer is the default GUI; the VisPy desktop viewer is a legacy
alternative over the same simulation core. Neither is an operation-strategy
interface.

## Examples

| Example | Command |
| --- | --- |
| Flagship scenario (sample_demo) | `loft-sim run` |
| Demand with default operations | `loft-sim run -c example/tutorials/cases/config_poisson.xml --nogui` |
| 4D Volume | `loft-sim run -c example/tutorials/cases/config_4d_volume.xml --nogui` |
| Capacity-limited departure | `loft-sim run -c example/tutorials/cases/config_capacity_limited_departure.xml --nogui` |
| Basic ACI lifecycle | `python example/tutorials/aci/01_basic_live_state.py` |
| Request decision overrides | `python example/tutorials/aci/02_request_override_strategy.py` |
| Runtime element/Vehicle control | `python example/tutorials/aci/03_runtime_control_strategy.py` |

The ACI example config uses an intentionally empty demand file. This is a
Demand choice, not a special ACI or strategic mode.

## Outputs

Optional XML outputs include:

| Output | Purpose |
| --- | --- |
| `summary.xml` | Simulation aggregate time series |
| `fcd.xml` | Per-Vehicle state, trajectory, and energy snapshots |
| `tripinfo.xml` | Completed-trip summaries |
| `preflight_schedule.xml` | Strategic 4D reservations |
| `corridor_output.xml` | Corridor traffic state |
| `element_output.xml` | Monitored element occupancy, queues, flow, and closures |
| `safety_metrics.xml` | Separation, containment, and holding diagnostics |

Generated files belong under `outputs/`, which is ignored by Git but is not
deleted automatically.

## Repository layout

```text
.
|-- aci.py                         # public ACI facade
|-- loft/                          # simulator package
|   |-- config/                    # input loading and Operation Strategy binding
|   |-- netops/                    # Network Operation Layer
|   |-- core/                      # Vehicle agent and network representation
|   |-- runtime/                   # simulation/session/request lifecycle
|   `-- integration/               # ACI domains
|-- ui/                            # browser viewer source (TypeScript, Vite, three.js)
|-- example/
|   |-- basemap/                   # shared viewer background map (not a sim input)
|   |-- tutorials/                 # feature lessons: cases/ (config-only), aci/ (Python runtime API)
|   `-- scenarios/                 # default, case_study (paper), sample_demo, m_air (editor exports)
|-- schema/                        # generated XSDs for every config file type
|-- experiments/                   # paper case-study pipeline (see its README)
|-- doc/                           # Documentation Website source
|-- tests/                         # pytest suite incl. golden regression run
|-- tools/                         # convention checker, schema generator, doc/example runner
|-- scripts/                       # maintenance tools (legacy-network migration)
`-- outputs/                       # generated, ignored, retained locally
```

## Documentation

- [Installation](doc/installation.md) (LOFT-Sim and LOFT-Edit)
- [Getting started](doc/getting-started.md)
- [Configuration](doc/configuration.md)
- [Simulation architecture](doc/simulation/architecture.md)
- [Operation Strategy](doc/configuration/operation-strategy.md)
- [ACI](doc/aci.md)
- [Airspace network](doc/airspace-network.md)
- [Tutorials](doc/tutorials.md)

## Paper and citation

LOFT-Sim is described in:

> Xingyi He, Xingmin Wang, Zihao Wang, Zhongwei Zhao, Max Z. Li, and
> Henry X. Liu. "LOFT-Sim: A Fast-Time Traffic Simulator for Structured
> Urban Air Mobility Operations."

The full case-study pipeline behind the paper is under
[`experiments/`](experiments/README.md). Citation metadata is in
[`CITATION.cff`](CITATION.cff).

## Related repositories

- [LOFT-Edit](https://github.com/michigan-traffic-lab/LOFT-Edit)
  — JOSM-based airspace network editor: networks, demand, configuration,
  validation and scenario-package export.

The browser viewer is part of this repository, under [`ui/`](ui/README.md).

## License

The license is still being finalized (expected BSD-3-Clause); see
[`LICENSE`](LICENSE). Until then, please contact the maintainers before
redistributing or reusing this code.
