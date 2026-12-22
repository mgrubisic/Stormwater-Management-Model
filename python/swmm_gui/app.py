"""Main window."""
import json
import sys
from pathlib import Path

import numpy as np
from PySide6.QtCore import QProcess, QProcessEnvironment, QSettings, Qt, QTimer
from PySide6.QtGui import QAction, QColor, QFontDatabase, QKeySequence, QUndoCommand, QUndoStack
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDockWidget, QFileDialog,
                               QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMainWindow,
                               QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QSlider,
                               QStyledItemDelegate, QTableWidget, QTableWidgetItem, QTabWidget,
                               QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from . import __version__, schema
from .document import Document, is_relative
from .mapview import KIND_OF, MapView, color_of
from .plots import GraphPanel
from .results import Results
from .runner import Run
from .tables import SectionEditor, TablePanel

TITLE = "SWMM (Python interface)"
DEMO = Path(__file__).resolve().parents[1] / "models" / "demo_catchment.inp"
FIRST_VARIABLE = {"node": "Depth", "link": "Flow", "subcatchment": "Runoff"}


class ValueEdit(QUndoCommand):
    def __init__(self, window, section, name, column, value):
        super().__init__(f"change of {name}")
        self.window = window
        self.where = window.document.set_value(section, name, column, value)
        self.key = section, name

    def _put(self, line):
        self.where[0].lines[self.where[1]] = line
        self.window.document_edited(self.key[0])

    def redo(self):
        self._put(self.where[3])

    def undo(self):
        self._put(self.where[2])


class SectionEdit(QUndoCommand):
    def __init__(self, window, name, text):
        super().__init__(f"change of [{name}]")
        self.window, self.name = window, name
        self.before = window.document.snapshot()
        window.document.set_section_text(name, text)
        self.after = window.document.snapshot()

    def _put(self, snapshot):
        self.window.document.restore(snapshot)
        self.window.document_edited(None)

    def redo(self):
        self._put(self.after)

    def undo(self):
        self._put(self.before)


