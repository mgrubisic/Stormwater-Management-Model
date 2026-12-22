"""Start with ``python python/swmm_gui [model.inp]`` or ``python -m swmm_gui``."""
import os
import sys
from pathlib import Path

if getattr(sys, "frozen", False):
    bundle = Path(sys._MEIPASS)
    for name in ("swmm5.dll", "libswmm5.so", "libswmm5.dylib"):
        if (bundle / "bin" / name).is_file():
            os.environ.setdefault("SWMM_LIB", str(bundle / "bin" / name))
else:
    here = Path(__file__).resolve().parent
    sys.path[:] = [p for p in sys.path if Path(p or ".").resolve() != here]
    sys.path.insert(0, str(here.parent))


def main():
    # The engine runs in a process of its own: it keeps global state, and a
    # stopped or crashed run cannot take the interface down.
    if sys.argv[1:2] == ["--worker"]:
        from swmm_gui.runner import worker

        return worker(*sys.argv[2:6])
    if sys.argv[1:2] == ["--worker-pyswmm"]:
        from swmm_gui.runner import worker_pyswmm

        return worker_pyswmm(*sys.argv[2:7])
    from swmm_gui.app import run

    return run(sys.argv)


if __name__ == "__main__":
    sys.exit(main())
