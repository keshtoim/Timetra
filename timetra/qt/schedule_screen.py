from dataclasses import dataclass, field

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QIcon, QPainter, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from timetra.services.autoplace import PEAK_EVEN, PEAK_TUE_WED, PEAK_WED_THU, auto_place, pick_room
from timetra.services.checks import CONFLICT, WARNING, check_placement, day_score
from timetra.services.substitutions import (
    SUNDAY,
    change_flag,
    check_extra,
    check_substitution,
    day_lessons,
    describe_change,
)

from .dialogs import Dialog, FormDialog, Select, button, caption, info_dialog, status_label
from .schedule_grid import Column, ScheduleGrid
from .substitutions_screen import DateBar, ExtraLessonDialog, open_day_dialog
from .theme import colors as c

ODD, EVEN = 1, 2
MISSING_SHOWN = 5
VIEW_ICONS = {
    "calendar": "\ue787", "day": "\ue8bf", "book": "\ue82d",
    "people": "\ue716", "home": "\ue80f", "replace": "\ue8ee",
}
VIEWS = [
    ("all", "calendar", "Вся школа", "Вся неделя"),
    ("classes", "day", "Один день", "Все классы за день"),
    ("week", "book", "Один класс", "Вся неделя класса"),
    ("teachers", "people", "Учителя", "Уроки по учителям"),
    ("rooms", "home", "Кабинеты", "Занятость кабинетов"),
    ("date", "replace", "На дату", "С заменами на день"),
]


@dataclass
class ScheduleState:
    week: int = ODD
    day: int = 1
    view: str = "all"
    class_id: int | None = None
    shift: int = 1
    pick: int | None = None
    both: bool = True
    flash: set = field(default_factory=set)
    grid_pos: tuple = (0.0, 0.0)
    search_text: str = ""


def _button(text, action, kind=None, tip=""):
    widget = button(text, lambda: action(), kind)
    widget.setCursor(Qt.CursorShape.PointingHandCursor)
    widget.setToolTip(tip)
    return widget


def _label(text, tone="muted", wrap=False):
    label = caption(text, tone)
    label.setWordWrap(wrap)
    return label


def _row(layout):
    row = QHBoxLayout()
    row.setSpacing(7)
    layout.addLayout(row)
    return row


class _Select(Select):
    def __init__(self, choices, current, changed=None):
        super().__init__(choices, current)
        if changed:
            self.currentIndexChanged.connect(lambda: changed(self.currentData()))

    def set_value(self, value):
        self.setCurrentIndex(self.findData(value))


class _WorkloadCard(QPushButton):
    def __init__(self, screen, wl):
        super().__init__()
        self.owner = screen
        self.wl_id = wl["id"]
        self.setCheckable(True)
        self.setChecked(screen.state.pick == self.wl_id)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setStyleSheet(f"""
            QPushButton {{ padding: 0; background: {c['surface']}; color: {c['text']};
                          border: 1px solid {c['border']}; border-radius: 5px; }}
            QPushButton:hover {{ background: {c['hover']}; }}
            QPushButton:checked {{ background: {c['accent_soft']}; border-color: {c['accent']}; }}
        """)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(9, 6, 9, 6)
        layout.setSpacing(2)
        left = screen._left(wl)
        title = _label(f"{wl['subject_name']} × {left}", "text", True)
        title.setStyleSheet(f"color: {c['text']}; font-weight: 600; background: transparent;")
        group = f", гр. {wl['subgroup']}" if wl["subgroup"] else ""
        details = _label(f"{wl['class_name']}{group} · {wl['teacher_short']}", wrap=True)
        for part in (title, details):
            part.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            layout.addWidget(part)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        self.setAccessibleName(f"{title.text()}, {details.text()}")
        self.setToolTip(f"Осталось поставить: {left} за две недели")
        self.clicked.connect(self.pick)
        self.origin = None

    def pick(self):
        state = self.owner.state
        state.pick = None if state.pick == self.wl_id else self.wl_id
        self.owner.app.refresh()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.origin = event.globalPosition().toPoint()
            self.dragging = False
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        pos = event.globalPosition().toPoint()
        if self.origin is not None and (pos - self.origin).manhattanLength() > 6:
            self.dragging = True
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            grid = self.owner.grid_view
            if grid:
                grid.show_drop_target(grid.cell_at_root(pos.x(), pos.y()))
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton or self.origin is None:
            return super().mouseReleaseEvent(event)
        self.origin = None
        if not self.dragging:
            return super().mouseReleaseEvent(event)
        self.setDown(False)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        grid = self.owner.grid_view
        if grid:
            pos = event.globalPosition().toPoint()
            cell = grid.cell_at_root(pos.x(), pos.y())
            grid.show_drop_target(None)
            if cell:
                if grid.split:
                    self.owner.state.week = grid.week_at_root(pos.x())
                self.owner.place(self.wl_id, cell[0], cell[1])


