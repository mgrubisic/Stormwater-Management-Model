# Using SWMM from Python

| Path | Content |
|---|---|
| `swmm_engine.py` | ctypes wrapper around the engine built from this repository |
| `swmm_tools.py` | edit input files, run, read and compare reports |
| `swmm_results.py` | save full results as Parquet or CSV tables and load them again |
| `swmm_gui/` | graphical interface, see [its README](swmm_gui/README.md) |
| `models/demo_catchment.inp` | small illustrative model (SI units), not a real catchment |
| `examples/` | five runnable scripts |
| `tests/` | pytest tests |

Commands below are run from the repository root. Example output goes to `python/output/`.

## Install

    pip install -r python/requirements.txt

`swmm_engine.py` also needs the engine. Download a ready-made package (see the [main README](../README.md)),
which has it in `bin/`, or build it:

    cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
    cmake --build build --config Release

The library is looked up in `bin/` and `build/`. To use another one, set `SWMM_LIB` to its full path
(64-bit Python needs a 64-bit library).

## Examples

| Script | Shows | Needs a build |
|---|---|---|
| `01_official_engine.py` | step through a run, read node inflows and continuity errors | yes |
| `02_edit_inputs.py` | change imperviousness and roughness with swmm-api | no |
| `03_pyswmm_runtime.py` | add inflow while the simulation runs | no |
| `04_sensitivity.py` | one-at-a-time sensitivity, parallel runs, CSV output | no |
| `05_save_results.py` | save all time series of several runs and analyse them afterwards | no |

"Official engine" in the first script means the C code of this repository, which follows EPA's
`develop` branch (version 5.2.4 plus later fixes).

## Saving results for later analysis

    from swmm_results import save_run, load, load_runs

    save_run("model.inp", "study/base")
    save_run("model.inp", "study/rough", factors={("CONDUITS", "roughness"): 1.2})

    nodes = load("study", "nodes")   # time, name, depth, ..., total_inflow, flooding, run
    runs = load_runs("study")        # units, engine, factors, continuity errors

A folder may be used again: results of the earlier run are removed first, and `load` reads only
runs that finished.

Each run folder holds `model.inp`, `model.rpt`, `model.out`, the tables `nodes`, `links`,
`subcatchments` and `system` (Parquet by default, `fmt="csv"` for CSV) and `run.json`
(units, engine and package versions, factors, continuity errors, file hashes).

* SWMM saves to `.out` only the objects listed in the `[REPORT]` section. `save_run` sets all
  three lists to `ALL` in its copy of the input; a plain run of the demo model saves no objects.
* Series are sampled at `REPORT_STEP` (`report_step="00:01:00"` shortens it). Maxima in the
  report's summary tables are tracked at every computational step and can be higher.
* Very large outputs need a lot of memory: a 0.5 GB `.out` file took about 6 GB. A longer
  `REPORT_STEP` helps.
* Values are in the units of the model (`flow_units` in `run.json`).
* External files that the model reads by a relative name (rainfall, climate, time series, hot start)
  are copied to `external/`, so the folder can be moved and run again. Names given as absolute paths
  are left as they are. RDII interface files get absolute names, because SWMM looks them up
  in the current directory. Report files of LID units are not redirected.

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
| `test_results.py` | saved tables against the `.out` file and the report, loading, both engines |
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

## Important: storage units in SI models

> [!IMPORTANT]
> EPA's 5.2.4 and PySWMM up to 2.2.0 (swmm-toolkit 0.17.0) compute wrong depths and outflows for some
> storage units. The engine of this fork is corrected, so its results differ for these models.

A model is affected if **all three** hold:

1. flow units are SI: `CMS`, `LPS` or `MLD`,
2. `FLOW_ROUTING` is `STEADY` or `KINWAVE`,
3. a storage unit has the shape `FUNCTIONAL` with a coefficient and an exponent other than 0 (unless the
   exponent is 1 or the constant is 0), `CONICAL` or `PYRAMIDAL` with a side slope.

Dynamic wave routing is not affected, nor are `TABULAR`, `CYLINDRICAL` and `PARABOLIC` storage units.

Size of the error in a test model (storage 4 m deep, constant inflow of 100 L/s, 6 hours, kinematic wave):

| Shape | Final depth, EPA 5.2.4 | Final depth, corrected | Peak outflow, EPA 5.2.4 | Peak outflow, corrected |
|---|---|---|---|---|
| `FUNCTIONAL 100 0.5 50` | 4.00 m | 3.17 m | 101.8 L/s | 90.6 L/s |
| `PYRAMIDAL 10 10 2` | 1.09 m | 2.69 m | 53.0 L/s | 83.5 L/s |
| `CONICAL 10 8 2` | 4.00 m | 3.06 m | 101.8 L/s | 89.0 L/s |

**Cause:** `storage_getDepth()` in `src/solver/node.c` looks for the depth that belongs to a volume. It mixed
the units of the model with the feet used inside the engine, and passed the number of the storage unit where
the number of the node was expected.

**Source of the fix:** commit
[f470f0a](https://github.com/pyswmm/Stormwater-Management-Model/commit/f470f0a54eedb070f21614baaa4b67b5eba6de2a)
of pyswmm/Stormwater-Management-Model, a port of commit 3d09a10 of HydroCouple/openswmm.engine.

**Check:** `test_storage_depth_belongs_to_the_volume` compares depth and volume with the formula of each shape
for all three routing methods, in SI and US units. The results of 71 EPA example models did not change.

## Known issues

* **`percent_impervious` through PySWMM** has no effect (swmm-toolkit 0.17.0).
  It is marked as an expected failure in the tests.
* **Long names of external files**: SWMM cuts folder plus file name at 258 characters.

Fixed in this fork, still present in EPA's 5.2.4: `runswmm` with relative paths on Linux could stop
with `buffer overflow detected`, and long input paths were written past the end of a buffer. A rain barrel (LID type RB) without a
`DRAIN` line could crash the engine, because it read a curve that does not exist. For other engines
give the line, with coefficient 0 if there is no drain; the Python interface always writes it.

## Continuous integration

`.github/workflows/python-tests.yml` builds the engine and runs the tests on Linux and Windows.
`.github/workflows/build-packages.yml` builds the downloadable packages and tests them on machines
without the source code.
EPA's own `build-and-test.yml` was removed: it needs EPA's private package feed and a Windows
image that GitHub no longer offers.
