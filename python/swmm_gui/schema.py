"""What the property table shows: columns of the sections and their meaning.

Sections and forms of a line that are not described here can still be edited as
text in the section editor.
"""
from dataclasses import dataclass, field

SUBCATCHMENTS = ("SUBCATCHMENTS",)
NODES = ("JUNCTIONS", "OUTFALLS", "STORAGE", "DIVIDERS")
LINKS = ("CONDUITS", "PUMPS", "ORIFICES", "WEIRS", "OUTLETS")
GAGES = ("RAINGAGES",)
OBJECTS = GAGES + SUBCATCHMENTS + NODES + LINKS
YES_NO = ("YES", "NO")


@dataclass
class Column:
    label: str
    kind: str = "number"          # number, text, choice, fixed
    choices: tuple = ()
    names_from: tuple = field(default=())  # sections that list the allowed names


def fixed(label):
    return Column(label, "fixed")


def choice(label, *choices):
    return Column(label, "choice", choices)


def ref(label, *sections):
    return Column(label, "text", (), sections)


def numbers(*labels):
    return [Column(x) for x in labels]


def columns(section, row, document):
    """Columns after the name, for the given line (list of values)."""
    def at(i):
        return row[i].upper() if len(row) > i else ""

    if section == "SUBCATCHMENTS":
        return [ref("Rain gage", *GAGES), ref("Outlet", *NODES, *SUBCATCHMENTS),
                *numbers("Area", "Imperviousness [%]", "Width", "Slope [%]", "Curb length"),
                ref("Snow pack", "SNOWPACKS")]
    if section == "SUBAREAS":
        return [*numbers("Manning n, impervious", "Manning n, pervious",
                         "Depression storage, impervious", "Depression storage, pervious",
                         "Zero-storage impervious [%]"),
                choice("Internal routing", "OUTLET", "IMPERVIOUS", "PERVIOUS"),
                *numbers("Routed [%]")]
    if section == "INFILTRATION":
        method = document.option("INFILTRATION", "HORTON").upper()
        if len(row) > 1 and not _is_number(row[-1]):
            method = row[-1].upper()
        if "GREEN" in method:
            labels = ("Suction head", "Conductivity", "Initial deficit")
        elif "CURVE" in method:
            labels = ("Curve number", "Conductivity (unused)", "Drying time [days]")
        else:
            labels = ("Maximum rate", "Minimum rate", "Decay constant", "Drying time [days]",
                      "Maximum volume")
        count = len([v for v in row[1:] if _is_number(v)])
        return [*numbers(*labels[:count])]
    if section == "RAINGAGES":
        head = [choice("Rain format", "INTENSITY", "VOLUME", "CUMULATIVE"),
                Column("Interval", "text"), *numbers("Snow catch factor"), fixed("Data source")]
        if at(4).startswith("FILE"):
            return head + [Column("File", "text"), Column("Station", "text"),
                           choice("Rain units", "IN", "MM")]
        return head + [ref("Time series", "TIMESERIES")]
    if section == "JUNCTIONS":
        return numbers("Invert elevation", "Maximum depth", "Initial depth", "Surcharge depth",
                       "Ponded area")
    if section == "OUTFALLS":
        head = [*numbers("Invert elevation"), fixed("Type")]
        tail = [choice("Tide gate", *YES_NO), ref("Route to", *SUBCATCHMENTS)]
        stage = {"FIXED": Column("Fixed stage"), "TIDAL": ref("Tidal curve", "CURVES"),
                 "TIMESERIES": ref("Stage time series", "TIMESERIES")}
        return head + ([stage[at(2)]] if at(2) in stage else []) + tail
    if section == "STORAGE":
        head = [*numbers("Invert elevation", "Maximum depth", "Initial depth"), fixed("Shape")]
        tail = numbers("Surcharge depth", "Evaporation factor")
        if at(4) == "TABULAR":
            return head + [ref("Storage curve", "CURVES")] + tail
        labels = {"FUNCTIONAL": ("Coefficient A", "Exponent B", "Constant C")}
        return head + numbers(*labels.get(at(4), ("Shape parameter 1", "Shape parameter 2",
                                                  "Shape parameter 3"))) + tail
    if section == "DIVIDERS":
        return [*numbers("Invert elevation"), ref("Diverted link", *LINKS), fixed("Type")]
    ends = [ref("From node", *NODES), ref("To node", *NODES)]
    if section == "CONDUITS":
        return ends + numbers("Length", "Roughness", "Inlet offset", "Outlet offset",
                              "Initial flow", "Maximum flow")
    if section == "PUMPS":
        return ends + [ref("Pump curve", "CURVES"), choice("Initial status", "ON", "OFF"),
                       *numbers("Startup depth", "Shutoff depth")]
    if section == "ORIFICES":
        return ends + [choice("Type", "SIDE", "BOTTOM"),
                       *numbers("Inlet offset", "Discharge coefficient"),
                       choice("Flap gate", *YES_NO), *numbers("Time to open/close [h]")]
    if section == "WEIRS":
        return ends + [choice("Type", "TRANSVERSE", "SIDEFLOW", "V-NOTCH", "TRAPEZOIDAL",
                              "ROADWAY"),
                       *numbers("Crest height", "Discharge coefficient"),
                       choice("Flap gate", *YES_NO),
                       *numbers("End contractions", "End coefficient"),
                       choice("Can surcharge", *YES_NO)]
    if section == "OUTLETS":
        head = ends + [*numbers("Inlet offset"), fixed("Rating")]
        if at(4).startswith("TABULAR"):
            return head + [ref("Rating curve", "CURVES"), choice("Flap gate", *YES_NO)]
        return head + [*numbers("Coefficient", "Exponent"), choice("Flap gate", *YES_NO)]
    if section == "XSECTIONS":
        if at(1) == "IRREGULAR":
            return [fixed("Shape"), ref("Transect", "TRANSECTS")]
        if at(1) == "STREET":
            return [fixed("Shape"), ref("Street", "STREETS")]
        if at(1) == "CUSTOM":
            return [fixed("Shape"), Column("Maximum depth"), ref("Shape curve", "CURVES")]
        return [fixed("Shape"), *numbers("Maximum depth / Geom1", "Geom2", "Geom3", "Geom4",
                                         "Barrels", "Culvert code")]
    if section == "LOSSES":
        return [*numbers("Entry loss", "Exit loss", "Average loss"),
                choice("Flap gate", *YES_NO), *numbers("Seepage rate")]
    if section == "COORDINATES":
        return numbers("X coordinate", "Y coordinate")
    return []


def related(section):
    """Further sections with one line per object of this section."""
    if section == "SUBCATCHMENTS":
        return ("SUBAREAS", "INFILTRATION")
    if section in NODES:
        return ("COORDINATES",)
    if section in ("CONDUITS", "ORIFICES", "WEIRS"):
        return ("XSECTIONS", "LOSSES")
    return ()


def _is_number(text):
    try:
        float(text)
        return True
    except ValueError:
        return False


def check(column, value, document):
    """Raise ValueError if the value cannot be right."""
    value = value.strip()
    if not value:
        return
    if column.kind == "fixed":
        raise ValueError("change this in the section editor, because the other values depend on it")
    if column.kind == "number" and not _is_number(value):
        raise ValueError(f"{column.label} has to be a number")
    if column.kind == "choice" and value.upper() not in column.choices:
        raise ValueError(f"{column.label} has to be one of {', '.join(column.choices)}")
    if column.names_from and value != "*":
        known = set().union(*(document.index(s) for s in column.names_from))
        if value.upper() not in known:
            raise ValueError(f"{column.label}: there is no object named {value}")
