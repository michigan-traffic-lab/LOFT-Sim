---
layout: page
title: Toy Simulation with ACI
permalink: /tutorials/toy-simulation/
---

## Run a Small Controller Loop

The following pattern starts the maintained scenario, submits one request,
observes its decision state, and advances the simulation:

```python
import aci

aci.start(config_file="example/scenarios/default/config/simulation_config.xml", gui=False)
try:
    result = aci.request.submit(
        origin="VERTIPORT_A",
        destination="VERTIPORT_B",
        requested_departure_time_s=aci.simulation.getTime() + 1,
    )
    request_id = result["request_id"]
    aci.request.confirm(request_id)

    for _ in range(50):
        aci.simulationStep()
        print(aci.request.getState(request_id))
        print(aci.simulation.getStatistics())
finally:
    aci.close()
```

Replace the example origin and destination with IDs returned by
`aci.vertiport.getIDList()` for the loaded network.

ACI needs no special simulation mode. The optional operation-strategy XML
continues to define the internal baseline, and ACI decisions override it at
runtime. Continue with the [ACI Runtime Control tutorial](../aci-runtime-control/).
