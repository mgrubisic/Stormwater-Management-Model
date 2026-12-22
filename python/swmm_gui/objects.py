"""Objects of a model and every place where they are named.

``references`` describes the whole input format from this point of view, after the
reading functions of the engine (src/solver). Renaming and deleting rely on it.
"""
import math
import re
from collections import namedtuple
from datetime import date

from .document import Document, Section, tokens, values

# What happens to a line when an object that it names is deleted:
#   own   the line describes the object: it is deleted
#   end   the line describes a link that ends at this node: the link is deleted
#   item  one name in a list: it is taken out
#   pair  a name followed by its value: both are taken out
#   blank an optional name: it is emptied
#   use   the line needs the object: it stays, and the user is asked first
Reference = namedtuple("Reference", "column category role")

NODE_SECTIONS = ("JUNCTIONS", "OUTFALLS", "STORAGE", "DIVIDERS")
LINK_SECTIONS = ("CONDUITS", "PUMPS", "ORIFICES", "WEIRS", "OUTLETS")
CATEGORY = {"RAINGAGES": "gage", "SUBCATCHMENTS": "subcatchment",
            **dict.fromkeys(NODE_SECTIONS, "node"), **dict.fromkeys(LINK_SECTIONS, "link"),
            "CURVES": "curve", "TIMESERIES": "time series", "PATTERNS": "pattern",
            "POLLUTANTS": "pollutant", "LANDUSES": "land use", "TRANSECTS": "transect",
            "AQUIFERS": "aquifer", "SNOWPACKS": "snow pack", "HYDROGRAPHS": "hydrograph",
            "LID_CONTROLS": "LID control", "STREETS": "street", "INLETS": "inlet"}
SECTIONS_OF = {}
for _section, _category in CATEGORY.items():
    SECTIONS_OF.setdefault(_category, []).append(_section)

_KEY = {  # sections with lines that belong to the object in the first column
    **dict.fromkeys(("SUBAREAS", "INFILTRATION", "COVERAGES", "LOADINGS", "GROUNDWATER", "GWF",
                     "GW_FLOW", "LID_USAGE"), "subcatchment"),
    **dict.fromkeys(("COORDINATES", "INFLOWS", "DWF", "RDII", "TREATMENT"), "node"),
    **dict.fromkeys(("XSECTIONS", "LOSSES", "VERTICES", "INLET_USAGE"), "link"),
    "SYMBOLS": "gage", "BUILDUP": "land use", "WASHOFF": "land use"}
_FIXED = {  # further names in fixed columns
    "SUBCATCHMENTS": ((1, "gage", "use"), (2, "node or subcatchment", "use"),
                      (8, "snow pack", "blank")),
    "GROUNDWATER": ((1, "aquifer", "own"), (2, "node", "use")),
    "AQUIFERS": ((13, "pattern", "blank"),), "DIVIDERS": ((2, "link", "blank"),),
    "WEIRS": ((12, "curve", "blank"),), "PUMPS": ((3, "curve", "use"),),
    "INLET_USAGE": ((1, "inlet", "own"), (2, "node", "own")),
    "INFLOWS": ((1, "pollutant", "own"), (2, "time series", "blank"), (7, "pattern", "blank")),
    "DWF": ((1, "pollutant", "own"), *((i, "pattern", "blank") for i in range(3, 7))),
    "RDII": ((1, "hydrograph", "own"),), "TREATMENT": ((1, "pollutant", "own"),),
    "POLLUTANTS": ((7, "pollutant", "blank"),), "BUILDUP": ((1, "pollutant", "own"),),
    "WASHOFF": ((1, "pollutant", "own"),), "LABELS": ((3, "node", "blank"),),
    "LID_USAGE": ((1, "LID control", "own"), (9, "node or subcatchment", "blank"))}
_RULE_OBJECTS = {"GAGE": "gage", "NODE": "node", **dict.fromkeys(
    ("LINK", "CONDUIT", "PUMP", "ORIFICE", "WEIR", "OUTLET"), "link")}
_TAG = {"NODE": "node", "LINK": "link", "SUBCATCH": "subcatchment", "GAGE": "gage"}
_WORD = re.compile(r"[^\s()+\-*/^=<>,]+")


