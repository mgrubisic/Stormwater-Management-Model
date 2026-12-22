"""Save simulation results as tables that are easy to analyse later with pandas.

One run = one folder:

    model.inp, model.rpt, model.out    the exact input and SWMM's own output
    nodes / links / subcatchments      one row per time and object
    system                             one row per time
    run.json                           units, engine, parameter factors, continuity errors

The time series hold the values at every REPORT_STEP of the model. The maxima in
the summary tables of the report are tracked at every computational step and can
therefore be higher than the maxima of the saved series.
"""
import hashlib
import json
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from swmm_tools import modify_inp, run_engine, run_pyswmm

KINDS = {"nodes": "node", "links": "link", "subcatchments": "subcatchment", "system": "system"}


def report_everything(source, target, report_step=None):
    """Write a copy of the input that saves all objects to the binary .out file.

    Without this, SWMM saves only the objects listed in the [REPORT] section.
    report_step: optional "HH:MM:SS" that replaces the REPORT_STEP of the model.
    """
    from swmm_api import read_inp_file

    model = read_inp_file(str(source))
    for key in ("SUBCATCHMENTS", "NODES", "LINKS"):
        model.REPORT[key] = "ALL"
    if report_step:
        model.OPTIONS["REPORT_STEP"] = datetime.strptime(report_step, "%H:%M:%S").time()
    model.write_file(str(target))
    return Path(target)


def read_tables(out_file):
    """Read a SWMM .out file into the four tables, as {name: DataFrame}."""
    from swmm_api import read_out_file

    data = read_out_file(str(out_file)).to_frame()
    tables = {}
    for table, kind in KINDS.items():
        if kind not in data.columns.get_level_values(0):
            continue
        part = data[kind]
        if kind == "system":
            frame = part.copy()
            frame.columns = part.columns.get_level_values(-1)
        else:
            names = part.columns.get_level_values(0).unique()
            frame = pd.concat([part[name].assign(name=name) for name in names])
            frame = frame[["name"] + [c for c in frame.columns if c != "name"]]
        frame.index.name = "time"
        frame.columns.name = None
        tables[table] = frame.reset_index()
    return tables


def _continuity_errors(rpt_text):
    errors = {}
    for key, title in (("runoff", "Runoff Quantity Continuity"),
                       ("flow", "Flow Routing Continuity")):
        found = re.search(title + r".*?Continuity Error \(%\)\s*\.+\s*(\S+)", rpt_text, re.S)
        if found:
            errors[key] = float(found[1])
    return errors


def save_run(model, folder, factors=None, engine="pyswmm", fmt="parquet",
             report_step=None, lib=None):
    """Run a model and save everything needed for later analysis into ``folder``.

    factors: parameter multipliers, see swmm_tools.modify_inp
    engine:  "pyswmm", or "repo" for the engine built from this repository
    fmt:     "parquet" or "csv"
    Files that the input refers to by relative path are not copied.
    """
    if engine not in ("pyswmm", "repo") or fmt not in ("parquet", "csv"):
        raise ValueError("engine must be 'pyswmm' or 'repo', fmt 'parquet' or 'csv'")
    model, folder = Path(model).resolve(), Path(folder).resolve()
    folder.mkdir(parents=True, exist_ok=True)
    inp, rpt = folder / "model.inp", folder / "model.rpt"
    shutil.copy(model, inp)
    if factors:
        modify_inp(inp, inp, factors)
    report_everything(inp, inp, report_step)
    if engine == "pyswmm":
        run_pyswmm(inp, rpt)
    else:
        run_engine(inp, rpt, lib=lib)

    tables = read_tables(rpt.with_suffix(".out"))
    for name, frame in tables.items():
        target = folder / f"{name}.{fmt}"
        if fmt == "parquet":
            frame.to_parquet(target, index=False)
        else:
            frame.to_csv(target, index=False)

    from swmm_api import read_inp_file

    options = read_inp_file(str(inp)).OPTIONS
    text = rpt.read_text(errors="replace")
    info = {
        "source_model": model.name,
        "input_sha256": hashlib.sha256(inp.read_bytes()).hexdigest(),
        "engine": engine,
        "engine_build": re.search(r"Build (\S+?)\)", text)[1],
        "flow_units": options.get("FLOW_UNITS", "CFS"),
        "report_step": str(options.get("REPORT_STEP", "")),
        "factors": [[s, a, f] for (s, a), f in (factors or {}).items()],
        "continuity_error_percent": _continuity_errors(text),
        "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    (folder / "run.json").write_text(json.dumps(info, indent=2), encoding="utf-8")
    return folder


def load_runs(study):
    """One row per run folder in ``study``, from the run.json files."""
    rows = []
    for path in sorted(Path(study).glob("*/run.json")):
        rows.append({"run": path.parent.name, **json.loads(path.read_text(encoding="utf-8"))})
    return pd.DataFrame(rows)


def load(study, table):
    """One table ('nodes', 'links', ...) from all runs in ``study``, with a ``run`` column."""
    frames = []
    for path in sorted(Path(study).glob("*/run.json")):
        folder = path.parent
        if (folder / f"{table}.parquet").is_file():
            frame = pd.read_parquet(folder / f"{table}.parquet")
        else:
            frame = pd.read_csv(folder / f"{table}.csv", parse_dates=["time"],
                                dtype={"name": str})
        frames.append(frame.assign(run=folder.name))
    if not frames:
        raise FileNotFoundError(f"no runs in {study}")
    return pd.concat(frames, ignore_index=True)
