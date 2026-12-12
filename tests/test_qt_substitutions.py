import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock, patch

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QMainWindow, QPushButton

from tests.test_substitutions import MONDAY, SubstitutionCase
from timetra.io.tables import read_table
from timetra.qt import substitutions_screen as ui
from timetra.services.substitutions import week_for_date


class QtSubstitutionsTest(SubstitutionCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def setUp(self):
        super().setUp()
        app: Any = QMainWindow()
        self.app = app
        app.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        self.enterContext(patch.object(ui._DayDialog, "open", self.open_hidden))
        self.addCleanup(app.deleteLater)
        self.addCleanup(app.close)
        app.repo = self.repo
        app.version_id = -1
        self.date = datetime.date.fromisoformat(MONDAY)
        app.substitutions_state = ui.SubstitutionsState(date=self.date)
        app.settings = SimpleNamespace(week_offset=week_for_date(self.date, 0) - 1)
        app.settings_changed = Mock()
        app.toast = Mock()
        app.refresh = Mock()
        app.undo_stack = []
        app.undo = Mock()
        self.selection = SimpleNamespace(key=None)
        app.table_selection = lambda scope: self.selection
        app.mutate = self.mutate

    @staticmethod
    def open_hidden(dialog):
        dialog.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        ui.QDialog.open(dialog)

    def mutate(self, message, action):
        with self.conn:
            action()
        self.app.refresh()

    def test_date_and_week(self):
        bar = ui.DateBar(self.app)
        self.app.setCentralWidget(bar)
        bar.entry.setText("31.02.2026")
        bar.entry.editingFinished.emit()
        self.assertEqual(bar.entry.text(), "02.11.2026")
        self.app.toast.assert_called_once()
        bar.set_week(2)
        self.app.settings_changed.assert_called_once_with(rebuild=False)
        self.assertEqual(week_for_date(self.date, self.app.settings.week_offset), 2)
        bar.entry.setText("08.11.2026")
        bar.entry.editingFinished.emit()
        self.assertEqual(self.app.substitutions_state.date, datetime.date(2026, 11, 8))
        self.assertEqual(self.app.refresh.call_count, 2)

    def screen(self):
        page = ui.SubstitutionsScreen(self.app)
        self.app.setCentralWidget(page)
        self.app.resize(1000, 640)
        self.app.show()
        self.qt.processEvents()
        return page

    def test_filter_selection_and_export(self):
        with self.conn:
            self.repo.save_substitution(self.lesson, MONDAY, self.t2, None, None, False, "болеет")
        page = self.screen()
        self.assertEqual(page.table.rowCount(), 2)
        self.assertIsNone(self.selection.key)
        page.table.selectRow(0)
        self.assertEqual(self.selection.key, (self.date, self.lesson, None))
        page.teacher.set_value(self.t2)
        self.assertEqual(len(page._visible_rows()), 2)
        next(b for b in page.findChildren(QPushButton) if b.text() == "Только замены").click()
        page = self.screen()
        self.assertEqual(page.table.rowCount(), 1)
        self.assertEqual(page.table.currentRow(), 0)
        page.cls.set_value(self.cls2)
        page = self.screen()
        self.assertFalse(page.visible)
        self.assertIsNone(self.selection.key)
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "day.xlsx"
            page.write_file(path)
            rows = read_table(path)
            self.assertEqual(len(rows), 2)
            self.assertIn("Петрова", rows[1][5])

    def test_sunday(self):
        self.app.substitutions_state.date = datetime.date(2026, 11, 8)
        page = self.screen()
        self.assertFalse(page.rows)
        buttons = {b.text(): b for b in page.findChildren(QPushButton)}
        self.assertFalse(buttons["Добавить урок"].isEnabled())
        self.assertFalse(buttons["Сохранить замены в файл"].isEnabled())

    def test_conflict_warning_and_cancellation(self):
        dialog = self.screen().edit(0)
        dialog.room.set_value(self.r2)
        dialog.save()
        self.assertTrue(dialog.isVisible())
        self.assertTrue(dialog._check().room_busy)
        self.assertFalse(self.screen().rows[0]["substitution_id"])
        dialog.room.set_value(self.r1)
        dialog.teacher.set_value(self.t2)
        self.assertTrue(dialog._check().warnings)
        dialog.save()
        page = self.screen()
        self.assertEqual(page.rows[0]["eff_teacher_id"], self.t2)
        dialog = page.edit(0)
        self.assertIsInstance(dialog, ui.SubstitutionDialog)
        dialog.cancelled.setChecked(True)
        dialog.save()
        page = self.screen()
        self.assertTrue(page.rows[0]["is_cancelled"])
        page.edit(0).remove()
        self.assertFalse(self.screen().rows[0]["substitution_id"])

    def test_move_and_revert(self):
        slot = self.repo.slots(1)[2]["id"]
        dialog = self.screen().edit(0)
        dialog.slot.set_value(slot)
        dialog.save()
        page = self.screen()
        self.assertEqual(page.rows[0]["eff_slot_id"], slot)
        self.assertEqual(page.rows[0]["lesson_slot_id"], self.slot)
        dialog = page.edit(0)
        dialog.slot.set_value(self.slot)
        dialog.save()
        self.assertFalse(self.screen().rows[0]["substitution_id"])

    def test_extra_add_edit_delete(self):
        slot = self.repo.slots(1)[2]["id"]
        dialog = ui.ExtraLessonDialog(self.app, class_id=self.cls, slot_id=slot)
        self.assertEqual(dialog.slot.value(), slot)
        dialog.cls.set_value(self.cls2)
        self.assertEqual(dialog.slot.value(), self.slot)
        dialog.room.set_value(self.r1)
        dialog.save()
        self.assertTrue(dialog.isVisible())
        dialog.slot.set_value(slot)
        dialog.group.set_value(2)
        dialog.note.setText(" кружок ")
        dialog.save()
        self.app.substitutions_state.only_changed = True
        page = self.screen()
        self.assertEqual(len(page.visible), 1)
        self.assertEqual(page.visible[0]["note"], "кружок")
        dialog = page.edit(0)
        self.assertIsInstance(dialog, ui.ExtraLessonDialog)
        self.assertEqual(dialog.group.value(), 2)
        dialog.note.setText("консультация")
        dialog.save()
        page = self.screen()
        self.assertEqual(page.visible[0]["note"], "консультация")
        page.edit(0).remove()
        self.assertFalse(self.screen().visible)
