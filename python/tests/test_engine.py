"""The engine built from this repository, driven through swmm_engine."""
import math
import os
import re
import subprocess
import sys

import numpy as np
import pytest

import swmm_engine
from swmm_engine import NODE, NODE_INFLOW, NODE_LATFLOW, REPO, Engine
from swmm_gui.results import Results
from swmm_tools import peak_outfall_flow, report_differences, run_engine


def test_constants_match_header():
    path = REPO / "src/solver/include/swmm5.h"
    if not path.is_file():
        path = REPO / "include/swmm5.h"  # downloaded package
    header = path.read_text(errors="replace")
    header = re.sub(r"//.*", "", header)
    values = {}
    for body in re.findall(r"enum\w*\s*\w*\s*\{(.*?)\}", header, re.S):
        counter = 0
        for item in filter(None, (x.strip() for x in body.split(","))):
            if "=" in item:
                item, number = item.split("=")
                counter = int(number)
            values[item.strip()] = counter
            counter += 1
    names = [n for n in vars(swmm_engine)
             if re.match(r"(GAGE|SUBCATCH|NODE|LINK)(_[A-Z]+)?$", n)]
    assert names
    for name in names:
        assert getattr(swmm_engine, name) == values["swmm_" + name], name


def test_run(library, demo):
    with Engine(demo, lib=library) as sim:
        assert 52000 <= sim.version < 53000
        assert sim.names(NODE) == ["J1", "J2", "J3", "O1"]
        assert sum(1 for _ in sim.steps()) > 100
    assert all(abs(error) < 1.0 for error in sim.mass_balance_errors)
    assert peak_outfall_flow(sim.rpt) > 0


def test_relative_path(library, demo, monkeypatch):
    monkeypatch.chdir(demo.parent)
    assert peak_outfall_flow(run_engine(demo.name, lib=library)) > 0


def test_input_error_is_reported(library, demo):
    demo.write_text(demo.read_text().replace("J1    J2", "J1    XX"))
    with pytest.raises(RuntimeError, match="SWMM error"):
        with Engine(demo, lib=library):
            pass


def test_only_one_open_simulation(library, demo):
    with Engine(demo, lib=library):
        with pytest.raises(RuntimeError, match="Only one"):
            with Engine(demo, lib=library):
                pass


def test_inflow_can_be_changed_while_running(library, demo):
    def peak(extra):
        with Engine(demo, lib=library) as sim:
            node, highest = sim.index(NODE, "J1"), 0.0
            for _ in sim.steps():
                sim.set(NODE_LATFLOW, node, extra)
                highest = max(highest, sim.get(NODE_INFLOW, node))
        return highest

    assert peak(50.0) > peak(0.0) + 25.0


def run_command_line(library, inp, cwd):
    exe = library.parent / ("runswmm.exe" if sys.platform == "win32" else "runswmm")
    if not exe.is_file():
        pytest.skip("runswmm not found next to the library")
    done = subprocess.run([str(exe), str(inp), "demo.rpt", "demo.out"], cwd=cwd)
    assert done.returncode == 0
    return peak_outfall_flow(cwd / "demo.rpt")


def test_command_line_with_relative_paths(library, demo):
    assert run_command_line(library, demo.name, demo.parent) > 0


@pytest.mark.skipif(sys.platform == "win32", reason="Windows limits path lengths")
def test_path_longer_than_the_engine_buffers(library, demo):
    folder = demo.parent.joinpath(*["x" * 100] * 4)
    folder.mkdir(parents=True)
    long = folder / "m.inp"
    long.write_text(demo.read_text())
    assert run_command_line(library, long, demo.parent) > 0
    assert run_command_line(library, long.relative_to(demo.parent), demo.parent) > 0


def test_external_file_is_found_next_to_the_input(library, external_model, tmp_path):
    other = tmp_path / "elsewhere"
    other.mkdir()
    # as_posix(): forward slashes, on Windows too
    absolute = run_command_line(library, external_model.as_posix(), other)
    relative = run_command_line(library, os.path.relpath(external_model, other), other)
    assert absolute == relative > 0


