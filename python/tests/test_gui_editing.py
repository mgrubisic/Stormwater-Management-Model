"""Phase 2: drawing, renaming, deleting, and the forms, down to a finished run."""
import os

import numpy as np
import pytest

pytest.importorskip("PySide6", reason="requirements-gui.txt not installed")
pytest.importorskip("pyqtgraph")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPointF, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402
from test_gui_core import MODELS, run_like_the_gui  # noqa: E402
from test_gui_window import app, finish, window  # noqa: E402, F401

from swmm_gui import data, forms, objects, schema  # noqa: E402
from swmm_gui.app import MainWindow  # noqa: E402
from swmm_gui.document import Document  # noqa: E402
from swmm_gui.results import Results  # noqa: E402

SMALL = [m for m in MODELS if m.stat().st_size < 60000 and m.stem != "gate_control_2"]


def ok(form):
    form.accept()
    assert form.result() == 1, form.problem.text()


def click(window, x, y, button=Qt.LeftButton):
    QTest.mouseClick(window.map.viewport(), button, Qt.NoModifier,
                     window.map.mapFromScene(QPointF(x, y)))


def drag(window, start, end):
    view, box = window.map, window.map.viewport()
    QTest.mousePress(box, Qt.LeftButton, Qt.NoModifier, view.mapFromScene(QPointF(*start)))
    QTest.mouseMove(box, view.mapFromScene(QPointF(*end)))
    QTest.mouseRelease(box, Qt.LeftButton, Qt.NoModifier, view.mapFromScene(QPointF(*end)))


def draw_network(window):
    window.set_tool("JUNCTIONS")
    click(window, 200, 500)
    click(window, 500, 500)
    window.set_tool("OUTFALLS")
    click(window, 800, 450)
    window.set_tool("RAINGAGES")
    click(window, 150, 850)
    window.set_tool("CONDUITS")
    for x, y in ((200, 500), (350, 600), (500, 500), (500, 500), (800, 450)):
        click(window, x, y)
    window.set_tool("SUBCATCHMENTS")
    for x, y in ((150, 550), (400, 550), (400, 750), (150, 750)):
        click(window, x, y)
    click(window, 150, 750, Qt.RightButton)
    window.set_tool(None)


@pytest.fixture
def drawn(app, tmp_path, monkeypatch):  # noqa: F811
    """A model drawn with the mouse on an empty map."""
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.Yes)
    window = MainWindow()  # noqa: F811
    window.show()
    window._use(objects.new_model("LPS", "HORTON", "DYNWAVE", "Meters", "Drawn"))
    app.processEvents()
    draw_network(window)
    yield window
    window.undo.setClean()
    window.close()


def complete(window):
    """Everything the drawn network needs to run."""
    form = forms.SeriesForm(window)
    form.name.setText("Storm")
    form.grid.set_rows([["", "0:00", "10"], ["", "0:30", "60"], ["", "1:00", "20"], ["", "2", "0"]])
    ok(form)
    window.select("RAINGAGES", "RG1")
    assert window.set_property("RAINGAGES", "RG1", 5, "Storm")
    assert window.set_property("RAINGAGES", "RG1", 2, "0:30")
    assert window.set_property("SUBCATCHMENTS", "S1", 1, "RG1")
    for name, elevation in (("J1", "10"), ("J2", "9")):
        assert window.set_property("JUNCTIONS", name, 1, elevation)
        assert window.set_property("JUNCTIONS", name, 2, "3")
    assert window.set_property("OUTFALLS", "O1", 1, "8")


