"""LOFT-Edit: the JOSM-based editor for LOFT-Sim digital airspace networks.

The package is the Python side of the editor: the command-line backend the
JOSM plugin drives (``python -m loft_edit <subcommand>``), the scenario
writers, the validator, and the launcher that prepares an isolated JOSM
profile and opens it. The simulator's tag vocabulary is imported through
:mod:`loft_edit.contract`; the editor keeps no copy of it.
"""

__version__ = "1.0.0rc1"
