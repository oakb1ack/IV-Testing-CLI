# I–V Testing CLI

Turn current–voltage sweeps into SVG plots and a CSV of diode parameters.
Designed for LEDs and photonic crystal surface-emitting lasers (PCSELs),
`iv` processes a folder of measurements in one run.

- **Plot** repeated sweeps together for each device on linear and logarithmic axes.
- **Fit** each forward sweep to estimate ideality factor, saturation current
  and series resistance. Inspect the fitted curve and flag parameters at their bounds.

Requires **Python 3.10+** and uses only the standard library.

## Install and update

On Linux or macOS with Python 3.10+, install the latest stable GitHub
Release once the first packaged release is published.

```sh
(
  set -eu
  tmp=$(mktemp -d)
  trap 'rm -rf "$tmp"' EXIT
  curl -fsSL https://github.com/oakb1ack/IV-Testing-CLI/releases/latest/download/iv_update.py -o "$tmp/iv_update.py"
  python3 "$tmp/iv_update.py"
)
```

Run as your normal user, without `sudo`. Put
`export PATH="$HOME/.local/bin:$PATH"` in your shell profile (usually
`~/.zshrc` or `~/.bashrc`) and reopen
the terminal. Check the selected command with `command -v iv`.

```sh
iv --version
iv update --check
iv update
iv update --rollback
```

Updating shows release notes and asks for confirmation. The installer
verifies the ZIP against the release SHA-256 checksum and tests the new
command before switching `~/.local/share/iv/current`. Both files come from
GitHub, so the checksum detects corruption and relies on trust in the
release publisher. Previous installs remain under `~/.local/share/iv/versions`.
Rollback works offline and steps back one installation at a time.
If the active command fails to start, use the previous installation's updater
directly to recover offline, provided a previous version exists.

```sh
python3 "$HOME/.local/share/iv/current/previous/iv_update.py" --rollback
```

Only one installation, update or rollback can run at a time. If interrupted,
rerun the installer to restore a missing launcher. Rerunning the installer
keeps an equal or newer version and asks before upgrading.

Interactive plot and fit commands check GitHub in the background at most
once per day. A later invocation displays a cached update notice. Set
`export IV_NO_UPDATE_CHECK=1` to disable these checks. Explicit checks still work.

### Migrate from a clone

From a clean checkout on main, run `git pull --ff-only && ./install.sh`
after the first packaged release. This replaces the old
`~/.local/bin/iv` symlink pointing to the checkout and leaves your checkout
and results in place. Remove any old PATH entry pointing to the checkout's
`src` directory. Rollback starts with the first managed installation.

## Try the examples from source

Try the included [synthetic LED sweep](examples/data/LED1.csv) on Linux or macOS.

```sh
git clone https://github.com/oakb1ack/IV-Testing-CLI.git
cd IV-Testing-CLI
export PATH="$PWD/src:$PATH"

iv plot examples/data results/
iv fit examples/data results/ --plot
```

Open `results/fit.csv` to check the estimates. The example should recover
an ideality factor of **1.6**, a saturation current of **2 × 10⁻¹⁰ A** and
a series resistance of **4 Ω**. The fit plot is in `results/fit-plots/`.

![Synthetic LED sweep overlaid with the fitted diode curve and fit ranges](examples/fit.svg)

## Prepare your data

Save one sweep per file. Start each filename with a device ID, optionally
prefixed by `IV-`. For example, `D101-up.csv` and `IV-D101-down.txt` share
a plot and produce separate rows in the fit summary.

Use two columns (volts then amps) separated by spaces, tabs or commas.
For CSV files with headers, use these column names.

```csv
Voltage (V),Current (A)
0.43110076,1e-05
0.43569231,1.12201845e-05
0.44028446,1.25892541e-05
```

## Plot sweeps

```sh
iv plot data/ results/
iv plot /path/to/data /path/to/results --sample Sample-F
```

Results go to `results/linear/` and `results/logarithmic/`. The linear SVG
shows signed current and a reverse-bias inset in µA. The logarithmic SVG shows
current magnitude from 10⁻⁹ to 10³ A. Filenames use the name of the directory
containing the data folder as the sample prefix. Use `--sample` to set it
explicitly, for example to produce `Sample-F-Lin-D101.svg`.

To plot selected devices with custom axes:

```sh
iv plot data/ results/ --device D101 --device LED4 --xlim -2 3 --log-ylim 1e-12 1e-2
iv plot data/ results/ --scale linear --linear-ylim -2e-3 0.02 --no-inset
```

