---
layout: page
title: Corridor Domain
permalink: /aci/corridor-domain/
---

The corridor domain exposes authored 3D paths and their current operational
state. IDs are semantic `corridor_id` values from the network file.

## Reference Pages

- [Retrieve corridor information](../corridor-retrieval/)
- [Change corridor state](../corridor-state/)

## Baseline and Override

Closures, speed restrictions, capacity, and tactical rules may have an
operation-strategy or internal-model baseline and an ACI override. Retrieval
methods report the effective value and its source where applicable.

`open(corridorID)` is an explicit ACI **open override**. It differs from
`clearClosureOverride(corridorID)`, which removes ACI's opinion and restores the
current internal/XML closure state. The same clear-to-baseline principle
applies to restrictions, capacity, and tactical rules.
