"""Time series, curves, patterns and transects as Python data."""
import re

from .objects import _target, format_row, is_si, put_object, put_rows, rows_of, transect_block

CURVE_TYPES = {  # type: (title of X, title of Y)
    "STORAGE": ("Depth", "Surface area"), "SHAPE": ("Depth / full depth", "Width / full depth"),
    "DIVERSION": ("Total inflow", "Diverted flow"), "TIDAL": ("Hour of day", "Stage"),
    "PUMP1": ("Volume", "Flow"), "PUMP2": ("Depth", "Flow"), "PUMP3": ("Head", "Flow"),
    "PUMP4": ("Depth", "Flow"), "PUMP5": ("Head", "Flow"), "RATING": ("Head", "Outflow"),
    "CONTROL": ("Controller value", "Setting"), "WEIR": ("Head", "Discharge coefficient")}
PATTERN_TYPES = {
    "MONTHLY": "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split(),
    "DAILY": "Sun Mon Tue Wed Thu Fri Sat".split(),
    "HOURLY": [f"{h}:00" for h in range(24)], "WEEKEND": [f"{h}:00" for h in range(24)]}
_DATE = re.compile(r"\d{1,4}[/-]\w{1,3}[/-]\d{1,4}$")


def number(text, what="value"):
    try:
        value = float(text)
    except ValueError:
        raise ValueError(f"{what}: '{text}' is not a number") from None
    if value != value or value in (float("inf"), float("-inf")):
        raise ValueError(f"{what}: '{text}' is not a number")
    return value


def hours(text):
    """Hours of a time given as decimal hours or H:MM(:SS)."""
    parts = text.split(":")
    if len(parts) == 1:
        return number(text, "time")
    return sum(number(p, "time") / d for p, d in zip(parts, (1, 60, 3600)))


def read_series(document, name):
    """(file name or None, [[date, time, value]]) as text; an empty date repeats the last."""
    rows = []
    for row in rows_of(document, "TIMESERIES", name):
        if len(row) > 2 and row[1].upper() == "FILE":
            return row[2], []
        i = 1
        while i < len(row):
            day = ""
            if _DATE.match(row[i]):
                day, i = row[i], i + 1
            if i + 1 >= len(row):
                break
            rows.append([day, row[i], row[i + 1]])
            i += 2
    return None, rows


def write_series(document, name, file, rows):
    if file:
        put_object(document, "TIMESERIES", name, [[name, "FILE", file]])
        return
    if not rows:
        raise ValueError("a time series needs at least one value")
    last, day = None, None
    for i, (when, time, value) in enumerate(rows, 1):
        number(value, f"row {i}")
        moment = hours(time)
        if when and not _DATE.match(when):
            raise ValueError(f"row {i}: a date is written as month/day/year")
        if when:
            day, last = when, None if when != day else last
        if last is not None and moment <= last:
            raise ValueError(f"row {i}: the times have to increase")
        last = moment
    if (None, [list(r) for r in rows]) != read_series(document, name):
        put_object(document, "TIMESERIES", name,
                   [[name, *([d] if d else []), t, v] for d, t, v in rows])


def read_curve(document, name):
    kind, numbers = "", []
    for i, row in enumerate(rows_of(document, "CURVES", name)):
        first = 1
        if i == 0 and len(row) > 1 and not re.match(r"[-+.\d]", row[1]):
            kind, first = row[1].upper(), 2
        numbers += row[first:]
    kind = next((k for k in CURVE_TYPES if kind.startswith(k)), kind)
    return kind, [list(p) for p in zip(numbers[::2], numbers[1::2])]


def write_curve(document, name, kind, points):
    if kind not in CURVE_TYPES:
        raise ValueError("choose the type of the curve")
    if not points:
        raise ValueError("a curve needs at least one point")
    last = None
    for i, (x, y) in enumerate(points, 1):
        x, _ = number(x, f"row {i}"), number(y, f"row {i}")
        if last is not None and (x < last if kind == "PUMP1" else x <= last):
            raise ValueError(f"row {i}: the values in the first column have to increase")
        last = x
    if (kind, [list(p) for p in points]) != read_curve(document, name):
        put_object(document, "CURVES", name,
                   [[name, *([kind] if i == 0 else []), *p] for i, p in enumerate(points)])


def read_pattern(document, name):
    kind, factors = "", []
    for i, row in enumerate(rows_of(document, "PATTERNS", name)):
        if i == 0 and len(row) > 1 and not re.match(r"[-+.\d]", row[1]):
            kind, row = row[1].upper(), row[1:]
        factors += row[1:]
    return next((k for k in PATTERN_TYPES if kind.startswith(k)), kind), factors


