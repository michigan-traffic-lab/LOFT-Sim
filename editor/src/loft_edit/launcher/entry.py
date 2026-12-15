"""Unified desktop entry point: ``loft-edit-launch`` / ``python -m loft_edit.launcher.entry``.

Every shell wrapper under ``launchers/`` resolves an interpreter and execs
exactly this module. It checks the simulator binding, then opens either the
project launcher (the default) or JOSM directly (``--josm``).
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys

from loft_edit.paths import REPO_ROOT


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--josm" in argv and ("-h" in argv or "--help" in argv):
        # The JOSM options (--scenario, --prepare-only, ...) belong to the JOSM
        # launcher's own parser, so its help is the useful one here.
        from loft_edit.launcher.josm import main as josm_main  # noqa: PLC0415

        return josm_main(["--help"], prog="loft-edit-launch --josm")
    parser = argparse.ArgumentParser(
        prog="loft-edit-launch",
        description="Open LOFT-Edit.",
        epilog=(
            "With --josm, the JOSM launcher's options are accepted too "
            "(--scenario, --network, --prepare-only, --wait, --offline, --online); "
            "'loft-edit-launch --josm --help' describes them."
        ),
    )
    parser.add_argument(
        "--josm",
        action="store_true",
        help="Open JOSM directly instead of the project launcher.",
    )
    parser.add_argument(
        "--control-panel",
        action="store_true",
        help="Open the project launcher/control panel. This is the default.",
    )
    parser.add_argument(
        "--skip-setup-check",
        action="store_true",
        help="Open anyway when the simulator binding is broken (diagnostics only).",
    )
    parser.add_argument(
        "--with-imagery",
        action="store_true",
        help="Automatically add the Esri World Imagery layer when a project opens.",
    )
    parser.add_argument(
        "--without-imagery",
        action="store_true",
        help="Do not auto-load Esri World Imagery in the project launcher.",
    )
    args, rest = parser.parse_known_args(argv)

    if args.with_imagery and args.without_imagery:
        parser.error("--with-imagery and --without-imagery cannot be used together")

    os.chdir(REPO_ROOT)

    # Check the simulator binding BEFORE opening anything.
    #
    # The editor writes every network, demand and configuration document
    # against the simulator's vocabulary, so an editor bound to a stale or
    # absent simulator does not fail visibly -- it opens, works, and emits
    # files the simulator will not load. Surfacing that here costs a fraction
    # of a second and turns a silent wrong-output failure into a message
    # before the first edit.
    #
    # Run as a subprocess so the import gate's SystemExit stays a report rather
    # than a crash of this process. --quiet prints nothing when the setup is
    # sound, so a healthy launch is unchanged.
    if not args.skip_setup_check:
        result = subprocess.run([sys.executable, "-m", "loft_edit", "doctor", "--quiet"])
        if result.returncode != 0:
            print("")
            print(
                "The editor did not open: its simulator binding is not "
                "usable, and an editor bound to the wrong simulator writes "
                "files the simulator cannot read. Resolve the findings "
                "above, then run 'loft-edit doctor' again. "
                "Pass --skip-setup-check to open anyway for diagnostics."
            )
            return result.returncode
    if args.josm:
        if args.control_panel:
            parser.error("--josm and --control-panel cannot be used together")
        from loft_edit.launcher.josm import main as josm_main  # noqa: PLC0415

        if args.with_imagery:
            rest.append("--with-imagery")
        return josm_main(rest)

    if rest:
        parser.error("JOSM launcher options require --josm")

    from loft_edit.launcher.desktop import main as desktop_main  # noqa: PLC0415

    return desktop_main(with_imagery=not args.without_imagery)


if __name__ == "__main__":
    raise SystemExit(main())
