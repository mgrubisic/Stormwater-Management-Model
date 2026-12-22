"""Longitudinal profile with the water level, drawn by swmmio on a Matplotlib canvas."""
import csv
from pathlib import Path

import numpy as np
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QComboBox, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QMessageBox,
                               QPushButton, QVBoxLayout, QWidget)

from . import network, objects

HEAD = 1  # variable of the nodes


def draw(figure, document, path, results=None, period=0):
    """Draw the profile. Return (axis, node names, distances, line of the water level or None)."""
    from swmmio.graphics import profiler

    figure.clear()
    axis = figure.add_subplot()
    model = network.profile_model(document, path)
    # swmmio draws manholes 20 units wide; scale the distances to suit any network
    total = model.links.dataframe["Length"].sum() or 1.0
    scale = 2500.0 / total
    model.links.dataframe["Length"] *= scale
    config = profiler.build_profile_plot(axis, model, [step[:3] for step in path])
    names = [n["id_name"] for n in config["nodes"]]
    x = np.array([n["rolling_x_pos"] for n in config["nodes"]])

    levels = np.concatenate([line.get_ydata() for line in axis.lines])
    water = None
    if results:
        heads = [results.series("node", n, HEAD) for n in names]
        axis.plot(x, [h.max() for h in heads], "--", color="#56B4E9", linewidth=1.2,
                  label="highest water level")
        before = len(axis.lines)
        profiler.add_hgl_plot(axis, config, hgl={n: h[period] for n, h in zip(names, heads)},
                              color="#0072B2", label="water level")
        water = axis.lines[before]
        water.set_linewidth(2)
        levels = np.concatenate([levels, *([h.min(), h.max()] for h in heads)])
        figure.legend(loc="outside upper left", ncols=2, fontsize=8, frameon=False)
    low, high = float(levels.min()), float(levels.max())
    span = (high - low) or 1.0
    profiler.add_node_labels_plot(axis, model, config, font_size=8, label_offset=0.12 * span,
                                  stagger=False)
    profiler.add_link_labels_plot(axis, model, config, font_size=7, label_offset=0.12 * span,
                                  stagger=False)
    if len(names) > 14:
        for text in axis.texts:
            text.set_rotation(90)
    axis.set_ylim(low - 0.2 * span, high + 0.25 * span)
    axis.xaxis.set_major_locator(_round_steps(scale))
    axis.xaxis.set_major_formatter(lambda v, _: f"{v / scale:g}")
    unit = "m" if objects.is_si(document) else "ft"
    axis.set_xlabel(f"Distance [{unit}]")
    axis.set_ylabel(f"Elevation [{unit}]")
    axis.tick_params(labelsize=9)
    axis.grid(True, linewidth=0.3, alpha=0.5)
    return axis, names, x / scale, water


def _round_steps(scale):
    """Ticks at round distances although the axis is scaled."""
    from matplotlib.ticker import Locator, MaxNLocator

    class Scaled(Locator):
        inner = MaxNLocator(8, steps=[1, 2, 2.5, 5, 10])

        def __call__(self):
            a, b = self.axis.get_view_interval()
            return self.tick_values(a, b)

        def tick_values(self, a, b):
            return self.inner.tick_values(a / scale, b / scale) * scale

    return Scaled()


