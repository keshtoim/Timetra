from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QCoreApplication, QEvent, Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QListWidget, QMessageBox

from tests.test_repo import RepoCase
from timetra.qt.app import App
from timetra.qt.load_grid import CLASS, LIST, MATRIX, TEACHER, TEMPLATE
from timetra.qt.load_screen import LoadScreen
from timetra.settings import load_settings


class EditorTest(RepoCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def setUp(self):
        super().setUp()
        self.settings = Path(self.conn.execute('PRAGMA database_list').fetchone()[2]).with_name('settings.json')
        self.app = App(self.conn, self.settings)
        self.addCleanup(self.release)
        self.app.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        self.app.resize(900, 560)
        self.app.show()
        self.app.navigate('load')
        QTest.qWait(30)
        page = self.app.current_screen
        assert isinstance(page, LoadScreen)
        self.page: LoadScreen = page

    def release(self):
        self.app.hide()
        self.app.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def answer(self, title):
        def respond():
            box = QApplication.activeModalWidget()
            assert isinstance(box, QMessageBox)
            if not title:
                QTest.keyClick(box, Qt.Key.Key_Escape)
            else:
                next(b for b in box.buttons() if b.text() == title).click()
        QTimer.singleShot(30, respond)

    def test_transitions(self):
        p = self.page
        self.assertEqual(p.timer.interval(), 300_000)
        p.grid.change([(0, 1, '2,5')])
        self.answer(None)
        p.tabs.setCurrentIndex(CLASS)
        self.assertEqual(p.tabs.currentIndex(), LIST)
        self.answer('Сохранить')
        p.tabs.setCurrentIndex(CLASS)
        self.assertEqual(p.grid.total(), '2,5')
        p.grid.change([(0, 1, '4')])
        self.answer('Отменить изменения')
        p.tabs.setCurrentIndex(TEACHER)
        self.assertEqual(p.grid.total(), '2,5')
        p.tabs.setCurrentIndex(MATRIX)
        p.grid.change([(0, 0, '3')])
        p.undo()
        self.assertEqual(p.grid.entry(0, 0).text(), '2,5')
        p.redo()
        p.timer.timeout.emit()
        self.assertEqual(p.draft.saved, p.draft.dump())
        p.tabs.setCurrentIndex(TEMPLATE)
        with patch('timetra.qt.load_screen.QInputDialog.getText', return_value=('План', True)):
            p.new_plan(False)
        p.grid.change([(0, 0, '5')])
        self.answer(None)
        self.assertFalse(self.app.close())
        self.answer('Сохранить')
        self.app.go('schedule')
        self.assertEqual(self.app.screen_key, 'schedule')
        self.assertEqual(load_settings(self.settings).load_mode, TEMPLATE)
        self.app.go('load')
        reopened = self.app.current_screen
        assert isinstance(reopened, LoadScreen)
        self.assertEqual(reopened.grid.entry(0, 0).text(), '5')
        self.assertEqual(self.repo.workload(self.ver)[0]['lessons_per_fortnight'], 10)

    def test_apply_undo(self):
        p = self.page
        p.grid.change([(0, 1, '3')])
        self.answer('Применить изменения')
        p.apply()
        self.assertEqual(self.repo.workload(self.ver)[0]['lessons_per_fortnight'], 6)
        self.app.undo()
        self.assertEqual(self.repo.workload(self.ver)[0]['lessons_per_fortnight'], 10)

    def test_groups_and_copy(self):
        with self.conn:
            self.repo.save_class(None, 5, 'Б', 1, 5, 25, None, None)
        self.app.navigate('load')
        p = self.app.current_screen
        assert isinstance(p, LoadScreen)
        p.tabs.setCurrentIndex(CLASS)
        p.grid.setCurrentCell(0, 1)
        with patch('timetra.qt.load_screen.QInputDialog.getInt', return_value=(2, True)):
            p.split()
        self.assertEqual(p.grid.rowCount(), 3)
        self.assertFalse(p.draft.preview()[0])
        p.grid.toggle(0)
        self.assertEqual(p.grid.rowCount(), 1)
        p.grid.toggle(0)

        def choose():
            dialog = QApplication.activeModalWidget()
            assert isinstance(dialog, QDialog)
            targets = dialog.findChild(QListWidget)
            assert targets is not None
            item = targets.item(0)
            assert item is not None
            item.setCheckState(Qt.CheckState.Checked)
            dialog.accept()

        QTimer.singleShot(20, choose)
        with patch('timetra.qt.load_screen.confirm', return_value=True):
            p.copy_to()
        self.assertEqual(len(p.draft.rows()), 4)
        p.undo()
        self.assertEqual(len(p.draft.rows()), 2)
        p.redo()
        self.assertEqual(len(p.draft.rows()), 4)
        self.assertTrue(p.save())
        self.assertEqual(len(self.repo.workload(self.ver)), 1)

    def test_failure(self):
        p = self.page
        p.grid.change([(0, 0, '')])
        with patch.object(p.draft, 'save', side_effect=OSError('нет места')):
            self.answer('Сохранить')
            self.app.go('schedule')
        self.assertEqual(self.app.screen_key, 'load')
        self.assertIn('нет места', p.state.text())
        self.assertNotEqual(p.draft.saved, p.draft.dump())
