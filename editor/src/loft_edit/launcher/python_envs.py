"""Python environment discovery and selection for the LOFT-Edit launcher.

The interpreter the editor runs its backend commands with is chosen in this
order (the shell wrappers under ``launchers/`` follow the same order):

1. ``LOFT_EDIT_PYTHON`` - an explicit override. The previous name,
   ``LOFT_AIRSPACE_PYTHON``, is still honoured with a deprecation notice.
2. ``runtime/python_environment.json`` - the interpreter chosen in the desktop
   launcher, persisted when a project is opened.
3. The interpreter running this code.
4. Common Anaconda / Miniconda locations, then ``python3`` / ``python`` on PATH.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from loft_edit.paths import REPO_ROOT, RUNTIME_ROOT

SELECTED_ENV = RUNTIME_ROOT / "python_environment.json"

#: The environment variable naming the interpreter the editor must use.
PYTHON_ENV_VAR = "LOFT_EDIT_PYTHON"
#: Its previous name. Read as a fallback, with a one-line notice on stderr.
LEGACY_PYTHON_ENV_VAR = "LOFT_AIRSPACE_PYTHON"

#: What a usable interpreter must be able to import: the editor's own
#: dependency, the simulator, and the editor package itself.
REQUIRED_IMPORTS = [
    "networkx",
    "loft",
    "loft_edit",
]
OPTIONAL_IMPORTS: list[str] = []

_legacy_notice_shown = False


def python_override() -> str:
    """The interpreter named by the environment, or ``""``.

    ``LOFT_EDIT_PYTHON`` wins. ``LOFT_AIRSPACE_PYTHON`` is accepted as a
    fallback so an existing shell profile keeps working, with a deprecation
    notice printed once per process.
    """
    global _legacy_notice_shown
    value = str(os.environ.get(PYTHON_ENV_VAR, "") or "").strip()
    if value:
        return value
    legacy = str(os.environ.get(LEGACY_PYTHON_ENV_VAR, "") or "").strip()
    if legacy and not _legacy_notice_shown:
        _legacy_notice_shown = True
        print(
            f"Notice: {LEGACY_PYTHON_ENV_VAR} is deprecated; set {PYTHON_ENV_VAR} instead.",
            file=sys.stderr,
        )
    return legacy


def _looks_like_path(value: str) -> bool:
    return os.path.sep in value or bool(os.path.altsep and os.path.altsep in value)


def _python_bins(env_root: Path) -> list[Path]:
    if sys.platform == "win32":
        return [
            env_root / "python.exe",
            env_root / "Scripts" / "python.exe",
        ]
    return [env_root / "bin" / "python"]


def _add_candidate(candidates: dict[str, dict[str, str]], path: str | Path, *, source: str, name: str = "") -> None:
    raw = str(path or "").strip()
    if not raw:
        return
    resolved = shutil.which(raw) if not _looks_like_path(raw) else raw
    if not resolved:
        return
    py = Path(resolved).expanduser()
    if not py.exists() or not py.is_file():
        return
    resolved_path = runnable_path(py)
    key = resolved_path.lower() if sys.platform == "win32" else resolved_path
    if key not in candidates:
        candidates[key] = {
            "path": resolved_path,
            "name": name or py.parent.parent.name or py.name,
            "source": source,
        }


def _conda_executable() -> str | None:
    local_appdata = Path(os.environ.get("LOCALAPPDATA", "") or Path.home() / "AppData" / "Local")
    program_data = Path(os.environ.get("ProgramData", "") or "C:/ProgramData")
    install_roots = [
        local_appdata / "miniconda3",
        local_appdata / "anaconda3",
        local_appdata / "miniforge3",
        local_appdata / "mambaforge",
        Path.home() / "miniconda3",
        Path.home() / "anaconda3",
        Path.home() / "miniforge3",
        Path.home() / "mambaforge",
        program_data / "miniconda3",
        program_data / "anaconda3",
        program_data / "miniforge3",
        program_data / "mambaforge",
    ]
    windows_conda = []
    if sys.platform == "win32":
        for root in install_roots:
            windows_conda.extend([
                root / "Scripts" / "conda.exe",
                root / "condabin" / "conda.bat",
            ])
    for candidate in (
        os.environ.get("CONDA_EXE", ""),
        *windows_conda,
        "/opt/anaconda3/bin/conda",
        "/opt/miniconda3/bin/conda",
        "/opt/miniforge3/bin/conda",
        "/opt/mambaforge/bin/conda",
        str(Path.home() / "anaconda3" / "bin" / "conda"),
        str(Path.home() / "miniconda3" / "bin" / "conda"),
        str(Path.home() / "miniforge3" / "bin" / "conda"),
        str(Path.home() / "mambaforge" / "bin" / "conda"),
        "conda",
    ):
        raw = str(candidate or "")
        resolved = shutil.which(raw) if not _looks_like_path(raw) else raw
        if resolved and Path(resolved).exists():
            return resolved
    return None


def _conda_env_name(root: Path) -> str:
    if root.name.lower() in {"anaconda3", "miniconda3", "miniforge3", "mambaforge"}:
        return "base"
    return root.name


def _add_python_env_root(
    candidates: dict[str, dict[str, str]],
    root: str | Path,
    *,
    source: str,
    name: str = "",
) -> None:
    env_root = Path(root).expanduser()
    for py in _python_bins(env_root):
        if py.exists():
            _add_candidate(candidates, py, source=source, name=name or _conda_env_name(env_root))
            return


def _discover_conda(candidates: dict[str, dict[str, str]]) -> None:
    conda = _conda_executable()
    if not conda:
        return
    try:
        completed = subprocess.run(
            [conda, "env", "list", "--json"],
            check=False,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=8,
        )
    except (OSError, subprocess.TimeoutExpired):
        return
    if completed.returncode != 0:
        return
    try:
        data = json.loads(completed.stdout)
    except json.JSONDecodeError:
        return
    for raw in data.get("envs", []):
        root = Path(raw)
        _add_python_env_root(candidates, root, source="Conda", name=_conda_env_name(root))


def _discover_conda_environment_files(candidates: dict[str, dict[str, str]]) -> None:
    files = [
        Path.home() / ".conda" / "environments.txt",
    ]
    for raw in (os.environ.get("CONDA_ENVS_PATH", "") or "").split(os.pathsep):
        if raw.strip():
            files.append(Path(raw).expanduser().parent / "environments.txt")
    for path in files:
        if not path.exists():
            continue
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
        for line in lines:
            text = line.strip()
            if not text or text.startswith("#"):
                continue
            _add_python_env_root(candidates, text, source="Conda environments.txt")


def _discover_common_paths(candidates: dict[str, dict[str, str]]) -> None:
    local_appdata = Path(os.environ.get("LOCALAPPDATA", "") or Path.home() / "AppData" / "Local")
    program_data = Path(os.environ.get("ProgramData", "") or "C:/ProgramData")
    roots = [
        Path("/opt/anaconda3"),
        Path("/opt/miniconda3"),
        Path("/opt/miniforge3"),
        Path("/opt/mambaforge"),
        local_appdata / "miniconda3",
        local_appdata / "anaconda3",
        local_appdata / "miniforge3",
        local_appdata / "mambaforge",
        program_data / "miniconda3",
        program_data / "anaconda3",
        program_data / "miniforge3",
        program_data / "mambaforge",
        Path.home() / "anaconda3",
        Path.home() / "miniconda3",
        Path.home() / "miniforge3",
        Path.home() / "mambaforge",
        Path.home() / ".conda",
        REPO_ROOT / ".venv",
        # The repository root's virtualenv, the usual home of the editable
        # loft-sim and loft-edit installs.
        REPO_ROOT.parent / ".venv",
        REPO_ROOT / "venv",
        REPO_ROOT.parent / "venv",
    ]
    for root in roots:
        _add_python_env_root(candidates, root, source="Common path", name=_conda_env_name(root))
        env_dir = root / "envs"
        if env_dir.exists():
            for child in sorted(env_dir.iterdir()):
                _add_python_env_root(candidates, child, source="Common path", name=child.name)


def discover_python_environments() -> list[dict[str, str]]:
    candidates: dict[str, dict[str, str]] = {}
    _add_candidate(candidates, sys.executable, source="Current editor process", name="current")
    _add_candidate(candidates, python_override(), source="Environment variable")
    _discover_conda(candidates)
    _discover_conda_environment_files(candidates)
    _discover_common_paths(candidates)
    for command in ("python3", "python"):
        _add_candidate(candidates, command, source="PATH", name=command)

    envs = sorted(candidates.values(), key=lambda item: (item["source"], item["name"], item["path"]))
    selected = load_selected_python()
    for env in envs:
        env["selected"] = "true" if selected and Path(env["path"]) == Path(selected) else "false"
    return envs


def child_env() -> dict[str, str]:
    """The environment for a Python child whose output the launcher reads.

    The launcher decodes every child's output as UTF-8, so the child is told to
    write UTF-8 too. Without this a Windows child writing to a pipe uses the
    ANSI code page and dies with UnicodeEncodeError on the first path outside
    it (a project folder named in Chinese, say) - after it has done its work,
    so the caller reports a failure for a project that was in fact created.
    Nothing that affects how imports resolve is changed.
    """
    return {**os.environ, "PYTHONIOENCODING": "utf-8"}


def inspect_python(path: str | Path) -> dict:
    """Ask an interpreter what it can import, in a subprocess.

    The probe resolves imports exactly the way every real call does: the
    control panel and the JOSM plugin both run ``[python, -m, loft_edit, ...]``
    with the repository root as working directory and nothing added to the
    path. The editor uses a src layout, so the checkout's ``src/`` is not on
    that path and ``loft_edit`` counts as present only when it is installed in
    the interpreter. Anything else would accept an interpreter on which every
    plugin command then fails with "No module named loft_edit".

    ``loft`` is probed through the editor's own import gate
    (``loft_edit.contract``), so the answer is "the binding is sound", not
    merely "some loft is importable". When ``loft_edit`` is not installed yet,
    the gate is borrowed from this checkout's ``src/`` for that one probe only,
    after ``loft_edit`` has been reported missing, so the report names exactly
    what the install command still has to provide.
    """
    py = Path(path).expanduser()
    package_list = REQUIRED_IMPORTS + OPTIONAL_IMPORTS
    script = """
