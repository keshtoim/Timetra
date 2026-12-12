import tempfile
import unittest
from datetime import date
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtGui import QFont, QFontMetrics
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton

from timetra.db.connection import connect
from timetra.qt.app import App


class ScheduleIntegrationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        db = connect(Path(tmp.name) / "school.db")
        self.addCleanup(db.close)
        self.app = App(db, Path(tmp.name) / "settings.json")
        self.addCleanup(self.release)
        self.repo = repo = self.app.repo
        with db:
            subject = repo.save_subject(None, "Математика", "Матем.", None, {5: 10})
            teacher = repo.save_teacher(None, "Иванова", "Мария", "")
            repo.save_room(None, "101", 30, 1)
            room = repo.rooms()[0]["id"]
            for letter in "АБ":
                repo.save_class(None, 5, letter, 1, 6, 25, None, room)
            repo.save_workload(None, repo.classes()[0]["id"], subject, 0, teacher, 4)
        self.app.substitutions_state.date = date(2026, 12, 7)
        self.app.refresh()
        self.app.show()
        QTest.qWait(30)
        page = self.app.current_screen
        self.workload = repo.workload(self.app.version_id)[0]["id"]
        self.slots = repo.slots(1)
        page.place(self.workload, page.grid_view.columns[0], self.slots[0]["id"])
        QTest.qWait(20)

    def release(self):
        self.app.close()
        self.app.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def test_all_days_both_weeks_search_and_navigation(self):
        page = self.app.current_screen
        grid = page.grid_view
        self.assertTrue(grid.split)
        self.assertEqual(len(grid.rows), 6 * len(self.slots))
        self.assertEqual([c.title for c in grid.columns], ["5А", "5Б"])
        self.assertEqual({x["week_type_id"] for x in grid.by_cell[0, 0]}, {1, 2})
        page.search.setText("Иванова")
        self.assertEqual(page.search_status.text(), "Найдено: 1")
        for title, view in [("Один день", "classes"), ("Один класс", "week"), ("Учителя", "teachers"),
                            ("Кабинеты", "rooms"), ("На дату", "date"), ("Вся школа", "all")]:
            tab = next(b for b in self.app.current_screen.findChildren(QPushButton) if b.text() == title)
            tab.click()
            QTest.qWait(15)
            self.assertEqual(self.app.schedule_state.view, view)
            self.assertTrue(self.app.current_screen.grid_view.by_cell, title)
            self.assertEqual(self.app.current_screen.search.text(), "Иванова")

    def test_filters_fit_bold_text_in_narrow_window(self):
        self.app.schedule_state.view = 'classes'
        self.app.resize(900, 560)
        for large in (False, True):
            self.app.settings.big_text = large
            self.app.settings_changed()
            QTest.qWait(50)
            page = self.app.current_screen
            names = {'Нечётная', 'Чётная', *(day['name'] for day in self.repo.weekdays() if day['id'] <= 6)}
            controls = [b for b in page.findChildren(QPushButton) if b.text() in names]
            self.assertEqual(len(controls), len(names))
            for button in controls:
                font = QFont(button.font())
                font.setWeight(QFont.Weight.DemiBold)
                width = QFontMetrics(font).horizontalAdvance(button.text())
                self.assertGreaterEqual(button.width(), width + 12, button.text())
                self.assertTrue(page.rect().contains(button.mapTo(page, button.rect().bottomRight())))

    def test_move_pair_undo_and_restore(self):
        page = self.app.current_screen
        grid = page.grid_view
        page.move_lesson(grid.by_cell[0, 0][0], grid.columns[0], self.slots[1]["id"])
        self.assertEqual(len(self.app.current_screen.grid_view.by_cell[0, 1]), 2)
        self.app.undo()
        self.assertEqual(len(self.app.current_screen.grid_view.by_cell[0, 0]), 2)
        self.app.undo()
        self.assertFalse(self.repo.lessons(self.app.version_id))
