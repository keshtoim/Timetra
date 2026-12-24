from collections import defaultdict

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QKeySequence
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QStyledItemDelegate,
    QTableWidget,
    QTableWidgetItem,
)

from timetra.services.workload import lessons, weekly

from .theme import colors

LIST, CLASS, TEACHER, MATRIX, TEMPLATE = range(5)
MODES = ['Список', 'По классам', 'По учителям', 'Матрица', 'Шаблоны']


class TeacherDelegate(QStyledItemDelegate):
    def createEditor(self, parent, option, index):
        grid = self.parent()
        assert isinstance(grid, LoadGrid)
        if grid.fields.get((index.row(), index.column()), (None, None))[1] != 'teacher':
            return super().createEditor(parent, option, index)
        combo = QComboBox(parent)
        combo.setEditable(True)
        combo.addItems(['', *grid.draft.teachers.values()])
        combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        if completer := combo.completer():
            completer.setFilterMode(Qt.MatchFlag.MatchContains)
        return combo

    def setEditorData(self, editor, index):
        if isinstance(editor, QComboBox):
            editor.setCurrentText(index.data())
        else:
            super().setEditorData(editor, index)

    def setModelData(self, editor, model, index):
        if isinstance(editor, QComboBox):
            model.setData(index, editor.currentText())
        else:
            super().setModelData(editor, model, index)


