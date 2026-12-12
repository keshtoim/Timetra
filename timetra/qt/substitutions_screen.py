import datetime
from abc import abstractmethod
from dataclasses import dataclass, field
from pathlib import Path

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from timetra.io.tables import TableError, write_table
from timetra.services.substitutions import (
    DATE_FORMAT,
    EXPORT_HEAD,
    SUNDAY,
    check_extra,
    check_substitution,
    day_lessons,
    describe_change,
    export_rows,
    free_teacher_ids,
    parse_date,
    week_for_date,
)

from .combo import ComboBox
from .row_outline import Table
from .theme import colors as c

ODD, EVEN = 1, 2
ONE_DAY = datetime.timedelta(days=1)
WEEK_HINT = "Если неделя определилась неверно, нажмите правильную: программа запомнит"


@dataclass
class SubstitutionsState:
    date: datetime.date = field(default_factory=datetime.date.today)
    teacher_id: int | None = None
    class_id: int | None = None
    only_changed: bool = False


def slot_items(repo, shift_id):
    return [
        (s["id"], f"{s['number']} урок" + (f" ({s['starts_at']})" if s["starts_at"] else ""))
        for s in repo.slots(shift_id)
    ]


def _button(layout, text, action, kind=None, tip="", enabled=True):
    button = QPushButton(text)
    if kind:
        button.setProperty("kind", kind)
    button.setEnabled(enabled)
    button.setToolTip(tip)
    button.clicked.connect(action)
    layout.addWidget(button)
    return button


def _segments(layout, options, current, action, hint=""):
    group = QButtonGroup(layout)
    for value, text in options:
        button = _button(layout, text, lambda checked, v=value: action(v), tip=hint)
        group.addButton(button)
        button.setCheckable(True)
        button.setChecked(value == current)


class DateBar(QWidget):
    """Общая дата для экрана замен и вкладки «На дату»."""

    def __init__(self, app):
        super().__init__()
        self.app = app
        date = self.current()
        line = QHBoxLayout(self)
        line.setContentsMargins(0, 0, 0, 0)
        line.addWidget(_label("Дата"))
        _button(
            line,
            "Назад",
            lambda: self.set_date(self.current() - ONE_DAY),
            tip="Предыдущий день",
            enabled=date > datetime.date.min,
        )
        self.entry = QLineEdit(date.strftime(DATE_FORMAT))
        self.entry.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.entry.setFixedWidth(self.entry.fontMetrics().horizontalAdvance("00.00.0000") + 32)
        self.entry.editingFinished.connect(self.apply_entered)
        line.addWidget(self.entry)
        _button(
            line,
            "Вперёд",
            lambda: self.set_date(self.current() + ONE_DAY),
            tip="Следующий день",
            enabled=date < datetime.date.max,
        )
        _button(line, "Сегодня", lambda: self.set_date(datetime.date.today()))
        days = {d["id"]: d["name"] for d in app.repo.weekdays()}
        line.addWidget(QLabel(days.get(date.isoweekday(), "Воскресенье")))
        line.addWidget(_label("Неделя"))
        week = week_for_date(date, app.settings.week_offset)
        _segments(line, [(ODD, "Нечётная"), (EVEN, "Чётная")], week, self.set_week, WEEK_HINT)
        line.addStretch()

    def current(self):
        return self.app.substitutions_state.date

    def set_date(self, date):
        self.app.substitutions_state.date = date
        self.app.refresh()

    def apply_entered(self):
        date = parse_date(self.entry.text())
        if date is None:
            self.entry.setText(self.current().strftime(DATE_FORMAT))
            self.app.toast("Укажите дату так: 02.11.2026")
        elif date != self.current():
            self.set_date(date)

    def set_week(self, week):
        settings = self.app.settings
        if week == week_for_date(self.current(), settings.week_offset):
            return
        settings.week_offset = 1 - settings.week_offset
        self.app.settings_changed(rebuild=False)
        self.app.refresh()
        self.app.toast("Запомнил: чётность недель переключена для всех дат")


