"""Result table of one object and the section text editor."""
import csv

import numpy as np
from PySide6.QtCore import QAbstractTableModel, Qt, Signal
from PySide6.QtGui import QFontDatabase, QKeySequence
from PySide6.QtWidgets import (QApplication, QComboBox, QDialog, QDialogButtonBox, QFileDialog,
                               QHBoxLayout, QLabel, QMessageBox, QPlainTextEdit, QPushButton,
                               QTableView, QVBoxLayout, QWidget)

from .document import SECTIONS


class TimeModel(QAbstractTableModel):
    def __init__(self, results, kind, name):
        super().__init__()
        self.titles = ["Time", *(f"{a} [{u}]" for a, u in results.variables[kind])]
        self.times = np.datetime_as_string(results.times, unit="s")
        self.data_ = np.column_stack([results.series(kind, name, i)
                                      for i in range(len(self.titles) - 1)])

    def rowCount(self, parent=None):
        return 0 if parent and parent.isValid() else len(self.times)

    def columnCount(self, parent=None):
        return 0 if parent and parent.isValid() else len(self.titles)

    def text(self, row, column):
        if column == 0:
            return str(self.times[row]).replace("T", " ")
        return f"{self.data_[row, column - 1]:.6g}"

    def data(self, index, role=Qt.DisplayRole):
        if role == Qt.DisplayRole:
            return self.text(index.row(), index.column())
        if role == Qt.TextAlignmentRole and index.column():
            return int(Qt.AlignRight | Qt.AlignVCenter)
        return None

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if role != Qt.DisplayRole:
            return None
        return self.titles[section] if orientation == Qt.Horizontal else str(section + 1)


class CopyTable(QTableView):
    def keyPressEvent(self, event):
        if event.matches(QKeySequence.Copy) and self.model():
            cells = sorted((i.row(), i.column()) for i in self.selectedIndexes())
            rows = {}
            for row, column in cells:
                rows.setdefault(row, []).append(self.model().text(row, column))
            QApplication.clipboard().setText("\n".join("\t".join(r) for r in rows.values()))
        else:
            super().keyPressEvent(event)


class TablePanel(QWidget):
    message = Signal(str)

    def __init__(self):
        super().__init__()
        self.title, self.view = QLabel("Select an object after a run"), CopyTable()
        button = QPushButton("Export CSV…")
        button.clicked.connect(self.export)
        bar = QHBoxLayout()
        bar.addWidget(self.title, 1)
        bar.addWidget(button)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.addLayout(bar)
        layout.addWidget(self.view)
        self.model, self.name = None, ""

    def show_object(self, results, kind, name):
        if results and kind and results.find(kind, name) is not None:
            self.model, self.name = TimeModel(results, kind, name), name
            self.title.setText(f"{kind.capitalize()} {name}")
        else:
            self.model = None
            self.title.setText("Select an object after a run")
        self.view.setModel(self.model)
        self.view.resizeColumnsToContents()

    def write(self, path):
        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.writer(f)
            writer.writerow(self.model.titles)
            for row in range(self.model.rowCount()):
                writer.writerow([self.model.text(row, c) for c in range(self.model.columnCount())])

    def export(self):
        if not self.model:
            self.message.emit("The table is empty")
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export table", f"{self.name}.csv",
                                              "Data table (*.csv)")
        if path:
            try:
                self.write(path)
                self.message.emit(f"Saved {path}")
            except OSError as error:
                QMessageBox.warning(self, "Export table", str(error))


class SectionEditor(QDialog):
    """Edits any section of the input as text, also those without a table."""
    applied = Signal(str, str)

    def __init__(self, document, name, parent=None):
        super().__init__(parent)
        self.document = document
        self.setWindowTitle("Edit input section")
        self.resize(820, 560)
        self.box, self.edit = QComboBox(), QPlainTextEdit()
        used = [s.name for s in document.sections if s.name]
        self.box.addItems(list(dict.fromkeys(used)))
        self.box.insertSeparator(self.box.count())
        self.box.addItems([s for s in SECTIONS if s not in used])
        self.edit.setFont(QFontDatabase.systemFont(QFontDatabase.FixedFont))
        self.edit.setLineWrapMode(QPlainTextEdit.NoWrap)
        buttons = QDialogButtonBox(QDialogButtonBox.Apply | QDialogButtonBox.Close)
        buttons.button(QDialogButtonBox.Apply).clicked.connect(self.apply)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(self.box)
        layout.addWidget(self.edit)
        layout.addWidget(buttons)
        self.shown = ""
        self.box.setCurrentText(name)
        self.load(self.box.currentText())
        self.box.currentTextChanged.connect(self.load)

    def load(self, name):
        if name == self.shown or not name:
            return
        if not self.may_leave():
            self.box.blockSignals(True)
            self.box.setCurrentText(self.shown)
            self.box.blockSignals(False)
            return
        self.shown = name
        self.edit.setPlainText(self.document.section_text(name).replace("\r\n", "\n"))
        self.edit.document().setModified(False)

    def may_leave(self):
        if not self.edit.document().isModified():
            return True
        return QMessageBox.question(self, "Edit input section",
                                    f"Discard the changes in [{self.shown}]?") == QMessageBox.Yes

    def apply(self):
        self.applied.emit(self.shown, self.edit.toPlainText())

    def reject(self):
        if self.may_leave():
            super().reject()
