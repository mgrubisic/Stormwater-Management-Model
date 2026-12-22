"""Network map: subcatchments, links, nodes and rain gages, coloured by results."""
import math

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import (QGraphicsItem, QGraphicsPathItem, QGraphicsPolygonItem,
                               QGraphicsScene, QGraphicsSimpleTextItem, QGraphicsView, QWidget)

from .schema import GAGES, LINKS, NODES, SUBCATCHMENTS

NODE, LINK, AREA, GAGE = QColor("#1f4e79"), QColor("#4a6fa5"), QColor("#8fb996"), QColor("#b5651d")
SELECTED = QColor("#e4007c")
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
        self.colors, self.current = {}, None
        self.not_drawn = 0
        self.legend = Legend(self)
        self._pressed, self._fitted = None, False

    # ---- building
    def load(self, document):
        self.scene().clear()
        self.items_by_key, self.labels, self.colors, self.current = {}, [], {}, None
        self.not_drawn = 0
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
            if chosen:
                pen = QPen(SELECTED, 5)
            if section != "CONDUITS":
                pen.setStyle(Qt.DashLine)
        else:
            base = {"SUBCATCHMENTS": AREA, "RAINGAGES": GAGE}.get(section, NODE)
            fill = QColor(value or base)
            if section == "SUBCATCHMENTS":
                fill.setAlpha(190 if value else 70)
            item.setBrush(fill)
            pen = QPen(SELECTED if chosen else base.darker(130), 3 if chosen else 1)
        pen.setCosmetic(True)
        item.setPen(pen)

    def select(self, section, name):
        old, self.current = self.current, (section, name.upper()) if name else None
        for key in (old, self.current):
            if key in self.items_by_key:
                self._style(key)

    def center_on(self, section, name):
        item = self.items_by_key.get((section, name.upper()))
        if item and not self.mapToScene(self.viewport().rect()).boundingRect().contains(
                item.sceneBoundingRect().center()):
            self.centerOn(item)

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
        size = max(extent.width(), extent.height()) / 3 if self.items_by_key else 1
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

    def _pick(self, position):
        area = QRectF(position.x() - 5, position.y() - 5, 10, 10).toRect()
        found = [i for i in self.items(area) if i.data(0)]
        return max(found, key=lambda i: i.zValue()).data(0) if found else None

    def mousePressEvent(self, event):
        self._pressed = event.position()
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event)
        self.viewport().setCursor(Qt.ArrowCursor)
        if event.button() == Qt.LeftButton and self._pressed is not None and \
                (event.position() - self._pressed).manhattanLength() < 5:
            found = self._pick(event.position())
            if found:
                self.picked.emit(*found)

    def mouseDoubleClickEvent(self, event):
        found = self._pick(event.position())
        if found:
            self.activated.emit(*found)


KIND_OF = {**dict.fromkeys(NODES, "node"), **dict.fromkeys(LINKS, "link"),
           **dict.fromkeys(SUBCATCHMENTS, "subcatchment"), **dict.fromkeys(GAGES, None)}
