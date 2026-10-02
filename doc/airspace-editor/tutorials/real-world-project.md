---
layout: default
title: Real-World Project
permalink: /airspace-editor/tutorials/real-world-project/
---

# Real-World Project

Real-world projects show how LOFT-Edit can turn a geographically anchored UAM
concept into a simulator-ready scenario. Instead of presenting an abstract
network, these examples place vertiports, corridors, routes, demand flows, CNS
infrastructure, and operation settings over real map context so that the same
scenario can be inspected visually, validated in the editor, exported, and run
in LOFT-Sim.

## Example Projects

The editor currently includes two real-world example projects: the compact Ann
Arbor North Campus sample and the regional M-Air project.

### Ann Arbor North Campus

`workspace/sample_demo` is the default real-world sample project. It uses an
Ann Arbor North Campus background map and demonstrates the full LOFT-Edit
workflow on a compact urban campus network. The scenario is motivated by
campus-scale medical and research logistics, where low-altitude UAV operations
may need to connect hospital, research, and campus facilities through shared
structured airspace instead of isolated point-to-point flights.

In the editor, this project contains four vertiports, directed corridors and
terminal links, one protected intersection, one diverging point, route
relations, contingency landing sites, CNS infrastructure, route-flow demand, and
LOFT-Sim configuration files. It is small enough for new users to understand the
complete data model, but rich enough to exercise the major editor functions:
map-based authoring, path smoothing, route creation, demand editing, validation,
export, and LOFT-Sim execution.

![Ann Arbor North Campus sample project]({{ '/figures/editor/sample-demo-project.webp' | relative_url }})

*Ann Arbor North Campus sample project in LOFT-Edit.*

This project is useful as the first complete example for screenshots,
demonstrations, regression checks, and end-to-end simulation tests. It should be
treated as a workflow and capability demonstration rather than a calibrated
capacity estimate for real Ann Arbor operations.

### M-Air

`workspace/m_air` is a larger real-world project built around the University of
Michigan M-Air concept. M-Air is framed as a real advanced air mobility testbed
for connecting U-M sites in Ann Arbor, Dearborn, and Detroit through
low-altitude airspace. Its proposed applications include medical delivery,
emergency response, air traffic management, infrastructure inspection, remote
operation, and student experiential learning. This makes it a natural
large-scale example for showing how LOFT-Edit can represent an airspace concept
that is connected to a real regional mobility initiative.

In the editor, the M-Air project uses a background map covering the
Ann Arbor--Dearborn--Detroit region. The editable airspace layer models
connections among M-Air-related vertiports, including Ann Arbor/Mcity, Dearborn,
Detroit UMCI, and Willow Run. The project includes bidirectional corridor
segments, route relations, route-flow demand, simulation configuration, and an
operation strategy file.

![M-Air real-world project]({{ '/figures/editor/m-air-project.webp' | relative_url }})

*M-Air real-world project in LOFT-Edit.*

This project is useful for demonstrating regional-scale corridor design,
multi-vertiport route definition, demand assignment across longer routes, and
simulation preparation for infrastructure-supported UAM studies. Like the
default sample, it is an editable research scenario, not an approved operational
deployment.
