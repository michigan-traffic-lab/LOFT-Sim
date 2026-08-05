---
layout: page
title: ACI Session Lifecycle
permalink: /aci/lifecycle/
---

## Lifecycle Functions

| Function | Description |
| --- | --- |
| `aci.start(...)` | Construct one simulation session and make its domains available |
| `aci.simulationStep(step=None)` | Advance the active session by one configured step or an explicitly supplied duration |
| `aci.close()` | Close the active session and release its runtime resources |

Calling `aci.start()` twice without first calling `aci.close()` is an error.
Use a `try`/`finally` block for controllers that may raise exceptions:

```python
from loft import aci

aci.start(config_file="example/scenarios/default/config/simulation_config.xml")
try:
    for _ in range(500):
        # Read state and apply this step's overrides here.
        aci.simulationStep()
finally:
    aci.close()
```

## Starting a Session

The simulation configuration remains the primary input. Common keyword
overrides are listed below; scenario files should hold reproducible values for
normal studies.

| Argument | Type | Purpose |
| --- | --- | --- |
| `config_file` | path | Simulation-configuration XML |
| `network_file` | path | Override the Digital Airspace Network file |
| `demand_file` | path | Override the demand file |
| `gui` | `bool` or `str` | `True` opens the browser web viewer for this direct session, `False` runs headless; the strings `"web"`, `"vispy"`, and `"none"` select a backend explicitly |
| `time_step` | `float` | Override the configured step duration |
| `begin_time` | `float` | Override the simulation start time |
| `total_duration` | `float` | Override the run duration |
| `arrival_rate_per_sec` | `float` | Override the aggregate demand arrival rate in requests/second |
| `demand_rate_per_hour` | `float` | Override the aggregate demand arrival rate in requests/hour |
| `random_seed` | `int` | Override the random seed |

Command-list startup is also supported:

<!-- loft-example: skip - one call in isolation; the complete session is the first block on this page -->
```python
aci.start([
    "loft",
    "--config",
    "example/scenarios/default/config/simulation_config.xml",
    "--nogui",
])
```

No ACI flag is required in the simulation or operation-strategy XML. Importing
ACI and starting the session is sufficient to attach a controller.

## Control-Loop Timing

A controller normally reads the state for the current simulation instant,
applies zero or more overrides, and then calls `aci.simulationStep()`. Newly
submitted requests enter an observable pending state before vehicle creation,
so the controller can inspect and decide them. Request release is an internal
transition after an effective decision has been resolved; it is not a public
ACI command.

Headless and GUI sessions use the same deterministic step sequence. In an
ACI-driven session with the web viewer, the Python script owns pacing:
`aci.simulationStep()` publishes each fresh frame to the browser, and the
browser-side pause/speed controls are display-only. The legacy VisPy viewer's
playback controls affect wall-clock pacing only.

Each explicit step must be finite and greater than zero. If the last requested
step would cross the configured end time, ACI performs one shorter final step
and stops exactly at the horizon; it never advances simulation state beyond
that boundary.
