import sqlite3
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

from PySide6.QtCore import QEasingCurve, QEvent, QPoint, QPropertyAnimation, Qt, QTimer, QUrl, QVariantAnimation
from PySide6.QtGui import QIcon
from PySide6.QtQuickWidgets import QQuickWidget
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from timetra.db.repo import Repo
from timetra.services.checks import CONFLICT, find_problems
from timetra.settings import load_settings, save_settings

from . import theme
from .exchange_screen import ExchangeScreen, ExchangeState
from .load_screen import LoadScreen
from .pages import CheckScreen, HelpScreen, SettingsScreen
from .refs_screen import RefsScreen
from .schedule_screen import ScheduleScreen, ScheduleState
from .substitutions_screen import SubstitutionsScreen, SubstitutionsState

# коды значков шрифта Segoe MDL2 Assets
ICONS = {
    "calendar": "", "warning": "", "book": "", "list": "", "swap": "",
    "settings": "", "help": "", "add": "", "edit": "", "delete": "",
    "undo": "", "check": "", "close": "", "copy": "", "star": "",
    "upload": "", "download": "", "wand": "", "save": "",
    "replace": "", "collapse": "", "expand": "", "day": "", "people": "", "home": "",
}
UNDO_LIMIT = 30
TOAST_MS = 7000
NAV_WIDTH = 200
NAV_COLLAPSED_WIDTH = 58
NAV_MOTION_MS = 170

SCREENS = [
    ("schedule", "calendar", "Расписание", "Главный экран: сетка уроков по дням и классам", ScheduleScreen),
    ("substitutions", "replace", "Замены", "Изменения в уроках на конкретный день", SubstitutionsScreen),
    ("check", "warning", "Проверка", "Список накладок и других ошибок в расписании", CheckScreen),
    ("load", "book", "Нагрузка", "Кто какой предмет ведёт и сколько уроков нужно поставить", LoadScreen),
    ("refs", "list", "Справочники", "Учителя, классы, предметы, кабинеты и звонки", RefsScreen),
    ("exchange", "swap", "Импорт и экспорт", "Загрузить данные из файла или сохранить их в файл", ExchangeScreen),
    ("settings", "settings", "Настройки", "Тема оформления, размер текста, подсказки", SettingsScreen),
    ("help", "help", "С чего начать", "Пошаговая инструкция для первого запуска", HelpScreen),
]


def friendly_error(error: sqlite3.IntegrityError) -> str:
    text = str(error)
    if "Кабинет занят" in text:
        return "Этот кабинет занят на этом уроке. Выберите другой кабинет или другое время."
    if "UNIQUE" in text:
        return "Такая запись уже есть."
    if "FOREIGN KEY" in text:
        return "Эта запись используется в других данных, поэтому её нельзя изменить или удалить."
    return "Проверьте введённые значения: некоторые из них не подходят."



