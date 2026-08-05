"""LOFT-Sim — Low-altitude Fast-time Traffic Simulator package."""

# A released package must be able to say which build it is. An earlier session
# spent real time diagnosing a stale editable install that silently shadowed
# this checkout, and `loft.__version__` not existing was part of why that took
# so long. Read from the installed distribution metadata when there is one, so
# this cannot drift from `pyproject.toml`; fall back to the source-tree value
# when running from a clone with nothing installed.
try:  # pragma: no cover - trivial packaging glue
    from importlib.metadata import PackageNotFoundError, version as _dist_version

    try:
        __version__ = _dist_version("loft-sim")
    except PackageNotFoundError:
        __version__ = "1.0.0rc1+source"
except ImportError:  # pragma: no cover
    __version__ = "1.0.0rc1+source"

__all__ = ["__version__"]