class _Select(ComboBox):
    def __init__(self, items, value, action):
        super().__init__()
        self.populate(items, value)
        self.currentIndexChanged.connect(lambda: action(self.value()))

    def populate(self, items, value=None):
        with QSignalBlocker(self):
            self.clear()
            for key, text in items:
                self.addItem(text, key)
            self.set_value(value)

    def set_value(self, value):
        self.setCurrentIndex(max(0, self.findData(value)))

    def value(self):
        return self.currentData()


def _label(text, name="muted"):
    label = QLabel(text)
    label.setObjectName(name)
    label.setTextFormat(Qt.TextFormat.PlainText)
    return label


class SubstitutionsScreen(QWidget):
    def __init__(self, app):
        super().__init__()
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(0, 0, 0, 0)
        self.app = app
        self.repo = app.repo
        self.state = app.substitutions_state
        # замены относятся к настоящему расписанию, а не к черновику, открытому на другом экране
        self.version = self.repo.active_version_id()
        self.rows = day_lessons(self.repo, self.version, self.state.date, app.settings.week_offset)
        self._build_head()
        self._build_tools()
        self._build_table()

    def _build_head(self):
        row = QHBoxLayout()
        self.body.addLayout(row)
        titles = QVBoxLayout()
        row.addLayout(titles, 1)
        titles.addWidget(_label("Замены", "title"))
        version = next(v["name"] for v in self.repo.versions() if v["id"] == self.version)
        caption = _label(f"Изменения только на выбранный день. Основа — действующий вариант «{version}».")
        caption.setWordWrap(True)
        titles.addWidget(caption)
        _button(
            row,
            "Отменить",
            self.app.undo,
            enabled=bool(self.app.undo_stack),
            tip="Вернуть как было до последнего изменения",
        )
        _button(
            row,
            "Сохранить замены в файл",
            self.save_file,
            enabled=any(r["substitution_id"] for r in self.rows),
            tip="Файл Excel со всеми заменами этого дня, например для печати",
        )
        _button(
            row,
            "Добавить урок",
            lambda: ExtraLessonDialog(self.app),
            "primary",
            "Дополнительный урок только на этот день, которого нет в расписании",
            enabled=self.state.date.isoweekday() != SUNDAY,
        )

    def _build_tools(self):
        s = self.state
        panel = QFrame()
        panel.setObjectName("panel")
        box = QVBoxLayout(panel)
        self.body.addWidget(panel)
        self.date_bar = DateBar(self.app)
        box.addWidget(self.date_bar)
        line = QHBoxLayout()
        box.addLayout(line)
        line.addWidget(_label("Учитель"))
        teachers = [(None, "Все учителя"), *[(t["id"], t["short"]) for t in self.repo.teachers()]]
        self.teacher = _Select(teachers, s.teacher_id, lambda v: self._set("teacher_id", v))
        self.teacher.setToolTip("Заболел учитель? Выберите его и увидите все уроки, которые нужно заменить")
        self.teacher.setMinimumContentsLength(18)
        line.addWidget(self.teacher)
        line.addWidget(_label("Класс"))
        classes = [(None, "Все классы"), *[(x["id"], x["name"]) for x in self.repo.classes()]]
        self.cls = _Select(classes, s.class_id, lambda v: self._set("class_id", v))
        line.addWidget(self.cls)
        _segments(
            line,
            [(False, "Все уроки"), (True, "Только замены")],
            s.only_changed,
            lambda v: self._set("only_changed", v),
        )
        line.addStretch()

    def _set(self, name, value):
        setattr(self.state, name, value)
        self.app.refresh()

    def _visible_rows(self):
        s = self.state
        result = []
        for row in self.rows:
            if s.teacher_id and s.teacher_id not in (row["base_teacher_id"], row["eff_teacher_id"]):
                continue
            if s.class_id and row["class_id"] != s.class_id:
                continue
            if s.only_changed and not row["substitution_id"]:
                continue
            result.append(row)
        return result

    def _build_table(self):
        selection = self.app.table_selection("substitutions")
        self.visible = self._visible_rows()
        if not self.visible:
            selection.key = None
            text = (
                "Нет уроков под выбранные условия." if self.rows else "В этот день в действующем варианте нет уроков."
            )
            if self.state.date.isoweekday() == SUNDAY:
                text = "Воскресенье: уроков нет."
            self.body.addWidget(_label(text))
            self.body.addStretch()
            return
        columns = ["Класс", "Урок", "Предмет", "Учитель", "Кабинет", "Замена", ""]
        table = self.table = Table(len(self.visible), len(columns))
        self.body.addWidget(table, 1)
        table.setHorizontalHeaderLabels(columns)
        table.verticalHeader().hide()
        table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        header = table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(5, QHeaderView.ResizeMode.Stretch)
        keys = []
        for index, row in enumerate(self.visible):
            keys.append((self.state.date, row["lesson_id"], row["extra_id"]))
            self._table_row(index, row)
        table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        if selection.key in keys:
            table.selectRow(keys.index(selection.key))
        else:
            selection.key = None

        def remember():
            selected = table.selectionModel().selectedRows()
            selection.key = keys[selected[0].row()] if selected else None

        table.itemSelectionChanged.connect(remember)

    def _table_row(self, index, row):
        group = f" (гр. {row['subgroup']})" if row["subgroup"] else ""
        change = describe_change(row)
        if row["note"]:
            change = f"{change} ({row['note']})" if change else row["note"]
        cells = [
            row["class_name"],
            row["lesson_number"],
            row["base_subject"] + group,
            row["base_teacher"],
            row["base_room"],
            change,
        ]
        for col, text in enumerate(cells):
            item = QTableWidgetItem(str(text or "—"))
            if col == 5 and change:
                kind = "conflict" if row["is_cancelled"] else "warn"
                item.setForeground(QColor(c[kind]))
                item.setBackground(QColor(c[kind + "_soft"]))
                item.setToolTip(change)
            self.table.setItem(index, col, item)
        action = QPushButton("Заменить")
        action.clicked.connect(lambda: self.edit(index))
        self.table.setCellWidget(index, 6, action)

    def edit(self, index):
        self.table.selectRow(index)
        return open_day_dialog(self.app, self.visible[index])

    def save_file(self):
        date = self.state.date.strftime(DATE_FORMAT)
        path, _ = QFileDialog.getSaveFileName(self, "Куда сохранить замены", f"Замены {date}.xlsx", "Excel (*.xlsx)")
        if path:
            self.write_file(Path(path) if Path(path).suffix else Path(path + ".xlsx"))

    def write_file(self, path: Path):
        try:
            write_table(path, EXPORT_HEAD, export_rows(self.rows))
        except TableError as error:
            QMessageBox.warning(self, "Не удалось сохранить", str(error))
            return
        self.app.toast(f"Файл сохранён: {path.name}")


