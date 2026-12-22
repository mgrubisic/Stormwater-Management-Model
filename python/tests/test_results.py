"""Saved result tables (swmm_results)."""
import json

import numpy as np
import pandas as pd
import pytest

from swmm_results import load, load_runs, save_run
from swmm_tools import isolated, peak_outfall_flow

ROWS = {"nodes": 4 * 72, "links": 3 * 72, "subcatchments": 3 * 72, "system": 72}


def pyswmm_series(out_file, node):
    """Read one series with PySWMM's own reader, independent of swmm-api."""
    from pyswmm import NodeSeries, Output

    with Output(str(out_file)) as out:
        return list(NodeSeries(out)[node].total_inflow.values())


def test_all_objects_and_steps_are_saved(demo, tmp_path):
    folder = isolated(save_run, demo, tmp_path / "run")
    for table, rows in ROWS.items():
        assert len(pd.read_parquet(folder / f"{table}.parquet")) == rows, table


def test_values_match_the_out_file(demo, tmp_path):
    folder = isolated(save_run, demo, tmp_path / "run")
    nodes = pd.read_parquet(folder / "nodes.parquet")
    saved = nodes[nodes["name"] == "J2"]["total_inflow"].to_numpy()
    np.testing.assert_allclose(saved, isolated(pyswmm_series, folder / "model.out", "J2"))


def test_series_peak_does_not_exceed_report_peak(demo, tmp_path):
    folder = isolated(save_run, demo, tmp_path / "run")
    nodes = pd.read_parquet(folder / "nodes.parquet")
    saved = nodes[nodes["name"] == "O1"]["total_inflow"].max()
    reported = peak_outfall_flow(folder / "model.rpt")
    assert 0.9 * reported < saved <= 1.001 * reported


def test_report_step_can_be_shortened(demo, tmp_path):
    folder = isolated(save_run, demo, tmp_path / "run", None, "pyswmm", "parquet", "00:01:00")
    assert len(pd.read_parquet(folder / "system.parquet")) == 5 * ROWS["system"]


@pytest.mark.parametrize("fmt", ["parquet", "csv"])
def test_study_can_be_loaded(demo, tmp_path, fmt):
    study = tmp_path / "study"
    factors = {("CONDUITS", "roughness"): 1.2}
    isolated(save_run, demo, study / "base", None, "pyswmm", fmt)
    isolated(save_run, demo, study / "rough", factors, "pyswmm", fmt)
    runs = load_runs(study)
    assert list(runs["run"]) == ["base", "rough"]
    assert runs.set_index("run").loc["rough", "factors"] == [["CONDUITS", "roughness", 1.2]]
    links = load(study, "links")
    assert len(links) == 2 * ROWS["links"]
    assert pd.api.types.is_datetime64_any_dtype(links["time"])
    info = json.loads((study / "base" / "run.json").read_text(encoding="utf-8"))
    assert info["flow_units"] == "LPS" and set(info["continuity_error_percent"]) == {"runoff", "flow"}


def test_repository_engine_gives_the_same_tables(library, demo, tmp_path):
    ours = isolated(save_run, demo, tmp_path / "repo", None, "repo", "parquet", None, library)
    theirs = isolated(save_run, demo, tmp_path / "pyswmm")
    for table in ROWS:
        pd.testing.assert_frame_equal(pd.read_parquet(ours / f"{table}.parquet"),
                                      pd.read_parquet(theirs / f"{table}.parquet"),
                                      check_exact=False, rtol=5e-3, atol=1e-2)