class LoadGrid(QTableWidget):
    edited = Signal(str)

    def __init__(self, draft):
        super().__init__()
        self.draft = draft
        self.placed = {}
        self.fields = {}
        self.collapsed = set()
        self.setItemDelegate(TeacherDelegate(self))
        self.setSelectionMode(self.SelectionMode.ExtendedSelection)
        self.setHorizontalScrollMode(self.ScrollMode.ScrollPerPixel)
        self.verticalHeader().setDefaultSectionSize(36)
        self.verticalHeader().sectionClicked.connect(self.toggle)
        self.itemChanged.connect(lambda item: self.change([(item.row(), item.column(), item.text())]))
        self.drag = None

    def toggle(self, row):
        if self.mode in (CLASS, TEMPLATE) and row in self.parents:
            self.collapsed.symmetric_difference_update({self.parents[row]})
            self.populate(*self.args)

    def populate(self, mode, scope, by_teacher=False, classes=(), status=0):
        self.args = mode, scope, by_teacher, classes, status
        self.mode, self.scope = mode, scope
        self.blockSignals(True)
        self.clear()
        self.setRowCount(0)
        self.fields.clear()
        self.parents = {}
        self.keys = {}
        d = self.draft
        rows = d.rows()
        if mode == TEMPLATE:
            rows = {(None, s, g): [None, h] for s, g, h in d.templates.get(scope, [])}
        groups = defaultdict(list)
        for c, s, g in rows:
            groups[c, s].append(g)
        if mode in (LIST, CLASS, TEMPLATE):
            self.headers(['Часов в неделю'] if mode == TEMPLATE else ['Учитель', 'Часов в неделю', 'За 2 недели', 'Состояние'])
            if mode == LIST:
                errors = d.problems()
                keys = sorted(set(rows) | set(d.changes))
                for key in keys:
                    c, s, g = key
                    if scope and c != scope:
                        continue
                    if status and not [True, key in d.changes, key in errors, errors.get(key) == 'Без учителя',
                                       errors.get(key) == 'Без часов'][status]:
                        continue
                    name = f'{d.classes.get(c, c)} · {d.subjects.get(s, s)}' + (f' · гр. {g}' if g else '')
                    self.line(name, key, rows)
            elif scope is not None:
                c = scope if mode == CLASS else None
                for s, name in d.subjects.items():
                    numbers = sorted(groups[c, s] or [0])
                    if numbers != [0]:
                        closed = (c, s) in self.collapsed
                        self.parents[self.rowCount()] = (c, s)
                        parent = self.append(('▸ ' if closed else '▾ ') + name)
                        for col in range(self.columnCount()):
                            self.cell(parent, col, '')
                        if closed:
                            continue
                    for g in numbers:
                        self.line(f'    Группа {g}' if g else name, (c, s, g), rows)
        else:
            columns = list(d.subjects if mode == TEACHER else classes)
            names = d.subjects if mode == TEACHER else d.classes
            self.headers([names[i] for i in columns])
            for ident, title in (d.classes if mode == TEACHER else d.subjects).items():
                pairs = [(ident, i) if mode == TEACHER else (i, ident) for i in columns]
                for g in sorted({g for pair in pairs for g in (groups[pair] or [0])}):
                    r = self.append(title + (f' · гр. {g}' if g else ''))
                    for col, pair in enumerate(pairs):
                        key = (*pair, g)
                        if g not in (groups[pair] or [0]):
                            self.cell(r, col, '—')
                            continue
                        t, h = rows.get(key, [None, ''])
                        if mode == TEACHER and (not scope or t and t != scope):
                            self.cell(r, col, d.teachers.get(t, '—'))
                        elif mode == MATRIX and by_teacher:
                            self.cell(r, col, d.teachers.get(t, str(t or '')), key, 'teacher')
                        else:
                            self.cell(r, col, h, key, 'hours')
        self.decorate()
        self.resizeColumnsToContents()
        for col in range(self.columnCount()):
            self.setColumnWidth(col, max(125, min(320, self.columnWidth(col) + 16)))
        self.horizontalHeader().setStretchLastSection(mode in (LIST, CLASS, TEMPLATE))
        self.blockSignals(False)

    def headers(self, names):
        self.setColumnCount(len(names))
        self.setHorizontalHeaderLabels(names)

    def append(self, label):
        r = self.rowCount()
        self.insertRow(r)
        self.setVerticalHeaderItem(r, QTableWidgetItem(label))
        return r

    def line(self, label, key, rows):
        r = self.append(label)
        self.keys[r] = key
        teacher, hours = rows.get(key, [None, ''])
        if self.mode == TEMPLATE:
            self.cell(r, 0, hours, key, 'hours')
        elif self.mode == LIST and key not in rows:
            self.cell(r, 3, 'К удалению')
        else:
            self.cell(r, 0, self.draft.teachers.get(teacher, str(teacher or '')), key, 'teacher')
            self.cell(r, 1, hours, key, 'hours')
            self.cell(r, 2, '')
            self.cell(r, 3, '')

    def cell(self, row, col, text, key=None, field=None):
        item = QTableWidgetItem(text)
        if field:
            self.fields[row, col] = key, field
        else:
            item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
        self.setItem(row, col, item)

    def entry(self, row, col):
        item = self.item(row, col)
        assert item is not None
        return item

    def decorate(self):
        d = self.draft
        errors, rows = d.problems(), d.rows()
        for (r, col), (key, field) in self.fields.items():
            item = self.entry(r, col)
            problem = errors.get(key, '')
            if self.mode == TEMPLATE:
                problem = 'Шаг 0,5' if item.text() and not lessons(item.text()) else ''
            old = d.live.get(key)
            hint = 'Было: ' + (d.teachers.get(old[0], '') + ', ' + old[1] if old else 'нет')
            item.setToolTip('\n'.join(filter(None, [problem, hint if key in d.changes else ''])))
            tone = 'warn_soft' if problem else 'accent_soft' if key in d.changes else None
            item.setData(Qt.ItemDataRole.BackgroundRole, QColor(colors[tone]) if tone else None)
            if self.mode in (CLASS, LIST) and field == 'hours':
                placed = self.placed.get(key, 0)
                total = lessons(rows.get(key, [None, ''])[1])
                self.entry(r, 2).setText(f'{placed} из {total}' if key in rows else '')
                self.entry(r, 3).setText(problem or ('Изменено' if key in d.changes else ''))

    def change(self, entries):
        d = self.draft
        before = d.dump()
        rows = d.rows()
        teachers = {name: i for i, name in d.teachers.items()}
        plan = {(s, g): h for s, g, h in d.templates.get(self.scope, [])}
        self.blockSignals(True)
        for r, col, text in entries:
            if (r, col) not in self.fields:
                continue
            key, field = self.fields[r, col]
            text = text.strip()
            self.entry(r, col).setText(text)
            if self.mode == TEMPLATE:
                if text or key[2]:
                    plan[key[1:]] = text
                else:
                    plan.pop(key[1:], None)
                continue
            teacher, hours = rows.get(key, [None, ''])
            if field == 'teacher':
                teacher = teachers.get(text, text or None)
            else:
                hours = text
                if self.mode == TEACHER and text:
                    teacher = self.scope
            rows[key] = [teacher, hours]
            if teacher or hours or key in d.live or key[2]:
                d.put(key, rows[key])
            else:
                d.put(key, None)
        if self.mode == TEMPLATE and self.scope:
            d.templates[self.scope] = [[s, g, h] for (s, g), h in plan.items()]
        self.decorate()
        self.blockSignals(False)
        if d.dump() != before:
            self.edited.emit(before)

    def total(self):
        totals = defaultdict(int)
        for (c, s, g), (teacher, h) in self.draft.rows().items():
            if self.mode == CLASS and c == self.scope:
                totals[s] = max(totals[s], lessons(h))
            elif self.mode == TEACHER and teacher == self.scope:
                totals[c, s, g] = lessons(h)
        return weekly(sum(totals.values())) or '0'

    def fill(self, value):
        self.change([(i.row(), i.column(), value) for i in self.selectedIndexes()])

    def mousePressEvent(self, event):
        item = self.itemAt(event.position().toPoint())
        if item and event.modifiers() & Qt.KeyboardModifier.AltModifier:
            self.drag = item.text()
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event)
        if self.drag is not None:
            self.fill(self.drag)
            self.drag = None

    def keyPressEvent(self, event):
        clip = QApplication.clipboard()
        if event.matches(QKeySequence.StandardKey.Copy) and self.selectedRanges():
            area = self.selectedRanges()[0]
            clip.setText('\n'.join('\t'.join(self.entry(r, c).text() if self.item(r, c) else ''
                         for c in range(area.leftColumn(), area.rightColumn() + 1))
                         for r in range(area.topRow(), area.bottomRow() + 1)))
        elif event.matches(QKeySequence.StandardKey.Paste) and self.currentRow() >= 0:
            self.change([(self.currentRow() + i, self.currentColumn() + j, value)
                         for i, line in enumerate(clip.text().splitlines()) for j, value in enumerate(line.split('\t'))])
        elif event.key() == Qt.Key.Key_Delete:
            self.fill('')
        elif event.key() in (Qt.Key.Key_Enter, Qt.Key.Key_Return) and self.currentItem():
            self.editItem(self.currentItem())
        else:
            super().keyPressEvent(event)
