"""Resolve and fetch the browser UI assets at runtime.

The UI's source lives in ``ui/`` of this repository, but its build is not
committed; it is downloaded on demand from a pinned UI release (see
:mod:`loft.telemetry.web_ui_pin`) and cached locally. Resolution order:

1. ``LOFT_UI_DIR`` env var — a local build (for UI development).
2. The packaged ``loft/web_ui`` directory, if already populated.
3. The per-user cache (``~/.cache/loft-sim/web_ui/<version>``), if populated.
4. Otherwise, download + verify + extract the pinned release.

Downloads target the packaged directory when it is writable (typical editable
install) and fall back to the user cache dir when it is not (e.g. a read-only
system install).

Each managed install carries a ``.loft_ui_version`` marker. A downloaded release
records its version (``v0.10.0``). A build of ``ui/`` installed with
``loft-sim ui build --install`` records ``source:<pinned version>:<label>``: it
never equals a release version, so ``loft-sim ui fetch`` replaces it with the
pinned release, and it names the pin it was installed under, so a later pin
change refetches instead of keeping the stale local build.
"""

from __future__ import annotations

import hashlib
import io
import os
import shutil
import sys
import tarfile
import tempfile
import urllib.error
import urllib.request
from importlib import resources
from pathlib import Path

from . import web_ui_pin

ENV_OVERRIDE = "LOFT_UI_DIR"
_MARKER = ".loft_ui_version"
_SOURCE_MARKER_PREFIX = "source:"
_DOWNLOAD_TIMEOUT_S = 60


class WebUIError(RuntimeError):
    """Raised when the web UI cannot be located, downloaded, or verified."""


# --------------------------------------------------------------------- locations
def _packaged_dir() -> Path:
    return Path(str(resources.files("loft"))) / "web_ui"


def _user_cache_root() -> Path:
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local")
        return Path(base) / "loft-sim" / "cache"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Caches" / "loft-sim"
    base = os.environ.get("XDG_CACHE_HOME") or (Path.home() / ".cache")
    return Path(base) / "loft-sim"


def _cache_dir(version: str) -> Path:
    return _user_cache_root() / "web_ui" / version


# --------------------------------------------------------------------- inspection
def _is_present(directory: Path) -> bool:
    return (Path(directory) / "index.html").is_file()


def _installed_version(directory: Path) -> str | None:
    marker = Path(directory) / _MARKER
    if marker.is_file():
        return marker.read_text(encoding="utf-8").strip()
    return None


def source_build_marker(pin_version: str, label: str) -> str:
    """Return the marker for a local ``ui/`` build standing in for *pin_version*."""
    return f"{_SOURCE_MARKER_PREFIX}{pin_version}:{label}"


def parse_source_build_marker(marker: str | None) -> tuple[str, str] | None:
    """Return ``(pinned version, label)`` for a local-build marker, else ``None``."""
    if not marker or not marker.startswith(_SOURCE_MARKER_PREFIX):
        return None
    pin_version, _, label = marker[len(_SOURCE_MARKER_PREFIX) :].partition(":")
    return pin_version, label


def describe_install(marker: str | None) -> str:
    """Return a human-readable description of an install's version marker."""
    source = parse_source_build_marker(marker)
    if source is not None:
        pin_version, label = source
        return f"local build {label} from ui/ (installed in place of {pin_version})"
    return marker or "unknown"


def current_install() -> tuple[Path | None, str | None]:
    """Return the (directory, version) of the active UI install, if any."""
    override = os.environ.get(ENV_OVERRIDE)
    if override:
        path = Path(override).expanduser()
        return (path, _installed_version(path)) if _is_present(path) else (path, None)
    for candidate in (_packaged_dir(), _cache_dir(web_ui_pin.WEB_UI_VERSION)):
        if _is_present(candidate):
            return candidate, _installed_version(candidate)
    return None, None


# --------------------------------------------------------------------- resolution
def resolve_web_ui_dir(*, auto_fetch: bool = True, verbose: bool = True) -> Path:
    """Return a directory containing a built web UI, downloading it if needed."""
    override = os.environ.get(ENV_OVERRIDE)
    if override:
        path = Path(override).expanduser()
        if not _is_present(path):
            raise WebUIError(
                f"{ENV_OVERRIDE}={override!r} does not contain a built web UI "
                "(missing index.html)."
            )
        return path

    pin_version = web_ui_pin.WEB_UI_VERSION
    for candidate in (_packaged_dir(), _cache_dir(pin_version)):
        if _is_present(candidate):
            marker = _installed_version(candidate)
            if marker is None or marker == pin_version:
                return candidate
            source = parse_source_build_marker(marker)
            if source is not None and source[0] == pin_version:
                if verbose:
                    print(
                        f"Using the local web UI build {source[1]} at {candidate} "
                        f"(`loft-sim ui fetch` restores the pinned {pin_version}).",
                        file=sys.stderr,
                    )
                return candidate
            # A managed install of a different version, or a local build
            # installed under an earlier pin: fall through and refetch.

    if not auto_fetch:
        raise WebUIError(
            "Web UI assets are not installed. Run `loft-sim ui fetch`, or set "
            "LOFT_UI_DIR to a local build."
        )
    return ensure_web_ui(verbose=verbose)


