"""Main window."""
import json
import sys
from pathlib import Path

import numpy as np
from PySide6.QtCore import QProcess, QProcessEnvironment, QSettings, Qt, QTimer
from PySide6.QtGui import (QAction, QActionGroup, QColor, QFontDatabase, QKeySequence, QUndoCommand,
                           QUndoStack)
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDockWidget, QFileDialog,
                               QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit, QMainWindow,
                               QMenu, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton,
                               QSlider, QTableWidget, QTableWidgetItem, QTabWidget, QTreeWidget,
                               QTreeWidgetItem, QVBoxLayout, QWidget)

from . import __version__, forms, gis, network, objects, schema
from .document import Document, is_relative
from .mapview import KIND_OF, MapView, color_of
from .plots import GraphPanel
from .profile import ProfilePanel
from .results import Results
from .runner import TEMPLATE, Run
from .tables import SectionEditor, TablePanel

TITLE = "SWMM (Python interface)"
DEMO = Path(__file__).resolve().parents[1] / "models" / "demo_catchment.inp"
ALWAYS = (*schema.OBJECTS, *forms.DATA_FORMS)  # shown in the tree also when empty
TOOLS = (("Select", None), ("Move", "SHAPE"), ("Junction", "JUNCTIONS"), ("Outfall", "OUTFALLS"),
         ("Storage", "STORAGE"), ("Divider", "DIVIDERS"), ("Conduit", "CONDUITS"),
         ("Pump", "PUMPS"), ("Orifice", "ORIFICES"), ("Weir", "WEIRS"), ("Outlet", "OUTLETS"),
         ("Subcatchment", "SUBCATCHMENTS"), ("Rain gage", "RAINGAGES"))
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


