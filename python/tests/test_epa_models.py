"""Optional: run the models of USEPA/swmm-nrtestsuite with this repository's engine.

Set SWMM_NRTESTSUITE to a checkout of https://github.com/USEPA/swmm-nrtestsuite.
This checks that each model runs; it does not compare with benchmark results.
"""
import os
import shutil
from pathlib import Path

import pytest

from swmm_tools import isolated, run_engine

SUITE = os.environ.get("SWMM_NRTESTSUITE")
MODELS = sorted((Path(SUITE) / "public" / "update_v52").glob("*.inp")) if SUITE else []


@pytest.mark.skipif(not SUITE, reason="SWMM_NRTESTSUITE not set")
def test_suite_has_models():
    assert MODELS, "no *.inp files in SWMM_NRTESTSUITE/public/update_v52"


@pytest.mark.skipif(not MODELS, reason="no EPA models")
@pytest.mark.parametrize("model", MODELS, ids=lambda p: p.stem)
def test_model_runs(library, tmp_path, model):
    shutil.copytree(model.parent, tmp_path / "m")  # some models read neighbouring files
    rpt = isolated(run_engine, tmp_path / "m" / model.name, tmp_path / "result.rpt", library)
    text = rpt.read_text(errors="replace")
    assert "Analysis ended on" in text
    assert not any(line.strip().startswith("ERROR") for line in text.splitlines())