class ScheduleScreen(QWidget):
    def __init__(self, app):
        super().__init__()
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(0, 0, 0, 0)
        self.body.setSpacing(9)
        self.app = app
        self.repo = app.repo
        self.state = app.schedule_state
        self.version = app.version_id
        self.grid_view = None
        self.teacher_names = {t["id"]: t["full_name"] for t in self.repo.teachers()}
        self.workload_by_id = {w["id"]: w for w in self.repo.workload(self.version)}
        if self.state.view == "date" or self.state.pick not in self.workload_by_id:
            self.state.pick = None
        self.problems = app.problems
        self._build_head()
        self._build_tools()
        if self.state.pick:
            self._build_pickbar()
        self._build_work()
        self._update_search()
        self.escape = QShortcut(Qt.Key.Key_Escape, self)
        self.escape.setContext(Qt.ShortcutContext.WindowShortcut)
        self.escape.activated.connect(self.unpick)

    def _build_head(self):
        row = _row(self.body)
        heading = QLabel("Расписание")
        heading.setObjectName("title")
        row.addWidget(heading)
        row.addStretch()
        conflicts = sum(p.severity == CONFLICT for p in self.problems)
        if self.problems:
            text = f"Накладок: {conflicts}" if conflicts else f"Предупреждений: {len(self.problems)}"
            row.addWidget(_button(text, lambda: self.app.go("check"), "danger" if conflicts else None,
                                  "Открыть список ошибок и предупреждений"))
        else:
            row.addWidget(_label("✓  Ошибок нет", "ok"))
        undo = _button("Отменить", self.app.undo, tip="Вернуть как было до последнего изменения")
        undo.setEnabled(bool(self.app.undo_stack))
        row.addWidget(undo)

    def _build_tools(self):
        box = QFrame()
        box.setObjectName("panel")
        self.body.addWidget(box)
        tools = QVBoxLayout(box)
        tools.setContentsMargins(10, 9, 10, 9)
        tools.setSpacing(7)
        first = _row(tools)
        first.addWidget(_label("Вариант"))
        versions = self.repo.versions()
        choices = [(v["id"], v["name"] + (" (действующий)" if v["is_active"] else "")) for v in versions]
        self.version_select = _Select(choices, self.version, self._set_version)
        self.version_select.setMinimumWidth(115)
        self.version_select.setMaximumWidth(315)
        self.version_select.setToolTip("Можно хранить несколько вариантов расписания и сравнивать их")
        first.addWidget(self.version_select, 2)
        first.addWidget(_button("Копия варианта", self._copy_version, tip="Создать копию, чтобы пробовать изменения"))
        if self.version != self.repo.active_version_id():
            first.addWidget(_button("Сделать действующим", self._activate, tip="Этот вариант станет расписанием школы"))
        first.addStretch(1)
        compose = _button("Составить расписание", lambda: ComposeDialog(self), "primary",
                          "Расставить уроки всех классов с учётом баллов сложности")
        robot = QPixmap(48, 48)
        robot.fill(Qt.GlobalColor.transparent)
        with QPainter(robot) as painter:
            font = QFont("Segoe MDL2 Assets")
            font.setPixelSize(44)
            painter.setFont(font)
            painter.setPen(QColor(c["on_accent"]))
            painter.drawText(robot.rect(), Qt.AlignmentFlag.AlignCenter, "\ue99a")
        compose.setIcon(QIcon(robot))
        first.addWidget(compose)
        self.view_tabs = _row(tools)
        self.view_tabs.setSpacing(5)
        for key, icon, title, hint in VIEWS:
            tab = _button(title, lambda v=key: self._set("view", v), tip=hint)
            tab.setCheckable(True)
            tab.setChecked(self.state.view == key)
            tab.setStyleSheet('QPushButton, QPushButton:checked {color: transparent; padding: 0;}')
            tab.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            inner = QHBoxLayout(tab)
            inner.setContentsMargins(5, 5, 5, 5)
            inner.setSpacing(5)
            fg = 'on_accent' if tab.isChecked() else 'text'
            glyph = _label(VIEW_ICONS[icon], fg)
            glyph.setStyleSheet(glyph.styleSheet() + "font: 12pt 'Segoe MDL2 Assets';")
            inner.addWidget(glyph)
            lines = QVBoxLayout()
            lines.setSpacing(1)
            heading = _label(title, fg, True)
            heading.setStyleSheet(heading.styleSheet() + 'font-weight:600;')
            subtitle = _label(hint, fg if tab.isChecked() else 'muted', True)
            subtitle.setStyleSheet(subtitle.styleSheet() + 'font-size: 9pt;')
            for label in (glyph, heading, subtitle):
                label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            lines.addWidget(heading)
            lines.addWidget(subtitle)
            inner.addLayout(lines, 1)
            tab.setMinimumHeight(64)
            self.view_tabs.addWidget(tab, 1)
        self.filter_groups = _row(tools)
        self._filters(_row(self.filter_groups))
        row = _row(tools)
        row.addWidget(QLabel("Поиск по расписанию"))
        self.search = QLineEdit(self.state.search_text)
        self.search.setMaximumWidth(300)
        self.search.setPlaceholderText("Предмет, учитель, класс или кабинет")
        self.search.setToolTip("Совпадения подсвечиваются в сетке")
        row.addWidget(self.search, 2)
        row.addWidget(_button("Очистить", self.search.clear))
        self.search_status = _label("")
        row.addWidget(self.search_status)
        row.addStretch(1)
        self.search.textChanged.connect(self._update_search)

    def _segment(self, row, label, key, choices):
        row.addWidget(_label(label))
        group = QHBoxLayout()
        group.setSpacing(2)
        row.addLayout(group)
        for value, name in choices:
            control = _button(name, lambda v=value: self._set(key, v), tip=name)
            control.setCheckable(True)
            control.setChecked(getattr(self.state, key) == value)
            control.setStyleSheet(f"""
                QPushButton {{ padding: 4px 6px; border: 0; color: {c['muted']}; background: {c['bg']}; }}
                QPushButton:hover {{ background: {c['hover']}; }}
                QPushButton:checked {{ color: {c['accent']}; background: {c['accent_soft']}; font-weight: 600; }}
            """)
            # Qt измеряет обычный шрифт даже при наличии :checked в стиле.
            font = QFont(control.font())
            font.setWeight(QFont.Weight.DemiBold)
            control.setMinimumWidth(QFontMetrics(font).horizontalAdvance(name) + 14)
            group.addWidget(control)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        groups = self.filter_groups
        if groups.count() != 2:
            return
        required = sum(item.minimumSize().width() for i in range(2) if (item := groups.itemAt(i))) + groups.spacing()
        # При первом показе геометрия вложенной панели ещё не рассчитана.
        available = event.size().width() - 2 * (10 + 1)  # отступ и рамка панели инструментов
        direction = QHBoxLayout.Direction
        groups.setDirection(direction.TopToBottom if required > available else direction.LeftToRight)

    def _filters(self, row):
        s = self.state
        if s.view == "all":
            row.addWidget(_label("Чётная и нечётная недели показаны в одной клетке.", wrap=True), 1)
        elif s.view == "date":
            self.date_bar = DateBar(self.app)
            row.addWidget(self.date_bar)
        else:
            self._segment(row, "Неделя", "week", [(ODD, "Нечётная"), (EVEN, "Чётная")])
        classes = self.repo.classes()
        if s.view == "week" and classes:
            if s.class_id not in [x["id"] for x in classes]:
                s.class_id = classes[0]["id"]
            row.addWidget(_label("Класс"))
            classes_box = _Select([(x["id"], x["name"]) for x in classes], s.class_id, lambda v: self._set("class_id", v))
            classes_box.setMinimumWidth(92)
            row.addWidget(classes_box)
        used = sorted({x["shift_id"] for x in classes})
        if used and s.shift not in used:
            s.shift = used[0]
        if len(used) > 1 and s.view != "week":
            names = {x["id"]: x["name"] for x in self.repo.shifts()}
            self._segment(row, "Смена", "shift", [(i, names[i]) for i in used])
        if s.view in ("classes", "teachers", "rooms"):
            last = self._last_day()
            s.day = min(s.day, last)
            days = [(d["id"], d["name"]) for d in self.repo.weekdays() if d["id"] <= last]
            row.setAlignment(Qt.AlignmentFlag.AlignLeft)
            row = _row(self.filter_groups)
            self._segment(row, "День", "day", days)
        row.addStretch()

    def _update_search(self, *_):
        self.state.search_text = self.search.text()
        query = self.state.search_text.strip().casefold()
        count = self.grid_view.mark_matches(query) if self.grid_view else 0
        self.search_status.setText((f"Найдено: {count}" if count else "Ничего не найдено") if query else "")

    def _last_day(self):
        return 6 if any(x["study_days"] == 6 for x in self.repo.classes()) else 5

    def _build_pickbar(self):
        wl = self.workload_by_id[self.state.pick]
        box = QFrame()
        box.setObjectName("pickbar")
        box.setStyleSheet(f"QFrame#pickbar {{background: {c['accent_soft']}; color: {c['text']}; border-radius: 5px;}}")
        row = QHBoxLayout(box)
        row.setContentsMargins(10, 5, 10, 5)
        text = f"{self._wl_title(wl)}: выберите клетку. Зелёная — свободно, жёлтая — есть предупреждение, красная — накладка."
        row.addWidget(_label(text, "text", True), 1)
        row.addWidget(_button("Отменить выбор", self.unpick))
        self.body.addWidget(box)

    def _build_work(self):
        work = _row(self.body)
        self.body.setStretch(self.body.count() - 1, 1)
        if self.state.view == "date":
            self._build_date_grid(work)
            return
        self._build_panel(work)
        columns, slots = self._columns()
        if not columns or not slots:
            self._build_empty(work)
            return
        levels = {}
        for problem in self.problems:
            for lesson_id in problem.lesson_ids:
                if problem.severity == CONFLICT or lesson_id not in levels:
                    levels[lesson_id] = (problem.severity, problem.title)
        whole = self.state.view == "all"
        lessons = self.repo.lessons(self.version, None if whole else self.state.week)
        scores = None
        if self.state.view in ("classes", "week"):
            scores = [day_score(lessons, col.class_id, self.state.week, col.day) for col in columns]
        last = self._last_day()
        days = [d for d in self.repo.weekdays() if d["id"] <= last] if whole else None
        self.grid_view = ScheduleGrid(self, self, columns, slots, lessons, levels, scores, days)
        work.insertWidget(0, self.grid_view, 1)
        if self.state.flash:
            self.grid_view.reveal(self.state.flash)

    def _build_date_grid(self, parent):
        """Настоящий день: действующий вариант с заменами. Основное расписание отсюда не меняется."""
        self.state.pick = None
        date = self.app.substitutions_state.date
        columns, slots = self._columns()
        if date.isoweekday() == SUNDAY:
            parent.addWidget(_label("Воскресенье: уроков нет."), 1, Qt.AlignmentFlag.AlignCenter)
            return
        if not columns or not slots:
            self._build_empty(parent)
            return
        rows = day_lessons(self.repo, self.repo.active_version_id(), date, self.app.settings.week_offset)
        lessons, levels = [], {}
        for row in rows:
            # у дополнительных уроков свои номера: отрицательный id не пересечётся с уроками расписания
            key = -row["extra_id"] if row["extra_id"] else row["lesson_id"]
            lessons.append({
                "id": key, "weekday_id": date.isoweekday(), "lesson_slot_id": row["eff_slot_id"], "class_id": row["class_id"],
                "teacher_id": row["eff_teacher_id"], "classroom_id": row["eff_room_id"], "subgroup": row["subgroup"],
                "class_name": row["class_name"], "subject_short": row["eff_subject_short"], "teacher_short": row["eff_teacher"],
                "room_number": row["eff_room"], "row": row,
                "subject_name": row["new_subject"] or row["base_subject"],
            })
            flag = change_flag(row)
            if flag:
                levels[key] = (CONFLICT if row["is_cancelled"] else WARNING, describe_change(row), flag)
        self.grid_view = ScheduleGrid(self, self, columns, slots, lessons, levels)
        parent.addWidget(self.grid_view, 1)

    def _move_for_day(self, lesson, col, slot_id):
        """Перетаскивание на вкладке «На дату» меняет только этот день."""
        row = lesson["row"]
        if col.class_id != row["class_id"]:
            self.app.toast(f"Это урок класса {row['class_name']}, его нельзя перенести в другой класс.")
            return
        if slot_id == row["eff_slot_id"]:
            return
        date = self.app.substitutions_state.date
        offset, version = self.app.settings.week_offset, self.repo.active_version_id()
        if row["extra_id"]:
            result = check_extra(
                self.repo, version, date, offset, row["class_id"], row["subgroup"], slot_id,
                row["eff_teacher_id"], row["eff_subject_id"], row["eff_room_id"], row,
            )
        else:
            result = check_substitution(
                self.repo, version, date, offset, row, row["eff_teacher_id"], row["eff_subject_id"], row["eff_room_id"], slot_id,
            )
        if result.room_busy:
            info_dialog(self.app, "Кабинет занят", f"{result.room_busy}. Нажмите на урок и выберите другой кабинет.", "conflict")
            return

        def action():
            if row["extra_id"]:
                self.repo.save_extra(
                    row["extra_id"], version, date.isoformat(), row["week_type_id"], slot_id, row["class_id"], row["subgroup"],
                    row["eff_subject_id"], row["eff_teacher_id"], row["eff_room_id"], row["note"] or "",
                )
                return
            new_slot = None if slot_id == row["lesson_slot_id"] else slot_id
            other = row["sub_teacher_id"] or row["sub_subject_id"] or row["sub_room_id"] or row["is_cancelled"] or row["note"]
            if new_slot is None and not other:
                self.repo.delete_substitution(row["lesson_id"], date.isoformat())
            else:
                self.repo.save_substitution(
                    row["lesson_id"], date.isoformat(), row["sub_teacher_id"], row["sub_subject_id"], row["sub_room_id"],
                    row["is_cancelled"], row["note"] or "", new_slot,
                )

        warning = result.warnings[0] if result.warnings else None
        self.app.mutate(f"Урок перенесён на этот день. Обратите внимание: {warning}" if warning else "Урок перенесён на этот день", action)

    def _build_empty(self, parent):
        box = QVBoxLayout()
        box.addSpacing(40)
        box.addWidget(_label("Здесь появится сетка расписания. Сначала добавьте классы, учителей и предметы.", wrap=True),
                      0, Qt.AlignmentFlag.AlignHCenter)
        box.addWidget(_button("Открыть справочники", lambda: self.app.go("refs")), 0, Qt.AlignmentFlag.AlignHCenter)
        box.addStretch()
        parent.insertLayout(0, box, 1)

    def _build_panel(self, parent):
        s = self.state
        items = list(self.workload_by_id.values())
        if s.view == "week":
            items = [w for w in items if w["class_id"] == s.class_id]
        items = [w for w in items if self._left(w) > 0]
        total = sum(self._left(w) for w in items)
        panel = QFrame()
        panel.setObjectName("panel")
        panel.setFixedWidth(250)
        parent.addWidget(panel)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(10, 9, 10, 9)
        head = _row(layout)
        title = QLabel("Ещё не поставлено")
        title.setStyleSheet("font-weight: 600;")
        head.addWidget(title)
        head.addStretch()
        head.addWidget(status_label(str(total), "warning" if total else "ok"))
        if not total:
            if self.workload_by_id:
                layout.addWidget(status_label("Все уроки поставлены", "ok"))
            else:
                layout.addWidget(status_label("Нагрузка пока пуста", "neutral"))
            layout.addStretch()
            return
        layout.addWidget(_label("Перетащите урок в сетку или нажмите на него, а потом на клетку.", wrap=True))
        self.both_var = QCheckBox("На обе недели")
        self.both_var.setChecked(s.both)
        self.both_var.setToolTip("Обычно урок идёт каждую неделю. Снимите галочку для предмета раз в две недели")
        self.both_var.toggled.connect(self._set_both)
        layout.addWidget(self.both_var)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setStyleSheet(f"QScrollArea, QWidget#cards {{background: {c['surface']}; color: {c['text']};}}")
        cards = QWidget()
        cards.setObjectName("cards")
        stack = QVBoxLayout(cards)
        stack.setContentsMargins(0, 0, 3, 0)
        stack.setSpacing(5)
        for wl in items:
            stack.addWidget(_WorkloadCard(self, wl))
        stack.addStretch()
        scroll.setWidget(cards)
        layout.addWidget(scroll, 1)

    def _left(self, wl):
        return max(0, wl["lessons_per_fortnight"] - wl["placed"])

    def _wl_title(self, wl):
        group = f" (гр. {wl['subgroup']})" if wl["subgroup"] else ""
        return f"{wl['class_name']}, {wl['subject_name']}{group}"

    def _columns(self):
        s = self.state
        shift = s.shift
        if s.view == "week":
            match = next((x for x in self.repo.classes() if x["id"] == s.class_id), None)
            if not match:
                return [], []
            days = [d for d in self.repo.weekdays() if d["id"] <= match["study_days"]]
            return [Column(d["name"], "", d["id"], class_id=match["id"]) for d in days], self.repo.slots(match["shift_id"])
        slots = self.repo.slots(shift)
        if s.view in ("classes", "all", "date"):
            day = self.app.substitutions_state.date.isoweekday() if s.view == "date" else s.day
            columns = [
                Column(x["name"], f"{x['students_count']} уч." if x["students_count"] else "", day, class_id=x["id"])
                for x in self.repo.classes(shift)
            ]
        elif s.view == "teachers":
            columns = [Column(t["short"], "", s.day, teacher_id=t["id"]) for t in self.repo.teachers()]
        else:
            columns = [Column(r["number"], r["type_name"], s.day, room_id=r["id"]) for r in self.repo.rooms()]
        return columns, slots

    def _set(self, name, value):
        setattr(self.state, name, value)
        self.state.grid_pos = (0.0, 0.0)
        self.app.refresh()

    def _set_both(self):
        self.state.both = self.both_var.isChecked()
        self.app.refresh()

    def _set_version(self, value):
        self.app.version_id = value
        self.state.pick = None
        self.app.refresh()

    def _copy_version(self):
        name = next(v["name"] for v in self.repo.versions() if v["id"] == self.version)
        fields = [{"key": "name", "label": "Название", "required": True, "value": f"{name} (копия)"}]

        def check(v):
            return "Такое название уже есть" if any(x["name"] == v["name"] for x in self.repo.versions()) else None

        def save(v):
            def action():
                self.app.version_id = self.repo.copy_version(self.version, v["name"])
            self.app.mutate("Копия создана и открыта", action)

        FormDialog(self.app, "Копия варианта", fields, check, save)

    def _activate(self):
        self.app.mutate("Этот вариант теперь действующий", lambda: self.repo.set_active_version(self.version))

    def compose(self, rebuild: bool, peak: str):
        result = []

        def action():
            if rebuild:
                self.repo.delete_version_lessons(self.version)
            result.append(auto_place(self.repo, self.version, peak))

        self.state.pick = None
        if not self.app.mutate("Расписание составлено", action):
            return
        report = result[0]
        lines = [f"Поставлено уроков: {report.placed}."]
        if report.missing:
            shown = ", ".join(report.missing[:MISSING_SHOWN])
            more = f" и ещё {len(report.missing) - MISSING_SHOWN}" if len(report.missing) > MISSING_SHOWN else ""
            lines.append(f"Не нашлось места без накладок: {shown}{more}. Они остались в списке «Ещё не поставлено».")
        if report.no_scores:
            lines.append(f"Нет баллов сложности: {', '.join(report.no_scores)}. Эти предметы считались самыми лёгкими.")
        kind = "warning" if report.missing or report.no_scores else "ok"
        info_dialog(self.app, "Расписание составлено", "\n\n".join(lines), kind)

    def unpick(self):
        if self.state.pick:
            self.state.pick = None
            self.app.refresh()

    def cell_state(self, col, slot_id):
        """(вид подсветки, подпись) для клетки в режиме выбора места."""
        if not self.state.pick:
            return (None, None)
        wl = self.workload_by_id[self.state.pick]
        if (col.class_id and col.class_id != wl["class_id"]) or (col.teacher_id and col.teacher_id != wl["teacher_id"]):
            return (None, None)
        weeks = self._weeks(wl)
        results = [check_placement(self.repo, self.version, wl, w, col.day, slot_id, col.room_id) for w in weeks]
        if any(r.room_busy for r in results):
            return ("bad", "Кабинет занят")
        if any(r.conflicts for r in results):
            return ("bad", "Будет накладка")
        if any(r.warnings for r in results):
            return ("warn", "Учитель занят" if any("занят" in t for r in results for t in r.warnings) else "Есть предупреждение")
        return ("free", "Поставить сюда")

    def _weeks(self, wl):
        return (ODD, EVEN) if self.state.both and self._left(wl) >= 2 else (self.state.week,)

    def place(self, wl_id, col, slot_id):
        wl = self.repo.workload_item(self.version, wl_id)
        if col.class_id and col.class_id != wl["class_id"]:
            self.app.toast(f"Это урок класса {wl['class_name']}. Поставьте его в столбец своего класса.")
            return
        if col.teacher_id and col.teacher_id != wl["teacher_id"]:
            self.app.toast(f"Этот урок ведёт {wl['teacher_short']}. Поставьте его в столбец этого учителя.")
            return
        if self._left(wl) <= 0:
            self.app.toast("Этот урок уже поставлен столько раз, сколько указано в нагрузке.")
            return
        weeks = self._weeks(wl)
        room = col.room_id or pick_room(self.repo, wl, self.version, weeks, col.day, slot_id)
        results = [check_placement(self.repo, self.version, wl, w, col.day, slot_id, room) for w in weeks]
        busy = next((r.room_busy for r in results if r.room_busy), None)
        if busy:
            info_dialog(self.app, "Кабинет занят", f"{busy}. Выберите другой кабинет или другое время.", "conflict")
            return
        issues = [t for r in results for t in (*r.conflicts, *r.warnings)]
        if self.state.pick == wl_id and self._left(wl) - len(weeks) <= 0:
            self.state.pick = None

        def action():
            for week in weeks:
                self.repo.add_lesson(self.version, wl_id, week, col.day, slot_id, room)

        message = f"Урок поставлен. Обратите внимание: {issues[0]}" if issues else "Урок поставлен"
        self.app.mutate(message, action)

    def move_lesson(self, lesson, col, slot_id):
        if self.state.view == "date":
            self._move_for_day(lesson, col, slot_id)
            return
        if col.class_id and col.class_id != lesson["class_id"]:
            self.app.toast(f"Это урок класса {lesson['class_name']}, его нельзя перенести в другой класс.")
            return
        if col.teacher_id and col.teacher_id != lesson["teacher_id"]:
            self.app.toast(f"Этот урок ведёт {lesson['teacher_short']}. Сменить учителя можно в разделе «Нагрузка».")
            return
        same_place = lesson["weekday_id"] == col.day and lesson["lesson_slot_id"] == slot_id
        if same_place and (not col.room_id or col.room_id == lesson["classroom_id"]):
            return
        wl = self.repo.workload_item(self.version, lesson["workload_id"])
        twin = self.repo.lesson_twin(lesson)
        rows = [lesson, twin] if twin else [lesson]
        ids = [r["id"] for r in rows]
        results = [
            check_placement(self.repo, self.version, wl, r["week_type_id"], col.day, slot_id, col.room_id or r["classroom_id"], ids)
            for r in rows
        ]
        busy = next((r.room_busy for r in results if r.room_busy), None)
        if busy:
            info_dialog(self.app, "Кабинет занят", f"{busy}. Нажмите на урок и выберите другой кабинет.", "conflict")
            return
        issues = [t for r in results for t in (*r.conflicts, *r.warnings)]

        def action():
            for r in rows:
                self.repo.move_lesson(r["id"], col.day, slot_id, col.room_id or r["classroom_id"])

        self.app.mutate(f"Урок перенесён. Обратите внимание: {issues[0]}" if issues else "Урок перенесён", action)

    def lesson_clicked(self, lesson, cell):
        if self.state.view == "date":
            open_day_dialog(self.app, lesson["row"])
        elif self.state.pick and cell:
            self.place(self.state.pick, cell[0], cell[1])
        else:
            LessonDialog(self, lesson=lesson)

    def cell_clicked(self, col, slot_id):
        if self.state.view == "date":
            ExtraLessonDialog(self.app, class_id=col.class_id, slot_id=slot_id)
        elif self.state.pick:
            self.place(self.state.pick, col, slot_id)
        else:
            LessonDialog(self, col=col, slot_id=slot_id)


