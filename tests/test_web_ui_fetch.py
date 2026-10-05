import hashlib
import io
import os
import shutil
import tarfile
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from loft.telemetry import fetch, web_ui_pin


def _make_tarball(files: dict[str, str]) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for name, content in files.items():
            data = content.encode("utf-8")
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


class WebUIFetchTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.dest = self.tmp / "web_ui"
        self.tarball = _make_tarball(
            {"index.html": "<html>ui</html>", "assets/index.js": "//js"}
        )
        self.sha = hashlib.sha256(self.tarball).hexdigest()
        self._orig_http_get = fetch._http_get
        fetch._http_get = lambda url: self.tarball
        os.environ.pop(fetch.ENV_OVERRIDE, None)

    def tearDown(self):
        fetch._http_get = self._orig_http_get
        shutil.rmtree(self.tmp, ignore_errors=True)
        os.environ.pop(fetch.ENV_OVERRIDE, None)

    def test_fetch_extracts_and_marks_version(self):
        path = fetch.ensure_web_ui(
            version="v9.9.9", sha256=self.sha, dest=self.dest, verbose=False
        )
        self.assertTrue((path / "index.html").is_file())
        self.assertTrue((path / "assets" / "index.js").is_file())
        self.assertEqual(fetch._installed_version(path), "v9.9.9")

    def test_idempotent_second_call_skips_download(self):
        fetch.ensure_web_ui(version="v9.9.9", sha256=self.sha, dest=self.dest, verbose=False)
        calls: list[str] = []
        fetch._http_get = lambda url: (calls.append(url), self.tarball)[1]
        fetch.ensure_web_ui(version="v9.9.9", sha256=self.sha, dest=self.dest, verbose=False)
        self.assertEqual(calls, [])

    def test_force_redownloads(self):
        fetch.ensure_web_ui(version="v9.9.9", sha256=self.sha, dest=self.dest, verbose=False)
        calls: list[str] = []
        fetch._http_get = lambda url: (calls.append(url), self.tarball)[1]
        fetch.ensure_web_ui(
            version="v9.9.9", sha256=self.sha, dest=self.dest, force=True, verbose=False
        )
        self.assertEqual(len(calls), 1)

    def test_checksum_mismatch_raises_and_leaves_no_install(self):
        with self.assertRaises(fetch.WebUIError):
            fetch.ensure_web_ui(
                version="v9.9.9", sha256="deadbeef", dest=self.dest, verbose=False
            )
        self.assertFalse(self.dest.exists())

    def test_unpinned_checksum_for_pinned_version_raises(self):
        # Default pin ships an empty SHA; the pinned version must refuse to install.
        fetch._http_get = lambda url: self.tarball
        with self.assertRaises(fetch.WebUIError):
            fetch.ensure_web_ui(sha256="", dest=self.dest, verbose=False)

    def test_offline_failure_is_actionable(self):
        fetch._http_get = self._orig_http_get  # exercise the real network path

        def raise_url(*args, **kwargs):
            raise urllib.error.URLError("no network")

        orig_urlopen = urllib.request.urlopen
        urllib.request.urlopen = raise_url
        try:
            with self.assertRaises(fetch.WebUIError) as ctx:
                fetch.ensure_web_ui(
                    version="v9.9.9", sha256=self.sha, dest=self.dest, verbose=False
                )
        finally:
            urllib.request.urlopen = orig_urlopen
        message = str(ctx.exception)
        self.assertIn("ui fetch", message)
        self.assertIn("LOFT_UI_DIR", message)

    def test_env_override_resolves_to_local_build(self):
        build = self.tmp / "local"
        build.mkdir()
        (build / "index.html").write_text("<html>ui</html>", encoding="utf-8")
        os.environ[fetch.ENV_OVERRIDE] = str(build)
        self.assertEqual(fetch.resolve_web_ui_dir(verbose=False), build)

    def test_env_override_without_index_raises(self):
        os.environ[fetch.ENV_OVERRIDE] = str(self.tmp / "missing")
        with self.assertRaises(fetch.WebUIError):
            fetch.resolve_web_ui_dir(verbose=False)

    def test_downloads_from_the_pin_module_url(self):
        calls: list[str] = []
        fetch._http_get = lambda url: (calls.append(url), self.tarball)[1]
        fetch.ensure_web_ui(version="v9.9.9", sha256=self.sha, dest=self.dest, verbose=False)
        self.assertEqual(calls, [web_ui_pin.web_ui_url("v9.9.9")])