class ProfilePanel(QWidget):
    message = Signal(str)
    selected = Signal()  # asks the window for the selected node

    def __init__(self, window):
        super().__init__()
        from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
        from matplotlib.figure import Figure

        self.window_ = window
        self.path, self.water, self.names, self.drawn = [], None, [], None
        self.start, self.end, self.via = QComboBox(), QComboBox(), QLineEdit()
        bar = QHBoxLayout()
        for text, box in (("From", self.start), ("To", self.end)):
            box.setEditable(True)
            box.setInsertPolicy(QComboBox.NoInsert)
            box.setMinimumWidth(110)
            box.completer().setFilterMode(Qt.MatchContains)
            button = QPushButton("Selected")
            button.setToolTip("Take the node that is selected on the map")
            button.clicked.connect(lambda *_, b=box: self._take(b))
            bar.addWidget(QLabel(text))
            bar.addWidget(box)
            bar.addWidget(button)
        self.via.setPlaceholderText("through nodes (optional)")
        bar.addWidget(self.via)
        show, export = QPushButton("Show profile"), QPushButton("Export…")
        show.clicked.connect(self.show_path)
        export.clicked.connect(self.export)
        bar.addWidget(show)
        bar.addStretch()
        bar.addWidget(export)
        self.figure = Figure(layout="constrained", dpi=100)
        self.canvas = FigureCanvasQTAgg(self.figure)
        self.moment = QLabel("Choose two nodes. The time follows the slider of the map.")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.addLayout(bar)
        layout.addWidget(self.canvas, 1)
        layout.addWidget(self.moment)

    def _take(self, box):
        chosen = self.window_.selected
        if chosen and chosen[0] in objects.NODE_SECTIONS:
            box.setCurrentText(chosen[1])
        else:
            self.message.emit("Select a node on the map first")

    def set_document(self):
        """New names after a change of the model; the profile is drawn again if it still exists."""
        names = objects.names(self.window_.document, "node")
        for box in (self.start, self.end):
            text = box.currentText()
            box.clear()
            box.addItems(names)
            box.setCurrentText(text)
        if self.path:
            self.show_path(quiet=True)

    def stops(self):
        return [self.start.currentText(), *self.via.text().replace(",", " ").split(),
                self.end.currentText()]

    def show_path(self, quiet=False):
        try:
            self.path = network.find_path(network.graph(self.window_.document), self.stops())
            self.redraw()
            return True
        except (ValueError, KeyError) as error:
            self.path, self.water = [], None
            self.figure.clear()
            self.canvas.draw_idle()
            if not quiet:
                self.message.emit(f"No profile: {error}")
            return False

    def redraw(self):
        if not self.path:
            return
        results = self.window_.results
        if results and any(results.find("node", n) is None for step in self.path for n in step[:2]):
            results = None  # the results belong to an older state of the model
        self.drawn = results
        _, self.names, self.distance, self.water = draw(
            self.figure, self.window_.document, self.path, results, self.window_.slider.value())
        self.heads = [results.series("node", n, HEAD) for n in self.names] if results else []
        self.show_period(self.window_.slider.value())
        self.canvas.draw_idle()

    def show_period(self, period):
        if not self.water or self.drawn is not self.window_.results:
            self.moment.setText("Run the simulation to see the water level")
            return
        self.moment.setText(str(self.drawn.times[period]).replace("T", " "))
        now = [h[period] for h in self.heads]
        if len(self.water.get_xdata()) == len(now):
            self.water.set_ydata(now)
            if self.isVisible():
                self.canvas.draw_idle()
        else:  # weirs have extra points
            self.water = draw(self.figure, self.window_.document, self.path, self.drawn, period)[3]
            self.canvas.draw_idle()

    def write(self, path):
        if Path(path).suffix.lower() != ".csv":
            self.figure.savefig(path, dpi=300)
            return
        period = self.window_.slider.value()
        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.writer(f)
            document = self.window_.document
            writer.writerow(["node", "distance", "invert", "water level", "highest water level"])
            for i, name in enumerate(self.names):
                section = objects.section_of(document, "node", name)
                level = [f"{self.heads[i][period]:.4f}", f"{self.heads[i].max():.4f}"] \
                    if self.heads else ["", ""]
                writer.writerow([name, f"{self.distance[i]:.3f}", document.row(section, name)[1],
                                 *level])

    def export(self):
        if not self.path:
            self.message.emit("Show a profile first")
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Export profile", "profile.png",
            "PNG image (*.png);;PDF document (*.pdf);;SVG drawing (*.svg);;Data table (*.csv)")
        if path:
            try:
                self.write(path)
                self.message.emit(f"Saved {path}")
            except (OSError, ValueError) as error:
                QMessageBox.warning(self, "Export profile", str(error))
