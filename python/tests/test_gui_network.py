"""Phase 3, first part: profile, tracing, comparison, GIS export and PySWMM control."""
import json
import os
import re
import subprocess

import numpy as np
import pytest

pytest.importorskip("PySide6", reason="requirements-gui.txt not installed")
pytest.importorskip("swmmio")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from matplotlib.figure import Figure  # noqa: E402
from test_gui_core import MODELS, run_like_the_gui  # noqa: E402
from test_gui_window import app, finish, window  # noqa: E402, F401

from swmm_gui import forms, gis, network, objects, schema  # noqa: E402
from swmm_gui.document import Document  # noqa: E402
from swmm_gui.profile import draw  # noqa: E402
from swmm_gui.results import Results  # noqa: E402
from swmm_gui.runner import TEMPLATE, Run  # noqa: E402

SMALL = [m for m in MODELS if m.stat().st_size < 60000 and m.stem != "gate_control_2"]
CONIC = "[OPTIONS]\nFLOW_UNITS {}\nFLOW_ROUTING {}\n[STORAGE]\nA 0 4 0 {} 0 0\n"


def longest_path(document):
    graph = network.graph(document)
    best = []
    for end in [n for n in graph if not graph.out_degree(n)][:3]:
        for start in list(network.nx.ancestors(graph, end))[:30]:
            path = network.find_path(graph, [start, end])
            best = max(best, path, key=len)
    return best


@pytest.mark.parametrize("model", SMALL, ids=lambda p: p.stem)
def test_profile_of_every_model(library, model):
    document = Document.open(model)
    path = longest_path(document)
    if not path:
        pytest.skip("no two connected nodes")
    run, done = run_like_the_gui(document)
    results = Results(run.out) if done.returncode == 0 and run.out.stat().st_size > 1000 else None
    figure = Figure()
    _, names, distance, water = draw(figure, document, path, results, 0)
    assert names == [path[0][0], *(step[1] for step in path)]
    assert (np.diff(distance) > 0).all()
    if results and len(water.get_ydata()) == len(names):
        expected = [results.series("node", n, 1)[0] for n in names]
        np.testing.assert_allclose(water.get_ydata(), expected)


def test_path_and_trace(demo):
    document = Document.open(demo)
    graph = network.graph(document)
    path = network.find_path(graph, ["j1", "O1"])
    assert [s[2] for s in path] == ["C1", "C2", "C3"] and not any(s[3] for s in path)
    assert [s[3] for s in network.find_path(graph, ["O1", "J2"])] == [True, True]
    for stops, text in ((["J1", "nowhere"], "no node"), (["J1", "J1"], "different")):
        with pytest.raises(ValueError, match=text):
            network.find_path(graph, stops)
    found, area = network.trace(document, "OUTFALLS", "O1")
    subs = [float(r[3]) for *_, r in document.rows("SUBCATCHMENTS")]
    assert area == pytest.approx(sum(subs))
    assert {n for s, n in found if s in schema.NODES} == {"J1", "J2", "J3", "O1"}
    found, _ = network.trace(document, "JUNCTIONS", "J3", upstream=False)
    assert {n for _, n in found} == {"J3", "C3", "O1"}


def test_offsets_as_elevation_give_the_same_profile(demo):
    document = Document.open(demo)
    path = network.find_path(network.graph(document), ["J1", "O1"])
    before = network.profile_model(document, path).links.dataframe
    objects.put_rows(document, "OPTIONS", lambda r: r[0].upper() == "LINK_OFFSETS",
                     [["LINK_OFFSETS", "ELEVATION"]])
    for name in document.names("CONDUITS"):
        row = document.row("CONDUITS", name)
        for column, node in ((5, row[1]), (6, row[2])):
            section = objects.section_of(document, "node", node)
            invert = float(document.row(section, node)[1])
            document.set_value("CONDUITS", name, column, str(invert + float(row[column])))
    after = network.profile_model(document, path).links.dataframe
    np.testing.assert_allclose(before[["InOffset", "OutOffset"]].astype(float),
                               after[["InOffset", "OutOffset"]].astype(float), atol=1e-9)


@pytest.mark.parametrize("model", MODELS, ids=lambda p: p.stem)
def test_comparison_finds_exactly_the_changes(model):
    old, new = Document.open(model), Document.open(model)
    assert network.compare(old, new) == []
    expected = set()
    for section, column, value in (("CONDUITS", 3, "123.4"), ("JUNCTIONS", 1, "77.7"),
                                   ("SUBCATCHMENTS", 3, "9.87")):
        if new.names(section):
            name = new.names(section)[0]
            new.set_value(section, name, column, value)
            expected.add((section, name))
    new.changed()
    assert {c[:2] for c in network.compare(old, new)} == expected


def test_comparison_of_added_and_removed(demo):
    old, new = Document.open(demo), Document.open(demo)
    objects.delete(new, "node", "J1")
    kinds = {(c[0], c[1]): c[2] for c in network.compare(old, new)}
    assert kinds["JUNCTIONS", "J1"] == "removed" and kinds["CONDUITS", "C1"] == "removed"
    assert {(c[0], c[1]): c[2] for c in network.compare(new, old)}["JUNCTIONS", "J1"] == "added"


@pytest.mark.parametrize("units, routing, shape, faulty", [
    ("LPS", "KINWAVE", "CONICAL 10 8 2", True), ("CMS", "STEADY", "FUNCTIONAL 100 0.5 50", True),
    ("CMS", "DYNWAVE", "CONICAL 10 8 2", False), ("CFS", "KINWAVE", "CONICAL 10 8 2", False),
    ("CMS", "KINWAVE", "FUNCTIONAL 100 1 50", False), ("CMS", "KINWAVE", "TABULAR X", False)])