def open_day_dialog(app, row):
    return ExtraLessonDialog(app, row) if row["extra_id"] else SubstitutionDialog(app, row)


class _DayDialog(QDialog):
    @abstractmethod
    def update_notes(self): ...

    @abstractmethod
    def save(self): ...

    @abstractmethod
    def remove(self): ...

    def __init__(self, app, title):
        super().__init__(app)
        self.app = app
        self.repo = app.repo
        self.date = app.substitutions_state.date
        self.offset = app.settings.week_offset
        self.version = app.repo.active_version_id()
        self.setWindowTitle(title)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.outer = QVBoxLayout(self)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        content = QWidget()
        self.body = QVBoxLayout(content)
        self.body.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.body.setContentsMargins(0, 0, 0, 0)
        scroll.setWidget(content)
        self.outer.addWidget(scroll)

    def _select(self, title, items, value, action=None):
        self.body.addWidget(_label(title))
        widget = _Select(items, value, action or (lambda _: self.update_notes()))
        self.body.addWidget(widget)
        return widget

    def _finish(self, value, remove_text=None):
        self.body.addWidget(_label("Примечание"))
        self.note = QLineEdit(value or "")
        self.body.addWidget(self.note)
        self.notes = QVBoxLayout()
        self.body.addLayout(self.notes)
        buttons = QHBoxLayout()
        self.outer.addLayout(buttons)
        if remove_text:
            _button(buttons, remove_text, self.remove, "danger")
        buttons.addStretch()
        _button(buttons, "Отмена", self.reject)
        _button(buttons, "Сохранить", self.save, "primary").setDefault(True)
        self.update_notes()
        self.resize(500, min(self.body.sizeHint().height() + 100, self.screen().availableGeometry().height() - 80))
        self.open()

    def _clear_notes(self):
        while item := self.notes.takeAt(0):
            if widget := item.widget():
                widget.hide()
                widget.deleteLater()

    def _message(self, text, kind):
        label = _label(text, "message")
        label.setWordWrap(True)
        label.setStyleSheet(f"color:{c[kind]}; background:{c[kind + '_soft']}; padding:6px; border-radius:5px;")
        self.notes.addWidget(label)

    def _show_result(self, result):
        self._clear_notes()
        if result.room_busy:
            self._message(result.room_busy, "conflict")
        for text in dict.fromkeys(result.warnings):
            self._message(text, "warn")
        if not result.room_busy and not result.warnings:
            self._message("Накладок нет", "ok")