def write_pattern(document, name, kind, factors):
    if kind not in PATTERN_TYPES:
        raise ValueError("choose the type of the pattern")
    labels = PATTERN_TYPES[kind]
    if len(factors) != len(labels):
        raise ValueError(f"a {kind.lower()} pattern has {len(labels)} factors")
    for label, factor in zip(labels, factors):
        number(factor, label)
    if (kind, list(factors)) != read_pattern(document, name):
        rows = [[name, *([kind] if i == 0 else []), *factors[i:i + 6]]
                for i in range(0, len(factors), 6)]
        put_object(document, "PATTERNS", name, rows)


# ---- transects (HEC-2 format: NC, X1 and GR lines)

TRANSECT_FIELDS = ("n_left", "n_right", "n_channel", "left_bank", "right_bank", "meander",
                   "width_factor", "elevation_shift")


def _roughness(document, name):
    """The NC values in force at a transect; they hold until the next NC line."""
    state, seen = ["0", "0", "0"], False
    for *_, row in document.rows("TRANSECTS"):
        if row[0].upper() == "NC":
            state = (row[1:4] + ["0"] * 3)[:3]
        elif row[0].upper() == "X1" and row[1].upper() == name.upper():
            seen = True
            break
    return state if seen else ["0.03", "0.03", "0.03"]


def read_transect(document, name):
    """(fields, [[station, elevation]])"""
    fields = dict(zip(TRANSECT_FIELDS, _roughness(document, name) + ["0", "0", "0", "0", "0"]))
    points = []
    for section, i in transect_block(document, name):
        row = next(r for s, j, r in document.rows("TRANSECTS") if s is section and j == i)
        if row[0].upper() == "X1":
            row = (row + ["0"] * 10)[:10]
            fields.update(left_bank=row[3], right_bank=row[4], meander=row[7],
                          width_factor=row[8], elevation_shift=row[9])
        else:
            points += [[s, e] for e, s in zip(row[1::2], row[2::2])]
    return fields, points


def write_transect(document, name, fields, points):
    if (fields, points) == read_transect(document, name) and points:
        return
    for key in TRANSECT_FIELDS:
        number(fields[key], key.replace("_", " "))
    if number(fields["n_channel"]) <= 0:
        raise ValueError("the roughness of the channel has to be above zero")
    if len(points) < 3:
        raise ValueError("a transect needs at least three points")
    last = None
    for i, (station, elevation) in enumerate(points, 1):
        x, _ = number(station, f"row {i}"), number(elevation, f"row {i}")
        if last is not None and x < last:
            raise ValueError(f"row {i}: the stations have to increase")
        last = x
    f = fields
    block = transect_block(document, name)
    old = _roughness(document, name)
    rough = [f["n_left"], f["n_right"], f["n_channel"]]
    rows = [["X1", name, len(points), f["left_bank"], f["right_bank"], "0", "0", f["meander"],
             f["width_factor"], f["elevation_shift"]]]
    flat = [v for s, e in points for v in (e, s)]
    rows += [["GR", *flat[i:i + 10]] for i in range(0, len(flat), 10)]
    if not block:
        rows.insert(0, ["NC", *rough])
    elif rough != old:
        rows.insert(0, ["NC", *rough])
        after = [r for s, i, r in document.rows("TRANSECTS")
                 if (document.sections.index(s), i) >
                 (document.sections.index(block[-1][0]), block[-1][1])]
        if after and after[0][0].upper() != "NC":
            rows.append(["NC", *old])  # the following transects keep their roughness
    lines = [format_row(r, 4) + document.eol for r in rows]
    if block:
        section, place = block[0]
        for s, i in reversed(block):
            del s.lines[i]
    else:
        section, place = _target(document, "TRANSECTS")
    section.lines[place:place] = lines
    document.changed()


# ---- options

