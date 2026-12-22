import os
import shutil
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from swmm_engine import find_library  # noqa: E402
from swmm_tools import DEMO_MODEL  # noqa: E402


@pytest.fixture
def demo(tmp_path):
    """A private copy of the demo model."""
    return Path(shutil.copy(DEMO_MODEL, tmp_path / "demo.inp"))


@pytest.fixture
def external_model(tmp_path):
    """The demo model with its rain in an external file with a relative name."""
    folder = tmp_path / "external model"
    (folder / "rain data").mkdir(parents=True)
    head, tail = DEMO_MODEL.read_text().split("[TIMESERIES]")
    storm, report = tail.split("[REPORT]")
    rows = [ln.split()[1:] for ln in storm.splitlines() if ln.startswith("STORM")]
    (folder / "rain data" / "storm.dat").write_text("".join(f"{t} {v}\n" for t, v in rows))
    inp = folder / "m.inp"
    inp.write_text(f'{head}[TIMESERIES]\nSTORM FILE "rain data/storm.dat"\n\n[REPORT]{report}')
    return inp


@pytest.fixture(scope="session")
def library():
    """The engine built from this repository; skip if it has not been built.
    In CI, SWMM_REQUIRE_LIB=1 turns the skip into a failure."""
    path = find_library()
    if path is None or not path.is_file():
        if os.environ.get("SWMM_REQUIRE_LIB"):
            pytest.fail("SWMM library not found")
        pytest.skip("SWMM library not built (see python/README.md)")
    return path
