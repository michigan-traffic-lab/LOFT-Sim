---
layout: page
title: Glossary
permalink: /glossary/
---

Short definitions of the terms and abbreviations used across this
documentation, grouped by topic. Each entry links to the page that documents
the term in full.

## Platform and Files

### ACI

The Airspace Control Interface: the Python API that observes a running
simulation and applies typed runtime overrides, domain by domain
(`from loft import aci`). It attaches to a normal scenario and needs no
configuration entry. See the [ACI Reference]({{ '/aci/' | relative_url }}).

### Effective configuration

The complete simulation configuration after built-in defaults are applied to
the keys a file sets. `loft-sim dump-effective-config` prints it as JSON; see
[Effective Config]({{ '/simulation/cli/' | relative_url }}#effective-config).

### JOSM

The Java OpenStreetMap editor. LOFT-Edit runs inside JOSM as a plugin; see
[Installation]({{ '/installation/' | relative_url }}#configure-java-and-josm).

### OSM

OpenStreetMap and its XML file format (`.osm`). An airspace network and a CNS
infrastructure layer are plain `.osm` files of nodes, ways and relations; see
[Airspace Network (OSM contract)]({{ '/airspace-network/' | relative_url }}).

### Package

The self-contained scenario folder that LOFT-Edit's **Export Package** writes
and `loft-sim run -c` runs. See
[Export Package]({{ '/airspace-editor/user-guide/export-package/' | relative_url }}).

### Scenario

One study setup kept in one folder: `config/` holds `simulation_config.xml`,
`demand_config.xml` and the optional `operation_strategy.xml` and
`additional.xml`, and `network/` holds the airspace network and the optional
CNS infrastructure layer. `simulation_config.xml` names every other input, with
paths relative to itself. See
[Getting Started]({{ '/getting-started/' | relative_url }}#3-understand-what-a-scenario-contains).

### UAM

Urban air mobility: passenger and cargo flights by small aircraft at low
altitude over a city, the traffic LOFT-Sim simulates.

## Airspace Network

### AGL

Above ground level. Every altitude in LOFT-Sim, including a node's `altitude`
tag, is a height above the ground directly below the point. There is no
terrain model, so ground is a flat plane at 0. See
[Tag Units]({{ '/airspace-network/' | relative_url }}#tag-units).

### Airspace resource

A part of the airspace network that the simulator manages and monitors during a run: a
corridor, a controlled node or a vertiport. Each has a semantic ID, a
monitored state (occupancy, queues, closure) and local tactical rules. See
[Architecture]({{ '/simulation/architecture/' | relative_url }}#network-operation-layer).

### Auto-split segment

A piece of a corridor way that the network loader splits at an interior node
that is shared, controlled, diverging or a vertiport. The first piece keeps the
corridor's ID and later pieces get `<id>__s2`, `<id>__s3`, and so on.
LOFT-Edit's **Auto-Split Corridors** writes a stable ID for every piece into the
file instead. See [Semantic IDs]({{ '/airspace-network/' | relative_url }}#semantic-ids).

### CNS

Communication, navigation and surveillance: the support services whose quality
affects how well vehicles know their own state and exchange messages. CNS
sites are nodes of the optional infrastructure layer, from which the simulator
derives each corridor's communication and navigation quality. See
[CNS Infrastructure File]({{ '/configuration/cns-infrastructure/' | relative_url }}).

### Contingency landing site

A node with `node_type=cont_site`: an emergency-only landing location. It is
part of the network even when no corridor references it, but it is not an
origin or destination of normal flights, has no pad behavior, and is not an
ACI resource. See
[Semantic IDs]({{ '/airspace-network/' | relative_url }}#semantic-ids).

### Controlled node

A node where vehicles take turns through a protected zone: every
`intersection` (merging point), and any other node except a vertiport that the
operation strategy gives a sequencing rule. Vehicles queue at a stop line and
are sequenced FCFS by default. In ACI a controlled node is a *junction*
(`aci.junction`). See [Traffic Model]({{ '/simulation/traffic-model/' | relative_url }})
and the [Junction Domain]({{ '/aci/junction-domain/' | relative_url }}).

### Corridor

A directed 3D path that vehicles fly along: an OSM way with a `corridor_id`,
whose nodes carry altitudes. The order of its nodes is the direction of
travel. Tags set its `nominal_speed`, `vehicle_access` and
`geofencing_buffer`. See
[Airspace Network (OSM contract)]({{ '/airspace-network/' | relative_url }}).

### Diverging point

A node with `node_type=diverging_point`, where one corridor branches into
several. The loader splits a corridor that passes through one. It is a
controlled node only when the operation strategy gives it a sequencing rule.
See [Airspace Objects]({{ '/airspace-editor/network-editing/objects/' | relative_url }}#node-objects).

### Geofencing buffer

The containment radius around a corridor's centerline, set by the corridor's
`geofencing_buffer` tag or the scenario-wide `separation.geofencing_buffer`
(40 m by default).

### Intersection

A node with `node_type=intersection`, where corridors merge or cross; also
called a merging point. Every intersection is a controlled node. LOFT-Edit
creates it with the **Controlled Node** preset.

### Junction

The ACI's name for a [controlled node](#controlled-node); the junction domain
is `aci.junction`.

### Merging point

An [intersection](#intersection) where corridors join.

### Nominal speed

A corridor's cruise-speed target, its `nominal_speed` tag in m/s. A corridor
without one flies at `vehicle.cruise_speed`.

### Pad count

The number of vehicles that may hold a vertiport at once, departing, arriving
or parked: the vertiport's `pad_count` tag, `1` when absent. See
[Vertiport pad model]({{ '/simulation/traffic-model/' | relative_url }}#vertiport-pad-model).

### Route

An ordered list of corridors, normally from one vertiport to another: an OSM
relation with `type=air_route` and a `route_id`. A route flow names it with
`route="..."`. See
[Create Routes]({{ '/airspace-editor/user-guide/create-routes/' | relative_url }}).

### Semantic ID

The public identity of a network object: `node_id` on nodes, `corridor_id` on
corridors and `route_id` on routes. Demand, the operation strategy, ACI calls
and outputs all refer to network objects by it, never by the raw OSM id. See
[Semantic IDs]({{ '/airspace-network/' | relative_url }}#semantic-ids).

### Smoothing

An optional pass at load time that replaces each corridor's drawn polyline
with a smooth curve (`catmull_rom`, `bspline`, `nurbs` or `chaikin`), set by
`<network_smoothing>` in `additional.xml`. Vehicles and the viewer use the
smoothed path; the network file is not changed. See
[Network Smoothing]({{ '/configuration/additional-config/' | relative_url }}#network-smoothing).

### Terminal zone

The part of a corridor next to a vertiport at the start or end of a route,
where departures and arrivals are handled: pad admission, release and queues.
The simulator derives it from the corridor's geometry and the
`separation.vertiport_terminal_*` settings; it is not drawn. See
[Traffic Model]({{ '/simulation/traffic-model/' | relative_url }}).

### Vehicle access

A corridor's `vehicle_access` tag: the vehicle types allowed to use it, `all`
by default. Routing skips corridors a flight's vehicle type may not use.

### Vertiport

A node with `node_type=vertiport`: a takeoff and landing facility, where
flights start and end. Its capacity is its pad count.

### Vertiport terminal

A corridor drawn as an explicit approach or departure segment between a
vertiport and the corridor network, tagged `way_type=vertiport_terminal` (the
**Vertiport Terminal** preset in LOFT-Edit). It is optional: terminal zones are
derived on whichever corridor starts or ends at the vertiport.

### Way type

The structural class of a corridor way, its `way_type` tag: `corridor` (the
default) or `vertiport_terminal`. It is the only way classification any
behavior keys on.

### Waypoint

An intermediate node of a corridor, carrying its altitude. A node without a
`node_type` is a waypoint.

## Demand and Vehicles

### Arrival model

How a flow generates requests over time: `poisson` (random, exponentially
spaced), `uniform` (evenly spaced), `probability` (one Bernoulli trial per
second) or `count` (a fixed number spread over the flow's time window). See
[Demand Configuration]({{ '/configuration/demand-config/' | relative_url }}).

### Flow

One independent stream of flight requests: a `<flow>` row in
`demand_config.xml` with an arrival model and its parameters, a time window,
and either an origin and destination (an OD flow) or a route (a route
flow). Flows over
the same OD pair add up. See
[Demand Configuration]({{ '/configuration/demand-config/' | relative_url }}).

### OD

Origin-destination: the pair of vertiports a flight travels between. An OD
flow names an `origin` and a `destination` instead of a route, and the
simulator chooses the route: by shortest travel time unless the flow sets
candidate `routes` or a `route_distribution`.

### Request

One flight request, created by a demand flow or submitted through ACI. The
strategic layer decides whether and when it departs; its state is one of
`PENDING`, `HELD`, `CONFIRMED`, `DELAYED`, `DECLINED`, `CANCELLED`, `ACTIVE` and
`COMPLETED`. See the [Request Domain]({{ '/aci/request-domain/' | relative_url }}).

### Request ledger

The simulator's record of every request and the decisions on it. Every request
from the demand file and every request submitted through ACI is entered,
including those a strategic model declines.

### Vehicle type

A named vehicle profile: mass, battery, speed and acceleration limits, power
coefficients and attitude limits. The built-in types are `quadrotor`,
`fixed_wing` and `hybrid`; a flow that names no type flies `hybrid`. See
[Vehicle types]({{ '/configuration/demand-config/' | relative_url }}#vehicle-types).

### vType

The `<vType>` row in `demand_config.xml` that defines a vehicle type or
overrides fields of a built-in one; SUMO uses the same element name. It is the
only place to set a vehicle parameter.

## Operations

### 4D volume

A strategic model (`4d_volume`) that reserves space and time, the four
dimensions, for every admitted flight: time intervals on each corridor,
controlled node and vertiport pad along its route. A departure is shifted
later until its reservations are conflict-free or its delay reaches
`max_departure_delay`. `4d_volume_opt` also optimizes the order in which
requests are booked. See the
[Default Model Library]({{ '/simulation/model-library/' | relative_url }}#4d-reservation-models).

### Capacity-limited departure

A strategic model (`capacity_limited_departure`) that holds requests in a
departure queue and releases them when a capacity meter for their origin,
route or path resources allows.

### Closure

A temporary state in which an airspace resource is closed to traffic, set by
the contingency model or by an ACI command. When the contingency model closes
a resource, airborne vehicles keep flying their assigned route, and flights
not yet released reroute, re-meter or stay on the ground, as their strategic
model allows.

### Contingency layer

The part of the operation strategy that reacts to degraded conditions. Its
built-in model, `threshold_closure`, closes an airspace resource for a while after
several consecutive samples of poor CNS quality, strong wind or high
temperature; by default the layer is disabled.

### DCB

Demand-capacity balancing: strategic models (`element_centric_dcb`,
`element_centric_dcb_opt`) that admit a request only when every airspace resource on
its path stays within its capacity, counted as entries in a rolling time
window. A blocked request waits on the ground until it fits, and is declined
when its delay would exceed `max_departure_delay`. Unlike 4D volume, DCB makes
no flight-level reservations. See
[Element-Centric DCB]({{ '/simulation/model-library/' | relative_url }}#element-centric-dcb).

### FCFS

First-come, first-served. At a controlled node it is the default sequencing
rule (`intersection_model="fcfs"`): vehicles queue at the stop line in order
of arrival and enter the protected zone one at a time, and the next one is
admitted after the previous one has flown `protected_exit_distance` past the
node. `4d_volume` books requests in FCFS order (priority first, then requested
departure time), each taking the earliest conflict-free slot that earlier
bookings leave; `4d_volume_opt` and `element_centric_dcb_opt` search for a
better booking order and keep the FCFS order when `fourd_optimize_iterations`
is `0`.

### Ground hold

The time a request waits on the ground past its requested departure, imposed
by a strategic model. `max_departure_delay` caps it for the 4D and DCB models
and `max_ground_delay` for capacity-limited departure.

### Headway

The spacing between a vehicle and the one ahead of it on the same corridor.
LOFT-Sim's headway settings, `min_headway` in the operation strategy and
`separation.safe_headway` in the simulation configuration, are distances in
metres; only the IDM's desired time headway, `idm_time_headway`, is in seconds.

### IDM

The Intelligent Driver Model: a car-following model in which a vehicle
accelerates towards its desired speed and brakes to keep a desired time
headway and a minimum gap to the vehicle ahead. LOFT-Sim's IDM-style
following is an alternative to the Newell model, selected with
`corridor_model="idm"` or `vertiport_model="idm"` and tuned with the `idm_*`
parameters. See
[Module Defaults]({{ '/configuration/operation-strategy/' | relative_url }}#module-defaults).

### Metering

Releasing requests for departure at a controlled rate instead of as soon as
they are due, as [capacity-limited departure](#capacity-limited-departure)
and [DCB](#dcb) do.

### Newell model

Newell's car-following model: a vehicle's speed reference follows the
trajectory of the vehicle ahead, delayed by a time shift
(`guidance.newell_time_shift`, 1 s by default). It is the default following
model on corridors and in terminal zones. See
[Traffic Model]({{ '/simulation/traffic-model/' | relative_url }}#airspace-unit-tactical-rules).

### Operation strategy

The optional `operation_strategy.xml` input that selects how airspace
resources are managed: one strategic model, the tactical rules and one
contingency model. Without it a run has no strategic model, Newell following,
FCFS sequencing at controlled nodes and no contingency model. See
[Operation Strategy Configuration]({{ '/configuration/operation-strategy/' | relative_url }}).

### Override

An ACI command that replaces the internal decision or setting for one
request, vehicle or airspace resource during a run, such as confirming a request or
closing a corridor. It does not change the configuration files, and clearing it
returns the request or resource to the internal result.

### Preflight schedule

A plan of routes and departure times built before the simulation clock
advances, as `4d_volume` does. The `preflight_schedule` output writes it.

### Rolling horizon

Planning that is repeated during the run over a moving window of upcoming
requests, instead of once before it. `4d_volume_opt` plans this way by default
(`fourd_rolling`), replanning every `fourd_replan_interval`.

### Stop line

The virtual line before a controlled node where vehicles wait for their turn,
`separation.stop_line_offset` (40 m by default) before the node.

### Strategic layer

The part of the operation strategy that decides how requests are admitted,
delayed, routed or scheduled before departure: `4d_volume`, `4d_volume_opt`,
`capacity_limited_departure`, `element_centric_dcb`,
`element_centric_dcb_opt`, or no model. It never generates demand. See the
[Default Model Library]({{ '/simulation/model-library/' | relative_url }}).

### Tactical layer

The local rules each airspace resource applies while vehicles fly through it:
following on corridors and in terminal zones (`newell`, `idm` or
`constant_speed`), sequencing at controlled nodes (`fcfs` or `uncontrolled`),
and pad admission at vertiports.

## Runs and Outputs

### Batch replication

Running one scenario several times with independent random seeds, in parallel
worker processes (`loft-sim batch`). Each run writes a `metrics.json`, and the
batch writes an aggregate `summary.json`. See
[Batch Replication]({{ '/simulation/batch-replication/' | relative_url }}).

### Browser viewer

The default GUI of `loft-sim run`: a web page, served at
`http://127.0.0.1:8888/` by default, that plays the run with live statistics.
See [Runtime and Viewer]({{ '/simulation/runtime/' | relative_url }}).

### FCD

Floating car data, SUMO's name for per-vehicle state samples. The
`fcd_output` writes each vehicle's position, speed, attitude, energy and state
at a fixed interval, 1 s by default. See
[Output Files]({{ '/simulation/output-files/' | relative_url }}).

### Headless run

A run without a viewer (`loft-sim run --nogui`). It runs in fast time and
prints progress lines.

### Random seed

The number that fixes every random draw of a run, `runtime.random_seed`
(`2002` by default), so a run can be repeated exactly. Batch replication gives
each run its own seed.

### Saturation report

An informational summary printed at the end of a run that says how many
quantities the models clamped, such as airspeed commands held to a vehicle
type's speed range. `loft-sim run --saturation-details` lists them. It is not
an error.

### Simulation step

The interval by which the simulation clock advances, `time.step` (0.2 s by
default). Each `aci.simulationStep()` call advances one step.

### Tripinfo

The `tripinfo_output`: one summary row per completed flight.
