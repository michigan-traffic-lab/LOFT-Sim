# Case Study

This is the case study from the LOFT-Sim paper: **the same scenario
definition**, run by **the corrected simulator**.

The scenario definition here is the paper's, unchanged — the airspace network
and its geometry, the demand, and the operation strategy. What is no longer the
paper's is the code underneath it.

**Its numbers therefore differ from the published ones, and are not expected to
match them.** Nine measured defects in the simulator have since been corrected,
and each correction changes the flown trajectories: a corridor tangent that fell
back to due-East at the corridor end, a state estimate left in the previous
corridor's frame, a tactic layer handed the integrator's sub-step instead of the
interval its command was held for, rate gates that silently ran every cadence at
half its configured rate, a simulation frame anchored to the drawn map extent,
estimator blend weights whose response followed the update rate, and three
route-planning errors that planned every corridor at twice the turn-feasible
speed. Those defects stayed reproducible on purpose for as long as the published
numbers had to be reproducible from this branch. They are gone now.

**To reproduce the numbers published in the paper, use the
`archive/paper-reproduction` branch.** It is frozen at the last commit that
carried the nine `<legacy>` reproduction pins, with this scenario still opting
into every one of them. That branch is the reproduction artifact; this scenario
is not.

## What it is for now

A realistic, non-toy scenario at case-study scale: a real corridor network over
North Campus, Ann Arbor, with the demand and the operation strategy the paper
studied. It is the scenario behind `tests/golden/case_study_600s.json` and
behind `experiments/run_ops_mode_comparison.py`.

It differs from `example/scenarios/default/` in what each is FOR, not in how
correct either one is — both run the same corrected simulator:

| | `case_study/` | `default/` |
|---|---|---|
| Job | a study-scale scenario with published context | showcase the recommended defaults |
| Network and demand | the paper's, kept as authored | free to change |
| Configuration | the paper's explicit overrides | the recommended defaults |

Both goldens move when a default or a behaviour changes. That is what they are
for: to make the movement deliberate rather than accidental. Regenerate with

```bash
LOFT_UPDATE_GOLDEN=1 python -m pytest tests/test_golden_run.py
```

and say in the commit message which change moved which number.

## Keep the network as authored

The network under `network/` is the paper's, and its value is that it is a real
authored airspace rather than a fixture. Improving its geometry is fine when
there is a reason to, but it is not a free action: it moves this scenario's
golden fingerprint and every number in `experiments/`. Two of its ways still
carry four inert `comm_level` / `nav_level` tags that nothing reads; they are
recorded as an exception in `tools/check_conventions.py` rather than silently
edited out.

One deliberate exception to "as authored": when a way tag was retired from the
network vocabulary (`direction`, `priority_corridor`, `corridor_type`), the
retired tags were stripped from this network along with every other shipped
network. The
geometry, ids, and every live tag are untouched, and the golden fingerprint
did not move. Note the corridor ids `priority_corridor_001` / `_002` are the
paper's NAMES for those ways and are referenced by the operation strategy;
they are ids, not the retired flag, and they stay.

## `config/additional.xml` is present but NOT loaded

`config/simulation_config.xml` declares `<additional_file value=""/>`, an
explicit empty choice, so `config/additional.xml` has never been read by the
golden run or by `experiments/run_ops_mode_comparison.py`. Its
`network_smoothing enabled="true"` block therefore never applied: the published
runs flew the corridors exactly as authored, unsmoothed. The same is true of
`config/sim_config_default.xml` and `config/sim_config_baseline.xml`; only
`config/sim_config_preflight.xml` loads it.

This is a real defect in the published setup, and the file is kept as it was so
that the defect stays visible. Wiring it up would enable smoothing and move both
this scenario's numbers and its fingerprint again, so it is a deliberate decision
to make, not a cleanup. The loader warns when a recognised optional config file
sits next to a simulation config that does not declare the option at all. The
empty declaration in `simulation_config.xml` records the choice, so the golden
entry point loads without that warning. `sim_config_default.xml` and
`sim_config_baseline.xml` omit the option, so loading either of them still
prints the "exists but is NOT loaded" warning; it is expected here.

`config/additional.xml` used to carry one more smoothing-era reproduction pin
(`legacy_samples_per_segment="30"`). It was removed: the file is not loaded by
this scenario's entry point, so the pin reproduced nothing, and bit-exact
reproduction lives on the `archive/paper-reproduction` branch. The file itself
stays unreferenced, exactly as the paper shipped it.

## Layout

```text
example/scenarios/case_study/
  config/
    simulation_config.xml       <- the golden-run entry point
    demand_config.xml
    additional.xml              <- not referenced; see above
    sim_config_*.xml
    operation_strategy.xml
    operation_strategy_4d_volume.xml

  network/
    airspace_network.osm
    airspace_network_enriched.osm
```

Config paths are package-relative, so the folder can be copied as a unit.
Generated outputs belong under this folder's `outputs/` directory and are not
committed.

The viewers' background map is the shared
[`example/basemap/ann_arbor_north_campus.osm`](../../basemap/README.md),
referenced through `background_osm_file`. It is display data only: it reaches
the viewers' building layer and nothing the simulation computes.
