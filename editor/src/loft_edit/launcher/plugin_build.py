"""Thin wrapper over the Java plugin build.

The plugin, its build script and its jar live under ``plugin/`` and are owned
by the Java side of the repository:

    plugin/build_plugin.py       the build (javac + jar, JOSM on the classpath)
    plugin/dist/loft-edit.jar    where the jar lands
    plugin/josm_version.txt      the JOSM version both sides are pinned to

This module knows WHERE those are and runs the build as a subprocess with the
same interpreter. It deliberately does not import the build script: the
script's own argument handling and freshness logic are its business, and a
subprocess boundary is what keeps a Java toolchain failure from being a
Python traceback inside the launcher.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from loft_edit.paths import PLUGIN_DIR, PLUGIN_JAR, REPO_ROOT, repo_display_path

BUILD_SCRIPT = PLUGIN_DIR / "build_plugin.py"

#: The plugin id JOSM knows the plugin by: the jar's basename without ``.jar``,
#: the value of ``josm.plugins`` and the entry in the profile's plugin list.
PLUGIN_ID = PLUGIN_JAR.stem

#: The build script's exit code when it finds no JDK (``EXIT_NO_JDK`` there).
NO_JDK_EXIT_CODE = 3

#: Where the compiled plugin is published: every release carries
#: ``loft-edit.jar`` (``.github/workflows/release.yml``, job ``plugin``).
RELEASES_URL = "https://github.com/michigan-traffic-lab/LOFT-Sim/releases"


def _without_jdk_hint() -> str:
    return (
        "Install a JDK 17+ (or set JAVA_HOME) and launch again, or download "
        f"loft-edit.jar from a release at {RELEASES_URL} and save it as\n"
        f"  {PLUGIN_JAR}"
    )


def ensure_jar(*, force: bool = False) -> Path:
    """Build the jar if the build script is present; return the jar path.

    The build script decides for itself whether the jar is fresh, so calling
    this on every launch is cheap. ``force`` is forwarded as ``--force``.

    Without a JDK the build cannot run. A jar that is already there, for
    example one downloaded from a release, is then used as it is, with a note
    that it may be older than the plugin sources.

    Fails loudly, naming both locations, when neither a build script nor a
    prebuilt jar exists: a launcher that silently opened JOSM without the
    plugin would look like a working editor with every LOFT menu missing.
    """
    if BUILD_SCRIPT.is_file():
        cmd = [sys.executable, str(BUILD_SCRIPT)]
        if force:
            cmd.append("--force")
        completed = subprocess.run(cmd, cwd=str(REPO_ROOT), check=False)
        if completed.returncode == NO_JDK_EXIT_CODE:
            if PLUGIN_JAR.is_file():
                print(
                    "note: no JDK found, so the JOSM plugin was not rebuilt. Using the "
                    f"existing {repo_display_path(PLUGIN_JAR)}; it may be older than the "
                    "plugin sources.",
                    file=sys.stderr,
                )
                return PLUGIN_JAR
            raise SystemExit(
                "error: the LOFT-Edit JOSM plugin jar is missing and no JDK was found "
                "to build it.\n" + _without_jdk_hint()
            )
        if completed.returncode != 0:
            raise SystemExit(
                f"error: the JOSM plugin build failed (exit {completed.returncode}): "
                f"{repo_display_path(BUILD_SCRIPT)}"
            )
    if PLUGIN_JAR.is_file():
        return PLUGIN_JAR
    raise SystemExit(
        "error: the LOFT-Edit JOSM plugin jar is missing.\n"
        f"  expected: {PLUGIN_JAR}\n"
        f"  build:    {BUILD_SCRIPT}"
        + ("" if BUILD_SCRIPT.is_file() else "  (not found)")
        + "\n"
        + _without_jdk_hint()
    )
