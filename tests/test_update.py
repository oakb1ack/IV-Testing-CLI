import hashlib
import io
import os
import signal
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
        self.home = Path(tmp.name)
        root = self.home / ".local/share/iv"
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

    def test_bootstrap_preserves_newer_version_and_repairs_missing_launcher(self):
        updater.run()
        active = updater.CURRENT.resolve()
        self.bin.unlink()
        self.number = "0.8.0"
        updater.run()
        self.assertEqual(self.installed(), "iv 0.9.0")
        self.assertEqual(updater.CURRENT.resolve(), active)

    def test_launcher_appears_during_download(self):
        def download(url, *args):
            if url.endswith(".zip"):
                self.bin.write_text("unrelated")
            return self.download(url, *args)
        self.requests.side_effect = download
        with self.assertRaisesRegex(SystemExit, "Move existing"):
            updater.run()
        self.assertEqual(self.bin.read_text(), "unrelated")
        self.assertFalse(updater.CURRENT.is_symlink())

    def test_launcher_failure_restores_current(self):
        updater.run()
        active = updater.CURRENT.resolve()
        self.number = "1.0.0"
        with patch.object(updater, "link_command", side_effect=PermissionError("denied")), \
                patch("builtins.input", return_value="y"), self.assertRaisesRegex(SystemExit, "denied"):
            updater.run()
        self.assertEqual(updater.CURRENT.resolve(), active)
        self.assertEqual(self.installed(), "iv 0.9.0")

    def test_foreign_rollback_target_is_rejected(self):
        updater.run()
        (updater.CURRENT / "previous").symlink_to(SRC)
        with patch.object(updater, "verify") as verify, self.assertRaisesRegex(SystemExit, "Unexpected"):
            updater.run(restore=True)
        verify.assert_not_called()

    def test_cache_symlink_never_changes_target(self):
        updater.run()
        victim = self.bin.parent / "victim"
        victim.write_text("original")
        updater.CACHE.symlink_to(victim)
        with patch.object(updater, "__file__", str(updater.CURRENT / "iv_update.py")), \
                patch("sys.stderr.isatty", return_value=True), patch.object(subprocess, "Popen") as spawn, \
                patch.dict("os.environ", IV_NO_UPDATE_CHECK=""):
            updater.notify("0.9.0")
            spawn.assert_not_called()
        updater.write_cache("1.0.0")
        self.assertEqual(victim.read_text(), "original")
        self.assertFalse(updater.CACHE.is_symlink())

    def test_broken_packaged_updater_is_rejected(self):
        updater.run()
        data = io.BytesIO()
        with ZipFile(data, "w") as archive:
            for name in updater.FILES:
                archive.writestr(name, {"VERSION": b"1.0.0", "iv_update.py": b"syntax error"}.get(
                    name, (SRC / name).read_bytes()))
        self.requests.side_effect = [hashlib.sha256(data.getvalue()).hexdigest().encode(), data.getvalue()]
        with self.assertRaisesRegex(ValueError, "verification"):
            updater.install("1.0.0")
        self.assertEqual(self.installed(), "iv 0.9.0")

    def test_rollback_with_broken_active_updater(self):
        updater.run()
        self.number = "1.0.0"
        with patch("builtins.input", return_value="y"):
            updater.run()
        (updater.CURRENT / "iv_update.py").unlink()
        recovery = updater.CURRENT / "previous/iv_update.py"
        result = subprocess.run([sys.executable, recovery, "--rollback"],
                                env=dict(os.environ, HOME=str(self.home)),
                                text=True, capture_output=True, timeout=5, check=True)
        self.assertIn("Restored iv 0.9.0", result.stdout)
        self.assertEqual(self.installed(), "iv 0.9.0")

    def test_competing_process_is_refused(self):
        with tempfile.TemporaryDirectory() as home, patch.dict("os.environ", HOME=home):
            with patch.object(updater, "ROOT", Path(home) / ".local/share/iv"), updater.installation_lock():
                result = subprocess.run([sys.executable, SRC / "iv_update.py", "--rollback"],
                                        text=True, capture_output=True, timeout=5)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("Another iv installation", result.stderr)

    def test_noncanonical_versions(self):
        for number in ("01.2.3", "0.02.3", "0.1.03", "1.0", "1.0.0-beta"):
            with self.subTest(number=number), self.assertRaises(ValueError):
                updater.version(number)

    def test_unexpected_archive_member_is_rejected(self):
        data = io.BytesIO(self.download("iv.zip"))
        with ZipFile(data, "a") as archive:
            archive.writestr("../extra", b"unexpected")
        self.requests.side_effect = [hashlib.sha256(data.getvalue()).hexdigest().encode(), data.getvalue()]
        with self.assertRaisesRegex(ValueError, "Unexpected release contents"):
            updater.install(self.number)
        self.assertFalse(updater.CURRENT.is_symlink())

    def test_stale_update_cannot_replace_active_install(self):
        updater.run()
        with patch.object(updater, "__file__", str(updater.CURRENT / "iv_update.py")), \
                self.assertRaisesRegex(SystemExit, "stale command"):
            updater.run("0.8.0")
        self.assertEqual(self.installed(), "iv 0.9.0")

    def test_opt_out_skips_cache(self):
        with patch.dict(os.environ, IV_NO_UPDATE_CHECK="1"), \
                patch("sys.stderr.isatty", return_value=True), patch.object(updater, "check_cache") as check:
            updater.notify("0.9.0")
            check.assert_not_called()


class DownloadTests(unittest.TestCase):
    def test_deadline_aborts_request_and_restores_handler(self):
        previous = signal.getsignal(signal.SIGALRM)

        def stalled(url, timeout):
            signal.raise_signal(signal.SIGALRM)

        with patch.object(updater, "urlopen", stalled), self.assertRaisesRegex(ValueError, "deadline"):
            updater.download("https://example.invalid")
        self.assertEqual(signal.getsignal(signal.SIGALRM), previous)
        self.assertEqual(signal.alarm(0), 0)

    def test_oversized_response(self):
        with patch.object(updater, "urlopen", return_value=io.BytesIO(b"12345")), \
                self.assertRaisesRegex(ValueError, "size limit"):
            updater.download("https://example.invalid", 4)