import importlib.util, json, os, sys
packages = {package_list}
package_status = {{}}
loft_binding = {{}}
for name in packages:
    if name != "loft":
        package_status[name] = importlib.util.find_spec(name) is not None
if "loft" in packages:
    if not package_status.get("loft_edit"):
        sys.path.append(os.path.join(os.getcwd(), "src"))
    try:
        from loft_edit import contract
    except BaseException as exc:
        package_status["loft"] = False
        loft_binding["error"] = str(exc)
    else:
        package_status["loft"] = True
        loft_binding["simulator_root"] = (
            str(contract.SIMULATOR_ROOT) if contract.SIMULATOR_ROOT else ""
        )
        loft_binding["simulator_package"] = (
            str(contract.SIMULATOR_PACKAGE) if contract.SIMULATOR_PACKAGE else ""
        )
print(json.dumps({{
    "executable": sys.executable,
    "version": sys.version.split()[0],
    "prefix": sys.prefix,
    "conda_prefix": os.environ.get("CONDA_PREFIX", ""),
    "packages": package_status,
    "loft_binding": loft_binding,
    "required_packages": {required_imports},
    "optional_packages": {optional_imports},
}}, sort_keys=True))
""".format(
        package_list=repr(package_list),
        required_imports=repr(REQUIRED_IMPORTS),
        optional_imports=repr(OPTIONAL_IMPORTS),
    )
    completed = subprocess.run(
        [str(py), "-c", script],
        check=False,
        cwd=str(REPO_ROOT),
        env=child_env(),
        text=True,
        encoding="utf-8",
        errors="replace",
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=20,
    )
    if completed.returncode != 0:
        return {
            "executable": str(py),
            "ok": False,
            "error": completed.stderr.strip() or completed.stdout.strip(),
        }
    try:
        data = json.loads(completed.stdout)
    except json.JSONDecodeError:
        return {"executable": str(py), "ok": False, "error": completed.stdout.strip()}
    data["ok"] = True
    return data


def missing_required_packages(info: dict) -> list[str]:
    packages = info.get("packages", {})
    required = info.get("required_packages") or REQUIRED_IMPORTS
    return [name for name in required if not packages.get(name)]


def missing_optional_packages(info: dict) -> list[str]:
    packages = info.get("packages", {})
    optional = info.get("optional_packages") or OPTIONAL_IMPORTS
    return [name for name in optional if not packages.get(name)]


#: Names the LOFT-Sim checkout to bind to; honoured by the import gate
#: (``loft_edit.contract``) and therefore by the install command too. The value
#: ``installed`` means "use the installed loft-sim distribution".
SIMULATOR_PATH_ENV_VAR = "LOFT_SIM_PATH"
_USE_INSTALLED = "installed"


def simulator_checkout() -> Path | None:
    """The LOFT-Sim checkout an install should take the simulator from.

    The same order as the import gate: ``LOFT_SIM_PATH`` (the checkout, or the
    ``loft`` package inside it), then the LOFT-Sim repository that contains
    this ``editor/`` folder. Only a directory pip can install (one holding
    ``pyproject.toml``) counts. ``None`` when there is no such checkout, or
    when ``LOFT_SIM_PATH=installed`` asks for the installed distribution.
    """
    override = os.environ.get(SIMULATOR_PATH_ENV_VAR, "").strip().strip('"')
    if override:
        if override.lower() == _USE_INSTALLED:
            return None
        root = Path(override).expanduser()
        if root.name == "loft" and (root / "__init__.py").is_file():
            root = root.parent
        candidates = [root]
    else:
        containing = REPO_ROOT.parent
        candidates = [containing] if (containing / "loft" / "__init__.py").is_file() else []
    for root in candidates:
        if (root / "pyproject.toml").is_file():
            return root.resolve()
    return None


def simulator_install_warning() -> str:
    """Why an install may not get the simulator from a checkout, or ``""``.

    ``loft-edit`` depends on ``loft-sim``. With no checkout to install it from,
    pip keeps a ``loft-sim`` the interpreter already has, and otherwise
    resolves the name on the package index, which either fails or fetches
    whatever is published there under that name.
    ``LOFT_SIM_PATH=installed`` states that the installed distribution is
    intended and silences this.
    """
    if simulator_checkout() is not None:
        return ""
    override = os.environ.get(SIMULATOR_PATH_ENV_VAR, "").strip().strip('"')
    if override.lower() == _USE_INSTALLED:
        return ""
    if override:
        where = f"{SIMULATOR_PATH_ENV_VAR}={override} does not name a LOFT-Sim checkout (no pyproject.toml there)"
    else:
        where = f"{REPO_ROOT.parent} is not a LOFT-Sim checkout (no 'loft' package there)"
    return (
        f"{where}, so the install cannot take the simulator from source. pip will "
        "keep a loft-sim this interpreter already has, and otherwise resolve "
        "'loft-sim' on the package index, which fails or fetches whatever is "
        "published under that name. Run the editor from the editor/ folder of a LOFT-Sim "
        "checkout (https://github.com/michigan-traffic-lab/LOFT-Sim) "
        f"or set {SIMULATOR_PATH_ENV_VAR} to your checkout "
        f"(or {SIMULATOR_PATH_ENV_VAR}={_USE_INSTALLED} to accept the installed one)."
    )


def install_command(python: str | Path) -> list[str]:
    """The pip command that makes *python* a usable editor interpreter.

    Editable installs of both packages: the simulator from the checkout
    the import gate binds to (``LOFT_SIM_PATH``, else the repository that
    contains this editor), so pulling it is immediately visible, then this editor.
    When there is no such checkout the editor is installed alone; callers show
    :func:`simulator_install_warning` alongside the command.
    """
    cmd = [str(python), "-m", "pip", "install"]
    simulator = simulator_checkout()
    if simulator is not None:
        cmd.extend(["-e", str(simulator)])
    cmd.extend(["-e", str(REPO_ROOT)])
    return cmd


def runnable_path(path: str | Path) -> str:
    """Absolute form of an interpreter path, without following symlinks.

    On macOS and Linux a virtual environment's ``bin/python`` is a symlink to
    the base interpreter. Running the link's target starts the base
    interpreter, which does not see the packages installed in the
    environment, so the path that is stored and run must stay the link.
    """
    return os.path.abspath(os.path.expanduser(str(path)))


def save_selected_python(path: str | Path) -> Path:
    py = Path(runnable_path(path))
    if not py.exists():
        raise FileNotFoundError(f"Python executable not found: {py}")
    RUNTIME_ROOT.mkdir(parents=True, exist_ok=True)
    data = {
        "python": str(py),
        "inspection": inspect_python(py),
    }
    SELECTED_ENV.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return py


def load_selected_python() -> str:
    if not SELECTED_ENV.exists():
        return ""
    try:
        data = json.loads(SELECTED_ENV.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return ""
    raw = str(data.get("python", "") or "").strip()
    if raw and Path(raw).exists():
        return runnable_path(raw)
    return ""


def get_preferred_python() -> str:
    for candidate in (
        python_override(),
        load_selected_python(),
        sys.executable,
        "/opt/anaconda3/bin/python",
        "/opt/anaconda3/bin/python3",
    ):
        raw = str(candidate or "").strip()
        if raw and Path(raw).exists():
            return runnable_path(raw)
    for command in ("python3", "python"):
        resolved = shutil.which(command)
        if resolved:
            return resolved
    return "python3"