def test_drawing(drawn):
    document = drawn.document
    assert document.names("JUNCTIONS") == ["J1", "J2"] and document.names("OUTFALLS") == ["O1"]
    assert document.row("CONDUITS", "C1")[1:3] == ["J1", "J2"]
    assert document.row("CONDUITS", "C2")[1:3] == ["J2", "O1"]
    assert len(document.points("VERTICES")["C1"]) == 1
    length = float(document.row("CONDUITS", "C1")[3])
    assert length == pytest.approx(2 * np.hypot(150, 100), rel=0.02)  # map units are meters
    row = document.row("SUBCATCHMENTS", "S1")
    assert row[1:3] == ["RG1", "J1"]
    assert float(row[3]) == pytest.approx(5.0, rel=0.03)  # 250 m x 200 m = 5 ha
    assert document.row("SUBAREAS", "S1") and document.row("INFILTRATION", "S1")


def test_undo_takes_back_the_whole_drawing(drawn):
    after = drawn.document.text()
    while drawn.undo.canUndo():
        drawn.undo.undo()
    assert not drawn.document.names("JUNCTIONS") and not drawn.document.names("CONDUITS")
    while drawn.undo.canRedo():
        drawn.undo.redo()
    assert drawn.document.text() == after


def test_moving_and_reshaping(drawn):
    drawn.set_tool("SHAPE")
    drag(drawn, (200, 500), (250, 450))
    x, y = drawn.document.points("COORDINATES")["J1"][0]
    assert (x, y) == (pytest.approx(250, abs=3), pytest.approx(450, abs=3))
    drawn.select("CONDUITS", "C1")
    drag(drawn, (350, 600), (400, 650))
    assert drawn.document.points("VERTICES")["C1"][0][0] == pytest.approx(400, abs=3)
    drawn.select("SUBCATCHMENTS", "S1")
    box = drawn.map.viewport()
    spot = drawn.map.mapFromScene(QPointF(150, 650))
    QTest.mouseDClick(box, Qt.LeftButton, Qt.NoModifier, spot)
    assert len(drawn.document.points("POLYGONS")["S1"]) == 5
    click(drawn, 150, 650, Qt.RightButton)
    assert len(drawn.document.points("POLYGONS")["S1"]) == 4


def test_drawn_model_runs(app, library, drawn, tmp_path):  # noqa: F811
    complete(drawn)
    finish(app, drawn)
    assert drawn.results, drawn.last_error + drawn.report.toPlainText()[-800:]
    assert drawn.results.series("node", "O1", 4).max() > 10
    assert drawn.save(tmp_path / "drawn.inp")
    assert Document.open(tmp_path / "drawn.inp").names("CONDUITS") == ["C1", "C2"]


def test_water_quality_from_nothing_to_results(app, library, drawn):  # noqa: F811
    complete(drawn)
    form = forms.PollutantForm(drawn)
    form.name.setText("TSS")
    ok(form)
    form = forms.LandUseForm(drawn)
    form.name.setText("Residential")
    form.grids["BUILDUP"].set_rows([["EXP", "50", "0.5", "0", "AREA"]])
    form.grids["WASHOFF"].set_rows([["EMC", "120", "1", "0", "0"]])
    ok(form)
    form = forms.MatrixForm(drawn, "COVERAGES")
    form.grid.set_rows([["100"]])
    ok(form)
    form = forms.MatrixForm(drawn, "LOADINGS")
    form.grid.set_rows([["40"]])
    ok(form)
    finish(app, drawn)
    assert drawn.results, drawn.last_error
    concentration = drawn.results.series("subcatchment", "S1", 8)
    assert concentration.max() == pytest.approx(120, rel=0.01)  # event mean concentration
    before = drawn.results.series("node", "O1", 6).max()

    form = forms.NodeForm(drawn, "J2")
    form.treatment.set_rows([["R = 0.5"]])
    form.direct.set_rows([["", "FLOW", "1.0", "1.0", "5", ""], ["", "CONCEN", "1.0", "1.0", "0", ""]])
    ok(form)
    finish(app, drawn)
    assert drawn.results, drawn.last_error
    assert drawn.results.series("node", "O1", 6).max() < 0.7 * before
    assert drawn.results.series("node", "J2", 3).min() == pytest.approx(5, rel=0.01)


