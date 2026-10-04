# `sample_demo_1` — test fixture, not a recommended configuration

This is a verbatim export from an old version of the editor that is now LOFT-Edit,
kept because it is the only *real* editor output in the tree. It is a test
fixture. Nothing here is maintained as an example, and its parameter values
carry no recommendation.

It used to sit in `example/scenarios/`, where a reader could easily mistake it
for a third supported scenario. The maintained set is exactly two:

- `example/scenarios/case_study/` — the paper's case-study scenario, run by
  the corrected simulator.
- `example/scenarios/default/` — evolving; the recommended-defaults showcase.

## What depends on it

- `tests/test_migrate_legacy_network.py` — the legacy-migration contract. It
  asserts this export's networks carry explicit 3D node altitudes and no
  retired tags, that its `simulation_config.xml` references the migrated
  `operation_strategy.xml`, and that the migrated strategy still binds the
  spacing values it was authored with.
- `tests/test_projection_frame.py` — this export carries a 59 x 75 km
  `<bounds>` display box around a 2.6 x 2.1 km network, so it is the network
  that would catch a regression re-anchoring the simulation frame to the
  drawn map extent.

Because both tests are about *what this specific file already contains*,
regenerating it from a current editor would defeat its purpose. Leave it
alone unless a migration rule genuinely changes, and then update the
assertions in the same commit.

LOFT-Edit's maintained sample project lives in the LOFT-Edit repository under
`examples/sample_demo/`; its simulator-side import is
`example/scenarios/sample_demo/`.
