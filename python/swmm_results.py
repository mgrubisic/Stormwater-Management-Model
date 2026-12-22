"""Save simulation results as tables that are easy to analyse later with pandas.

One run = one folder:

    model.inp, model.rpt, model.out    the exact input and SWMM's own output
    nodes / links / subcatchments      one row per time and object
    system                             one row per time
    external/                          copies of the external files that the model reads
    run.json                           units, engine, versions, factors, continuity errors

The time series hold the values at every REPORT_STEP of the model. The maxima in
the summary tables of the report are tracked at every computational step and can
therefore be higher than the maxima of the saved series.
"""
import hashlib
import json
import platform
import re
import shutil
from datetime import datetime, timezone
from importlib.metadata import version
from pathlib import Path

import pandas as pd

from swmm_engine import find_library
from swmm_tools import (_apply_factors, _external_references, _is_relative, _locate, _section,
                        run_engine, run_pyswmm)

KINDS = {"nodes": "node", "links": "link", "subcatchments": "subcatchment", "system": "system"}


def _report_everything(model, report_step=None):
    """Make SWMM save all objects to the binary .out file. Without this, it saves
    only the objects listed in the [REPORT] section."""
    for key in ("SUBCATCHMENTS", "NODES", "LINKS"):
        model.REPORT[key] = "ALL"
    if report_step:
        model.OPTIONS["REPORT_STEP"] = datetime.strptime(report_step, "%H:%M:%S").time()


def _collect_external_files(model, source_dir, folder):
    """Point relative file references to ``folder/external``.

    Return the files to copy, as {source: target}. Absolute names are left alone.
    """
    targets = {}
    for name, assign, is_output in _external_references(model):
        if not _is_relative(name):
            continue
        source = _locate(source_dir, name)
        if not is_output and not source.is_file():
            raise FileNotFoundError(f"external file named in the input not found: {source}")
        if source not in targets:
            base, used, number = source.name, {t.name for t in targets.values()}, 1
            while base in used:
                number += 1
                base = f"{number}_{source.name}"
            targets[source] = folder / "external" / base
        assign(f"external/{targets[source].name}")
    # SWMM resolves the names in USE/SAVE RDII against the current directory, not
    # against the folder of the input file, so these have to be absolute.
    for key, name in list(_section(model, "FILES").items()):
        if key.upper().endswith("RDII") and _is_relative(name):
            model["FILES"][key] = str(folder / name)
    return targets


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


def _continuity_errors(rpt_text, pollutants):
    """Continuity errors in percent; for water quality one value per pollutant."""
    titles = {"Runoff Quantity Continuity": "runoff", "Flow Routing Continuity": "flow",
              "Runoff Quality Continuity": "runoff_quality",
              "Quality Routing Continuity": "quality_routing"}
    values, current = {}, None
    for line in rpt_text.splitlines():
        line = line.strip()
        current = next((k for t, k in titles.items() if line.startswith(t)), current)
        if current and line.startswith("Continuity Error (%)"):
            # quality tables are split into blocks of five pollutants
            values.setdefault(current, []).extend(map(float, line.split("..", 1)[1].strip(". ").split()))
            current = None
    return {key: dict(zip(pollutants, found, strict=True)) if "quality" in key else found[0]
            for key, found in values.items()}


