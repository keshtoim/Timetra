import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QCoreApplication, QEvent, QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog, QPushButton

from timetra.db.connection import connect
from timetra.qt.app import SCREENS, App
from timetra.settings import load_settings


class EvolutionCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])
        assert isinstance(cls.qt, QApplication)
        cls.qt.setStyle("Fusion")

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)
        self.conn = connect(self.path / "test.db")
        self.addCleanup(self.conn.close)
        self.window = App(self.conn, self.path / "settings.json")
        self.addCleanup(self.release)
        self.window.show()
        QTest.qWait(40)

    def release(self):
        self.window.close()
        self.window.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def press(self, text):
        assert self.window.current_screen is not None
        button = next(b for b in self.window.current_screen.findChildren(QPushButton) if b.text() == text)
        button.click()
        QTest.qWait(10)

    def test_qml_navigation(self):
        window = self.window
        self.assertEqual(window.schedule_state.view, "all")
        for index, (key, _, _, _, screen) in enumerate(SCREENS):
            QTest.mouseClick(window.nav, Qt.MouseButton.LeftButton, pos=QPoint(25, 80 + 43 * index))
            QTest.qWait(15)
            self.assertEqual(window.screen_key, key)
            self.assertIsInstance(window.current_screen, screen)
            assert window.current_screen is not None
            self.assertTrue(window.current_screen.isVisible())
        self.press("Открыть расписание")
        self.assertEqual(window.screen_key, "schedule")
        self.assertEqual(window.schedule_state.view, "all")
        QTest.mouseClick(window.nav, Qt.MouseButton.LeftButton, pos=QPoint(25, window.nav.height() - 26))
        self.assertTrue(load_settings(window.settings_path).nav_collapsed)

    def test_settings_and_backup(self):
        self.window.go("settings")
        self.press("Тёмное")
        self.press("Крупный")
        settings = load_settings(self.window.settings_path)
        self.assertTrue(settings.big_text)
        self.assertEqual(settings.theme, "dark")
        dest = self.path / "backup.db"
        with patch.object(QFileDialog, "getSaveFileName", return_value=(str(dest), "")):
            self.press("Сделать копию базы")
        self.assertEqual(dest.read_bytes()[:16], b"SQLite format 3\x00")

    def test_undo_and_external_changes(self):
        window = self.window
        repo = window.repo
        before = len(repo.rooms())
        window.mutate("Новый кабинет", lambda: repo.save_room(None, "777", 30, 1))
        self.assertEqual(len(repo.rooms()), before + 1)
        window.cancel_button.click()
        self.assertEqual(len(repo.rooms()), before)
        window.mutate("Новый кабинет", lambda: repo.save_room(None, "778", 30, 1))
        with self.conn:
            repo.save_room(None, "779", 30, 1)
        window.undo()
        self.assertEqual(len(repo.rooms()), before + 2)
        self.assertFalse(window.undo_stack)