# --------------------------------------------------------------------- fetching
def ensure_web_ui(
    *,
    version: str | None = None,
    sha256: str | None = None,
    dest: str | os.PathLike[str] | None = None,
    force: bool = False,
    verbose: bool = True,
) -> Path:
    """Download, verify, and extract the pinned UI build; idempotent by version."""
    version = version or web_ui_pin.WEB_UI_VERSION
    if sha256 is None and version == web_ui_pin.WEB_UI_VERSION:
        sha256 = web_ui_pin.WEB_UI_SHA256
    url = web_ui_pin.web_ui_url(version)
    target = Path(dest).expanduser() if dest is not None else _choose_writable_target(version)

    if not force and _is_present(target) and _installed_version(target) == version:
        if verbose:
            print(f"Web UI {version} already present at {target}.", file=sys.stderr)
        return target

    if verbose:
        print(f"Downloading LOFT-Sim web UI {version} from {url} ...", file=sys.stderr)
    data = _http_get(url)
    _verify(data, sha256, version, url)
    _extract(data, target, version)
    if verbose:
        print(f"Web UI {version} installed at {target}.", file=sys.stderr)
    return target


def install_local_build(
    build_dir: str | os.PathLike[str],
    *,
    label: str,
    dest: str | os.PathLike[str] | None = None,
) -> Path:
    """Copy a local UI build into the managed location in place of the pinned release.

    The copy is marked as a local build made under the current pin (see the
    module docstring), so it is served by ``loft-sim run`` until ``loft-sim ui
    fetch`` or a pin change replaces it, and it is never taken for a release.
    """
    build_dir = Path(build_dir).expanduser()
    if not _is_present(build_dir):
        raise WebUIError(f"{build_dir} does not contain a built web UI (missing index.html).")
    pin_version = web_ui_pin.WEB_UI_VERSION
    target = Path(dest).expanduser() if dest is not None else _choose_writable_target(pin_version)
    if build_dir.resolve() == target.resolve():
        raise WebUIError(f"{build_dir} is already the managed web UI location.")
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=".web_ui.tmp.", dir=target.parent))
    try:
        staged = tmp / "web_ui"
        shutil.copytree(build_dir, staged)
        _move_into_place(staged, target, source_build_marker(pin_version, label))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return target


def clear_web_ui() -> list[Path]:
    """Remove any downloaded UI installs. Returns the directories removed."""
    removed: list[Path] = []
    for directory in (_packaged_dir(), _cache_dir(web_ui_pin.WEB_UI_VERSION)):
        if directory.exists():
            shutil.rmtree(directory, ignore_errors=True)
            removed.append(directory)
    return removed


def _choose_writable_target(version: str) -> Path:
    packaged = _packaged_dir()
    if _is_writable(packaged.parent):
        return packaged
    return _cache_dir(version)


def _is_writable(directory: Path) -> bool:
    try:
        directory.mkdir(parents=True, exist_ok=True)
    except OSError:
        return False
    return os.access(directory, os.W_OK)


def _http_get(url: str) -> bytes:
    try:
        with urllib.request.urlopen(url, timeout=_DOWNLOAD_TIMEOUT_S) as response:  # noqa: S310
            return response.read()
    except (urllib.error.URLError, OSError) as exc:
        raise WebUIError(_offline_help(url, exc)) from exc


def _verify(data: bytes, sha256: str | None, version: str, url: str) -> None:
    if sha256:
        # Tolerate GitHub's "sha256:<hex>" digest form and surrounding whitespace.
        sha256 = sha256.strip().removeprefix("sha256:").strip()
    if not _checksum_pinned(sha256):
        if version != web_ui_pin.WEB_UI_VERSION:
            print(
                f"warning: no checksum available for UI version {version}; "
                "skipping integrity verification.",
                file=sys.stderr,
            )
            return
        raise WebUIError(
            f"No checksum is pinned for web UI {version}. After cutting the UI "
            f"release, set WEB_UI_SHA256 in loft/telemetry/web_ui_pin.py to the "
            f"published loft-ui-{version}.tar.gz SHA-256."
        )
    actual = hashlib.sha256(data).hexdigest()
    if actual.lower() != sha256.lower():  # type: ignore[union-attr]
        raise WebUIError(
            f"Checksum mismatch for {url}\n  expected {sha256}\n  got      {actual}"
        )


def _checksum_pinned(sha256: str | None) -> bool:
    return bool(sha256) and not sha256.startswith("<")  # type: ignore[union-attr]


def _extract(data: bytes, target: Path, version: str) -> None:
    target = Path(target)
    parent = target.parent
    parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=".web_ui.tmp.", dir=parent))
    try:
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
            _safe_extractall(tar, tmp)
        root = _locate_root(tmp)
        _move_into_place(root, target, version)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _move_into_place(staged: Path, target: Path, marker: str) -> None:
    (staged / _MARKER).write_text(marker, encoding="utf-8")
    if target.exists():
        shutil.rmtree(target)
    os.replace(staged, target)


def _safe_extractall(tar: tarfile.TarFile, dest: Path) -> None:
    try:
        tar.extractall(dest, filter="data")  # Python 3.12+: blocks path traversal
    except TypeError:  # pragma: no cover - older interpreters
        tar.extractall(dest)


def _locate_root(extracted: Path) -> Path:
    if (extracted / "index.html").is_file():
        return extracted
    entries = [p for p in extracted.iterdir() if not p.name.startswith(".")]
    if len(entries) == 1 and entries[0].is_dir() and (entries[0] / "index.html").is_file():
        return entries[0]
    raise WebUIError("Downloaded web UI archive does not contain index.html.")


def _offline_help(url: str, exc: BaseException) -> str:
    return (
        f"Could not download the web UI from {url}\n"
        f"  reason: {exc}\n"
        "Fixes:\n"
        "  - check your internet connection and retry; or\n"
        "  - on a connected machine run `loft-sim ui fetch`, then copy the\n"
        "    installed folder to this machine; or\n"
        "  - download the tarball manually, extract it, and point LOFT_UI_DIR at\n"
        "    the folder that contains index.html."
    )
