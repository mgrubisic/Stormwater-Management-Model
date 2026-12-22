"""Run the engine built from this repository, step by step (needs a CMake build).

    python python/examples/01_official_engine.py [model.inp]
"""
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from swmm_engine import NODE, NODE_INFLOW, Engine  # noqa: E402
from swmm_tools import DEMO_MODEL, OUTPUT_DIR  # noqa: E402

model = Path(sys.argv[1]) if len(sys.argv) > 1 else DEMO_MODEL
OUTPUT_DIR.mkdir(exist_ok=True)
inp = shutil.copy(model, OUTPUT_DIR / "01_model.inp")

with Engine(inp) as sim:
    nodes = sim.names(NODE)
    peak = dict.fromkeys(nodes, 0.0)
    print("engine version:", sim.version)
    for _ in sim.steps():
        for i, name in enumerate(nodes):
            peak[name] = max(peak[name], sim.get(NODE_INFLOW, i))

for name, value in peak.items():
    print(f"peak total inflow at {name}: {value:.1f}")
print("continuity errors [%] (runoff, flow, quality):",
      tuple(round(e, 3) for e in sim.mass_balance_errors))
print("report:", sim.rpt)
