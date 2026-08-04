#!/usr/bin/env python3
"""Generate the documentation tables that must not drift from the code.

Why this file exists
====================

A parameter table written by hand goes stale the first time a default moves, and
a stale table is worse than none: a reader trusts it. The unit convention this
project settled on makes that worse rather than better -- SI base units are
implicit and stripped from every key name, so the DOCUMENTATION is the only place
a reader learns that ``mass`` is kilograms and ``max_turn_rate`` is degrees per
second. That puts real weight on the tables being right.

So the tables that enumerate a registry are generated from the registry. Each one
lives between a matched pair of HTML comment markers in its page; everything
outside the markers is normal hand-written prose.

    <!-- BEGIN GENERATED: <name> (tools/generate_doc_tables.py) -->
    ...
    <!-- END GENERATED: <name> -->

The one thing NOT read out of the code is the unit of each field, because a unit
is deliberately not in the field name and the code does not carry it either. It
is declared once here, in ``_VEHICLE_FIELD_UNITS``, and generation FAILS when a
registry field has no declared unit -- so adding a profile field forces its unit
to be written down rather than quietly shipping a blank cell.

Usage
-----

::

    python tools/generate_doc_tables.py            # rewrite the tables
    python tools/generate_doc_tables.py --check    # CI gate, writes nothing

``tests/test_vehicle_types.py`` runs ``--check`` inside the normal suite.
"""

from __future__ import annotations

import argparse
import os
import re
import sys

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from loft.models.vehicle import (  # noqa: E402
    BUILTIN_VEHICLE_PROFILES,
    DYNAMICS_PROFILE_KEYS,
    OPTIONAL_PERFORMANCE_PROFILE_KEYS,
    PERFORMANCE_PROFILE_KEYS,
)

GENERATED_BY = "tools/generate_doc_tables.py"


#: The unit of every vehicle-profile field. Not derivable from the code: the unit
#: convention strips SI base units from key names on purpose and the registry
#: stores bare numbers, so this is the ONE place the unit of each field is
#: recorded. Generation fails on an undeclared field, so a new profile field
#: cannot ship without its unit.
_VEHICLE_FIELD_UNITS = {
    # performance
    "mass": "kg",
    "payload": "kg",
    "battery_capacity": "J",
    "min_airspeed": "m/s",
    "max_airspeed": "m/s",
    "max_speed_factor": "ratio",
    "max_accel": "m/s^2",
    "max_decel": "m/s^2",
    "max_climb_rate": "m/s",
    "max_descent_rate": "m/s",
    "max_vertical_accel": "m/s^2",
    "max_turn_rate": "deg/s",
    "speed_response_time_constant": "s",
    "vertical_speed_response_time_constant": "s",
    "hover_power": "W",
    "quadratic_speed_power_coeff": "ratio",
    "cubic_speed_power_coeff": "ratio",
    "climb_power_coeff": "ratio",
    "turn_power_coeff": "ratio",
    # dynamics
    "inertia_xx": "kg*m^2",
    "inertia_yy": "kg*m^2",
    "inertia_zz": "kg*m^2",
    "reference_area": "m^2",
    "drag_coefficient_x": "ratio",
    "drag_coefficient_y": "ratio",
    "drag_coefficient_z": "ratio",
    "max_control_accel": "m/s^2",
    "attitude_time_constant": "s",
    "attitude_damping_ratio": "ratio",
    "max_roll": "deg",
    "max_pitch": "deg",
    "max_body_rate": "deg/s",
}


def _number(value) -> str:
    """Render a default the way a reader would author it."""
    number = float(value)
    if abs(number) >= 1e6:
        return f"{number:.0f}"
    if number == int(number):
        return str(int(number))
    return f"{number:g}"


def _cell(profile: dict, block: str, field: str) -> str:
    values = profile.get(block, {})
    if field not in values:
        return "*(unset)*"
    return f"`{_number(values[field])}`"


def _undeclared_units() -> list[str]:
    fields = (
        set(PERFORMANCE_PROFILE_KEYS)
        | set(OPTIONAL_PERFORMANCE_PROFILE_KEYS)
        | set(DYNAMICS_PROFILE_KEYS)
    )
    return sorted(fields - set(_VEHICLE_FIELD_UNITS))