def test_lid_reduces_the_runoff(app, library, drawn):  # noqa: F811
    complete(drawn)
    finish(app, drawn)
    before = drawn.results.series("node", "O1", 4).sum()
    for kind in data.LID_TYPES:
        form = forms.LidForm(drawn)
        form.name.setText(f"Lid{kind}")
        form.kind.setCurrentIndex(form.kind.findData(kind))
        ok(form)
        written, layers, _ = data.read_lid(drawn.document, f"Lid{kind}")
        assert written == kind and set(layers) <= set(data.LID_TYPES[kind][1])
        assert kind != "RB" or "DRAIN" in layers  # EPA's engine can crash without it
        form = forms.LidUsageForm(drawn, "S1")
        form.grid.set_rows([[f"Lid{kind}", "4", "500", "20", "0", "80", "0", "", "", ""]])
        ok(form)
        finish(app, drawn)
        assert drawn.results, f"{kind}: {drawn.last_error}"
        after = drawn.results.series("node", "O1", 4).sum()
        assert after < before if kind in ("BC", "RG", "IT", "PP", "RB") else after > 0, kind


def test_shapes_run(app, library, drawn):  # noqa: F811
    complete(drawn)
    form = forms.CurveForm(drawn, kind="SHAPE")
    form.name.setText("Oval")
    form.grid.set_rows([["0", "0"], ["0.5", "0.8"], ["1", "0"]])
    ok(form)
    form = forms.TransectForm(drawn)
    form.name.setText("Creek")
    form.grid.set_rows([["0", "3"], ["2", "0"], ["4", "0"], ["6", "3"]])
    form.fields.set_row(["0.04", "0.04", "0.03", "1", "5", "0", "0", "0"])
    ok(form)
    for shape, names in forms.SHAPES.items():
        if shape == "STREET":
            continue
        form = forms.ShapeForm(drawn, "CONDUITS", "C2")
        form.shape.setCurrentText(shape)
        values = {"FORCE_MAIN": ["1", "120"], "FILLED_CIRCULAR": ["1", "0.2"],
                  "RECT_TRIANGULAR": ["1", "1", "0.3"], "RECT_ROUND": ["1", "1", "0.8"],
                  "MODBASKETHANDLE": ["1.5", "1", "0.8"]}.get(shape, ["1"] * len(names))
        form.fields.set_row(values + ["0"] * (4 - len(values)) + ["Creek", "", "Oval", "1", "0"])
        ok(form)
        finish(app, drawn)
        assert drawn.results, f"{shape}: {drawn.last_error} {drawn.document.row('XSECTIONS', 'C2')}"


def test_rename_follows_everywhere_and_delete_asks(app, library, drawn):  # noqa: F811
    complete(drawn)
    drawn.set_section("CONTROLS", "RULE R1\nIF NODE J1 DEPTH > 1\nTHEN CONDUIT C2 STATUS = OPEN\n")
    drawn.select("JUNCTIONS", "J1")
    assert drawn.rename("J1", "Inlet")
    assert drawn.document.row("CONDUITS", "C1")[1] == "Inlet"
    assert drawn.document.row("SUBCATCHMENTS", "S1")[2] == "Inlet"
    assert "NODE Inlet DEPTH" in drawn.document.section_text("CONTROLS")
    assert not drawn.rename("Inlet", "J2") and not drawn.rename("Inlet", "a b")
    finish(app, drawn)
    assert drawn.results, drawn.last_error
    links, needed = objects.deletion(drawn.document, "node", "Inlet")
    assert links == ["C1"] and len(needed) == 2  # the subcatchment and the rule
    drawn.select("JUNCTIONS", "Inlet")
    drawn.delete_selected()
    assert drawn.document.names("JUNCTIONS") == ["J2"] and not drawn.document.row("XSECTIONS", "C1")
    drawn.undo.undo()
    assert drawn.document.names("JUNCTIONS") == ["Inlet", "J2"]


