"""Acceptance tests for diode parameter extraction."""

import csv
import math
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


class FitCliTests(unittest.TestCase):
    def test_recovers_known_parameters_for_each_selected_sweep(self):
        command = shutil.which("iv")
        self.assertIsNotNone(command, "Install the project's iv command on PATH.")
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory)
            data = project / "data"
            data.mkdir()
            expected = {"D101-up.csv": (1.6, 2e-10, 4.0),
                        "IV-D101-down.txt": (1.8, 8e-10, 6.0),
                        "D101-extra.txt": (2.5, 2e-10, 4.0)}
            for filename, (n, i0, rs) in expected.items():
                is_csv = filename.endswith(".csv")
                with (data / filename).open("w") as stream:
                    if is_csv:
                        stream.write("Voltage (V),Current (A)\n")
                    separator = "," if is_csv else " "
                    stream.write(f"-1{separator}-0.001\n")
                    for index in (range(81) if is_csv else reversed(range(81))):
                        current = 10 ** (-5 + index / 20)
                        voltage = n * 0.0249 * math.log1p(current / i0) + current * rs
                        stream.write(f"{voltage}{separator}{current}\n")
            (data / "LED4.txt").write_text("ignored device\n")

            result = subprocess.run(
                [command, "fit", "data", "results", "--device", "D101"],
                cwd=project, capture_output=True, text=True, timeout=30,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            with (project / "results" / "fit.csv").open(newline="") as stream:
                rows = list(csv.DictReader(stream))

        self.assertCountEqual([row["sweep"] for row in rows], expected.keys())
        for row in rows:
            with self.subTest(sweep=row["sweep"]):
                self.assertEqual(row["device"], "D101")
                self.assertEqual(float(row["n_max"]), 3 if row["sweep"] == "D101-extra.txt" else 2)
                for field, value in zip(("n", "i0_a", "rs_ohm"), expected[row["sweep"]]):
                    self.assertTrue(math.isclose(float(row[field]), value, rel_tol=0.01), row)
                self.assertLess(float(row["rmse_v"]), 1e-6)
                self.assertGreaterEqual(float(row["fit_min_v"]), 0.5)
                self.assertLessEqual(float(row["fit_max_v"]), 1.5)

    def fit_fixture(self, points, *flags):
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory)
            (project / "data").mkdir()
            (project / "data/D101.txt").write_text(
                "".join(f"{v} {i}\n" for v, i in points)
            )
            result = subprocess.run(
                [shutil.which("iv"), "fit", "data", "results", *flags],
                cwd=project, capture_output=True, text=True, timeout=30,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            with (project / "results/fit.csv").open() as stream:
                row, = csv.DictReader(stream)
            plots = {path.name: path.read_text() for path in (project / "results").rglob("*.svg")}
        return row, plots

    @staticmethod
    def diode_points(n=1.6, i0=2e-10, rs=4):
        currents = [10 ** (-5 + index / 20) for index in range(81)]
        return [(n * 0.0249 * math.log1p(i / i0) + rs * i, i) for i in currents]

    def test_wider_ideality_bounds_recover_ideality_above_two(self):
        points = self.diode_points(n=2.5)
        fixed, _ = self.fit_fixture(points, "--n-bounds", "1", "2")
        widened, _ = self.fit_fixture(points, "--n-bounds", "1", "4")
        self.assertEqual(float(fixed["n"]), 2)
        self.assertIn("n", fixed["bounds_hit"].split(";"))
        self.assertAlmostEqual(float(widened["n"]), 2.5, places=3)
        self.assertEqual(widened["bounds_hit"], "")

    def test_auto_bounds_keep_original_fit_for_comparison(self):
        points = self.diode_points(n=2.5)
        fixed, _ = self.fit_fixture(points, "--n-bounds", "1", "2")
        auto, plots = self.fit_fixture(points, "--plot", "--vf-at", "0.001")
        self.assertAlmostEqual(float(auto["n"]), 2.5, places=3)
        for field in ("n", "i0_a", "rs_ohm", "rmse_v", "bounds_hit"):
            self.assertEqual(auto["initial_" + field], fixed[field])
        self.assertEqual(auto["bounds_hit"], "")
        self.assertEqual(auto["fit_status"], "Auto-adjusted")
        self.assertEqual(fixed["fit_status"], "Review required")
        self.assertLess(float(auto["rmse_v"]), float(fixed["rmse_v"]))
        self.assertTrue(auto["vf_v"])
        _, expected = self.fit_fixture(points, "--n-bounds", "1", "3", "--plot")
        self.assertEqual(plots, expected)

    def test_auto_bounds_expand_only_the_side_hit(self):
        for n, low, high in [(1.6, 1, 2), (0.87, 0.5, 2), (3.72, 1, 4)]:
            with self.subTest(n=n):
                row, _ = self.fit_fixture(self.diode_points(n), "--fit-voltage", "0", "3")
                self.assertAlmostEqual(float(row["n"]), n, places=3)
                self.assertEqual(float(row["initial_n_min"]), 1)
                self.assertEqual(float(row["initial_n_max"]), 2)
                self.assertEqual(float(row["n_min"]), low)
                self.assertEqual(float(row["n_max"]), high)
                self.assertEqual(row["fit_status"], "OK" if n == 1.6 else "Auto-adjusted")

    def test_auto_limits_stop_expansion_and_flag_review(self):
        for n, limit, flags in [(5.5, 5, ()), (2.5, 2.25, ("--auto-n-limits", "0.5", "2.25")),
                                (0.7, 0.8, ("--auto-n-limits", "0.8", "5"))]:
            with self.subTest(n=n):
                row, _ = self.fit_fixture(self.diode_points(n), "--fit-voltage", "0", "4", *flags)
                self.assertEqual(float(row["n"]), limit)
                self.assertIn("n", row["bounds_hit"].split(";"))
                self.assertEqual(row["fit_status"], "Review required")

    def test_exact_boundary_does_not_trigger_a_negligible_refit(self):
        row, _ = self.fit_fixture(self.diode_points(2))
        self.assertEqual(float(row["n_max"]), 2)
        self.assertEqual(row["fit_status"], "Review required")

    def test_small_rmse_gain_on_noisy_sweep_keeps_initial_bounds(self):
        points = [(v + (-1)**k * 0.001, i)
                  for k, (v, i) in enumerate(self.diode_points(2.001))]
        auto, _ = self.fit_fixture(points)
        wider, _ = self.fit_fixture(points, "--n-bounds", "1", "3")
        gain = 1 - float(wider["rmse_v"]) / float(auto["rmse_v"])
        self.assertTrue(0 < gain < 0.01)
        self.assertEqual(float(auto["n_max"]), 2)
        self.assertEqual(auto["fit_status"], "Review required")

    def test_zero_series_resistance_requires_review_despite_roundoff(self):
        row, _ = self.fit_fixture(self.diode_points(rs=0))
        self.assertEqual(row["initial_bounds_hit"], "rs_ohm")
        self.assertEqual(row["bounds_hit"], "rs_ohm")
        self.assertEqual(row["fit_status"], "Review required")

    def test_other_parameter_at_bound_still_requires_review(self):
        points = [(v + 6 * i, i) for v, i in self.diode_points(2.5)]
        row, _ = self.fit_fixture(points)
        self.assertAlmostEqual(float(row["n"]), 2.5, places=3)
        self.assertEqual(row["bounds_hit"], "rs_ohm")
        self.assertEqual(row["fit_status"], "Review required")

    def test_invalid_or_conflicting_auto_limits_are_rejected(self):
        for flags in [("0", "5"), ("1.1", "5"), ("1", "1.9"), ("1", "inf"),
                      ("0.5", "5", "--n-bounds", "1", "4")]:
            with self.subTest(flags=flags):
                result = subprocess.run(
                    [shutil.which("iv"), "fit", "data", "results", "--auto-n-limits", *flags],
                    capture_output=True, text=True, timeout=30,
                )
                self.assertEqual(result.returncode, 2)
                self.assertIn("--auto-n-limits", result.stderr)

    def test_custom_voltage_window_limits_fitted_points(self):
        row, _ = self.fit_fixture(self.diode_points(), "--fit-voltage", "0.75", "0.95")
        self.assertGreater(float(row["fit_min_v"]), 0.75)
        self.assertLess(float(row["fit_max_v"]), 0.95)
        self.assertAlmostEqual(float(row["n"]), 1.6, places=3)

    def test_min_current_excludes_low_current_points(self):
        points = self.diode_points()
        threshold = 0.001
        row, _ = self.fit_fixture(points, "--min-current", str(threshold))
        expected = [(v, i) for v, i in points if i > threshold and 0.5 < v < 1.5]
        self.assertGreaterEqual(float(row["fit_min_v"]), expected[0][0])
        self.assertEqual(int(row["fit_points"]),
                         sum(v >= float(row["fit_min_v"]) for v, _ in expected))

    def test_forward_voltage_interpolates_measured_points_without_extrapolating(self):
        points = self.diode_points()
        (v1, i1), (v2, i2) = points[4:6]
        target = (i1 + i2) / 2
        row, _ = self.fit_fixture(list(reversed(points)), "--vf-at", str(target))
        self.assertEqual(float(row["vf_current_a"]), target)
        self.assertAlmostEqual(float(row["vf_v"]), (v1 + v2) / 2)
        row, _ = self.fit_fixture(points, "--vf-at", "1")
        self.assertEqual(row["vf_v"], "")

    def test_plot_exports_measured_curve_fit_and_region_markers(self):
        import xml.etree.ElementTree as ET

        _, plots = self.fit_fixture(self.diode_points(), "--plot")
        self.assertEqual(list(plots), ["D101.txt.svg"])
        root = ET.fromstring(plots["D101.txt.svg"])
        namespace = "{http://www.w3.org/2000/svg}"
        self.assertGreaterEqual(len(root.findall(f".//{namespace}polyline")), 2)
        labels = {node.text for node in root.iter(f"{namespace}text")}
        self.assertTrue({"Measured", "Diode fit", "Semilog region", "Fit range"} <= labels)
