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
from timetra.ui.motion import Transition
from timetra.ui.refs_screen import RefsScreen
from timetra.ui.schedule_grid import ScheduleGrid
from timetra.ui.schedule_screen import ScheduleScreen, ScheduleState
from timetra.ui.settings_screen import SettingsScreen
from timetra.ui.substitutions_screen import SubstitutionsScreen, SubstitutionsState
from timetra.ui.theme import colors as c
from timetra.ui.theme import font
from timetra.ui.widgets import ICONS, RoundFrame, Scroll, TableSelection, badge, set_tips_enabled, tip

UNDO_LIMIT = 30
TOAST_MS = 7000
TOAST_Y = -16
TOAST_ENTRY_Y = -4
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


class App(tk.Tk):
    def __init__(self, conn: sqlite3.Connection, settings_path: Path) -> None:
        super().__init__()
        self.repo = Repo(conn)
        self.repo.ensure_defaults()
        self.settings_path = settings_path
        self.settings = load_settings(settings_path)
        set_tips_enabled(self.settings.tips)
        self.title("Timetra")
        assets = Path(__file__).with_name("assets")
        self.iconphoto(True, *(
            tk.PhotoImage(master=self, file=str(assets / f"timetra-{size}.png")) for size in (32, 16)
        ))
        self.geometry("1200x760")
        self.minsize(900, 560)
        self.undo_stack: list[bytes] = []
        self.undo_digest = None
        self.screen = "schedule"
        self.schedule_state = ScheduleState()
        self.exchange_state = ExchangeState()
        self.substitutions_state = SubstitutionsState()
        self._table_selections: dict[str, TableSelection] = {}
        self.version_id = next(
            (v["id"] for v in self.repo.versions() if v["is_active"]), self.repo.versions()[0]["id"]
        )
        self.toast_job = None
        self.bind_all("<MouseWheel>", self._on_wheel)
        self._build()

    def _build(self):
        self._cancel_toast_timer()
        for child in self.winfo_children():
            child.destroy()
        theme.apply_theme(self, self.settings.theme, self.settings.big_text)
        width = self._nav_width()
        self.nav_slot = tk.Frame(self, bg=c["bg"], width=width)
        self.nav_slot.pack(side="left", fill="y")
        self.nav_viewport = tk.Frame(self, bg=c["surface"])
        self.nav_viewport.place(x=0, y=0, width=width, relheight=1)
        self.nav = tk.Frame(self.nav_viewport, bg=c["surface"], highlightthickness=1, highlightbackground=c["border"])
        self.nav.place(x=0, y=0, width=width, relheight=1)
        self.nav_motion = Transition(self.nav_viewport)
        self.content = tk.Frame(self, bg=c["bg"], padx=16, pady=14)
        self.content.pack(side="left", fill="both", expand=True)
        self.nav_viewport.lift()
        self.toast_box = tk.Frame(self, bg=c["tip_bg"])
        self.toast_motion = Transition(self.toast_box)
        self.refresh()

    def _build_nav(self, problems):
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
        width = self._nav_width()
        start = int(self.nav_viewport.place_info()["width"])
        self.nav.place_configure(width=width)
        # Анимируем только верхнюю панель. Сетка получает новую ширину один раз, а не на каждом кадре.
        if width < int(self.nav_slot.cget("width")):
            self.nav_slot.configure(width=width)
        self._build_nav(find_problems(self.repo, self.version_id))

        def settle():
            if width != int(self.nav_slot.cget("width")):
                self.nav_slot.configure(width=width)

        if width == start:
            self.nav_motion.cancel()
            settle()
        else:
            self.nav_motion.start(
                lambda t: self.nav_viewport.place_configure(width=round(start + (width - start) * t)),
                settle, duration=NAV_MOTION_MS,
            )

    def go(self, key):
        self.screen = key
        self.refresh()

    def table_selection(self, scope: str) -> TableSelection:
        return self._table_selections.setdefault(scope, TableSelection())

    def refresh(self):
        self.problems = find_problems(self.repo, self.version_id)
        self._build_nav(self.problems)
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
        self._cancel_toast_timer()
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
        y = min(TOAST_ENTRY_Y, int(box.place_info().get("y", TOAST_ENTRY_Y)))
        box.place(relx=0.5, rely=1.0, y=y, anchor="s")
        box.lift()
        self._slide_toast(TOAST_Y)
        self.toast_job = self.after(TOAST_MS, self._hide_toast)

    def _slide_toast(self, target, done=None):
        box = self.toast_box
        start = int(box.place_info()["y"])
        self.toast_motion.start(lambda t: box.place_configure(y=round(start + (target - start) * t)), done)

    def _cancel_toast_timer(self):
        if self.toast_job:
            self.after_cancel(self.toast_job)
            self.toast_job = None

    def destroy(self):
        self._cancel_toast_timer()
        super().destroy()

    def _hide_toast(self):
        self._cancel_toast_timer()
        if self.toast_box.winfo_manager() == "place":
            self._slide_toast(self.toast_box.winfo_height() + 2, self.toast_box.place_forget)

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
