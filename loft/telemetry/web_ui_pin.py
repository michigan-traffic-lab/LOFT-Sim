"""Pinned web UI release the simulator fetches at runtime.

The browser UI is built and released from the separate LOFT-Sim-UI repository
(https://github.com/zihaooo/LOFT-Sim-UI). Its version is tracked
*independently* of LOFT-Sim: to adopt a new UI build, bump the constants below.

After cutting a UI release, copy the value from the published
``loft-ui-<version>.tar.gz.sha256`` asset into ``WEB_UI_SHA256``. Until that is
filled, the fetcher refuses to install rather than trust unverified bytes.
"""

from __future__ import annotations

WEB_UI_REPO = "zihaooo/LOFT-Sim-UI"

# Independent UI release version — the git tag of the LOFT-Sim-UI release.
WEB_UI_VERSION = "v0.9.11"

# SHA-256 of loft-ui-<version>.tar.gz. Empty until the first release is cut.
WEB_UI_SHA256 = "2115188db2f1f950a2cf9d154cfd8bae6f9f827bd5ac1f5e16d6147e226a2083"

_URL_TEMPLATE = "https://github.com/{repo}/releases/download/{version}/loft-ui-{version}.tar.gz"


def web_ui_url(version: str = WEB_UI_VERSION) -> str:
    """Return the GitHub release-asset URL for a given UI version."""
    return _URL_TEMPLATE.format(repo=WEB_UI_REPO, version=version)
