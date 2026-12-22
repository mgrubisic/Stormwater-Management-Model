"""Reader for SWMM's binary results (.out), written after src/solver/output.c."""
import struct

import numpy as np

MAGIC = 516114522
FLOW_UNITS = ("CFS", "GPM", "MGD", "CMS", "LPS", "MLD")
KINDS = ("subcatchment", "node", "link", "system")


def _variables(si, flow, pollutants):
    rain, depth, length, volume = (("mm/h", "mm", "m", "m³") if si else
                                   ("in/h", "in", "ft", "ft³"))
    speed, temperature = ("m/s", "°C") if si else ("ft/s", "°F")
    evaporation = "mm/day" if si else "in/day"
    return {
        "subcatchment": [("Rainfall", rain), ("Snow depth", depth), ("Evaporation", evaporation),
                         ("Infiltration", rain), ("Runoff", flow), ("Groundwater flow", flow),
                         ("Groundwater elevation", length), ("Soil moisture", "-")] + pollutants,
        "node": [("Depth", length), ("Head", length), ("Volume", volume),
                 ("Lateral inflow", flow), ("Total inflow", flow), ("Flooding", flow)] + pollutants,
        "link": [("Flow", flow), ("Depth", length), ("Velocity", speed), ("Volume", volume),
                 ("Capacity", "-")] + pollutants,
        "system": [("Air temperature", temperature), ("Rainfall", rain), ("Snow depth", depth),
                   ("Infiltration", rain), ("Runoff", flow), ("Dry weather inflow", flow),
                   ("Groundwater inflow", flow), ("RDII inflow", flow), ("Direct inflow", flow),
                   ("Total lateral inflow", flow), ("Flooding", flow), ("Outfall flow", flow),
                   ("Storage volume", volume), ("Evaporation", evaporation),
                   ("Potential evaporation", evaporation)],
    }


class Results:
    """names[kind], variables[kind] = [(label, unit)], times (datetime64) and values."""

    def __init__(self, path):
        with open(path, "rb") as f:
            f.seek(0, 2)
            size = f.tell()
            if size < 14 * 4:
                raise ValueError("the results file is empty")
            f.seek(-6 * 4, 2)
            ids, _, start, periods, error, magic = struct.unpack("<6i", f.read(24))
            f.seek(0)
            first, self.version, units, subs, nodes, links, polls = struct.unpack("<7i", f.read(28))
            if magic != MAGIC or first != MAGIC:
                raise ValueError("this is not a complete SWMM results file")
            if error:
                raise ValueError(f"the run ended with error {error}")
            if periods <= 0:
                raise ValueError("the results hold no reporting periods")
            f.seek(ids)

            def read_names(count):
                found = []
                for _ in range(count):
                    length, = struct.unpack("<i", f.read(4))
                    raw = f.read(length)
                    try:
                        found.append(raw.decode("utf-8"))
                    except UnicodeDecodeError:
                        found.append(raw.decode("latin-1"))
                return found

            self.names = {"subcatchment": read_names(subs), "node": read_names(nodes),
                          "link": read_names(links), "system": ["System"]}
            names = read_names(polls)
            codes = struct.unpack(f"<{polls}i", f.read(4 * polls))
        pollutants = [(n, ("mg/L", "µg/L", "#/L")[c]) for n, c in zip(names, codes, strict=True)]
        self.flow_units = FLOW_UNITS[units]
        self.variables = _variables(units >= 3, self.flow_units, pollutants)
        self._offset, position = {}, 0
        for kind in KINDS:
            self._offset[kind] = position
            position += len(self.names[kind]) * len(self.variables[kind])
        self._data = np.memmap(path, mode="r", offset=start, shape=(periods,),
                               dtype=[("t", "<f8"), ("v", "<f4", (position,))])
        # days since 1899-12-30, rounded to whole seconds
        seconds = np.round(np.asarray(self._data["t"]) * 86400.0).astype("int64")
        self.times = np.datetime64("1899-12-30T00:00:00") + seconds.astype("timedelta64[s]")
        self._index = {k: {n.upper(): i for i, n in enumerate(v)} for k, v in self.names.items()}
        self._range = {}

    def find(self, kind, name):
        return self._index[kind].get(name.upper())

    def series(self, kind, name, variable):
        """All values of one variable (its number) at one object."""
        i = self.find(kind, name)
        if i is None:
            raise KeyError(name)
        column = self._offset[kind] + i * len(self.variables[kind]) + variable
        return np.array(self._data["v"][:, column], dtype=float)

    def _columns(self, kind, variable):
        step, start = len(self.variables[kind]), self._offset[kind]
        return slice(start + variable, start + len(self.names[kind]) * step, step)

    def snapshot(self, kind, variable, period):
        """One variable at all objects of a kind at one time."""
        return np.array(self._data["v"][period, self._columns(kind, variable)], dtype=float)

    def value_range(self, kind, variable):
        """(minimum, maximum) over all objects and times."""
        if (kind, variable) not in self._range:
            part = self._data["v"][:, self._columns(kind, variable)]
            self._range[kind, variable] = ((float(part.min()), float(part.max()))
                                           if part.size else (0.0, 0.0))
        return self._range[kind, variable]
