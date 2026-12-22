"""The engine built from this repository, driven through swmm_engine."""
import re
import subprocess
import sys

import pytest

import swmm_engine
from swmm_engine import NODE, NODE_INFLOW, NODE_LATFLOW, REPO, Engine
from swmm_tools import peak_outfall_flow, run_engine


def test_constants_match_header():
    header = (REPO / "src/solver/include/swmm5.h").read_text(errors="replace")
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


@pytest.mark.xfail(sys.platform.startswith("linux"), strict=False,
                   reason="runswmm can abort with relative paths when built with _FORTIFY_SOURCE")
def test_command_line_with_relative_paths(library, demo):
    exe = library.parent / ("runswmm.exe" if sys.platform == "win32" else "runswmm")
    if not exe.is_file():
        pytest.skip("runswmm not found next to the library")
    done = subprocess.run([str(exe), demo.name, "demo.rpt", "demo.out"], cwd=demo.parent)
    assert done.returncode == 0
    assert "Outfall Loading Summary" in (demo.parent / "demo.rpt").read_text(errors="replace")
