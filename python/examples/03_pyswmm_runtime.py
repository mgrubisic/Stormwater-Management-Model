"""Interact with a running simulation through PySWMM (no build needed).

    python python/examples/03_pyswmm_runtime.py

Uses the node and subcatchment names of the demo model.
"""
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pyswmm import Nodes, Simulation, Subcatchments  # noqa: E402

from swmm_tools import DEMO_MODEL, OUTPUT_DIR  # noqa: E402

OUTPUT_DIR.mkdir(exist_ok=True)
inp = shutil.copy(DEMO_MODEL, OUTPUT_DIR / "03_model.inp")

with Simulation(str(inp)) as sim:
    node = Nodes(sim)["J1"]
    sub = Subcatchments(sim)["S1"]
    sub.width = sub.width * 1.5  # takes effect only before the first step

    peak_depth = 0.0
    for step, _ in enumerate(sim):
        node.generated_inflow(20.0 if step < 200 else 0.0)  # extra inflow while running
        peak_depth = max(peak_depth, node.depth)

print(f"peak depth at J1: {peak_depth:.3f} m")
print("note: sub.percent_impervious cannot be changed in memory (silently ignored); "
      "edit the input file instead, see 02_edit_inputs.py")
