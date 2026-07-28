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

from loft.telemetry import fetch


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


if __name__ == "__main__":
    unittest.main()
