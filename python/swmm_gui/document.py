"""A SWMM input file that is edited in place.

Every line is kept as it was read. An edit replaces one value in one line, so
comments, alignment, unknown sections and everything the interface does not know
about are written back unchanged.
"""
import re
from datetime import datetime
from pathlib import Path

# Section keywords as in src/solver/text.h. SWMM compares only this beginning.
KEYWORDS = {
    "TITLE": "TITLE", "OPTION": "OPTIONS", "FILE": "FILES", "RAINGAGE": "RAINGAGES",
    "TEMPERATURE": "TEMPERATURE", "EVAP": "EVAPORATION", "SUBCATCHMENT": "SUBCATCHMENTS",
    "SUBAREA": "SUBAREAS", "INFIL": "INFILTRATION", "AQUIFER": "AQUIFERS",
    "GROUNDWATER": "GROUNDWATER", "SNOWPACK": "SNOWPACKS", "JUNC": "JUNCTIONS",
    "OUTFALL": "OUTFALLS", "STORAGE": "STORAGE", "DIVIDER": "DIVIDERS", "CONDUIT": "CONDUITS",
    "PUMP": "PUMPS", "ORIFICE": "ORIFICES", "WEIR": "WEIRS", "OUTLET": "OUTLETS",
    "XSECT": "XSECTIONS", "TRANSECT": "TRANSECTS", "LOSS": "LOSSES", "CONTROL": "CONTROLS",
    "POLLUT": "POLLUTANTS", "LANDUSE": "LANDUSES", "BUILDUP": "BUILDUP", "WASHOFF": "WASHOFF",
    "COVERAGE": "COVERAGES", "INFLOW": "INFLOWS", "DWF": "DWF", "PATTERN": "PATTERNS",
    "RDII": "RDII", "HYDROGRAPH": "HYDROGRAPHS", "LOADING": "LOADINGS",
    "TREATMENT": "TREATMENT", "CURVE": "CURVES", "TIMESERIES": "TIMESERIES",
    "REPORT": "REPORT", "MAP": "MAP", "COORDINATE": "COORDINATES", "VERTICES": "VERTICES",
    "POLYGON": "POLYGONS", "SYMBOL": "SYMBOLS", "LABEL": "LABELS", "BACKDROP": "BACKDROP",
    "TAG": "TAGS", "PROFILE": "PROFILES", "LID_CONTROL": "LID_CONTROLS",
    "LID_USAGE": "LID_USAGE", "GW_FLOW": "GW_FLOW", "GWF": "GWF", "ADJUSTMENT": "ADJUSTMENTS",
    "EVENT": "EVENTS", "STREET": "STREETS", "INLET": "INLETS", "INLET_USAGE": "INLET_USAGE",
}
SECTIONS = list(KEYWORDS.values())

_TOKEN = re.compile(r'"([^"]*)"?|([^\s"]\S*)')


def section_name(header):
    """Canonical name of a header line, or its own text if SWMM does not know it."""
    word = header.strip().lstrip("[").split("]")[0].strip().upper()
    found = [k for k in KEYWORDS if word.startswith(k)]
    return KEYWORDS[max(found, key=len)] if found else word


def tokens(line):
    """[(start, end, value)] of a line, split the way the engine does it."""
    end = line.find(";")
    text = line if end < 0 else line[:end]
    return [(m.start(), m.end(), m[1] if m[1] is not None else m[2])
            for m in _TOKEN.finditer(text)]


def values(line):
    return [t[2] for t in tokens(line)]


def quote(value):
    value = str(value).strip()
    if '"' in value or ";" in value or "\n" in value:
        raise ValueError('a value cannot contain ", ; or a line break')
    return f'"{value}"' if re.search(r"\s", value) else value


def is_relative(name):
    """Same rule as isRelativePath() in src/solver/swmm5.c."""
    return ":" not in name and not name.startswith(("/", "\\"))


class Section:
    def __init__(self, name, header, lines=None):
        self.name, self.header, self.lines = name, header, lines or []


