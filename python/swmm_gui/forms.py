"""Forms for the parts of a model that are more than one line."""
import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFontDatabase, QKeySequence
from PySide6.QtWidgets import (QApplication, QComboBox, QDialog, QDialogButtonBox, QFileDialog,
                               QFormLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QMessageBox,
                               QPlainTextEdit, QPushButton, QRadioButton, QScrollArea, QStyledItemDelegate,
                               QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget)

from . import data, objects, schema
from .plots import COLORS
from .schema import Column, choice, numbers, ref

CHOICES = Qt.UserRole + 1


class ChoiceDelegate(QStyledItemDelegate):
    """Lists for values with a fixed choice or names of other objects."""

    def createEditor(self, parent, option, index):
        choices = index.data(CHOICES)
        if not choices:
            return super().createEditor(parent, option, index)
        box = QComboBox(parent)
        box.setEditable(True)
        box.addItems(choices)
        return box

    def setEditorData(self, editor, index):
        if isinstance(editor, QComboBox):
            editor.setCurrentText(index.data(Qt.EditRole) or "")
        else:
            super().setEditorData(editor, index)

    def setModelData(self, editor, model, index):
        if isinstance(editor, QComboBox):
            model.setData(index, editor.currentText(), Qt.EditRole)
        else:
            super().setModelData(editor, model, index)


def choices_of(column, document):
    return list(column.choices) or [n for s in column.names_from for n in document.names(s)]


class Grid(QWidget):
    """Table of text values with typed columns; accepts data pasted from a spreadsheet."""
    changed = Signal()

    def __init__(self, columns, document, rows=(), labels=None, buttons=True):
        super().__init__()
        self.columns, self.document, self.labels = columns, document, labels
        self.table = QTableWidget(0, len(columns))
        self.table.setHorizontalHeaderLabels([c.label for c in columns])
        self.table.setItemDelegate(ChoiceDelegate(self))
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.keyPressEvent = self._key
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.table)
        if labels is None and buttons:
            bar = QHBoxLayout()
            for text, slot in (("Add row", self.add_row), ("Remove rows", self.remove_rows),
                               ("Paste", self.paste)):
                button = QPushButton(text)
                button.setAutoDefault(False)
                button.clicked.connect(lambda *_, s=slot: s())
                bar.addWidget(button)
            bar.addStretch()
            layout.addLayout(bar)
        self.set_rows(rows)
        self.table.itemChanged.connect(lambda *_: self.changed.emit())

    def set_rows(self, rows):
        self.table.blockSignals(True)
        self.table.setRowCount(0)
        for row in rows:
            self._insert(row)
        if self.labels is not None:
            self.table.setVerticalHeaderLabels(self.labels)
        self.table.resizeColumnsToContents()
        for c in range(len(self.columns)):
            self.table.setColumnWidth(c, max(80, min(220, self.table.columnWidth(c) + 12)))
        self.table.blockSignals(False)

    def _insert(self, row=(), at=None):
        at = self.table.rowCount() if at is None else at
        self.table.insertRow(at)
        for c, column in enumerate(self.columns):
            item = QTableWidgetItem(str(row[c]) if len(row) > c else "")
            item.setData(CHOICES, choices_of(column, self.document))
            if column.kind == "fixed":
                item.setFlags(Qt.ItemIsEnabled)
            self.table.setItem(at, c, item)

    def add_row(self, row=()):
        self._insert(row)
        self.table.setCurrentCell(self.table.rowCount() - 1, 0)
        self.changed.emit()

    def remove_rows(self):
        for row in sorted({i.row() for i in self.table.selectedIndexes()}, reverse=True):
            self.table.removeRow(row)
        self.changed.emit()

    def _key(self, event):
        if event.matches(QKeySequence.Paste):
            self.paste()
        elif event.matches(QKeySequence.Copy):
            cells = {}
            for i in self.table.selectedIndexes():
                cells.setdefault(i.row(), {})[i.column()] = i.data() or ""
            QApplication.clipboard().setText("\n".join(
                "\t".join(v for _, v in sorted(r.items())) for _, r in sorted(cells.items())))
        elif event.key() == Qt.Key_Delete:
            for item in self.table.selectedItems():
                if item.flags() & Qt.ItemIsEditable:
                    item.setText("")
        else:
            QTableWidget.keyPressEvent(self.table, event)

    def paste(self):
        lines = QApplication.clipboard().text().rstrip("\n").splitlines()
        if not lines:
            return
        row = max(self.table.currentRow(), 0)
        column = max(self.table.currentColumn(), 0)
        self.table.blockSignals(True)
        for r, line in enumerate(lines, row):
            cells = line.split("\t") if "\t" in line else line.replace(";", " ").split()
            if r >= self.table.rowCount():
                if self.labels is not None:
                    break
                self._insert()
            for c, text in enumerate(cells, column):
                if c < len(self.columns) and self.columns[c].kind != "fixed":
                    text = text.strip()
                    # decimal comma of European spreadsheets
                    if self.columns[c].kind == "number" and text.count(",") == 1 and "." not in text:
                        text = text.replace(",", ".")
                    self.table.item(r, c).setText(text)
        self.table.blockSignals(False)
        self.changed.emit()

    def rows(self, check=True):
        """Rows that are not empty; with check, a wrong value raises ValueError."""
        found = []
        for r in range(self.table.rowCount()):
            row = [self.table.item(r, c).text().strip() for c in range(len(self.columns))]
            if self.labels is None and not any(row):
                continue
            if check:
                for column, value in zip(self.columns, row):
                    if column.kind != "fixed":
                        schema.check(column, value, self.document)
            found.append(row)
        return found