| Flag | Effect |
| --- | --- |
| `--device ID` | Select a device by ID. Repeat to select multiple devices. Each selected device keeps all its sweeps. |
| `--xlim MIN MAX` | Set the main voltage limits in volts for both plot scales. The inset has its own voltage axis. |
| `--linear-ylim MIN MAX` | Set the linear plot's signed current limits in amps. |
| `--log-ylim MIN MAX` | Set the logarithmic plot's current magnitude limits in amps. Both bounds must be positive. |
| `--scale {linear,log,both}` | Generate a single scale or both. The default is `both`. |
| `--no-inset` | Hide the reverse-bias inset on linear plots. |

Axis bounds must be finite and increasing. A device ID with no matching sweeps
causes an error before any plots are written.

## Fit forward-bias sweeps

```sh
iv fit data/ results/
iv fit data/ results/ --device D101 --device LED4
```

The command writes `results/fit.csv` with one row per sweep. Each row
includes the device and sweep filename, ideality factor `n`, saturation
current `i0_a`, series resistance `rs_ohm`, voltage RMSE `rmse_v`, the
voltage range and point count used in the fit, and the selected semilog
region's R².

The fitter models voltage as `V = n × 0.0249 × ln(1 + I/I₀) + I × Rs`,
with current in amps and resistance in ohms. By default it selects points
with 0.5 V < V < 1.5 V and I > 10⁻¹⁰ A, then finds a positive-slope
semilog region of at least 10 points. It fits voltage residuals from
the start of that region using a thermal voltage of 0.0249 V and bounds
starting at 1 to 2 for ideality factor, 10⁻¹⁶ to 10 A for saturation current,
and 0 to 10 Ω for series resistance. If a sweep cannot be fit, the
command reports its filename before writing the CSV.

| Fit flag | Effect |
| --- | --- |
| `--n-bounds MIN MAX` | Fix the ideality-factor bounds and disable expansion. Use `--n-bounds 1 2` to reproduce the previous fixed range. |
| `--auto-n-limits MIN MAX` | Limit automatic expansion (default `0.5 5`). The positive, finite range must contain 1–2. Cannot be combined with `--n-bounds`. |
| `--fit-voltage MIN MAX` | Set the open forward-bias voltage window in volts. The default is `0.5 1.5`. |
| `--min-current CURRENT_A` | Keep only fit points with current above this cutoff. The default is `1e-10` A. |
| `--vf-at CURRENT_A` | Add `vf_current_a` and `vf_v` to the CSV. The command interpolates measured forward-bias points across the sweep and averages voltages at duplicate currents. `vf_v` is blank outside the measured current range. |
| `--plot` | Write one SVG under `results/fit-plots/` per sweep, with measured and fitted traces and markers for the semilog and fit ranges. |

### Automatic ideality bounds

Each sweep starts at 1–2. When `n` hits a limit, the fitter retries on the
same samples, expanding only that side. By default the lower bound drops
to 0.5 or the upper bound increases to 3, then 4, then 5 as needed.
With custom limits, each step halves the lower bound or raises the upper
bound by the larger of 1 and 20%, stopping at the configured limit.

Each retry must reduce voltage RMSE by at least 1% and at least 1 nV
relative to the last accepted fit. Otherwise the previous fit is retained.
These thresholds are heuristics. A better fit alone does not establish
that the model or the fitted parameters are physically appropriate.

The usual CSV columns and SVG plot show the accepted fit. The CSV also
records the starting range (`initial_n_min`, `initial_n_max`), accepted range
(`n_min`, `n_max`), and original results (`initial_n`, `initial_i0_a`,
`initial_rs_ohm`, `initial_rmse_v`, `initial_bounds_hit`).

- **OK** means the starting fit was retained with no parameters at a bound.
- **Auto-adjusted** means the wider fit was accepted with no parameters at a bound.
- **Review required** takes precedence whenever any final parameter is at a
  bound, including in manual mode. Check `bounds_hit` for the semicolon-separated
  parameter names and inspect the fit region before widening the range further.

```sh
iv fit data/ results/ --auto-n-limits 0.8 4
iv fit data/ results/ --device D101 --n-bounds 1 4 --fit-voltage 0.5 1.5 --min-current 1e-8 --vf-at 1e-3 --plot
```

## Development

Run the acceptance tests from the repository root.

```sh
export PATH="$PWD/src:$PATH"
python3 -m unittest discover -s tests -v
```

### Publish a release

Update `src/VERSION` (X.Y.Z) and add a matching `## X.Y.Z (YYYY-MM-DD)`
section to `CHANGELOG.md`. Its body becomes the GitHub release notes, so
use absolute links. Commit and push the tested changes. Tag that commit and push the tag.

```sh
tag="v$(cat src/VERSION)"
git tag "$tag"
git push origin "$tag"
```

The release workflow installs the packaged ZIP and runs the suite on Linux
and macOS before publishing those same assets with the changelog entry.
Keep the ZIP member list compatible with installed updaters. They accept
exactly `iv`, `iv_plot.py`, `iv_fit.py`, `iv_update.py` and `VERSION`.
Plan a migration before changing that layout.
