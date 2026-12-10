"""Acceptance tests for the installed iv command."""

import shutil
import subprocess
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path


EXAMPLE_DATA = (
    Path(__file__).resolve().parents[1] / "exampleprograms" / "IVTesting-Plot" / "data"
)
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
            shutil.copyfile(EXAMPLE_DATA / filename, self.data / filename)
        self.results = self.project / "results"

    def run_plot(self, data, destination):
        command = shutil.which("iv")
        self.assertIsNotNone(command, "Install the project's iv command on PATH.")
        result = subprocess.run(
            [command, "plot", str(data), str(destination)],
            cwd=self.project,
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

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
