"""Read measured sweeps and render the lab's I–V plots as SVG."""

import csv
import math
import re
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from xml.etree.ElementTree import Element, SubElement, tostring


DEVICE = re.compile(r"^(?:IV-)?(D\d+|LED\d+)(?=-|\.|$)")
COLORS = ("#1769aa", "#d95f02", "#228833", "#aa3377", "#997700", "#009988")


def read_sweep(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        first_line = stream.readline()
        stream.seek(0)
        if "," in first_line:
            rows = csv.reader(stream)
            header = [value.strip() for value in next(rows)]
        else:
            rows = (line.split() for line in stream)
            header = []
        try:
            if {"Voltage (V)", "Current (A)"} <= set(header):
                voltage_column = header.index("Voltage (V)")
                current_column = header.index("Current (A)")
                rows = ((row[voltage_column], row[current_column]) for row in rows if row)
            elif header:
                stream.seek(0)
                rows = csv.reader(stream)
            points = []
            for row in rows:
                if not row:
                    continue
                voltage, current = map(float, row)
                if not (math.isfinite(voltage) and math.isfinite(current)):
                    raise ValueError("non-finite measurement")
                points.append((voltage, current))
            if not points:
                raise ValueError("no measurements")
            return points
        except (ValueError, IndexError, csv.Error) as error:
            raise ValueError(f"{path}: expected voltage (V) and current (A): {error}") from error


def svg(parent, tag, **attributes):
    return SubElement(parent, tag, {
        name.replace("_", "-"): str(value) for name, value in attributes.items()
    })


def label(parent, value, x, y, size, anchor="middle", **attributes):
    element = svg(parent, "text", x=x, y=y, font_size=size, text_anchor=anchor, **attributes)
    element.text = str(value)
    return element


def linear_fraction(value, start, end):
    span = end - start
    if math.isinf(span):
        # Halve before subtracting when finite bounds span more than a float can hold.
        return (value / 2 - start / 2) / (end / 2 - start / 2)
    return (value - start) / span


def log_difference(value, reference):
    difference = value - reference
    if abs(difference) <= reference / 2:
        # Subtracting rounded logarithms can erase the difference between nearby values.
        return math.log1p(difference / reference) / math.log(10)
    return math.log10(value) - math.log10(reference)


@dataclass(frozen=True)
class Axes:
    name: str
    left: int
    top: int
    width: int
    height: int
    voltage_limits: tuple
    current_limits: tuple
    logarithmic: bool = False

    def x(self, voltage):
        low, high = self.voltage_limits
        return self.left + linear_fraction(voltage, low, high) * self.width

    def y(self, current):
        low, high = self.current_limits
        if self.logarithmic:
            fraction = log_difference(current, high) / log_difference(low, high)
        else:
            fraction = linear_fraction(current, high, low)
        return self.top + fraction * self.height

    def draw(self, parent, voltage_ticks, current_ticks, current_label, *, inset=False):
        right = self.left + self.width
        bottom = self.top + self.height
        middle = self.left + self.width / 2
        center_y = self.top + self.height / 2
        size = 11 if inset else 13
        clip = svg(svg(parent, "defs"), "clipPath", id=self.name)
        bounds = dict(x=self.left, y=self.top, width=self.width, height=self.height)
        svg(clip, "rect", **bounds)
        for tick in voltage_ticks:
            x = self.x(tick)
            svg(parent, "line", x1=x, x2=x, y1=self.top, y2=bottom, stroke="#e0e4e8")
            label(parent, f"{tick:g}", x, bottom + 17, size)
        for tick in current_ticks:
            y = self.y(tick)
            stroke = "#84909a" if inset and tick == 0 else "#e0e4e8"
            svg(parent, "line", x1=self.left, x2=right, y1=y, y2=y, stroke=stroke)
            exponent = round(math.log10(tick)) if self.logarithmic else None
            if exponent is not None and tick == 10**exponent:
                tick_label = label(parent, "10", self.left - 8, y + 4, size, "end")
                svg(tick_label, "tspan", baseline_shift="super", font_size=9).text = str(exponent)
            else:
                label(parent, f"{tick:g}", self.left - 8, y + 4, size, "end")
        svg(parent, "rect", **bounds, fill="none", stroke="#34404a")
        ylabel_x = self.left - 58
        label(parent, "Voltage (V)", middle, bottom + (35 if inset else 45), size + 1)
        label(parent, current_label, ylabel_x, center_y, size + 1,
              transform=f"rotate(-90 {ylabel_x} {center_y})")

    def trace(self, parent, points, color):
        group = svg(parent, "g", clip_path=f"url(#{self.name})", stroke=color)
        segment = []
        for voltage, current in points:
            if self.logarithmic and current == 0:
                self.draw_segment(group, segment)
                segment = []
                continue
            segment.append((self.x(voltage), self.y(abs(current) if self.logarithmic else current)))
        self.draw_segment(group, segment)

    @staticmethod
    def draw_segment(parent, segment):
        if not segment:
            return
        coordinates = " ".join(f"{x:.2f},{y:.2f}" for x, y in segment)
        svg(parent, "polyline", points=coordinates, fill="none", stroke_width=1.5)
        for x, y in segment:
            svg(parent, "circle", cx=f"{x:.2f}", cy=f"{y:.2f}", r=1.15, fill="white")


def linear_ticks(limits):
    low, high = limits
    return sorted({low, high, *(low * (1 - i / 4) + high * (i / 4) for i in range(1, 4))})


def log_ticks(limits):
    low, high = limits
    first, last = math.ceil(math.log10(low)), math.floor(math.log10(high))
    step = max(1, math.ceil((last - first + 1) / 11))
    return sorted({low, high, *(10.0**power for power in range(first, last + 1, step)
                                if low < 10.0**power < high)})


def render(device, sweeps, logarithmic, *, voltage_limits=None, current_limits=None,
           show_inset=True):
    title = "Logarithmic I-V" if logarithmic else "Linear I-V"
    root = Element("svg", xmlns="http://www.w3.org/2000/svg", width="600",
                   height="490", viewBox="0 0 600 490")
    svg(root, "title").text = f"{device} {title}"
    svg(root, "rect", width=600, height=490, fill="white")
    chart = svg(root, "g", font_family="sans-serif", fill="#202832")
    label(chart, title, 316, 32, 18)
    limits = (1e-9, 1e3) if logarithmic else (-20, 220)
    ticks = [10**power for power in range(-9, 4)] if logarithmic else range(0, 201, 50)
    voltage_ticks = (-1, -.5, 0, .5, 1, 1.5, 2)
    if voltage_limits is not None:
        voltage_ticks = linear_ticks(voltage_limits)
    if current_limits is not None:
        limits = current_limits
        ticks = log_ticks(limits) if logarithmic else linear_ticks(limits)
    main = Axes("main", 80, 55, 472, 361, voltage_limits or (-1, 2), limits, logarithmic)
    main.draw(chart, voltage_ticks, ticks,
              "|Current| (A)" if logarithmic else "Current (A)")
    colors = [COLORS[index % len(COLORS)] for index in range(len(sweeps))]
    for (_, points), color in zip(sweeps, colors):
        main.trace(chart, points, color)

    if not logarithmic and show_inset:
        draw_reverse_inset(chart, sweeps, colors)

    for index, ((filename, _), color) in enumerate(zip(sweeps, colors)):
        y = 82 + 20 * index
        svg(chart, "line", x1=99, x2=127, y1=y, y2=y, stroke=color, stroke_width=1.5)
        svg(chart, "circle", cx=113, cy=y, r=1.15, fill="white", stroke=color)
        label(chart, filename if len(sweeps) > 1 else device, 135, y + 4, 13, "start")
    return tostring(root, encoding="unicode")


def draw_reverse_inset(chart, sweeps, colors):
    reverse = [[(voltage, current * 1e6) for voltage, current in points if voltage < 0]
               for _, points in sweeps]
    currents = [current * 1.1 for points in reverse for _, current in points]
    low, high = min([-50, *currents]), max([10, *currents])
    inset = svg(chart, "g", aria_label="Reverse bias detail")
    svg(inset, "rect", x=84, y=127, width=313, height=204, fill="white")
    label(inset, "Reverse bias detail", 266, 148, 14)
    axes = Axes("reverse", 154, 160, 224, 129, (-1, 0), (low, high))
    axes.draw(inset, (-1, -.5, 0), (low, low / 2, 0, high), "Current (µA)", inset=True)
    for points, color in zip(reverse, colors):
        axes.trace(inset, points, color)


def read_devices(data_folder, device_ids):
    selected = set(device_ids)
    devices = defaultdict(list)
    for path in sorted(data_folder.iterdir()):
        match = DEVICE.match(path.name)
        if match and (not selected or match[1] in selected) and path.is_file():
            devices[match[1]].append((path.name, read_sweep(path)))
    missing = selected.difference(devices)
    if missing:
        raise ValueError(f"no sweeps found for device(s) {', '.join(sorted(missing))} in {data_folder}")
    if not devices:
        raise ValueError(f"no D or LED device sweeps found in {data_folder}")

    return devices


def plot_folder(data_folder: Path, destination: Path, sample: str | None = None, *,
                device_ids=(), voltage_limits=None, linear_limits=None, log_limits=None,
                scale="both", show_inset=True):
    devices = read_devices(data_folder, device_ids)
    prefix = sample or data_folder.resolve().parent.name or "Sample"
    for choice, folder, suffix, limits in (
        ("linear", "linear", "Lin", linear_limits),
        ("log", "logarithmic", "Log", log_limits),
    ):
        if scale not in ("both", choice):
            continue
        output = destination / folder
        output.mkdir(parents=True, exist_ok=True)
        for device, sweeps in sorted(devices.items()):
            path = output / f"{prefix}-{suffix}-{device}.svg"
            content = render(
                device, sweeps, logarithmic=choice == "log", voltage_limits=voltage_limits,
                current_limits=limits, show_inset=show_inset,
            )
            path.write_text(content, encoding="utf-8")
    return len(devices)
