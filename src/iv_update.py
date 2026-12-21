"""GitHub release installer. Also runs standalone for initial installation."""
from contextlib import contextmanager, suppress
import fcntl
import hashlib
from http.client import HTTPException
import io
import json
import os
from pathlib import Path
import re
import signal
import stat
import subprocess
import sys
import tempfile
import time
from urllib.error import HTTPError, URLError
from urllib.request import urlopen
from zipfile import BadZipFile, ZipFile

REPO = "oakb1ack/IV-Testing-CLI"
ROOT = Path.home() / ".local/share/iv"
CURRENT = ROOT / "current"
BIN = Path.home() / ".local/bin/iv"
CACHE = ROOT / "latest"
FILES = ("iv", "iv_plot.py", "iv_fit.py", "iv_update.py", "VERSION")
ERRORS = (OSError, HTTPException, ValueError, BadZipFile, RuntimeError,
          subprocess.SubprocessError, EOFError)


def version(value):
    component = r"(?:0|[1-9][0-9]*)"
    if not isinstance(value, str) or not re.fullmatch(rf"{component}\.{component}\.{component}", value):
        raise ValueError("Expected a stable version (X.Y.Z)")
    return tuple(map(int, value.split(".")))


def download(url, limit=2_000_000):
    # Bound the entire request, including redirects and slow trickle responses.
    def expired(*_):
        raise TimeoutError("Download deadline exceeded")

    previous = signal.signal(signal.SIGALRM, expired)
    signal.alarm(30)
    try:
        with urlopen(url, timeout=8) as response:
            data = response.read(limit + 1)
    except HTTPError as error:
        if error.code == 404:
            raise ValueError("No stable release or required release asset found on GitHub") from error
        if error.code in (403, 429):
            raise ValueError("GitHub denied the request or rate limited it. Retry later.") from error
        raise
    except (TimeoutError, URLError) as error:
        raise ValueError(f"GitHub download failed ({error}). Check your connection and retry.") from error
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, previous)
    if len(data) > limit:
        raise ValueError("Download exceeds size limit")
    return data


def latest():
    release = json.loads(download(f"https://api.github.com/repos/{REPO}/releases/latest"))
    if not isinstance(release, dict) or release.get("draft") or release.get("prerelease"):
        raise ValueError("Invalid stable release")
    tag = release.get("tag_name")
    if not isinstance(tag, str) or not tag.startswith("v"):
        raise ValueError("Missing release tag")
    version(tag[1:])
    return tag[1:], str(release.get("body") or "")


def write_cache(value):
    if ROOT.is_symlink():
        return
    with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
        staged = Path(tmp) / "latest"
        staged.write_text(value)
        staged.replace(CACHE)


def notify(installed):
    try:
        if (not sys.stderr.isatty() or os.getenv("IV_NO_UPDATE_CHECK") or
                ROOT.is_symlink() or Path(__file__).resolve().parent != CURRENT.resolve()):
            return
        with installation_lock():
            check_cache(installed)
    except ERRORS:
        pass


def check_cache(installed):
    try:
        info = CACHE.lstat()
    except FileNotFoundError:
        info = None
    if info:
        if not stat.S_ISREG(info.st_mode) or info.st_size > 128:
            return
        if 0 <= time.time() - info.st_mtime < 86400:
            fd = os.open(CACHE, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd) as cache:
                available = cache.read(129).strip()
            if available and version(available) > version(installed):
                print(f"iv {available} available. Run 'iv update'.", file=sys.stderr)
            return
    write_cache("")  # Rate-limit failed requests too.
    subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "--refresh"],
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, start_new_session=True)


def verify(folder, expected):
    version(expected)
    try:
        result = subprocess.run([str(folder / "iv"), "--version"],
                                capture_output=True, text=True, timeout=10, check=True)
        subprocess.run([sys.executable, "-I", "-c",
                        "import sys; sys.path.insert(0, sys.argv[1]); "
                        "from iv_update import notify, run; "
                        "sys.exit(not (callable(notify) and callable(run)))", str(folder)],
                       capture_output=True, timeout=10, check=True)
    except subprocess.SubprocessError as error:
        raise ValueError("Release failed launcher or updater verification") from error
    if result.stdout.strip() != f"iv {expected}":
        raise ValueError("Installed version does not match release")


def switch(link, target):
    with tempfile.TemporaryDirectory(dir=link.parent) as tmp:
        staged = Path(tmp) / "link"
        staged.symlink_to(target)
        staged.replace(link)


