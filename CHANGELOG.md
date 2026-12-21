# Changelog

## 0.3.0 (2026-12-21)

This first packaged release of I–V Testing CLI turns a folder of LED or
PCSEL current–voltage sweeps into SVG plots and a CSV of diode parameters.
It runs on Linux and macOS with Python 3.10+ and uses only the standard library.

### Plot and fit sweeps

- Run `iv plot data/ results/` to group repeated sweeps by device and
  compare them on linear and logarithmic axes.
- Run `iv fit data/ results/ --plot` to estimate ideality factor, saturation
  current and series resistance for each sweep. Inspect the fitted curves
  and fit ranges in the SVGs and check `results/fit.csv` for errors and
  parameters at their bounds.
- Let the fitter expand ideality bounds automatically or set a fixed range
  with `--n-bounds`. Use `--vf-at` to interpolate forward voltage at a
  chosen current in amps.

### Install and update

Download [iv_update.py](https://github.com/oakb1ack/IV-Testing-CLI/releases/download/v0.3.0/iv_update.py)
and run `python3 iv_update.py` as your normal user. Add `~/.local/bin` to
your PATH and check the installation with `iv --version`. The installer
downloads the latest stable ZIP and verifies its SHA-256 checksum.

- Moving from a clone? Run `git pull --ff-only && ./install.sh` from a
  clean checkout on `main`. Your checkout and results stay in place.
- Check for updates with `iv update --check`. Run `iv update` to review
  release notes before upgrading. Once you have a previous managed
  installation, `iv update --rollback` restores it offline.
- Set `IV_NO_UPDATE_CHECK=1` to disable daily background checks in
  interactive terminals.

See the [v0.3.0 guide](https://github.com/oakb1ack/IV-Testing-CLI/blob/v0.3.0/README.md)
for input formats, a worked LED example and help interpreting fit results.
