"""Regressions for the silent-failure fixes.

Each test pins one defect where the simulator used to change a value, or
decline to load an input, without saying so:

* the falsey-zero strategy fallback (``0 or 240``);
* the sample accumulator that returned a fabricated percentile from its
  overflow bin, and a ``count_below`` that silently dropped that bin;
* an optional config file that sits next to a scenario config and is never
  referenced by it;
* the clamp/saturation reporting channel that makes the rest visible.
"""

import math
import os
import warnings

import pytest

from loft.config.loader import unreferenced_optional_config_files
from loft.output.writers import _BinnedSamples, _percentile_attribute
from loft.runtime.simulation import _configured
from loft.safety.saturation import (
    KIND_CEILING,
    KIND_FLOOR,
    SaturationRegistry,
    report_saturation,
    reset_saturation,
    saturation_registry,
)

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


# --- 1a: an explicit zero is not the default ---------------------------------

def test_explicit_zero_reaches_the_scheduler():
    """``fourd_optimize_iterations = 0`` must mean zero, not the default 240."""
    assert _configured({"fourd_optimize_iterations": 0}, "fourd_optimize_iterations", 240) == 0
    assert _configured({"fourd_optimize_iterations": 0.0}, "fourd_optimize_iterations", 240) == 0.0
    assert _configured({"fourd_optimize_iterations": "0"}, "fourd_optimize_iterations", 240) == "0"


def test_absent_or_blank_key_falls_back_to_the_default():
    assert _configured({}, "fourd_optimize_iterations", 240) == 240
    assert _configured({"fourd_optimize_iterations": None}, "fourd_optimize_iterations", 240) == 240
    assert _configured({"fourd_optimize_iterations": ""}, "fourd_optimize_iterations", 240) == 240
    assert _configured({"fourd_optimize_iterations": "  "}, "fourd_optimize_iterations", 240) == 240


def test_zero_iteration_budget_is_authorable():
    """The input boundary must accept the value the runtime now honours."""
    from loft.config.operation_strategy import _STRATEGIC_NUMERIC_RULES

    minimum, inclusive, _maximum, integer_only = _STRATEGIC_NUMERIC_RULES[
        "fourd_optimize_iterations"
    ]
    assert (minimum, inclusive, integer_only) == (0.0, True, True)


def test_experiment_driver_pins_the_published_dcb_heur_budget():
    """The paper reproduction path states its 240-iteration budget explicitly.

    It used to be written as ``0`` and reach the scheduler as 240 only through
    the falsey-zero fallback. With that fallback fixed, the budget has to be
    stated for real or the published numbers would move.
    """
    import re

    source = open(
        os.path.join(REPO_ROOT, "experiments", "run_ops_mode_comparison.py"),
        encoding="utf-8",
    ).read()
    match = re.search(
        r'iterations = 150 if strategy == "dcb_opt" else (\d+)', source
    )
    assert match, "the dcb_opt/dcb_heur budget line moved"
    assert match.group(1) == "240"


# --- 1b: saturation is reported, never fabricated ----------------------------

def test_percentile_inside_the_binned_range_is_unchanged():
    samples = _BinnedSamples(1.0, 1000.0)
    for value in range(100, 600):
        samples.add(float(value))
    assert samples.percentile(0.05) == pytest.approx(125.0, abs=1.0)
    assert math.isfinite(samples.percentile(0.5))


def test_percentile_in_the_overflow_bin_reports_saturation():
    """The old behaviour returned exactly 1001.0 -- a plausible measurement."""
    samples = _BinnedSamples(1.0, 1000.0)
    for value in range(1500, 2000):
        samples.add(float(value))
    assert samples.ceiling == 1000.0
    assert samples.percentile(0.05) == math.inf
    assert samples.percentile(0.95) == math.inf
    # The exact extremes survive, so the bound is describable.
    assert samples.min == 1500.0
    assert samples.max == 1999.0
    assert _percentile_attribute(samples, 0.05, 2) == "saturated_above_1000"


def test_saturated_percentile_token_is_not_parseable_as_a_number():
    samples = _BinnedSamples(0.25, 120.0)
    for _ in range(50):
        samples.add(500.0)
    token = _percentile_attribute(samples, 0.05, 3)
    with pytest.raises(ValueError):
        float(token)


def test_empty_accumulator_is_distinguishable_from_saturation():
    samples = _BinnedSamples(1.0, 1000.0)
    assert samples.percentile(0.05) is None
    assert _percentile_attribute(samples, 0.05, 2) == ""


def test_count_below_includes_the_overflow_bin():
    """It used to return 0 where the true answer was the full sample count."""
    samples = _BinnedSamples(1.0, 1000.0)
    for value in range(1500, 2000):
        samples.add(float(value))
    assert samples.count_below(5000.0) == 500
    assert samples.count_below(10.0) == 0


