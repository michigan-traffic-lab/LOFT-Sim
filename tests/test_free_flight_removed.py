import importlib

import pytest

import loft.tactics as tactics
from loft.core.infrastructure import AirspaceUnit


def test_legacy_free_flight_tactic_is_not_exposed():
    assert not hasattr(tactics, "FreeFlightTactic")
    assert not hasattr(AirspaceUnit, "FREE_FLIGHT")

    with pytest.raises(ModuleNotFoundError):
        importlib.import_module("loft.tactics.free_flight")