class WebUIReleaseUrlTest(unittest.TestCase):
    def test_current_pin_is_the_published_v0_10_0_asset(self):
        # Must stay byte-identical to the asset loft-sim has been downloading. When
        # the pin moves to a ui-v* release of this repository, update it here too.
        self.assertEqual(
            web_ui_pin.web_ui_url(),
            "https://github.com/zihaooo/LOFT-Sim-UI/releases/download/v0.10.0/loft-ui-v0.10.0.tar.gz",
        )

    def test_legacy_repository_tags_releases_with_the_bare_version(self):
        self.assertEqual(
            web_ui_pin.web_ui_url("v0.9.12", repo="zihaooo/LOFT-Sim-UI"),
            "https://github.com/zihaooo/LOFT-Sim-UI/releases/download/v0.9.12/loft-ui-v0.9.12.tar.gz",
        )

    def test_releases_from_this_repository_use_ui_prefixed_tags(self):
        # .github/workflows/ui-release.yml attaches loft-ui-vX.Y.Z.tar.gz to tag ui-vX.Y.Z.
        self.assertEqual(
            web_ui_pin.web_ui_url("v0.11.0", repo="michigan-traffic-lab/LOFT-Sim"),
            "https://github.com/michigan-traffic-lab/LOFT-Sim/releases/download/"
            "ui-v0.11.0/loft-ui-v0.11.0.tar.gz",
        )
        self.assertEqual(
            web_ui_pin.web_ui_release_tag("v0.11.0", repo="michigan-traffic-lab/LOFT-Sim"),
            "ui-v0.11.0",
        )


class LocalBuildInstallTest(unittest.TestCase):
    """`loft-sim ui build --install`: a local build stands in for the pin, never as it."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.packaged = self.tmp / "pkg" / "web_ui"
        self.build = self.tmp / "ui" / "dist"
        self.build.mkdir(parents=True)
        (self.build / "index.html").write_text("<html>local</html>", encoding="utf-8")
        self.tarball = _make_tarball({"index.html": "<html>release</html>"})
        self.sha = hashlib.sha256(self.tarball).hexdigest()
        self.downloads: list[str] = []
        self._saved = (
            fetch._packaged_dir,
            fetch._user_cache_root,
            fetch._http_get,
            web_ui_pin.WEB_UI_VERSION,
            web_ui_pin.WEB_UI_SHA256,
        )
        fetch._packaged_dir = lambda: self.packaged
        fetch._user_cache_root = lambda: self.tmp / "cache"
        fetch._http_get = lambda url: (self.downloads.append(url), self.tarball)[1]
        os.environ.pop(fetch.ENV_OVERRIDE, None)

    def tearDown(self):
        (
            fetch._packaged_dir,
            fetch._user_cache_root,
            fetch._http_get,
            web_ui_pin.WEB_UI_VERSION,
            web_ui_pin.WEB_UI_SHA256,
        ) = self._saved
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _install(self):
        return fetch.install_local_build(self.build, label="v1.2.3+gabc1234")

    def test_install_marks_a_local_build_for_the_current_pin(self):
        target = self._install()
        self.assertEqual(target, self.packaged)
        self.assertEqual((target / "index.html").read_text(encoding="utf-8"), "<html>local</html>")
        marker = fetch._installed_version(target)
        self.assertNotEqual(marker, web_ui_pin.WEB_UI_VERSION)
        self.assertEqual(
            fetch.parse_source_build_marker(marker),
            (web_ui_pin.WEB_UI_VERSION, "v1.2.3+gabc1234"),
        )

    def test_resolve_serves_the_local_build_without_downloading(self):
        self._install()
        self.assertEqual(fetch.resolve_web_ui_dir(verbose=False), self.packaged)
        self.assertEqual(self.downloads, [])

    def test_fetch_replaces_the_local_build_with_the_pinned_release(self):
        self._install()
        path = fetch.ensure_web_ui(sha256=self.sha, verbose=False)
        self.assertEqual(path, self.packaged)
        self.assertEqual(len(self.downloads), 1)
        self.assertEqual(fetch._installed_version(path), web_ui_pin.WEB_UI_VERSION)
        self.assertEqual((path / "index.html").read_text(encoding="utf-8"), "<html>release</html>")

    def test_pin_change_refetches_over_a_local_build(self):
        self._install()
        web_ui_pin.WEB_UI_VERSION = "v9.9.9"
        web_ui_pin.WEB_UI_SHA256 = self.sha
        path = fetch.resolve_web_ui_dir(verbose=False)
        self.assertEqual(path, self.packaged)
        self.assertEqual(self.downloads, [web_ui_pin.web_ui_url("v9.9.9")])
        self.assertEqual(fetch._installed_version(path), "v9.9.9")

    def test_install_requires_a_built_ui(self):
        with self.assertRaises(fetch.WebUIError):
            fetch.install_local_build(self.tmp / "empty", label="x")
        self.assertFalse(self.packaged.exists())

    def test_status_describes_each_kind_of_install(self):
        self.assertEqual(fetch.describe_install("v0.10.0"), "v0.10.0")
        self.assertEqual(fetch.describe_install(None), "unknown")
        description = fetch.describe_install(
            fetch.source_build_marker("v0.10.0", "v1.2.3+gabc1234")
        )
        self.assertIn("local build v1.2.3+gabc1234", description)
        self.assertIn("v0.10.0", description)


if __name__ == "__main__":
    unittest.main()
