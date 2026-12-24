import sqlite3
from collections import Counter
from collections.abc import Callable
from functools import partial

from PySide6.QtCore import Qt, QTime, QTimer
from PySide6.QtGui import QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QTabBar,
    QVBoxLayout,
    QWidget,
)

from timetra.services.workload import Draft, StaleDraft
from timetra.settings import save_settings

from .dialogs import Select, button, caption
from .load_grid import CLASS, LIST, MATRIX, MODES, TEACHER, TEMPLATE, LoadGrid


def confirm(parent, title, text, details, action):
    box = QMessageBox(parent)
    box.setWindowTitle(title)
    box.setTextFormat(Qt.TextFormat.PlainText)
    box.setText(text)
    if details:
        box.setDetailedText('\n'.join(details))
    accept = box.addButton(action, QMessageBox.ButtonRole.AcceptRole)
    back = box.addButton('Назад', QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(back)
    box.exec()
    return box.clickedButton() == accept


class LoadScreen(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app = app
        self.draft = Draft(app.repo, app.version_id)
        self.past, self.future = [], []
        self.mode = getattr(app.settings, 'load_mode', LIST)
        if self.mode not in range(len(MODES)):
            self.mode = LIST
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 14, 18, 14)
        head = QHBoxLayout()
        layout.addLayout(head)
        title = QLabel('Нагрузка')
        title.setObjectName('title')
        head.addWidget(title)
        head.addStretch()
        head.addWidget(button('История', self.history))
        head.addWidget(button('Сохранить', self.save))
        head.addWidget(button('Применить к расписанию', self.apply, 'primary'))
        self.tabs = QTabBar()
        for name in MODES:
            self.tabs.addTab(name)
        self.tabs.setCurrentIndex(self.mode)
        self.tabs.currentChanged.connect(self.switch)
        layout.addWidget(self.tabs)
        bar = QHBoxLayout()
        layout.addLayout(bar)
        self.scope = Select([], None)
        self.scope.setMinimumContentsLength(12)
        self.scope.currentIndexChanged.connect(self.refresh)
        bar.addWidget(self.scope, 1)
        self.filter = Select([], None)
        self.filter.setMinimumContentsLength(14)
        self.filter.currentIndexChanged.connect(self.refresh)
        bar.addWidget(self.filter)
        self.action_button = button('Действия', self.menu)
        bar.addWidget(self.action_button)
        self.state = caption('')
        self.state.setWordWrap(True)
        self.saved_text = 'Черновик сохранён' if self.draft.revision else 'Нет изменений'
        self.summary = caption('')
        self.summary.setWordWrap(True)
        self.hint = caption('')
        self.hint.setWordWrap(True)
        layout.addWidget(self.hint)
        self.grid = LoadGrid(self.draft)
        self.grid.edited.connect(self.record)
        layout.addWidget(self.grid, 1)
        layout.addWidget(self.summary)
        layout.addWidget(self.state)
        for key, fn in [('Ctrl+S', self.save), ('Ctrl+Z', self.undo), ('Ctrl+Y', self.redo)]:
            QShortcut(key, self).activated.connect(fn)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.autosave)
        self.timer.start(300_000)
        self.configure()

    def configure(self, selected=None):
        d = self.draft
        choices = list(d.classes.items())
        filters = []
        if self.mode == LIST:
            choices.insert(0, (None, 'Все классы'))
            filters = ['Все записи', 'Изменения', 'Нужно проверить', 'Без учителя', 'Без часов']
        elif self.mode == MATRIX:
            grades = sorted({c['grade'] for c in self.app.repo.classes()})
            choices = [(None, 'Все параллели'), *((g, f'{g}-е классы') for g in grades)]
            filters = ['Часы в неделю', 'Учителя']
        elif self.mode == TEACHER:
            choices = list(d.teachers.items())
        elif self.mode == TEMPLATE:
            choices = [(name, name) for name in d.templates]
        for combo, items in [(self.scope, choices), (self.filter, enumerate(filters))]:
            combo.blockSignals(True)
            combo.clear()
            for value, name in items:
                combo.addItem(name, value)
            combo.blockSignals(False)
        self.filter.setVisible(bool(filters))
        if selected is not None:
            self.scope.setCurrentIndex(max(0, self.scope.findData(selected)))
        self.refresh()

    def refresh(self):
        scope = self.scope.currentData()
        classes = [c['id'] for c in self.app.repo.classes() if not scope or c['grade'] == scope]
        self.grid.placed = {(w['class_id'], w['subject_id'], w['subgroup']): w['placed']
                            for w in self.app.repo.workload(self.app.version_id)}
        self.grid.populate(self.mode, scope, self.filter.currentIndex() == 1, classes, self.filter.currentIndex())
        hint = 'Часы за неделю, шаг 0,5. Двойной щелчок — ввод. Alt + протягивание — заполнить диапазон.'
        if self.mode == TEMPLATE and not scope:
            hint = 'Выберите «Действия → Новый шаблон» или создайте шаблон по классу.'
        elif not self.draft.subjects or not self.draft.classes:
            hint = 'Добавьте предметы и классы в разделе «Справочники».'
        elif self.mode == LIST and not self.grid.rowCount():
            hint = 'Нет записей. Измените фильтр или перейдите в «По классам» для ввода.'
        elif self.mode == TEACHER:
            hint = 'Введите часы в неделю, чтобы назначить учителя. Чужие назначения меняются в матрице.'
        self.hint.setText(hint)
        self.update_status()

    def update_status(self):
        d = self.draft
        problems = d.problems()
        counts = Counter(problems.values())
        total = len(d.rows())
        text = f'Записей: {total} · Изменений: {len(d.changes)} · Проверить: {len(problems)}'
        if counts:
            text += ' · ' + ' · '.join(f'{label}: {n}' for label, n in counts.items())
        if self.mode in (CLASS, TEACHER):
            text = f'{self.grid.total()} ч/нед.   |   ' + text
        self.summary.setText(text)
        self.state.setText('Есть несохранённые изменения' if d.dump() != d.saved else self.saved_text)

    def record(self, before):
        if before != self.draft.dump():
            self.past.append(before)
            del self.past[:-50]
            self.future.clear()
        self.update_status()

    def restore(self, data):
        self.draft.restore(data)
        self.configure(self.scope.currentData())

    def undo(self):
        if self.past:
            self.future.append(self.draft.dump())
            self.restore(self.past.pop())

    def redo(self):
        if self.future:
            self.past.append(self.draft.dump())
            self.restore(self.future.pop())

    def history(self):
        entries = self.draft.conn.execute('SELECT id,saved,data FROM workload_drafts ORDER BY id DESC').fetchall()
        options = {f'{r[1]} · №{r[0]}': r[2] for r in entries}
        if options:
            label, ok = QInputDialog.getItem(self, 'История', 'Восстановить в редакторе', list(options), 0, False)
            if ok:
                before = self.draft.dump()
                self.restore(options[label])
                self.record(before)
        else:
            QMessageBox.information(self, 'История', 'Сохранённых черновиков пока нет.')

    def flush(self):
        editor = QApplication.focusWidget()
        if editor and self.grid.isAncestorOf(editor) and isinstance(editor, QLineEdit):
            parent = editor.parentWidget()
            self.grid.commitData(parent if isinstance(parent, QComboBox) else editor)

    def autosave(self):
        if self.isVisible() and not QApplication.activeModalWidget():
            self.flush()
            if self.draft.dump() != self.draft.saved:
                self.save()

    def save(self):
        self.flush()
        self.state.setText('Сохранение…')
        try:
            self.draft.save()
        except (sqlite3.Error, StaleDraft, OSError) as error:
            self.state.setText(f'Ошибка сохранения: {error}')
            return False
        self.saved_text = 'Черновик сохранён в ' + QTime.currentTime().toString('HH:mm')
        self.update_status()
        return True

    def leave(self):
        self.flush()
        if self.draft.dump() == self.draft.saved:
            return True
        box = QMessageBox(self)
        box.setWindowTitle('Нагрузка')
        box.setText('Есть несохранённые изменения. Сохранить их в черновике?')
        save = box.addButton('Сохранить', QMessageBox.ButtonRole.AcceptRole)
        discard = box.addButton('Отменить изменения', QMessageBox.ButtonRole.DestructiveRole)
        cancel = box.addButton(QMessageBox.StandardButton.Cancel)
        cancel.hide()
        box.setEscapeButton(cancel)
        box.setDefaultButton(save)
        box.exec()
        if box.clickedButton() == save:
            return self.save()
        if box.clickedButton() == discard:
            self.restore(self.draft.saved)
            self.past.clear()
            self.future.clear()
            return True
        return False

    def switch(self, index):
        if not self.leave():
            self.tabs.blockSignals(True)
            self.tabs.setCurrentIndex(self.mode)
            self.tabs.blockSignals(False)
            return
        self.mode = self.app.settings.load_mode = index
        try:
            save_settings(self.app.settings_path, self.app.settings)
        except OSError as error:
            QMessageBox.warning(self, 'Не удалось запомнить режим', str(error))
        self.configure()

    def menu(self):
        menu = QMenu(self)
        actions: list[tuple[str, Callable]] = [('Заполнить выделение', self.fill),
                                              ('Отменить ввод', self.undo), ('Повторить ввод', self.redo)]
        if self.mode == LIST:
            actions += [('Добавить по классу', lambda: self.tabs.setCurrentIndex(CLASS)),
                        ('Удалить запись', self.remove), ('Вернуть исходную запись', self.revert)]
        if self.mode in (CLASS, TEMPLATE):
            actions += [('Разделить на группы', self.split), ('Удалить запись', self.remove),
                        ('Копировать в классы', self.copy_to)]
        if self.mode == CLASS:
            actions.append(('Сохранить как шаблон', partial(self.new_plan, True)))
        if self.mode == TEMPLATE:
            actions.append(('Новый шаблон', partial(self.new_plan, False)))
        actions.append(('Сбросить правки нагрузки', self.reset))
        for name, fn in actions:
            menu.addAction(name).triggered.connect(lambda checked=False, action=fn: action())
        menu.exec(self.action_button.mapToGlobal(self.action_button.rect().bottomLeft()))
        menu.deleteLater()

    def fill(self):
        if not self.grid.selectedIndexes():
            return
        value, ok = QInputDialog.getText(self, 'Заполнить выделение', 'Значение для выбранных ячеек')
        if ok:
            self.grid.fill(value)

    def reset(self):
        if confirm(self, 'Сброс', 'Вернуть действующую нагрузку? Шаблоны останутся.', [], 'Сбросить'):
            before = self.draft.dump()
            self.draft.changes.clear()
            self.record(before)
            self.refresh()

    def revert(self):
        before = self.draft.dump()
        self.draft.changes.pop(self.grid.keys.get(self.grid.currentRow()), None)
        self.record(before)
        self.refresh()

    def remove(self):
        key = self.grid.keys.get(self.grid.currentRow())
        if key is None:
            return
        d = self.draft
        before = d.dump()
        if self.mode == TEMPLATE:
            plan = d.templates[self.grid.scope]
            plan[:] = [row for row in plan if tuple(row[:2]) != key[1:]]
        elif key in d.rows():
            d.put(key, None)
        self.record(before)
        self.refresh()

    def split(self):
        key = self.grid.keys.get(self.grid.currentRow())
        if not key or key[2] or any(k[:2] == key[:2] and k[2] for k in self.grid.keys.values()):
            QMessageBox.information(self, 'Группы', 'Выберите строку целого класса.')
            return
        n, ok = QInputDialog.getInt(self, 'Разделить на группы', 'Количество групп', 2, 2, 3)
        if not ok:
            return
        d = self.draft
        before = d.dump()
        c, s, _ = key
        if self.mode == TEMPLATE:
            plan = d.templates[self.grid.scope]
            h = self.grid.entry(self.grid.currentRow(), 0).text()
            plan[:] = [row for row in plan if row[0] != s] + [[s, i, h] for i in range(1, n + 1)]
        else:
            hours = d.rows().get(key, [None, ''])[1]
            d.put(key, None)
            for group in range(1, n + 1):
                d.put((c, s, group), [None, hours])
        self.grid.collapsed.discard((c, s))
        self.record(before)
        self.refresh()

    def new_plan(self, from_class):
        name, ok = QInputDialog.getText(self, 'Шаблон', 'Название')
        name = name.strip()
        if not ok or not name:
            return
        if name in self.draft.templates:
            QMessageBox.warning(self, 'Шаблон', 'Такое название уже есть.')
            return
        before = self.draft.dump()
        self.draft.templates[name] = [[s, g, h] for (c, s, g), (_, h) in self.draft.rows().items()
                                      if from_class and c == self.grid.scope]
        self.record(before)
        if not from_class:
            self.configure(name)

    def describe(self, key, value):
        c, s, g = key
        d = self.draft
        prefix = f'{d.classes.get(c, c)} · {d.subjects.get(s, s)}' + (f' · гр. {g}' if g else '')
        if value is None:
            return prefix + ': удалить вместе с уроками'
        return f"{prefix}: {d.teachers.get(value[0], 'без учителя')}, {value[1] or '—'} ч/нед."

    def copy_to(self):
        d, scope = self.draft, self.grid.scope
        if scope is None:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle('Копировать в классы')
        layout = QVBoxLayout(dialog)
        targets = QListWidget()
        layout.addWidget(targets)
        items = {}
        for c, name in d.classes.items():
            if self.mode == TEMPLATE or c != scope:
                items[c] = QListWidgetItem(name, targets)
                items[c].setCheckState(Qt.CheckState.Unchecked)
        teachers = QCheckBox('Перенести учителей')
        if self.mode == CLASS:
            layout.addWidget(teachers)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        if not dialog.exec():
            return
        rows = d.rows()
        source = [(s, g, t, h) for (c, s, g), (t, h) in rows.items() if c == scope]
        if self.mode == TEMPLATE:
            source = [(s, g, None, h) for s, g, h in d.templates[scope]]
        changes = {}
        for c, item in items.items():
            if item.checkState() == Qt.CheckState.Checked:
                for s, g, t, h in source:
                    key = c, s, g
                    old_t, old_h = rows.get(key, [None, ''])
                    changes[key] = [t if teachers.isChecked() and t else old_t, h or old_h]
        details = [self.describe(k, v) for k, v in changes.items()]
        if changes and confirm(self, 'Копирование', f'Записей: {len(changes)}. Совпадающие поля будут заменены.',
                               details, 'В черновик'):
            before = d.dump()
            for key, row in changes.items():
                d.put(key, row)
            self.record(before)
            self.refresh()

    def apply(self):
        if not self.save():
            return
        d = self.draft
        ready, slots = d.preview()
        if not ready:
            QMessageBox.information(self, 'Нагрузка', 'Нет готовых изменений. Проверьте записи в списке.')
            return
        counts = Counter()
        details = []
        for key in sorted(ready):
            base, row = d.changes[key]
            if not base:
                counts['Новых'] += 1
            elif not row:
                counts['Удалений'] += 1
            else:
                counts['Замена учителя'] += int(base[0] != row[0])
                counts['Изменение часов'] += int(base[1] != row[1])
            details.append(self.describe(key, row))
        for key, version, week, day, slot in slots:
            details.append(f'{version}, нед. {week}, день {day}, урок {slot} · ' + self.describe(key, d.changes[key][1]))
        text = '\n'.join(f'{name}: {n}' for name, n in counts.items() if n)
        text += f'\nЗатронуто уроков во всех вариантах: {len(slots)}\nОстанется в черновике: {len(d.changes) - len(ready)}'
        if counts['Удалений']:
            text += '\nУроки удаляемых назначений будут сняты с расписания.'
        if confirm(self, 'Применить к расписанию', text, details, 'Применить изменения'):
            try:
                self.app.mutate('Нагрузка применена', lambda: d.apply(ready))
            except (sqlite3.Error, StaleDraft, OSError) as error:
                QMessageBox.warning(self, 'Не удалось применить', str(error))
