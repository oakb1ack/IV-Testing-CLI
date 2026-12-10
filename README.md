# I–V Testing CLI

Plot and fit I–V sweeps for PCSEL dies and LEDs with Python 3.10 or later.

Add the command to your PATH once. From this repository, on Linux or macOS:

```sh
mkdir -p ~/.local/bin
ln -s "$PWD/src/iv" ~/.local/bin/iv
export PATH="$HOME/.local/bin:$PATH"
```

If needed, add the PATH export to your shell profile for future terminals.

From any project directory:

```sh
iv plot data/ results/
iv plot /path/to/data /path/to/results --sample Sample-F
```

Use `iv --help` to list commands, `iv plot --help` for plotting options,
and `iv fit --help` for fitting options. Use `iv --version` to check the
installed version.

The CLI reads two-column text files and CSV exports with `Voltage (V)` and
`Current (A)` headers. Filenames begin with a device ID such as `D101` or
`LED4`, optionally preceded by `IV-`. Sweeps for the same device share a plot.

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

This prototype uses James's forward-bias assumptions. It selects points
with 0.5 V < V < 1.5 V and I > 10⁻¹⁰ A, then finds a positive-slope
semilog region of at least 10 points. It fits voltage residuals from
the start of that region using a thermal voltage of 0.0249 V and bounds
of 1 to 2 for ideality factor, 10⁻¹⁶ to 10 A for saturation current,
and 0 to 10 Ω for series resistance. If a sweep cannot be fit, the
command reports its filename before writing the CSV.

| Fit flag | Effect |
| --- | --- |
| `--n-bounds MIN MAX` | Set positive ideality-factor bounds. The default is `1 2`. |
| `--fit-voltage MIN MAX` | Set the open forward-bias voltage window in volts. The default is `0.5 1.5`. |
| `--min-current CURRENT_A` | Keep only fit points with current above this cutoff. The default is `1e-10` A. |
| `--vf-at CURRENT_A` | Add `vf_current_a` and `vf_v` to the CSV. The command interpolates measured forward-bias points across the sweep and averages voltages at duplicate currents. `vf_v` is blank outside the measured current range. |
| `--plot` | Write one SVG under `results/fit-plots/` per sweep, with measured and fitted traces and markers for the semilog and fit ranges. |

The `bounds_hit` column lists any fitted parameters at a bound, separated
by semicolons. A blank value means the fitted parameters are inside their bounds.

```sh
iv fit data/ results/ --device D101 --n-bounds 1 4 --fit-voltage 0.5 1.5 --min-current 1e-8 --vf-at 1e-3 --plot
```

Run the acceptance tests from this repository with `iv` on PATH:

```sh
python3 -m unittest discover -s tests -v
```
