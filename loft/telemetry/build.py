"""Build the browser UI from the ``ui/`` folder of a LOFT-Sim source checkout.

``loft-sim ui build`` runs ``npm ci`` and ``npm run build`` in ``ui/`` and
reports the resulting ``ui/dist`` folder. ``loft-sim run`` serves that build
when ``LOFT_UI_DIR`` points at it; ``--install`` instead copies it into the
managed location (:func:`loft.telemetry.fetch.install_local_build`), where it
stands in for the pinned release until ``loft-sim ui fetch`` or a pin change
replaces it.

The UI source is not part of the installed package, so building needs a source
checkout: an editable install of the repository, or ``--source`` pointing at a
checkout's ``ui/`` folder. Node.js 20.19+ or 22.12+ (Node 22 LTS recommended)
must provide ``npm``.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

NPM_ENV = "NPM"
_PACKAGE_NAME = "loft-sim-ui"
_GIT_TIMEOUT_S = 10


class UIBuildError(RuntimeError):
    """Raised when the web UI cannot be built from source."""


@dataclass(frozen=True)
class UIBuild:
    """A finished build of ``ui/``."""

    source: Path
    """The ``ui/`` folder that was built."""
    dist: Path
    """Its build output, the folder holding ``index.html``."""
    version: str
    """``ui/package.json`` version, e.g. ``0.10.0``."""
    label: str
    """Version plus source commit, e.g. ``v0.10.0+g2baacb2`` (``.dirty`` with local edits)."""


def default_source_dir() -> Path:
    """Return where ``ui/`` sits in a source checkout: next to the ``loft`` package."""
    return Path(__file__).resolve().parents[2] / "ui"


def find_ui_source(source: str | os.PathLike[str] | None = None) -> Path:
    """Return the ``ui/`` folder to build, or explain why there is none."""
    candidate = Path(source).expanduser() if source is not None else default_source_dir()
    if _package_field(candidate / "package.json", "name") == _PACKAGE_NAME:
        return candidate.resolve()
    if source is not None:
        raise UIBuildError(
            f"{candidate} is not the LOFT-Sim web UI source folder "
            f"(expected a package.json named {_PACKAGE_NAME!r})."
        )
    raise UIBuildError(
        "The web UI source (ui/) is not part of the installed loft-sim package, so "
        "`loft-sim ui build` needs a source checkout:\n"
        "  git clone https://github.com/michigan-traffic-lab/LOFT-Sim.git\n"
        "  pip install -e LOFT-Sim\n"
        "or pass --source with the path to a checkout's ui/ folder. To use the "
        "released UI instead, run `loft-sim ui fetch`."
    )


def find_npm() -> str:
    """Return the npm executable: ``$NPM`` if set, else ``npm`` on ``PATH``."""
    override = os.environ.get(NPM_ENV)
    if override:
        if Path(override).is_file():
            return override
        resolved = shutil.which(override)
        if resolved is None:
            raise UIBuildError(f"{NPM_ENV}={override!r} is not an npm executable.")
        return resolved
    found = shutil.which("npm")
    if found is None:
        raise UIBuildError(
            "npm was not found on PATH. Install Node.js 20.19+ or 22.12+ "
            f"(Node 22 LTS recommended, https://nodejs.org/), or set {NPM_ENV} "
            "to the npm executable."
        )
    return found


def build_ui(
    source: str | os.PathLike[str] | None = None,
    *,
    install_dependencies: bool = True,
    npm: str | None = None,
) -> UIBuild:
    """Run ``npm ci`` (unless skipped) and ``npm run build`` in ``ui/``."""
    ui_dir = find_ui_source(source)
    npm = npm or find_npm()
    if install_dependencies:
        _run_npm(npm, ["ci"], ui_dir)
    elif not (ui_dir / "node_modules").is_dir():
        raise UIBuildError(
            f"{ui_dir / 'node_modules'} does not exist. Run without --skip-npm-ci "
            "so `npm ci` installs the dependencies first."
        )
    _run_npm(npm, ["run", "build"], ui_dir)
    dist = ui_dir / "dist"
    if not (dist / "index.html").is_file():
        raise UIBuildError(f"`npm run build` finished, but {dist} has no index.html.")
    version = _package_field(ui_dir / "package.json", "version") or "unknown"
    return UIBuild(source=ui_dir, dist=dist, version=version, label=_label(ui_dir, version))


def _run_npm(npm: str, args: list[str], cwd: Path) -> None:
    shown = " ".join(["npm", *args])
    sys.stdout.flush()
    print(f"$ {shown}  (in {cwd})", file=sys.stderr, flush=True)
    try:
        completed = subprocess.run([npm, *args], cwd=cwd, check=False)
    except OSError as exc:
        raise UIBuildError(f"Could not run {npm}: {exc}") from exc
    if completed.returncode != 0:
        raise UIBuildError(f"`{shown}` failed in {cwd} (exit code {completed.returncode}).")


def _package_field(package_json: Path, field: str) -> str | None:
    try:
        value = json.loads(package_json.read_text(encoding="utf-8")).get(field)
    except (OSError, ValueError, AttributeError):
        return None
    return value if isinstance(value, str) else None


def _label(ui_dir: Path, version: str) -> str:
    label = f"v{version}"
    commit = _git(ui_dir, "rev-parse", "--short", "HEAD")
    if commit:
        label += f"+g{commit}"
        if _git(ui_dir, "status", "--porcelain", "--", "."):
            label += ".dirty"
    return label


def _git(cwd: Path, *args: str) -> str:
    try:
        completed = subprocess.run(
            ["git", *args],
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=_GIT_TIMEOUT_S,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    return completed.stdout.strip() if completed.returncode == 0 else ""
