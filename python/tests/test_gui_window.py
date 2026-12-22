"""The main window, driven without a screen."""
import os

import pytest

pytest.importorskip("PySide6", reason="requirements-gui.txt not installed")
pytest.importorskip("pyqtgraph")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPointF, QSettings, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from swmm_gui.app import MainWindow, self_test  # noqa: E402
from swmm_gui.document import Document  # noqa: E402


@pytest.fixture(scope="session")
def app(tmp_path_factory):
    QSettings.setDefaultFormat(QSettings.IniFormat)
    QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, str(tmp_path_factory.mktemp("s")))
    return QApplication.instance() or QApplication([])


@pytest.fixture
def window(app, demo, monkeypatch):
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.Discard)
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: pytest.fail(str(a[2])))
    window = MainWindow()
    window.show()
    assert window.open(demo)
    yield window
    window.close()


def finish(app, window):
    window.start_run()
    while window.process:
        app.processEvents()


def test_everything_once(app, library, demo, tmp_path):
    assert self_test(app, MainWindow(), demo, tmp_path / "out") == 0
    for name in ("figure.png", "figure.pdf", "figure.svg", "figure.csv", "table.csv"):
        assert (tmp_path / "out" / name).stat().st_size > 1000


def test_edit_undo_save(app, window, demo):
    original = demo.read_bytes()
    assert window.set_property("SUBCATCHMENTS", "S1", 4, "80")
    assert window.isWindowModified()
    assert not window.set_property("SUBCATCHMENTS", "S1", 4, "much")
    window.set_section("TITLE", "Changed")
    assert window.set_property("COORDINATES", "J1", 1, "25")
    assert window.map.items_by_key["JUNCTIONS", "J1"].x() == 25
    for _ in range(3):
        window.undo.undo()
    assert window.document.data() == original and not window.isWindowModified()
    for _ in range(3):
        window.undo.redo()
    assert window.save()
    saved = Document.open(demo)
    assert saved.row("SUBCATCHMENTS", "S1")[4] == "80"
    assert saved.section_text("TITLE") == "Changed" + saved.eol
    assert not window.isWindowModified()


def test_property_table_edits_the_model(app, window):
    window.select("CONDUITS", "C1")
    table = window.properties
    labels = {table.item(r, 0).text(): r for r in range(table.rowCount())}
    table.item(labels["Roughness"], 1).setText("0.02")
    app.processEvents()
    assert window.document.row("CONDUITS", "C1")[4] == "0.02"


def test_edit_changes_the_results(app, library, window):
    finish(app, window)
    before = window.results.series("node", "O1", 4).max()
    assert window.graph.add("node", "O1", "Total inflow")
    window.set_property("SUBCATCHMENTS", "S2", 4, "80")
    assert "older" in window.state.text()
    finish(app, window)
    assert window.results.series("node", "O1", 4).max() > 1.1 * before
    assert window.graph.series[0].values.max() > 1.1 * before  # the graph follows
    assert "older" not in window.state.text()


def test_failed_run_shows_the_report(app, library, window):
    window.set_section("CONDUITS", window.document.section_text("CONDUITS").replace("O1", "XX"))
    finish(app, window)
    assert window.results is None and "ERROR" in window.last_error
    assert "ERROR" in window.report.toPlainText()


def test_graph_has_two_axes_at_most(app, library, window):
    finish(app, window)
    graph = window.graph
    assert graph.add("node", "J1", "Depth") and graph.add("link", "C1", "Flow")
    assert not graph.add("link", "C1", "Velocity")
    assert len(graph.series) == 2


def test_click_on_the_map_selects(app, window):
    item = window.map.items_by_key["JUNCTIONS", "J2"]
    spot = window.map.mapFromScene(QPointF(item.pos()))
    QTest.mouseClick(window.map.viewport(), Qt.LeftButton, Qt.NoModifier, spot)
    assert window.selected == ("JUNCTIONS", "J2")
    assert window.tree.currentItem().text(0) == "J2"
