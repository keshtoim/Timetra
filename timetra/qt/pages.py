import sqlite3
from contextlib import closing
from functools import partial
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from timetra.services.checks import CONFLICT

from .theme import colors


def label(text, role=""):
    result = QLabel()
    result.setObjectName(role)
    result.setTextFormat(Qt.TextFormat.PlainText)
    result.setText(text)
    result.setWordWrap(True)
    return result


class Page(QWidget):
    def __init__(self, title, description=""):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(label(title, "title"))
        if description:
            layout.addWidget(label(description, "muted"))
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        inner = QWidget()
        self.rows = QVBoxLayout(inner)
        self.rows.setContentsMargins(0, 4, 4, 0)
        self.rows.setAlignment(Qt.AlignmentFlag.AlignTop)
        scroll.setWidget(inner)
        layout.addWidget(scroll)

    def row(self, badge, kind, title, description, action, callback):
        card = QFrame()
        card.setObjectName("panel")
        row = QHBoxLayout(card)
        row.setSpacing(14)
        tag = QLabel(badge)
        tag.setStyleSheet(f"background:{colors[kind + '_soft']};color:{colors[kind]};padding:5px;border-radius:5px")
        row.addWidget(tag)
        copy = QVBoxLayout()
        heading = label(title)
        heading.setStyleSheet("font-weight:600")
        copy.addWidget(heading)
        copy.addWidget(label(description, "muted"))
        row.addLayout(copy, 1)
        button = QPushButton(action)
        button.clicked.connect(callback)
        row.addWidget(button)
        self.rows.addWidget(card)
        return button


class HelpScreen(Page):
    def __init__(self, app):
        super().__init__("С чего начать", "Пять шагов от пустой программы до готового расписания.")
        repo = app.repo
        workload = repo.workload(app.version_id)
        refs_ready = all((repo.classes(), repo.teachers(), repo.subjects(), repo.rooms()))
        all_placed = bool(workload) and all(w["placed"] >= w["lessons_per_fortnight"] for w in workload)
        no_conflicts = not any(p.severity == CONFLICT for p in app.problems)
        steps = [
            ("Заполните справочники", "Добавьте учителей, классы, предметы и кабинеты. Можно загрузить их из файла Excel.", "refs", "Открыть справочники", refs_ready),
            ("Заполните нагрузку", "Укажите, кто какой предмет ведёт и сколько уроков в каждом классе.", "load", "Открыть нагрузку", bool(workload)),
            ("Расставьте уроки", "Нажмите «Составить расписание», и программа расставит уроки по баллам сложности. Потом поправьте их перетаскиванием.", "schedule", "Открыть расписание", all_placed),
            ("Исправьте ошибки", "Программа покажет накладки и подскажет, что сделать.", "check", "Открыть проверку", all_placed and no_conflicts),
            ("Сохраните результат", "Сохраните расписание в файл Excel, чтобы распечатать или отправить.", "exchange", "Сохранить в файл", False),
        ]
        for i, (title, text, screen, button, done) in enumerate(steps, start=1):
            self.row("Готово" if done else f"Шаг {i}", "ok" if done else "accent", title, text, button,
                     partial(app.go, screen))


class CheckScreen(Page):
    def __init__(self, app):
        repo = app.repo
        version = next(v for v in repo.versions() if v["id"] == app.version_id)
        super().__init__("Проверка", f"Вариант «{version['name']}». Программа сама ищет ошибки после каждого изменения.")
        if not app.problems:
            self.rows.addWidget(label("Ошибок нет. Расписание можно сохранять в файл."))
            return
        days = {d["id"]: d["name"] for d in repo.weekdays()}
        slots = {s["id"]: s["number"] for s in repo.slots()}
        names = {w["id"]: w["name"].lower() for w in repo.week_types()}
        for problem in app.problems:
            conflict = problem.severity == CONFLICT
            weeks = "обе недели" if len(problem.weeks) > 1 else f"{names[min(problem.weeks)]} неделя"
            where = f"{days[problem.day]}, {slots[problem.slot]} урок, {weeks}. {problem.text}"
            button = self.row("Накладка" if conflict else "Предупреждение", "conflict" if conflict else "warn",
                              problem.title, f"{where}\n{problem.fix}", "Показать в расписании",
                              partial(app.show_problem, problem))
            button.setToolTip("Перейти к этому уроку в расписании")


class SettingsScreen(Page):
    def __init__(self, app):
        super().__init__("Настройки")
        self.app = app
        card = QFrame()
        card.setObjectName("panel")
        self.rows.addWidget(card, 0, Qt.AlignmentFlag.AlignLeft)
        form = QVBoxLayout(card)
        form.setContentsMargins(14, 12, 14, 12)
        for title, attr, choices in [
            ("Оформление", "theme", [("light", "Светлое"), ("dark", "Тёмное"), ("system", "Как в Windows")]),
            ("Размер текста", "big_text", [(False, "Обычный"), (True, "Крупный")]),
        ]:
            form.addWidget(label(title, "muted"))
            row = QHBoxLayout()
            for value, text in choices:
                button = QPushButton(text)
                button.setCheckable(True)
                button.setChecked(value == getattr(app.settings, attr))
                button.clicked.connect(partial(self.change, attr, value))
                row.addWidget(button)
            row.addStretch()
            form.addLayout(row)
            form.addSpacing(7)
        form.addWidget(label("Подсказки", "muted"))
        tips = QCheckBox("Показывать всплывающие подсказки")
        tips.setChecked(app.settings.tips)
        tips.toggled.connect(partial(self.change, "tips"))
        form.addWidget(tips)
        form.addSpacing(7)
        form.addWidget(label("Резервная копия", "muted"))
        backup = QPushButton("Сделать копию базы")
        backup.setToolTip("Сохранить всю базу в один файл на случай сбоя")
        backup.clicked.connect(self.backup)
        form.addWidget(backup, 0, Qt.AlignmentFlag.AlignLeft)
        caption = label("Копия включает все варианты расписания и справочники.", "muted")
        caption.setWordWrap(False)
        form.addWidget(caption)

    def change(self, attr, value):
        setattr(self.app.settings, attr, value)
        self.app.settings_changed(rebuild=attr != "tips")

    def backup(self):
        path, _ = QFileDialog.getSaveFileName(self, "Куда сохранить копию", "timetra_копия.db", "База Timetra (*.db)")
        if not path:
            return
        conn = self.app.repo.conn
        source = conn.execute("PRAGMA database_list").fetchone()[2]
        if source and Path(path).resolve() == Path(source).resolve():
            QMessageBox.warning(self, "Резервная копия", "Выберите другой файл для копии.")
            return
        try:
            with closing(sqlite3.connect(path)) as target:
                conn.backup(target)
        except sqlite3.Error as error:
            QMessageBox.warning(self, "Не удалось сохранить копию", str(error))
            return
        self.app.toast("Копия базы сохранена")
