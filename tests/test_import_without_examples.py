"""The package imports where the repository's example scenarios are absent.

A copy installed from a wheel carries ``loft/`` only. The default settings are
built at import time from the default scenario's inputs, so a missing default
demand file must not stop the import: the built-in vehicle types are then the
registry, and a run names its scenario with ``-c/--config``.
"""

from __future__ import annotations

from copy import deepcopy

import pytest

from loft.config import settings
from loft.models import VEHICLE_PROFILES
from loft.models.vehicle import restore_vehicle_profiles


@pytest.fixture
def no_example_folder(monkeypatch, tmp_path):
    """Resolve every input path into an empty folder, as in an installed copy."""
    previous = deepcopy(dict(VEHICLE_PROFILES))
    monkeypatch.setattr(
        settings, "resolve_path", lambda path, base_dir=None: str(tmp_path / str(path))
    )
    yield tmp_path
    restore_vehicle_profiles(previous)


def test_default_settings_load_without_the_default_scenario(no_example_folder):
    tree = settings._load_runtime_tree(None)
    assert tree["vehicle"]["vehicle_type"] in VEHICLE_PROFILES


def test_a_named_scenario_still_requires_its_demand_file(no_example_folder):
    config = no_example_folder / "simulation_config.xml"
    config.write_text(
        '<simulation_config><input><demand_file value="missing_demand.xml"/></input></simulation_config>',
        encoding="utf-8",
    )
    with pytest.raises(FileNotFoundError):
        settings._load_runtime_tree(str(config))
