"""The model as a network: paths, tracing, profile data, comparison of two models.

The profile is drawn by swmmio (https://github.com/pyswmm/swmmio, MIT licence). Its drawing
functions get their data from here and not from swmmio.Model, because version 0.8.7 does
not fill in the column 'Type' that they need and cannot read some valid models.
"""
from collections import Counter
from itertools import zip_longest
from types import SimpleNamespace

import networkx as nx

from . import data, objects
from .document import SECTIONS


def number(row, i, default=0.0):
    try:
        return float(row[i])
    except (TypeError, IndexError, ValueError):
        return default


def graph(document):
    """Directed graph of the nodes; every link is an edge with its name as the key."""
    network = nx.MultiDiGraph()
    names = {n.upper(): n for n in objects.names(document, "node")}
    network.add_nodes_from(names.values())
    for section in objects.LINK_SECTIONS:
        for name in document.names(section):
            row = document.row(section, name)
            if len(row) > 2 and row[1].upper() in names and row[2].upper() in names:
                length = number(row, 3, 1.0) if section == "CONDUITS" else 1.0
                network.add_edge(names[row[1].upper()], names[row[2].upper()], key=name,
                                 section=section, length=max(length, 1e-6))
    return network


def find_path(network, stops):
    """[(node, next node, link, reversed)] along the given nodes, the shortest way.

    Links are followed in their direction where possible, otherwise against it.
    """
    known = {n.upper(): n for n in network}
    try:
        stops = [known[s.strip().upper()] for s in stops if s.strip()]
    except KeyError as error:
        raise ValueError(f"there is no node named {error.args[0]}") from None
    if len(stops) < 2 or any(a == b for a, b in zip(stops, stops[1:])):
        raise ValueError("choose two different nodes")
    both, path = network.to_undirected(as_view=True), []
    for start, end in zip(stops, stops[1:]):
        for view in (network, both):
            if nx.has_path(view, start, end):
                nodes = nx.shortest_path(view, start, end, weight="length")
                break
        else:
            raise ValueError(f"{start} and {end} are not connected")
        for a, b in zip(nodes, nodes[1:]):
            forward = network.get_edge_data(a, b) or {}
            edges = forward or network.get_edge_data(b, a)
            link = min(edges, key=lambda k: edges[k]["length"])
            path.append((a, b, link, not forward))
    if len({step[2] for step in path}) < len(path):
        raise ValueError("the path uses a link twice; choose other nodes")
    return path


def trace(document, section, name, upstream=True):
    """({(section, NAME)} that drain to, or receive water from, an object; area)."""
    network = graph(document)
    where = {n.upper(): (s, n) for s in objects.NODE_SECTIONS for n in document.names(s)}
    if section in objects.LINK_SECTIONS:
        row = document.row(section, name)
        start = row[1 if upstream else 2]
    elif section == "SUBCATCHMENTS":
        start, seen = name, set()
        while start.upper() not in where and start.upper() not in seen:
            seen.add(start.upper())
            row = document.row("SUBCATCHMENTS", start)
            if not row:
                raise ValueError(f"{name} drains to nowhere")
            start = row[2]
        if start.upper() not in where or upstream:
            raise ValueError("choose a node or a link" if upstream else f"{name} drains to nowhere")
    else:
        start = name
    if start.upper() not in where:
        raise ValueError("choose a node, link or subcatchment")
    start = where[start.upper()][1]
    nodes = {start} | (nx.ancestors(network, start) if upstream else nx.descendants(network, start))
    upper = {n.upper() for n in nodes}
    found = {(where[n][0], n) for n in upper}
    if section != "SUBCATCHMENTS":
        found.add((section, name.upper()))
    for a, b, key, info in network.edges(keys=True, data=True):
        if a in nodes and b in nodes:
            found.add((info["section"], key.upper()))
    area = 0.0
    if upstream:
        inside, grown = set(), True
        while grown:  # subcatchments can drain to each other
            grown = False
            for sub in document.names("SUBCATCHMENTS"):
                row = document.row("SUBCATCHMENTS", sub)
                if sub.upper() not in inside and len(row) > 2 and \
                        row[2].upper() in (upper | inside):
                    inside.add(sub.upper())
                    area += number(row, 3)
                    grown = True
        found |= {("SUBCATCHMENTS", s) for s in inside}
    return found, area


# ---- longitudinal profile

def _depth(document, section, name):
    """Full height of the opening of a link."""
    row = document.row("XSECTIONS", name)
    if section in ("PUMPS", "OUTLETS") or not row or len(row) < 3:
        return 1.0
    shape = row[1].upper()
    if shape == "IRREGULAR":
        levels = [number([e], 0) for _, e in data.read_transect(document, row[2])[1]]
        return max(levels) - min(levels) if levels else 0.0
    if shape == "STREET":
        street = document.row("STREETS", row[2]) or []
        return number(street, 2) + number(street, 8) * number(street, 9) / 100
    return number(row, 2)