class Document:
    def __init__(self, data=b"", path=None):
        self.path = Path(path).resolve() if path else None
        try:
            text, self.encoding = data.decode("utf-8"), "utf-8"
        except UnicodeDecodeError:
            text, self.encoding = data.decode("latin-1"), "latin-1"  # maps every byte
        self.eol = "\r\n" if "\r\n" in text else "\n"
        self.sections = [Section("", "")]  # whatever stands before the first header
        for line in re.findall(r"[^\n]*\n|[^\n]+", text):
            if line.lstrip().startswith("["):
                self.sections.append(Section(section_name(line), line))
            else:
                self.sections[-1].lines.append(line)
        self._index = {}

    @classmethod
    def open(cls, path):
        return cls(Path(path).read_bytes(), path)

    def text(self):
        return "".join(s.header + "".join(s.lines) for s in self.sections)

    def data(self):
        return self.text().encode(self.encoding)

    def save(self, path=None):
        path = Path(path).resolve() if path else self.path
        data = self.data()  # may fail: nothing has been touched yet
        part = path.with_name(path.name + ".part")
        part.write_bytes(data)
        part.replace(path)
        self.path = path

    # ---- reading
    def rows(self, name):
        """Yield (section, line number, values) for every data line of a section."""
        for section in self.sections:
            if section.name == name:
                for i, line in enumerate(section.lines):
                    found = values(line)
                    if found:
                        yield section, i, found

    def index(self, name):
        """{NAME: (section, line number)}; SWMM names ignore case."""
        if name not in self._index:
            table = {}
            for section, i, found in self.rows(name):
                if name == "TRANSECTS":  # named in the X1 line
                    if found[0].upper() == "X1" and len(found) > 1:
                        table.setdefault(found[1].upper(), (section, i))
                else:
                    table.setdefault(found[0].upper(), (section, i))
            self._index[name] = table
        return self._index[name]

    def names(self, name):
        column = 1 if name == "TRANSECTS" else 0
        return [values(s.lines[i])[column] for s, i in self.index(name).values()]

    def row(self, name, key):
        """Values of the first line that belongs to ``key``, or None."""
        found = self.index(name).get(key.upper())
        return values(found[0].lines[found[1]]) if found else None

    def option(self, key, default=""):
        row = self.row("OPTIONS", key)
        return row[1] if row and len(row) > 1 else default

    def points(self, name):
        """{NAME: [(x, y), ...]} of COORDINATES, VERTICES, POLYGONS or SYMBOLS."""
        table = {}
        for _, _, found in self.rows(name):
            try:
                table.setdefault(found[0].upper(), []).append((float(found[1]), float(found[2])))
            except (IndexError, ValueError):
                continue
        return table

    def duration_days(self):
        try:
            def moment(prefix):
                date = self.option(prefix + "_DATE").replace("-", "/")
                time = (self.option(prefix + "_TIME") or "0:00").split(":")
                day = datetime.strptime(date, "%m/%d/%Y").toordinal()
                return day + sum(float(x) / d for x, d in zip(time, (24, 1440, 86400)))
            return max(moment("END") - moment("START"), 0) or None
        except (ValueError, IndexError):
            return None

    # ---- editing
    def changed(self):
        self._index.clear()

    def set_value(self, name, key, column, value):
        """Replace one value. Return (section, line number, old line, new line)."""
        section, i = self.index(name)[key.upper()]
        line = section.lines[i]
        found = tokens(line)
        new = quote(value)
        if column < len(found):
            start, end, _ = found[column]
            if not new:
                if column != len(found) - 1:
                    raise ValueError("only the last value of a line can be left empty")
                edited = line[:start].rstrip() + line[end:]
            else:
                # use up or refill the blanks after the value to keep the columns aligned
                tail = line[end:]
                body = tail.lstrip(" ")
                blanks = len(tail) - len(body)
                if body.strip():
                    tail = " " * max(1, blanks + (end - start) - len(new)) + body
                edited = line[:start] + new + tail
        elif not new:
            return section, i, line, line
        elif column == len(found):
            end = found[-1][1]
            edited = line[:end] + " " + new + line[end:]
        else:
            raise ValueError("fill in the values before this one first")
        section.lines[i] = edited
        return section, i, line, edited

    def section_text(self, name):
        """Text below the header(s) of a section."""
        return "".join("".join(s.lines) for s in self.sections if s.name == name)

    def set_section_text(self, name, text):
        lines = re.findall(r"[^\n]*\n|[^\n]+", text.replace("\r\n", "\n"))
        if any(line.lstrip().startswith("[") for line in lines):
            raise ValueError("a line cannot start with [")
        lines = [line.rstrip("\n") + self.eol for line in lines]
        same = [s for s in self.sections if s.name == name]
        if not same:
            last = self.sections[-1]
            for part in (last.lines[-1:] or [last.header]):
                if part and not part.endswith("\n"):
                    if last.lines:
                        last.lines[-1] += self.eol
                    else:
                        last.header += self.eol
            same = [Section(name, f"[{name}]{self.eol}")]
            self.sections.append(same[0])
        elif not same[0].header.endswith("\n"):
            same[0].header += self.eol
        same[0].lines = lines
        for section in same[1:]:
            section.lines = []
        self.changed()

    def snapshot(self):
        return [(s, s.header, list(s.lines)) for s in self.sections]

    def restore(self, snapshot):
        self.sections = [s for s, _, _ in snapshot]
        for section, header, lines in snapshot:
            section.header, section.lines = header, list(lines)
        self.changed()

    # ---- running
    def external_files(self):
        """Yield (section, line number, column, name, is_output)."""
        for section, i, row in self.rows("RAINGAGES"):
            if len(row) > 5 and row[4].upper().startswith("FILE"):
                yield section, i, 5, row[5], False
        for section, i, row in self.rows("TIMESERIES"):
            if len(row) > 2 and row[1].upper().startswith("FILE"):
                yield section, i, 2, row[2], False
        for section, i, row in self.rows("TEMPERATURE"):
            if len(row) > 1 and row[0].upper().startswith("FILE"):
                yield section, i, 1, row[1], False
        for section, i, row in self.rows("FILES"):
            if len(row) > 2 and row[0].upper() in ("USE", "SAVE"):
                yield section, i, 2, row[2], row[0].upper() == "SAVE"

    def run_data(self):
        """The input for a run from another folder: external files get full names and
        all objects are saved to the binary results. The document is not changed."""
        copy = Document(self.data())
        if self.path:
            for section, i, column, name, is_output in list(copy.external_files()):
                if not is_relative(name):
                    continue
                full = self.path.parent / name
                if not is_output and not full.is_file() and "\\" in name:
                    other = self.path.parent / name.replace("\\", "/")
                    full = other if other.is_file() else full
                line = section.lines[i]
                start, end, _ = tokens(line)[column]
                section.lines[i] = f'{line[:start]}"{full}"{line[end:]}'
        text = copy.text()
        if not text.endswith("\n"):
            text += self.eol
        text += "[REPORT]\nSUBCATCHMENTS ALL\nNODES ALL\nLINKS ALL\n".replace("\n", self.eol)
        try:
            return text.encode(self.encoding)
        except UnicodeEncodeError:
            return text.encode("utf-8")