@pytest.mark.parametrize("model", SMALL, ids=lambda p: p.stem)
def test_renaming_everything_changes_no_result(library, model):
    document, renamed = Document.open(model), Document.open(model)
    first, done = run_like_the_gui(document)
    if done.returncode:
        pytest.skip("the model has an error on purpose")
    for category in objects.SECTIONS_OF:
        for i, name in enumerate(objects.names(renamed, category)):
            objects.rename(renamed, category, name, f"zq{category[:2].strip()}{i}")
    second, done = run_like_the_gui(renamed)
    assert done.returncode == 0, second.last_message()
    a, b = Results(first.out), Results(second.out)
    np.testing.assert_array_equal(a._data["v"], b._data["v"])


@pytest.mark.parametrize("model", SMALL, ids=lambda p: p.stem)
def test_deleting_leaves_no_loose_names(model):
    document = Document.open(model)
    for category in objects.SECTIONS_OF:
        for name in objects.names(document, category)[:10]:
            if objects.exists(document, category, name):
                objects.delete(document, category, name)
                assert not objects.exists(document, category, name)
                for *_, hits in objects.usages(document, category, name):
                    assert all(h.role == "use" for h in hits)


@pytest.mark.parametrize("model", SMALL, ids=lambda p: p.stem)
def test_confirming_a_form_unchanged_changes_nothing(app, window, model):  # noqa: F811
    window.open(model)
    before, document = window.document.text(), window.document
    made = [forms.OptionsForm(window), forms.MatrixForm(window, "COVERAGES"),
            forms.MatrixForm(window, "LOADINGS")]
    for section, form in forms.DATA_FORMS.items():
        made += [form(window, n) for n in document.names(section)[:4]]
    for section in ("CONDUITS", "ORIFICES", "WEIRS"):
        made += [forms.ShapeForm(window, section, n) for n in document.names(section)[:4]]
    for section in schema.NODES:
        made += [forms.NodeForm(window, n) for n in document.names(section)[:4]]
    made += [forms.LidUsageForm(window, n) for n in document.names("SUBCATCHMENTS")[:4]]
    for form in made:
        ok(form)
        assert document.text() == before, form.windowTitle()
        form.deleteLater()
    QApplication.processEvents()


def test_transect_keeps_the_roughness_of_the_next_one():
    document = Document(b"[TRANSECTS]\nNC 0.1 0.1 0.05\nX1 A 3 1 2 0 0 0 0 0\nGR 1 0 0 1 1 2\n"
                        b"X1 B 3 1 2 0 0 0 0 0\nGR 1 0 0 1 1 2\n")
    fields, points = data.read_transect(document, "A")
    data.write_transect(document, "A", {**fields, "n_channel": "0.02"}, points)
    assert data.read_transect(document, "A")[0]["n_channel"] == "0.02"
    assert data.read_transect(document, "B")[0]["n_channel"] == "0.05"


@pytest.mark.parametrize("rows, text", [
    ([["", "1:00", "1"], ["", "0:30", "2"]], "increase"), ([["", "1", "x"]], "not a number"),
    ([["yesterday", "1", "1"]], "month/day/year"), ([], "at least one")])
def test_wrong_series_are_refused(rows, text):
    with pytest.raises(ValueError, match=text):
        data.write_series(objects.new_model(), "A", None, rows)


def test_paste_from_a_spreadsheet(app, window):  # noqa: F811
    form = forms.SeriesForm(window)
    QApplication.clipboard().setText("01/02/2025\t0:00\t1,5\n\t0:10\t2.5\n")
    form.grid.table.setCurrentCell(0, 0)
    form.grid.paste()
    assert form.grid.rows() == [["01/02/2025", "0:00", "1.5"], ["", "0:10", "2.5"]]