class _ScheduleDialog(Dialog):
    def __init__(self, screen, title):
        super().__init__(screen.app, title)
        self.owner = screen
        self.notes = QVBoxLayout()
        self.body.setSpacing(7)

    def _select(self, title, choices, value):
        self.body.addWidget(caption(title))
        select = _Select(choices, value)
        select.setMinimumWidth(460)
        select.currentIndexChanged.connect(self.update_notes)
        self.body.addWidget(select)
        return select

    def _clear_notes(self):
        while self.notes.count():
            label = self.notes.takeAt(0).widget()
            label.hide()
            label.deleteLater()

    def _note(self, text, kind):
        label = status_label(text, kind)
        label.setWordWrap(True)
        label.setMaximumWidth(460)
        self.notes.addWidget(label)

    def _finish(self, text, action):
        self.body.addLayout(self.notes)
        row = self.footer()
        row.addWidget(button("Отмена", self.reject))
        row.addWidget(button(text, action, "primary"))
        self.update_notes()
        return row


class ComposeDialog(_ScheduleDialog):
    def __init__(self, screen):
        super().__init__(screen, "Составить расписание")
        intro = _label(
            "Программа расставит уроки всех классов на все дни: трудные предметы ближе к 2–4 уроку, "
            "нагрузка по баллам сложности распределяется между днями. Результат можно поправить вручную или отменить.",
            "text", True,
        )
        intro.setMaximumWidth(460)
        self.body.addWidget(intro)
        self.mode = self._select(
            "Что сделать",
            [(False, "Поставить только то, что ещё не поставлено"), (True, "Составить заново: убрать все уроки этого варианта")],
            False,
        )
        self.peak = self._select(
            "Самые нагруженные дни",
            [(PEAK_EVEN, "Нагрузка поровну"), (PEAK_TUE_WED, "Вторник и среда"), (PEAK_WED_THU, "Среда и четверг")],
            PEAK_EVEN,
        )
        self.peak.setToolTip("Выберите по правилам вашей школы")
        self._finish("Составить", self.run)
        self.show()

    def update_notes(self):
        self._clear_notes()
        if self.mode.currentData():
            count = len(self.owner.repo.lessons(self.owner.version))
            substitutions = self.owner.repo.version_substitutions_count(self.owner.version)
            extra = f" Вместе с ними удалятся замены: {substitutions}." if substitutions else ""
            self._note(f"Будут убраны уроки: {count}.{extra} Вернуть их можно кнопкой «Отменить».", "warning")
        missing = []
        for wl in self.owner.workload_by_id.values():
            if not self.owner.repo.subject_scores(wl["subject_id"]).get(wl["grade"]) and wl["subject_name"] not in missing:
                missing.append(wl["subject_name"])
        if missing:
            self._note(f"Нет баллов сложности: {', '.join(missing)}. Заполните их в «Справочниках», иначе эти предметы будут считаться самыми лёгкими.", "warning")

    def run(self):
        rebuild, peak = self.mode.currentData(), self.peak.currentData()
        self.accept()
        self.owner.compose(rebuild, peak)


