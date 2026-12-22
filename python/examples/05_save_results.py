"""Save full results of several runs, then analyse them from the saved files.

    python python/examples/05_save_results.py [model.inp]
"""
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from swmm_results import load, load_runs, save_run  # noqa: E402
from swmm_tools import DEMO_MODEL, OUTPUT_DIR, isolated  # noqa: E402

CASES = {
    "base": {},
    "imperviousness_1.2": {("SUBCATCHMENTS", "imperviousness"): 1.2},
    "roughness_1.2": {("CONDUITS", "roughness"): 1.2},
}


def main():
    model = Path(sys.argv[1]) if len(sys.argv) > 1 else DEMO_MODEL
    study = OUTPUT_DIR / "study"
    shutil.rmtree(study, ignore_errors=True)  # only this example's own output
    for name, factors in CASES.items():
        isolated(save_run, model, study / name, factors)

    # from here on only the saved files are used
    print(load_runs(study)[["run", "flow_units", "continuity_error_percent"]].to_string(index=False))
    nodes = load(study, "nodes")
    peaks = nodes.pivot_table(index="name", columns="run", values="total_inflow", aggfunc="max")
    print("\npeak total inflow per node (at report steps):")
    print(peaks.round(1).to_string())
    print("\nsaved in:", study)


if __name__ == "__main__":
    main()
