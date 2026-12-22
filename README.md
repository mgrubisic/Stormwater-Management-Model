ORD Stormwater-Management-Model Solver
==================================

Stormwater Management Model (aka "SWMM") solver only


> **This is a fork** of [USEPA/Stormwater-Management-Model](https://github.com/USEPA/Stormwater-Management-Model).
> The `python/` directory and the `python-tests` workflow were added here. They are not part of EPA's
> project and are not endorsed by EPA.

> [!IMPORTANT]
> **Storage units: this engine gives different, corrected results from EPA's 5.2.4.** With SI flow units
> (CMS, LPS, MLD), steady or kinematic wave routing and a storage unit of `FUNCTIONAL` (with an exponent),
> `CONICAL` or `PYRAMIDAL` shape, EPA's engine finds a wrong water depth and outflow. The continuity error
> in the report can stay near zero, so nothing points to it. Such models computed with EPA SWMM 5.2.4 or
> with PySWMM up to 2.2.0 (swmm-toolkit 0.17.0) should be run again. [Details and numbers](python/README.md#important-storage-units-in-si-models)

## Build Status
[![Build packages](../../actions/workflows/build-packages.yml/badge.svg)](../../actions/workflows/build-packages.yml)
[![Python and unit tests](../../actions/workflows/python-tests.yml/badge.svg)](../../actions/workflows/python-tests.yml)

## Download a ready-made build

GitHub builds the engine for Windows x64 and Linux x86_64 after every change, so nothing has to be
compiled locally. Open the newest successful run of
[Build packages](../../actions/workflows/build-packages.yml?query=branch%3Adevelop+is%3Asuccess) and download
`swmm-windows-x64` or `swmm-linux-x86_64` at the bottom of the page (needs a GitHub login; kept for
90 days). Published versions, if any, are under [Releases](../../releases).

Unpack it, open a terminal in the folder that contains `bin` and `python`, and run:

    pip install -r python/requirements.txt
    python python/examples/01_official_engine.py

To publish a release: **Actions > Build packages > Run workflow**, enter a new tag such as
`v5.2.4-grit.1`.

## Graphical user interface

A new interface in Python (PySide6) for Windows and Linux is being developed in
[python/swmm_gui/](python/swmm_gui/README.md). GitHub builds it as a program that needs no installation.

The source code of EPA's Windows GUI is in [gui/](gui/README.md). It needs Delphi to build and is not
part of the packages.

## Quick start with Python

Run examples that need no compiler (PySWMM and swmm-api):

    pip install -r python/requirements.txt
    python python/examples/02_edit_inputs.py
    python python/examples/03_pyswmm_runtime.py
    python python/examples/04_sensitivity.py
    python python/examples/05_save_results.py

Build the engine from this repository (CMake 3.13+ and a C/C++ compiler), then use it from Python
and run all tests:

    cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
    cmake --build build --config Release
    python python/examples/01_official_engine.py
    python -m pytest python/tests

| Goal | Use |
|---|---|
| Change any value written in the input file (sensitivity, calibration, scenarios) | `swmm_tools.modify_inp` (swmm-api) |
| Interact with a running simulation | PySWMM |
| Run exactly the C code in this repository | `swmm_engine.Engine` (ctypes) |
| Save all results for later analysis (Parquet or CSV) | `swmm_results.save_run` |

> **Note:** setting `percent_impervious` in memory through PySWMM has no effect and raises no error.
> Change it in the input file.

Details, tests and known issues: [python/README.md](python/README.md).

## Disclaimer 
The United States Environmental Protection Agency (EPA) GitHub project code is provided on an "as is" basis and the user assumes responsibility for its use. EPA has relinquished control of the information and no longer has responsibility to protect the integrity, confidentiality, or availability of the information. Any reference to specific commercial products, processes, or services by service mark, trademark, manufacturer, or otherwise, does not constitute or imply their endorsement, recommendation or favoring by EPA. The EPA seal and logo shall not be used in any manner to imply endorsement of any commercial product or activity by EPA or the United States Government.


## Introduction
This is the official SWMM source code repository maintained by US EPA Office of Research and Development, Center For Environmental Solutions & Emergency Response, Water Infrastructure Division located in Cincinnati, Ohio.

SWMM is a dynamic hydrology-hydraulic water quality simulation model. It is used for single event or long-term (continuous) simulation of runoff quantity and quality from primarily urban areas. SWMM source code is written in the C Programming Language and released in the Public Domain.


## Find Out More
EPA's releases are found at the official [SWMM Website](http://www.epa.gov/water-research/storm-water-management-model-swmm).

The source code here is EPA's `develop` branch: release 5.2.4 plus two later changes that EPA marked
5.2.5 (a hot start file fix in `hotstart.c`, the flow format in `statsrpt.c`). This fork also fixes
buffer overflows in `swmm5.c` (finding the folder of the input file) and a crash in `lid.c` (rain
barrel without a `DRAIN` line). Neither touches the computations. **It also corrects the computed depth of
storage units** (`node.c`, see the note at the top). The engine still reports itself as build 5.2.4.