def references(section, row):
    """[Reference] for every object name in a line, given as its list of values."""
    found = []

    def at(i):
        return row[i].upper() if len(row) > i else ""

    def add(column, category, role):
        if len(row) > column and row[column] not in ("", "*"):
            found.append(Reference(column, category, role))

    if section == "TRANSECTS":
        if at(0) == "X1":
            add(1, "transect", "own")
        return found
    if section in CATEGORY:
        add(0, CATEGORY[section], "own")
    if section in LINK_SECTIONS:
        add(1, "node", "end")
        add(2, "node", "end")
    if section in _KEY:
        add(0, _KEY[section], "own")
    for column, category, role in _FIXED.get(section, ()):
        if not (section in ("INFLOWS", "DWF") and column == 1 and at(1) == "FLOW"):
            add(column, category, role)

    if section == "RAINGAGES" and at(4).startswith("TIMESERIES"):
        add(5, "time series", "use")
    elif section == "SNOWPACKS" and at(1).startswith("REMOVAL"):
        add(8, "subcatchment", "blank")
    elif section == "OUTFALLS":
        shift = at(2) in ("FIXED", "TIDAL", "TIMESERIES")
        if shift and at(2) != "FIXED":
            add(3, "curve" if at(2) == "TIDAL" else "time series", "use")
        add(5 if shift else 4, "subcatchment", "blank")
    elif section == "STORAGE" and at(4) == "TABULAR":
        add(5, "curve", "use")
    elif section == "DIVIDERS" and at(3) == "TABULAR":
        add(4, "curve", "use")
    elif section == "OUTLETS" and at(4).startswith("TABULAR"):
        add(5, "curve", "use")
    elif section == "XSECTIONS":
        kind = {"IRREGULAR": (2, "transect"), "STREET": (2, "street"), "CUSTOM": (3, "curve")}
        if at(1) in kind:
            add(*kind[at(1)], "use")
    elif section == "INLETS" and at(1) == "CUSTOM":
        add(2, "curve", "use")
    elif section == "HYDROGRAPHS" and len(row) == 2:
        add(1, "gage", "use")
    elif section == "BUILDUP" and at(2).startswith("EXT"):
        add(5, "time series", "use")
    elif section == "COVERAGES":
        for i in range(1, len(row), 2):
            add(i, "land use", "pair")
    elif section == "LOADINGS":
        for i in range(1, len(row), 2):
            add(i, "pollutant", "pair")
    elif section == "LID_CONTROLS":
        if at(1) == "DRAIN":
            add(8, "curve", "blank")
        elif at(1).startswith("REMOVAL"):
            for i in range(2, len(row), 2):
                add(i, "pollutant", "pair")
    elif section == "POLYGONS":
        add(0, "subcatchment or node", "own")
    elif section == "TAGS":
        kind = next((c for k, c in _TAG.items() if at(0).startswith(k)), None)
        if kind:
            add(1, kind, "own")
    elif section == "PROFILES":
        for i in range(1, len(row)):
            add(i, "link", "item")
    elif section == "REPORT":
        kind = next((c for k, c in _TAG.items() if at(0).startswith(k)), None)
        if kind and at(1) not in ("ALL", "NONE"):
            for i in range(1, len(row)):
                add(i, kind, "item")
    elif section == "EVAPORATION":
        if at(0).startswith(("TIMESERIES", "RECOVERY")):
            add(1, "time series" if at(0)[0] == "T" else "pattern", "use")
    elif section == "TEMPERATURE" and at(0).startswith("TIMESERIES"):
        add(1, "time series", "use")
    elif section == "ADJUSTMENTS" and at(0).startswith(("N-PERV", "DSTORE", "INFIL")):
        add(1, "subcatchment", "own")
        add(2, "pattern", "own")
    elif section == "CONTROLS" and not at(0).startswith("RULE"):
        for i in range(len(row) - 1):
            if at(i) in _RULE_OBJECTS and (i == 0 or at(i - 1) not in _RULE_OBJECTS):
                add(i + 1, _RULE_OBJECTS[at(i)], "use")
            elif at(i) in ("CURVE", "TIMESERIES") and i and at(i - 1) == "=":
                add(i + 1, "curve" if at(i) == "CURVE" else "time series", "use")
    return found


def exists(document, category, name):
    return any(name.upper() in document.index(s) for s in SECTIONS_OF[category])


def names(document, category):
    return [n for s in SECTIONS_OF[category] for n in document.names(s)]


def section_of(document, category, name):
    return next((s for s in SECTIONS_OF[category] if name.upper() in document.index(s)), None)