class App(QMainWindow):
    def __init__(self, conn: sqlite3.Connection, settings_path: Path) -> None:
        super().__init__()
        self.repo = Repo(conn)
        self.repo.ensure_defaults()
        self.settings_path = settings_path
        self.settings = load_settings(settings_path)
        self.setWindowTitle("Timetra")
        assets = Path(__file__).parent.parent / "ui" / "assets"
        icon = QIcon(str(assets / "timetra.ico"))
        for size in (16, 32):
            icon.addFile(str(assets / f"timetra-{size}.png"))
        self.setWindowIcon(icon)
        self.resize(1200, 760)
        self.setMinimumSize(900, 560)
        self.undo_stack: list[bytes] = []
        self.undo_digest = None
        self.screen_key = "schedule"
        self.schedule_state = ScheduleState()
        self.exchange_state = ExchangeState()
        self.substitutions_state = SubstitutionsState()
        self._table_selections: dict[str, SimpleNamespace] = {}
        self.version_id = next(
            (v["id"] for v in self.repo.versions() if v["is_active"]), self.repo.versions()[0]["id"]
        )
        theme.apply_theme(self.settings)
        central = QWidget()
        self.setCentralWidget(central)
        layout = QHBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.nav_slot = QWidget()
        self.nav_slot.setFixedWidth(self.nav_width())
        layout.addWidget(self.nav_slot)
        self.nav = QQuickWidget(central)
        self.nav.setResizeMode(QQuickWidget.ResizeMode.SizeRootObjectToView)
        self.nav.setSource(QUrl.fromLocalFile(str(Path(__file__).with_name("Navigation.qml"))))
        self.menu = self.nav.rootObject()
        if self.menu is None:
            raise RuntimeError("\n".join(e.toString() for e in self.nav.errors()))
        entries = [{"key": k, "icon": ICONS[i], "label": t, "hint": h} for k, i, t, h, _ in SCREENS]
        self.menu.setProperty("entries", entries)
        self.menu.navigate.connect(self.navigate)  # type: ignore[attr-defined]  # сигнал Navigation.qml
        self.menu.showHint.connect(self.show_hint)  # type: ignore[attr-defined]
        self.nav.setFixedWidth(self.nav_width())
        self.nav_motion = QVariantAnimation(self)
        self.nav_motion.setDuration(NAV_MOTION_MS)
        self.nav_motion.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.nav_motion.valueChanged.connect(self.nav.setFixedWidth)
        self.nav_motion.finished.connect(self.finish_nav)
        self.content = QVBoxLayout()
        self.content.setContentsMargins(16, 14, 16, 14)
        layout.addLayout(self.content, 1)
        self.current_screen = None
        self.flash_timer = QTimer(self, singleShot=True)
        self.flash_timer.timeout.connect(self.clear_flash)
        self.toast_box = QFrame(self)
        self.toast_box.setObjectName("toast")
        row = QHBoxLayout(self.toast_box)
        row.setContentsMargins(12, 6, 12, 6)
        self.message = QLabel()
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        row.addWidget(self.message)
        self.cancel_button = QPushButton("Отменить")
        self.cancel_button.clicked.connect(self.undo)
        row.addWidget(self.cancel_button)
        self.toast_box.hide()
        self.toast_timer = QTimer(self, singleShot=True)
        self.toast_timer.timeout.connect(self.toast_box.hide)
        self.motion = QPropertyAnimation(self.toast_box, b"pos", self)
        self.motion.setDuration(150)
        app = QApplication.instance()
        assert isinstance(app, QApplication)
        if not self.settings.tips:
            app.installEventFilter(self)
        self.refresh()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.nav.setFixedHeight(self.height())

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.ToolTip and not self.settings.tips:
            return True
        return super().eventFilter(watched, event)

    def nav_width(self):
        if self.settings.nav_collapsed:
            return NAV_COLLAPSED_WIDTH
        return 224 if self.settings.big_text else NAV_WIDTH

    def show_hint(self, message, y):
        # Отдельное окно подсказки не обрезается границами QQuickWidget.
        if not message or not self.settings.tips:
            QToolTip.hideText()
            return
        QToolTip.setFont(self.font())
        pos = self.nav.mapToGlobal(QPoint(self.nav.width(), y))
        QToolTip.showText(pos, message, self.nav)

    def navigate(self, key):
        if key == "toggle":
            self.toggle_nav()
        else:
            self.go(key)

    def toggle_nav(self):
        self.nav_motion.stop()
        self.settings.nav_collapsed = not self.settings.nav_collapsed
        # Сетка меняет размер один раз, во время перехода движется только QML-слой.
        if self.settings.nav_collapsed:
            self.nav_slot.setFixedWidth(self.nav_width())
        self.nav.raise_()
        self.menu.setProperty("compact", self.settings.nav_collapsed)
        self.nav_motion.setStartValue(self.nav.width())
        self.nav_motion.setEndValue(self.nav_width())
        self.nav_motion.start()
        self.settings_changed(False)

    def finish_nav(self):
        self.nav_slot.setFixedWidth(self.nav_width())
        self.nav.setFixedWidth(self.nav_width())

    def go(self, key):
        if isinstance(self.current_screen, LoadScreen) and not self.current_screen.leave():
            return
        self.screen_key = key
        self.refresh()

    def closeEvent(self, event):
        if isinstance(self.current_screen, LoadScreen) and not self.current_screen.leave():
            event.ignore()
            return
        super().closeEvent(event)

    def table_selection(self, scope):
        return self._table_selections.setdefault(scope, SimpleNamespace(key=None))

    def refresh(self):
        self.problems = find_problems(self.repo, self.version_id)
        conflicts = sum(p.severity == CONFLICT for p in self.problems)
        props = {
            "tones": theme.colors, "activeKey": self.screen_key, "problemCount": conflicts or len(self.problems),
            "conflicting": bool(conflicts), "compact": self.settings.nav_collapsed,
            "tips": self.settings.tips, "large": self.settings.big_text,
        }
        for name, value in props.items():
            self.menu.setProperty(name, value)
        factory = next(s[4] for s in SCREENS if s[0] == self.screen_key)
        page = factory(self)
        if self.current_screen is not None:
            self.content.removeWidget(self.current_screen)
            self.current_screen.hide()
            self.current_screen.deleteLater()
        self.current_screen = page
        self.content.addWidget(page)
        self.nav.raise_()

    def settings_changed(self, rebuild=True):
        save_settings(self.settings_path, self.settings)
        self.menu.setProperty("tips", self.settings.tips)
        app = QApplication.instance()
        assert app is not None
        app.removeEventFilter(self)
        if not self.settings.tips:
            app.installEventFilter(self)
        if rebuild:
            theme.apply_theme(self.settings)
            self.nav_motion.stop()
            self.finish_nav()
            self.refresh()

    def show_problem(self, problem):
        state = self.schedule_state
        state.view = "classes"
        state.day = problem.day
        state.week = min(problem.weeks)
        state.pick = None
        state.flash = set(problem.lesson_ids)
        state.shift = next(s["shift_id"] for s in self.repo.slots() if s["id"] == problem.slot)
        self.go("schedule")
        self.flash_timer.start(2600)

    def clear_flash(self):
        self.schedule_state.flash.clear()
        if self.screen_key == "schedule":
            self.refresh()

    def mutate(self, message, action) -> bool:
        """Изменение данных в транзакции со снимком для отмены."""
        try:
            with self.repo.exclusive_snapshot():
                snapshot = self.repo.snapshot()
                action()
                self.repo.conn.commit()
                digest = self.repo.snapshot_digest()
        except sqlite3.IntegrityError as error:
            QMessageBox.information(self, "Не получилось сохранить", friendly_error(error))
            return False
        self.remember_undo(snapshot, digest)
        self.refresh()
        self.toast(message, can_undo=True)
        return True

    def remember_undo(self, snapshot, digest):
        if self.undo_stack and sha256(snapshot).digest() != self.undo_digest:
            self.undo_stack.clear()
        self.undo_stack.append(snapshot)
        self.undo_digest = digest
        del self.undo_stack[:-UNDO_LIMIT]

    def undo(self):
        if not self.undo_stack:
            return
        if isinstance(self.current_screen, LoadScreen) and not self.current_screen.leave():
            return
        try:
            with self.repo.exclusive_snapshot():
                if self.repo.snapshot_digest() != self.undo_digest:
                    self.undo_stack.clear()
                    self.toast("Отмена невозможна: база изменилась. Чужие изменения сохранены.")
                    return
                self.repo.conn.commit()
                # deserialize отсоединяет файловое соединение от базы на диске.
                with closing(sqlite3.connect(":memory:")) as saved:
                    saved.deserialize(self.undo_stack[-1])
                    saved.backup(self.repo.conn)
                self.undo_digest = self.repo.snapshot_digest()
        except sqlite3.OperationalError as error:
            self.toast(f"Не удалось отменить действие: {error}")
            return
        self.undo_stack.pop()
        versions = [v["id"] for v in self.repo.versions()]
        if self.version_id not in versions:
            self.version_id = versions[0]
        self.refresh()
        self.toast("Действие отменено")

    def toast(self, message, can_undo=False):
        self.motion.stop()
        self.message.setText(message)
        self.cancel_button.setVisible(can_undo)
        box = self.toast_box
        box.adjustSize()
        box.show()
        box.raise_()
        end = QPoint((self.width() - box.width()) // 2, self.height() - box.height() - 16)
        self.motion.setStartValue(end + QPoint(0, 12))
        self.motion.setEndValue(end)
        self.motion.start()
        self.toast_timer.start(TOAST_MS)