def profile_model(document, path):
    """What swmmio's drawing functions read from a model, for the nodes and links of a path."""
    import pandas as pd

    elevation = document.option("LINK_OFFSETS", "DEPTH").upper() == "ELEVATION"
    kinds = {n.upper(): (s, n) for s in objects.NODE_SECTIONS for n in document.names(s)}
    sections = {n.upper(): s for s in objects.LINK_SECTIONS for n in document.names(s)}
    names = list(dict.fromkeys([path[0][0], *(b for _, b, *_ in path)]))
    invert = {n: number(document.row(kinds[n.upper()][0], n), 1) for n in names}

    def offset(row, i, node):
        value = row[i] if len(row) > i else "0"
        if value == "*":
            return 0.0
        return number(row, i) - (invert[node] if elevation else 0.0)

    links, crowns = {}, Counter()
    for a, b, link, backwards in path:
        section = sections[link.upper()]
        row, depth = document.row(section, link), _depth(document, section, link)
        first, second = 0.0, 0.0
        if section == "CONDUITS":
            up, down = (b, a) if backwards else (a, b)
            first, second = offset(row, 5, up), offset(row, 6, down)
            if backwards:
                first, second = second, first
        elif section in ("ORIFICES", "WEIRS"):
            first = offset(row, 4, b if backwards else a)
        links[link] = {"Type": section[:-1], "Length": max(number(row, 3, 1.0), 1e-6)
                       if section == "CONDUITS" else 0.0, "InOffset": first, "OutOffset": second,
                       "CrestHeight": first, "Geom1": depth}
        crowns[a] = max(crowns[a], first + depth)
        crowns[b] = max(crowns[b], second + depth)
    nodes = {}
    for name in names:
        section = kinds[name.upper()][0]
        depth = number(document.row(section, name), {"DIVIDERS": -1}.get(section, 2)) \
            if section in ("JUNCTIONS", "STORAGE") else 0.0
        # like the engine: a node is at least as high as the links that end there
        nodes[name] = {"InvertElev": invert[name], "MaxDepth": depth or crowns[name],
                       "MaxD": depth or crowns[name]}

    def among(*wanted):
        return SimpleNamespace(index=[n for n in names if kinds[n.upper()][0] in wanted])

    options = pd.DataFrame({"Value": {"LINK_OFFSETS": "DEPTH"}})
    return SimpleNamespace(
        nodes=SimpleNamespace(dataframe=pd.DataFrame.from_dict(nodes, orient="index")),
        links=SimpleNamespace(dataframe=pd.DataFrame.from_dict(links, orient="index")),
        inp=SimpleNamespace(options=options, junctions=among("JUNCTIONS", "DIVIDERS"),
                            outfalls=among("OUTFALLS"), storage=among("STORAGE")))


# ---- comparison of two models

_PAIRS = {"INFLOWS", "DWF", "TREATMENT", "BUILDUP", "WASHOFF", "LID_CONTROLS", "LID_USAGE",
          "SNOWPACKS", "TAGS", "HYDROGRAPHS"}  # one line per object and second value
_WHOLE = {"TITLE", "CONTROLS", "REPORT", "FILES", "EVENTS", "PROFILES", "LABELS", "BACKDROP", "MAP"}


def _grouped(document, section):
    table, transect = {}, ""
    for *_, row in document.rows(section):
        if section == "TRANSECTS":
            if row[0].upper() == "X1" and len(row) > 1:
                transect = row[1]
            key = "roughness" if row[0].upper() == "NC" else transect
        elif section in _WHOLE:
            key = "(section)"
        elif section in _PAIRS and len(row) > 1:
            key = f"{row[0]} {row[1]}"
        else:
            key = row[0]
        table.setdefault(key.upper(), (key, []))[1].append(row)
    return table


def _same(a, b):
    if a.upper() == b.upper():
        return True
    try:
        return float(a) == float(b)
    except ValueError:
        return False


def compare(old, new):
    """[(section, object, what, old values, new values)]; layout and comments do not count.

    swmmio's INPDiff is not used here: version 0.8.7 reports changes that do not exist in
    sections with several lines per object.
    """
    changes, known = [], set(SECTIONS)
    others = [s.name for d in (old, new) for s in d.sections if s.name and s.name not in known]
    for section in [*SECTIONS, *dict.fromkeys(others)]:
        before, after = _grouped(old, section), _grouped(new, section)
        for key in dict.fromkeys([*before, *after]):
            a, b = before.get(key, ("", []))[1], after.get(key, ("", []))[1]
            name = (before.get(key) or after.get(key))[0]
            if not a or not b:
                changes.append((section, name, "added" if b else "removed", _text(a), _text(b)))
            else:
                pairs = [(r, s) for r, s in zip_longest(a, b, fillvalue=[])
                         if len(r) != len(s) or not all(map(_same, r, s))]
                if pairs:
                    changes.append((section, name, "changed", _text([r for r, _ in pairs if r]),
                                    _text([s for _, s in pairs if s])))
    return changes


def _text(rows):
    text = " | ".join(" ".join(r) for r in rows[:4])
    return text + (f" | … ({len(rows)} lines)" if len(rows) > 4 else "")


# ---- models that other engines compute wrongly

def storage_fault(document):
    """Names of storage units whose depth EPA's 5.2.4 and swmm-toolkit 0.17.0 get wrong.

    See 'Important: storage units in SI models' in python/README.md.
    """
    routing = document.option("FLOW_ROUTING", "KINWAVE").upper()
    if not objects.is_si(document) or routing.startswith(("DYNWAVE", "DW", "NONE")):
        return []
    found = []
    for name in document.names("STORAGE"):
        row = document.row("STORAGE", name)
        shape = row[4].upper() if len(row) > 4 else ""
        a, b, c = (number(row, i) for i in (5, 6, 7))
        if shape.startswith("FUNCTIONAL") and a and b not in (0.0, 1.0) and c or \
                shape.startswith(("CONICAL", "PYRAMIDAL")) and c:
            found.append(name)
    return found


def barrels_without_drain(document):
    """Rain barrels without a DRAIN line, which can crash other engines."""
    kinds = {}
    for *_, row in document.rows("LID_CONTROLS"):
        kinds.setdefault(row[0].upper(), set()).update(v.upper() for v in row[1:2])
    return [n for n in document.names("LID_CONTROLS")
            if "RB" in kinds[n.upper()] and "DRAIN" not in kinds[n.upper()]]