class Fields(QWidget):
    """Labelled values below each other."""
    changed = Signal()

    def __init__(self, columns, document, row=()):
        super().__init__()
        self.columns, self.document, self.edits = columns, document, []
        layout = QFormLayout(self)
        for i, column in enumerate(columns):
            value = str(row[i]) if len(row) > i else ""
            choices = choices_of(column, document)
            if choices or column.names_from:
                edit = QComboBox()
                edit.setEditable(True)
                edit.addItems(choices)
                edit.setCurrentText(value)
                edit.currentTextChanged.connect(lambda *_: self.changed.emit())
            else:
                edit = QLineEdit(value)
                edit.textChanged.connect(lambda *_: self.changed.emit())
            self.edits.append(edit)
            layout.addRow(column.label, edit)

    def set_row(self, row):
        for edit, value in zip(self.edits, row):
            (edit.setCurrentText if isinstance(edit, QComboBox) else edit.setText)(str(value))

    def row(self, check=True):
        found = [(e.currentText() if isinstance(e, QComboBox) else e.text()).strip()
                 for e in self.edits]
        if check:
            for column, value in zip(self.columns, found):
                schema.check(column, value, self.document)
        return found


class Form(QDialog):
    """Base: on OK, ``write`` changes the document in one step that can be undone."""

    def __init__(self, window, title, size=(860, 560)):
        super().__init__(window)
        self.window_, self.document = window, window.document
        self.setWindowTitle(title)
        self.resize(*size)
        self.body = QVBoxLayout()
        self.problem = QLabel("")
        self.problem.setStyleSheet("color: #b00020")
        self.problem.setWordWrap(True)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addLayout(self.body, 1)
        layout.addWidget(self.problem)
        layout.addWidget(buttons)

    def write(self, document):
        raise NotImplementedError

    def accept(self):
        try:
            self.window_.change(self.windowTitle(), self.write)
        except ValueError as error:
            self.problem.setText(f"Not saved: {error}")
            return
        super().accept()


class NamedForm(Form):
    """Form of an object with a name; name=None makes a new one."""
    section = None

    def __init__(self, window, name=None, size=(860, 560)):
        self.category = objects.CATEGORY[self.section]
        self.old = name
        document = window.document
        shown = name or objects.free_name(document, self.category, objects.PREFIX[self.section])
        super().__init__(window, f"{self.category[0].upper()}{self.category[1:]} {shown}", size)
        self.name = QLineEdit(shown)
        bar = QHBoxLayout()
        bar.addWidget(QLabel("Name"))
        bar.addWidget(self.name)
        self.head = bar
        self.body.addLayout(bar)

    def write(self, document):
        name = self.name.text().strip()
        objects.check_name(document, self.category, name, self.old)
        if self.old and self.old != name:
            objects.rename(document, self.category, self.old, name)
        self.write_object(document, name)
        self.saved_name = name


def small_plot():
    plot = pg.PlotWidget()
    plot.showGrid(x=True, y=True, alpha=0.25)
    plot.setMinimumWidth(300)
    return plot


def beside(*widgets):
    row = QHBoxLayout()
    for widget in widgets:
        row.addWidget(widget, 1)
    return row


def floats(rows, *columns):
    """Columns of the rows that are complete numbers, for a preview."""
    good = []
    for row in rows:
        try:
            good.append([data.hours(row[c]) if ":" in row[c] else float(row[c]) for c in columns])
        except ValueError:
            continue
    return np.array(good, dtype=float).reshape(-1, len(columns)).T


# ---- series, curves, patterns, transects

class SeriesForm(NamedForm):
    section = "TIMESERIES"

    def __init__(self, window, name=None):
        super().__init__(window, name)
        file, rows = data.read_series(self.document, name) if name else (None, [["", "0:00", "0"]])
        self.inside, self.outside = QRadioButton("Values below"), QRadioButton("External file")
        self.file = QLineEdit(file or "")
        browse = QPushButton("Browse…")
        browse.setAutoDefault(False)
        browse.clicked.connect(self._browse)
        for widget in (self.inside, self.outside, self.file, browse):
            self.head.addWidget(widget)
        self.grid = Grid([Column("Date (m/d/y), optional", "text"), Column("Time (h or h:mm)", "text"),
                          Column("Value")], self.document, rows)
        self.plot = small_plot()
        self.plot.setLabel("bottom", "Hours")
        self.body.addLayout(beside(self.grid, self.plot), 1)
        self.grid.changed.connect(self.draw)
        self.outside.toggled.connect(lambda on: self.grid.setEnabled(not on))
        (self.outside if file else self.inside).setChecked(True)
        self.draw()

    def _browse(self):
        path, _ = QFileDialog.getOpenFileName(self, "Time series file")
        if path:
            self.file.setText(path)
            self.outside.setChecked(True)

    def draw(self):
        from datetime import datetime

        x, y, day, first = [], [], 0.0, None
        for when, time, value in self.grid.rows(check=False):
            try:
                if when:
                    now = datetime.strptime(when.replace("-", "/"), "%m/%d/%Y")
                    first = first or now
                    day = (now - first).days * 24.0
                x.append(day + data.hours(time))
                y.append(float(value))
            except ValueError:
                x = x[:len(y)]
        self.plot.clear()
        self.plot.plot(x, y, pen=pg.mkPen(COLORS[0], width=2), symbol="o", symbolSize=4,
                       symbolBrush=COLORS[0], symbolPen=None)

    def write_object(self, document, name):
        file = self.file.text().strip() if self.outside.isChecked() else None
        if self.outside.isChecked() and not file:
            raise ValueError("choose the file")
        data.write_series(document, name, file, self.grid.rows())


class CurveForm(NamedForm):
    section = "CURVES"

    def __init__(self, window, name=None, kind="STORAGE"):
        super().__init__(window, name)
        kind, points = data.read_curve(self.document, name) if name else (kind, [["0", "0"]])
        self.kind = QComboBox()
        self.kind.addItems(list(data.CURVE_TYPES))
        self.kind.setCurrentText(kind)
        self.head.addWidget(QLabel("Type"))
        self.head.addWidget(self.kind)
        self.grid, self.plot = Grid(numbers("X", "Y"), self.document, points), small_plot()
        self.body.addLayout(beside(self.grid, self.plot), 1)
        self.grid.changed.connect(self.draw)
        self.kind.currentTextChanged.connect(self.draw)
        self.draw()

    def draw(self, *_):
        kind = self.kind.currentText()
        titles = data.CURVE_TYPES[kind]
        self.grid.table.setHorizontalHeaderLabels(titles)
        for side, title in zip(("bottom", "left"), titles):
            self.plot.setLabel(side, title)
        x, y = floats(self.grid.rows(check=False), 0, 1)
        self.plot.clear()
        if kind in ("PUMP1", "PUMP2") and len(x):  # the flow stays the same within a step
            self.plot.plot(np.repeat(np.concatenate([[0], x]), 2)[1:-1], np.repeat(y, 2),
                           pen=pg.mkPen(COLORS[0], width=2))
        else:
            self.plot.plot(x, y, pen=pg.mkPen(COLORS[0], width=2), symbol="o", symbolSize=5,
                           symbolBrush=COLORS[0], symbolPen=None)

    def write_object(self, document, name):
        data.write_curve(document, name, self.kind.currentText(), self.grid.rows())


