# Paper Case Study (frozen reproduction artifact)

**Do not modify this scenario.** Its configuration and its network geometry are
frozen so that the numbers published in the LOFT-Sim paper stay reproducible
bit-for-bit. It is the scenario behind `tests/golden/default_600s.json` and
behind `experiments/run_ops_mode_comparison.py`.

This directory started life as a byte-for-byte copy of
`example/scenarios/default/`. The two have different jobs and are now allowed
to diverge:

| | `paper_case_study/` | `default/` |
|---|---|---|
| Job | reproduce published results | showcase the recommended defaults |
| Config and geometry | frozen | free to improve |
| When the simulator's defaults improve | pinned to the old behaviour | adopts the new behaviour |

## Rules

1. **Never** change `config/` or `network/` here to improve quality, tune a
   parameter, or adopt a new default. Those changes belong in
   `example/scenarios/default/`.
2. When a fix changes the simulator's math unconditionally, the fix ships with
   an explicit *legacy pin* attribute and that pin is set **here only**. Each
   such attribute exists solely to reproduce published results and is
   documented as legacy in the file that sets it. New scenarios must not use
   them.
3. **Never** re-baseline `tests/golden/default_600s.json` to make this scenario
   pass. A fingerprint mismatch means the frozen behaviour moved, which is the
   thing this artifact exists to detect.
4. The golden fingerprint's `config` field is provenance metadata, not a lookup
   key. It used to record `example/scenarios/default/config/simulation_config.xml`
   -- the path this scenario lived at when the baseline was captured -- and was
   deliberately left stale so that splitting the paper artifact out of
   `default/` would not rewrite a published golden file. Byte-identity has
   since served its purpose (it proved the smoothing and `corridor_type` work
   was behaviour-preserving), so the string was corrected to
   `example/scenarios/paper_case_study/config/simulation_config.xml`. **Only
   that one metadata field changed; every behavioural value in
   `tests/golden/default_600s.json` is untouched.**

## `config/additional.xml` is present but NOT loaded

`config/simulation_config.xml` carries no `additional_file` attribute, so
`config/additional.xml` has never been read by the golden run or by
`experiments/run_ops_mode_comparison.py`. Its `network_smoothing
enabled="true"` block therefore never applied: the published runs flew the
corridors exactly as authored, unsmoothed. The same is true of
`config/sim_config_default.xml` and `config/sim_config_baseline.xml`; only
`config/sim_config_preflight.xml` loads it.

The file is kept unchanged as a faithful copy of what shipped with the paper.
Do **not** wire it up -- doing so would enable smoothing and move both the
published numbers and the frozen fingerprint. The loader now warns whenever a
recognised optional config file sits unreferenced next to a simulation config,
so this scenario emits that warning on every load. That warning is expected
here and is the documentation of a real defect, not something to silence.

## Layout

```text
example/scenarios/paper_case_study/
  config/
    simulation_config.xml       <- the golden-run entry point
    demand_config.xml
    additional.xml              <- carries the legacy smoothing pins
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
the viewers' building layer and nothing the simulation computes, so it cannot
affect this scenario's frozen results.