def _resolve(document, reference, name):
    """Category of a name that may be of two kinds; the engine takes the first."""
    kinds = reference.category.split(" or ")
    return next((k for k in kinds if exists(document, k, name)), kinds[0])


def _pollutants_in(row, upper):
    """Does a treatment expression use this pollutant, as itself or its removal R_name?"""
    words = {w.upper() for v in row[2:] for w in _WORD.findall(v)}
    return upper in words or "R_" + upper in words


def usages(document, category, name):
    """Yield (section object, line number, row, [references]) for lines naming the object."""
    upper = name.upper()
    for section in document.sections:
        for i, line in enumerate(section.lines):
            if upper not in line.upper():
                continue
            row = values(line)
            hits = [r for r in references(section.name, row) if row[r.column].upper() == upper
                    and _resolve(document, r, name) == category]
            if section.name == "TREATMENT" and category == "pollutant" and not hits \
                    and _pollutants_in(row, upper):
                hits = [Reference(2, "pollutant", "use")]
            if hits:
                yield section, i, row, hits


def check_name(document, category, name, old=None):
    if not name or re.search(r'[\s;"\[\]]', name) or name == "*":
        raise ValueError("a name cannot be empty or contain blanks, quotes, brackets or ;")
    if (old is None or name.upper() != old.upper()) and exists(document, category, name):
        raise ValueError(f"there already is a {category} named {name}")


def replace_token(line, column, new):
    """Replace one value, keeping the columns behind it aligned where possible."""
    start, end, _ = tokens(line)[column]
    tail = line[end:]
    body = tail.lstrip(" ")
    if body.strip():
        tail = " " * max(1, len(tail) - len(body) + (end - start) - len(new)) + body
    return line[:start] + new + tail


def rename(document, category, old, new):
    """Rename an object and every reference to it."""
    check_name(document, category, new, old)
    for section, i, _, hits in list(usages(document, category, old)):
        line = section.lines[i]
        if section.name == "TREATMENT" and category == "pollutant":
            found = tokens(line)
            if found[1][2].upper() == old.upper():
                line = replace_token(line, 1, new)
                found = tokens(line)
            start = found[2][0]
            end = line.find(";") if ";" in line else len(line)
            text = re.sub(r"(?<![^\s()+\-*/^=<>,])(R_)?" + re.escape(old) + r"(?![^\s()+\-*/^=<>,])",
                          lambda m: (m[1] or "") + new, line[start:end], flags=re.I)
            line = line[:start] + text + line[end:]
        else:
            for hit in sorted(hits, reverse=True):
                line = replace_token(line, hit.column, new)
        section.lines[i] = line
    document.changed()


def deletion(document, category, name):
    """(links that go with a node, [text of every line that still needs the objects])."""
    links = []
    if category == "node":
        for section in LINK_SECTIONS:
            for _, _, row in document.rows(section):
                if name.upper() in (v.upper() for v in row[1:3]):
                    links.append(row[0])
    gone = {(category, name.upper())} | {("link", x.upper()) for x in links}
    needed = []
    for kind, item in [(category, name)] + [("link", x) for x in links]:
        for section, _, row, hits in usages(document, kind, item):
            if any(h.role == "use" for h in hits) and not _owned(document, section.name, row, gone):
                needed.append(f"[{section.name}] {' '.join(row)}")
    return links, list(dict.fromkeys(needed))


def _owned(document, section, row, gone):
    """Will the line be deleted because it belongs to one of the deleted objects?"""
    return any(r.role in ("own", "end") and
               (_resolve(document, r, row[r.column]), row[r.column].upper()) in gone
               for r in references(section, row))