class PropertyDelegate(QStyledItemDelegate):
    """Lists for values with a fixed choice or names of other objects."""

    def createEditor(self, parent, option, index):
        choices = index.data(Qt.UserRole + 1)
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


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.resize(1360, 860)
        self.document = Document()
        self.results, self.run_files, self.process, self.selected = None, None, None, None
        self.outdated, self.pending = False, None
        self.settings = QSettings("swmm-python-gui", "swmm-python-gui")
        self.undo = QUndoStack(self)
        self.undo.cleanChanged.connect(self._title)
        self._build_center()
        self._build_docks()
        self._build_menus()
        self.poll = QTimer(self, interval=150)
        self.poll.timeout.connect(self._progress)
        self.play_timer = QTimer(self, interval=120)
        self.play_timer.timeout.connect(self._next_period)
        self.show_document()

    # ---- construction
    def _build_center(self):
        self.map, self.graph, self.table = MapView(), GraphPanel(), TablePanel()
        self.color_boxes = {}
        bar = QHBoxLayout()
        for kind in ("subcatchment", "link", "node"):
            box = QComboBox()
            box.setMinimumWidth(130)
            box.currentIndexChanged.connect(self.color_map)
            self.color_boxes[kind] = box
            bar.addWidget(QLabel(f"{kind.capitalize()}s:"))
            bar.addWidget(box)
        labels, fit = QCheckBox("Names"), QPushButton("Whole network")
        labels.toggled.connect(self.map.show_labels)
        self.name_check = labels
        fit.clicked.connect(self.map.fit)
        bar.addStretch()
        bar.addWidget(labels)
        bar.addWidget(fit)
        self.slider, self.moment = QSlider(Qt.Horizontal), QLabel("no results")
        self.play = QPushButton("Play")
        self.play.setCheckable(True)
        self.play.toggled.connect(self._play)
        self.slider.valueChanged.connect(self.color_map)
        times = QHBoxLayout()
        times.addWidget(self.play)
        times.addWidget(self.slider, 1)
        times.addWidget(self.moment)
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.addLayout(bar)
        layout.addWidget(self.map, 1)
        layout.addLayout(times)

        self.report, self.jump = QPlainTextEdit(readOnly=True), QComboBox()
        self.report.setFont(QFontDatabase.systemFont(QFontDatabase.FixedFont))
        self.report.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.jump.activated.connect(self._jump)
        report = QWidget()
        layout = QVBoxLayout(report)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.addWidget(self.jump)
        layout.addWidget(self.report)

        self.tabs = QTabWidget()
        for widget, title in ((page, "Map"), (self.graph, "Graph"), (self.table, "Table"),
                              (report, "Report")):
            self.tabs.addTab(widget, title)
        self.setCentralWidget(self.tabs)
        self.map.picked.connect(self.select)
        self.map.activated.connect(self.plot_object)
        for panel in (self.graph, self.table):
            panel.message.connect(self.say)
        self.bar = QProgressBar()
        self.bar.setMaximumWidth(220)
        self.bar.hide()
        self.state = QLabel()
        self.statusBar().addPermanentWidget(self.bar)
        self.statusBar().addPermanentWidget(self.state)

    def _build_docks(self):
        self.tree, self.filter = QTreeWidget(), QLineEdit()
        self.tree.setHeaderHidden(True)
        self.tree.currentItemChanged.connect(self._tree_moved)
        self.tree.itemDoubleClicked.connect(self._tree_double)
        self.filter.setPlaceholderText("Find an object…")
        self.filter.setClearButtonEnabled(True)
        self.filter.textChanged.connect(self._filter)
        left = QWidget()
        layout = QVBoxLayout(left)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.addWidget(self.filter)
        layout.addWidget(self.tree)
        self.properties = QTableWidget(0, 2)
        self.properties.setHorizontalHeaderLabels(["Property", "Value"])
        self.properties.verticalHeader().hide()
        self.properties.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.properties.horizontalHeader().setStretchLastSection(True)
        self.properties.setItemDelegate(PropertyDelegate(self))
        self.properties.itemChanged.connect(self._property_edited)
        plot = QPushButton("Graph of this object")
        plot.clicked.connect(lambda: self.selected and self.plot_object(*self.selected))
        right = QWidget()
        layout = QVBoxLayout(right)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.addWidget(self.properties)
        layout.addWidget(plot)
        self.docks = []
        for title, widget, side, width in (("Project", left, Qt.LeftDockWidgetArea, 250),
                                           ("Properties", right, Qt.RightDockWidgetArea, 330)):
            dock = QDockWidget(title, self)
            dock.setObjectName(title)
            dock.setWidget(widget)
            self.addDockWidget(side, dock)
            self.resizeDocks([dock], [width], Qt.Horizontal)
            self.docks.append(dock)

    def _build_menus(self):
        def action(menu, text, slot, shortcut=None):
            item = QAction(text, self)
            item.triggered.connect(lambda *_: slot())
            if shortcut:
                item.setShortcut(shortcut)
            menu.addAction(item)
            return item

        file = self.menuBar().addMenu("&File")
        action(file, "&Open…", self.open_dialog, QKeySequence.Open)
        self.recent = file.addMenu("Open &recent")
        self.recent.aboutToShow.connect(self._recent)
        action(file, "Open &demo model", lambda: self.open(DEMO))
        file.addSeparator()
        self.save_action = action(file, "&Save", self.save, QKeySequence.Save)
        self.save_as_action = action(file, "Save &as…", self.save_as, QKeySequence("Ctrl+Shift+S"))
        file.addSeparator()
        action(file, "E&xit", self.close, QKeySequence.Quit)
        edit = self.menuBar().addMenu("&Edit")
        for item, key in ((self.undo.createUndoAction(self), QKeySequence.Undo),
                          (self.undo.createRedoAction(self), QKeySequence.Redo)):
            item.setShortcut(key)
            edit.addAction(item)
        edit.addSeparator()
        action(edit, "&Section as text…", self.edit_section, QKeySequence("Ctrl+E"))
        run = self.menuBar().addMenu("&Simulation")
        self.run_action = action(run, "&Run", self.start_run, QKeySequence("F9"))
        self.stop_action = action(run, "&Stop", self.stop_run, QKeySequence("Shift+F9"))
        self.stop_action.setEnabled(False)
        view = self.menuBar().addMenu("&View")
        for dock in self.docks:
            view.addAction(dock.toggleViewAction())
        action(self.menuBar().addMenu("&Help"), "&About", self.about)
        toolbar = self.addToolBar("Main")
        toolbar.setObjectName("Main")
        for item in (file.actions()[0], self.save_action, self.run_action, self.stop_action):
            toolbar.addAction(item)

    # ---- document
    def say(self, text):
        self.statusBar().showMessage(text, 12000)

    def _title(self, *_):
        name = self.document.path.name if self.document.path else "no model"
        self.setWindowTitle(f"{name}[*] - {TITLE}")
        self.setWindowModified(not self.undo.isClean())

    def may_discard(self):
        if self.undo.isClean():
            return True
        answer = QMessageBox.question(self, TITLE, "Save the changes to the model?",
                                      QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel)
        return answer == QMessageBox.Discard or (answer == QMessageBox.Save and self.save())

    def open_dialog(self):
        folder = self.settings.value("folder", "")
        path, _ = QFileDialog.getOpenFileName(self, "Open model", folder,
                                              "SWMM input (*.inp);;All files (*)")
        if path:
            self.open(path)

    def open(self, path):
        if self.process:
            self.say("Stop the simulation first")
            return False
        if not self.may_discard():
            return False
        try:
            document = Document.open(path)
        except OSError as error:
            QMessageBox.warning(self, TITLE, str(error))
            return False
        self.document = document
        self.undo.clear()
        self.selected = None
        self.set_results(None)
        self.show_document()
        self.report.setPlainText("")
        self.jump.clear()
        known = [str(document.path)] + [p for p in self._recent_files() if p != str(document.path)]
        self.settings.setValue("recent", json.dumps(known[:8]))
        self.settings.setValue("folder", str(document.path.parent))
        note = f", {self.map.not_drawn} objects have no coordinates" if self.map.not_drawn else ""
        self.say(f"Opened {document.path}{note}")
        return True

    def _recent_files(self):
        try:
            return list(json.loads(self.settings.value("recent", "[]")))
        except (ValueError, TypeError):
            return []

    def _recent(self):
        self.recent.clear()
        for path in self._recent_files():
            self.recent.addAction(path, lambda p=path: self.open(p))

    def save(self, path=None):
        if not path and not self.document.path:
            return False
        if not path and self.document.path == DEMO.resolve():
            return self.save_as()
        try:
            self.document.save(path)
        except (OSError, UnicodeEncodeError) as error:
            QMessageBox.warning(self, TITLE, f"The model was not saved: {error}")
            return False
        self.undo.setClean()
        self._title()
        self.say(f"Saved {self.document.path}")
        return True

    def save_as(self):
        if not self.document.path:
            return False
        path, _ = QFileDialog.getSaveFileName(self, "Save model as", str(self.document.path),
                                              "SWMM input (*.inp)")
        if not path:
            return False
        path = path if Path(path).suffix else path + ".inp"
        old = self.document.path.parent
        if not self.save(path):
            return False
        names = {n for *_, n, out in self.document.external_files() if is_relative(n) and not out}
        if names and self.document.path.parent != old:
            QMessageBox.information(self, TITLE, "The model reads files that stay in the old "
                                    f"folder. Copy them too:\n\n{chr(10).join(sorted(names))}")
        return True

    def show_document(self):
        """Rebuild the project tree and the map from the document."""
        self.tree.blockSignals(True)
        self.tree.clear()
        self.nodes = {}
        for section in dict.fromkeys(s.name for s in self.document.sections if s.name):
            top = QTreeWidgetItem([section])
            top.setData(0, Qt.UserRole, (section, ""))
            self.tree.addTopLevelItem(top)
            if section in schema.OBJECTS:
                names = self.document.names(section)
                top.setText(0, f"{section} ({len(names)})")
                for name in names:
                    child = QTreeWidgetItem(top, [name])
                    child.setData(0, Qt.UserRole, (section, name))
                    self.nodes[section, name.upper()] = child
            else:
                top.setToolTip(0, "Double click to edit as text")
        self.tree.blockSignals(False)
        self._filter(self.filter.text())
        self.map.load(self.document)
        self.map.show_labels(self.name_check.isChecked())
        self.color_map()
        if self.selected and (self.selected[0], self.selected[1].upper()) in self.nodes:
            self.select(*self.selected)
        else:
            self.selected = None
            self.show_properties()
        self._title()

    def document_edited(self, section):
        """After every edit, undo and redo. section: None if anything may have changed."""
        self.document.changed()
        if self.results and not self.outdated:
            self.outdated = True
            self._state()
        if section is None or section == "COORDINATES" or section in schema.LINKS:
            view = self.map.transform(), self.map.mapToScene(self.map.viewport().rect().center())
            self.show_document()
            self.map.setTransform(view[0])
            self.map.centerOn(view[1])
        else:
            self.show_properties()
        self._title()

    # ---- selection and properties
    def _filter(self, text):
        text = text.strip().upper()
        for i in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(i)
            found = 0
            for j in range(top.childCount()):
                hide = bool(text) and text not in top.child(j).text(0).upper()
                top.child(j).setHidden(hide)
                found += not hide
            top.setHidden(bool(text) and not found)
            top.setExpanded(bool(text) and found > 0)

    def _tree_moved(self, item, _=None):
        if item:
            section, name = item.data(0, Qt.UserRole)
            if name:
                self.select(section, name)

    def _tree_double(self, item, _):
        section, name = item.data(0, Qt.UserRole)
        if name:
            self.plot_object(section, name)
        elif section not in schema.OBJECTS:
            self.edit_section(section)

    def select(self, section, name):
        self.selected = section, name
        item = self.nodes.get((section, name.upper()))
        if item and self.tree.currentItem() is not item:
            self.tree.blockSignals(True)
            self.tree.setCurrentItem(item)
            self.tree.blockSignals(False)
        self.map.select(section, name)
        self.map.center_on(section, name)
        self.show_properties()
        self.table.show_object(self.results, KIND_OF[section], name)

    def show_properties(self):
        table = self.properties
        table.blockSignals(True)
        table.setRowCount(0)
        if self.selected:
            section, name = self.selected
            self._property_row(f"{section[:-1] if section.endswith('S') else section}: {name}")
            for part in (section, *schema.related(section)):
                row = self.document.row(part, name)
                if row is None:
                    continue
                columns = schema.columns(part, row, self.document)
                if part != section:
                    self._property_row(part)
                for i, column in enumerate(columns, 1):
                    value = row[i] if len(row) > i else ""
                    self._property_row(column.label, value, (part, name, i), column,
                                       editable=column.kind != "fixed" and i <= len(row))
        table.blockSignals(False)

    def _property_row(self, label, value=None, key=None, column=None, editable=False):
        table, row = self.properties, self.properties.rowCount()
        table.insertRow(row)
        first = QTableWidgetItem(label)
        first.setFlags(Qt.ItemIsEnabled)
        table.setItem(row, 0, first)
        if value is None:  # heading
            font = first.font()
            font.setBold(True)
            first.setFont(font)
            first.setBackground(QColor("#dfe7f1"))
            first.setForeground(QColor("#222222"))
            table.setSpan(row, 0, 1, 2)
            return
        second = QTableWidgetItem(value)
        second.setData(Qt.UserRole, key)
        if editable:
            names = [n for s in column.names_from for n in self.document.names(s)]
            second.setData(Qt.UserRole + 1, list(column.choices) or names)
        else:
            second.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            second.setForeground(QColor("#777777"))
            second.setToolTip("Edit this in the section editor (Ctrl+E)")
        table.setItem(row, 1, second)

    def _property_edited(self, item):
        key = item.data(Qt.UserRole)
        if key:
            # the table is rebuilt by the edit, which must not happen inside its own signal
            QTimer.singleShot(0, lambda text=item.text(): self.set_property(*key, text))

    def set_property(self, section, name, column, value):
        row = self.document.row(section, name)
        value = value.strip()
        if value == (row[column] if len(row) > column else ""):
            return True
        try:
            described = schema.columns(section, row, self.document)[column - 1]
            schema.check(described, value, self.document)
            self.undo.push(ValueEdit(self, section, name, column, value))
            return True
        except ValueError as error:
            self.say(f"Not changed: {error}")
            self.show_properties()
            return False

    def edit_section(self, name=None):
        if not self.document.path:
            self.say("Open a model first")
            return
        name = name or (self.selected[0] if self.selected else "OPTIONS")
        editor = SectionEditor(self.document, name, self)

        def apply(section, text):
            try:
                self.set_section(section, text)
                editor.edit.document().setModified(False)
            except ValueError as error:
                QMessageBox.warning(editor, "Edit input section", f"Not changed: {error}")

        editor.applied.connect(apply)
        editor.exec()

    def set_section(self, section, text):
        if text.rstrip() != self.document.section_text(section).replace("\r\n", "\n").rstrip():
            self.undo.push(SectionEdit(self, section, text))

    # ---- simulation
    def start_run(self):
        if self.process or not self.document.path:
            if not self.process:
                self.say("Open a model first")
            return
        try:
            self.pending = Run(self.document)
        except OSError as error:
            QMessageBox.warning(self, TITLE, str(error))
            return
        self.ran_index = self.undo.index()
        program, arguments = self.pending.command()
        self.process = QProcess(self)
        environment = QProcessEnvironment.systemEnvironment()
        # the packaged program must not hand its own unpacking folder to its child
        environment.insert("PYINSTALLER_RESET_ENVIRONMENT", "1")
        self.process.setProcessEnvironment(environment)
        self.process.setWorkingDirectory(self.pending.cwd)
        self.process.setProcessChannelMode(QProcess.MergedChannels)
        self.process.finished.connect(self._finished)
        self.process.errorOccurred.connect(self._failed_to_start)
        self.process.start(program, arguments)
        self.bar.setRange(0, 100 if self.pending.duration else 0)
        self.bar.setValue(0)
        self.bar.show()
        self.run_action.setEnabled(False)
        self.stop_action.setEnabled(True)
        self.poll.start()
        self.say("Running…")

    def stop_run(self):
        if self.process:
            self.stopped = True
            self.process.kill()

    stopped = False

    def _progress(self):
        if self.pending and self.pending.duration:
            word, rest = self.pending.last_message()
            if word == "at":
                self.bar.setValue(int(100 * float(rest) / self.pending.duration))

    def _failed_to_start(self, error):
        if error == QProcess.FailedToStart:
            self._finished(-1, QProcess.CrashExit)

    def _finished(self, code, _status=None):
        if not self.process:
            return
        output = bytes(self.process.readAll()).decode(errors="replace").strip()
        self.process.deleteLater()
        self.process = None
        self.poll.stop()
        self.bar.hide()
        self.run_action.setEnabled(True)
        self.stop_action.setEnabled(False)
        run, self.pending = self.pending, None
        stopped, self.stopped = self.stopped, False
        word, rest = run.last_message()
        if stopped:
            run.close()
            self.say("The simulation was stopped; earlier results are kept")
            return
        report = run.rpt.read_text(errors="replace") if run.rpt.is_file() else ""
        self.show_report(report or output)
        try:
            if word != "ok" or code:
                raise ValueError(rest if word == "error" else
                                 f"the engine ended with code {code}. {output[-600:]}")
            results = Results(run.out)
        except (OSError, ValueError) as error:
            self.set_results(None)
            run.close()
            self.tabs.setCurrentIndex(3)
            self.say(f"The simulation failed: {error}")
            self.last_error = str(error)
            return
        self.last_error = ""
        self.set_results(results, run)
        self.outdated = self.undo.index() != self.ran_index
        errors = [float(x) for x in rest.split()]
        self.continuity = f"continuity: runoff {errors[0]:.2f} %, flow {errors[1]:.2f} %"
        self._state()
        self.say("The simulation has finished")

    last_error, continuity = "", ""

    def _state(self):
        self.state.setText("" if not self.results else
                           ("Results are older than the model   " if self.outdated else "")
                           + self.continuity)

    def set_results(self, results, run=None):
        self.play.setChecked(False)
        old, self.results, self.run_files = self.run_files, results, run
        self.outdated = False
        for kind, box in self.color_boxes.items():
            before = box.currentText()
            box.blockSignals(True)
            box.clear()
            box.addItem("(none)")
            if results:
                box.addItems([label for label, _ in results.variables[kind]])
                box.setCurrentText(before if box.findText(before) > 0 else FIRST_VARIABLE[kind])
            box.blockSignals(False)
        self.slider.blockSignals(True)
        self.slider.setRange(0, len(results.times) - 1 if results else 0)
        self.slider.setValue(int(np.argmax(results.series("system", "System", 11)))
                             if results else 0)
        self.slider.blockSignals(False)
        self.graph.set_results(results)
        section, name = self.selected or ("RAINGAGES", "")
        self.table.show_object(results, KIND_OF[section], name)
        self.color_map()
        self._state()
        if old:
            old.close()

    # ---- results
    def color_map(self, *_):
        colors, scales = {}, []
        if self.results:
            period = self.slider.value()
            self.moment.setText(str(self.results.times[period]).replace("T", " "))
            sections = {"subcatchment": schema.SUBCATCHMENTS, "node": schema.NODES,
                        "link": schema.LINKS}
            for kind, box in self.color_boxes.items():
                variable = box.currentIndex() - 1
                if variable < 0 or not self.results.names[kind]:
                    continue
                label, unit = self.results.variables[kind][variable]
                low, high = self.results.value_range(kind, variable)
                values = self.results.snapshot(kind, variable, period)
                for name, value in zip(self.results.names[kind], values, strict=True):
                    for section in sections[kind]:
                        if (section, name.upper()) in self.map.items_by_key:
                            colors[section, name.upper()] = color_of(value, low, high)
                scales.append((f"{kind.capitalize()}: {label} [{unit}]", low, high))
        else:
            self.moment.setText("no results")
        self.map.set_colors(colors, scales)

    def _play(self, on):
        self.play.setText("Pause" if on else "Play")
        if on and self.results:
            self.play_timer.start()
        else:
            self.play_timer.stop()

    def _next_period(self):
        last = self.slider.maximum()
        self.slider.setValue(0 if self.slider.value() >= last else self.slider.value() + 1)

    def plot_object(self, section, name):
        kind = KIND_OF[section]
        if not kind:
            return
        if self.graph.add(kind, name, self.color_boxes[kind].currentText()
                          if self.color_boxes[kind].currentIndex() > 0 else FIRST_VARIABLE[kind]):
            self.graph.kind.setCurrentText(kind)
            self.graph.name.setCurrentText(name)
            self.tabs.setCurrentIndex(1)

    def show_report(self, text):
        self.report.setPlainText(text)
        self.jump.clear()
        self.jump.addItem("Go to…")
        lines = text.splitlines()
        for i in range(1, len(lines) - 1):
            if lines[i - 1].strip().startswith("****") and lines[i + 1].strip().startswith("****") \
                    and lines[i].strip():
                self.jump.addItem(lines[i].strip().split("  ")[0], i)

    def _jump(self, index):
        line = self.jump.itemData(index)
        if line is not None:
            cursor = self.report.textCursor()
            cursor.movePosition(cursor.MoveOperation.End)
            self.report.setTextCursor(cursor)
            cursor.setPosition(self.report.document().findBlockByNumber(line).position())
            self.report.setTextCursor(cursor)

    # ---- window
    def about(self):
        QMessageBox.about(self, TITLE, f"<b>{TITLE}</b> {__version__}<br><br>"
                          "Interface for the SWMM engine of the fork "
                          "mgrubisic/Stormwater-Management-Model.<br>"
                          "Not an EPA product and not endorsed by EPA.<br><br>"
                          "Uses Qt for Python (LGPL), PyQtGraph (MIT) and Matplotlib.")

    def closeEvent(self, event):
        if not self.may_discard():
            event.ignore()
            return
        if self.process:
            self.process.finished.disconnect()
            self.process.kill()
            self.process.waitForFinished(3000)
            self.process = None
            self.pending.close()
        self.set_results(None)
        event.accept()


