from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import QComboBox

from .theme import colors


class ComboBox(QComboBox):
    def paintEvent(self, event):
        super().paintEvent(event)
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(QPen(QColor(colors['muted']), 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.translate(self.width() - 14, self.height() // 2)
            painter.drawPolyline([QPoint(-4, -2), QPoint(0, 2), QPoint(4, -2)])

    def showPopup(self):
        if not self.count():
            return
        origin = self.mapToGlobal(QPoint(0, self.height()))
        screen = QGuiApplication.screenAt(self.mapToGlobal(self.rect().center())) or self.screen()
        space = screen.availableGeometry().bottom() + 1 - origin.y()
        view = self.view()
        row = max(view.sizeHintForRow(0), self.fontMetrics().height())
        # Если не помещается даже одна строка, Qt сам откроет список сверху.
        super().showPopup()
        popup = view.window()
        if popup is not self.window() and space >= row + 6:
            popup.setGeometry(popup.x(), origin.y(), popup.width(), min(space, popup.height()))
            view.scrollTo(view.currentIndex())