def _sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def save_run(model, folder, factors=None, engine="pyswmm", fmt="parquet",
             report_step=None, lib=None):
    """Run a model and save everything needed for later analysis into ``folder``.

    factors: parameter multipliers, see swmm_tools.modify_inp
    engine:  "pyswmm", or "repo" for the engine built from this repository
    fmt:     "parquet" or "csv"
    report_step: optional "HH:MM:SS" that replaces the REPORT_STEP of the model

    External files with relative names are copied to ``folder/external``. Results of
    an earlier run in the same folder are removed before the new run starts, so a
    failed run is never mistaken for a finished one.
    """
    from swmm_api import read_inp_file

    if engine not in ("pyswmm", "repo") or fmt not in ("parquet", "csv"):
        raise ValueError("engine must be 'pyswmm' or 'repo', fmt 'parquet' or 'csv'")
    source, folder = Path(model).resolve(), Path(folder).resolve()
    inp, rpt = folder / "model.inp", folder / "model.rpt"

    # everything that can be wrong with the request is found before old results go
    data = read_inp_file(str(source))
    _apply_factors(data, factors or {})
    _report_everything(data, report_step)
    external = _collect_external_files(data, source.parent, folder)

    (folder / "external" if external else folder).mkdir(parents=True, exist_ok=True)
    old = [folder / "run.json", rpt, rpt.with_suffix(".out")]
    old += [folder / f"{table}.{ext}" for table in KINDS for ext in ("parquet", "csv")]
    for path in old:
        path.unlink(missing_ok=True)
    for path, target in external.items():
        if path.is_file() and path != target:
            shutil.copy(path, target)
    data.write_file(str(inp))
    hashes = {t.name: _sha256(t) for t in external.values() if t.is_file()}

    if engine == "pyswmm":
        run_pyswmm(inp, rpt)
    else:
        run_engine(inp, rpt, lib=lib)

    for name, frame in read_tables(rpt.with_suffix(".out")).items():
        target = folder / f"{name}.{fmt}"
        if fmt == "parquet":
            frame.to_parquet(target, index=False)
        else:
            frame.to_csv(target, index=False)

    versions = {"python": platform.python_version()}
    versions.update({name: version(name) for name in ("swmm-api", "pandas")})
    if engine == "pyswmm":
        versions.update({name: version(name) for name in ("pyswmm", "swmm-toolkit")})
    text = rpt.read_text(errors="replace")
    info = {
        "source_model": source.name,
        "input_sha256": _sha256(inp),
        "external_sha256": hashes,
        "engine": engine,
        "engine_build": re.search(r"Build (\S+?)\)", text)[1],
        "versions": versions,
        "format": fmt,
        "flow_units": data.OPTIONS.get("FLOW_UNITS", "CFS"),
        "report_step": str(data.OPTIONS.get("REPORT_STEP", "")),
        "factors": [[s, a, f] for (s, a), f in (factors or {}).items()],
        "continuity_error_percent": _continuity_errors(text, list(_section(data, "POLLUTANTS"))),
        "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    if engine == "repo":
        info["library_sha256"] = _sha256(lib or find_library())
    # written last: its presence marks a finished run
    (folder / "run.json").write_text(json.dumps(info, indent=2), encoding="utf-8")
    return folder


def load_runs(study):
    """One row per run folder in ``study``, from the run.json files."""
    rows = []
    for path in sorted(Path(study).glob("*/run.json")):
        rows.append({"run": path.parent.name, **json.loads(path.read_text(encoding="utf-8"))})
    return pd.DataFrame(rows)


def load(study, table):
    """One table ('nodes', 'links', ...) from all runs in ``study``, with a ``run`` column.

    Runs without such a table (a model without subcatchments, say) are left out.
    """
    if table not in KINDS:
        raise ValueError(f"table must be one of {', '.join(KINDS)}")
    frames = []
    for path in sorted(Path(study).glob("*/run.json")):
        folder = path.parent
        info = json.loads(path.read_text(encoding="utf-8"))
        # runs saved by the first version of this module have no "format"
        fmt = info.get("format") or ("csv" if (folder / "system.csv").is_file() else "parquet")
        file = folder / f"{table}.{fmt}"
        if not file.is_file():
            continue
        if fmt == "parquet":
            frame = pd.read_parquet(file)
        else:
            frame = pd.read_csv(file, parse_dates=["time"], dtype={"name": str})
        frames.append(frame.assign(run=folder.name))
    if not frames:
        raise FileNotFoundError(f"no saved table '{table}' in {study}")
    return pd.concat(frames, ignore_index=True)
