import sqlite3
import tkinter as tk
from contextlib import closing
from hashlib import sha256
from pathlib import Path

from timetra.db.repo import Repo
from timetra.services.checks import CONFLICT, find_problems
from timetra.settings import load_settings, save_settings
from timetra.ui import theme
from timetra.ui.check_screen import CheckScreen
from timetra.ui.dialogs import info_dialog
from timetra.ui.exchange_screen import ExchangeScreen, ExchangeState
from timetra.ui.help_screen import HelpScreen
from timetra.ui.load_screen import LoadScreen
from timetra.ui.refs_screen import RefsScreen
from timetra.ui.schedule_grid import ScheduleGrid
from timetra.ui.schedule_screen import ScheduleScreen, ScheduleState
from timetra.ui.settings_screen import SettingsScreen
from timetra.ui.substitutions_screen import SubstitutionsScreen, SubstitutionsState
from timetra.ui.theme import colors as c
from timetra.ui.theme import font
from timetra.ui.widgets import ICONS, RoundFrame, Scroll, badge, set_tips_enabled, tip

UNDO_LIMIT = 30
TOAST_MS = 7000
NAV_WIDTH = 200
NAV_COLLAPSED_WIDTH = 58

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


class App(tk.Tk):
    def __init__(self, conn: sqlite3.Connection, settings_path: Path) -> None:
        super().__init__()
        self.repo = Repo(conn)
        self.repo.ensure_defaults()
        self.settings_path = settings_path
        self.settings = load_settings(settings_path)
        set_tips_enabled(self.settings.tips)
        self.title("Timetra")
        self._set_icon()
        self.geometry("1200x760")
        self.minsize(900, 560)
        self.undo_stack: list[bytes] = []
        self.undo_digest = None
        self.screen = "schedule"
        self.schedule_state = ScheduleState()
        self.exchange_state = ExchangeState()
        self.substitutions_state = SubstitutionsState()
        self.version_id = next(
            (v["id"] for v in self.repo.versions() if v["is_active"]), self.repo.versions()[0]["id"]
        )
        self.toast_job = None
        self.bind_all("<MouseWheel>", self._on_wheel)
        self._build()

    def _set_icon(self):
        # значок-сетка рисуется в памяти вместо стандартного пера Tk
        size, cell = 32, 8
        accent, white = theme.LIGHT["accent"], "#FFFFFF"
        rows = []
        for y in range(size):
            header = y < cell
            line = [accent if header or x % cell == 0 or y % cell == 0 or x == size - 1 or y == size - 1 else white for x in range(size)]
            rows.append("{" + " ".join(line) + "}")
        self.icon_image = tk.PhotoImage(master=self, width=size, height=size)
        self.icon_image.put(" ".join(rows))
        self.iconphoto(True, self.icon_image)

    def _build(self):
        for child in self.winfo_children():
            child.destroy()
        theme.apply_theme(self, self.settings.theme, self.settings.big_text)
        self.nav = tk.Frame(self, bg=c["surface"], width=self._nav_width(), highlightthickness=1, highlightbackground=c["border"])
        self.nav.pack(side="left", fill="y")
        self.nav.pack_propagate(False)
        self.content = tk.Frame(self, bg=c["bg"], padx=16, pady=14)
        self.content.pack(side="left", fill="both", expand=True)
        self.toast_box = tk.Frame(self, bg=c["tip_bg"])
        self.refresh()

    def _build_nav(self):
        for child in self.nav.winfo_children():
            child.destroy()
        collapsed = self.settings.nav_collapsed
        tk.Label(
            self.nav, text="T" if collapsed else "Timetra", font=font(15, True), fg=c["accent"], bg=c["surface"],
            anchor="center" if collapsed else "w", padx=0 if collapsed else 14, pady=10,
        ).pack(fill="x")
        if collapsed:
            self._nav_row("expand", "", "Развернуть меню: показать подписи разделов", False, self.toggle_nav, side="bottom")
        else:
            self._nav_row("collapse", "Свернуть меню", "Оставить только значки, чтобы расписанию было больше места", False, self.toggle_nav, side="bottom")
        problems = find_problems(self.repo, self.version_id)
        for key, icon, text, hint, _factory in SCREENS:
            found = problems if key == "check" else None
            # в свёрнутом меню подписи нет, поэтому подсказка должна назвать раздел
            full_hint = f"{text}. {hint}" if collapsed else hint
            self._nav_row(icon, "" if collapsed else text, full_hint, key == self.screen, lambda k=key: self.go(k), found)

    def _nav_row(self, icon, text, hint, current, command, problems=None, side="top"):
        bg = c["accent_soft"] if current else c["surface"]
        row = RoundFrame(self.nav, bg, bg, cursor="hand2", takefocus=True)
        row.pack(side=side, fill="x", padx=8, pady=(1, 8) if side == "bottom" else 1)
        conflicts = sum(p.severity == CONFLICT for p in problems or ())
        icon_color = c["text"]
        if problems and not text:
            icon_color = c["conflict"] if conflicts else c["warn"]
            hint = f"{hint}. Найдено: {len(problems)}"
        glyph = tk.Label(row, text=ICONS[icon], font=theme.icon_font(12), fg=icon_color, bg=bg)
        parts = [row, glyph]
        if text:
            glyph.pack(side="left", padx=(8, 8), pady=7)
            parts.append(tk.Label(row, text=text, font=font(10, current), fg=c["text"], bg=bg, anchor="w"))
            parts[-1].pack(side="left")
            if problems:
                badge(row, str(conflicts or len(problems)), "conflict" if conflicts else "warning").pack(side="right", padx=6)
        else:
            glyph.pack(padx=8, pady=7)
        for part in parts:
            part.bind("<ButtonRelease-1>", lambda _e: command())
            if not current:
                part.bind("<Enter>", lambda _e: row.paint(c["hover"], c["hover"]))
                part.bind("<Leave>", lambda _e: row.paint(c["surface"], c["surface"]))
            tip(part, hint)
        row.bind("<Return>", lambda _e: command())
        row.bind("<space>", lambda _e: command())

    def _nav_width(self):
        return NAV_COLLAPSED_WIDTH if self.settings.nav_collapsed else NAV_WIDTH

    def toggle_nav(self):
        self.settings.nav_collapsed = not self.settings.nav_collapsed
        save_settings(self.settings_path, self.settings)
        self.nav.configure(width=self._nav_width())
        self._build_nav()

    def go(self, key):
        self.screen = key
        self.refresh()

    def refresh(self):
        self._build_nav()
        for child in self.content.winfo_children():
            child.destroy()
        factory = next(s[4] for s in SCREENS if s[0] == self.screen)
        self.current_screen = factory(self.content, self)
        self.current_screen.pack(fill="both", expand=True)

    def settings_changed(self, rebuild=True):
        save_settings(self.settings_path, self.settings)
        if rebuild:
            self._build()

    def mutate(self, message, action) -> bool:
        """Изменение данных в транзакции со снимком для отмены."""
        try:
            with self.repo.exclusive_snapshot():
                snapshot = self.repo.snapshot()
                action()
                self.repo.conn.commit()
                digest = self.repo.snapshot_digest()
        except sqlite3.IntegrityError as error:
            info_dialog(self, "Не получилось сохранить", friendly_error(error))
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
        box = self.toast_box
        for child in box.winfo_children():
            child.destroy()
        tk.Label(box, text=message, font=font(), bg=c["tip_bg"], fg=c["tip_fg"], padx=12, pady=7).pack(side="left")
        if can_undo:
            link = tk.Label(
                box, text="Отменить", font=(*font(), "underline"), bg=c["tip_bg"], fg=c["tip_fg"], cursor="hand2", padx=8,
            )
            link.pack(side="left")
            link.bind("<ButtonRelease-1>", lambda _e: self.undo())
        box.place(relx=0.5, rely=1.0, y=-16, anchor="s")
        box.lift()
        if self.toast_job:
            self.after_cancel(self.toast_job)
        self.toast_job = self.after(TOAST_MS, self._hide_toast)

    def destroy(self):
        if self.toast_job:
            self.after_cancel(self.toast_job)
        super().destroy()

    def _hide_toast(self):
        # окно могло быть пересобрано при смене темы, берём актуальный виджет
        self.toast_box.place_forget()

    def _on_wheel(self, event):
        # один обработчик вместо привязок на каждую область: прокручиваем ближайшую под курсором
        try:
            widget = self.winfo_containing(event.x_root, event.y_root)
        except (KeyError, tk.TclError):
            return
        while widget is not None:
            if isinstance(widget, (Scroll, ScheduleGrid)):
                widget.wheel(event.delta, bool(event.state & 0x1))
                return
            widget = widget.master
