import hashlib
import io
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile, ZipInfo

SRC = Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(SRC))
import iv_update as updater


class UpdateTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name) / "share/iv"
        self.bin = Path(tmp.name) / "bin/iv"
        self.bin.parent.mkdir()
        paths = patch.multiple(updater, ROOT=root, CURRENT=root / "current",
                               BIN=self.bin, CACHE=root / "latest")
        paths.start()
        self.addCleanup(paths.stop)
        network = patch.object(updater, "download", side_effect=self.download)
        self.requests = network.start()
        self.addCleanup(network.stop)
        self.number = "0.9.0"
        self.bad = False

    def download(self, url, *args):
        if url.endswith("/latest"):
            return '{"tag_name":"v' + self.number + '"}'
        data = io.BytesIO()
        with ZipFile(data, "w") as archive:
            for name in updater.FILES:
                archive.writestr(ZipInfo(name), self.number if name == "VERSION" else (SRC / name).read_bytes())
        if url.endswith(".sha256"):
            return b"bad" if self.bad else hashlib.sha256(data.getvalue()).hexdigest().encode()
        return data.getvalue()

    def installed(self):
        return subprocess.check_output([self.bin, "--version"], text=True).strip()

    def test_migration_update_and_offline_rollback(self):
        self.bin.symlink_to(SRC / "iv")
        updater.run()
        self.assertEqual(self.installed(), "iv 0.9.0")
        self.assertTrue((SRC / "iv").is_file())
        self.number = "0.10.0"
        updater.run("0.9.0", check=True)
        self.assertEqual(self.installed(), "iv 0.9.0")
        with patch.object(updater, "__file__", str(updater.CURRENT / "iv_update.py")):
            with patch("builtins.input", return_value="n"):
                updater.run("0.9.0")
            self.assertEqual(self.installed(), "iv 0.9.0")
            with patch("builtins.input", return_value="y"):
                updater.run("0.9.0")
            self.assertEqual(self.installed(), "iv 0.10.0")
            self.requests.reset_mock()
            updater.run("0.10.0", restore=True)
            self.requests.assert_not_called()
            self.assertEqual(self.installed(), "iv 0.9.0")

    def test_failed_updates_preserve_install(self):
        updater.run()
        self.bad = True
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            updater.install("1.0.0")
        self.bad = False
        with self.assertRaisesRegex(ValueError, "does not match"):
            updater.install("1.0.0")
        self.assertEqual(self.installed(), "iv 0.9.0")

    def test_existing_file(self):
        self.bin.write_text("other command")
        with self.assertRaises(SystemExit):
            updater.run()
        self.assertEqual(self.bin.read_text(), "other command")

    def test_notification_cache(self):
        updater.run()
        with patch.object(updater, "__file__", str(updater.CURRENT / "iv_update.py")), \
                patch("sys.stderr", new_callable=io.StringIO) as stderr, \
                patch.object(subprocess, "Popen") as spawn, \
                patch.dict("os.environ", IV_NO_UPDATE_CHECK=""):
            stderr.isatty = lambda: True
            updater.notify("0.9.0")
            updater.CACHE.write_text("0.10.0")
            updater.notify("0.9.0")
            spawn.assert_called_once()
            self.assertIn("iv update", stderr.getvalue())
