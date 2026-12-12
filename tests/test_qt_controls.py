import unittest

from PySide6.QtCore import QEvent, QPoint
from PySide6.QtGui import QHoverEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton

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