class PatternForm(NamedForm):
    section = "PATTERNS"

    def __init__(self, window, name=None):
        super().__init__(window, name, (760, 560))
        kind, factors = data.read_pattern(self.document, name) if name else ("HOURLY", ["1.0"] * 24)
        self.kind = QComboBox()
        self.kind.addItems(list(data.PATTERN_TYPES))
        self.kind.setCurrentText(kind)
        self.head.addWidget(QLabel("Type"))
        self.head.addWidget(self.kind)
        self.plot = small_plot()
        self.plot.setLabel("left", "Factor")
        self.grid = Grid(numbers("Factor"), self.document, labels=[])
        self.body.addLayout(beside(self.grid, self.plot), 1)
        self.grid.changed.connect(self.draw)
        self.kind.currentTextChanged.connect(lambda *_: self.fill([]))
        self.fill(factors)

    def fill(self, factors):
        labels = data.PATTERN_TYPES[self.kind.currentText()]
        self.grid.labels = labels
        old = factors or [r[0] for r in self.grid.rows(check=False)]
        self.grid.set_rows([[v] for v in (old + ["1.0"] * len(labels))[:len(labels)]])
        self.draw()

    def draw(self):
        y = floats(self.grid.rows(check=False), 0)[0]
        self.plot.clear()
        self.plot.addItem(pg.BarGraphItem(x=np.arange(len(y)), height=y, width=0.8,
                                          brush=COLORS[0], pen=None))
        labels = self.grid.labels
        step = 3 if len(labels) > 12 else 1
        self.plot.getAxis("bottom").setTicks([list(enumerate(labels))[::step]])

    def write_object(self, document, name):
        data.write_pattern(document, name, self.kind.currentText(),
                           [r[0] for r in self.grid.rows()])


class TransectForm(NamedForm):
    section = "TRANSECTS"
    LABELS = ("Roughness, left bank", "Roughness, right bank", "Roughness, channel",
              "Left bank station", "Right bank station", "Meander factor (0: none)",
              "Width factor (0: none)", "Elevation shift")

    def __init__(self, window, name=None):
        super().__init__(window, name, (980, 620))
        fields, points = data.read_transect(self.document, name or "")
        self.fields = Fields(numbers(*self.LABELS), self.document,
                             [fields[k] for k in data.TRANSECT_FIELDS])
        self.grid = Grid(numbers("Station", "Elevation"), self.document, points)
        self.plot = small_plot()
        self.plot.setLabel("bottom", "Station")
        self.plot.setLabel("left", "Elevation")
        self.body.addLayout(beside(self.grid, self.fields, self.plot), 1)
        self.grid.changed.connect(self.draw)
        self.fields.changed.connect(self.draw)
        self.draw()

    def draw(self):
        x, y = floats(self.grid.rows(check=False), 0, 1)
        self.plot.clear()
        self.plot.plot(x, y, pen=pg.mkPen(COLORS[0], width=2), symbol="o", symbolSize=4,
                       symbolBrush=COLORS[0], symbolPen=None)
        row = self.fields.row(check=False)
        for value in floats([row], 3, 4).ravel():
            self.plot.addItem(pg.InfiniteLine(value, 90, pen=pg.mkPen(COLORS[1],
                                                                      style=Qt.DashLine)))

    def write_object(self, document, name):
        fields = dict(zip(data.TRANSECT_FIELDS, self.fields.row()))
        data.write_transect(document, name, fields, self.grid.rows())


# ---- cross-sections

SHAPES = {  # shape: names of its dimensions
    **dict.fromkeys(("CIRCULAR", "EGG", "HORSESHOE", "GOTHIC", "CATENARY", "SEMIELLIPTICAL",
                     "BASKETHANDLE", "SEMICIRCULAR"), ("Depth",)),
    "FORCE_MAIN": ("Depth", "Roughness height or C-factor"),
    "FILLED_CIRCULAR": ("Depth", "Filled depth"),
    **dict.fromkeys(("RECT_CLOSED", "RECT_OPEN", "TRIANGULAR", "PARABOLIC", "HORIZ_ELLIPSE",
                     "VERT_ELLIPSE", "ARCH"), ("Depth", "Top width")),
    "TRAPEZOIDAL": ("Depth", "Bottom width", "Left slope (run/rise)", "Right slope (run/rise)"),
    "POWER": ("Depth", "Top width", "Exponent"),
    "RECT_TRIANGULAR": ("Depth", "Top width", "Triangle height"),
    "RECT_ROUND": ("Depth", "Top width", "Bottom radius"),
    "MODBASKETHANDLE": ("Depth", "Base width", "Top radius"),
    "IRREGULAR": (), "CUSTOM": ("Depth",), "STREET": (), "DUMMY": ()}
FOR_SECTION = {"ORIFICES": ("CIRCULAR", "RECT_CLOSED"),
               "WEIRS": ("RECT_OPEN", "TRIANGULAR", "TRAPEZOIDAL")}


