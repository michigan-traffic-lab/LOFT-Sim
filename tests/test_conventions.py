"""Run the naming/format conformance checker as part of the normal suite.

The conventions in ``tools/check_conventions.py`` were agreed over many review
rounds and were previously backed only by prose claims in commit messages.
This test makes them machine-enforced: a regression fails here, with
``file:line`` and the rule it broke, rather than surviving to the next audit.
"""

import os
import subprocess
import sys

import pytest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO_ROOT, "tools"))

import check_conventions  # noqa: E402


def test_no_convention_violations():
    violations = check_conventions.run_checks()
    assert not violations, "\n".join(
        ["Convention violations:"] + [str(v) for v in violations]
    )


def test_checker_runs_standalone_and_exits_zero():
    """The standalone entry point is the one CI and humans invoke."""
    result = subprocess.run(
        [sys.executable, os.path.join(REPO_ROOT, "tools", "check_conventions.py")],
        capture_output=True,
        text=True,
        cwd=REPO_ROOT,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "No convention violations." in result.stdout


# --- the checker must actually be able to fail --------------------------------
#
# A conformance checker that cannot detect its own rules being broken is worse
# than none at all: it converts an unenforced convention into a false claim of
# enforcement. Each case below feeds the detector a name/shape that violates
# exactly one rule and asserts it is caught.

@pytest.mark.parametrize(
    "name,expected",
    [
        ("eta_s", "s"),
        ("position_m", "m"),
        ("speed_mps", "mps"),
        ("accel_mps2", "mps2"),
        ("heading_rad", "rad"),
        ("energy_j", "j"),
        ("power_w", "w"),
        ("mass_kg", "kg"),
        ("rate_hz", "hz"),
        ("gain_db", "db"),
        ("transmit_power_dbm", "dbm"),
        ("packet_size_bits", "bits"),
        ("blocklength_symbols", "symbols"),
        ("inertia_kgm2", "kgm2"),
        ("energy_mj", "mj"),
        ("turn_rate_radps", "radps"),
        ("bearing_deg", "deg"),
        # An SI base unit spelled out is still an SI base unit.
        ("hold_seconds", "seconds"),
        ("distance_metres", "metres"),
        # A digit-prefixed unit is still a unit.
        ("events_below_10m", "10m"),
    ],
)
def test_unit_detector_catches_si_suffixes(name, expected):
    assert check_conventions._unit_suffix_violation(name) == expected


@pytest.mark.parametrize(
    "name",
    [
        # Non-SI units, spelled out in full: the required form.
        "arrival_rate_per_hour",
        "energy_megajoules",
        "density_per_km",
        "capacity_veh_per_hour",
        # No unit at all.
        "position",
        "eta",
        "closed_until",
        "priority_rank",
        # The recorded whitelist.
        "queue_pair_seconds",
        "cruise_flight_seconds",
        "terminal_zone_pair_seconds",
        "pad_overcapacity_seconds",
        "separation_violation_events_below_10m",
        "peak_active_vehicles_sampled_1hz",
    ],
)
def test_unit_detector_accepts_conforming_names(name):
    assert check_conventions._unit_suffix_violation(name) is None


def test_aci_argument_suffix_is_detected():
    """RULE-8: a reintroduced unit suffix on an ACI argument must fail.

    The exemption this replaces let ``hold(requestID, until_s=30)`` write a
    decision record whose field was ``until``. Nothing but a check stops that
    from coming back one signature at a time.
    """
    import ast

    source = (
        "class _RequestDomain:\n"
        "    def hold(self, requestID, *, until_s=None, reason='aci'):\n"
        "        return self._set_override(requestID, 'hold', until=until_s)\n"
    )
    node = ast.parse(source).body[0].body[0]
    found = check_conventions._aci_argument_violations("aci_api.py", node)
    assert [(v.rule, "until_s" in v.message) for v in found] == [("RULE-8", True)]

    clean = (
        "class _VehicleDomain:\n"
        "    def slowDown(self, vehicleID, speed, duration):\n"
        "        return None\n"
    )
    clean_node = ast.parse(clean).body[0].body[0]
    assert check_conventions._aci_argument_violations("aci_api.py", clean_node) == []

    # Non-SI units stay spelled out in full, on arguments as on fields.
    spelled = (
        "class _CorridorDomain:\n"
        "    def setCapacity(self, corridorID, capacity_veh_per_hour):\n"
        "        return None\n"
    )
    spelled_node = ast.parse(spelled).body[0].body[0]
    assert check_conventions._aci_argument_violations("aci_api.py", spelled_node) == []


def test_aci_surface_enumeration_covers_both_halves():
    """A detector that enumerates nothing would pass rule 8 vacuously.

    Both halves must be in scope: the public Python API in ``aci_api.py`` and
    the ``AirspaceSimulation`` command/query contract it forwards to, which the
    core-runtime tests drive directly.
    """
    definitions = list(check_conventions._aci_method_definitions())
    by_name = {node.name for _, node in definitions}
    for public_method in ("submit", "hold", "delay", "slowDown", "setTargetHeadway"):
        assert public_method in by_name, public_method
    for contract_method in (
        "request_submit",
        "vehicle_slow_down",
        "corridor_close",
        "environment_get_sample",
    ):
        assert contract_method in by_name, contract_method

    modules = {os.path.basename(path) for path, _ in definitions}
    assert modules == {"aci_api.py", "simulation.py"}

    # The simulator constructor is deliberately out of scope: it is Python
    # plumbing, not the ACI surface.
    assert "__init__" not in {
        node.name
        for path, node in definitions
        if os.path.basename(path) == "simulation.py"
    }


def test_corridor_type_any_code_occurrence_is_detected():
    """RULE-4: corridor_type is retired; any live code occurrence fails."""
    code = (
        "def load(tags):\n"
        "    return str(tags.get('corridor_type') or '').strip()\n"
    )
    found = list(check_conventions._code_occurrences(code, {"corridor_type"}))
    assert found, "a live corridor_type reference must be detected"


def test_corridor_type_prose_and_retired_registry_are_allowed():
    """Comments/docstrings and retired-registry containers may name it."""
    import ast

    prose = (
        '"""The corridor_type label is retired."""\n'
        "# corridor_type used to be a free-form label.\n"
        "x = 1\n"
    )
    assert (
        list(check_conventions._code_occurrences(prose, {"corridor_type"}))
        == []
    )

    registry = (
        "RETIRED_NETWORK_TAGS_BY_KIND = {\n"
        "    'way': ('corridor_type',),\n"
        "}\n"
    )
    tree = ast.parse(registry)
    retired_lines = check_conventions._retired_container_lines(tree)
    hits = [
        lineno
        for lineno, _name in check_conventions._code_occurrences(
            registry, {"corridor_type"}
        )
        if lineno not in retired_lines
    ]
    assert hits == []


def test_deleted_field_detector_ignores_prose_but_catches_code():
    """RULE-3: a comment explaining a removal is fine; a live reference is not."""
    prose = (
        '"""The historical num_points cap is gone."""\n'
        "# num_points used to bound the output.\n"
        "x = 1\n"
    )
    assert list(check_conventions._code_occurrences(prose, {"num_points"})) == []

    code = "def build(num_points=50):\n    return num_points\n"
    found = list(check_conventions._code_occurrences(code, {"num_points"}))
    assert found, "a live reference to a deleted field must be detected"


def test_cns_full_words_are_rejected_as_identifiers():
    for word in ("communication", "navigation", "surveillance"):
        assert check_conventions._CNS_RE.search(f"{word}_site")
        assert check_conventions._CNS_RE.search(f"get_{word}")
    # The abbreviated vocabulary is what the codebase must use.
    for short in ("comm_site", "nav_quality", "surv_track", "pick_nav_row"):
        assert not check_conventions._CNS_RE.search(short)


# ---------------------------------------------------------------------------
# RULE 9 -- a clamp on a configured value reports
# ---------------------------------------------------------------------------


def _rule9(source: str, tmp_path, name="module.py"):
    """Run only the clamp rule over one synthetic module."""
    import ast

    from tools.check_conventions import _ClampVisitor, check_configured_clamps

    path = tmp_path / name
    path.write_text(source, encoding="utf-8")

    import tools.check_conventions as checker

    original = checker._authored_python_files
    checker._authored_python_files = lambda: [str(path)]
    try:
        found = []
        check_configured_clamps(found)
        return found
    finally:
        checker._authored_python_files = original


def test_rule9_flags_an_unreported_clamp_on_a_configured_value(tmp_path):
    found = _rule9(
        "from loft.config import settings\n"
        "def f():\n"
        "    return max(0.2, settings.active.environment.min_nav_quality)\n",
        tmp_path,
    )
    assert len(found) == 1
    assert found[0].rule == "RULE-9"


def test_rule9_accepts_a_reported_clamp(tmp_path):
    found = _rule9(
        "from loft.config import settings\n"
        "from loft.safety.saturation import report_saturation\n"
        "def f():\n"
        "    value = settings.active.environment.min_nav_quality\n"
        "    if value < 0.2:\n"
        "        report_saturation('x', kind='floor')\n"
        "    return max(0.2, value)\n",
        tmp_path,
    )
    assert found == []


def test_rule9_accepts_an_annotated_plausibility_guard(tmp_path):
    found = _rule9(
        "from loft.config import settings\n"
        "def f():\n"
        "    # clamp-ok: inverted into a period; zero is a domain error.\n"
        "    return 1.0 / max(0.1, settings.active.estimation.update_rate)\n",
        tmp_path,
    )
    assert found == []


def test_rule9_sees_configuration_delivered_as_a_dict(tmp_path):
    """The three shapes the ``settings``-only root test could not see.

    Strategic, tactical and contingency parameters never reach their consumers
    through the ``settings`` view: they arrive as a plain ``strategic_cfg``
    dict, in a local pulled out of one, or as a constructor keyword named for
    the key.  All three were invisible, and six clamps were sitting under
    minimums the input validator accepted -- ``dcb_release_step = 0.25`` loaded
    and ran as 1.0.  Same failure as commit 209acf9: the rule was escaped by
    HOW the value is delivered, not by what it is.
    """
    direct = _rule9(
        "def f(cfg):\n"
        "    return max(1.0, float(cfg.get('dcb_release_step', 1.0)))\n",
        tmp_path,
        name="direct.py",
    )
    assert [v.rule for v in direct] == ["RULE-9"], "a dict read inside the clamp"

    through_local = _rule9(
        "def f(cfg):\n"
        "    window = cfg.get('dcb_capacity_window', 300.0)\n"
        "    return max(1.0, float(window))\n",
        tmp_path,
        name="through_local.py",
    )
    assert [v.rule for v in through_local] == ["RULE-9"], "a local holding one"

    through_parameter = _rule9(
        "def f(departure_search_step=1.0):\n"
        "    return max(0.1, float(departure_search_step))\n",
        tmp_path,
        name="through_parameter.py",
    )
    assert [v.rule for v in through_parameter] == ["RULE-9"], "a keyword argument"


def test_rule9_does_not_follow_a_configured_value_through_a_call(tmp_path):
    """A configured value handed to a function does not come back out of it.

    ``get_vehicle_profile(vehicle_type)`` returns a vehicle model, not the
    strategic key that selected it.  Without this barrier every
    ``max(0.1, profile.get("max_accel", ...))`` in the speed profile became a
    RULE-9 violation -- five of them, none a clamp on anything authored -- and
    a rule that cries wolf five times per real find is one people start waiving
    by reflex.
    """
    found = _rule9(
        "def f(vehicle_type='hybrid'):\n"
        "    profile = load_profile(vehicle_type)['performance']\n"
        "    return max(0.1, float(profile.get('max_accel', 1.0)))\n",
        tmp_path,
        name="barrier.py",
    )
    assert found == []

    # A coercion is not a barrier: the value is still the configured one.
    coerced = _rule9(
        "def f(cfg):\n"
        "    step = float(cfg.get('dcb_metering_interval', 5.0))\n"
        "    return max(0.5, step)\n",
        tmp_path,
        name="coerced.py",
    )
    assert [v.rule for v in coerced] == ["RULE-9"]


def test_rule9_reads_its_key_names_from_the_configuration_defaults():
    """The key list is derived, not transcribed.

    A hand-kept copy of the configurable keys inside the checker would go stale
    the first time someone adds a strategic parameter, and the rule would stop
    seeing clamps on it with nothing failing to say so.
    """
    from tools.check_conventions import _configured_dict_keys

    from loft.config.operation_strategy import (
        DEFAULT_CONTINGENCY_CONFIG,
        DEFAULT_STRATEGIC_CONFIG,
        DEFAULT_TACTICAL_CONFIG,
    )

    assert _configured_dict_keys() == (
        set(DEFAULT_STRATEGIC_CONFIG)
        | set(DEFAULT_TACTICAL_CONFIG)
        | set(DEFAULT_CONTINGENCY_CONFIG)
    )


def test_rule9_ignores_an_epsilon_and_a_clamp_with_no_literal(tmp_path):
    found = _rule9(
        "from loft.config import settings\n"
        "def f(other):\n"
        "    a = max(1e-9, settings.active.environment.min_nav_quality)\n"
        "    b = max(other, settings.active.environment.min_comm_quality)\n"
        "    return a, b\n",
        tmp_path,
    )
    assert found == []


# ---------------------------------------------------------------------------
# RULE 10 / RULE 11 -- the format boundary and the identity/reference split
# ---------------------------------------------------------------------------

def _xml_rule(check, tmp_path, name, body):
    path = tmp_path / name
    path.write_text(body, encoding="utf-8")
    original = check_conventions._authored_xml_files
    check_conventions._authored_xml_files = lambda: [str(path)]
    try:
        found: list = []
        check(found)
        return [v.message for v in found]
    finally:
        check_conventions._authored_xml_files = original


def test_rule10_rejects_an_unconverted_simulation_config_section(tmp_path):
    messages = _xml_rule(
        check_conventions.check_option_form_scope,
        tmp_path,
        "simulation_config.xml",
        '<simulation_config><time begin="0" step="0.2"/></simulation_config>',
    )
    assert any("only an option element carries a value" in m or "not an option element" in m
               for m in messages), messages


def test_rule10_accepts_the_option_form_and_the_output_records(tmp_path):
    messages = _xml_rule(
        check_conventions.check_option_form_scope,
        tmp_path,
        "simulation_config.xml",
        "<simulation_config>"
        '<time><begin value="0"/><step value="0.2"/></time>'
        '<uncertainty>'
        '<nav><position_error_std value="2"/></nav></uncertainty>'
        '<output><summary_output file="s.xml" interval="60"/></output>'
        "</simulation_config>",
    )
    assert messages == []


def test_rule10_rejects_the_option_form_leaking_into_another_document(tmp_path):
    """The exception is scoped; it must not spread."""
    messages = _xml_rule(
        check_conventions.check_option_form_scope,
        tmp_path,
        "additional.xml",
        "<additional><network_smoothing><enabled value=\"true\"/>"
        "</network_smoothing></additional>",
    )
    assert any("scoped to simulation_config.xml alone" in m for m in messages), messages


def test_rule11_requires_the_identity_attribute_to_lead(tmp_path):
    messages = _xml_rule(
        check_conventions.check_identity_leads,
        tmp_path,
        "demand_config.xml",
        '<demand_config><flows>'
        '<flow origin="a" destination="b" flow_id="f0" arrival_rate="1"/>'
        "</flows></demand_config>",
    )
    assert any("identity leads" in m for m in messages), messages


def test_rule11_rejects_an_id_suffixed_reference_and_names_the_replacement(tmp_path):
    messages = _xml_rule(
        check_conventions.check_identity_leads,
        tmp_path,
        "demand_config.xml",
        '<demand_config><flows>'
        '<flow flow_id="f0" route_id="r0" arrival_rate="1"/>'
        "</flows></demand_config>",
    )
    assert any("use 'route'" in m for m in messages), messages


def test_rule11_accepts_the_canonical_row(tmp_path):
    messages = _xml_rule(
        check_conventions.check_identity_leads,
        tmp_path,
        "demand_config.xml",
        '<demand_config><flows>'
        '<flow flow_id="f0" route="r0" arrival_rate="1"/>'
        '<flow flow_id="f1" origin="a" destination="b" routes="r1,r2" arrival_rate="1"/>'
        "</flows></demand_config>",
    )
    assert messages == []


def test_rule11_ignores_a_commented_out_example(tmp_path):
    """A header comment naming the retired spelling in order to replace it."""
    messages = _xml_rule(
        check_conventions.check_identity_leads,
        tmp_path,
        "demand_config.xml",
        "<demand_config>\n"
        "  <!-- Retired: <flow route_id=\"r0\" flow_id=\"f0\"/>\n"
        "       Write instead: <flow flow_id=\"f0\" route=\"r0\"/> -->\n"
        "  <flows/>\n"
        "</demand_config>",
    )
    assert messages == []


# ---------------------------------------------------------------------------
# RULE 12 -- randomness goes through the named-stream registry
# ---------------------------------------------------------------------------


def _rule12(source: str, tmp_path, name="module.py"):
    """Run only the global-RNG rule over one synthetic module."""
    path = tmp_path / name
    path.write_text(source, encoding="utf-8")

    original = check_conventions._authored_python_files
    check_conventions._authored_python_files = lambda: [str(path)]
    try:
        found: list = []
        check_conventions.check_global_rng(found)
        # The message, not ``str(violation)``: rendering a violation makes its
        # path relative to the repository root, and pytest's tmp_path can sit
        # on another drive.
        return [v.message for v in found]
    finally:
        check_conventions._authored_python_files = original


def test_rule12_flags_the_legacy_numpy_global_stream(tmp_path):
    messages = _rule12(
        "import numpy as np\n"
        "def f():\n"
        "    return np.random.normal(0, 1)\n",
        tmp_path,
    )
    assert len(messages) == 1, messages
    assert "np.random.normal" in messages[0]


def test_rule12_flags_seeding_the_process_global_streams(tmp_path):
    """The two calls that used to open every session.

    They are the reason the rule exists: one seed for the whole process meant
    one shared stream for every subsystem.
    """
    messages = _rule12(
        "import random\n"
        "import numpy as np\n"
        "def f(seed):\n"
        "    np.random.seed(seed)\n"
        "    random.seed(seed)\n",
        tmp_path,
    )
    assert len(messages) == 2, messages


def test_rule12_flags_the_random_module_convenience_functions(tmp_path):
    messages = _rule12(
        "import random\n"
        "def f(items):\n"
        "    random.shuffle(items)\n"
        "    return random.choices(items, k=1)\n",
        tmp_path,
    )
    assert len(messages) == 2, messages


def test_rule12_accepts_a_private_explicitly_seeded_generator(tmp_path):
    """``random.Random(seed)`` is the sanctioned escape, not a violation.

    The pre-flight order search and the bootstrap-resampling analysis scripts
    both own one; what the rule forbids is drawing from a stream shared with
    the rest of the process.
    """
    messages = _rule12(
        "import random\n"
        "def f(seed):\n"
        "    return random.Random(seed).random()\n",
        tmp_path,
    )
    assert messages == []


def test_rule12_accepts_a_stream_taken_from_the_registry(tmp_path):
    messages = _rule12(
        "from loft.core.rng import NAV, active_random_streams\n"
        "def f():\n"
        "    return active_random_streams().numpy(NAV).normal(0, 1)\n",
        tmp_path,
    )
    assert messages == []


def test_rule12_exempts_the_registry_module_itself(tmp_path):
    """``loft/core/rng.py`` is where ``default_rng`` is supposed to be called.

    Exempting exactly one file is what makes "derived in one place" checkable:
    anywhere else, a ``np.random`` access is the scattering coming back.
    """
    package = tmp_path / "loft" / "core"
    package.mkdir(parents=True)
    messages = _rule12(
        "import numpy as np\n"
        "def f(seq):\n"
        "    return np.random.default_rng(seq)\n",
        package,
        name="rng.py",
    )
    assert messages == []