def test_count_below_refuses_an_unanswerable_threshold():
    samples = _BinnedSamples(1.0, 1000.0)
    for value in range(1500, 2000):
        samples.add(float(value))
    with pytest.raises(ValueError, match="overflow bin"):
        samples.count_below(1700.0)


def test_shipped_gap_thresholds_stay_far_below_the_ceiling():
    """The paper's reported gap/DRR statistics must be unaffected by the fix.

    The safety writer only ever asks ``count_below`` about 10/30/50/90 m
    against a 1000 m ceiling, and the paper's P05 gaps (54-559 m) and peak
    DRR (<= 1.6 against a ceiling of 20) all resolve inside the binned range.
    """
    samples = _BinnedSamples(1.0, 1000.0)
    for value in (54.0, 106.0, 320.0, 559.0):
        samples.add(value)
    for threshold in (10.0, 30.0, 50.0, 90.0):
        assert samples.count_below(threshold) >= 0
    assert math.isfinite(samples.percentile(0.05))

    drr = _BinnedSamples(0.05, 20.0)
    for value in (1.40, 1.56, 1.60):
        drr.add(value)
    assert math.isfinite(drr.percentile(0.95))


# --- 1c: an optional config that is present but never referenced -------------

def test_an_undeclared_additional_file_is_reported_as_unreferenced(tmp_path):
    """The regression this guards: a file on disk that nothing loads.

    The original test pointed at case_study, which USED to omit the option
    while shipping a populated additional.xml. That scenario now declares
    <additional_file value=""/> -- the explicit "deliberately not loaded"
    form the warning text itself tells authors to write -- so the forgotten
    shape has to be constructed here instead of borrowed from a shipped
    scenario.
    """
    config = tmp_path / "simulation_config.xml"
    config.write_text(
        "<simulation_config><input>"
        "<network_file value=\"net.osm\"/>"
        "</input></simulation_config>",
        encoding="utf-8",
    )
    (tmp_path / "additional.xml").write_text("<additional/>", encoding="utf-8")
    findings = unreferenced_optional_config_files(str(config))
    keys = {key for _config, key, _path in findings}
    assert "additional_file" in keys
    for _config, key, unreferenced in findings:
        if key == "additional_file":
            assert os.path.basename(unreferenced) == "additional.xml"


def test_case_study_declares_its_additional_file_deliberately_empty():
    """<additional_file value=""/> means "deliberately not loaded": no finding.

    Every published number for this scenario was produced without loading the
    additional.xml beside it, and the config records that decision explicitly.
    Reporting it as forgotten would tell authors the declaration does nothing.
    """
    config = os.path.join(
        REPO_ROOT, "example", "scenarios", "case_study", "config",
        "simulation_config.xml",
    )
    assert unreferenced_optional_config_files(config) == []


def test_default_scenario_references_its_additional_file():
    config = os.path.join(
        REPO_ROOT, "example", "scenarios", "default", "config",
        "simulation_config.xml",
    )
    assert unreferenced_optional_config_files(config) == []


@pytest.mark.parametrize("scenario", ["default", "case_study"])
def test_a_declared_single_valued_input_is_a_choice_not_a_forgotten_file(scenario):
    """sim_config_preflight.xml names operation_strategy_4d_volume.xml.

    The operation_strategy.xml beside it is another variant of the same
    scenario. The check used to apply the multi-file "is this file among the
    listed ones" test to single-valued options, so every load warned that the
    config "declares no input.operation_strategy_file option" -- false, and its
    advice would have switched off the strategy the Hello World tutorial runs.
    """
    from loft.config.loader import load_simulation_config

    config = os.path.join(
        REPO_ROOT, "example", "scenarios", scenario, "config",
        "sim_config_preflight.xml",
    )
    assert unreferenced_optional_config_files(config) == []
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        load_simulation_config(config)
    messages = [str(w.message) for w in caught if w.category is UserWarning]
    assert not any("NOT loaded" in m for m in messages), messages


def test_a_multi_valued_input_that_omits_the_file_is_still_reported(tmp_path):
    from loft.config.loader import load_simulation_config

    config = tmp_path / "simulation_config.xml"
    config.write_text(
        "<simulation_config><input>"
        "<network_file value=\"net.osm\"/>"
        "<additional_file value=\"smoothing.xml\"/>"
        "<operation_strategy_file value=\"other_strategy.xml\"/>"
        "</input></simulation_config>",
        encoding="utf-8",
    )
    (tmp_path / "additional.xml").write_text("<additional/>", encoding="utf-8")
    (tmp_path / "operation_strategy.xml").write_text("<operation_strategy/>", encoding="utf-8")
    findings = unreferenced_optional_config_files(str(config))
    assert [key for _config, key, _path in findings] == ["additional_file"]
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        try:
            load_simulation_config(str(config))
        except Exception:
            pass  # only the advisory warning matters here
    messages = [str(w.message) for w in caught if "NOT loaded" in str(w.message)]
    assert len(messages) == 1, messages
    assert "lists input.additional_file without it" in messages[0]
    assert "declares no" not in messages[0]


