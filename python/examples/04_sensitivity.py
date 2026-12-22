"""One-at-a-time sensitivity study, runs in parallel, results written to CSV.

    python python/examples/04_sensitivity.py [model.inp]
"""
import csv
import multiprocessing
import shutil
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from swmm_tools import (DEMO_MODEL, OUTPUT_DIR, modify_inp,  # noqa: E402
                        peak_outfall_flow, run_pyswmm, runoff_depth)

PARAMETERS = [("SUBCATCHMENTS", "imperviousness"), ("SUBCATCHMENTS", "width"),
              ("SUBCATCHMENTS", "slope"), ("SUBAREAS", "n_imperv"), ("CONDUITS", "roughness")]
FACTORS = (0.8, 1.2)


def main():
    model = Path(sys.argv[1]) if len(sys.argv) > 1 else DEMO_MODEL
    OUTPUT_DIR.mkdir(exist_ok=True)
    base = Path(shutil.copy(model, OUTPUT_DIR / "04_base.inp"))

    cases = [("base", "", 1.0, base)]
    for section, attribute in PARAMETERS:
        for factor in FACTORS:
            target = OUTPUT_DIR / f"04_{attribute}_{factor}.inp"
            modify_inp(base, target, {(section, attribute): factor})
            cases.append((section, attribute, factor, target))

    context = multiprocessing.get_context("spawn")
    with ProcessPoolExecutor(mp_context=context) as pool:
        reports = list(pool.map(run_pyswmm, [case[3] for case in cases]))

    result = OUTPUT_DIR / "sensitivity.csv"
    with result.open("w", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["section", "parameter", "factor", "runoff_depth", "peak_outfall_flow"])
        for (section, attribute, factor, _), rpt in zip(cases, reports):
            row = [section, attribute, factor, runoff_depth(rpt), peak_outfall_flow(rpt)]
            writer.writerow(row)
            print(*row)
    print("written:", result)


if __name__ == "__main__":
    main()
