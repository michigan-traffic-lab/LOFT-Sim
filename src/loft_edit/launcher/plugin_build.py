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


def ensure_jar(*, force: bool = False) -> Path:
    """Build the jar if the build script is present; return the jar path.

    The build script decides for itself whether the jar is fresh, so calling
    this on every launch is cheap. ``force`` is forwarded as ``--force``.

    Fails loudly, naming both locations, when neither a build script nor a
    prebuilt jar exists: a launcher that silently opened JOSM without the
    plugin would look like a working editor with every LOFT menu missing.
    """
    if BUILD_SCRIPT.is_file():
        cmd = [sys.executable, str(BUILD_SCRIPT)]
        if force:
            cmd.append("--force")
        completed = subprocess.run(cmd, cwd=str(REPO_ROOT), check=False)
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
        + "\nInstall a JDK 17+ (or set JAVA_HOME) and run the build; no prebuilt "
        "jar is published yet."
    )
