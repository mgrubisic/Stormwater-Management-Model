"""Change input parameters with swmm-api and run with PySWMM (no build needed).

    python python/examples/02_edit_inputs.py [model.inp]
"""
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from swmm_tools import (DEMO_MODEL, OUTPUT_DIR, isolated, modify_inp,  # noqa: E402
                        peak_outfall_flow, run_pyswmm, runoff_depth)


def main():
    model = Path(sys.argv[1]) if len(sys.argv) > 1 else DEMO_MODEL
    OUTPUT_DIR.mkdir(exist_ok=True)
    base = Path(shutil.copy(model, OUTPUT_DIR / "02_base.inp"))
    variant = modify_inp(base, OUTPUT_DIR / "02_variant.inp",
                         {("SUBCATCHMENTS", "imperviousness"): 1.2,
                          ("CONDUITS", "roughness"): 1.1})
    for inp in (base, variant):
        rpt = isolated(run_pyswmm, inp)
        print(f"{inp.name}: runoff depth {runoff_depth(rpt)}, "
              f"peak outfall flow {peak_outfall_flow(rpt)}")


if __name__ == "__main__":
    main()