def self_test(app, window, model, folder):
    """Go through the main functions without a user; used to test the packaged program."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    report = {"model": str(model), "ok": False}
    try:
        window.show()
        assert window.open(model), "the model did not open"
        window.start_run()
        while window.process:
            app.processEvents()
        assert window.results, window.last_error
        app.processEvents()
        window.grab().save(str(folder / "map.png"))
        node = window.results.names["node"][0]
        link = window.results.names["link"][0]
        section = next(s for s in schema.NODES if window.document.row(s, node))
        window.select(section, node)
        assert window.graph.add("node", node, "Total inflow")
        assert window.graph.add("link", link, "Depth")
        window.tabs.setCurrentIndex(1)
        for _ in range(20):
            app.processEvents()
        window.grab().save(str(folder / "graph.png"))
        for suffix in ("png", "pdf", "svg", "csv"):
            window.graph.write(folder / f"figure.{suffix}")
        window.table.write(folder / "table.csv")
        window.tabs.setCurrentIndex(3)
        window._jump(window.jump.findText("Outfall Loading Summary"))
        app.processEvents()
        window.grab().save(str(folder / "report.png"))
        report.update(ok=True, periods=len(window.results.times), continuity=window.continuity,
                      peak_node_inflow=float(window.graph.series[0].values.max()))
    except Exception as error:
        report["error"] = f"{type(error).__name__}: {error}"
    (folder / "self_test.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    window.close()
    return 0 if report["ok"] else 1


def run(argv):
    app = QApplication(argv[:1])
    app.setStyle("Fusion")
    app.styleHints().setColorScheme(Qt.ColorScheme.Light)
    window = MainWindow()
    if argv[1:2] == ["--self-test"]:
        return self_test(app, window, argv[2], argv[3])
    window.show()
    if len(argv) > 1:
        window.open(argv[1])
    return app.exec()


if __name__ == "__main__":
    sys.exit(run(sys.argv))
