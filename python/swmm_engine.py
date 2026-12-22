"""Thin ctypes wrapper around the SWMM engine built from *this* repository.

In a package downloaded from GitHub the library is ready in ``bin/``. In a
checkout of the repository, build it first (from the repository root):

    cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
    cmake --build build --config Release

The library is searched for in ``bin/`` and ``build/``; set the environment variable
``SWMM_LIB`` to use a library located elsewhere. The engine keeps global
state, so only one simulation can be open per process.
"""
import ctypes as C
import os
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]

# object types and properties, same values as in src/solver/include/swmm5.h
GAGE, SUBCATCH, NODE, LINK = 0, 1, 2, 3
GAGE_RAINFALL = 100
SUBCATCH_RAINFALL, SUBCATCH_RUNOFF = 202, 205
NODE_DEPTH, NODE_LATFLOW, NODE_INFLOW = 303, 306, 307
LINK_SETTING, LINK_DEPTH, LINK_FLOW = 407, 411, 410


def find_library():
    """Return the path of the built engine library, or None."""
    if os.environ.get("SWMM_LIB"):
        return Path(os.environ["SWMM_LIB"]).resolve()
    names = ("libswmm5.so", "swmm5.dll", "libswmm5.dylib")
    folders = ("bin", "build/bin/Release", "build/bin", "build/src/solver/Release", "build/src/solver")
    for folder in folders:
        for name in names:
            path = REPO / folder / name
            if path.is_file():
                return path
    return None


class Engine:
    """``with Engine("model.inp") as sim: for days in sim.steps(): ...``"""

    _busy = False

    def __init__(self, inp, rpt=None, out=None, lib=None, write_series=True):
        """write_series=False leaves the time series tables out of the report file;
        balances and summary tables are always written."""
        lib = lib or find_library()
        if lib is None:
            raise FileNotFoundError("SWMM library not found: build it with CMake or set SWMM_LIB")
        self._l = l = C.CDLL(str(Path(lib).resolve()))
        l.swmm_getValue.restype = C.c_double
        l.swmm_getValue.argtypes = [C.c_int, C.c_int]
        l.swmm_setValue.restype = None
        l.swmm_setValue.argtypes = [C.c_int, C.c_int, C.c_double]
        l.swmm_getName.restype = None
        l.swmm_getName.argtypes = [C.c_int, C.c_int, C.c_char_p, C.c_int]
        # Absolute paths on purpose: with EPA's original code, relative paths can
        # abort the process on Linux (fixed in this fork, see the README).
        inp = Path(inp).resolve()
        self.rpt = Path(rpt).resolve() if rpt else inp.with_suffix(".rpt")
        self.out = Path(out).resolve() if out else self.rpt.with_suffix(".out")
        self._files = [os.fsencode(str(p)) for p in (inp, self.rpt, self.out)]
        self._write_series = write_series
        self.mass_balance_errors = None  # (runoff %, flow %, quality %), set on exit

    def _check(self, code):
        if code:
            msg = C.create_string_buffer(512)
            self._l.swmm_getError(msg, len(msg))
            raise RuntimeError(f"SWMM error {code}: {msg.value.decode(errors='replace').strip()}")

    def __enter__(self):
        if Engine._busy:
            raise RuntimeError("Only one SWMM simulation can be open per process")
        try:
            self._check(self._l.swmm_open(*self._files))
            self._check(self._l.swmm_start(1))
        except Exception:
            self._l.swmm_close()
            raise
        Engine._busy = True
        return self

    def __exit__(self, exc_type, exc, tb):
        try:
            self._l.swmm_end()
            errors = [C.c_float(), C.c_float(), C.c_float()]
            self._l.swmm_getMassBalErr(*map(C.byref, errors))
            self.mass_balance_errors = tuple(e.value for e in errors)
            if exc_type is None and self._write_series:
                self._l.swmm_report()
        finally:
            self._l.swmm_close()
            Engine._busy = False

    def steps(self):
        """Advance the simulation; yield the elapsed time in days after each step."""
        elapsed = C.c_double()
        while True:
            self._check(self._l.swmm_step(C.byref(elapsed)))
            if elapsed.value <= 0:
                return
            yield elapsed.value

    @property
    def version(self):
        return self._l.swmm_getVersion()

    def names(self, kind):
        out = []
        for i in range(self._l.swmm_getCount(kind)):
            buf = C.create_string_buffer(256)
            self._l.swmm_getName(kind, i, buf, len(buf))
            out.append(buf.value.decode(errors="replace"))
        return out

    def index(self, kind, name):
        i = self._l.swmm_getIndex(kind, name.encode())
        if i < 0:
            raise KeyError(name)
        return i

    def get(self, prop, index):
        return self._l.swmm_getValue(prop, index)

    def set(self, prop, index, value):
        """The official API can change only rainfall, node lateral inflow, outfall
        stage, link settings, routing step and report flags. Other parameters
        have to be changed in the input file (see ``swmm_tools.modify_inp``)."""
        self._l.swmm_setValue(prop, index, value)