YES_NO = ("NO", "YES")
OPTIONS = {  # tab: [(key, label, choices or kind, value that the engine uses if absent)]
    "General": [
        ("FLOW_UNITS", "Flow units", ("CFS", "GPM", "MGD", "CMS", "LPS", "MLD"), "CFS"),
        ("INFILTRATION", "Infiltration method", ("HORTON", "MODIFIED_HORTON", "GREEN_AMPT",
                                                 "MODIFIED_GREEN_AMPT", "CURVE_NUMBER"), "HORTON"),
        ("FLOW_ROUTING", "Flow routing", ("STEADY", "KINWAVE", "DYNWAVE"), "KINWAVE"),
        ("LINK_OFFSETS", "Link offsets given as", ("DEPTH", "ELEVATION"), "DEPTH"),
        ("MIN_SLOPE", "Minimum conduit slope [%]", "number", "0"),
        ("ALLOW_PONDING", "Allow ponding", YES_NO, "NO"),
        ("SKIP_STEADY_STATE", "Skip steady periods", YES_NO, "NO"),
        ("IGNORE_RAINFALL", "Ignore rainfall and runoff", YES_NO, "NO"),
        ("IGNORE_SNOWMELT", "Ignore snow melt", YES_NO, "NO"),
        ("IGNORE_GROUNDWATER", "Ignore groundwater", YES_NO, "NO"),
        ("IGNORE_RDII", "Ignore RDII", YES_NO, "NO"),
        ("IGNORE_ROUTING", "Ignore flow routing", YES_NO, "NO"),
        ("IGNORE_QUALITY", "Ignore water quality", YES_NO, "NO")],
    "Dates": [
        ("START_DATE", "Start date (m/d/y)", "date", ""), ("START_TIME", "Start time", "time", ""),
        ("REPORT_START_DATE", "Report from date", "date", ""),
        ("REPORT_START_TIME", "Report from time", "time", ""),
        ("END_DATE", "End date", "date", ""), ("END_TIME", "End time", "time", ""),
        ("SWEEP_START", "Street sweeping from (m/d)", "text", ""),
        ("SWEEP_END", "Street sweeping to (m/d)", "text", ""),
        ("DRY_DAYS", "Dry days before the start", "number", "0")],
    "Time steps": [
        ("REPORT_STEP", "Reporting (h:m:s)", "time", ""), ("WET_STEP", "Runoff, wet", "time", ""),
        ("DRY_STEP", "Runoff, dry", "time", ""), ("RULE_STEP", "Control rules", "time", ""),
        ("ROUTING_STEP", "Routing [s]", "step", "")],
    "Dynamic wave": [
        ("INERTIAL_DAMPING", "Inertial terms", ("NONE", "PARTIAL", "FULL"), "PARTIAL"),
        ("NORMAL_FLOW_LIMITED", "Normal flow limited by", ("SLOPE", "FROUDE", "BOTH"), "BOTH"),
        ("FORCE_MAIN_EQUATION", "Force main equation", ("H-W", "D-W"), "H-W"),
        ("SURCHARGE_METHOD", "Surcharge method", ("EXTRAN", "SLOT"), "EXTRAN"),
        ("VARIABLE_STEP", "Variable step factor (0: off)", "number", "0"),
        ("MINIMUM_STEP", "Minimum variable step [s]", "number", "0.5"),
        ("LENGTHENING_STEP", "Conduit lengthening step [s]", "step", "0"),
        ("MIN_SURFAREA", "Minimum node surface area", "number", "0"),
        ("MAX_TRIALS", "Maximum trials per step", "number", "0"),
        ("HEAD_TOLERANCE", "Head tolerance", "number", "0"),
        ("SYS_FLOW_TOL", "System flow tolerance [%]", "number", "5"),
        ("LAT_FLOW_TOL", "Lateral flow tolerance [%]", "number", "5"),
        ("THREADS", "Threads", "number", "1")]}


def write_options(document, new):
    """new: {key: value}; only what differs from the file is written."""
    for tab in OPTIONS.values():
        for key, label, kind, default in tab:
            value = new.get(key, "").strip()
            row = document.row("OPTIONS", key)
            if value == (row[1] if row and len(row) > 1 else default):
                continue
            if isinstance(kind, tuple) and value.upper() not in kind:
                raise ValueError(f"{label}: choose one of {', '.join(kind)}")
            if kind == "date" and not _DATE.match(value):
                raise ValueError(f"{label}: write it as month/day/year")
            if kind == "number":
                number(value, label)
            if kind in ("time", "step") and hours(value) < 0:
                raise ValueError(f"{label} cannot be negative")
            if row:
                document.set_value("OPTIONS", key, 1, value)
                document.changed()
            else:
                put_rows(document, "OPTIONS", lambda r: False, [[key.ljust(20), value]])


# ---- LID controls

LID_TYPES = {
    "BC": ("Bio-retention cell", ("SURFACE", "SOIL", "STORAGE", "DRAIN")),
    "RG": ("Rain garden", ("SURFACE", "SOIL", "STORAGE")),
    "GR": ("Green roof", ("SURFACE", "SOIL", "DRAINMAT")),
    "IT": ("Infiltration trench", ("SURFACE", "STORAGE", "DRAIN")),
    "PP": ("Permeable pavement", ("SURFACE", "PAVEMENT", "SOIL", "STORAGE", "DRAIN")),
    "RB": ("Rain barrel", ("STORAGE", "DRAIN")),
    "RD": ("Rooftop disconnection", ("SURFACE", "DRAIN")),
    "VS": ("Vegetative swale", ("SURFACE",))}


