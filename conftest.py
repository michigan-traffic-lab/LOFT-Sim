"""Ensure the repository root is importable so tests can import the
`scripts` and `experiments` helper packages regardless of how pytest is
invoked."""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


import pytest


@pytest.fixture(autouse=True)
def _restore_active_settings():
    """Keep one test's activated configuration out of the next test.

    ``settings.active`` is a process-global proxy and
    ``activate_simulation_config`` replaces its root in place, so a test that
    runs a scenario used to leave that scenario's configuration installed for
    everything after it. That became load-bearing when the frozen
    reproduction scenario started carrying ``<legacy>`` pins: whether an
    unrelated test saw a corrected or a pinned simulator depended on
    alphabetical file order.
    """
    from loft.config import settings

    saved_root = settings.active._root
    saved_config = os.environ.get("LOFT_SIM_CONFIG")
    try:
        yield
    finally:
        settings.active._replace(saved_root)
        if saved_config is None:
            os.environ.pop("LOFT_SIM_CONFIG", None)
        else:
            os.environ["LOFT_SIM_CONFIG"] = saved_config
