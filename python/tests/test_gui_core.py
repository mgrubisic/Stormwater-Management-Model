"""Parts of the graphical interface that need no window: document, results, runner."""
import os
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from swmm_gui import schema
from swmm_gui.document import SECTIONS, Document, section_name
from swmm_gui.results import Results
from swmm_gui.runner import Run
from swmm_tools import DEMO_MODEL, isolated, report_differences, run_engine

SUITE = os.environ.get("SWMM_NRTESTSUITE")
EPA = sorted((Path(SUITE) / "public").rglob("*.inp")) if SUITE else []
MODELS = [DEMO_MODEL, *EPA]


def run_like_the_gui(document):
    run = Run(document)
    program, arguments = run.command()
    done = subprocess.run([program, *arguments], cwd=run.cwd, capture_output=True, text=True)
    return run, done


@pytest.mark.parametrize("model", MODELS, ids=lambda p: p.stem)
def test_unedited_model_is_written_back_byte_for_byte(model, tmp_path):
    document = Document.open(model)
    document.save(tmp_path / "copy.inp")
    assert (tmp_path / "copy.inp").read_bytes() == model.read_bytes()


@pytest.mark.parametrize("model", MODELS, ids=lambda p: p.stem)
def test_columns_fit_every_line(model):
    document = Document.open(model)
    for section in SECTIONS:
        for _, _, row in document.rows(section):
            for column, value in zip(schema.columns(section, row, document), row[1:]):
                if column.kind != "fixed":
                    schema.check(column, value, document)


@pytest.mark.parametrize("raw", [b"[title]\r\nCafe \xe9 \x9e\r\n[JUNCTIONS]\r\nA 1",
                                 "[TITLE]\nčćž\n;c\n[UNKNOWN]\n x ; y".encode(), b"", b"\n\n"])
def test_odd_files_are_kept(raw):
    assert Document(raw).data() == raw


def test_section_names_like_the_engine():
    assert section_name("[SUBCATCHMENTS]") == "SUBCATCHMENTS"
    assert section_name("  [inlet_usage]\n") == "INLET_USAGE"
    assert section_name("[INLETS]") == "INLETS"
    assert section_name("[Junc]") == "JUNCTIONS"


def test_edit_changes_one_value_only(demo):
    document = Document.open(demo)
    before = document.text().splitlines()
    document.set_value("CONDUITS", "c2", 4, "0.02")
    after = document.text().splitlines()
    changed = [(a, b) for a, b in zip(before, after, strict=True) if a != b]
    assert len(changed) == 1
    assert changed[0][0].replace("0.013", "0.02 ") == changed[0][1]


def test_edit_keeps_comments_quotes_and_optional_values():
    document = Document(b'[JUNCTIONS]\n"my node"  1.5  2 ; note\nB 1\n')
    document.set_value("JUNCTIONS", "MY NODE", 1, "123.456")
    document.set_value("JUNCTIONS", "B", 2, "3")
    assert document.text() == '[JUNCTIONS]\n"my node"  123.456 2 ; note\nB 1 3\n'
    with pytest.raises(ValueError):
        document.set_value("JUNCTIONS", "B", 4, "1")
    with pytest.raises(ValueError):
        document.set_value("JUNCTIONS", "B", 1, "1;2")
    document.set_value("JUNCTIONS", "B", 2, "")
    assert document.row("JUNCTIONS", "B") == ["B", "1"]


