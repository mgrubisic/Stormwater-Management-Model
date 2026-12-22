"""Graphs: PyQtGraph on the screen, Matplotlib for figures in files."""
import csv
from pathlib import Path

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QFileDialog, QHBoxLayout, QLabel,
                               QListWidget, QMessageBox, QPushButton, QSplitter, QVBoxLayout,
                               QWidget)

# colour-blind safe (Okabe and Ito)
COLORS = ("#0072B2", "#D55E00", "#009E73", "#CC79A7", "#E69F00", "#56B4E9", "#000000", "#F0E442")
FORMATS = ("PNG image (*.png)", "PDF document (*.pdf)", "SVG drawing (*.svg)", "Data table (*.csv)")

pg.setConfigOptions(antialias=True, background="w", foreground="#333333")


def seconds(times):
    return times.astype("datetime64[s]").astype("int64").astype(float)


class Series:
    def __init__(self, kind, name, variable):
        self.kind, self.name, self.variable = kind, name, variable
        self.values, self.label, self.unit = None, "", ""

    def key(self):
        return self.kind, self.name.upper(), self.variable

    def load(self, results):
        """Read the values; return False if the results do not have them."""
        found = [i for i, (label, _) in enumerate(results.variables[self.kind])
                 if label == self.variable]
        if not found or results.find(self.kind, self.name) is None:
            return False
        self.unit = results.variables[self.kind][found[0]][1]
        self.values = results.series(self.kind, self.name, found[0])
        where = "" if self.kind == "system" else f"{self.name} "
        self.label = f"{where}{self.variable} [{self.unit}]"
        return True


def axes_of(series):
    """Units of the left and the right axis, in the order of the series."""
    return list(dict.fromkeys(s.unit for s in series))


def write_csv(path, times, series):
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow(["time", *(s.label for s in series)])
        stamps = np.datetime_as_string(times, unit="s")
        for i, stamp in enumerate(stamps):
            writer.writerow([stamp.replace("T", " "), *(f"{s.values[i]:.7g}" for s in series)])


def write_figure(path, times, series, scatter=False, size=(7.2, 4.0)):
    """Figure for a document: vector (PDF, SVG) or 300 dpi (PNG)."""
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.dates import AutoDateLocator, ConciseDateFormatter
    from matplotlib.figure import Figure

    figure = Figure(figsize=size, layout="constrained")
    FigureCanvasAgg(figure)
    axis = figure.add_subplot()
    axis.grid(True, linewidth=0.4, alpha=0.5)
    if scatter:
        axis.plot(series[0].values, series[1].values, "o", markersize=3, alpha=0.6, color=COLORS[0])
        axis.set_xlabel(series[0].label)
        axis.set_ylabel(series[1].label)
    else:
        units = axes_of(series)
        sides = {units[0]: axis}
        if len(units) > 1:
            sides[units[1]] = axis.twinx()
        lines = []
        for i, item in enumerate(series):
            style = "-" if item.unit == units[0] else "--"
            lines += sides[item.unit].plot(times.astype("datetime64[s]").astype(object), item.values,
                                           style, linewidth=1.3, label=item.label,
                                           color=COLORS[i % len(COLORS)])
        for unit, side in sides.items():
            labels = dict.fromkeys(s.variable for s in series if s.unit == unit)
            side.set_ylabel(f"{', '.join(labels)} [{unit}]")
        axis.margins(x=0)
        locator = AutoDateLocator()
        axis.xaxis.set_major_locator(locator)
        axis.xaxis.set_major_formatter(ConciseDateFormatter(locator))
        figure.legend(handles=lines, loc="outside upper left", ncols=2, frameon=False, fontsize=8)
    figure.savefig(path, dpi=300)


