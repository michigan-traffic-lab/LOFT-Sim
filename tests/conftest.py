"""Process-global state must not leak between tests.

``loft.models.vehicle.VEHICLE_PROFILES`` is a documented mutable process-global
registry: loading a scenario whose demand carries a ``<vType>`` row rewrites
the named entry, in place, for the rest of the process, and nothing ever
restores it. Inside one simulation process that is the intended contract.
Across a test session it is a time bomb: the moment any test loads a scenario
that overrides a built-in type, every LATER test that flies that type runs a
different vehicle.

That is not hypothetical. Adding a golden fingerprint for ``sample_demo`` --
whose demand sets ``hybrid`` to ``mass=28 payload=6`` -- made
``test_update_intervals``'s case-study fingerprint fail in the full suite
while passing in isolation, because alphabetical ordering runs
``test_golden_run.py`` first and the case study inherited the heavier hybrid.

The restore is unconditional and per-test because the failure mode is
ordering-dependent: guarding only known-mutating tests would re-create the
defect the first time a new test loads a scenario nobody thought about.
"""

from __future__ import annotations

from copy import deepcopy

import pytest


@pytest.fixture(autouse=True)
def _isolate_vehicle_profile_registry():
    from loft.models import vehicle

    snapshot = deepcopy(vehicle.VEHICLE_PROFILES)
    try:
        yield
    finally:
        # In-place, so every alias to the dict observes the restore.
        vehicle.VEHICLE_PROFILES.clear()
        vehicle.VEHICLE_PROFILES.update(snapshot)
