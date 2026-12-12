import unittest

from PySide6.QtCore import QEvent, QPoint, Qt
from PySide6.QtGui import QHoverEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton

from timetra.qt.combo import ComboBox
from timetra.qt.row_outline import Table


class ControlsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def test_outline_follows_pointer_not_selection(self):
        table = Table(40, 3)
        self.addCleanup(table.close)
        button = QPushButton('Изменить')
        table.setCellWidget(1, 2, button)
        table.resize(460, 260)
        table.show()
        QTest.qWait(30)
        table.selectRow(0)
        point = QPoint(10, table.rowViewportPosition(1) + 10)
        view = table.viewport()
        QApplication.sendEvent(view, QHoverEvent(QEvent.Type.HoverMove, point, view.mapToGlobal(point), point))
        self.assertTrue(table.outline.isVisible())
        self.assertEqual(table.outline.y(), table.rowViewportPosition(1))
        center = button.geometry().center()
        QApplication.sendEvent(view, QHoverEvent(QEvent.Type.HoverMove, center, view.mapToGlobal(center), point))
        self.assertTrue(table.outline.geometry().contains(button.geometry().center()))
        table.verticalScrollBar().setValue(3)
        self.assertEqual(table.outline.y(), table.rowViewportPosition(4))
        self.assertEqual(table.currentRow(), 0)
        QApplication.sendEvent(view, QEvent(QEvent.Type.Leave))
        self.assertFalse(table.outline.isVisible())

    def test_popup_below_current_item_near_bottom(self):
        combo = ComboBox()
        self.addCleanup(combo.close)
        combo.addItems([str(i) for i in range(50)])
        combo.setCurrentIndex(35)
        area = combo.screen().availableGeometry()
        combo.move(area.center().x(), area.bottom() - 180)
        combo.show()
        QTest.qWait(30)
        combo.showPopup()
        view = combo.view()
        popup = view.window().geometry()
        self.assertEqual(popup.top(), combo.mapToGlobal(QPoint(0, combo.height())).y())
        self.assertLessEqual(popup.bottom(), area.bottom())
        self.assertGreater(view.verticalScrollBar().maximum(), 0)
        QTest.keyClick(view, Qt.Key.Key_Down)
        QTest.keyClick(view, Qt.Key.Key_Return)
        self.assertEqual(combo.currentIndex(), 36)