class SubstitutionDialog(_DayDialog):
    def __init__(self, app, row):
        super().__init__(app, "Замена урока")
        self.row = row
        group = f" (гр. {row['subgroup']})" if row["subgroup"] else ""
        text = f"{self.date.strftime(DATE_FORMAT)}, {row['class_name']}. По расписанию: {row['lesson_number']} урок, {row['base_subject']}{group}, {row['base_teacher']}"
        caption = _label(text)
        caption.setWordWrap(True)
        self.body.addWidget(caption)
        free = free_teacher_ids(self.repo, self.version, self.date, self.offset, row)
        teachers = sorted(self.repo.teachers(), key=lambda t: (t["id"] not in free, t["short"]))
        self.teacher = self._select(
            "Кто ведёт",
            [(t["id"], f"{t['short']}{'' if t['id'] in free else ' (занят)'}") for t in teachers],
            row["eff_teacher_id"],
        )
        self.subject = self._select(
            "Предмет", [(s["id"], s["name"]) for s in self.repo.subjects()], row["eff_subject_id"]
        )
        self.slot = self._select(
            "Какой урок (перенос на этот день)", slot_items(self.repo, row["shift_id"]), row["eff_slot_id"]
        )
        self.room = self._select(
            "Кабинет",
            [(None, "Без кабинета"), *[(r["id"], f"{r['number']} ({r['type_name']})") for r in self.repo.rooms()]],
            row["eff_room_id"],
        )
        self.cancelled = QCheckBox("Урока не будет")
        self.cancelled.setChecked(bool(row["is_cancelled"]))
        self.cancelled.toggled.connect(self.update_notes)
        self.body.addWidget(self.cancelled)
        self._finish(row["note"], "Убрать замену" if row["substitution_id"] else None)

    def _check(self):
        return check_substitution(
            self.repo,
            self.version,
            self.date,
            self.offset,
            self.row,
            self.teacher.value(),
            self.subject.value(),
            self.room.value(),
            self.slot.value(),
        )

    def update_notes(self):
        if self.cancelled.isChecked():
            self._clear_notes()
            self._message("В этот день урок будет отменён, кабинет и учитель освободятся.", "accent")
            return
        self._show_result(self._check())

    def save(self):
        row = self.row
        cancelled = self.cancelled.isChecked()
        if not cancelled and self._check().room_busy:
            self.update_notes()
            return
        teacher, subject, room, slot = self.teacher.value(), self.subject.value(), self.room.value(), self.slot.value()
        # в таблице только отличия: если потом поправят расписание, остальное подтянется само
        new_teacher = teacher if teacher != row["base_teacher_id"] else None
        new_subject = subject if subject != row["base_subject_id"] else None
        new_room = room if room != row["base_room_id"] else None
        new_slot = slot if slot != row["lesson_slot_id"] else None
        text = self.note.text().strip()
        lesson, date, app, repo = row["lesson_id"], self.date.isoformat(), self.app, self.repo
        self.accept()
        if not (new_teacher or new_subject or new_room or new_slot or cancelled or text):
            if row["substitution_id"]:
                app.mutate("Замена убрана", lambda: repo.delete_substitution(lesson, date))
            return
        app.mutate(
            "Замена сохранена",
            lambda: repo.save_substitution(lesson, date, new_teacher, new_subject, new_room, cancelled, text, new_slot),
        )

    def remove(self):
        lesson, date, app, repo = self.row["lesson_id"], self.date.isoformat(), self.app, self.repo
        self.accept()
        app.mutate("Замена убрана", lambda: repo.delete_substitution(lesson, date))


