# Case-study scenario (test fixture)

The airspace network, demand and operation strategy of the case study in the
LOFT-Sim paper, kept as a regression fixture. It is a study-scale scenario on a
real corridor network over North Campus, Ann Arbor, so it exercises more of the
simulator per simulated second than the small examples do.

It is not a maintained example. For a scenario to copy, use
`example/scenarios/sample_demo/` or `example/scenarios/default/`.

## Results differ from the paper

The simulator was corrected after the paper's experiments were run, so this
scenario does not reproduce the published numbers. To reproduce them, check out
the `archive/paper-reproduction` branch, which also contains the experiment
scripts.

## What depends on it

- `tests/test_golden_run.py` compares a 600 s run with
  `tests/golden/case_study_600s.json`.
- Several geometry and configuration tests load its network and configuration
  files.

When a default or a behavior changes on purpose, regenerate the fingerprint and
say in the commit message which change moved it:

```bash
LOFT_UPDATE_GOLDEN=1 python -m pytest tests/test_golden_run.py
```

## Notes on the files

- The network under `network/` is kept as it was drawn for the study. Two of its
  ways carry four inert `comm_level` / `nav_level` tags that nothing reads;
  `tools/check_conventions.py` records them as an exception.
- `config/simulation_config.xml` declares `<additional_file value=""/>`, so
  `config/additional.xml` is present but not loaded, and the corridors are flown
  unsmoothed. Only `config/sim_config_preflight.xml` loads it.
