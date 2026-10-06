"""Process-global state must not leak between tests.

``loft.models.vehicle.VEHICLE_PROFILES`` is a documented mutable process-global
registry: loading a scenario whose demand carries a ``<vType>`` row rewrites
the named entry, in place, for the rest of the process, and nothing ever
restores it. Inside one simulation process that is the intended contract.
Across a test session it is a time bomb: the moment any test loads a scenario
that overrides a built-in type, every LATER test that flies that type runs a
different vehicle.

That is not hypothetical. Adding a golden fingerprint for ``sample_demo`` --
whose demand overrides the built-in ``hybrid`` with a ``<vType>`` row
(``mass=28 payload=6`` at the time) -- made
``test_update_intervals``'s case-study fingerprint fail in the full suite
while passing in isolation, because alphabetical ordering runs
``test_golden_run.py`` first and the case study inherited the overridden
hybrid.

The restore is unconditional and per-test because the failure mode is
ordering-dependent: guarding only known-mutating tests would re-create the
defect the first time a new test loads a scenario nobody thought about.
"""

from __future__ import annotations

import os
import xml.etree.ElementTree as ET
from copy import deepcopy
from pathlib import Path

import pytest

_DEFAULT_CONFIG_DIR = Path(__file__).resolve().parents[1] / "example" / "scenarios" / "default" / "config"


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


@pytest.fixture(scope="session")
def hermetic_default_config(tmp_path_factory) -> Path:
    """The default scenario's config without its basemap and output files.

    Shared by the ACI session tests. The 14 MB basemap only feeds the viewer
    and the outputs would be written into the repository; neither changes
    anything those tests read. Input paths are made absolute so the copy
    works from a temporary folder.
    """
    tree = ET.parse(_DEFAULT_CONFIG_DIR / "simulation_config.xml")
    root = tree.getroot()
    for element in root.find("input"):
        value = element.get("value", "")
        if element.tag == "background_osm_file":
            element.set("value", "")
        elif value and not os.path.isabs(value):
            element.set("value", str((_DEFAULT_CONFIG_DIR / value).resolve()))
    output = root.find("output")
    if output is not None:
        root.remove(output)
    path = tmp_path_factory.mktemp("hermetic_default") / "simulation_config.xml"
    tree.write(path, encoding="utf-8", xml_declaration=True)
    return path
