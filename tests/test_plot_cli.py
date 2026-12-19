"""Acceptance tests for the installed iv command."""

import math
import shutil
import subprocess
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path


LED_SWEEPS = ("LED4-JT-1120", "IV-LED4-JT-1120")
SVG = "{http://www.w3.org/2000/svg}"


class PlotCliTests(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.project = Path(workspace.name)
        self.data = self.project / "data"
        self.data.mkdir()
        for filename in LED_SWEEPS:
            (self.data / filename).write_text("-1 -0.000001\n0 0\n1 0.001\n")
        self.results = self.project / "results"

    def run_plot(self, data, destination, *flags, expected_status=0):
        command = shutil.which("iv")
        self.assertIsNotNone(command, "Install the project's iv command on PATH.")
        result = subprocess.run(
            [command, "plot", str(data), str(destination), *flags],
            cwd=self.project,
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(result.returncode, expected_status, result.stdout + result.stderr)
        return result

    def test_relative_paths_from_another_project_create_one_svg_per_scale(self):
        self.run_plot("data", "results")

        for directory, scale in (("linear", "Lin"), ("logarithmic", "Log")):
            with self.subTest(directory=directory):
                plots = list((self.results / directory).glob("*.svg"))
                self.assertEqual(len(plots), 1)
                self.assertTrue(plots[0].name.endswith(f"-{scale}-LED4.svg"))
                self.assertEqual(ET.parse(plots[0]).getroot().tag, f"{SVG}svg")

    def test_absolute_paths_produce_matlab_style_plot_labels_and_legends(self):
        self.run_plot(self.data, self.results)

        expected_labels = {
            "linear": ("Linear I-V", "Current (A)", "Reverse bias detail", "Current (µA)"),
            "logarithmic": ("Logarithmic I-V", "|Current| (A)"),
        }
        for directory, labels in expected_labels.items():
            with self.subTest(directory=directory):
                plot, = (self.results / directory).glob("*.svg")
                parser = ET.XMLParser(target=ET.TreeBuilder(insert_comments=True))
                root = ET.parse(plot, parser=parser).getroot()
                # SVG exporters can embed text or record labels alongside glyph paths.
                svg_labels = {
                    "".join(node.itertext()).strip().replace("μ", "µ")
                    for node in root.iter()
                    if node.tag == f"{SVG}text" or node.tag is ET.Comment
                }
                for label in (*labels, "Voltage (V)", *LED_SWEEPS):
                    self.assertIn(label, svg_labels)

    def plot_labels(self, directory):
        plot, = (self.results / directory).glob("*.svg")
        return {"".join(node.itertext()) for node in ET.parse(plot).iter(f"{SVG}text")}

    def test_repeatable_device_filter_keeps_all_selected_sweeps(self):
        (self.data / "D101.csv").write_text("Voltage (V),Current (A)\n1,0.001\n")
        (self.data / "D999.txt").write_text("unreadable unselected sweep")
        self.run_plot(self.data, self.results, "--device", "LED4", "--device", "D101")
        for directory in ("linear", "logarithmic"):
            self.assertEqual(
                {path.stem.rsplit("-", 1)[-1] for path in (self.results / directory).glob("*.svg")},
                {"LED4", "D101"},
            )
            led, = (self.results / directory).glob("*-LED4.svg")
            self.assertTrue(set(LED_SWEEPS) <= {
                node.text for node in ET.parse(led).iter(f"{SVG}text")
            })

    def test_unknown_device_is_reported_before_writing(self):
        result = self.run_plot(
            self.data, self.results, "--device", "LED4", "--device", "D999",
            expected_status=1,
        )
        self.assertIn("D999", result.stderr)
        self.assertFalse(self.results.exists())

    def test_voltage_limits_apply_to_both_main_plots(self):
        self.run_plot(self.data, self.results, "--xlim", "-2", "3")
        for directory in ("linear", "logarithmic"):
            self.assertTrue({"-2", "3"} <= self.plot_labels(directory))

    def test_linear_current_limits_use_signed_amps(self):
        self.run_plot(self.data, self.results, "--linear-ylim", "-2e-3", "0.02")
        self.assertTrue({"-0.002", "0.02", "Current (A)"} <= self.plot_labels("linear"))

    def test_log_current_limits_allow_values_between_decades(self):
        self.run_plot(self.data, self.results, "--log-ylim", "2e-12", "0.02")
        self.assertTrue({"2e-12", "0.02", "|Current| (A)"} <= self.plot_labels("logarithmic"))

    def test_narrow_log_current_limits_keep_both_axis_endpoints(self):
        self.run_plot(
            self.data, self.results, "--scale", "log",
            "--log-ylim", "1e-9", "1.0000000000000003e-9",
        )
        plot, = (self.results / "logarithmic").glob("*.svg")
        tick_positions = {
            float(line.attrib["y1"])
            for line in ET.parse(plot).iter(f"{SVG}line")
            if line.attrib["x1"] == "80" and line.attrib["x2"] == "552"
        }
        self.assertEqual(tick_positions, {55.0, 416.0})

    def test_wide_linear_limits_produce_finite_coordinates(self):
        self.run_plot(
            self.data, self.results, "--scale", "linear", "--no-inset",
            "--xlim", "-1e308", "1e308", "--linear-ylim", "-1e308", "1e308",
        )
        plot, = (self.results / "linear").glob("*.svg")
        root = ET.parse(plot)
        for line in root.iter(f"{SVG}line"):
            for coordinate in ("x1", "x2", "y1", "y2"):
                self.assertTrue(math.isfinite(float(line.attrib[coordinate])))
        points = root.findall(f".//{SVG}g[@clip-path='url(#main)']/{SVG}circle")
        self.assertEqual(len(points), 6)
        for point in points:
            self.assertEqual(float(point.attrib["cx"]), 316.0)
            self.assertEqual(float(point.attrib["cy"]), 235.5)

    def test_scale_controls_outputs_and_reported_count(self):
        for scale, directories in (
            ("linear", {"linear"}), ("log", {"logarithmic"}),
            ("both", {"linear", "logarithmic"}),
        ):
            with self.subTest(scale=scale):
                destination = self.results / scale
                result = self.run_plot(self.data, destination, "--scale", scale)
                self.assertEqual({path.name for path in destination.iterdir()}, directories)
                expected = "2 SVGs" if scale == "both" else "1 SVG"
                self.assertIn(f"Wrote {expected} for 1 device ", result.stdout)

    def test_no_inset_hides_reverse_bias_detail(self):
        self.run_plot(self.data, self.results, "--no-inset")
        labels = self.plot_labels("linear")
        self.assertIn("Current (A)", labels)
        self.assertNotIn("Reverse bias detail", labels)
        self.assertNotIn("Current (µA)", labels)

    def test_invalid_limits_are_reported_before_writing(self):
        for flag, low, high, reason in (
            ("--xlim", "3", "-2", "increasing"),
            ("--linear-ylim", "0", "inf", "finite"),
            ("--log-ylim", "0", "1", "positive"),
        ):
            with self.subTest(flag=flag):
                result = self.run_plot(
                    self.data, self.results, flag, low, high, expected_status=2,
                )
                self.assertIn(flag, result.stderr)
                self.assertIn(reason, result.stderr)
                self.assertFalse(self.results.exists())
