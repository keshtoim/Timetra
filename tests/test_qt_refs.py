from types import SimpleNamespace
from typing import Any

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QFocusEvent
from PySide6.QtWidgets import QApplication, QLabel, QMainWindow, QPushButton

from tests.test_repo import RepoCase
from timetra.qt.dialogs import Dialog, FormDialog


class Window(QMainWindow):
    def __init__(self, repo, version):
        super().__init__()
        self.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        self.repo = repo
        self.version_id = version
        self.settings = SimpleNamespace(tips=True)
        self.selections = {}

    def mutate(self, message, action):
        action()
        self.refresh()

    def refresh(self):
        page: Any = self.centralWidget()
        assert page is not None
        self.setCentralWidget(type(page)(self))

    def table_selection(self, scope):
        return self.selections.setdefault(scope, SimpleNamespace(key=None))


class QtRefsTest(RepoCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def setUp(self):
        super().setUp()
        self.app = Window(self.repo, self.ver)
        self.app.resize(1050, 680)
        self.app.show()
        self.addCleanup(self.app.deleteLater)
        self.addCleanup(self.app.close)

    def button(self, parent, text):
        return next(b for b in parent.findChildren(QPushButton) if b.text() == text)

    def test_dialog_validation_and_compact_footer(self):
        saved = []
        fields = [
            {'key': 'name', 'label': 'Название', 'required': True},
            {'key': 'time', 'label': 'Начало', 'type': 'time', 'value': '24:00'},
            {'key': 'count', 'label': 'Учеников', 'type': 'number', 'min': 1},
            {'key': 'scores', 'label': 'Баллы', 'type': 'numbers',
             'items': [(g, str(g)) for g in range(1, 12)], 'min': 1},
        ]
        form = FormDialog(self.app, 'Правка', fields, None, saved.append, resizable=True)
        form.resize(320, 200)
        save = self.button(form, 'Сохранить')
        save.click()
        self.qt.processEvents()
        self.assertIn('Название', form.error.text())
        self.assertTrue(form.rect().contains(save.mapTo(form, save.rect().bottomRight())))
        form.inputs['name'].setText(' Тест ')
        save.click()
        self.assertIn('08:30', form.error.text())
        form.inputs['time'].setText('08:30')
        field = form.inputs['scores'][11]
        self.qt.sendEvent(field, QFocusEvent(QEvent.Type.FocusIn))
        self.qt.processEvents()
        self.assertGreater(form.area.verticalScrollBar().value(), 0)
        field.setText('0')
        save.click()
        self.assertIn('Баллы', form.error.text())
        self.assertFalse(saved)
        field.setText('9')
        save.click()
        self.assertEqual(saved, [{'name': 'Тест', 'time': '08:30', 'count': None, 'scores': {11: 9}}])

    def form(self):
        return next(f for f in self.app.findChildren(FormDialog) if f.isVisible())

    def test_teacher_row_action_and_selection(self):
        from timetra.qt.refs_screen import RefsScreen

        self.addCleanup(setattr, RefsScreen, 'tab', RefsScreen.tab)
        RefsScreen.tab = 'teachers'
        page = RefsScreen(self.app)
        self.app.setCentralWidget(page)
        selection = self.app.table_selection('refs:teachers')
        self.assertIsNone(selection.key)
        self.button(page, 'Изменить').click()
        self.assertEqual(selection.key, self.teacher)
        form = self.form()
        form.inputs['off'][2, self.slot].click()
        form.inputs['subjects'][self.subject].click()
        form.submit()
        self.assertEqual(self.repo.teacher_off(self.teacher), {(2, self.slot)})
        self.assertEqual(self.repo.teacher_subject_ids(self.teacher), {self.subject})
        current = self.app.centralWidget()
        assert isinstance(current, RefsScreen)
        self.assertEqual(current.table.currentRow(), 0)
        for tab, name in [('Классы', 'класс'), ('Предметы', 'предмет'), ('Кабинеты', 'кабинет'), ('Звонки', 'урок')]:
            self.button(self.app.centralWidget(), tab).click()
            self.button(self.app.centralWidget(), 'Добавить ' + name).click()
            self.assertTrue(self.form().isVisible())
            self.form().reject()

    def badge(self, page):
        return page.table.cellWidget(0, 5).findChild(QLabel).text()

    def test_load_filter_duplicate_and_delete(self):
        from timetra.qt.load_screen import LoadScreen

        self.addCleanup(setattr, LoadScreen, 'class_filter', LoadScreen.class_filter)
        LoadScreen.class_filter = None
        page = LoadScreen(self.app)
        self.app.setCentralWidget(page)
        self.assertEqual(self.badge(page), '0 из 10')
        self.repo.add_lesson(self.ver, self.wl, 1, 1, self.slot, None)
        page.classes.setCurrentIndex(1)
        self.assertEqual(LoadScreen.class_filter, self.cls)
        current = self.app.centralWidget()
        assert isinstance(current, LoadScreen)
        self.assertEqual(self.badge(current), '1 из 10')
        self.button(current, 'Добавить').click()
        form = self.form()
        form.submit()
        self.assertIn('уже есть', form.error.text())
        form.reject()
        self.button(current, 'Изменить').click()
        form = self.form()
        form.inputs['lessons'].setText('1')
        form.submit()
        current = self.app.centralWidget()
        assert isinstance(current, LoadScreen)
        self.assertEqual(self.badge(current), '1 из 1')
        self.button(current, 'Удалить').click()
        dialog = next(d for d in self.app.findChildren(Dialog) if d.isVisible())
        self.assertTrue(any('уроки: 1' in label.text() for label in dialog.findChildren(QLabel)))
        self.button(dialog, 'Удалить').click()
        self.assertFalse(self.repo.workload(self.ver))
        self.assertFalse(self.repo.lessons(self.ver))
        self.assertIsNone(self.app.table_selection('load').key)

    def test_subject_toolbar_fits_compact_page(self):
        from timetra.qt.refs_screen import RefsScreen
        from timetra.qt.theme import STYLE, colors

        self.addCleanup(setattr, RefsScreen, 'tab', RefsScreen.tab)
        RefsScreen.tab = 'subjects'
        self.app.setStyleSheet(STYLE % colors)
        font = self.app.font()
        font.setPointSize(12)
        self.app.setFont(font)
        self.app.resize(668, 520)
        page = RefsScreen(self.app)
        self.app.setCentralWidget(page)
        self.qt.processEvents()
        self.assertLessEqual(page.minimumSizeHint().width(), 668)
        for title in ('Добавить предмет', 'Вернуть баллы СанПиН'):
            control = self.button(page, title)
            self.assertGreaterEqual(control.width(), control.sizeHint().width())
