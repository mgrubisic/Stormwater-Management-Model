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


def command():
    """Program and first arguments that start this application again."""
    if getattr(sys, "frozen", False):
        return sys.executable, []
    return sys.executable, [str(Path(__file__).resolve().parent)]


class Run:
    """Files of one run, in a temporary folder that goes away with the object."""

    def __init__(self, document):
        self._folder = tempfile.TemporaryDirectory(prefix="swmm-gui-", ignore_cleanup_errors=True)
        folder = Path(self._folder.name)
        self.inp, self.rpt = folder / "run.inp", folder / "run.rpt"
        self.out, self.status = folder / "run.out", folder / "status.txt"
        self.inp.write_bytes(document.run_data())
        self.status.write_text("")
        self.duration = document.duration_days()
        # report files of LID units with relative names go next to the model
        self.cwd = str(document.path.parent) if document.path else str(folder)

    def command(self):
        program, first = command()
        return program, [*first, "--worker", *map(str, (self.inp, self.rpt, self.out, self.status))]

    def last_message(self):
        """Last complete line of the status file, split at the first blank."""
        lines = self.status.read_text(encoding="utf-8", errors="replace").split("\n")[:-1]
        word, _, rest = (lines[-1] if lines else "").partition(" ")
        return word, rest

    def close(self):
        self._folder.cleanup()
