"""Pinned web UI release the simulator fetches at runtime.

The browser UI's source lives in the ``ui/`` folder of this repository. Its
version is tracked *independently* of the loft-sim package: a UI release is cut
by pushing a ``ui-vX.Y.Z`` tag, which builds ``ui/`` and attaches
``loft-ui-vX.Y.Z.tar.gz`` and its ``.sha256`` to that tag's GitHub Release
(``.github/workflows/ui-release.yml``). Plain ``v*`` tags stay reserved for
loft-sim package releases.

To adopt a new UI build, change two constants below together:
``WEB_UI_VERSION`` to the released version (``vX.Y.Z``, without the ``ui-``
tag prefix) and ``WEB_UI_SHA256`` to the value in the published
``loft-ui-vX.Y.Z.tar.gz.sha256`` asset. Without a checksum the fetcher refuses to install rather than trust unverified bytes.
"""

from __future__ import annotations

WEB_UI_REPO = "michigan-traffic-lab/LOFT-Sim"

# UI release version, ``vX.Y.Z``. Also the version part of the asset name.
WEB_UI_VERSION = "v0.10.1"

# SHA-256 of loft-ui-<version>.tar.gz, from the release's .sha256 asset.
WEB_UI_SHA256 = "e0135a548942318ccd972758b8e823a49b2d38b4d60159da0db16a5d2919eba0"

# A UI release is tagged ui-<version> (ui-v0.10.1).
_TAG_PREFIX = "ui-"

_URL_TEMPLATE = "https://github.com/{repo}/releases/download/{tag}/loft-ui-{version}.tar.gz"


def web_ui_release_tag(version: str = WEB_UI_VERSION) -> str:
    """Return the git tag of the GitHub Release that carries *version*."""
    return f"{_TAG_PREFIX}{version}"


def web_ui_url(version: str = WEB_UI_VERSION, repo: str | None = None) -> str:
    """Return the GitHub release-asset URL for a given UI version.

    The asset is ``loft-ui-<version>.tar.gz`` on the release tagged
    ``ui-<version>``.
    """
    repo = repo or WEB_UI_REPO
    return _URL_TEMPLATE.format(
        repo=repo, tag=web_ui_release_tag(version), version=version
    )
