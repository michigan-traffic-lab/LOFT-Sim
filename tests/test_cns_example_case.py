"""End-to-end smoke test for the CNS-degraded example case.

Runs example/cases/config_cns_degraded.xml headless for its configured 120 s
horizon and checks that the CNS channels declared in the XML actually reach
the runtime: degraded navigation settings are active, the surveillance
service is enabled with the configured corridor coverage, and vehicles are
created and simulated to completion. Also validates the XML through the same
entry point as ``loft-sim validate -c ...``.
"""

import os

from loft.config import settings
from loft.config.loader import validate_simulation_config

CASE_PATH = os.path.abspath(
    os.path.join(
        os.path.dirname(__file__),
        "..",
        "example",
        "cases",
        "config_cns_degraded.xml",
    )
)


def test_cns_degraded_case_passes_validation():
    result = validate_simulation_config(CASE_PATH)
    assert result["ok"], f"validation errors: {result['errors']}"


def test_cns_degraded_case_runs_headless_with_active_cns_channels():
    from loft.runtime.runner import start_simulation_session

    previous_config = os.environ.get("LOFT_SIM_CONFIG")
    session = start_simulation_session(config_file=CASE_PATH, gui=False)
    try:
        sim = session.sim

        # The uncertainty section of the case reached the active settings.
        assert settings.active.uncertainty.enabled
        assert settings.active.uncertainty.navigation.position_error_std_m == 6.0
        assert settings.active.uncertainty.communication.latency_mean_s == 2.5
        assert settings.active.uncertainty.communication.packet_loss_prob == 0.2

        # Surveillance service is constructed, enabled, and covers the
        # configured corridors.
        service = sim.surveillance_service
        assert service.enabled
        assert service.coverage_corridor_ids == {
            "corridor_001",
            "arterial_corridor_001",
        }

        while session.time < session.total_duration:
            session.step()

        assert session.time >= 120.0 - 1e-6

        # Traffic was generated and simulated.
        assert sim.requested_count > 0
        assert sim.planned_count > 0
        active_drones = list(sim.drones)
        assert len(active_drones) + sim.completed_count > 0

        # Active vehicles consume surveillance through the shared service.
        for drone in active_drones:
            assert drone.traffic_awareness_provider is service
    finally:
        session.close()
        settings.activate_simulation_config(previous_config)