@pytest.mark.parametrize("eol", ["\n", "\r\n"])
def test_section_text(demo, eol):
    document = Document(demo.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", eol.encode()))
    document.set_section_text("TAGS", "Node J1 upper\n")
    document.set_section_text("TITLE", "New title")
    again = Document(document.data())
    assert again.section_text("TITLE") == "New title" + eol
    assert again.names("JUNCTIONS") == ["J1", "J2", "J3"]
    assert again.section_text("TAGS") == "Node J1 upper" + eol
    with pytest.raises(ValueError):
        document.set_section_text("TAGS", "[OPTIONS]")


@pytest.mark.parametrize("section, name, column, value", [
    ("CONDUITS", "C1", 4, "abc"), ("CONDUITS", "C1", 1, "nowhere"),
    ("OUTFALLS", "O1", 3, "MAYBE"), ("OUTFALLS", "O1", 2, "FIXED")])
def test_wrong_values_are_refused(demo, section, name, column, value):
    document = Document.open(demo)
    row = document.row(section, name)
    with pytest.raises(ValueError):
        schema.check(schema.columns(section, row, document)[column - 1], value, document)


def test_results_match_an_independent_reader(library, demo):
    from swmm_api import read_out_file

    run, done = run_like_the_gui(Document.open(demo))
    assert done.returncode == 0, done.stdout + done.stderr
    ours, theirs = Results(run.out), read_out_file(str(run.out)).to_frame()
    assert list(ours.times) == list(theirs.index.values.astype("datetime64[s]"))
    count = 0
    order = {"link": ["flow", "depth", "velocity", "volume", "capacity"],
             "node": ["depth", "head", "volume", "lateral_inflow", "total_inflow", "flooding"],
             "subcatchment": ["rainfall", "snow_depth", "evaporation", "infiltration", "runoff",
                              "groundwater_outflow", "groundwater_elevation", "soil_moisture"],
             "system": ["air_temperature", "rainfall", "snow_depth", "infiltration", "runoff",
                        "dry_weather_inflow", "groundwater_inflow", "RDII_inflow", "direct_inflow",
                        "lateral_inflow", "flooding", "outflow", "volume", "evaporation", "PET"]}
    for kind, variables in order.items():
        for name in ours.names[kind]:
            for i, variable in enumerate(variables):
                part = theirs[kind].xs(variable, axis=1, level=-1)
                column = part.iloc[:, 0] if kind == "system" else part[name]
                np.testing.assert_allclose(ours.series(kind, name, i), column.to_numpy())
                count += 1
    assert count == theirs.shape[1]
    snapshot = ours.snapshot("node", 4, 10)
    assert snapshot[1] == ours.series("node", "J2", 4)[10]


def test_failed_run_gives_the_message(library, demo):
    demo.write_text(demo.read_text().replace("J1    J2", "J1    XX"))
    run, done = run_like_the_gui(Document.open(demo))
    assert done.returncode == 1
    assert run.last_message()[0] == "error"
    assert "ERROR" in run.rpt.read_text(errors="replace")


def test_model_with_external_file(library, demo, external_model):
    run, done = run_like_the_gui(Document.open(external_model))
    assert done.returncode == 0, run.last_message()
    plain, _ = run_like_the_gui(Document.open(demo))
    assert report_differences(run.rpt, plain.rpt, 0, 0) == []


@pytest.mark.skipif(not EPA, reason="SWMM_NRTESTSUITE not set")
@pytest.mark.parametrize("model", EPA, ids=lambda p: p.stem)
def test_run_from_the_gui_equals_a_plain_run(library, model, tmp_path, monkeypatch):
    """Same balances and summary tables as the engine gives for the original file."""
    folder = tmp_path / "m"
    shutil.copytree(model.parent, folder)
    monkeypatch.chdir(tmp_path)  # LID units write report files to the current folder
    run, done = run_like_the_gui(Document.open(folder / model.name))
    try:
        direct = isolated(run_engine, folder / model.name, tmp_path / "direct.rpt", library)
    except RuntimeError as error:
        assert done.returncode == 1  # models with an error on purpose
        assert str(error).startswith("SWMM error") and run.last_message()[0] == "error"
        return
    assert done.returncode == 0, run.last_message()
    assert report_differences(run.rpt, direct, 0, 0) == []
    if "Outfall Loading Summary" in direct.read_text(errors="replace"):
        Results(run.out)
