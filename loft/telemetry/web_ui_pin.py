"""Pinned web UI release the simulator fetches at runtime.

The browser UI's source lives in the ``ui/`` folder of this repository. Its
version is tracked *independently* of the loft-sim package: a UI release is cut
by pushing a ``ui-vX.Y.Z`` tag, which builds ``ui/`` and attaches
``loft-ui-vX.Y.Z.tar.gz`` and its ``.sha256`` to that tag's GitHub Release
(``.github/workflows/ui-release.yml``). Plain ``v*`` tags stay reserved for
loft-sim package releases.

The pin is still on the release the UI was last published from, in the
original standalone repository (``zihaooo/LOFT-Sim-UI``, tagged with the bare
version). Its source is the v0.10.0 tag imported into ``ui/``.

The first release built from this repository is ``ui-v0.10.1``
(``loft-ui-v0.10.1.tar.gz``, SHA-256
``e0135a548942318ccd972758b8e823a49b2d38b4d60159da0db16a5d2919eba0``). Pin it
when this repository is public: the release files of a private repository
cannot be downloaded without signing in, so pinning it earlier would stop the
viewer download for every user.

To adopt a new UI build, change the three constants below together:
``WEB_UI_REPO`` to this repository, ``WEB_UI_VERSION`` to the released version
(``vX.Y.Z``, without the ``ui-`` tag prefix), and ``WEB_UI_SHA256`` to the value
in the published ``loft-ui-vX.Y.Z.tar.gz.sha256`` asset. Without a checksum the
fetcher refuses to install rather than trust unverified bytes.
"""

from __future__ import annotations

WEB_UI_REPO = "zihaooo/LOFT-Sim-UI"

# UI release version, ``vX.Y.Z``. Also the version part of the asset name.
WEB_UI_VERSION = "v0.10.0"

# SHA-256 of loft-ui-<version>.tar.gz, from the release's .sha256 asset.
WEB_UI_SHA256 = "3346397006ad22c98585a04c49b68ee4028a868a3bcade4d46667d6add95923c"

# The standalone repository the UI was released from before its source moved
# into ui/. Its release tags are the bare version (v0.10.0); releases cut from
# this repository are tagged ui-<version> (ui-v0.11.0) instead.
LEGACY_WEB_UI_REPO = "zihaooo/LOFT-Sim-UI"
_TAG_PREFIX = "ui-"

_URL_TEMPLATE = "https://github.com/{repo}/releases/download/{tag}/loft-ui-{version}.tar.gz"


def web_ui_release_tag(version: str = WEB_UI_VERSION, repo: str | None = None) -> str:
    """Return the git tag of the GitHub Release that carries *version*."""
    repo = repo or WEB_UI_REPO
    if repo.lower() == LEGACY_WEB_UI_REPO.lower():
        return version
    return f"{_TAG_PREFIX}{version}"


def web_ui_url(version: str = WEB_UI_VERSION, repo: str | None = None) -> str:
    """Return the GitHub release-asset URL for a given UI version.

    The asset is always ``loft-ui-<version>.tar.gz``; only the release tag it
    hangs off differs between the legacy repository and this one.
    """
    repo = repo or WEB_UI_REPO
    return _URL_TEMPLATE.format(
        repo=repo, tag=web_ui_release_tag(version, repo), version=version
    )
