# Python interface for SWMM

A new interface written in Python with PySide6 (Qt), as a free replacement for EPA's Delphi GUI.
It works on Windows and Linux and uses the engine of this repository. **Phase 1**: a usable core,
not yet a full replacement.

## Start

Download `swmm-python-gui-windows-x64` or `swmm-python-gui-linux-x86_64` from the newest run of the
[Python GUI](../../../../actions/workflows/gui-python.yml) workflow, or from a checkout with a built
engine:

    pip install -r python/requirements-gui.txt
    python python/run_gui.py [model.inp]

## What works

* Open and save `.inp` models. An edit replaces one value in one line; comments, alignment and
  everything the interface does not know stay as they are.
* Map of the network, coloured by results, with a time slider and animation.
* Property table for rain gages, subcatchments, nodes and links, with checks and undo.
* **Every** section of the input can be edited as text (Ctrl+E), also those without a form.
* Run (F9), progress, stop. The engine runs in a process of its own on a copy of the model.
* Graphs, result tables, report.

## Graphs

EPA's GUI uses the commercial TeeChart library. Here two free libraries share the work:

| Use | Library | Licence |
|---|---|---|
| Interactive graphs: zoom, pan, values under the pointer, long series | PyQtGraph | MIT |
| Figures in files: PDF, SVG, PNG at 300 dpi | Matplotlib | BSD-type |

| Graph in EPA's GUI | State |
|---|---|
| Time series, two axes | done |
| Scatter | done |
| Longitudinal profile with animation | phase 3 |
| Comparison with observed data | phase 3 |
| Event statistics: histogram, frequency | phase 3 |
| Curves, transects, cross-section shapes | phase 2, with their editors |

Any graph can also be exported as CSV.

## Not yet

* Phase 2: drawing and deleting objects, renaming, new models, forms for time series, curves,
  cross-sections and options.
* Phase 3: forms for LID, water quality and groundwater, profiles, statistics, calibration
  data, printing.

Until then use the section editor, or EPA's GUI: both programs use the same files.

## Code

| File | Content |
|---|---|
| `document.py` | the input file, edited in place |
| `schema.py` | columns of the sections, checks |
| `results.py` | reader for the binary results |
| `runner.py` | engine process |
| `mapview.py`, `plots.py`, `tables.py`, `app.py` | the windows |

The tests write every EPA example model back byte for byte, compare runs from the interface with
plain runs of the engine and compare the results reader with swmm-api.