def lid_layers(document):
    """{layer: [(label, value for a new control)]}"""
    si = is_si(document)
    d, k = ("mm", "mm/h") if si else ("in", "in/h")

    def u(us, metric):
        return str(metric if si else us)

    return {
        "SURFACE": [(f"Berm height / storage depth [{d}]", u(6, 150)),
                    ("Vegetation volume fraction", "0.0"), ("Surface roughness (Manning n)", "0.1"),
                    ("Surface slope [%]", "1.0"), ("Swale side slope (run/rise)", "5")],
        "PAVEMENT": [(f"Thickness [{d}]", u(4, 100)), ("Void ratio", "0.15"),
                     ("Impervious surface fraction", "0"), (f"Permeability [{k}]", u(100, 2500)),
                     ("Clogging factor", "0"), ("Regeneration interval [days]", "0"),
                     ("Regeneration fraction", "0")],
        "SOIL": [(f"Thickness [{d}]", u(12, 300)), ("Porosity", "0.5"), ("Field capacity", "0.2"),
                 ("Wilting point", "0.1"), (f"Conductivity [{k}]", u(0.5, 12.5)),
                 ("Conductivity slope", "10.0"), (f"Suction head [{d}]", u(3.5, 90))],
        "STORAGE": [(f"Thickness / barrel height [{d}]", u(12, 300)), ("Void ratio", "0.75"),
                    (f"Seepage rate [{k}]", u(0.5, 12.5)), ("Clogging factor", "0"),
                    ("Covered (rain barrel)", "NO")],
        "DRAIN": [("Flow coefficient", "0"), ("Flow exponent", "0.5"), (f"Offset [{d}]", u(6, 150)),
                  ("Delay (rain barrel) [h]", "6"), (f"Open level [{d}]", "0"),
                  (f"Closed level [{d}]", "0"), ("Control curve", "")],
        "DRAINMAT": [(f"Thickness [{d}]", u(3, 75)), ("Void fraction", "0.5"),
                     ("Roughness (Manning n)", "0.1")]}


def read_lid(document, name):
    """(type, {layer: values}, {pollutant: removal})"""
    kind, layers, removals = "", {}, {}
    for row in rows_of(document, "LID_CONTROLS", name):
        word = row[1].upper() if len(row) > 1 else ""
        if word in LID_TYPES:
            kind = word
        elif word == "REMOVALS":
            removals.update(zip((p.upper() for p in row[2::2]), row[3::2]))
        else:
            layers[word] = row[2:]
    return kind, layers, removals


def write_lid(document, name, kind, layers, removals):
    if kind not in LID_TYPES:
        raise ValueError("choose the type of the control")
    known = lid_layers(document)
    _, before, _ = read_lid(document, name)
    rows = [[name, kind]]
    for layer in LID_TYPES[kind][1]:
        row = [str(v).strip() for v in layers[layer]]
        for (label, _), value in zip(known[layer], row):
            if label.startswith("Control curve"):
                if value and value.upper() not in document.index("CURVES"):
                    raise ValueError(f"there is no curve named {value}")
            elif label.startswith("Covered"):
                if value.upper() not in ("", "YES", "NO"):
                    raise ValueError("Covered has to be YES or NO")
            elif number(value or "0", f"{layer.capitalize()}, {label}") < 0:
                raise ValueError(f"{layer.capitalize()}, {label} cannot be negative")
        if layer not in before and not float(row[0] or 0) and \
                ((layer == "DRAIN" and kind != "RB") or (kind, layer) == ("PP", "SOIL")):
            # A control may do without these layers. Only a rain barrel always gets its
            # drain line: without it EPA's engine looks up a curve that does not exist
            # and can crash (fixed in src/solver/lid.c of this fork).
            continue
        old = before.get(layer, [])
        optional = {"PAVEMENT": 5, "STORAGE": 4, "DRAIN": 4}.get(layer, len(row))
        while len(row) > max(optional, len(old)) and row[-1] in ("", "0", "NO"):
            row.pop()
        while row and row[-1] == "":
            row.pop()
        rows.append([name, layer, *[v or "0" for v in row]])
    if "DRAIN" in LID_TYPES[kind][1]:
        found = []
        for pollutant, value in removals.items():
            if value and number(value, f"removal of {pollutant}"):
                if not 0 <= float(value) <= 100:
                    raise ValueError(f"removal of {pollutant} has to be between 0 and 100 %")
                found += [next(n for n in document.names("POLLUTANTS")
                               if n.upper() == pollutant.upper()), value]
        if found:
            rows.append([name, "REMOVALS", *found])
    # lines that are the same up to their order stay as they are
    now = rows_of(document, "LID_CONTROLS", name)
    if sorted(map(tuple, now)) != sorted(map(tuple, rows)):
        order = [tuple(r[:2]) for r in now]
        rows.sort(key=lambda r: order.index(tuple(r[:2])) if tuple(r[:2]) in order else 99)
        put_object(document, "LID_CONTROLS", name, rows)