def test_rain_barrel_without_a_drain_line(library, demo):
    """The engine used to apply the first curve of the model to such a barrel, and
    read past the end of the list if there was none. A curve that is not a number
    makes this visible every time: it must have no effect."""
    text = demo.read_text() + ("\n[LID_CONTROLS]\nBarrel RB\nBarrel STORAGE 1000 0.75 0 0\n"
                               "\n[LID_USAGE]\nS1 Barrel 10 100 0 0 20 0\n")
    reports = []
    for name, curve in (("without", ""), ("with", "\n[CURVES]\nUnused CONTROL 0 nan\nUnused 9999 nan\n")):
        model = demo.with_name(f"{name}.inp")
        model.write_text(text + curve)
        reports.append(run_engine(model, lib=library))
    assert report_differences(*reports, 0, 0) == []


STORAGE_MODEL = """[OPTIONS]
FLOW_UNITS {units}
FLOW_ROUTING {routing}
START_DATE 01/01/2026
END_DATE 01/01/2026
END_TIME 06:00:00
REPORT_STEP 00:05:00
ROUTING_STEP 10
[JUNCTIONS]
J1 10 5 0 0 0
J2 10 5 0 0 0
[STORAGE]
SU0 5 1 0 FUNCTIONAL 0 0 7 0 0
SU 5 4 0 {shape} 0 0
[OUTFALLS]
O1 0 FREE NO
O2 0 FREE NO
[CONDUITS]
C1 J1 SU 100 0.013 0 0 0 0
C2 J2 SU0 100 0.013 0 0 0 0
[ORIFICES]
OR SU O1 BOTTOM 0 0.65 NO 0
OR0 SU0 O2 BOTTOM 0 0.65 NO 0
[XSECTIONS]
C1 CIRCULAR 1.5 0 0 0 1
C2 CIRCULAR 1.5 0 0 0 1
OR CIRCULAR {orifice} 0 0 0
OR0 CIRCULAR {orifice} 0 0 0
[INFLOWS]
J1 FLOW "" FLOW 1 1 {inflow}
[REPORT]
NODES ALL
"""
# shape: volume at a depth, both in the units of the model
STORAGE_SHAPES = {
    "FUNCTIONAL 100 0.5 50": lambda d: 50 * d + 100 * d ** 1.5 / 1.5,
    "PYRAMIDAL 10 10 2": lambda d: 100 * d + 20 * 2 * d ** 2 + 16 * d ** 3 / 3,
    "CONICAL 10 8 2": lambda d: math.pi / 4 * (80 * d + 2 * 2 * 8 * d ** 2 + 4 * 4 * 0.8 * d ** 3 / 3),
}


@pytest.mark.parametrize("shape", STORAGE_SHAPES)
@pytest.mark.parametrize("routing", ["STEADY", "KINWAVE", "DYNWAVE"])
@pytest.mark.parametrize("units, inflow, orifice", [("CMS", 0.1, 0.15), ("CFS", 0.06, 0.08)])
def test_storage_depth_belongs_to_the_volume(library, tmp_path, shape, routing, units, inflow, orifice):
    """IMPORTANT FIX: EPA's 5.2.4 gives wrong depths and outflows here for SI units with
    steady or kinematic wave routing. See python/README.md."""
    model = tmp_path / "storage.inp"
    model.write_text(STORAGE_MODEL.format(units=units, routing=routing, shape=shape,
                                          inflow=inflow, orifice=orifice))
    run_engine(model, lib=library)
    results = Results(model.with_suffix(".out"))
    depth, volume = results.series("node", "SU", 0), results.series("node", "SU", 2)
    assert 0.5 < depth.max() < 4  # neither empty nor full, or the test shows nothing
    expected = np.array([STORAGE_SHAPES[shape](d) for d in depth])
    np.testing.assert_allclose(volume, expected, rtol=0.01, atol=0.02 * expected.max())