@contextmanager
def installation_lock():
    ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
    if ROOT.is_symlink() or (ROOT / "versions").is_symlink():
        raise ValueError("Unexpected symlink in installation directories")
    fd = os.open(ROOT / "lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise ValueError("Another iv installation or update is running. Retry later.") from error
        yield
    finally:
        os.close(fd)


def managed(link, *, validate_files=True):
    if not link.is_symlink():
        raise ValueError(f"Expected a managed installation link at {link}")
    folder = link.resolve(strict=True)
    if folder.parent != (ROOT / "versions").resolve(strict=True) or not folder.is_dir():
        raise ValueError(f"Unexpected installation target at {link}")
    if not validate_files:
        return folder
    for name in FILES:
        if not stat.S_ISREG((folder / name).lstat().st_mode):
            raise ValueError(f"Invalid installation file: {name}")
    return folder


def launcher():
    if BIN.is_symlink():
        target = BIN.readlink()
        if target == CURRENT / "iv":
            return target
        source = Path(__file__).resolve()
        if (source.parent.name == "src" and BIN.resolve(strict=True) == source.with_name("iv")
                and all(source.with_name(name).is_file() for name in FILES)):
            return target
        raise ValueError(f"Unrelated symlink at {BIN}")
    if BIN.exists():
        raise ValueError(f"Move existing {BIN} before installing")
    return None


def link_command(original):
    if launcher() != original:
        raise ValueError(f"{BIN} changed during installation. Retry.")
    if original is None:
        BIN.symlink_to(CURRENT / "iv")  # Fails if another command appeared.
    elif original != CURRENT / "iv":
        # Preserve anything swapped in after validation. Never replace a new command.
        backup = Path(tempfile.mkdtemp(prefix=".iv-migration-", dir=BIN.parent)) / "iv"
        BIN.rename(backup)
        try:
            if not backup.is_symlink() or backup.readlink() != original:
                raise ValueError("Launcher changed during migration")
            BIN.symlink_to(CURRENT / "iv")
        except (OSError, ValueError, KeyboardInterrupt) as error:
            try:
                os.link(backup, BIN, follow_symlinks=False)
            except OSError:
                raise ValueError(f"Migration failed. Original command saved at {backup}") from error
            backup.unlink()
            backup.parent.rmdir()
            raise
        # A cleanup failure must not undo a successfully installed launcher.
        with suppress(OSError):
            backup.unlink()
            backup.parent.rmdir()


def install(number, *, active=None, bootstrap=False, original=None):
    version(number)
    url = f"https://github.com/{REPO}/releases/download/v{number}/iv.zip"
    digest = download(url + ".sha256", 512).decode().strip()
    data = download(url)
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError("SHA-256 mismatch")
    versions = ROOT / "versions"
    versions.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=versions) as tmp:
        staging = Path(tmp) / "app"
        staging.mkdir()
        with ZipFile(io.BytesIO(data)) as archive:
            if sorted(archive.namelist()) != sorted(FILES):
                raise ValueError("Unexpected release contents")
            for name in FILES:
                if archive.getinfo(name).file_size > 2_000_000:
                    raise ValueError("Oversized release file")
                (staging / name).write_bytes(archive.read(name))
        (staging / "iv").chmod(0o755)
        verify(staging, number)
        if active:
            (staging / "previous").symlink_to(active)
        if bootstrap and launcher() != original:
            raise ValueError(f"{BIN} changed during installation. Retry.")
        destination = versions / f"{number}-{Path(tmp).name}"
        staging.rename(destination)
        switch(CURRENT, destination)
        if bootstrap:
            try:
                link_command(original)
            except (OSError, ValueError, RuntimeError, KeyboardInterrupt):
                if active:
                    switch(CURRENT, active)
                else:
                    CURRENT.unlink()
                raise


def rollback(active):
    previous = active / "previous" if active else None
    if not previous or not previous.is_symlink():
        raise ValueError("No previous installation available")
    folder = managed(previous)
    number = (folder / "VERSION").read_text().strip()
    verify(folder, number)
    switch(CURRENT, folder)
    print(f"Restored iv {number}")


def update(installed, check, restore):
    bootstrap = installed is None
    original = None
    active = None
    if not check:
        if CURRENT.is_symlink() or CURRENT.exists():
            active = managed(CURRENT, validate_files=not restore)
        if not bootstrap and (
            Path(__file__).resolve().parent != active or
            (active / "VERSION").read_text().strip() != installed
        ):
            raise ValueError("Source checkout or stale command. Use ./install.sh or retry with current iv.")
        if restore:
            rollback(active)
            return
        if bootstrap:
            BIN.parent.mkdir(parents=True, exist_ok=True)
            original = launcher()
            if active:
                installed = (active / "VERSION").read_text().strip()
                verify(active, installed)

    number, notes = latest()
    if installed:
        print(f"Installed {installed}  Latest stable {number}")
        if version(number) <= version(installed):
            if bootstrap:
                link_command(original)
            print("No update available.")
            return
        print("".join(c for c in notes if c.isprintable() or c == "\n"))
        if check or input("Install update? [y/N] ").strip().lower() not in ("y", "yes"):
            return
    install(number, active=active, bootstrap=bootstrap, original=original)
    if bootstrap:
        print(f"Ensure {BIN.parent} comes first on PATH.")
    print(f"Installed iv {number}")


def run(installed=None, check=False, restore=False):
    try:
        if sys.version_info < (3, 10):
            raise ValueError("Python 3.10+ required")
        if check:
            update(installed, check, restore)
        else:
            with installation_lock():
                update(installed, check, restore)
    except ERRORS as error:
        raise SystemExit(f"iv update: {error or 'cancelled'}") from error


if __name__ == "__main__":
    if sys.argv[1:] == ["--refresh"]:
        write_cache(latest()[0])
    elif sys.argv[1:] == ["--rollback"]:
        run(restore=True)
    elif sys.argv[1:]:
        raise SystemExit("Usage: python3 iv_update.py [--rollback]")
    else:
        run()