def delete(document, category, name):
    """Delete an object, the lines that describe it, and for a node its links."""
    links, _ = deletion(document, category, name)
    if category == "transect":
        block = transect_block(document, name)
        for section, i in reversed(block):
            del section.lines[i]
        document.changed()
        return
    drop, targets = {}, [("link", x) for x in links] + [(category, name)]
    for kind, item in targets:
        for section, i, _, hits in list(usages(document, kind, item)):
            roles = {h.role for h in hits}
            line = section.lines[i]
            if roles & {"own", "end"}:
                drop.setdefault(id(section), (section, set()))[1].add(i)
                if section.name in CATEGORY and i and _is_description(section.lines[i - 1]):
                    drop[id(section)][1].add(i - 1)
                continue
            for hit in sorted((h for h in hits if h.role != "use"), reverse=True):
                found = tokens(line)
                if hit.role == "blank":
                    if hit.column == len(found) - 1:
                        line = line[:found[hit.column][0]].rstrip() + line[found[hit.column][1]:]
                    else:
                        empty = '""' if section.name in ("INFLOWS", "DWF", "LABELS") else "*"
                        line = replace_token(line, hit.column, empty)
                else:
                    last = min(hit.column + (hit.role == "pair"), len(found) - 1)
                    line = line[:found[hit.column][0]] + line[found[last][1]:].lstrip(" ")
                    least = 2 if section.name == "LID_CONTROLS" else 1
                    if len(values(line)) <= least:
                        drop.setdefault(id(section), (section, set()))[1].add(i)
            if not line.endswith("\n") and section.lines[i].endswith("\n"):
                line += document.eol
            section.lines[i] = line
    for section, lines in drop.values():
        section.lines = [x for i, x in enumerate(section.lines) if i not in lines]
    document.changed()


def _is_description(line):
    """A comment above an object belongs to it; ;; lines are table headings."""
    text = line.strip()
    return text.startswith(";") and not text.startswith(";;")


def transect_block(document, name):
    """[(section, line number)] of the X1 and GR lines of a transect."""
    block, inside = [], False
    for section, i, row in document.rows("TRANSECTS"):
        if row[0].upper() == "X1":
            inside = row[1].upper() == name.upper()
        elif row[0].upper() == "NC":
            inside = False
        if inside:
            block.append((section, i))
    return block


# ---- lines

def format_row(row, first=16, other=10):
    """A line of values in aligned columns."""
    cells = [('""' if v == "" else f'"{v}"' if re.search(r"\s", v) else v) for v in map(str, row)]
    return " ".join(f"{c:<{first if i == 0 else other}}" for i, c in enumerate(cells)).rstrip()


HEADINGS = {
    "JUNCTIONS": "Name Elevation MaxDepth InitDepth SurDepth Aponded",
    "OUTFALLS": "Name Elevation Type StageData Gated RouteTo",
    "STORAGE": "Name Elev MaxDepth InitDepth Shape Curve/Params SurDepth Fevap",
    "CONDUITS": "Name FromNode ToNode Length Roughness InOffset OutOffset InitFlow MaxFlow",
    "SUBCATCHMENTS": "Name RainGage Outlet Area %Imperv Width %Slope CurbLen SnowPack",
    "SUBAREAS": "Subcatch N-Imperv N-Perv S-Imperv S-Perv PctZero RouteTo PctRouted",
    "XSECTIONS": "Link Shape Geom1 Geom2 Geom3 Geom4 Barrels Culvert",
    "RAINGAGES": "Name Format Interval SCF Source",
    "POLLUTANTS": "Name Units Crain Cgw Crdii Kdecay SnowOnly CoPollut CoFrac Cdwf Cinit",
    "LANDUSES": "Name SweepInterval Availability LastSwept",
    "BUILDUP": "LandUse Pollutant Function Coeff1 Coeff2 Coeff3 PerUnit",
    "WASHOFF": "LandUse Pollutant Function Coeff1 Coeff2 SweepRmvl BmpRmvl",
    "COVERAGES": "Subcatch LandUse Percent", "LOADINGS": "Subcatch Pollutant Buildup",
    "INFLOWS": "Node Constituent TimeSeries Type Mfactor Sfactor Baseline Pattern",
    "DWF": "Node Constituent Baseline Patterns", "TREATMENT": "Node Pollutant Function",
    "LID_CONTROLS": "Name Type/Layer Parameters",
    "LID_USAGE": "Subcatch LID Number Area Width InitSat FromImp ToPerv RptFile DrainTo FromPerv",
}


def _target(document, section):
    """(section object, place) for new lines: after the last line with data."""
    same = [s for s in document.sections if s.name == section]
    if not same:
        last = document.sections[-1]
        if last.lines and not last.lines[-1].endswith("\n"):
            last.lines[-1] += document.eol
        elif not last.lines and last.header and not last.header.endswith("\n"):
            last.header += document.eol
        if document.sections[-1].name and (not last.lines or last.lines[-1].strip()):
            last.lines.append(document.eol)
        lines = []
        if section in HEADINGS:
            lines = [";;" + format_row(HEADINGS[section].split(), 14) + document.eol]
        same = [Section(section, f"[{section}]{document.eol}", lines)]
        document.sections.append(same[0])
    target = same[-1]
    if not target.header.endswith("\n"):
        target.header += document.eol
    place = len(target.lines)
    while place and not target.lines[place - 1].strip():
        place -= 1
    if place and not target.lines[place - 1].endswith("\n"):
        target.lines[place - 1] += document.eol
    return target, place


