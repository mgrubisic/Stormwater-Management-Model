"""Network map: subcatchments, links, nodes and rain gages, coloured by results."""
import math

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import (QGraphicsItem, QGraphicsPathItem, QGraphicsPolygonItem,
                               QGraphicsRectItem, QGraphicsScene, QGraphicsSimpleTextItem,
                               QGraphicsView, QWidget)

from .schema import GAGES, LINKS, NODES, SUBCATCHMENTS

NODE, LINK, AREA, GAGE = QColor("#1f4e79"), QColor("#4a6fa5"), QColor("#8fb996"), QColor("#b5651d")
SELECTED, MARKED = QColor("#e4007c"), QColor("#ff8c00")
NO_VALUE = QColor("#b0b0b0")
PALETTE = [QColor(*c) for c in pg.colormap.get("viridis").getLookupTable(nPts=256)[:, :3]]


def color_of(value, low, high):
    if not math.isfinite(value):
        return NO_VALUE
    share = (value - low) / (high - low) if high > low else 0.0
    return PALETTE[min(255, max(0, int(share * 255)))]


def _marker(section):
    path = QPainterPath()
    if section == "OUTFALLS":
        path.addPolygon(QPolygonF([QPointF(-6, -5), QPointF(6, -5), QPointF(0, 6), QPointF(-6, -5)]))
    elif section == "STORAGE":
        path.addRect(QRectF(-5, -5, 10, 10))
    elif section == "DIVIDERS":
        path.addPolygon(QPolygonF([QPointF(0, -6), QPointF(6, 0), QPointF(0, 6), QPointF(-6, 0),
                                   QPointF(0, -6)]))
    elif section == "RAINGAGES":
        path.moveTo(0, -7)
        path.cubicTo(6, 1, 5, 6, 0, 6)
        path.cubicTo(-5, 6, -6, 1, 0, -7)
    else:
        path.addEllipse(QRectF(-4, -4, 8, 8))
    return path


