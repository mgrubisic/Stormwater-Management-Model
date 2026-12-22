"""Export for GIS programs and for a web page.

GeoJSON objects and the web map are made by swmmio (MIT licence); the values come from the
document and the results of this program. The page uses MapLibre and OpenStreetMap instead
of swmmio's own template, which contains somebody's personal Mapbox access key.
"""
import json
import re
import tempfile
from pathlib import Path

from . import schema

DEFAULT_CRS = "EPSG:3765"  # HTRS96 / Croatia TM
BASEMAP = Path(__file__).with_name("basemap.html")
PEAKS = {"node": ("Depth", "Head", "Total inflow", "Flooding"),
         "link": ("Flow", "Depth", "Velocity", "Capacity"),
         "subcatchment": ("Runoff", "Infiltration")}


def field(label):
    return re.sub(r"\W+", "_", label.split("[")[0].split("/")[0].split("(")[0].strip().lower()).strip("_")


def layers(document, results=None):
    """{layer: DataFrame} with properties, peaks and the coordinates in 'coords'."""
    import pandas as pd

    points, bends = document.points("COORDINATES"), document.points("VERTICES")
    areas = document.points("POLYGONS")
    made = {}
    for layer, sections, kind in (("nodes", schema.NODES, "node"), ("links", schema.LINKS, "link"),
                                  ("subcatchments", schema.SUBCATCHMENTS, "subcatchment")):
        table = {}
        for section in sections:
            for name in document.names(section):
                row = document.row(section, name)
                if layer == "nodes":
                    coords = points.get(name.upper(), [])[-1:]
                elif layer == "links":
                    ends = [points.get(n.upper()) for n in row[1:3]]
                    if len(ends) < 2 or not all(ends):
                        continue
                    coords = [ends[0][-1], *bends.get(name.upper(), []), ends[1][-1]]
                else:
                    coords = areas.get(name.upper(), [])
                    if len(coords) < 3:
                        continue
                    if coords[0] != coords[-1]:
                        coords = [*coords, coords[0]]
                if not coords:
                    continue
                values = {"kind": section[:-1].lower() if section.endswith("S") else section.lower()}
                for column, text in zip(schema.columns(section, row, document), row[1:]):
                    values[field(column.label)] = float(text) if schema._is_number(text) else text
                if results and results.find(kind, name) is not None:
                    labels = [v[0] for v in results.variables[kind]]
                    for label in PEAKS[kind]:
                        series = results.series(kind, name, labels.index(label))
                        # the largest value by size: reverse flow is negative
                        values["peak_" + field(label)] = float(abs(series).max() if kind == "link"
                                                               else series.max())
                table[name] = {**values, "coords": [tuple(c) for c in coords]}
        frame = pd.DataFrame.from_dict(table, orient="index")
        if "peak_flow" in frame and frame["peak_flow"].max() > 0:
            frame["peak_share"] = frame["peak_flow"] / frame["peak_flow"].max()
        made[layer] = frame
    return made


def _transformer(crs, target="EPSG:4326"):
    import pyproj

    try:
        source = pyproj.CRS.from_user_input(crs)
    except pyproj.exceptions.CRSError:
        raise ValueError(f"unknown coordinate system: {crs}") from None
    return source, pyproj.Transformer.from_crs(source, target, always_xy=True)


def _to_degrees(made, crs):
    _, change = _transformer(crs)
    for name, frame in made.items():
        if frame.empty:
            continue
        frame["coords"] = [[change.transform(*p) for p in points] for points in frame["coords"]]
        flat = [v for points in frame["coords"] for p in points for v in p]
        if not all(abs(v) <= 180 for v in flat):
            raise ValueError(f"the coordinates of the {name} do not fit {crs}")
    return made


def geojson(frame, layer):
    from swmmio.utils.spatial import write_geojson

    kind = {"nodes": "point", "links": "linestring", "subcatchments": "polygon"}[layer]
    if frame.empty:
        return {"type": "FeatureCollection", "features": []}
    return json.loads(json.dumps(write_geojson(frame.copy(), geomtype=kind)))


def export_geojson(document, folder, crs, results=None):
    """nodes.geojson, links.geojson and subcatchments.geojson, in WGS 84 as the format asks."""
    files = []
    for layer, frame in _to_degrees(layers(document, results), crs).items():
        if not frame.empty:
            path = Path(folder) / f"{layer}.geojson"
            path.write_text(json.dumps(geojson(frame, layer), ensure_ascii=False), encoding="utf-8")
            files.append(path)
    return files


def export_shapefiles(document, folder, crs, results=None):
    """nodes.shp, links.shp and subcatchments.shp in the coordinates of the model."""
    import shapefile

    source, _ = _transformer(crs)
    files = []
    for layer, frame in layers(document, results).items():
        if frame.empty:
            continue
        path = Path(folder) / f"{layer}.shp"
        kind = {"nodes": shapefile.POINT, "links": shapefile.POLYLINE,
                "subcatchments": shapefile.POLYGON}[layer]
        columns = [c for c in frame.columns if c != "coords"]
        with shapefile.Writer(str(path), kind, encoding="utf-8") as writer:
            writer.field("name", "C", 80)
            used, numeric = {"name"}, {}
            for column in columns:
                short, i = column.replace("peak_", "pk_")[:10], 1
                while short in used:
                    i += 1
                    short = column.replace("peak_", "pk_")[:9 - len(str(i))] + f"_{i}"
                used.add(short)
                filled = frame[column].dropna()
                numeric[column] = all(isinstance(v, (int, float)) for v in filled)
                writer.field(short, *(("N", 19, 6) if numeric[column] else ("C", 80)))
            for name, row in frame.iterrows():
                values = [None if row[c] != row[c] else row[c] if numeric[c] else str(row[c])
                          for c in columns]
                writer.record(name, *values)
                if layer == "nodes":
                    writer.point(*row["coords"][0])
                elif layer == "links":
                    writer.line([row["coords"]])
                else:
                    writer.poly([row["coords"]])
        path.with_suffix(".prj").write_text(source.to_wkt("WKT1_ESRI"), encoding="utf-8")
        path.with_suffix(".cpg").write_text("UTF-8", encoding="ascii")
        files.append(path)
    return files


def export_web_map(document, path, crs, results=None):
    """One HTML file with the network on OpenStreetMap; needs the internet for the background."""
    import swmmio
    from swmmio.graphics import swmm_graphics

    made = _to_degrees(layers(document, results), crs)
    if made["nodes"].empty:
        raise ValueError("the model has no coordinates")
    with tempfile.TemporaryDirectory() as folder:
        # swmmio needs a model for the extent only: pass the nodes and nothing else
        inp = Path(folder) / "map.inp"
        rows = "".join(f"N{i} {p[0][0]} {p[0][1]}\n" for i, p in enumerate(made["nodes"]["coords"]))
        nodes = "".join(f"N{i} 0 0 0 0 0\n" for i in range(len(made["nodes"])))
        inp.write_text(f"[OPTIONS]\nFLOW_UNITS CMS\n\n[JUNCTIONS]\n{nodes}\n[COORDINATES]\n{rows}")
        model = swmmio.Model(str(inp), crs="EPSG:4326")
        # "</" inside a script would end it
        links, points = (json.dumps(geojson(made[k], k)).replace("</", "<\\/")
                         for k in ("links", "nodes"))
        swmm_graphics.create_map(model, str(path), basemap=str(BASEMAP), links_geojson=links,
                                 nodes_geojson=points)
