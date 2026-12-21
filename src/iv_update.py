"""GitHub release installer. Also runs standalone for initial installation."""
import hashlib
from http.client import HTTPException
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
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
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", value):
        raise ValueError("Expected a stable version (X.Y.Z)")
    return tuple(map(int, value.split(".")))


def download(url, limit=2_000_000):
    with urlopen(url, timeout=8) as response:
        data = response.read(limit + 1)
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


def notify(installed):
    if (not sys.stderr.isatty() or os.getenv("IV_NO_UPDATE_CHECK") or
            Path(__file__).resolve().parent != CURRENT.resolve()):
        return
    try:
        if CACHE.exists() and 0 <= time.time() - CACHE.stat().st_mtime < 86400:
            available = CACHE.read_text().strip()
            if available and version(available) > version(installed):
                print(f"iv {available} available. Run 'iv update'.", file=sys.stderr)
            return
        CACHE.write_text("")  # Rate-limit failed requests too.
        subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "--refresh"],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
    except (OSError, ValueError):
        pass


def verify(folder, expected):
    version(expected)
    result = subprocess.run([sys.executable, str(folder / "iv"), "--version"],
                            capture_output=True, text=True, timeout=10, check=True)
    if result.stdout.strip() != f"iv {expected}":
        raise ValueError("Installed version does not match release")


def switch(link, target):
    with tempfile.TemporaryDirectory(dir=link.parent) as tmp:
        staged = Path(tmp) / "link"
        staged.symlink_to(target)
        staged.replace(link)


def install(number):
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
        if CURRENT.is_symlink():
            (staging / "previous").symlink_to(CURRENT.resolve(strict=True))
        destination = versions / f"{number}-{Path(tmp).name}"
        staging.rename(destination)
        switch(CURRENT, destination)


def rollback():
    previous = CURRENT / "previous"
    if not previous.is_symlink():
        raise ValueError("No previous installation available")
    folder = previous.resolve(strict=True)
    number = (folder / "VERSION").read_text().strip()
    verify(folder, number)
    switch(CURRENT, folder)
    print(f"Restored iv {number}")


def run(installed=None, check=False, restore=False):
    try:
        if installed is None:
            if sys.version_info < (3, 10):
                raise ValueError("Python 3.10+ required")
            BIN.parent.mkdir(parents=True, exist_ok=True)
            if BIN.is_symlink():
                target = BIN.resolve()
                if BIN.readlink() != CURRENT / "iv" and not (
                        target.name == "iv" and target.parent.name == "src" and
                        all(target.with_name(f).is_file() for f in ("iv_plot.py", "iv_fit.py"))):
                    raise ValueError(f"Unrelated symlink at {BIN}")
            elif BIN.exists():
                raise ValueError(f"Move existing {BIN} before installing")
        elif not check and Path(__file__).resolve().parent != CURRENT.resolve():
            raise ValueError("Source checkout detected. Run ./install.sh from the repository.")
        if restore:
            rollback()
            return
        number, notes = latest()
        if installed:
            print(f"Installed {installed}  Latest stable {number}")
            if version(number) <= version(installed):
                print("No update available.")
                return
            print("".join(c for c in notes if c.isprintable() or c == "\n"))
            if check or input("Install update? [y/N] ").strip().lower() not in ("y", "yes"):
                return
        install(number)
        if installed is None:
            switch(BIN, CURRENT / "iv")
            print(f"Ensure {BIN.parent} comes first on PATH.")
        print(f"Installed iv {number}")
    except ERRORS as error:
        raise SystemExit(f"iv update: {error or 'cancelled'}") from error


if __name__ == "__main__":
    if sys.argv[1:] == ["--refresh"]:
        CACHE.write_text(latest()[0])
    else:
        run()
