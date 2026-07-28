import importlib.util


def test_vehicle_layer_exports_only_canonical_class_names():
    import loft.core.agent as agent_module
    import loft.dynamics as dynamics
    import loft.guidance as guidance

    assert guidance.__all__ == ["CorridorGuidanceModel"]
    assert dynamics.__all__ == ["CorridorSixDofDynamics"]

    for name in ("CorridorController", "CorridorGuidance"):
        assert not hasattr(guidance, name)
    assert not hasattr(dynamics, "CorridorPointMassDynamics")
    for name in ("VehicleIntentGuidance", "VehicleController", "VehicleDynamics"):
        assert not hasattr(agent_module, name)


def test_drone_and_performance_model_do_not_expose_legacy_aliases():
    from loft.core.agent import Drone
    from loft.core.infrastructure import Corridor, Node, NodeType
    from loft.dynamics import CorridorSixDofDynamics
    from loft.guidance import CorridorGuidanceModel
    from loft.performance import VehiclePerformanceModel

    start = Node("start", 0.0, 0.0, NodeType.WAYPOINT)
    end = Node("end", 1.0, 0.0, NodeType.WAYPOINT)
    corridor = Corridor("C0", start, end, waypoints=[(0.0, 0.0, 0.0), (1.0, 0.0, 0.0)])
    drone = Drone("D0", start, end, [corridor])

    assert isinstance(drone.intent_guidance, CorridorGuidanceModel)
    assert isinstance(drone.dynamics, CorridorSixDofDynamics)
    assert not hasattr(drone, "controller")
    assert not hasattr(VehiclePerformanceModel, "feasible_motion")


def test_historical_cosim_module_is_removed_and_backends_stay_private():
    import loft.runtime as runtime
    from loft.runtime.snapshots import build_simulation_snapshot, collect_simulation_metrics

    assert importlib.util.find_spec("loft.runtime.cosim") is None
    assert importlib.util.find_spec("loft.runtime.aci_actions") is None
    assert callable(build_simulation_snapshot)
    assert callable(collect_simulation_metrics)

    # The runtime package does not publish a second co-simulation API.
    assert not hasattr(runtime, "ACIActionExecutor")
    assert not hasattr(runtime, "build_simulation_snapshot")
    assert not hasattr(runtime, "collect_simulation_metrics")
