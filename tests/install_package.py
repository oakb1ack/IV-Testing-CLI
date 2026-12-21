"""Install CI release artifacts in an empty temporary HOME with GitHub stubbed."""
import io
import json
from pathlib import Path
import runpy
import sys
from unittest.mock import patch

dist = Path(sys.argv[1]).resolve()
if any(Path.home().iterdir()):
    raise SystemExit("Set HOME to a new empty temporary directory")
tag = "v" + (Path(__file__).resolve().parents[1] / "src/VERSION").read_text().strip()
repo = "oakb1ack/IV-Testing-CLI"
archive = f"https://github.com/{repo}/releases/download/{tag}/iv.zip"


def release_asset(url, timeout):
    if url == f"https://api.github.com/repos/{repo}/releases/latest":
        return io.BytesIO(json.dumps({"tag_name": tag}).encode())
    if url in (archive, archive + ".sha256"):
        return (dist / url.split("/")[-1]).open("rb")
    raise AssertionError(url)


with patch("urllib.request.urlopen", release_asset), patch.object(sys, "argv", ["iv_update.py"]):
    runpy.run_path(str(dist / "iv_update.py"), run_name="__main__")
