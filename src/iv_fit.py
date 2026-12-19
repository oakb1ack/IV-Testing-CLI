"""Extract forward diode parameters from individual I–V sweeps."""

import csv
import math
from bisect import bisect_left
from itertools import groupby
from xml.etree.ElementTree import Element, tostring

from iv_plot import Axes, COLORS, label, linear_ticks, read_devices, svg


THERMAL_VOLTAGE = 0.0249
MIN_LINEAR_POINTS = 10
INITIAL_N_BOUNDS = (1.0, 2.0)
DEFAULT_AUTO_LIMITS = (0.5, 5.0)
MIN_RELATIVE_GAIN = 0.01
RMSE_FLOOR_V = 1e-9
RS_ZERO_TOL_OHM = 1e-10


def linear_region(points):
    """Find James's highest-scoring positive-slope window in V versus ln(I)."""
    log_points = [(math.log(current), voltage) for current, voltage in points]
    best_score = -math.inf
    best = None
    for start in range(len(points) - MIN_LINEAR_POINTS + 1):
        mean_x = mean_y = variance_x = variance_y = covariance = 0.0
        for end in range(start, len(points)):
            x, y = log_points[end]
            count = end - start + 1
            dx, dy = x - mean_x, y - mean_y
            mean_x += dx / count
            mean_y += dy / count
            variance_x += dx * (x - mean_x)
            variance_y += dy * (y - mean_y)
            covariance += dx * (y - mean_y)
            if count < MIN_LINEAR_POINTS or min(variance_x, variance_y, covariance) <= 0:
                continue
            r2 = min(1.0, covariance**2 / (variance_x * variance_y))
            score = r2 - 1e-4 * count
            if score > best_score:
                best_score = score
                best = (start, end, r2)
    if best is None:
        raise ValueError("could not identify a positive-slope semilog region")
    start, end, r2 = best
    voltages = [v for _, v in points[start:end + 1]]
    return points[start][1], r2, (min(voltages), max(voltages))


def bounded_coefficients(diode_voltage, currents, voltages, n_bounds):
    """Solve the two linear coefficients for a fixed saturation current."""
    aa = sum(a * a for a in diode_voltage)
    ab = sum(a * b for a, b in zip(diode_voltage, currents))
    bb = sum(b * b for b in currents)
    ay = sum(a * y for a, y in zip(diode_voltage, voltages))
    by = sum(b * y for b, y in zip(currents, voltages))
    determinant = aa * bb - ab**2

    n_min, n_max = n_bounds
    candidates = [(n, min(10.0, max(0.0, (by - n * ab) / bb))) for n in n_bounds]
    candidates.extend((min(n_max, max(n_min, (ay - rs * ab) / aa)), rs) for rs in (0.0, 10.0))
    if determinant > 0:
        n = (ay * bb - by * ab) / determinant
        rs = (aa * by - ab * ay) / determinant
        if n_min <= n <= n_max and 0 <= rs <= 10:
            candidates.append((n, rs))

    return min(
        (sum((n * a + rs * b - y)**2 for a, b, y in zip(diode_voltage, currents, voltages)),
         n, rs)
        for n, rs in candidates
    )


def at_bound(value, limit):
    # Only series resistance has a zero bound. Relative tolerance vanishes there.
    if limit == 0:
        return abs(value) <= RS_ZERO_TOL_OHM
    return math.isclose(value, limit, rel_tol=1e-8)


def bounds_hit(result, n_bounds):
    limits = (n_bounds, (1e-16, 10), (0, 10))
    return ";".join(
        name for name, value, bounds in zip(("n", "i0_a", "rs_ohm"), result, limits)
        if any(at_bound(value, limit) for limit in bounds)
    )


def fit_sweep(sweep, n_bounds, voltage_window, min_current, auto_limits):
    low, high = voltage_window
    points = sorted((current, voltage) for voltage, current in sweep
                    if current > min_current and low < voltage < high)
    if len(points) < MIN_LINEAR_POINTS:
        raise ValueError("need at least 10 points with current > {min_current:g} A and low < voltage < high V")
    start_voltage, r2, semilog_range = linear_region(points)
    currents, voltages = zip(*(point for point in points if point[1] >= start_voltage))
    if len(set(currents)) < 3:
        raise ValueError("need at least three distinct currents in the fit region")

    bounds = n_bounds or INITIAL_N_BOUNDS
    initial = result = solve_fit(currents, voltages, bounds, r2)
    while n_bounds is None:
        low, high = bounds
        if at_bound(result[0], low) and low > auto_limits[0]:
            wider = (max(auto_limits[0], low / 2), high)
        elif at_bound(result[0], high) and high < auto_limits[1]:
            wider = (low, min(auto_limits[1], high + max(1, high * 0.2)))
        else:
            break
        candidate = solve_fit(currents, voltages, wider, r2)
        gain = result[3] - candidate[3]
        if gain < max(RMSE_FLOOR_V, MIN_RELATIVE_GAIN * result[3]):
            break
        bounds, result = wider, candidate
    return result, semilog_range, currents, initial, bounds


