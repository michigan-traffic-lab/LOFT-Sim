---
layout: page
title: Tutorials
permalink: /tutorials/
---

## Learning Path

These tutorials use the checked-in North Campus scenario so each command can
be run from the repository root:

1. [Hello World Run](./hello-world/): install dependencies, run the default scenario, open the viewer, and inspect outputs.
2. [Configuration Files](./configuration-files/): separate network, demand, optional operation strategy, runtime settings, and outputs.
3. [Toy Simulation](./toy-simulation/): submit one request through ACI, advance the simulator, and read state.
4. [ACI Runtime Control](./aci-runtime-control/): build a controller that observes requests/elements/vehicles and applies runtime overrides.

For a from-zero workflow that starts in the Airspace Network Editor, use
[Getting Started]({{ '/getting-started/' | relative_url }}).

## Before You Start

```bash
pip install -e .
loft-sim validate -c example/scenarios/default/config/simulation_config.xml
```

The tutorial controller uses the same normal simulation configuration. There
is no separate external-policy mode or ACI-specific XML file.
