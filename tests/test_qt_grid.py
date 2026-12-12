import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from timetra.qt.schedule_grid import Column, ScheduleGrid
from timetra.services.checks import CONFLICT


class QtGridTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.state = SimpleNamespace(view="day", week=1, flash=set(), pick=None, grid_pos=(0, 0))
        self.screen = Mock(state=self.state, teacher_names={1: "Иванова Мария"})
        self.screen.cell_state.return_value = (None, None)
        self.columns = [Column(f"{i}А", "", 1, class_id=i) for i in range(1, 7)]
        self.slots = [{"id": i, "number": i, "starts_at": "08:30", "ends_at": "09:15"} for i in range(1, 8)]
        self.days = [{"id": 1, "name": "Понедельник"}, {"id": 2, "name": "Вторник"}]
        self.lesson = {
            "id": 1,
            "class_id": 1,
            "class_name": "1А",
            "weekday_id": 1,
            "lesson_slot_id": 1,
            "workload_id": 1,
            "subgroup": 0,
            "week_type_id": 1,
            "classroom_id": 1,
            "room_number": "204",
            "teacher_id": 1,
            "teacher_short": "Иванова М.",
            "subject_name": "Математика",
            "subject_short": "Матем.",
        }
        self.twin = dict(self.lesson, id=2, week_type_id=2)

    def grid(self, lessons, levels=None, **kwargs):
        grid = ScheduleGrid(None, self.screen, self.columns, self.slots, lessons, levels or {}, **kwargs)
        self.addCleanup(grid.close)
        grid.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        grid.resize(550, 350)
        grid.show()
        self.app.processEvents()
        return grid

    def test_week_pair_is_searched_once_but_different_rooms_stay_separate(self):
        grid = self.grid([self.lesson, self.twin], {2: (CONFLICT, "Занят")}, days=self.days)
        for query in ("МАТЕМАТИКА", "матем.", "мария", "иванова м.", "204", "1а"):
            self.assertEqual(grid.mark_matches(query), 1)
        self.assertEqual(grid.mark_matches("история"), 0)
        self.assertEqual(grid.mark_matches(""), 0)
        self.assertEqual(grid.card_at(grid.col_width - 15, 20), self.lesson)
        split = self.grid([self.lesson, dict(self.twin, classroom_id=2)], days=self.days)
        self.assertEqual(split.mark_matches("мария"), 2)
        self.assertEqual(split.card_at(split.col_width - 15, 20)["id"], 2)

    def test_frozen_headers_and_position(self):
        grid = self.grid([self.lesson], scores=[1, 2, 3, 4, 5, 6])
        view = grid.viewport()
        before = view.grab().toImage()
        grid.horizontalScrollBar().setValue(80)
        across = view.grab().toImage()
        self.assertNotEqual(before, across)
        self.assertEqual(before.copy(0, 0, 80, 300), across.copy(0, 0, 80, 300))
        grid.verticalScrollBar().setValue(120)
        down = view.grab().toImage()
        self.assertNotEqual(across, down)
        self.assertEqual(across.copy(0, 0, 500, 40), down.copy(0, 0, 500, 40))
        grid.save_position()
        pos = self.state.grid_pos
        grid.mark_matches("матем")
        self.assertEqual(pos, self.state.grid_pos)
        grid.restore_position((0, 0))
        grid.restore_position(pos)
        self.assertEqual(grid.horizontalScrollBar().value(), 80)
        self.assertEqual(grid.verticalScrollBar().value(), 120)
        self.assertIsNone(grid.cell_at(10, grid.rows_bottom + 1))

    def test_reveal_even_twin_and_no_placement_queries_during_search(self):
        pair = [dict(x, weekday_id=2, class_id=6, lesson_slot_id=7) for x in (self.lesson, self.twin)]
        grid = self.grid(pair, days=self.days)
        grid.reveal({2})
        self.assertGreater(grid.verticalScrollBar().value(), 0)
        self.assertGreater(grid.horizontalScrollBar().value(), 0)
        self.screen.cell_state.reset_mock()
        before = grid.viewport().grab().toImage()
        self.assertEqual(grid.mark_matches("матем"), 1)
        self.assertNotEqual(before, grid.viewport().grab().toImage())
        grid.mark_matches("")
        self.assertEqual(before, grid.viewport().grab().toImage())
        self.screen.cell_state.assert_not_called()

    def test_click_drag_hover_and_global_target(self):
        grid = self.grid([self.lesson, self.twin], days=self.days)
        grid.mark_matches("мария")
        view = grid.viewport()
        source = QPoint(grid.side_width + grid.col_width - 15, grid.head_height + 20)
        target = QPoint(grid.side_width + 12, grid.head_height + grid.row_tops[1] + 20)
        # Для скрытого окна движение системного курсора не порождает события QWidget.
        QTest.mouseMove(grid.windowHandle(), view.mapTo(grid, source))
        self.assertEqual(grid.hover, 1)
        QTest.mouseClick(view, Qt.MouseButton.LeftButton, pos=source)
        self.assertEqual(grid.selected_lesson, 1)
        self.assertEqual(self.state.week, 2)
        self.screen.lesson_clicked.assert_called_once_with(self.lesson, (self.columns[0], 1, 0, 0))
        QTest.mousePress(view, Qt.MouseButton.LeftButton, pos=source)
        QTest.mouseMove(view, target)
        self.assertEqual(grid.target, (0, 1))
        QTest.mouseRelease(view, Qt.MouseButton.LeftButton, pos=target)
        self.assertIsNone(grid.target)
        self.screen.move_lesson.assert_called_once_with(self.lesson, self.columns[0], 2)
        QTest.mouseClick(view, Qt.MouseButton.LeftButton, pos=target)
        self.screen.cell_clicked.assert_called_once_with(self.columns[0], 2)
        self.assertEqual(self.state.week, 1)
        self.assertIsNone(grid.selected_lesson)
        grid.verticalScrollBar().setValue(grid.row_tops[7])
        pos = view.mapToGlobal(source)
        self.assertEqual(grid.cell_at_root(pos.x(), pos.y())[0].day, 2)
        self.assertEqual(grid.week_at_root(pos.x()), 2)
        self.assertIsNone(grid.cell_at_root(pos.x() - grid.col_width, pos.y()))

    def test_shift_wheel_and_pick_state(self):
        self.state.pick = 1
        self.screen.cell_state.return_value = ("warn", "Есть предупреждение")
        grid = self.grid([])
        grid.wheel(-120, shift=True)
        QTest.qWait(200)
        self.assertGreater(grid.horizontalScrollBar().value(), 0)
        self.assertEqual(grid.verticalScrollBar().value(), 0)