class ExtraLessonDialog(_DayDialog):
    def __init__(self, app, row=None, class_id=None, slot_id=None):
        super().__init__(app, "Изменить дополнительный урок" if row else "Дополнительный урок")
        self.row = row
        classes, subjects, teachers = app.repo.classes(), app.repo.subjects(), app.repo.teachers()
        missing = [n for n, items in (("классы", classes), ("предметы", subjects), ("учителей", teachers)) if not items]
        if missing:
            QMessageBox.information(
                app, "Сначала заполните справочники", f"В разделе «Справочники» добавьте: {', '.join(missing)}."
            )
            self.deleteLater()
            return
        self.body.addWidget(_label(f"Только на {self.date.strftime(DATE_FORMAT)}, в расписание не попадёт."))
        self.classes = {x["id"]: x for x in classes}
        current_class = row["class_id"] if row else class_id or classes[0]["id"]
        self.cls = self._select("Класс", [(x["id"], x["name"]) for x in classes], current_class, self._class_changed)
        self.group = self._select(
            "Кто учится",
            [(0, "Весь класс"), (1, "Группа 1"), (2, "Группа 2"), (3, "Группа 3")],
            row["subgroup"] if row else 0,
        )
        self.subject = self._select("Предмет", [(s["id"], s["name"]) for s in subjects], row and row["eff_subject_id"])
        self.teacher = self._select(
            "Кто ведёт", [(t["id"], t["short"]) for t in teachers], row and row["eff_teacher_id"]
        )
        self.slot = self._select(
            "Какой урок",
            slot_items(self.repo, self.classes[current_class]["shift_id"]),
            row["eff_slot_id"] if row else slot_id,
        )
        self.room = self._select(
            "Кабинет",
            [(None, "Выбрать позже"), *[(r["id"], f"{r['number']} ({r['type_name']})") for r in self.repo.rooms()]],
            row["eff_room_id"] if row else None,
        )
        self._finish(row["note"] if row else "", "Удалить урок" if row else None)

    def _class_changed(self, class_id):
        # в другой смене другие номера уроков
        items = slot_items(self.repo, self.classes[class_id]["shift_id"])
        self.slot.populate(items)
        self.update_notes()

    def _check(self):
        return check_extra(
            self.repo,
            self.version,
            self.date,
            self.offset,
            self.cls.value(),
            self.group.value(),
            self.slot.value(),
            self.teacher.value(),
            self.subject.value(),
            self.room.value(),
            self.row,
        )

    def update_notes(self):
        if self.slot.value() is None:
            self._clear_notes()
            self._message("В этой смене нет уроков.", "warn")
            return
        self._show_result(self._check())

    def save(self):
        if self.slot.value() is None:
            return
        if self._check().room_busy:
            self.update_notes()
            return
        extra_id = self.row["extra_id"] if self.row else None
        week = week_for_date(self.date, self.offset)
        values = (
            extra_id,
            self.version,
            self.date.isoformat(),
            week,
            self.slot.value(),
            self.cls.value(),
            self.group.value(),
            self.subject.value(),
            self.teacher.value(),
            self.room.value(),
            self.note.text().strip(),
        )
        app, repo = self.app, self.repo
        self.accept()
        app.mutate("Урок сохранён" if extra_id else "Дополнительный урок добавлен", lambda: repo.save_extra(*values))

    def remove(self):
        if self.row is None:
            return
        extra_id, app, repo = self.row["extra_id"], self.app, self.repo
        self.accept()
        app.mutate("Дополнительный урок удалён", lambda: repo.delete_extra(extra_id))