def outline(shape, g):
    """Points of the outline for a preview, or None for shapes given by tables."""
    d, w = g[0], g[1]
    if d <= 0:
        return None
    t = np.linspace(0, 2 * np.pi, 121)
    if shape in ("CIRCULAR", "FORCE_MAIN", "FILLED_CIRCULAR"):
        return d / 2 * np.sin(t), d / 2 - d / 2 * np.cos(t)
    if shape in ("HORIZ_ELLIPSE", "VERT_ELLIPSE") and w > 0:
        return w / 2 * np.sin(t), d / 2 - d / 2 * np.cos(t)
    if shape in ("RECT_CLOSED", "RECT_OPEN") and w > 0:
        x, y = [-w / 2, -w / 2, w / 2, w / 2], [d, 0, 0, d]
        return (x + x[:1], y + y[:1]) if shape == "RECT_CLOSED" else (x, y)
    if shape == "TRIANGULAR" and w > 0:
        return [-w / 2, 0, w / 2], [d, 0, d]
    if shape == "TRAPEZOIDAL" and w >= 0:
        return [-w / 2 - g[2] * d, -w / 2, w / 2, w / 2 + g[3] * d], [d, 0, 0, d]
    if shape in ("PARABOLIC", "POWER") and w > 0:
        x = np.linspace(-1, 1, 81)
        power = 2.0 if shape == "PARABOLIC" else g[2]
        return (w / 2 * x, d * np.abs(x) ** power) if power > 0 else None
    if shape == "RECT_TRIANGULAR" and w > 0:
        return [-w / 2, -w / 2, 0, w / 2, w / 2, -w / 2], [d, g[2], 0, g[2], d, d]
    return None


class ShapeForm(Form):
    """Cross-section of a conduit, orifice or weir."""

    def __init__(self, window, section, name):
        super().__init__(window, f"Cross-section of {name}", (820, 480))
        self.section, self.link = section, name
        row = (self.document.row("XSECTIONS", name) or [name, "CIRCULAR", "1"]) + [""] * 8
        shape = row[1].upper()
        self.shape = QComboBox()
        self.shape.addItems(FOR_SECTION.get(section, list(SHAPES)))
        if self.shape.findText(shape) < 0:
            self.shape.addItem(shape)
        self.shape.setCurrentText(shape)
        document = self.document
        table = shape in ("IRREGULAR", "STREET")
        columns = [*numbers("Geom1", "Geom2", "Geom3", "Geom4"),
                   ref("Transect", "TRANSECTS"), ref("Street", "STREETS"),
                   ref("Shape curve", "CURVES"), *numbers("Barrels", "Culvert code (0: none)")]
        geometry = [row[2], *("" if shape == "CUSTOM" else row[3], row[4], row[5])]
        self.fields = Fields(columns, document, [
            *(["", "", "", ""] if table else geometry), row[2] if shape == "IRREGULAR" else "",
            row[2] if shape == "STREET" else "", row[3] if shape == "CUSTOM" else "",
            row[6] or "1", row[7] or "0"])
        self.plot = small_plot()
        self.plot.setAspectLocked(True)
        left = QWidget()
        layout = QVBoxLayout(left)
        layout.addWidget(self.shape)
        layout.addWidget(self.fields)
        layout.addStretch()
        self.body.addLayout(beside(left, self.plot), 1)
        self.shape.currentTextChanged.connect(self.update_form)
        self.fields.changed.connect(self.draw)
        self.update_form()

    def update_form(self, *_):
        shape = self.shape.currentText()
        names = SHAPES.get(shape, ("Geom1", "Geom2", "Geom3", "Geom4"))
        form = self.fields.layout()
        shown = [i < len(names) for i in range(4)] + [
            shape == "IRREGULAR", shape == "STREET", shape == "CUSTOM",
            self.section == "CONDUITS" and shape not in ("STREET", "DUMMY"),
            self.section == "CONDUITS" and shape not in ("IRREGULAR", "STREET", "DUMMY", "CUSTOM")]
        for i, visible in enumerate(shown):
            form.setRowVisible(i, visible)
            if i < len(names):
                form.labelForField(self.fields.edits[i]).setText(names[i])
        self.draw()

    def draw(self):
        self.plot.clear()
        shape, row = self.shape.currentText(), self.fields.row(check=False)
        if shape == "IRREGULAR" and row[4].upper() in self.document.index("TRANSECTS"):
            _, points = data.read_transect(self.document, row[4])
            found = tuple(floats(points, 0, 1))
        else:
            g = []
            for value in row[:4]:
                try:
                    g.append(float(value or 0))
                except ValueError:
                    g.append(0.0)
            found = outline(shape, g)
        self.plot.setTitle(None if found is not None else "no preview for this shape")
        if found is not None:
            self.plot.plot(*map(np.asarray, found), pen=pg.mkPen(COLORS[0], width=3))
        self.plot.autoRange()

    def write(self, document):
        shape, row = self.shape.currentText(), self.fields.row()
        names = SHAPES.get(shape, ("", "", "", ""))
        for title, value in zip(names, row):
            if data.number(value or "0", title) < 0:
                raise ValueError(f"{title} cannot be negative")
        if names and not float(row[0] or 0):
            raise ValueError("the depth has to be above zero")
        geometry = [(row[i] or "0") if i < len(names) else "0" for i in range(4)]
        if shape in ("IRREGULAR", "STREET", "CUSTOM"):
            table = row[{"IRREGULAR": 4, "STREET": 5, "CUSTOM": 6}[shape]]
            if not table:
                raise ValueError("choose the table that gives the shape")
            geometry = [row[0], table, "0", "0"] if shape == "CUSTOM" else [table, "0", "0", "0"]
        new = [self.link, shape, *geometry]
        if self.section == "CONDUITS":
            new.append(row[7] or "1")
            if row[8] not in ("", "0") and shape not in ("IRREGULAR", "STREET", "CUSTOM"):
                new.append(row[8])
        old = document.row("XSECTIONS", self.link)

        def plain(r):  # equal meaning: trailing zeros and one barrel may be left out
            r = [v.upper() for v in r[:8]] + ["0"] * (8 - len(r[:8]))
            used = {"IRREGULAR": 3, "STREET": 3, "CUSTOM": 4}.get(r[1], 6)
            r[used:6] = ["0"] * (6 - used)
            return [r[1], *(float(v) if schema._is_number(v) else v for v in r[2:6]),
                    r[6] if r[6] != "0" else "1", r[7]]

        if not old or plain(old) != plain(new):
            objects.put_object(document, "XSECTIONS", self.link, [new])


# ---- options and new models