def put_rows(document, section, belongs, rows):
    """Replace the lines for which belongs(row) holds; lines that stay equal are kept."""
    rows = [[str(v).strip() for v in r] for r in rows]
    for row in rows:
        if any('"' in v or ";" in v or "\n" in v for v in row):
            raise ValueError('a value cannot contain ", ; or a line break')
    old = [(s, i, row) for s, i, row in document.rows(section) if belongs(row)]
    if [r for *_, r in old] == rows:
        return False
    if old:
        target, place = old[0][0], old[0][1]
    elif rows:
        target, place = _target(document, section)
    else:
        return False
    kept = {}
    for s, i, row in old:
        kept.setdefault(tuple(row), s.lines[i])
    new = []
    for row in rows:
        line = kept.pop(tuple(row), None) or format_row(row) + document.eol
        new.append(line if line.endswith("\n") else line + document.eol)
    for s, i, _ in reversed(old):
        del s.lines[i]
        if s is target and i < place:
            place -= 1
    if place and not target.lines[place - 1].endswith("\n"):
        target.lines[place - 1] += document.eol
    target.lines[place:place] = new
    document.changed()
    return True


def rows_of(document, section, key, column=0):
    return [r for *_, r in document.rows(section)
            if len(r) > column and r[column].upper() == key.upper()]


def put_object(document, section, name, rows):
    """All lines that start with the name."""
    return put_rows(document, section, lambda r: r[0].upper() == name.upper(), rows)


def set_points(document, section, name, points):
    text = [[name, f"{x:.3f}", f"{y:.3f}"] for x, y in points]
    return put_object(document, section, name, text)


# ---- new objects and models

def is_si(document):
    return document.option("FLOW_UNITS", "CFS").upper() in ("CMS", "LPS", "MLD")


def free_name(document, category, prefix):
    used = {n.upper() for n in names(document, category)}
    number = 1
    while f"{prefix}{number}".upper() in used:
        number += 1
    return f"{prefix}{number}"


PREFIX = {"JUNCTIONS": "J", "OUTFALLS": "O", "STORAGE": "SU", "DIVIDERS": "D", "CONDUITS": "C",
          "PUMPS": "P", "ORIFICES": "OR", "WEIRS": "W", "OUTLETS": "OL", "SUBCATCHMENTS": "S",
          "RAINGAGES": "RG", "CURVES": "Curve", "TIMESERIES": "Series", "PATTERNS": "Pattern",
          "POLLUTANTS": "Pollutant", "LANDUSES": "LandUse", "TRANSECTS": "Transect",
          "LID_CONTROLS": "LID"}


def _polygon(points):
    area = 0.5 * abs(sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2)
                         in zip(points, points[1:] + points[:1])))
    return area, (sum(p[0] for p in points) / len(points), sum(p[1] for p in points) / len(points))


def map_units(document):
    """Length of a map unit in m (SI models) or ft (US models), or None if unknown."""
    row = document.row("MAP", "UNITS")
    meters = {"METERS": 1.0, "FEET": 0.3048}.get(row[1].upper() if row and len(row) > 1 else "")
    return None if meters is None else meters if is_si(document) else meters / 0.3048