def test_models_that_other_engines_get_wrong_are_recognised(units, routing, shape, faulty):
    document = Document(CONIC.format(units, routing, shape).encode())
    assert network.storage_fault(document) == (["A"] if faulty else [])


def test_gis_files(app, library, window, tmp_path):  # noqa: F811
    import shapefile

    finish(app, window)
    window.document.set_value("COORDINATES", "J1", 1, "670000")
    for name, (x, y) in {"J1": (670000, 5045000), "J2": (670300, 5045000), "J3": (670600, 5045100),
                         "O1": (670900, 5045200)}.items():
        window.document.set_value("COORDINATES", name, 1, str(x))
        window.document.set_value("COORDINATES", name, 2, str(y))
    window.document.changed()
    files = gis.export_geojson(window.document, tmp_path, "EPSG:3765", window.results)
    nodes = json.loads(files[0].read_text(encoding="utf-8"))["features"]
    longitude, latitude = nodes[0]["geometry"]["coordinates"]
    assert 18.4 < longitude < 18.9 and 45.4 < latitude < 45.6  # Osijek
    peak = window.results.series("node", "J1", 4).max()
    assert nodes[0]["properties"]["peak_total_inflow"] == pytest.approx(peak)
    gis.export_shapefiles(window.document, tmp_path, "EPSG:3765", window.results)
    with shapefile.Reader(str(tmp_path / "links.shp")) as reader:
        assert [r["name"] for r in reader.records()] == ["C1", "C2", "C3"]
        assert reader.records()[0]["length"] == float(window.document.row("CONDUITS", "C1")[3])
    assert "HTRS96" in (tmp_path / "links.prj").read_text()
    gis.export_web_map(window.document, tmp_path / "map.html", "EPSG:3765", window.results)
    page = (tmp_path / "map.html").read_text(encoding="utf-8")
    assert "INSERT" not in page and "accessToken" not in page and '"C1"' in page
    with pytest.raises(ValueError, match="unknown"):
        gis.export_geojson(window.document, tmp_path, "nonsense")


def run_script(document, script):
    run = Run(document, script)
    program, arguments = run.command()
    done = subprocess.run([program, *arguments], cwd=run.cwd, capture_output=True, text=True)
    return run, done


def test_pyswmm_without_control_gives_the_same_results(library, demo):
    document = Document.open(demo)
    ours, _ = run_like_the_gui(document)
    run, done = run_script(document, re.sub(r"EVERY = 60.*", "EVERY = None", TEMPLATE))
    assert done.returncode == 0, done.stderr
    np.testing.assert_allclose(Results(run.out)._data["v"], Results(ours.out)._data["v"], rtol=1e-5)
    assert run.last_message()[0] == "ok" and abs(float(run.last_message()[1].split()[1])) < 1


def test_pyswmm_control_changes_the_run(demo):
    script = """
def control(sim, nodes, links):
    nodes["J1"].generated_inflow(500)

def end(sim, nodes, links):
    print("finished at", sim.current_time)
"""
    document = Document.open(demo)
    plain, _ = run_script(document, TEMPLATE)
    run, done = run_script(document, script)
    assert done.returncode == 0 and "finished at" in done.stdout
    a, b = (Results(r.out).series("node", "J1", 3)[-1] for r in (plain, run))
    assert b - a == pytest.approx(500, rel=0.02)


@pytest.mark.parametrize("script, text", [
    ("def control(sim, nodes, links):\n    nodes['nowhere'].depth\n", "nowhere"),
    ("x = 1\n", "none of the functions"), ("EVERY = 'a'\ndef control(*a): pass\n", "EVERY")])
def test_wrong_scripts_give_a_message(demo, script, text):
    run, done = run_script(Document.open(demo), script)
    assert done.returncode == 1 and run.last_message()[0] == "error"
    assert text.lower() in (run.last_message()[1] + done.stderr).lower()


def test_window_functions(app, library, window, monkeypatch, tmp_path):  # noqa: F811
    window.select("JUNCTIONS", "J3")
    window.trace(True)
    assert ("CONDUITS", "C2") in window.map.marked and "subcatchments" in window.statusBar().currentMessage()
    profile = window.profile
    profile.start.setCurrentText("J1")
    profile.end.setCurrentText("O1")
    assert profile.show_path() and profile.water is None
    finish(app, window)
    window.slider.setValue(5)
    heads = [window.results.series("node", n, 1)[5] for n in ("J1", "J2", "J3", "O1")]
    np.testing.assert_allclose(profile.water.get_ydata(), heads)
    for suffix in ("png", "pdf", "svg", "csv"):
        profile.write(tmp_path / f"p.{suffix}")
        assert (tmp_path / f"p.{suffix}").stat().st_size > 100
    objects_before = profile.names
    window.selected = ("JUNCTIONS", "J2")
    assert window.rename("J2", "Middle")
    assert profile.names != objects_before or profile.path == []  # follows or is cleared
    assert not profile.show_path() or "Middle" in profile.names
    dialog = forms.CompareDialog(window, "x", network.compare(Document(), window.document))
    dialog.write(tmp_path / "c.csv")
    assert dialog.table.rowCount() > 10


def test_faulty_model_is_not_run_with_pyswmm_unasked(app, window, monkeypatch):  # noqa: F811
    monkeypatch.setattr(network, "storage_fault", lambda d: ["SU"])
    monkeypatch.setattr(forms, "ask", lambda *a: False)
    window.start_run(TEMPLATE)
    assert window.process is None
