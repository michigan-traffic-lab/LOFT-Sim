---
layout: page
title: Toy Simulation with ACI
permalink: /tutorials/toy-simulation/
---

## Run a Small Controller Loop

The following pattern starts the maintained scenario, submits one request,
observes its decision state, and advances the simulation:

```python
from loft import aci

aci.start(config_file="example/scenarios/default/config/simulation_config.xml", gui=False)
try:
    result = aci.request.submit(
        origin="M-Air",
        destination="Michigan Medicine",
        requested_departure_time=aci.simulation.getTime() + 1,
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

`M-Air` and `Michigan Medicine` are vertiports of the bundled `default`
scenario. For any other network, take the origin and destination from
`aci.vertiport.getIDList()`.

ACI needs no special simulation mode. The optional operation-strategy XML
continues to define the internal baseline, and ACI decisions override it at
runtime. Continue with the [ACI Runtime Control tutorial](../aci-runtime-control/).