class Legend(QWidget):
    """Colour scale drawn over a corner of the map."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.rows = []
        self.hide()

    def show_scales(self, rows):
        """rows: [(title, low, high)]"""
        self.rows = rows
        self.resize(190, 42 * len(rows) + 8)
        self.setVisible(bool(rows))
        self.update()

    def paintEvent(self, _):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(255, 255, 255, 225))
        painter.setPen(QColor("#333333"))
        font = QFont(self.font())
        font.setPointSizeF(8)
        painter.setFont(font)
        for i, (title, low, high) in enumerate(self.rows):
            y = 42 * i + 4
            painter.drawText(QRectF(8, y, 174, 14), Qt.AlignLeft | Qt.AlignVCenter, title)
            for x in range(174):
                painter.fillRect(8 + x, y + 16, 1, 8, PALETTE[int(x / 173 * 255)])
            painter.drawText(QRectF(8, y + 25, 87, 13), Qt.AlignLeft, f"{low:.4g}")
            painter.drawText(QRectF(95, y + 25, 87, 13), Qt.AlignRight, f"{high:.4g}")


class MapView(QGraphicsView):
    picked = Signal(str, str)          # section, name
    activated = Signal(str, str)       # double click
    drawn = Signal(str, list, list)    # section, points, names of the end nodes
    reshaped = Signal(str, str, list)  # section, name, points
    hovered = Signal(float, float)     # map coordinates under the pointer
    hint = Signal(str)

    def __init__(self):
        super().__init__()
        self.setScene(QGraphicsScene(self))
        self.setRenderHint(QPainter.Antialiasing)
        self.setDragMode(QGraphicsView.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.AnchorViewCenter)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setBackgroundBrush(QColor("white"))
        self.viewport().setCursor(Qt.ArrowCursor)
        self.scale(1, -1)
        self.items_by_key, self.labels = {}, []
        self.colors, self.current, self.marked = {}, None, set()
        self.not_drawn = 0
        self.legend = Legend(self)
        self._pressed, self._fitted = None, False
        self.tool = None                 # None, "SHAPE" or the section to draw
        self._points, self._ends, self._sketch = [], [], None
        self._handles, self._drag, self._pan = [], None, None
        self.setMouseTracking(True)

    # ---- building
    def load(self, document):
        self.scene().clear()
        self.items_by_key, self.labels, self.colors, self.current = {}, [], {}, None
        self.marked = set()
        self.not_drawn = 0
        self._points, self._ends, self._sketch = [], [], None
        self._handles, self._drag = [], None
        self._shape = {}
        self._area = self._dimensions(document)
        coordinates, vertices = document.points("COORDINATES"), document.points("VERTICES")
        polygons, symbols = document.points("POLYGONS"), document.points("SYMBOLS")
        spots = {}

        for section in NODES:
            for name in document.names(section):
                if name.upper() in coordinates:
                    x, y = coordinates[name.upper()][-1]
                    spots[name.upper()] = (x, y)
                    self._add_marker(section, name, x, y, 3)
                else:
                    self.not_drawn += 1
        for name in document.names("RAINGAGES"):
            if name.upper() in symbols:
                self._add_marker("RAINGAGES", name, *symbols[name.upper()][-1], 4)
        for name in document.names("SUBCATCHMENTS"):
            points = polygons.get(name.upper(), [])
            if len(points) < 3:
                if points:
                    self._add_marker("SUBCATCHMENTS", name, *points[0], 1)
                else:
                    self.not_drawn += 1
                continue
            item = QGraphicsPolygonItem(QPolygonF([QPointF(*p) for p in points]))
            self._register(item, "SUBCATCHMENTS", name, 0)
            self._shape["SUBCATCHMENTS", name.upper()] = points
            self._label(name, float(np.mean([p[0] for p in points])),
                        float(np.mean([p[1] for p in points])))
        for section in LINKS:
            for name in document.names(section):
                row = document.row(section, name)
                ends = [spots.get(n.upper()) for n in row[1:3]]
                if len(ends) < 2 or None in ends:
                    self.not_drawn += 1
                    continue
                points = [ends[0], *vertices.get(name.upper(), []), ends[1]]
                self._shape[section, name.upper()] = points
                path = QPainterPath(QPointF(*points[0]))
                for point in points[1:]:
                    path.lineTo(QPointF(*point))
                self._register(QGraphicsPathItem(path), section, name, 2)
                middle = path.pointAtPercent(0.5)
                self._label(name, middle.x(), middle.y())
        for key in self.items_by_key:
            self._style(key)
        self.scene().setSceneRect(self._extent())
        self._fitted = self.isVisible()
        self.fit()

    @staticmethod
    def _dimensions(document):
        row = document.row("MAP", "DIMENSIONS") or []
        try:
            a, b, c, d = map(float, row[1:5])
            return QRectF(min(a, c), min(b, d), abs(c - a), abs(d - b)) if a != c and b != d else None
        except ValueError:
            return None

    def _extent(self):
        box = self.scene().itemsBoundingRect()
        xs, ys = [], []
        for item in self.items_by_key.values():
            if item.flags() & QGraphicsItem.ItemIgnoresTransformations:
                xs.append(item.x())
                ys.append(item.y())
            else:
                rect = item.path().boundingRect() if isinstance(item, QGraphicsPathItem) \
                    else item.polygon().boundingRect()
                xs += [rect.left(), rect.right()]
                ys += [rect.top(), rect.bottom()]
        if xs:
            box = QRectF(min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys))
        elif self._area:
            box = self._area
        if not max(box.width(), box.height()) and self._area:  # a single node
            box = self._area
        size = max(box.width(), box.height()) or 1.0
        return box.adjusted(-size, -size, size, size)

    def _register(self, item, section, name, z):
        item.setData(0, (section, name))
        item.setZValue(z)
        item.setToolTip(name)
        self.scene().addItem(item)
        self.items_by_key[section, name.upper()] = item

    def _add_marker(self, section, name, x, y, z):
        item = QGraphicsPathItem(_marker(section))
        item.setFlag(QGraphicsItem.ItemIgnoresTransformations)
        item.setPos(x, y)
        self._register(item, section, name, z)
        self._label(name, x, y)

    def _label(self, name, x, y):
        label = QGraphicsSimpleTextItem(name)
        label.setFlag(QGraphicsItem.ItemIgnoresTransformations)
        label.setPos(x, y)
        label.setZValue(9)
        label.setBrush(QColor("#222222"))
        label.setVisible(False)
        self.scene().addItem(label)
        self.labels.append(label)

    # ---- appearance
    def show_labels(self, visible):
        for label in self.labels:
            label.setVisible(visible)

    def _style(self, key):
        item, section = self.items_by_key[key], key[0]
        chosen = key == self.current
        value = self.colors.get(key)
        if section in LINKS:
            pen = QPen(value or LINK, 4 if chosen or value else 2)
            if chosen or key in self.marked:
                pen = QPen(SELECTED if chosen else MARKED, 5)
            if section != "CONDUITS":
                pen.setStyle(Qt.DashLine)
        else:
            base = {"SUBCATCHMENTS": AREA, "RAINGAGES": GAGE}.get(section, NODE)
            fill = QColor(value or base)
            if section == "SUBCATCHMENTS":
                fill.setAlpha(190 if value else 70)
            item.setBrush(fill)
            pen = QPen(SELECTED if chosen else MARKED if key in self.marked else base.darker(130),
                       3 if chosen or key in self.marked else 1)
        pen.setCosmetic(True)
        item.setPen(pen)

    def select(self, section, name):
        old, self.current = self.current, (section, name.upper()) if name else None
        for key in (old, self.current):
            if key in self.items_by_key:
                self._style(key)
        self._show_handles()

    def center_on(self, section, name):
        item = self.items_by_key.get((section, name.upper()))
        if item and not self.mapToScene(self.viewport().rect()).boundingRect().contains(
                item.sceneBoundingRect().center()):
            self.centerOn(item)

    def mark(self, keys):
        """Emphasise the objects {(section, NAME)}; an empty set ends it."""
        changed, self.marked = self.marked | set(keys), set(keys)
        for key in changed:
            if key in self.items_by_key:
                self._style(key)

    def set_colors(self, colors, scales):
        """colors: {(section, NAME): QColor}"""
        changed = set(self.colors) | set(colors)
        self.colors = colors
        for key in changed:
            if key in self.items_by_key:
                self._style(key)
        self.legend.show_scales(scales)
        self._place_legend()

    # ---- view
    def fit(self):
        extent = self._extent()
        size = max(extent.width(), extent.height()) / 3
        self.fitInView(extent.adjusted(size * .95, size * .95, -size * .95, -size * .95),
                       Qt.KeepAspectRatio)

    def _place_legend(self):
        self.legend.move(10, self.height() - self.legend.height() - 10)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._place_legend()

    def showEvent(self, event):
        super().showEvent(event)
        if not self._fitted:
            self._fitted = True
            self.fit()

    def wheelEvent(self, event):
        factor = 1.0015 ** event.angleDelta().y()
        now = abs(self.transform().m11())
        extent = max(self.sceneRect().width(), self.sceneRect().height()) or 1
        if 20 < now * factor * extent < 1e8:
            self.scale(factor, factor)

    def _pick(self, position, sections=None):
        area = QRectF(position.x() - 5, position.y() - 5, 10, 10).toRect()
        found = [i for i in self.items(area) if i.data(0)
                 and (sections is None or i.data(0)[0] in sections)]
        return max(found, key=lambda i: i.zValue()).data(0) if found else None

    # ---- drawing
    def set_tool(self, tool):
        self.cancel()
        self.tool = tool
        self.setDragMode(QGraphicsView.NoDrag if tool else QGraphicsView.ScrollHandDrag)
        self.viewport().setCursor(Qt.CrossCursor if tool and tool != "SHAPE" else Qt.ArrowCursor)
        self._show_handles()
        if tool == "SHAPE":
            text = ("Drag nodes and gages. Select a link or subcatchment to drag its points; "
                    "double click adds a point, right click removes one.")
        elif tool in LINKS:
            text = "Click the start node, any points between, and the end node. Esc cancels."
        elif tool in SUBCATCHMENTS:
            text = "Click the corners; right click or Enter closes the shape. Esc cancels."
        elif tool:
            text = "Click the position on the map. Esc returns to selecting."
        else:
            text = ""
        self.hint.emit(text)

    def cancel(self):
        """Forget an unfinished shape. Return False if there was none."""
        busy = bool(self._points)
        self._points, self._ends = [], []
        if self._sketch:
            self.scene().removeItem(self._sketch)
            self._sketch = None
        return busy

    def _draw_sketch(self, pointer=None):
        points = self._points + ([pointer] if pointer else [])
        path = QPainterPath()
        if points:
            path.moveTo(QPointF(*points[0]))
            for point in points[1:]:
                path.lineTo(QPointF(*point))
            if self.tool in SUBCATCHMENTS and len(points) > 2:
                path.closeSubpath()
        if not self._sketch:
            self._sketch = QGraphicsPathItem()
            pen = QPen(SELECTED, 2, Qt.DashLine)
            pen.setCosmetic(True)
            self._sketch.setPen(pen)
            self._sketch.setZValue(10)
            self.scene().addItem(self._sketch)
        self._sketch.setPath(path)

    def _click(self, event):
        spot = self.mapToScene(event.position().toPoint())
        point = (spot.x(), spot.y())
        if self.tool in LINKS:
            node = self._pick(event.position(), NODES)
            if node:
                item = self.items_by_key[node[0], node[1].upper()]
                point = (item.x(), item.y())
                if self._ends and node[1].upper() == self._ends[0].upper():
                    self.hint.emit("A link has to end at another node")
                    return
                self._ends.append(node[1])
                self._points.append(point)
                if len(self._ends) == 2:
                    self._finish()
                    return
            elif not self._ends:
                self.hint.emit("Start a link at a node")
                return
            else:
                self._points.append(point)
        elif self.tool in SUBCATCHMENTS:
            self._points.append(point)
        else:
            self._points = [point]
            self._finish()
            return
        self._draw_sketch()

    def _finish(self):
        if self.tool in SUBCATCHMENTS and len(self._points) < 3:
            self.hint.emit("A subcatchment needs at least three corners")
            return
        tool, points, ends = self.tool, self._points, self._ends
        self.cancel()
        self.drawn.emit(tool, points, ends)

    # ---- moving and reshaping
    def _show_handles(self):
        for handle in self._handles:
            self.scene().removeItem(handle)
        self._handles = []
        points = self._shape.get(self.current, []) if self.tool == "SHAPE" and self.current else []
        fixed = self.current and self.current[0] in LINKS
        for i, point in enumerate(points):
            if fixed and i in (0, len(points) - 1):
                continue
            handle = QGraphicsRectItem(-4, -4, 8, 8)
            handle.setFlag(QGraphicsItem.ItemIgnoresTransformations)
            handle.setPos(*point)
            handle.setBrush(QBrush(QColor("white")))
            handle.setPen(QPen(SELECTED, 2))
            handle.setZValue(11)
            handle.setData(1, i)
            self.scene().addItem(handle)
            self._handles.append(handle)

    def _handle_at(self, position):
        area = QRectF(position.x() - 6, position.y() - 6, 12, 12).toRect()
        return next((i for i in self.items(area) if i.data(1) is not None), None)

    def _redraw_shape(self, points):
        item = self.items_by_key[self.current]
        if self.current[0] in LINKS:
            path = QPainterPath(QPointF(*points[0]))
            for point in points[1:]:
                path.lineTo(QPointF(*point))
            item.setPath(path)
        else:
            item.setPolygon(QPolygonF([QPointF(*p) for p in points]))

    def _send_shape(self, points):
        section, name = self.items_by_key[self.current].data(0)
        self.reshaped.emit(section, name, points[1:-1] if section in LINKS else points)

    def _add_vertex(self, event):
        points = self._shape.get(self.current)
        if not points:
            return
        spot = self.mapToScene(event.position().toPoint())
        p = np.array([spot.x(), spot.y()])
        closed = self.current[0] not in LINKS
        best = None
        for i in range(len(points) - (0 if closed else 1)):
            a, b = np.array(points[i]), np.array(points[(i + 1) % len(points)])
            length = float(np.dot(b - a, b - a))
            t = min(1.0, max(0.0, float(np.dot(p - a, b - a)) / length)) if length else 0.0
            distance = float(np.hypot(*(a + t * (b - a) - p)))
            if best is None or distance < best[0]:
                best = distance, i + 1
        if best and best[0] * abs(self.transform().m11()) < 12:
            self._send_shape(points[:best[1]] + [(spot.x(), spot.y())] + points[best[1]:])

    # ---- mouse and keyboard
    def mousePressEvent(self, event):
        self._pressed = event.position()
        if event.button() == Qt.MiddleButton:
            self._pan = event.position()
            return
        if not self.tool:
            super().mousePressEvent(event)
            return
        if self.tool != "SHAPE":
            return
        handle = self._handle_at(event.position())
        if handle is not None:
            if event.button() == Qt.LeftButton:
                self._drag = ("handle", handle)
            elif event.button() == Qt.RightButton:
                points = list(self._shape[self.current])
                if self.current[0] in LINKS or len(points) > 3:
                    del points[handle.data(1)]
                    self._send_shape(points)
            return
        found = self._pick(event.position())
        if found and event.button() == Qt.LeftButton:
            if (found[0], found[1].upper()) != self.current:
                self.picked.emit(*found)
            item = self.items_by_key[found[0], found[1].upper()]
            if item.flags() & QGraphicsItem.ItemIgnoresTransformations:
                self._drag = ("item", item)

    def mouseMoveEvent(self, event):
        spot = self.mapToScene(event.position().toPoint())
        self.hovered.emit(spot.x(), spot.y())
        if self._pan is not None:
            step = event.position() - self._pan
            self._pan = event.position()
            for bar, move in ((self.horizontalScrollBar(), step.x()),
                              (self.verticalScrollBar(), step.y())):
                bar.setValue(bar.value() - int(move))
        elif self._drag:
            kind, item = self._drag
            item.setPos(spot)
            if kind == "handle":
                points = list(self._shape[self.current])
                points[item.data(1)] = (spot.x(), spot.y())
                self._redraw_shape(points)
        elif self._points:
            self._draw_sketch((spot.x(), spot.y()))
        else:
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        moved = self._pressed is not None and \
            (event.position() - self._pressed).manhattanLength() >= 5
        if event.button() == Qt.MiddleButton:
            self._pan = None
            return
        if self._drag:
            (kind, item), self._drag = self._drag, None
            if moved and kind == "handle":
                points = list(self._shape[self.current])
                points[item.data(1)] = (item.x(), item.y())
                self._send_shape(points)
            elif moved:
                self.reshaped.emit(*item.data(0), [(item.x(), item.y())])
            return
        if self.tool and self.tool != "SHAPE":
            if event.button() == Qt.LeftButton:
                self._click(event)
            elif event.button() == Qt.RightButton and self.tool in SUBCATCHMENTS:
                self._finish()
            return
        super().mouseReleaseEvent(event)
        if self.tool:
            return
        self.viewport().setCursor(Qt.ArrowCursor)
        if event.button() == Qt.LeftButton and self._pressed is not None and not moved:
            found = self._pick(event.position())
            if found:
                self.picked.emit(*found)

    def mouseDoubleClickEvent(self, event):
        if self.tool == "SHAPE":
            if event.button() == Qt.LeftButton and self._handle_at(event.position()) is None:
                self._add_vertex(event)
        elif self.tool:
            self.mousePressEvent(event)
        else:
            found = self._pick(event.position())
            if found:
                self.activated.emit(*found)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape and self.tool:
            if not self.cancel():
                self.set_tool(None)
                self.drawn.emit("", [], [])
        elif event.key() in (Qt.Key_Return, Qt.Key_Enter) and self.tool in SUBCATCHMENTS:
            self._finish()
        else:
            super().keyPressEvent(event)


KIND_OF = {**dict.fromkeys(NODES, "node"), **dict.fromkeys(LINKS, "link"),
           **dict.fromkeys(SUBCATCHMENTS, "subcatchment"), **dict.fromkeys(GAGES, None)}
