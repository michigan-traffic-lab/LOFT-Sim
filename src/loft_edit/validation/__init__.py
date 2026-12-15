"""Validation of a LOFT/JOSM airspace network, at tag and graph level.

The network .osm is static geometry/resources only: nodes (with required
altitude), corridor ways, vertiport resources, and route relations.
Operational policy is configured outside the network and outside this
editor; nothing here validates, reads or writes it.

The package is split along the report it builds:

- :mod:`~loft_edit.validation.tag_level`   tag-level checks, the severity
  classification and the shared finding helpers
- :mod:`~loft_edit.validation.graph_level` the editor-local corridor graph
- :mod:`~loft_edit.validation.soft`        soft diagnostics (LOFT-V-S*)
- :mod:`~loft_edit.validation.scenario`    ``build_report`` and scenario-wide
  validation (the simulator loads a SCENARIO, not a layer)
- :mod:`~loft_edit.validation.report`      LOFTMSG lines, text and HTML output

:func:`run` is the ``validate`` subcommand the JOSM plugin drives.
"""

from __future__ import annotations

import json
from pathlib import Path

from loft_edit.contract import load_scenario_inputs
from loft_edit.paths import repo_display_path
from loft_edit.validation.report import (
    LINE_MESSAGE_PREFIX,
    print_lines_report,
    print_text_report,
    write_html_report,
)
from loft_edit.validation.scenario import (
    build_report,
    resolve_scenario_root,
    scenario_report,
)
from loft_edit.validation.tag_level import (
    CHECK_SEVERITY,
    PER_MESSAGE_SEVERITY_CHECKS,
    severity_disagreements,
    severity_of_check,
    tag_level_report,
)

__all__ = [
    "CHECK_SEVERITY",
    "LINE_MESSAGE_PREFIX",
    "PER_MESSAGE_SEVERITY_CHECKS",
    "build_report",
    "print_lines_report",
    "print_text_report",
    "resolve_scenario_root",
    "run",
    "scenario_declared_inputs",
    "scenario_report",
    "severity_disagreements",
    "severity_of_check",
    "tag_level_report",
    "write_html_report",
]

#: The stdout line that hands the HTML report path to the host UI. Byte-exact
#: contract with the JOSM plugin.
REPORT_LINE_PREFIX = "AIRSPACE_VALIDATION_REPORT"


def scenario_declared_inputs(network: Path) -> dict[str, str]:
    """What the scenario holding *network* DECLARES it loads, or {}.

    The declaration is ``config/simulation_config.xml``, read by the simulator's
    own loader, and it is the only signal that means anything: the simulator
    opens ``input/additional_file`` when that option is non-empty and never
    otherwise, so an ``additional.xml`` sitting beside the config is not
    evidence about the run. The simulator's ``tests/data/case_study`` is the worked case
    -- a complete additional.xml with ``network_smoothing enabled="true"``, an
    ``<additional_file value=""/>`` that deliberately does not load it, and
    every published number produced on the authored polyline.
    """
    scenario = resolve_scenario_root(network)
    if scenario is None:
        return {}
    return load_scenario_inputs(scenario)


def run(
    network: Path,
    additional_file: Path | None,
    *,
    demand_file: Path | None = None,
    json_output: bool = False,
    lines: bool = False,
    html_report: Path | None = None,
    thresholds: Path | None = None,
    scenario_wide: bool = True,
) -> int:
    """The ``validate`` subcommand. Returns 1 when the report carries errors.

    Nothing named by the caller: validate the whole scenario, not just the
    network file. That is what the simulator loads, and it is the only way to
    catch defects in sibling inputs such as network/infrastructure.osm.

    This entry point is the one JOSM drives, and JOSM used to name the files
    itself by testing whether config/additional.xml and config/demand_config.xml
    existed. That is a second implementation of scenario resolution, and it is
    the WRONG one: existence on disk answers a different question from the
    <input> declaration, and the two disagree exactly where it matters most.

    A file the caller DID name is still honoured as given: naming one says
    which file you mean.

    ``scenario_wide=False`` (``validate --no-scenario``) is the single-file
    report: only *network* and the files named here, never the scenario
    around it nor the inputs its simulation config declares.
    """
    report = None
    if scenario_wide and additional_file is None and demand_file is None:
        scenario = resolve_scenario_root(network)
        if scenario is not None:
            report = scenario_report(scenario, thresholds)
    if scenario_wide and report is None and (additional_file is None or demand_file is None):
        declared = scenario_declared_inputs(network)
        if additional_file is None and declared.get("additional_file"):
            additional_file = Path(declared["additional_file"])
        if demand_file is None and declared.get("demand_file"):
            demand_file = Path(declared["demand_file"])

    if report is None:
        report = build_report(
            network,
            additional_file,
            thresholds,
            demand_file=demand_file,
        )
    if html_report:
        write_html_report(report, html_report)
        print(f"Validation report: {repo_display_path(html_report)}")
        print(f"{REPORT_LINE_PREFIX}\t{html_report}")
    if json_output:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        print_text_report(report)
        if lines:
            print_lines_report(report)
    return 1 if report["errors"] else 0
