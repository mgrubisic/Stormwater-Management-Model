"""Run the engine in a separate process and follow its progress through a file."""
import sys
import tempfile
import time
from pathlib import Path


def worker(inp, rpt, out, status):
    """Body of the engine process. Writes one line per message to ``status``."""
    from swmm_engine import Engine

    with open(status, "a", encoding="utf-8", buffering=1) as log:
        try:
            with Engine(inp, rpt, out, write_series=False) as sim:
                last = 0.0
                for days in sim.steps():
                    if time.monotonic() - last > 0.1:
                        last = time.monotonic()
                        log.write(f"at {days}\n")
            log.write("ok {} {} {}\n".format(*sim.mass_balance_errors))
            return 0
        except Exception as error:
            log.write("error " + " ".join(str(error).split()) + "\n")
            return 1


TEMPLATE = '''"""Control of a running simulation with PySWMM.

sim is the pyswmm.Simulation; nodes["J1"] and links["C1"] are its objects.
Useful: nodes["J1"].depth, .head, .total_inflow, .flooding, .generated_inflow(q);
links["P1"].flow, .current_setting and .target_setting = 0 to 1 (pumps, orifices,
weirs, outlets). Manual: https://www.pyswmm.org/docs
"""

EVERY = 60  # seconds of simulated time between two calls of control()


def start(sim, nodes, links):
    print("start", sim.start_time)


def control(sim, nodes, links):
    # Example: close an orifice while the water is high downstream
    # links["OR1"].target_setting = 0.2 if nodes["J5"].depth > 1.5 else 1.0
    pass


def end(sim, nodes, links):
    print("end", sim.current_time)
'''


def script_functions(text, name="control script"):
    """Compile a control script. Return a dictionary with its start, control, end and EVERY."""
    space = {"__name__": "swmm_control"}
    exec(compile(text, name, "exec"), space)
    if not any(callable(space.get(k)) for k in ("start", "control", "end")):
        raise ValueError("the script has none of the functions start, control, end")
    every = space.get("EVERY")
    if every is not None and not (isinstance(every, (int, float)) and every >= 1):
        raise ValueError("EVERY has to be a number of seconds, at least 1")
    return space


class _Named:
    """nodes["J1"]: the PySWMM object, made once."""

    def __init__(self, kind, sim):
        self._all, self._made = kind(sim), {}

    def __getitem__(self, name):
        if name not in self._made:
            self._made[name] = self._all[name]
        return self._made[name]

    def __iter__(self):
        return iter(self._all)


def worker_pyswmm(inp, rpt, out, status, script):
    """Body of the process of a run that a Python script controls through PySWMM."""
    import traceback

    from pyswmm import Links, Nodes, Simulation

    with open(status, "a", encoding="utf-8", buffering=1) as log:
        try:
            space = script_functions(Path(script).read_text(encoding="utf-8"))
            start, control, end = (space.get(k) or (lambda *_: None)
                                   for k in ("start", "control", "end"))
            with Simulation(inp, rpt, out) as sim:
                nodes, links = _Named(Nodes, sim), _Named(Links, sim)
                if space.get("EVERY"):
                    sim.step_advance(int(space["EVERY"]))
                start(sim, nodes, links)
                begin, last = sim.start_time, 0.0
                for _ in sim:
                    control(sim, nodes, links)
                    if time.monotonic() - last > 0.1:
                        last = time.monotonic()
                        log.write(f"at {(sim.current_time - begin).total_seconds() / 86400}\n")
                end(sim, nodes, links)
            log.write("ok {} {} {}\n".format(*continuity(Path(rpt).read_text(errors="replace"))))
            return 0
        except Exception as error:
            traceback.print_exc()
            log.write(f"error {type(error).__name__}: " + " ".join(str(error).split()) + "\n")
            return 1


def continuity(report):
    """Errors of runoff, flow and quality from the text of a report, 0 where there is none."""
    titles = ("Runoff Quantity Continuity", "Flow Routing Continuity", "Quality Routing Continuity")
    found, current = [0.0, 0.0, 0.0], None
    for line in report.splitlines():
        line = line.strip()
        if "Continuity" in line and not line.startswith("Continuity Error"):
            current = next((i for i, t in enumerate(titles) if line.startswith(t)), None)
        elif current is not None and line.startswith("Continuity Error (%)"):
            found[current] = max(map(float, line.split("..", 1)[1].strip(". ").split()), key=abs)
            current = None
    return found


def command():
    """Program and first arguments that start this application again."""
    if getattr(sys, "frozen", False):
        return sys.executable, []
    return sys.executable, [str(Path(__file__).resolve().parent)]


class Run:
    """Files of one run, in a temporary folder that goes away with the object."""

    def __init__(self, document, script=None):
        self._folder = tempfile.TemporaryDirectory(prefix="swmm-gui-", ignore_cleanup_errors=True)
        folder = Path(self._folder.name)
        self.inp, self.rpt = folder / "run.inp", folder / "run.rpt"
        self.out, self.status = folder / "run.out", folder / "status.txt"
        self.script = folder / "control.py" if script is not None else None
        if self.script:
            self.script.write_text(script, encoding="utf-8")
        self.inp.write_bytes(document.run_data())
        self.status.write_text("")
        self.duration = document.duration_days()
        # report files of LID units with relative names go next to the model
        self.cwd = str(document.path.parent) if document.path else str(folder)

    def command(self):
        program, first = command()
        files = [str(f) for f in (self.inp, self.rpt, self.out, self.status)]
        if self.script:
            return program, [*first, "--worker-pyswmm", *files, str(self.script)]
        return program, [*first, "--worker", *files]

    def last_message(self):
        """Last complete line of the status file, split at the first blank."""
        lines = self.status.read_text(encoding="utf-8", errors="replace").split("\n")[:-1]
        word, _, rest = (lines[-1] if lines else "").partition(" ")
        return word, rest

    def close(self):
        self._folder.cleanup()
