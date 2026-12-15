"""The ``profiles`` subcommand: the vehicle_access values an author may use."""

from __future__ import annotations

import json

from loft_edit.contract import VEHICLE_PROFILES
from loft_edit.paths import SCHEMA_JSON
from tests.conftest import run_cli


def test_profiles_prints_the_schema_list_and_it_matches_the_simulators_vehicle_types() -> None:
    result = run_cli("profiles")
    assert result.returncode == 0, result.stderr
    lines = result.stdout.splitlines()
    assert lines[0] == "Vehicle access values:", result.stdout
    listed = [line[len("  - "):] for line in lines[1:] if line.startswith("  - ")]
    assert len(listed) == len(lines) - 1, result.stdout

    schema = json.loads(SCHEMA_JSON.read_text(encoding="utf-8"))
    assert listed == schema["vehicle_profiles"]
    # "all" plus exactly the vehicle types the simulator has profiles for: the
    # list is editor-owned (carried forward by the schema generator), so this
    # is what catches it drifting from the simulator.
    assert "all" in listed
    assert set(listed) - {"all"} == set(VEHICLE_PROFILES), (listed, sorted(VEHICLE_PROFILES))