def add(document, section, points, ends=(), name=None):
    """Add a node, link, subcatchment or rain gage drawn on the map. Return its name."""
    category, si = CATEGORY[section], is_si(document)
    name = name or free_name(document, category, PREFIX[section])
    check_name(document, category, name)
    unit = map_units(document)

    def new(part, *row):
        put_rows(document, part, lambda r: False, [[name, *row]])

    if category == "node":
        new(section, *{"JUNCTIONS": (0, 0, 0, 0, 0), "OUTFALLS": (0, "FREE", "NO"),
                       "STORAGE": (0, 0, 0, "FUNCTIONAL", 1000, 0, 0, 0, 0),
                       "DIVIDERS": (0, "*", "OVERFLOW", 0, 0, 0, 0)}[section])
        set_points(document, "COORDINATES", name, points[:1])
    elif category == "gage":
        series = document.names("TIMESERIES")
        new(section, "INTENSITY", "1:00", "1.0", "TIMESERIES", series[0] if series else "*")
        set_points(document, "SYMBOLS", name, points[:1])
    elif category == "link":
        if ends[0].upper() == ends[1].upper():
            raise ValueError("a link has to end at another node")
        if section == "CONDUITS":
            length = 100.0 if si else 400.0
            if unit:
                length = unit * sum(math.dist(a, b) for a, b in zip(points, points[1:])) or length
            new(section, *ends, f"{length:.2f}", "0.013", 0, 0, 0, 0)
            new("XSECTIONS", "CIRCULAR", 0.5 if si else 1, 0, 0, 0, 1)
        elif section == "PUMPS":
            new(section, *ends, "*", "ON", 0, 0)
        elif section == "ORIFICES":
            new(section, *ends, "SIDE", 0, 0.65, "NO", 0)
            new("XSECTIONS", "CIRCULAR", 0.3 if si else 1, 0, 0, 0)
        elif section == "WEIRS":
            new(section, *ends, "TRANSVERSE", 0, 1.84 if si else 3.33, "NO", 0, 0, "YES")
            new("XSECTIONS", "RECT_OPEN", 0.5 if si else 1, 1, 0, 0)
        else:
            new(section, *ends, 0, "FUNCTIONAL/DEPTH", 10, 0.5, "NO")
        if points[1:-1]:
            set_points(document, "VERTICES", name, points[1:-1])
    else:
        size, middle = _polygon(points)
        area = 5.0
        if unit:
            area = size * unit ** 2 / (10000.0 if si else 43560.0)
        width = math.sqrt(area * (10000.0 if si else 43560.0))
        gages = document.names("RAINGAGES")
        places = {n: p[-1] for n, p in document.points("COORDINATES").items()}
        nodes = [n for n in names(document, "node") if n.upper() in places]
        nearest = min(nodes, key=lambda n: math.dist(places[n.upper()], middle), default=name)
        new(section, gages[0] if gages else "*", nearest, f"{area:.4g}", 25, f"{width:.4g}", 0.5, 0)
        new("SUBAREAS", 0.01, 0.1, *((1.5, 5) if si else (0.05, 0.05)), 25, "OUTLET")
        method = document.option("INFILTRATION", "HORTON").upper()
        if "GREEN" in method:
            new("INFILTRATION", *((90, 12, 0.25) if si else (3.5, 0.5, 0.25)))
        elif "CURVE" in method:
            new("INFILTRATION", 80, 0.5, 7)
        else:
            new("INFILTRATION", *((75, 12, 4, 7, 0) if si else (3.0, 0.5, 4, 7, 0)))
        set_points(document, "POLYGONS", name, points)
    return name


def new_model(flow_units="LPS", infiltration="HORTON", routing="DYNWAVE", map_unit="Meters",
              title="", size=1000.0):
    today = date.today().strftime("%m/%d/%Y")
    size = f"{size:g}"
    return Document(f"""[TITLE]
{title}

[OPTIONS]
;;Option             Value
FLOW_UNITS           {flow_units}
INFILTRATION         {infiltration}
FLOW_ROUTING         {routing}
LINK_OFFSETS         DEPTH
MIN_SLOPE            0
ALLOW_PONDING        NO
SKIP_STEADY_STATE    NO

START_DATE           {today}
START_TIME           00:00:00
REPORT_START_DATE    {today}
REPORT_START_TIME    00:00:00
END_DATE             {today}
END_TIME             06:00:00
SWEEP_START          1/1
SWEEP_END            12/31
DRY_DAYS             0
REPORT_STEP          00:05:00
WET_STEP             00:01:00
DRY_STEP             01:00:00
ROUTING_STEP         5
RULE_STEP            00:00:00

INERTIAL_DAMPING     PARTIAL
NORMAL_FLOW_LIMITED  BOTH
FORCE_MAIN_EQUATION  H-W
VARIABLE_STEP        0.75
LENGTHENING_STEP     0
MIN_SURFAREA         0
MAX_TRIALS           0
HEAD_TOLERANCE       0
SYS_FLOW_TOL         5
LAT_FLOW_TOL         5
MINIMUM_STEP         0.5
THREADS              1

[EVAPORATION]
CONSTANT             0.0
DRY_ONLY             NO

[REPORT]
INPUT                NO
CONTROLS             NO
SUBCATCHMENTS        ALL
NODES                ALL
LINKS                ALL

[MAP]
DIMENSIONS           0 0 {size} {size}
UNITS                {map_unit}
""".encode())
