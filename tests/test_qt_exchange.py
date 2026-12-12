import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from PySide6.QtCore import Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QWidget,
)

from tests.test_repo import RepoCase
from timetra.io.tables import read_table, read_workbook, write_workbook
from timetra.qt import exchange_screen as exchange
from timetra.qt.import_loading import ImportLoading


class LoadingTest(unittest.TestCase):
    def test_dots_and_stage_promotion(self):
        qt = QApplication.instance() or QApplication([])
        parent = QWidget()
        parent.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        self.addCleanup(parent.close)
        overlay = ImportLoading(parent, "план.xlsx")
        parent.show()
        qt.processEvents()
        (label,) = overlay.findChildren(QLabel)
        self.assertRegex(label.text(), r"^Загрузка\.{0,3}$")
        initial = label.text()
        QTest.qWait(360)
        self.assertNotEqual(initial, label.text())
        overlay.set_stage("Проверяем строки")
        overlay.set_large()
        overlay.set_large()
        self.assertEqual(len(overlay.findChildren(QTimer)), 1)
        self.assertEqual(label.text(), "Проверяем строки")
        self.assertIn("план.xlsx", [item.text() for item in overlay.findChildren(QLabel)])
        initial_frame = overlay.grab().toImage()
        QTest.qWait(120)
        self.assertNotEqual(initial_frame, overlay.grab().toImage())


class TestWindow(QMainWindow):
    def __init__(self, repo, version, refresh):
        super().__init__()
        self.repo = repo
        self.version_id = version
        self.exchange_state = exchange.ExchangeState()
        self.refresh = refresh
        self.toast = Mock()
        self.remember_undo = Mock()


class ExchangeTest(RepoCase):
    def setUp(self):
        super().setUp()
        self.qt = QApplication.instance() or QApplication([])
        self.window = TestWindow(self.repo, self.ver, self.refresh)
        self.window.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        self.addCleanup(self.window.close)
        self.window.resize(670, 470)
        self.state = self.window.exchange_state
        self.refresh()
        self.window.show()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / ("Расписание школы " * 5 + ".xlsx")

    def refresh(self):
        self.screen = exchange.ExchangeScreen(self.window)
        self.window.setCentralWidget(self.screen)

    def button(self, text):
        return next(b for b in self.screen.findChildren(QPushButton) if b.text() == text)

    def test_linked_book_paged_preview_then_apply(self):
        self.button("Загрузить из файла").click()
        self.screen._set_import_kind("all")
        write_workbook(
            self.path,
            [
                ("Предметы", ["Название"], [["Химия"]]),
                (
                    "Учителя",
                    ["Фамилия", "Имя", "Предметы"],
                    [[f"Учитель{i}", "Анна", "Химия"] for i in range(500)] + [["", "Ошибка", "Химия"]],
                ),
            ],
        )
        before = self.repo.snapshot()
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(self.path), "")):
            self.button("Выбрать файл").click()
        self.qt.processEvents()
        self.assertEqual(before, self.repo.snapshot())
        confirm = self.button("Загрузить строк: 501")
        self.assertTrue(confirm.isVisible())
        self.assertLessEqual(confirm.mapTo(self.screen, confirm.rect().topRight()).x(), 670)
        self.assertEqual(sum(t.rowCount() for t in self.screen.findChildren(QTableWidget)), 25)
        self.button("В конец").click()
        self.assertTrue(
            any(
                t.findItems("Не заполнено: Фамилия", Qt.MatchFlag.MatchContains)
                for t in self.screen.findChildren(QTableWidget)
                if not t.isHidden()
            )
        )
        confirm.click()
        self.assertEqual(len(self.repo.teachers()), 501)
        self.window.remember_undo.assert_called_once_with(before, self.repo.snapshot_digest())
        self.window.toast.assert_called_with("Загружено строк: 501", can_undo=True)
        self.assertIsNone(self.state.results)

    def test_background_job_restores_window_after_failure(self):
        tick = threading.Event()

        def work(repo, stage):
            self.assertIsNot(threading.current_thread(), threading.main_thread())
            self.assertIsNot(repo.conn, self.conn)
            stage("Проверяем листы")
            self.assertTrue(tick.wait(2))
            raise ValueError("failure")

        QTimer.singleShot(50, lambda: not self.window.isEnabled() and tick.set())
        with self.assertRaisesRegex(ValueError, "failure"):
            self.screen._import_job("school.xlsx", "Читаем файл", True, work)
        self.assertTrue(self.window.isEnabled())

    def test_single_export_and_book_template(self):
        self.screen._set_export_kind("teachers")
        for fmt in (".xlsx", ".xls", ".csv", ".txt"):
            self.button(fmt).click()
            path = self.path.with_suffix(fmt)
            with patch.object(QFileDialog, "getSaveFileName", return_value=(str(path), "")):
                self.button("Сохранить файл").click()
            self.assertEqual(read_table(path)[1][0], "Иванова")
        self.button("Загрузить из файла").click()
        self.screen._set_import_kind("all")
        with patch.object(QFileDialog, "getSaveFileName", return_value=(str(self.path), "")):
            self.button("Скачать шаблон").click()
        self.assertIn("кабинеты", read_workbook(self.path))
        self.screen.load_file(self.path)
        self.assertFalse(self.button("Загрузить строк: 0").isEnabled())
        self.button("Отмена").click()
        self.assertIsNone(self.state.results)

    def test_grid_roundtrip(self):
        with self.conn:
            self.repo.add_lesson(self.ver, self.wl, 1, 1, self.slot, None)
        with patch.object(QFileDialog, "getSaveFileName", return_value=(str(self.path), "")):
            self.button("Сохранить файл").click()
        with self.conn:
            self.repo.delete_version_lessons(self.ver)
        self.button("Загрузить из файла").click()
        self.screen._set_import_kind("grid")
        self.screen.load_file(self.path)
        self.assertEqual(self.repo.lessons(self.ver), [])
        self.button("Загрузить строк: 1").click()
        self.assertEqual(len(self.repo.lessons(self.ver)), 1)

    def test_excel_filter_extension(self):
        self.screen._set_export_kind("teachers")
        self.button(".xls").click()
        choice = (str(self.path.with_suffix("")), "Excel (.xlsx) (*.xlsx)")
        with patch.object(QFileDialog, "getSaveFileName", return_value=choice):
            self.button("Сохранить файл").click()
        self.assertTrue(self.path.exists())

    def test_failed_apply_keeps_preview_and_rolls_back(self):
        self.button("Загрузить из файла").click()
        self.screen._set_import_kind("all")
        write_workbook(
            self.path,
            [("Предметы", ["Название"], [["Химия"]]), ("Учителя", ["Фамилия", "Имя"], [["Новикова", "Анна"]])],
        )
        self.screen.load_file(self.path)
        self.conn.execute("CREATE TRIGGER stop BEFORE INSERT ON teachers BEGIN SELECT RAISE(ABORT, 'failure'); END")
        with patch.object(QMessageBox, "warning") as error:
            self.screen.apply_import()
        self.assertIn("failure", error.call_args.args[-1])
        self.assertEqual(len(self.repo.subjects()), 1)
        self.assertIsNotNone(self.state.results)
        self.window.remember_undo.assert_not_called()
