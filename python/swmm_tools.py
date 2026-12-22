"""Helpers for parameter studies: edit input files, run, read reports."""
import multiprocessing
import re
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

DEMO_MODEL = Path(__file__).resolve().parent / "models" / "demo_catchment.inp"
OUTPUT_DIR = Path(__file__).resolve().parent / "output"


def modify_inp(source, target, factors):
    """Multiply input parameters for all objects of a section and write a new file.

    factors: {(SECTION, attribute): multiplier}, for example
    {("SUBCATCHMENTS", "imperviousness"): 1.2, ("CONDUITS", "roughness"): 0.8}
    """
    from swmm_api import read_inp_file

    model = read_inp_file(str(source))
    for (section, attribute), factor in factors.items():
        for obj in model[section].values():
            value = getattr(obj, attribute) * factor
            if attribute == "imperviousness":
                value = min(value, 100.0)
            setattr(obj, attribute, value)
    model.write_file(str(target))
    return Path(target)


def run_pyswmm(inp, rpt=None, memory_factors=None):
    """Run with PySWMM and return the report path.

    memory_factors: {Subcatchment attribute: multiplier}, applied in memory before
    the first step. Warning: ``percent_impervious`` is silently ignored by the
    underlying toolkit, use modify_inp for it.
    """
    from pyswmm import Simulation, Subcatchments

    inp = Path(inp).resolve()
    rpt = Path(rpt).resolve() if rpt else inp.with_suffix(".rpt")
    with Simulation(str(inp), reportfile=str(rpt), outputfile=str(rpt.with_suffix(".out"))) as sim:
        for sub in Subcatchments(sim):
            for attribute, factor in (memory_factors or {}).items():
                setattr(sub, attribute, getattr(sub, attribute) * factor)
        for _ in sim:
            pass
    return rpt


def run_engine(inp, rpt=None, lib=None):
    """Run with the engine built from this repository and return the report path."""
    from swmm_engine import Engine

    with Engine(inp, rpt, lib=lib) as sim:
        for _ in sim.steps():
            pass
    return sim.rpt


def isolated(function, *args):
    """Call function(*args) in a fresh process (SWMM keeps global state)."""
    context = multiprocessing.get_context("spawn")
    with ProcessPoolExecutor(max_workers=1, mp_context=context) as pool:
        return pool.submit(function, *args).result()


def runoff_depth(rpt):
    """Surface runoff depth from the runoff continuity table (mm or in)."""
    text = Path(rpt).read_text(errors="replace")
    return float(re.search(r"Surface Runoff\s*\.+\s+\S+\s+(\S+)", text)[1])


def peak_outfall_flow(rpt):
    """Maximum total outfall flow, in the flow units of the model."""
    text = Path(rpt).read_text(errors="replace").split("Outfall Loading Summary")[1]
    return float(re.search(r"^\s*System\s+[\d.]+\s+[\d.]+\s+([\d.]+)", text, re.M)[1])


def report_lines(rpt):
    """Balances and summary tables, without run times and time series."""
    text = Path(rpt).read_text(errors="replace")
    text = re.split(r"\*{5,}\s*\n\s*(?:Subcatchment|Node|Link) Time Series Results", text)[0]
    skip = ("Analysis begun", "Analysis ended", "Total elapsed", "PYSWMM", "EPA STORM WATER")
    return [ln.split() for ln in text.splitlines() if ln.strip() and not ln.strip().startswith(skip)]


def report_differences(a, b, rel=0.005, abs_=0.011):
    """Lines that differ between two reports; numbers may differ within tolerance."""
    def same(x, y):
        if x == y:
            return True
        try:
            x, y = float(x), float(y)
        except ValueError:
            return False
        return abs(x - y) <= max(abs_, rel * max(abs(x), abs(y)))

    first, second = report_lines(a), report_lines(b)
    if len(first) != len(second):
        return [("number of lines", len(first), len(second))]
    return [(p, q) for p, q in zip(first, second)
            if len(p) != len(q) or not all(map(same, p, q))]
