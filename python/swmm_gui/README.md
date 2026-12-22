# Python interface for SWMM

A new interface written in Python with PySide6 (Qt), as a free replacement for EPA's Delphi GUI.
It works on Windows and Linux and uses the engine of this repository. **Phases 1 and 2** and
the first part of phase 3 are done: models can be made, edited, run and analysed. It is not yet a full replacement.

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
* New models. Drawing nodes, links, subcatchments and rain gages; moving and reshaping them.
* Renaming, which follows every reference in the model, also in control rules and treatment
  expressions. Deleting, with a question if something else still needs the object.
* Forms with graphs for time series, curves, patterns, transects and cross-sections; simulation
  options.
* Water quality: pollutants, land uses with buildup and washoff, coverages, initial buildup,
  pollutant and dry weather inflows, RDII, treatment.
* LID: all eight types with their layers and pollutant removals, and their use in subcatchments.

* Longitudinal profile between any two nodes, with the water level at the time of the map slider
  and the highest water level; export as PNG, PDF, SVG or CSV.
* Marking everything upstream (with the contributing area) or downstream of an object.
* Comparison with another model file: what was added, removed or changed, without layout and
  comments; export as CSV.
* Export for GIS: shapefiles, GeoJSON, or a web map in one HTML page, with the peaks of the run.
* Runs controlled by a Python script through PySWMM (real-time control).

## Projects of github.com/pyswmm

The interface keeps the engine of this fork for its runs and adds:

| Project | Used for |
|---|---|
| [swmmio](https://github.com/pyswmm/swmmio) (MIT) | drawing the longitudinal profile, GeoJSON objects, the web map |
| [PySWMM](https://github.com/pyswmm/pyswmm) (BSD 2-Clause) with swmm-toolkit | runs with a control script |
| [pyswmm/Stormwater-Management-Model](https://github.com/pyswmm/Stormwater-Management-Model) | the [correction of storage units](../README.md#important-storage-units-in-si-models) in our engine |

They are installed as packages and not copied, so their updates arrive with `pip install -U`.

Parts of swmmio 0.8.7 are left out on purpose, because they gave wrong answers on EPA's example models:
its model comparison reports changes that do not exist in sections with several lines per object
(right for 30 of 69 models), and its report tables can return rows of another table, such as outfalls
as surcharged nodes. Comparison, tracing and peaks are computed here instead.

### Control with Python

*Simulation > Run with Python control (PySWMM)* opens a script with the functions `start`, `control` and
`end`. `control` is called every `EVERY` seconds of simulated time:

    EVERY = 60

    def control(sim, nodes, links):
        links["OR1"].target_setting = 0.2 if nodes["J5"].depth > 1.5 else 1.0

What the script prints appears at the end of the report. Such a run uses the engine inside PySWMM (EPA
5.2.4), which does **not** have the storage correction; the program recognises affected models and asks
first. Calling `control` at fixed intervals shifts the routing steps, so results can differ slightly from
a plain run (about 0.1 % for the demo model with `EVERY = 60`); with `EVERY = None` they are the same. In the packaged program, scripts can
import only the libraries that the program contains.

## Drawing

| Tool | Use |
|---|---|
| Nodes, rain gage | click the position |
| Links | click the start node, points between, the end node |
| Subcatchment | click the corners; right click or Enter closes it |
| Move | drag nodes and points; double click adds a point, right click removes one |

Esc cancels, the middle button pans, the wheel zooms, Ctrl+Z undoes. New objects get default values
(invert elevations are 0), so check their properties. Lengths and areas come from the map if its
units are meters or feet. Changing the flow units does not convert the values of the model.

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
| Longitudinal profile with animation | done |
| Comparison with observed data | phase 3 |
| Event statistics: histogram, frequency | phase 3 |
| Curves, patterns, transects, cross-section shapes | done, in their forms |

Any graph can also be exported as CSV.

## Not yet

**Rest of phase 3**: forms for groundwater, snow, climate, unit hydrographs, streets and inlets, control rules;
event statistics, observed data, backdrop images, printing.

Until then use the section editor, or EPA's GUI: both programs use the same files.

## Code

| File | Content |
|---|---|
| `document.py` | the input file, edited in place |
| `schema.py` | columns of the sections, checks |
| `objects.py` | where objects are named; adding, renaming, deleting |
| `data.py`, `forms.py` | series, curves, options, water quality, LID and their forms |
| `results.py` | reader for the binary results |
| `runner.py` | engine process |
| `network.py`, `profile.py`, `gis.py` | tracing, comparison, profile, GIS export |
| `mapview.py`, `plots.py`, `tables.py`, `app.py` | the windows |

The tests write every EPA example model back byte for byte, compare runs from the interface with
plain runs of the engine and compare the results reader with swmm-api. They rename every object of
the EPA models and require identical results, confirm the forms unchanged and require an unchanged
file, and build a model with the mouse on an empty map.