class OptionsForm(Form):
    def __init__(self, window):
        super().__init__(window, "Simulation options", (560, 560))
        tabs, self.tabs = QTabWidget(), {}
        for title, options in data.OPTIONS.items():
            columns = [Column(label, "choice", kind) if isinstance(kind, tuple)
                       else Column(label, "text") for _, label, kind, _ in options]
            fields = Fields(columns, self.document,
                            [self.document.option(key, default) for key, _, _, default in options])
            area = QScrollArea(widgetResizable=True)
            area.setWidget(fields)
            tabs.addTab(area, title)
            self.tabs[title] = fields
        self.body.addWidget(tabs)

    def write(self, document):
        new = {}
        for title, options in data.OPTIONS.items():
            for (key, *_), value in zip(options, self.tabs[title].row(check=False)):
                new[key] = value
        data.write_options(document, new)


class NewModelForm(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("New model")
        general = data.OPTIONS["General"]
        self.title, self.size_ = QLineEdit(), QLineEdit("1000")
        self.units, self.infiltration, self.routing, self.map = (QComboBox() for _ in range(4))
        self.units.addItems(general[0][2])
        self.units.setCurrentText("LPS")
        self.infiltration.addItems(general[1][2])
        self.routing.addItems(general[2][2])
        self.routing.setCurrentText("DYNWAVE")
        self.map.addItems(["Meters", "Feet", "None"])
        layout = QFormLayout(self)
        for label, widget in (("Title", self.title), ("Flow units (these set SI or US units)",
                                                      self.units),
                              ("Infiltration method", self.infiltration),
                              ("Flow routing", self.routing), ("Map units", self.map),
                              ("Width of the map", self.size_)):
            layout.addRow(label, widget)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addRow(buttons)

    def document(self):
        try:
            size = max(float(self.size_.text()), 1.0)
        except ValueError:
            size = 1000.0
        title = self.title.text().replace("[", "(").replace("]", ")")
        return objects.new_model(self.units.currentText(), self.infiltration.currentText(),
                                 self.routing.currentText(), self.map.currentText(), title, size)


# ---- water quality

class PollutantForm(NamedForm):
    section = "POLLUTANTS"
    DEFAULT = ["MG/L", "0.0", "0.0", "0.0", "0.0", "NO", "*", "0.0", "0.0", "0.0"]

    def __init__(self, window, name=None):
        super().__init__(window, name, (520, 460))
        row = self.document.row("POLLUTANTS", name)[1:] if name else []
        self.fields = Fields([
            choice("Units", "MG/L", "UG/L", "#/L"),
            *numbers("Concentration in rain", "Concentration in groundwater",
                     "Concentration in RDII", "Decay coefficient [1/day]"),
            choice("Buildup from snow only", "NO", "YES"), ref("Co-pollutant (*: none)", "POLLUTANTS"),
            *numbers("Co-fraction", "Concentration in dry weather flow",
                     "Initial concentration in the network")],
            self.document, row + self.DEFAULT[len(row):])
        self.body.addWidget(self.fields)
        self.body.addStretch()

    def write_object(self, document, name):
        row = [v or d for v, d in zip(self.fields.row(), self.DEFAULT)]
        if row[6].upper() == name.upper():
            raise ValueError("a pollutant cannot be its own co-pollutant")
        old = document.row("POLLUTANTS", name)
        if not old or (old[1:] + self.DEFAULT[len(old) - 1:]) != row:
            objects.put_object(document, "POLLUTANTS", name, [[name, *row]])


class LandUseForm(NamedForm):
    section = "LANDUSES"

    def __init__(self, window, name=None):
        super().__init__(window, name, (860, 560))
        document = self.document
        row = document.row("LANDUSES", name)[1:] if name else []
        self.fields = Fields(numbers("Street sweeping interval [days] (0: none)",
                                     "Removable fraction of the buildup (0-1)",
                                     "Days since the last sweeping"),
                             document, row + ["0", "0", "0"][len(row):])
        self.pollutants = document.names("POLLUTANTS")

        def rows(section, empty):
            found = {r[1].upper(): r[2:] for r in objects.rows_of(document, section, name or "")
                     if len(r) > 1}
            return [(found.get(p.upper(), []) + empty[len(found.get(p.upper(), [])):])
                    for p in self.pollutants]

        self.empty = {"BUILDUP": ["NONE", "0.0", "0.0", "0.0", "AREA"],
                      "WASHOFF": ["NONE", "0.0", "0.0", "0.0", "0.0"]}
        self.grids = {
            "BUILDUP": Grid([choice("Function", "NONE", "POW", "EXP", "SAT", "EXT"),
                             *numbers("C1 (maximum)", "C2 (rate)"),
                             Column("C3 (power, half time) or time series", "text"),
                             choice("Per", "AREA", "CURB")], document,
                            rows("BUILDUP", self.empty["BUILDUP"]), self.pollutants),
            "WASHOFF": Grid([choice("Function", "NONE", "EXP", "RC", "EMC"),
                             *numbers("Coefficient", "Exponent", "Removal by sweeping [%]",
                                      "Removal by BMP [%]")], document,
                            rows("WASHOFF", self.empty["WASHOFF"]), self.pollutants)}
        tabs = QTabWidget()
        first = QWidget()
        QVBoxLayout(first).addWidget(self.fields)
        first.layout().addStretch()
        for widget, title in ((first, "General"), (self.grids["BUILDUP"], "Buildup"),
                              (self.grids["WASHOFF"], "Washoff")):
            tabs.addTab(widget, title)
        self.body.addWidget(tabs)
        if not self.pollutants:
            self.problem.setText("Add pollutants first to set their buildup and washoff.")

    def write_object(self, document, name):
        general = [v or "0" for v in self.fields.row()]
        if not 0 <= float(general[1]) <= 1:
            raise ValueError("the removable fraction has to be between 0 and 1")
        old = document.row("LANDUSES", name)
        if not old or (old[1:] + ["0", "0", "0"][len(old) - 1:]) != general:
            objects.put_object(document, "LANDUSES", name, [[name, *general]])
        for section, grid in self.grids.items():
            before = {r[1].upper(): r for r in objects.rows_of(document, section, name)
                      if len(r) > 1}
            new, empty = [], self.empty[section]
            for pollutant, row in zip(self.pollutants, grid.rows()):
                row = [v or d for v, d in zip(row, empty)]
                row[0] = row[0].upper()
                if section == "BUILDUP" and row[0] == "EXT":
                    if row[3].upper() not in document.index("TIMESERIES"):
                        raise ValueError(f"Buildup of {pollutant}: C3 has to name a time series")
                elif section == "BUILDUP" and data.number(row[3], f"Buildup of {pollutant}") < 0:
                    raise ValueError(f"Buildup of {pollutant}: C3 cannot be negative")
                for value in row[1:3] if section == "BUILDUP" else row[1:2] + row[3:]:
                    if float(value) < 0:
                        raise ValueError(f"{section.capitalize()} of {pollutant}: "
                                         "a value cannot be negative")
                if section == "WASHOFF" and max(map(float, row[3:])) > 100:
                    raise ValueError(f"Washoff of {pollutant}: a removal cannot exceed 100 %")
                had = before.get(pollutant.upper())
                if had and had[2:] + empty[len(had) - 2:] == row:
                    new.append(had)
                elif had or row[0] != "NONE":
                    new.append([name, pollutant, *row])
            order = list(before)
            new.sort(key=lambda r: order.index(r[1].upper()) if r[1].upper() in order else 999)
            objects.put_object(document, section, name, new)


class MatrixForm(Form):
    """Subcatchments against land uses (COVERAGES) or pollutants (LOADINGS)."""

    def __init__(self, window, section):
        cover = section == "COVERAGES"
        super().__init__(window, "Land uses of the subcatchments [%]" if cover
                         else "Initial buildup in the subcatchments [mass per area]")
        self.section = section
        document = self.document
        self.names = document.names("LANDUSES" if cover else "POLLUTANTS")
        self.rows = document.names("SUBCATCHMENTS")
        self.before = {}
        for *_, row in document.rows(section):
            for key, value in zip(row[1::2], row[2::2]):
                self.before[row[0].upper(), key.upper()] = value
        self.grid = Grid(numbers(*self.names), document,
                         [[self.before.get((s.upper(), n.upper()), "") for n in self.names]
                          for s in self.rows], self.rows)
        self.body.addWidget(self.grid)
        if not self.names:
            self.problem.setText(f"Add {'land uses' if cover else 'pollutants'} first.")

    def write(self, document):
        for name, row in zip(self.rows, self.grid.rows()):
            pairs = [(k, v) for k, v in zip(self.names, row) if v]
            if any(float(v) < 0 for _, v in pairs):
                raise ValueError(f"{name}: a value cannot be negative")
            if self.section == "COVERAGES" and sum(float(v) for _, v in pairs) > 100.0001:
                raise ValueError(f"{name}: the land uses add up to more than 100 %")
            old = {k: v for (s, k), v in self.before.items() if s == name.upper()}
            if old != {k.upper(): v for k, v in pairs}:
                objects.put_object(document, self.section, name, [[name, k, v] for k, v in pairs])


class NodeForm(Form):
    """External inflows and treatment at a node."""

    def __init__(self, window, name):
        super().__init__(window, f"Inflows and treatment at {name}", (980, 520))
        document, self.node = self.document, name
        self.pollutants = document.names("POLLUTANTS")
        self.what = ["FLOW", *self.pollutants]

        def rows(section, names, empty):
            found = {r[1].upper(): self._plain(section, r)
                     for r in objects.rows_of(document, section, name) if len(r) > 1}
            return [found.get(n.upper(), []) + empty[len(found.get(n.upper(), [])):] for n in names]

        self.empty = {"INFLOWS": ["", "", "1.0", "1.0", "", ""], "DWF": ["", "", "", "", ""]}
        series, pattern = ref("Time series", "TIMESERIES"), ref("Pattern", "PATTERNS")
        self.direct = Grid([series, choice("Type (pollutants)", "CONCEN", "MASS", "FLOW"),
                            *numbers("Units factor (MASS)", "Scale factor", "Baseline"), pattern],
                           document, rows("INFLOWS", self.what, self.empty["INFLOWS"]), self.what)
        self.dry = Grid([*numbers("Average value"), *(ref(f"Pattern {i}", "PATTERNS")
                                                      for i in range(1, 5))],
                        document, rows("DWF", self.what, self.empty["DWF"]), self.what)
        rdii = objects.rows_of(document, "RDII", name)
        self.rdii = Fields([ref("Unit hydrograph (empty: none)", "HYDROGRAPHS"),
                            *numbers("Sewershed area")], document, rdii[0][1:] if rdii else [])
        treat = {}
        for row in objects.rows_of(document, "TREATMENT", name):
            treat[row[1].upper()] = " ".join(row[2:])
        self.treat_before = treat
        self.treatment = Grid([Column("Expression, e.g. C = BOD * exp(-0.05*HRT) or R = 0.5",
                                      "text")], document,
                              [[treat.get(p.upper(), "")] for p in self.pollutants], self.pollutants)
        tabs = QTabWidget()
        for widget, title in ((self.direct, "Direct"), (self.dry, "Dry weather"),
                              (self.rdii, "Rainfall derived (RDII)"),
                              (self.treatment, "Treatment")):
            tabs.addTab(widget, title)
        self.body.addWidget(tabs)

    @staticmethod
    def _plain(section, row):
        """Values after the constituent, as the form shows them."""
        row = row[2:8] if section == "INFLOWS" else row[2:7]
        if section == "INFLOWS" and len(row) > 1:
            row[1] = next((k for k in ("CONCEN", "MASS", "FLOW") if row[1].upper().startswith(k)),
                          row[1])
        return row

    def _write(self, document, section, names, rows, complete):
        old = {r[1].upper(): r for r in objects.rows_of(document, section, self.node) if len(r) > 1}
        new = []
        for name, row in zip(names, rows):
            had = old.get(name.upper())
            empty = self.empty[section]
            plain = self._plain(section, had) if had else []
            if had and plain + empty[len(plain):] == row:
                new.append(had)
            else:
                made = complete(name, row)
                if made:
                    new.append([self.node, name, *made])
        order = list(old)
        new.sort(key=lambda r: order.index(r[1].upper()) if r[1].upper() in order else 999)
        objects.put_object(document, section, self.node, new)

    def write(self, document):
        def direct(name, row):
            series, kind, factor, scale, base, pattern = row
            if not series and not float(base or 0):
                return None
            kind = "FLOW" if name == "FLOW" else (kind.upper() or "CONCEN")
            if name != "FLOW" and kind == "FLOW":
                raise ValueError(f"{name}: the type has to be CONCEN or MASS")
            if kind == "MASS" and float(factor or 1) <= 0:
                raise ValueError(f"{name}: the units factor has to be above zero")
            return [series, kind, factor or "1.0", scale or "1.0", base or "0",
                    *([pattern] if pattern else [])]

        def dry(name, row):
            if not float(row[0] or 0):
                return None
            while row and not row[-1]:
                row = row[:-1]
            return row

        self._write(document, "INFLOWS", self.what, self.direct.rows(), direct)
        self._write(document, "DWF", self.what, self.dry.rows(), dry)
        unit, area = self.rdii.row()
        if unit and float(area or 0) < 0:
            raise ValueError("the sewershed area cannot be negative")
        objects.put_object(document, "RDII", self.node, [[self.node, unit, area or "0"]]
                           if unit else [])
        for pollutant, (text,) in zip(self.pollutants, self.treatment.rows()):
            if text == self.treat_before.get(pollutant.upper(), ""):
                continue
            if text and (text[0].upper() not in "RC" or text[1:].strip()[:1] != "="):
                raise ValueError(f"Treatment of {pollutant}: start with 'C =' or 'R ='")
            objects.put_rows(document, "TREATMENT", lambda r, p=pollutant: len(r) > 1 and
                             r[0].upper() == self.node.upper() and r[1].upper() == p.upper(),
                             [[self.node, pollutant, *text.split()]] if text else [])


# ---- LID

class LidForm(NamedForm):
    section = "LID_CONTROLS"

    def __init__(self, window, name=None):
        super().__init__(window, name, (620, 680))
        document = self.document
        kind, layers, removals = data.read_lid(document, name) if name else ("BC", {}, {})
        self.kind = QComboBox()
        for code, (title, _) in data.LID_TYPES.items():
            self.kind.addItem(title, code)
        self.kind.setCurrentIndex(max(self.kind.findData(kind), 0))
        self.head.addWidget(QLabel("Type"))
        self.head.addWidget(self.kind)
        self.layers, self.boxes = {}, {}
        inner = QWidget()
        column = QVBoxLayout(inner)
        titles = {"SURFACE": "Surface", "PAVEMENT": "Pavement", "SOIL": "Soil",
                  "STORAGE": "Storage", "DRAIN": "Drain", "DRAINMAT": "Drainage mat"}
        self.defaults = data.lid_layers(document)
        for layer, described in self.defaults.items():
            columns = [ref(label, "CURVES") if label.startswith("Control curve")
                       else choice(label, "NO", "YES") if label.startswith("Covered")
                       else Column(label) for label, _ in described]
            values = layers.get(layer, [])
            fallback = [v for _, v in described]
            if name and layer not in layers:
                fallback[0] = "0"  # the control does without this layer
            fields = Fields(columns, document, values + fallback[len(values):])
            box = QGroupBox(titles[layer])
            QVBoxLayout(box).addWidget(fields)
            self.layers[layer], self.boxes[layer] = fields, box
        for layer in ("SURFACE", "PAVEMENT", "SOIL", "STORAGE", "DRAINMAT", "DRAIN"):
            column.addWidget(self.boxes[layer])
        self.pollutants = document.names("POLLUTANTS")
        self.removals = Grid(numbers("Removal in drain flow [%]"), document,
                             [[removals.get(p.upper(), "")] for p in self.pollutants],
                             self.pollutants)
        self.removals.setMinimumHeight(140)
        self.boxes["REMOVALS"] = QGroupBox("Pollutant removal")
        QVBoxLayout(self.boxes["REMOVALS"]).addWidget(self.removals)
        column.addWidget(self.boxes["REMOVALS"])
        column.addStretch()
        area = QScrollArea(widgetResizable=True)
        area.setWidget(inner)
        self.body.addWidget(area, 1)
        self.kind.currentIndexChanged.connect(self.show_layers)
        self.show_layers()

    def show_layers(self, *_):
        used = data.LID_TYPES[self.kind.currentData()][1]
        for layer, box in self.boxes.items():
            box.setVisible(layer in used or
                           (layer == "REMOVALS" and "DRAIN" in used and bool(self.pollutants)))

    def write_object(self, document, name):
        kind = self.kind.currentData()
        layers = {k: self.layers[k].row() for k in data.LID_TYPES[kind][1]}
        removals = {p: r[0] for p, r in zip(self.pollutants, self.removals.rows())}
        data.write_lid(document, name, kind, layers, removals)


class LidUsageForm(Form):
    """LID units of a subcatchment."""

    def __init__(self, window, name):
        super().__init__(window, f"LID units in {name}", (1120, 420))
        self.name = name
        si = objects.is_si(self.document)
        area, length = ("m²", "m") if si else ("ft²", "ft")
        self.rows = [r[1:] for r in objects.rows_of(self.document, "LID_USAGE", name)]
        self.grid = Grid([
            ref("LID control", "LID_CONTROLS"),
            *numbers("Number", f"Area of each [{area}]", f"Width [{length}]",
                     "Initially saturated [%]", "Impervious area treated [%]",
                     "Outflow to pervious area (1/0)"),
            Column("Report file", "text"),
            ref("Drain to", *objects.NODE_SECTIONS, "SUBCATCHMENTS"),
            *numbers("Pervious area treated [%]")], self.document, self.rows)
        self.body.addWidget(self.grid)
        self.body.addWidget(QLabel("The area of the units is part of the area of the subcatchment. "
                                   "Units that take the whole subcatchment need 0 for the treated "
                                   "impervious area."))
        if not self.document.names("LID_CONTROLS"):
            self.problem.setText("Add a LID control first.")

    def write(self, document):
        new, total, treated = [], 0.0, 0.0
        for i, row in enumerate(self.grid.rows(), 1):
            if not row[0]:
                raise ValueError(f"row {i}: choose the LID control")
            row[1:7] = [v or d for v, d in zip(row[1:7], ("1", "0", "0", "0", "0", "0"))]
            if not row[1].isdigit():
                raise ValueError(f"row {i}: the number of units has to be a whole number")
            if any(float(v) < 0 for v in row[1:7]) or max(float(row[4]), float(row[5])) > 100:
                raise ValueError(f"row {i}: a value is out of range")
            total += float(row[1]) * float(row[2])
            treated += float(row[5])
            size = 7
            if row[9] not in ("", "0"):
                size = 10
            elif row[8] not in ("", "*"):
                size = 9
            elif row[7] not in ("", "*"):
                size = 8
            old = self.rows[i - 1] if i <= len(self.rows) else []
            size = max(size, len(old))
            row = [v or d for v, d in zip(row, ("",) * 7 + ("*", "*", "0"))][:size]
            new.append([self.name, *row])
        catchment = float(document.row("SUBCATCHMENTS", self.name)[3]) * (
            10000.0 if objects.is_si(document) else 43560.0)
        if total > catchment * 1.0001:
            raise ValueError(f"the units take {total:.6g}, but the subcatchment has "
                             f"only {catchment:.6g}")
        if treated > 100.0001:
            raise ValueError("more than 100 % of the impervious area is treated")
        objects.put_object(document, "LID_USAGE", self.name, new)


DATA_FORMS = {"TIMESERIES": SeriesForm, "CURVES": CurveForm, "PATTERNS": PatternForm,
              "TRANSECTS": TransectForm, "POLLUTANTS": PollutantForm, "LANDUSES": LandUseForm,
              "LID_CONTROLS": LidForm}


def ask(parent, title, text):
    return QMessageBox.question(parent, title, text) == QMessageBox.Yes


# ---- comparison, GIS export, control script

class CompareDialog(QDialog):
    def __init__(self, parent, name, changes):
        super().__init__(parent)
        self.setWindowTitle(f"Changes from {name} to the open model")
        self.resize(1000, 560)
        self.changes = changes
        titles = ("Section", "Object", "Change", f"In {name}", "In the open model")
        self.table = QTableWidget(len(changes), 5)
        self.table.setHorizontalHeaderLabels(titles)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.horizontalHeader().setStretchLastSection(True)
        for r, change in enumerate(changes):
            for c, text in enumerate(change):
                self.table.setItem(r, c, QTableWidgetItem(text))
        for c, width in enumerate((140, 130, 80, 310)):
            self.table.setColumnWidth(c, width)
        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        save = buttons.addButton("Export CSV…", QDialogButtonBox.ActionRole)
        save.clicked.connect(self.export)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(f"{len(changes)} differences. Layout and comments do not count."))
        layout.addWidget(self.table)
        layout.addWidget(buttons)

    def write(self, path):
        import csv

        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.writer(f)
            writer.writerow(["section", "object", "change", "before", "after"])
            writer.writerows(self.changes)

    def export(self):
        path, _ = QFileDialog.getSaveFileName(self, "Export", "changes.csv", "Data table (*.csv)")
        if path:
            try:
                self.write(path)
            except OSError as error:
                QMessageBox.warning(self, "Export", str(error))


