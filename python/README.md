# Using SWMM from Python

| Path | Content |
|---|---|
| `swmm_engine.py` | ctypes wrapper around the engine built from this repository |
| `swmm_tools.py` | edit input files, run, read and compare reports |
| `models/demo_catchment.inp` | small illustrative model (SI units), not a real catchment |
| `examples/` | four runnable scripts |
| `tests/` | pytest tests |

Commands below are run from the repository root. Example output goes to `python/output/`.

## Install

    pip install -r python/requirements.txt

For `swmm_engine.py` also build the engine:

    cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
    cmake --build build --config Release

The library is looked up in `build/`. To use another one, set `SWMM_LIB` to its full path
(64-bit Python needs a 64-bit library).

## Examples

| Script | Shows | Needs a build |
|---|---|---|
| `01_official_engine.py` | step through a run, read node inflows and continuity errors | yes |
| `02_edit_inputs.py` | change imperviousness and roughness with swmm-api | no |
| `03_pyswmm_runtime.py` | add inflow while the simulation runs | no |
| `04_sensitivity.py` | one-at-a-time sensitivity, parallel runs, CSV output | no |

"Official engine" in the first script means the C code of this repository, which follows EPA's
`develop` branch (version 5.2.4 plus later fixes).

## What can be changed, and when

* **Input file** (`modify_inp`): any attribute that swmm-api exposes, before the run.
* **SWMM API** (`Engine.set`): rainfall, node lateral inflow, outfall stage, link settings,
  routing step and report flags. Of these, the tests exercise node lateral inflow.
* **PySWMM, in memory**: subcatchment width, slope and area take effect if set before the first
  step (tested against editing the file). `percent_impervious` is ignored. Other PySWMM setters
  are not covered by these tests.

SWMM keeps global state. Run one simulation per process; `swmm_tools.isolated` starts a fresh one.

## Tests

    python -m pytest python/tests

| File | Checks |
|---|---|
| `test_engine.py` | wrapper constants against `swmm5.h`, running, errors, relative paths, runtime inflow |
| `test_parameters.py` | input rewriting, direction of parameter effects, memory against file changes |
| `test_cross_engine.py` | this repository's engine against the one shipped with PySWMM |
| `test_examples.py` | every example runs |
| `test_epa_models.py` | optional: EPA regression suite models run without errors |

Tests that need the built library are skipped without it (set `SWMM_REQUIRE_LIB=1` to fail instead).
The EPA models run when `SWMM_NRTESTSUITE` points to a checkout of
[USEPA/swmm-nrtestsuite](https://github.com/USEPA/swmm-nrtestsuite). The test does not compare
their results with EPA's benchmarks.

The original C++ unit test of the output library (needs Boost.Test):

    cmake -S . -B build-tests -DBUILD_TESTS=ON
    cmake --build build-tests --config Debug
    ctest --test-dir build-tests -C Debug --output-on-failure

## Known issues

* **`percent_impervious` through PySWMM** has no effect (swmm-toolkit 0.17.0).
* **`runswmm` with relative paths on Linux** can stop with `buffer overflow detected` when the
  compiler enables `_FORTIFY_SOURCE` (default on Ubuntu for optimized builds). Pass absolute
  paths. `swmm_engine.Engine` already does.

Both are marked as expected failures in the tests.

## Continuous integration

`.github/workflows/python-tests.yml` builds the engine and runs the tests on Linux and Windows.
GitHub disables Actions in new forks; enable them once on the repository's **Actions** tab.
The older `build-and-test.yml` depends on EPA's private package feed, so it now runs only when
started by hand.
