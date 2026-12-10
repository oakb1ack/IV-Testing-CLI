# I–V Testing CLI

Generate linear and logarithmic SVG plots for PCSEL dies and LEDs with Python 3.10 or later.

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

Use `iv --help` to list commands, `iv plot --help` for plotting options, and
`iv --version` to check the installed version.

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

Run the acceptance tests from this repository with `iv` on PATH:

```sh
python3 -m unittest discover -s tests -v
```