class GisDialog(QDialog):
    KINDS = ("Shapefiles, coordinates of the model", "GeoJSON, WGS 84", "Web map (one HTML page)")

    def __init__(self, parent, crs):
        super().__init__(parent)
        self.setWindowTitle("Export for GIS")
        self.kind, self.crs = QComboBox(), QLineEdit(crs)
        self.kind.addItems(self.KINDS)
        note = QLabel("The coordinate system is not stored in a SWMM model: enter the one that the "
                      "coordinates are in, for example EPSG:3765 for HTRS96/TM. Peaks are included "
                      "if there are results. The web map loads its background from OpenStreetMap.")
        note.setWordWrap(True)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QFormLayout(self)
        layout.addRow("Format", self.kind)
        layout.addRow("Coordinate system", self.crs)
        layout.addRow(note)
        layout.addRow(buttons)


class ScriptDialog(QDialog):
    """Editor for the script of a run that PySWMM controls."""

    def __init__(self, parent, text):
        super().__init__(parent)
        self.setWindowTitle("Run with Python control (PySWMM)")
        self.resize(780, 620)
        self.edit = QPlainTextEdit(text)
        self.edit.setFont(QFontDatabase.systemFont(QFontDatabase.FixedFont))
        self.edit.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.problem = QLabel("This run uses the engine inside PySWMM (EPA 5.2.4), not the engine "
                              "of this fork. The script has the same rights as you: run only "
                              "scripts that you trust.")
        self.problem.setWordWrap(True)
        buttons = QDialogButtonBox(QDialogButtonBox.Cancel)
        for name, slot in (("Open…", self.open), ("Save…", self.save), ("Run", self.run)):
            role = QDialogButtonBox.AcceptRole if name == "Run" else QDialogButtonBox.ActionRole
            button = buttons.addButton(name, role)
            button.setAutoDefault(False)
            if name != "Run":
                button.clicked.connect(lambda *_, s=slot: s())
        buttons.accepted.connect(self.run)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(self.edit)
        layout.addWidget(self.problem)
        layout.addWidget(buttons)

    def open(self):
        path, _ = QFileDialog.getOpenFileName(self, "Open script", "", "Python (*.py)")
        if path:
            try:
                with open(path, encoding="utf-8") as f:
                    self.edit.setPlainText(f.read())
            except (OSError, UnicodeDecodeError) as error:
                self.problem.setText(str(error))

    def save(self):
        path, _ = QFileDialog.getSaveFileName(self, "Save script", "control.py", "Python (*.py)")
        if path:
            try:
                with open(path, "w", encoding="utf-8") as f:
                    f.write(self.edit.toPlainText())
            except OSError as error:
                self.problem.setText(str(error))

    def run(self):
        try:
            compile(self.edit.toPlainText(), "control script", "exec")
        except SyntaxError as error:
            self.problem.setText(f"Line {error.lineno}: {error.msg}")
            return
        self.accept()