def build_builtin_vehicle_profiles() -> str:
    """The complete profile field set with every built-in's default value."""
    undeclared = _undeclared_units()
    if undeclared:
        raise SystemExit(
            "No unit is declared for vehicle-profile field(s) "
            + ", ".join(undeclared)
            + f". Declare each one in {GENERATED_BY} (_VEHICLE_FIELD_UNITS): the "
            "unit convention keeps units out of key names, so the documentation "
            "is the only place a reader can learn them."
        )

    types = list(BUILTIN_VEHICLE_PROFILES)
    lines: list[str] = []

    def table(title: str, block: str, required: set[str], optional: set[str]) -> None:
        lines.append(f"#### {title}")
        lines.append("")
        header = ["Field", "Unit", "Required for a new type"]
        header += [f"`{name}`" for name in types]
        lines.append("| " + " | ".join(header) + " |")
        lines.append("| " + " | ".join("---" for _ in header) + " |")
        for field in sorted(required) + sorted(optional):
            row = [
                f"`{field}`",
                _VEHICLE_FIELD_UNITS[field],
                "yes" if field in required else "no",
            ]
            row += [_cell(BUILTIN_VEHICLE_PROFILES[name], block, field) for name in types]
            lines.append("| " + " | ".join(row) + " |")
        lines.append("")

    lines.append(
        "`label` is the only non-numeric field and the only one with a fallback "
        "(a title-cased `vehicle_type`); the built-ins carry "
        + ", ".join(
            f"`{name}` = `{BUILTIN_VEHICLE_PROFILES[name].get('label', '')}`" for name in types
        )
        + "."
    )
    lines.append("")
    table("Performance fields", "performance",
          set(PERFORMANCE_PROFILE_KEYS), set(OPTIONAL_PERFORMANCE_PROFILE_KEYS))
    table("Dynamics fields", "dynamics", set(DYNAMICS_PROFILE_KEYS), set())
    return "\n".join(lines).rstrip() + "\n"


#: ``name -> (page, builder)``.
TABLES = {
    "builtin-vehicle-profiles": (
        os.path.join("doc", "configuration", "vehicle-profile-config.md"),
        build_builtin_vehicle_profiles,
    ),
}


def _marker_pattern(name: str) -> re.Pattern:
    return re.compile(
        r"(<!-- BEGIN GENERATED: "
        + re.escape(name)
        + r" \([^)]*\) -->\n)(.*?)(<!-- END GENERATED: "
        + re.escape(name)
        + r" -->)",
        re.DOTALL,
    )


def _read(path: str) -> str:
    with open(os.path.join(REPO_ROOT, path), encoding="utf-8", newline="") as handle:
        return handle.read().replace("\r\n", "\n").replace("\r", "\n")


def render(name: str) -> tuple[str, str, str]:
    """Return ``(page, current_text, rendered_text)`` for one table."""
    page, builder = TABLES[name]
    current = _read(page)
    pattern = _marker_pattern(name)
    match = pattern.search(current)
    if match is None:
        raise SystemExit(
            f"{page} has no '{name}' generated block. Add the marker pair:\n"
            f"    <!-- BEGIN GENERATED: {name} ({GENERATED_BY}) -->\n"
            f"    <!-- END GENERATED: {name} -->"
        )
    rendered = pattern.sub(
        lambda m: m.group(1) + builder() + m.group(3), current, count=1
    )
    return page, current, rendered


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument(
        "--check",
        action="store_true",
        help="Write nothing; fail if a generated table is stale.",
    )
    args = parser.parse_args(argv)

    stale: list[str] = []
    for name in sorted(TABLES):
        page, current, rendered = render(name)
        if current == rendered:
            print(f"current {page} [{name}]")
            continue
        if args.check:
            stale.append(f"{page} [{name}]")
            continue
        with open(
            os.path.join(REPO_ROOT, page), "w", encoding="utf-8", newline="\n"
        ) as handle:
            handle.write(rendered)
        print(f"wrote   {page} [{name}]")

    if stale:
        print(
            "Generated documentation table(s) are stale with respect to the code "
            "they are generated from:"
        )
        for entry in stale:
            print(f"  {entry}")
        print(f"\nRun: python {GENERATED_BY}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