def test_loading_an_unreferenced_scenario_warns_and_names_both_paths(tmp_path):
    from loft.config.loader import load_simulation_config

    config = tmp_path / "simulation_config.xml"
    config.write_text(
        "<simulation_config><input>"
        "<network_file value=\"net.osm\"/>"
        "</input></simulation_config>",
        encoding="utf-8",
    )
    (tmp_path / "additional.xml").write_text("<additional/>", encoding="utf-8")
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        load_simulation_config(str(config))
    messages = [str(w.message) for w in caught if w.category is UserWarning]
    assert any("additional.xml" in m and "simulation_config.xml" in m
               for m in messages), messages


def test_loading_case_study_does_not_warn_about_its_declared_empty_input():
    from loft.config.loader import load_simulation_config

    config = os.path.join(
        REPO_ROOT, "example", "scenarios", "case_study", "config",
        "simulation_config.xml",
    )
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        load_simulation_config(config)
    messages = [str(w.message) for w in caught if w.category is UserWarning]
    assert not any("additional.xml" in m for m in messages), messages


# --- 1e: the clamp/saturation reporting channel ------------------------------

def test_registry_aggregates_by_channel_and_kind():
    registry = SaturationRegistry()
    for value in (0.15, 0.05, 0.19):
        registry.report("awareness.comm_quality", kind=KIND_FLOOR,
                        requested=value, effective=0.2, limit=0.2,
                        detail="hidden floor", time_s=1.0)
    records = registry.records()
    assert len(records) == 1
    assert records[0]["count"] == 3
    assert records[0]["kind"] == KIND_FLOOR
    # The most extreme request is the one furthest outside the limit.
    assert records[0]["extreme_requested"] == pytest.approx(0.05)
    assert records[0]["limit"] == pytest.approx(0.2)


def test_registry_separates_floor_from_ceiling():
    registry = SaturationRegistry()
    registry.report("performance.commanded_airspeed", kind=KIND_FLOOR,
                    requested=0.0, effective=12.0, limit=12.0)
    registry.report("performance.commanded_airspeed", kind=KIND_CEILING,
                    requested=99.0, effective=34.0, limit=34.0)
    assert len(registry.records()) == 2
    assert registry.total_events == 2


def test_reporting_is_observational_only():
    """``report_saturation`` returns nothing and mutates no caller value."""
    reset_saturation()
    value = 3.0
    assert report_saturation("test.channel", kind=KIND_FLOOR, requested=value,
                             effective=value, limit=value) is None
    assert value == 3.0
    assert saturation_registry().total_events == 1
    reset_saturation()
    assert saturation_registry().records() == []


def test_performance_envelope_clamp_is_reported():
    """A commanded hold that min_airspeed silently overrides must be recorded."""
    from loft.models import MotionTarget, VehicleState
    from loft.performance.model import VehiclePerformanceModel

    reset_saturation()
    model = VehiclePerformanceModel(vehicle_type="fixed_wing")
    assert model.min_airspeed > 0.0, "fixed_wing must have a stall speed"
    target = MotionTarget()
    target.target_airspeed = 0.0
    target.target_vertical_speed = 0.0
    target.target_heading_rate = 0.0
    target.target_segment = "cruise"
    model.filter_reference(target, VehicleState(), None)

    channels = {r["channel"] for r in saturation_registry().records()}
    assert "performance.commanded_airspeed" in channels
    record = next(r for r in saturation_registry().records()
                  if r["channel"] == "performance.commanded_airspeed")
    assert record["kind"] == KIND_FLOOR
    assert record["extreme_requested"] == pytest.approx(0.0)
    assert record["extreme_effective"] == pytest.approx(model.min_airspeed)
    reset_saturation()


def test_saturation_is_exposed_in_the_public_read_model():
    import inspect

    from loft.runtime import snapshots

    source = inspect.getsource(snapshots.build_simulation_snapshot)
    assert '"saturation"' in source


def test_contingency_layer_owns_the_channel_and_stays_a_no_op():
    from loft.models import MotionTarget, TacticDecision, VehicleState
    from loft.safety import ContingencyLayer

    reset_saturation()
    layer = ContingencyLayer()
    target = MotionTarget()
    returned = layer.evaluate(
        target,
        TacticDecision(along_speed_ref=5.0),
        VehicleState(),
        {"requested_ground_speed_mps": 20.0, "allowed_ground_speed_mps": 5.0},
        0.0,
    )
    # Observation must not alter the command.
    assert returned is target
    records = layer.saturation_records()
    assert any(r["channel"] == "vehicle.commanded_ground_speed" for r in records)
    assert layer.saturation_summary_lines()
    reset_saturation()
