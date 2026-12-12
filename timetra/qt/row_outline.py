from PySide6.QtCore import QEvent, QRect, Qt
from PySide6.QtWidgets import QFrame, QTableWidget

from .theme import colors


class RowOutline(QFrame):
    """Одна рамка поверх ячеек, включая встроенные кнопки и метки статуса."""

    def __init__(self, table, bounds):
        view = table.viewport()
        super().__init__(view)
        self.bounds = bounds
        self.point = None
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setStyleSheet(f"background: transparent; border: 1px solid {colors['accent']}; border-radius: 0;")
        self.hide()
        view.setAttribute(Qt.WidgetAttribute.WA_Hover)
        view.installEventFilter(self)
        for bar in (table.verticalScrollBar(), table.horizontalScrollBar()):
            bar.valueChanged.connect(self.refresh)

    def eventFilter(self, view, event):
        kind = event.type()
        if kind in (QEvent.Type.HoverMove, QEvent.Type.HoverEnter):
            self.point = event.position().toPoint()
        elif kind in (QEvent.Type.Leave, QEvent.Type.Hide):
            self.point = None
        elif kind != QEvent.Type.Resize:
            return False
        self.refresh()
        return False

    def refresh(self):
        rect = self.bounds(self.point) if self.point is not None else None
        if not rect:
            self.hide()
            return
        if self.geometry() != rect or self.isHidden():
            self.setGeometry(rect)
            self.show()
            self.raise_()


class Table(QTableWidget):
    def __init__(self, rows, columns):
        super().__init__(rows, columns)
        self.outline = RowOutline(self, self._row_bounds)
        self.horizontalHeader().sectionResized.connect(self.outline.refresh)
        self.verticalHeader().sectionResized.connect(self.outline.refresh)

    def _row_bounds(self, point):
        row = self.rowAt(point.y())
        if row < 0 or self.columnAt(point.x()) < 0:
            return None
        width = min(self.viewport().width(), self.horizontalHeader().length() - self.horizontalOffset())
        return QRect(0, self.rowViewportPosition(row), width, self.rowHeight(row))