class DocumentEdit(QUndoCommand):
    """Any change, kept as the lines before and after it."""

    def __init__(self, window, title, before):
        super().__init__(title)
        self.window, self.before = window, before
        self.after = window.document.snapshot()

    def _put(self, snapshot):
        self.window.document.restore(snapshot)
        self.window.document_edited(None)

    def redo(self):
        self._put(self.after)

    def undo(self):
        self._put(self.before)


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
        self.profile = ProfilePanel(self)
        self.tabs.addTab(self.profile, "Profile")
        self.setCentralWidget(self.tabs)
        self.map.picked.connect(self.select)
        self.map.activated.connect(self.plot_object)
        self.map.drawn.connect(self.add_drawn)
        self.map.reshaped.connect(self.reshape)
        self.map.hint.connect(self.say)
        self.map.hovered.connect(lambda x, y: self.position.setText(f"{x:.2f}, {y:.2f}"))
        for panel in (self.graph, self.table, self.profile):
            panel.message.connect(self.say)
        self.bar = QProgressBar()
        self.bar.setMaximumWidth(220)
        self.bar.hide()
        self.state, self.position = QLabel(), QLabel()
        self.statusBar().addPermanentWidget(self.position)
        self.statusBar().addPermanentWidget(self.bar)
        self.statusBar().addPermanentWidget(self.state)

    def _build_docks(self):
        self.tree, self.filter = QTreeWidget(), QLineEdit()
        self.tree.setHeaderHidden(True)
        self.tree.currentItemChanged.connect(self._tree_moved)
        self.tree.itemDoubleClicked.connect(self._tree_double)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._tree_menu)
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
        self.properties.setItemDelegate(forms.ChoiceDelegate(self))
        self.properties.itemChanged.connect(self._property_edited)
        plot = QPushButton("Graph of this object")
        plot.clicked.connect(lambda: self.selected and self.plot_object(*self.selected))
        self.plot_button = plot
        self.more = []
        for text, sections, slot in (
                ("Cross-section…", ("CONDUITS", "ORIFICES", "WEIRS"),
                 lambda s, n: forms.ShapeForm(self, s, n)),
                ("Inflows and treatment…", schema.NODES, lambda s, n: forms.NodeForm(self, n)),
                ("LID units…", schema.SUBCATCHMENTS, lambda s, n: forms.LidUsageForm(self, n)),
                ("Edit…", tuple(forms.DATA_FORMS), lambda s, n: forms.DATA_FORMS[s](self, n))):
            button = QPushButton(text)
            button.clicked.connect(lambda *_, f=slot: self.open_form(f(*self.selected)))
            button.hide()
            self.more.append((button, sections))
        right = QWidget()
        layout = QVBoxLayout(right)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.addWidget(self.properties)
        for button, _ in self.more:
            layout.addWidget(button)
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
        action(file, "&New…", self.new_dialog, QKeySequence.New)
        self.open_action = action(file, "&Open…", self.open_dialog, QKeySequence.Open)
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
        self.delete_action = action(edit, "&Delete object", self.delete_selected,
                                    QKeySequence.Delete)
        self.delete_action.setShortcutContext(Qt.WidgetShortcut)
        for widget in (self.tree, self.map):
            widget.addAction(self.delete_action)
        self.rename_action = action(edit, "Re&name object…", self.rename_selected,
                                    QKeySequence("F2"))
        edit.addSeparator()
        action(edit, "&Section as text…", self.edit_section, QKeySequence("Ctrl+E"))
        model = self.menuBar().addMenu("&Model")
        action(model, "Simulation &options…",
               lambda: self.loaded() and self.open_form(forms.OptionsForm(self)))
        model.addSeparator()
        for text, section in (("New time series…", "TIMESERIES"), ("New curve…", "CURVES"),
                              ("New pattern…", "PATTERNS"), ("New transect…", "TRANSECTS")):
            action(model, text, lambda s=section: self.new_data(s))
        quality = self.menuBar().addMenu("&Quality and LID")
        for text, section in (("New pollutant…", "POLLUTANTS"), ("New land use…", "LANDUSES")):
            action(quality, text, lambda s=section: self.new_data(s))
        for text, section in (("Land uses of the subcatchments…", "COVERAGES"),
                              ("Initial buildup…", "LOADINGS")):
            action(quality, text, lambda s=section: self.loaded() and self.open_form(
                forms.MatrixForm(self, s)))
        quality.addSeparator()
        action(quality, "New LID control…", lambda: self.new_data("LID_CONTROLS"))
        run = self.menuBar().addMenu("&Simulation")
        self.run_action = action(run, "&Run", self.start_run, QKeySequence("F9"))
        self.script = TEMPLATE
        action(run, "Run with &Python control (PySWMM)…", self.run_script)
        self.stop_action = action(run, "&Stop", self.stop_run, QKeySequence("Shift+F9"))
        self.stop_action.setEnabled(False)
        net = self.menuBar().addMenu("&Network")
        action(net, "Mark everything &upstream", lambda: self.trace(True), QKeySequence("Ctrl+U"))
        action(net, "Mark everything &downstream", lambda: self.trace(False),
               QKeySequence("Ctrl+D"))
        action(net, "&Clear marks", lambda: self.map.mark(set()))
        net.addSeparator()
        action(net, "Longitudinal &profile", lambda: self.tabs.setCurrentWidget(self.profile))
        action(net, "Compare with another &model…", self.compare_dialog)
        net.addSeparator()
        action(net, "Export for &GIS or web map…", self.gis_dialog)
        view = self.menuBar().addMenu("&View")
        for dock in self.docks:
            view.addAction(dock.toggleViewAction())
        action(self.menuBar().addMenu("&Help"), "&About", self.about)
        toolbar = self.addToolBar("Main")
        toolbar.setObjectName("Main")
        for item in (self.open_action, self.save_action, self.run_action, self.stop_action):
            toolbar.addAction(item)
        draw = self.addToolBar("Draw")
        draw.setObjectName("Draw")
        self.tools = QActionGroup(self)
        self.tool_actions = {}
        for text, tool in TOOLS:
            item = QAction(text, self, checkable=True)
            item.triggered.connect(lambda *_, t=tool: self.set_tool(t))
            self.tools.addAction(item)
            draw.addAction(item)
            self.tool_actions[tool] = item
        self.tool_actions[None].setChecked(True)

    # ---- document
    def say(self, text):
        self.statusBar().showMessage(text, 12000)

    def _title(self, *_):
        name = self.document.path.name if self.document.path else \
            "new model" if self.document.sections[1:] else "no model"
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
        self._use(document)
        known = [str(document.path)] + [p for p in self._recent_files() if p != str(document.path)]
        self.settings.setValue("recent", json.dumps(known[:8]))
        self.settings.setValue("folder", str(document.path.parent))
        note = f", {self.map.not_drawn} objects have no coordinates" if self.map.not_drawn else ""
        self.say(f"Opened {document.path}{note}")
        return True

    def _use(self, document):
        self.document = document
        self.undo.clear()
        self.set_tool(None)
        self.selected = None
        self.set_results(None)
        self.show_document()
        self.report.setPlainText("")
        self.jump.clear()
        self.tabs.setCurrentIndex(0)

    def loaded(self):
        if not self.document.sections[1:]:
            self.say("Open a model or make a new one first")
            return False
        return True

    def new_dialog(self):
        if self.process:
            self.say("Stop the simulation first")
        elif self.may_discard():
            form = forms.NewModelForm(self)
            if form.exec():
                self._use(form.document())
                self.say("New model: draw the network with the tools above the map")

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
        if not self.loaded():
            return False
        if not path and self.document.path in (None, DEMO.resolve()):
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
        if not self.loaded():
            return False
        start = str(self.document.path or Path(self.settings.value("folder", "")) / "model.inp")
        path, _ = QFileDialog.getSaveFileName(self, "Save model as", start,
                                              "SWMM input (*.inp)")
        if not path:
            return False
        path = path if Path(path).suffix else path + ".inp"
        old = self.document.path.parent if self.document.path else None
        if not self.save(path):
            return False
        names = {n for *_, n, out in self.document.external_files() if is_relative(n) and not out}
        if names and old and self.document.path.parent != old:
            QMessageBox.information(self, TITLE, "The model reads files that stay in the old "
                                    f"folder. Copy them too:\n\n{chr(10).join(sorted(names))}")
        return True

    def show_document(self):
        """Rebuild the project tree and the map from the document."""
        self.tree.blockSignals(True)
        self.tree.clear()
        self.nodes = {}
        used = [s.name for s in self.document.sections if s.name]
        for section in dict.fromkeys(used + ([s for s in ALWAYS if s not in used] if used else [])):
            top = QTreeWidgetItem([section])
            top.setData(0, Qt.UserRole, (section, ""))
            self.tree.addTopLevelItem(top)
            if section in objects.CATEGORY:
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
        self.profile.set_document()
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
            if self.profile.path:
                self.profile.show_path(quiet=True)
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
        if name and section in forms.DATA_FORMS:
            self.open_form(forms.DATA_FORMS[section](self, name))
        elif name and section in schema.OBJECTS:
            self.plot_object(section, name)
        elif section == "OPTIONS":
            self.open_form(forms.OptionsForm(self))
        elif section not in ALWAYS:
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
        self.table.show_object(self.results, KIND_OF.get(section), name)

    def show_properties(self):
        table = self.properties
        table.blockSignals(True)
        table.setRowCount(0)
        kind = self.selected[0] if self.selected else None
        for button, sections in self.more:
            button.setVisible(kind in sections)
        self.plot_button.setVisible(kind not in forms.DATA_FORMS)
        if self.selected:
            section, name = self.selected
            self._property_row(objects.CATEGORY[section].upper())
            self._property_row("Name", name, ("", name, 0), schema.Column("Name", "text"), True)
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
            text = item.text()
            QTimer.singleShot(0, lambda: self.set_property(*key, text))

    def set_property(self, section, name, column, value):
        value = value.strip()
        if not section:
            return self.rename(name, value)
        row = self.document.row(section, name)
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
        if not self.loaded():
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
            self.change(f"change of [{section}]", lambda d: d.set_section_text(section, text))

    # ---- objects
    def change(self, title, function):
        """Change the document with function(document) in one step that can be undone."""
        before = self.document.snapshot()
        try:
            function(self.document)
        except Exception:
            self.document.restore(before)
            raise
        if [lines for *_, lines in before] != [s.lines for s in self.document.sections] or \
                len(before) != len(self.document.sections):
            self.undo.push(DocumentEdit(self, title, before))

    def open_form(self, form):
        done = form.exec()
        name = getattr(form, "saved_name", None)
        if done and name:
            self.select(form.section, name)
        return done

    def new_data(self, section):
        if self.loaded():
            self.open_form(forms.DATA_FORMS[section](self))

    def set_tool(self, tool):
        if tool and not self.loaded():
            tool = None
        self.tool_actions[tool].setChecked(True)
        if tool:
            self.tabs.setCurrentIndex(0)
            self.map.setFocus()
        if self.map.tool != tool:
            self.map.set_tool(tool)

    def add_drawn(self, section, points, ends):
        if not section:  # the map has left the tool
            self.set_tool(None)
            return
        made = []
        try:
            self.change(f"new {objects.CATEGORY[section]}", lambda d: made.append(
                objects.add(d, section, points, ends)))
        except ValueError as error:
            self.say(f"Not added: {error}")
            return
        self.select(section, made[0])
        missing = "*" in self.document.row(section, made[0])[1:7]
        if section == "SUBCATCHMENTS" and missing:
            self.say(f"Added {made[0]}. Draw a rain gage and choose it in the properties.")
        elif section == "RAINGAGES" and missing:
            self.say(f"Added {made[0]}. Make a time series and choose it in the properties.")
        else:
            self.say(f"Added {made[0]}")

    def reshape(self, section, name, points):
        part = {"RAINGAGES": "SYMBOLS", "SUBCATCHMENTS": "POLYGONS",
                **dict.fromkeys(schema.NODES, "COORDINATES"),
                **dict.fromkeys(schema.LINKS, "VERTICES")}[section]
        self.change(f"new shape of {name}",
                    lambda d: objects.set_points(d, part, name, points))

    def rename(self, old, new):
        section = self.selected[0]
        if old == new:
            return True
        try:
            objects.check_name(self.document, objects.CATEGORY[section], new, old)
            self.selected = None
            self.change(f"renaming of {old}", lambda d: objects.rename(
                d, objects.CATEGORY[section], old, new))
            self.select(section, new)
            self.say(f"{old} is now {new}, everywhere in the model")
            return True
        except ValueError as error:
            self.selected = section, old
            self.say(f"Not renamed: {error}")
            self.show_properties()
            return False

    def rename_selected(self):
        if not self.selected:
            self.say("Select an object first")
            return
        text, done = QInputDialog.getText(self, "Rename", "New name", text=self.selected[1])
        if done:
            self.rename(self.selected[1], text.strip())

    def delete_selected(self):
        if not self.selected:
            self.say("Select an object first")
            return
        section, name = self.selected
        category = objects.CATEGORY[section]
        links, needed = objects.deletion(self.document, category, name)
        text = f"Delete the {category} {name}?"
        if links:
            text += f"\n\nThese links end there and go with it: {', '.join(links[:12])}" + \
                (" …" if len(links) > 12 else "")
        if needed:
            text += "\n\nThese lines still need it. The model will not run until you change them:" \
                f"\n{chr(10).join(needed[:12])}" + ("\n…" if len(needed) > 12 else "")
        if (links or needed) and not forms.ask(self, "Delete", text):
            return
        self.selected = None
        self.change(f"deletion of {name}", lambda d: objects.delete(d, category, name))
        self.say(f"Deleted {name}. Undo brings it back.")

    def _tree_menu(self, position):
        item = self.tree.itemAt(position)
        if not item:
            return
        section, name = item.data(0, Qt.UserRole)
        menu = QMenu(self)
        if name:
            self.select(section, name)
            if section in forms.DATA_FORMS:
                menu.addAction("Edit…", lambda: self.open_form(
                    forms.DATA_FORMS[section](self, name)))
            menu.addAction("Rename…", self.rename_selected)
            menu.addAction("Delete", self.delete_selected)
        if section in forms.DATA_FORMS:
            menu.addAction("New…", lambda: self.new_data(section))
        elif section in schema.OBJECTS and not name:
            menu.addAction("Draw on the map", lambda: self.set_tool(section))
        menu.addSeparator()
        menu.addAction("Section as text…", lambda: self.edit_section(section))
        menu.exec(self.tree.viewport().mapToGlobal(position))

    # ---- simulation
    def run_script(self):
        if self.process or not self.loaded():
            return
        dialog = forms.ScriptDialog(self, self.script)
        done = dialog.exec()
        self.script = dialog.edit.toPlainText()
        if done:
            self.start_run(self.script)

    def start_run(self, script=None):
        if self.process or not self.loaded():
            return
        try:
            if script is not None:
                barrels = network.barrels_without_drain(self.document)
                if barrels:
                    raise ValueError("PySWMM can crash on a rain barrel without a drain line. Open "
                                     f"and confirm the form of {', '.join(barrels)} first.")
                faulty = network.storage_fault(self.document)
                if faulty and not forms.ask(
                        self, TITLE, "The engine inside PySWMM computes wrong depths and outflows "
                        f"for these storage units: {', '.join(faulty[:8])}. The engine of this fork "
                        "is corrected.\n\nRun with PySWMM anyway? Dynamic wave routing avoids the "
                        "error."):
                    return
            self.pending = Run(self.document, script)
        except (OSError, ValueError) as error:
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
        if run.script and output:
            line = "*" * 28
            report += f"\n\n  {line}\n  Output of the control script\n  {line}\n\n{output}\n"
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
        self.profile.redraw()
        section, name = self.selected or ("RAINGAGES", "")
        self.table.show_object(results, KIND_OF.get(section), name)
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
        if self.profile.path:
            self.profile.show_period(self.slider.value())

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
        kind = KIND_OF.get(section)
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

    # ---- network
    def trace(self, upstream):
        if not self.selected:
            self.say("Select a node or a link first")
            return
        try:
            found, area = network.trace(self.document, *self.selected, upstream)
        except ValueError as error:
            self.say(f"Not marked: {error}")
            return
        self.map.mark(found)
        self.tabs.setCurrentIndex(0)
        counts = [sum(s in group for s, _ in found) for group in
                  (schema.NODES, schema.LINKS, schema.SUBCATCHMENTS)]
        unit = "ha" if objects.is_si(self.document) else "ac"
        self.say(f"{'Upstream' if upstream else 'Downstream'} of {self.selected[1]}: {counts[0]} "
                 f"nodes, {counts[1]} links" +
                 (f", {counts[2]} subcatchments with {area:.5g} {unit}" if upstream else ""))

    def compare_dialog(self):
        if not self.loaded():
            return
        path, _ = QFileDialog.getOpenFileName(self, "Compare with", self.settings.value("folder", ""),
                                              "SWMM input (*.inp);;All files (*)")
        if path:
            try:
                changes = network.compare(Document.open(path), self.document)
            except OSError as error:
                QMessageBox.warning(self, TITLE, str(error))
                return
            forms.CompareDialog(self, Path(path).name, changes).exec()

    def gis_dialog(self):
        if not self.loaded():
            return
        dialog = forms.GisDialog(self, self.settings.value("crs", gis.DEFAULT_CRS))
        if not dialog.exec():
            return
        kind, crs = dialog.kind.currentIndex(), dialog.crs.text().strip()
        if kind == 2:
            path, _ = QFileDialog.getSaveFileName(self, "Web map", "model.html", "Web page (*.html)")
        else:
            path = QFileDialog.getExistingDirectory(self, "Folder for the files")
        if not path:
            return
        results = None if self.outdated else self.results
        try:
            if kind == 2:
                gis.export_web_map(self.document, path, crs, results)
            else:
                files = (gis.export_geojson if kind else gis.export_shapefiles)(
                    self.document, path, crs, results)
                if not files:
                    raise ValueError("the model has no coordinates")
            self.settings.setValue("crs", crs)
            self.say(f"Saved {path}" + ("; without results, because they are older than the model"
                                        if self.outdated else ""))
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, "Export for GIS", str(error))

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
        network_graph = network.graph(window.document)
        ends = next((a, b) for a in network_graph for b in network_graph
                    if a != b and network.nx.has_path(network_graph, a, b))
        window.profile.start.setCurrentText(ends[0])
        window.profile.end.setCurrentText(ends[1])
        assert window.profile.show_path(), "no profile"
        window.tabs.setCurrentWidget(window.profile)
        for _ in range(20):
            app.processEvents()
        window.grab().save(str(folder / "profile.png"))
        for suffix in ("pdf", "csv"):
            window.profile.write(folder / f"profile.{suffix}")
        gis.export_web_map(window.document, folder / "map.html", gis.DEFAULT_CRS, window.results)
        assert gis.export_geojson(window.document, folder, gis.DEFAULT_CRS, window.results)
        assert gis.export_shapefiles(window.document, folder, gis.DEFAULT_CRS, window.results)
        window.start_run(TEMPLATE)
        while window.process:
            app.processEvents()
        assert window.results and "end" in window.report.toPlainText(), window.last_error
        report["pyswmm"] = window.continuity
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
