"""Helpers for parameter studies: edit input files, run, read reports."""
import multiprocessing
import re
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

DEMO_MODEL = Path(__file__).resolve().parent / "models" / "demo_catchment.inp"
OUTPUT_DIR = Path(__file__).resolve().parent / "output"


def _is_relative(name):
    """Same rule as isRelativePath() in src/solver/swmm5.c."""
    return ":" not in name and not name.startswith(("/", "\\"))


def _locate(folder, name):
    """Full path of an external file; accepts Windows separators on other systems."""
    path = (folder / name).resolve()
    if not path.is_file() and "\\" in name:
        other = (folder / name.replace("\\", "/")).resolve()
        if other.is_file():
            return other
    return path


def _section(model, name):
    """A section of the input, or {} if the model does not have it."""
    return (model[name] or {}) if name in model else {}


def _external_references(model):
    """Yield (name, setter, is_output) for every external file named in the input."""
    for section in ("RAINGAGES", "TIMESERIES"):
        for obj in _section(model, section).values():
            name = getattr(obj, "filename", None)
            if isinstance(name, str) and name:
                yield name, (lambda new, obj=obj: setattr(obj, "filename", new)), False

    climate = _section(model, "TEMPERATURE")
    entry = climate.get("FILE")
    if isinstance(entry, str) and entry:
        yield entry, (lambda new: climate.__setitem__("FILE", new)), False
    elif isinstance(entry, (list, tuple)) and entry:
        yield entry[0], (lambda new: climate.__setitem__("FILE", [new, *entry[1:]])), False

    files = _section(model, "FILES")
    for key, name in list(files.items()):
        yield name, (lambda new, key=key: files.__setitem__(key, new)), key.upper().startswith("SAVE")


def _apply_factors(model, factors):
    for (section, attribute), factor in factors.items():
        if not _section(model, section):
            raise KeyError(f"section [{section}] is missing or empty")
        for obj in model[section].values():
            value = getattr(obj, attribute) * factor
            if attribute == "imperviousness":
                value = min(value, 100.0)
            setattr(obj, attribute, value)


def modify_inp(source, target, factors):
    """Multiply input parameters for all objects of a section and write a new file.

    factors: {(SECTION, attribute): multiplier}, for example
    {("SUBCATCHMENTS", "imperviousness"): 1.2, ("CONDUITS", "roughness"): 0.8}

    If the target is in another folder, relative names of external files that the
    model reads become absolute. Files that it saves stay relative to the target.
    """
    from swmm_api import read_inp_file

    source_dir = Path(source).resolve().parent
    model = read_inp_file(str(source))
    _apply_factors(model, factors)
    if source_dir != Path(target).resolve().parent:
        for name, assign, is_output in _external_references(model):
            if _is_relative(name) and not is_output:
                assign(str(_locate(source_dir, name)))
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