class GraphPanel(QWidget):
    message = Signal(str)

    def __init__(self):
        super().__init__()
        self.results, self.series = None, []
        self.mode = QComboBox()
        self.mode.addItems(["Time series", "Scatter (first two)"])
        self.kind, self.name, self.variable = QComboBox(), QComboBox(), QComboBox()
        self.kind.addItems(["node", "link", "subcatchment", "system"])
        self.name.setEditable(True)
        self.name.setInsertPolicy(QComboBox.NoInsert)
        self.name.completer().setFilterMode(Qt.MatchContains)
        self.name.setMinimumWidth(110)
        add, remove = QPushButton("Add"), QPushButton("Remove")
        export, reset = QPushButton("Export…"), QPushButton("Zoom all")
        self.list = QListWidget()
        self.list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.list.setMaximumWidth(260)
        self.readout = QLabel(" ")

        self.plot = pg.PlotWidget(axisItems={"bottom": pg.DateAxisItem(utcOffset=0)})
        self.scatter = pg.PlotWidget()
        self.scatter.hide()
        for widget in (self.plot, self.scatter):
            widget.showGrid(x=True, y=True, alpha=0.25)
        self.right = pg.ViewBox()
        item = self.plot.plotItem
        item.scene().addItem(self.right)
        item.getAxis("right").linkToView(self.right)
        self.right.setXLink(item)
        item.vb.sigResized.connect(self._align)
        self.cursor = pg.InfiniteLine(angle=90, pen=pg.mkPen("#888888", style=Qt.DashLine))
        self.cursor.hide()

        bar = QHBoxLayout()
        for widget in (self.mode, self.kind, self.name, self.variable, add):
            bar.addWidget(widget)
        bar.addStretch()
        bar.addWidget(reset)
        bar.addWidget(export)
        side = QWidget()
        column = QVBoxLayout(side)
        column.setContentsMargins(0, 0, 0, 0)
        column.addWidget(self.list)
        column.addWidget(remove)
        split = QSplitter()
        for widget in (self.plot, self.scatter, side):
            split.addWidget(widget)
        split.setStretchFactor(0, 1)
        split.setStretchFactor(1, 1)
        split.setSizes([700, 700, 190])
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.addLayout(bar)
        layout.addWidget(split, 1)
        layout.addWidget(self.readout)

        self.kind.currentTextChanged.connect(self._fill)
        self.mode.currentIndexChanged.connect(self.draw)
        add.clicked.connect(lambda: self.add(self.kind.currentText(), self.name.currentText(),
                                             self.variable.currentText()))
        remove.clicked.connect(self.remove_selected)
        reset.clicked.connect(self.zoom_all)
        export.clicked.connect(self.export)
        self.plot.scene().sigMouseMoved.connect(self._moved)

    def set_results(self, results):
        """Show new results; series that they still contain stay in the graph."""
        self.results = results
        self.series = [s for s in self.series if results and s.load(results)]
        self._fill()
        self.draw()

    def _fill(self):
        kind, name, variable = self.kind.currentText(), self.name.currentText(), \
            self.variable.currentText()
        self.name.clear()
        self.variable.clear()
        if self.results:
            self.name.addItems(self.results.names[kind])
            self.variable.addItems([label for label, _ in self.results.variables[kind]])
            for box, old in ((self.name, name), (self.variable, variable)):
                if box.findText(old) >= 0:
                    box.setCurrentText(old)

    def add(self, kind, name, variable):
        if not self.results:
            self.message.emit("Run the simulation first")
            return False
        item = Series(kind, name, variable)
        if item.key() in [s.key() for s in self.series]:
            return True
        if not item.load(self.results):
            self.message.emit(f"The results have no {variable} for {kind} {name}")
            return False
        units = axes_of([*self.series, item])
        if len(units) > 2:
            self.message.emit(f"A graph has two axes ({units[0]}, {units[1]}). "
                              f"Remove a series before adding {units[2]}.")
            return False
        self.series.append(item)
        self.draw()
        return True

    def remove_selected(self):
        rows = {i.row() for i in self.list.selectedIndexes()}
        self.series = [s for i, s in enumerate(self.series) if i not in rows]
        self.draw()

    def _align(self):
        self.right.setGeometry(self.plot.plotItem.vb.sceneBoundingRect())
        self.right.linkedViewChanged(self.plot.plotItem.vb, self.right.XAxis)

    def draw(self):
        item = self.plot.plotItem
        item.clear()
        self.right.clear()
        self.scatter.clear()
        self.list.clear()
        self.readout.setText(" ")
        scatter = self.mode.currentIndex() == 1
        self.plot.setVisible(not scatter)
        self.scatter.setVisible(scatter)
        units = axes_of(self.series)
        x = seconds(self.results.times) if self.results else None
        for i, series in enumerate(self.series):
            color = COLORS[i % len(COLORS)]
            self.list.addItem(("━ " if series.unit == units[0] else "╍ ") + series.label)
            self.list.item(i).setForeground(pg.mkColor(color if color != "#F0E442" else "#8a7d00"))
            first = series.unit == units[0]
            curve = pg.PlotDataItem(x, series.values, connect="finite",
                                    pen=pg.mkPen(color, width=2,
                                                 style=Qt.SolidLine if first else Qt.DashLine))
            if first:
                item.addItem(curve)
            else:
                self.right.addItem(curve)
        for side, unit in (("left", units[0] if units else ""),
                           ("right", units[1] if len(units) > 1 else "")):
            item.getAxis(side).enableAutoSIPrefix(False)
            names = dict.fromkeys(s.variable for s in self.series if s.unit == unit)
            item.setLabel(side, f"{', '.join(names)} [{unit}]" if unit else "")
        item.showAxis("right", len(units) > 1)
        item.addItem(self.cursor, ignoreBounds=True)
        if scatter:
            if len(self.series) > 1:
                a, b = self.series[:2]
                self.scatter.plot(a.values, b.values, pen=None, symbol="o", symbolSize=5,
                                  symbolPen=None, symbolBrush=pg.mkBrush(0, 114, 178, 150))
                self.scatter.setLabel("bottom", a.label)
                self.scatter.setLabel("left", b.label)
            else:
                self.message.emit("A scatter graph needs two series")
        self._align()
        self.zoom_all()

    def zoom_all(self):
        self.plot.plotItem.enableAutoRange()
        self.right.enableAutoRange(axis=pg.ViewBox.YAxis)
        self.scatter.plotItem.enableAutoRange()

    def _moved(self, position):
        box = self.plot.plotItem.vb
        if not self.series or not box.sceneBoundingRect().contains(position):
            self.cursor.hide()
            return
        x = seconds(self.results.times)
        i = int(np.argmin(np.abs(x - box.mapSceneToView(position).x())))
        self.cursor.setPos(x[i])
        self.cursor.show()
        self.readout.setText(str(self.results.times[i]).replace("T", " ") + "     " + "     ".join(
            f"{s.label}: {s.values[i]:.5g}" for s in self.series))

    def write(self, path):
        if Path(path).suffix.lower() == ".csv":
            write_csv(path, self.results.times, self.series)
        else:
            scatter = self.mode.currentIndex() == 1
            if scatter and len(self.series) < 2:
                raise ValueError("a scatter graph needs two series")
            write_figure(path, self.results.times, self.series, scatter)

    def export(self):
        if not self.series:
            self.message.emit("The graph is empty")
            return
        path, chosen = QFileDialog.getSaveFileName(self, "Export graph", "graph.png",
                                                   ";;".join(FORMATS))
        if not path:
            return
        if Path(path).suffix.lower() not in (".png", ".pdf", ".svg", ".csv"):
            path += "." + chosen.split("*.")[1].rstrip(")")
        try:
            self.write(path)
            self.message.emit(f"Saved {path}")
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, "Export graph", str(error))