def solve_fit(currents, voltages, n_bounds, r2):
    """Fit a fixed set of samples so retries compare the same voltage residuals."""
    def evaluate(log_i0):
        i0 = 10**log_i0
        diode_voltage = [THERMAL_VOLTAGE * math.log1p(current / i0) for current in currents]
        error, n, rs = bounded_coefficients(diode_voltage, currents, voltages, n_bounds)
        return error, n, rs, i0

    # Scan James's final log10(I0) bounds, then refine around the best grid point.
    grid = [evaluate(step / 4) for step in range(-64, 5)]
    index = min(range(len(grid)), key=grid.__getitem__)
    low = (max(0, index - 1) - 64) / 4
    high = (min(len(grid) - 1, index + 1) - 64) / 4
    ratio = (math.sqrt(5) - 1) / 2
    left, right = high - ratio * (high - low), low + ratio * (high - low)
    left_fit, right_fit = evaluate(left), evaluate(right)
    for _ in range(48):
        if left_fit <= right_fit:
            high, right, right_fit = right, left, left_fit
            left = high - ratio * (high - low)
            left_fit = evaluate(left)
        else:
            low, left, left_fit = left, right, right_fit
            right = low + ratio * (high - low)
            right_fit = evaluate(right)
    error, n, rs, i0 = min(grid[index], left_fit, right_fit)
    result = (n, i0, rs, math.sqrt(error / len(currents)), min(voltages), max(voltages),
              len(currents), r2)
    return result


def render_fit(filename, sweep, result, semilog_range, currents):
    n, i0, rs, _, fit_min, fit_max, *_ = result
    model = [(n * THERMAL_VOLTAGE * math.log1p(i / i0) + i * rs, i) for i in currents]
    voltages, measured_currents = zip(*(sweep + model))
    x_limits = min(voltages), max(voltages)
    y_limits = min(measured_currents), max(measured_currents)
    root = Element("svg", xmlns="http://www.w3.org/2000/svg", viewBox="0 0 760 495")
    svg(root, "title").text = f"{filename} I–V fit"
    svg(root, "rect", width=760, height=495, fill="white")
    chart = svg(root, "g", font_family="sans-serif", fill="#202832")
    label(chart, filename, 400, 27, 18)
    axes = Axes("fit", 95, 94, 610, 335, x_limits, y_limits)
    for (low, high), color, y, name in (
        ((fit_min, fit_max), "#7351a4", 81, "Fit range"),
        (semilog_range, "#25805c", 69, "Semilog region"),
    ):
        left, right = axes.x(low), axes.x(high)
        span = svg(chart, "g", stroke=color)
        svg(span, "title").text = name
        svg(span, "line", x1=left, x2=right, y1=y, y2=y, stroke_width=3)
        for x in (left, right):
            svg(span, "line", x1=x, x2=x, y1=y - 4, y2=y + 4)
    axes.draw(chart, linear_ticks(x_limits), linear_ticks(y_limits), "Current (A)")
    axes.trace(chart, sweep, COLORS[0])
    axes.trace(chart, model, COLORS[1])
    for index, (name, color) in enumerate((
        ("Measured", COLORS[0]), ("Diode fit", COLORS[1]),
        ("Semilog region", "#25805c"), ("Fit range", "#7351a4"),
    )):
        x = 105 + 147 * index
        svg(chart, "line", x1=x, x2=x + 20, y1=48, y2=48, stroke=color, stroke_width=3)
        label(chart, name, x + 26, 52, 12, "start")
    return tostring(root, encoding="unicode")


def forward_voltage(sweep, target):
    points = sorted((i, v) for v, i in sweep if i > 0 and v >= 0)
    currents, voltages = [], []
    for current, group in groupby(points, key=lambda point: point[0]):
        samples = [voltage for _, voltage in group]
        currents.append(current)
        voltages.append(math.fsum(v / len(samples) for v in samples))
    index = bisect_left(currents, target)
    if index < len(currents) and currents[index] == target:
        return voltages[index]
    if 0 < index < len(currents):
        fraction = (target - currents[index - 1]) / (currents[index] - currents[index - 1])
        return voltages[index - 1] * (1 - fraction) + voltages[index] * fraction
    return None


def fit_folder(data_folder, destination, device_ids, *, n_bounds, voltage_window, min_current,
               vf_at, make_plots, auto_limits=DEFAULT_AUTO_LIMITS):
    rows = []
    plots = []
    for device, sweeps in read_devices(data_folder, device_ids).items():
        for filename, sweep in sweeps:
            try:
                result, semilog_range, currents, initial, bounds = fit_sweep(
                    sweep, n_bounds, voltage_window, min_current, auto_limits
                )
                starting_bounds = n_bounds or INITIAL_N_BOUNDS
                hits = bounds_hit(result, bounds)
                status = "Auto-adjusted" if bounds != starting_bounds else "OK"
                if hits:
                    status = "Review required"
                row = (device, filename, *result, hits)
                if vf_at is not None:
                    row += (vf_at, forward_voltage(sweep, vf_at))
                row += (*starting_bounds, *bounds, *initial[:4],
                        bounds_hit(initial, starting_bounds), status)
                rows.append(row)
                if make_plots:
                    plots.append((filename, render_fit(filename, sweep, result, semilog_range, currents)))
            except ValueError as error:
                raise ValueError(f"{filename}: {error}") from error
    destination.mkdir(parents=True, exist_ok=True)
    with (destination / "fit.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        fields = ("device", "sweep", "n", "i0_a", "rs_ohm", "rmse_v", "fit_min_v",
                         "fit_max_v", "fit_points", "semilog_r2", "bounds_hit")
        if vf_at is not None:
            fields += ("vf_current_a", "vf_v")
        fields += ("initial_n_min", "initial_n_max", "n_min", "n_max",
                   "initial_n", "initial_i0_a", "initial_rs_ohm", "initial_rmse_v",
                   "initial_bounds_hit", "fit_status")
        writer.writerow(fields)
        writer.writerows(rows)
    if plots:
        plot_directory = destination / "fit-plots"
        plot_directory.mkdir(exist_ok=True)
        for filename, content in plots:
            (plot_directory / f"{filename}.svg").write_text(content, encoding="utf-8")
    return len(rows)
