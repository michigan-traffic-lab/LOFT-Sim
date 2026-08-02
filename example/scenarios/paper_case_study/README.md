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
4. The golden fingerprint's `config` field records the path this scenario lived
   at when the baseline was captured (`example/scenarios/default/...`). It is
   frozen provenance metadata, not a lookup key.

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
    ann_arbor_north_campus.osm
```

Config paths are package-relative, so the folder can be copied as a unit.
Generated outputs belong under this folder's `outputs/` directory and are not
committed.