class LessonDialog(_ScheduleDialog):
    def __init__(self, screen, lesson=None, col=None, slot_id=None):
        super().__init__(screen, "Изменить урок" if lesson else "Поставить урок")
        self.repo = screen.repo
        self.lesson = lesson
        self.twin = self.repo.lesson_twin(lesson) if lesson else None
        self.day = lesson["weekday_id"] if lesson else col.day
        self.slot_id = lesson["lesson_slot_id"] if lesson else slot_id
        self.week = lesson["week_type_id"] if lesson else screen.state.week
        items = list(screen.workload_by_id.values())
        if lesson:
            current = screen.workload_by_id[lesson["workload_id"]]
            candidates = [current, *[w for w in items if w["class_id"] == current["class_id"] and w["id"] != current["id"] and screen._left(w) > 0]]
        else:
            candidates = [
                w for w in items
                if screen._left(w) > 0
                and (not col.class_id or w["class_id"] == col.class_id)
                and (not col.teacher_id or w["teacher_id"] == col.teacher_id)
            ]
        if not candidates:
            info_dialog(screen.app, "Нет уроков для этой клетки", "Все уроки из нагрузки уже поставлены. Чтобы добавить новый, откройте раздел «Нагрузка».", "neutral")
            self.deleteLater()
            return
        day_name = next(d["name"] for d in self.repo.weekdays() if d["id"] == self.day)
        number = next(s["number"] for s in self.repo.slots() if s["id"] == self.slot_id)
        week_name = next(w["name"] for w in self.repo.week_types() if w["id"] == self.week)
        self.body.addWidget(caption(f"{day_name}, {number} урок · {week_name.lower()} неделя"))
        first = candidates[0]
        self.wl_select = self._select(
            "Какой урок", [(w["id"], f"{screen._wl_title(w)} · {w['teacher_short']}") for w in candidates], first["id"],
        )
        if lesson:
            room = lesson["classroom_id"]
        elif col.room_id:
            room = col.room_id
        else:
            room = pick_room(self.repo, first, screen.version, self._weeks_for(True), self.day, self.slot_id)
        self.room_select = self._select(
            "Кабинет", [(None, "Выбрать позже"), *[(r["id"], f"{r['number']} ({r['type_name']})") for r in self.repo.rooms()]], room,
        )
        both_default = bool(self.twin) if lesson else screen.state.both
        self.weeks_select = self._select(
            "На каких неделях", [("both", "Обе недели"), ("one", f"Только {week_name.lower()}")],
            "both" if both_default else "one",
        )
        row = self._finish("Сохранить", self.save)
        if lesson:
            row.insertWidget(0, button("Убрать из расписания", self.remove, "danger"))
        self.show()

    def _weeks_for(self, both):
        return (ODD, EVEN) if both else (self.week,)

    def _skip(self):
        ids = []
        if self.lesson:
            ids.append(self.lesson["id"])
        if self.twin:
            ids.append(self.twin["id"])
        return ids

    def _check(self):
        wl = self.owner.workload_by_id[self.wl_select.currentData()]
        weeks = self._weeks_for(self.weeks_select.currentData() == "both")
        return [
            check_placement(self.repo, self.owner.version, wl, w, self.day, self.slot_id, self.room_select.currentData(), self._skip())
            for w in weeks
        ]

    def update_notes(self):
        self._clear_notes()
        results = self._check()
        shown = set()
        for result in results:
            for kind, texts in (("conflict", [result.room_busy] if result.room_busy else []), ("conflict", result.conflicts), ("warning", result.warnings)):
                for text in texts:
                    if text not in shown:
                        shown.add(text)
                        self._note(text, kind)
        if not shown:
            kind, text = ("neutral", "Кабинет можно выбрать позже") if not self.room_select.currentData() else ("ok", "Накладок нет")
            self._note(text, kind)

    def save(self):
        if any(r.room_busy for r in self._check()):
            self.update_notes()
            return
        wl_id = self.wl_select.currentData()
        room = self.room_select.currentData()
        weeks = self._weeks_for(self.weeks_select.currentData() == "both")
        skip = self._skip()
        version, day, slot = self.owner.version, self.day, self.slot_id
        self.accept()

        def action():
            self.repo.delete_lessons(skip)
            for week in weeks:
                self.repo.add_lesson(version, wl_id, week, day, slot, room)

        self.owner.app.mutate("Урок изменён" if self.lesson else "Урок поставлен", action)

    def remove(self):
        skip = self._skip()
        self.accept()
        self.owner.app.mutate("Урок убран из расписания", lambda: self.repo.delete_lessons(skip))
