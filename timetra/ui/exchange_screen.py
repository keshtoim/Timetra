import gc
import sqlite3
import tkinter as tk
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from queue import Empty, SimpleQueue
from time import monotonic
from tkinter import filedialog

from timetra.db.repo import Repo
from timetra.io.exchange import (
    ADD,
    BOOK_ORDER,
    ERROR,
    KINDS,
    Kind,
    RowResult,
    apply_rows,
    book_kinds,
    export_table,
    export_workbook,
    import_workbook,
    kind_by_key,
    parse_rows,
    preview_workbook,
    template_help,
    template_workbook,
    workbook_help,
)
from timetra.io.grid import read_schedule_grid, write_schedule_grid
from timetra.io.tables import TableError, read_table, read_workbook, write_table, write_workbook
from timetra.ui.dialogs import info_dialog
from timetra.ui.import_loading import ImportLoading
from timetra.ui.theme import colors as c
from timetra.ui.widgets import Btn, DataTable, Scroll, Seg, Select, badge, label, note

PREVIEW_ROWS = 6
IMPORT_PAGE_SIZE = 25
ALL = "all"
GRID = "grid"
XLSX_ONLY = [("Excel (.xlsx)", "*.xlsx")]
FILE_TYPES = [
    ("Excel (.xlsx)", "*.xlsx"), ("Excel 97-2003 (.xls)", "*.xls"),
    ("Таблица CSV (.csv)", "*.csv"), ("Текст (.txt)", "*.txt"),
]
FORMATS = [
    (".xlsx", ".xlsx", "Файл Excel, подходит в большинстве случаев"), (".xls", ".xls", "Для старых версий Excel"),
    (".csv", ".csv", "Простая таблица для других программ"), (".txt", ".txt", "Обычный текст"),
]


@dataclass
class ExchangeState:
    direction: str = "export"
    export_kind: str = "grid"
    import_kind: str = BOOK_ORDER[0]
    fmt: str = ".xlsx"
    results: list[tuple[Kind, list[RowResult]]] | None = None  # по одному элементу на лист
    sheets: dict | None = None  # листы общего файла: при загрузке разбираются заново
    file_name: str = ""
    large_file: bool = False


class ExchangeScreen(tk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent, bg=c["bg"])
        self.app = app
        self.repo = app.repo
        self.state = app.exchange_state
        label(self, "Импорт и экспорт", 15, True, anchor="w").pack(fill="x")
        label(self, "Сохраните данные в файл или загрузите их из таблицы, которая у вас уже есть.", color="muted", anchor="w").pack(fill="x", pady=(0, 10))
        Seg(
            self, [("export", "Сохранить в файл"), ("import", "Загрузить из файла")],
            self.state.direction, self._set_direction,
        ).pack(anchor="w", pady=(0, 10))
        if self.state.direction == "export":
            self._build_export()
        else:
            self._build_import()

    def _set_direction(self, value):
        self.state.direction = value
        self.state.results = None
        self.state.sheets = None
        self.app.refresh()

    def _card(self):
        card = tk.Frame(self, bg=c["surface"], highlightthickness=1, highlightbackground=c["border"], padx=12, pady=10)
        card.pack(fill="x", pady=(0, 10))
        return card

    def _build_export(self):
        s = self.state
        card = self._card()
        row = tk.Frame(card, bg=c["surface"])
        row.pack(fill="x")
        label(row, "Что сохранить", 9, color="muted", bg="surface").pack(side="left", padx=(0, 6))
        Select(row, self._kind_items(), s.export_kind, self._set_export_kind, width=26).pack(side="left")
        if s.export_kind == GRID:
            Btn(row, "Сохранить файл", "save", self.save_export, "primary").pack(side="left", padx=(14, 0))
            label(
                card, "Оформленная таблица Excel для печати: дни и уроки по строкам, классы по столбцам, чётная и нечётная недели рядом. Такой файл можно потом загрузить обратно.",
                9, color="muted", bg="surface", anchor="w", wraplength=800, justify="left",
            ).pack(fill="x", pady=(8, 0))
            return
        if s.export_kind == ALL:
            Btn(row, "Сохранить файл", "save", self.save_export, "primary").pack(side="left", padx=(14, 0))
            self._build_book_summary(card)
            return
        kind = kind_by_key(s.export_kind)
        label(row, "Формат файла", 9, color="muted", bg="surface").pack(side="left", padx=(14, 6))
        Seg(row, FORMATS, s.fmt, self._set_format).pack(side="left")
        Btn(row, "Сохранить файл", "save", self.save_export, "primary").pack(side="left", padx=(14, 0))
        head, rows = export_table(self.repo, kind, self.app.version_id)
        label(card, f"Так будет выглядеть файл. Всего строк: {len(rows)}", 9, color="muted", bg="surface", anchor="w").pack(fill="x", pady=(8, 0))
        scroll = Scroll(self, horizontal=True)
        scroll.pack(fill="both", expand=True)
        if rows:
            preview = [{"id": i, "cells": list(r)} for i, r in enumerate(rows[:PREVIEW_ROWS])]
            DataTable(scroll.inner, head, preview).pack(fill="x", anchor="w")
        else:
            label(scroll.inner, "Пока нечего сохранять: здесь нет данных.", color="muted").pack(anchor="w", pady=10)

    def _kind_items(self):
        whole_files = [(GRID, "Общее расписание школы: сетка .xlsx"), (ALL, "Всё сразу: один файл .xlsx")]
        if self.state.direction == "import":
            return [(k.key, k.title) for k in book_kinds()] + whole_files
        return whole_files + [(k.key, k.title) for k in KINDS]

    def _build_book_summary(self, card):
        label(
            card, "Один файл Excel, каждый раздел на своём листе. Такой файл можно потом загрузить обратно.",
            9, color="muted", bg="surface", anchor="w",
        ).pack(fill="x", pady=(8, 0))
        scroll = Scroll(self)
        scroll.pack(fill="both", expand=True)
        rows = [
            {"id": i, "cells": [title, len(data)]}
            for i, (title, _head, data) in enumerate(export_workbook(self.repo, self.app.version_id))
        ]
        DataTable(scroll.inner, ["Лист", "Строк"], rows).pack(fill="x", anchor="w")

    def _set_export_kind(self, value):
        self.state.export_kind = value
        self.app.refresh()

    def _set_format(self, value):
        self.state.fmt = value
        self.app.refresh()

    def _save_grid(self, title, file_name, empty):
        path = filedialog.asksaveasfilename(
            parent=self.app, title=title, defaultextension=".xlsx", initialfile=file_name, filetypes=XLSX_ONLY,
        )
        if path:
            self.write_grid(Path(path), empty)

    def write_grid(self, path: Path, empty: bool):
        try:
            write_schedule_grid(self.repo, self.app.version_id, path, empty)
        except TableError as error:
            info_dialog(self.app, "Не удалось сохранить", str(error))
            return
        self.app.toast(f"Файл сохранён: {path.name}")

    def save_export(self):
        if self.state.export_kind == GRID:
            self._save_grid("Куда сохранить файл", "Расписание школы.xlsx", False)
            return
        if self.state.export_kind == ALL:
            path = filedialog.asksaveasfilename(
                parent=self.app, title="Куда сохранить файл", defaultextension=".xlsx",
                initialfile="Timetra - все данные.xlsx", filetypes=XLSX_ONLY,
            )
            if path:
                self._write_book(Path(path), export_workbook(self.repo, self.app.version_id))
            return
        kind = kind_by_key(self.state.export_kind)
        path = filedialog.asksaveasfilename(
            parent=self.app, title="Куда сохранить файл", defaultextension=self.state.fmt,
            initialfile=f"{kind.title}{self.state.fmt}", filetypes=self._file_types_first(self.state.fmt),
        )
        if path:
            self._write(Path(path), *export_table(self.repo, kind, self.app.version_id))

    def _write(self, path, head, rows, help_rows=None):
        try:
            write_table(path, head, rows, help_rows)
        except TableError as error:
            info_dialog(self.app, "Не удалось сохранить", str(error))
            return
        self.app.toast(f"Файл сохранён: {path.name}")

    def _write_book(self, path, sheets, help_rows=None):
        try:
            write_workbook(path, sheets, help_rows)
        except TableError as error:
            info_dialog(self.app, "Не удалось сохранить", str(error))
            return
        self.app.toast(f"Файл сохранён: {path.name}")

    def _file_types_first(self, fmt):
        return sorted(FILE_TYPES, key=lambda t: t[1] != f"*{fmt}")

    def _build_import(self):
        s = self.state
        card = self._card()
        row = tk.Frame(card, bg=c["surface"])
        row.pack(fill="x")
        label(row, "Что загрузить", 9, color="muted", bg="surface").pack(side="left", padx=(0, 6))
        Select(row, self._kind_items(), s.import_kind, self._set_import_kind, width=26).pack(side="left")
        Btn(
            row, "Скачать шаблон", "download", self.save_template,
            tooltip="Сохранить пустую таблицу с нужными столбцами. В Excel на втором листе есть пояснения",
        ).pack(side="left", padx=(14, 0))
        Btn(
            row, "Выбрать файл", "upload", self.choose_file,
            tooltip="Подойдут файлы .xlsx, .xls, .csv и .txt",
        ).pack(side="left", padx=(8, 0))
        if s.results is None:
            hint = {
                GRID: "Шаблон — сетка с вашими классами и звонками. Сначала заполните справочники и нагрузку: уроки из сетки сверяются с ними.",
                ALL: "Заполните нужные листы шаблона и загрузите файл. Пустые листы будут пропущены.",
            }.get(s.import_kind, "Заполните шаблон и загрузите его. При загрузке по частям идите по списку сверху вниз, начиная с кабинетов.")
            label(
                card, hint,
                9, color="muted", bg="surface", anchor="w", wraplength=800, justify="left",
            ).pack(fill="x", pady=(8, 0))
            return
        self._build_preview(card)

    def _set_import_kind(self, value):
        self.state.import_kind = value
        self.state.results = None
        self.state.sheets = None
        self.app.refresh()

    def save_template(self):
        if self.state.import_kind == GRID:
            self._save_grid("Куда сохранить шаблон", "Шаблон - расписание школы.xlsx", True)
            return
        if self.state.import_kind == ALL:
            path = filedialog.asksaveasfilename(
                parent=self.app, title="Куда сохранить шаблон", defaultextension=".xlsx",
                initialfile="Шаблон Timetra - все данные.xlsx", filetypes=XLSX_ONLY,
            )
            if path:
                self._write_book(Path(path), template_workbook(), workbook_help())
            return
        kind = kind_by_key(self.state.import_kind)
        path = filedialog.asksaveasfilename(
            parent=self.app, title="Куда сохранить шаблон", defaultextension=".xlsx",
            initialfile=f"Шаблон - {kind.title}.xlsx", filetypes=FILE_TYPES,
        )
        if path:
            self._write(Path(path), [col.title for col in kind.columns], [], template_help(kind))

    def choose_file(self):
        types = XLSX_ONLY if self.state.import_kind in (ALL, GRID) else [("Таблицы", "*.xlsx *.xls *.csv *.txt"), *FILE_TYPES]
        path = filedialog.askopenfilename(parent=self.app, title="Выберите файл", filetypes=types)
        if path:
            self.load_file(Path(path))

    def _import_job(self, filename, stage, large, work):
        db_path = self.repo.conn.execute("PRAGMA database_list").fetchone()[2]
        seed = None if db_path else self.repo.snapshot()
        stages = SimpleQueue()

        def run():
            with closing(sqlite3.connect(db_path or ":memory:")) as conn:
                conn.row_factory = sqlite3.Row
                repo = Repo(conn)
                if seed is not None:
                    repo.restore(seed)
                conn.execute("PRAGMA foreign_keys = ON")
                return work(repo, stages.put)

        overlay = ImportLoading(self, filename, large=large, stage=stage)
        overlay.place(relwidth=1, relheight=1)
        overlay.lift()
        focus = self.focus_get()
        overlay.focus_set()
        overlay.bind("<KeyPress>", lambda _event: "break")
        overlay.grab_set()
        app = self.app
        close_command = app.protocol("WM_DELETE_WINDOW")
        app.tk.call("wm", "protocol", app._w, "WM_DELETE_WINDOW", "bell")
        started = monotonic()
        # Циклические ссылки старых виджетов должны освобождаться в потоке Tk.
        collect_after = gc.isenabled()
        gc.disable()
        try:
            with ThreadPoolExecutor(max_workers=1) as executor:
                future = executor.submit(run)
                complete = tk.BooleanVar(self)

                def poll():
                    nonlocal large
                    if future.done():
                        complete.set(True)
                        return
                    if not large and monotonic() - started > 1:
                        overlay.set_large()
                        large = True
                    try:
                        while True:
                            overlay.set_stage(stages.get_nowait())
                    except Empty:
                        pass
                    overlay.after(20, poll)

                overlay.after_idle(poll)
                self.wait_variable(complete)
                return future.result()
        finally:
            if collect_after:
                gc.enable()
            app.tk.call("wm", "protocol", app._w, "WM_DELETE_WINDOW", close_command)
            overlay.destroy()
            if focus is not None and focus.winfo_exists():
                focus.focus_set()

    def load_file(self, path: Path):
        s = self.state
        key, version = s.import_kind, self.app.version_id

        def preview(repo, stage):
            if key == ALL:
                sheets = read_workbook(path)
                stage("Проверяем листы")
                return preview_workbook(repo, sheets, version), sheets
            kind = kind_by_key("schedule" if key == GRID else key)
            table = read_schedule_grid(path) if key == GRID else ExchangeScreen._single_table(path, kind)
            stage("Проверяем строки")
            return [(kind, parse_rows(repo, kind, table, version))], None

        try:
            s.large_file = path.stat().st_size >= 1024 * 1024
            s.results, s.sheets = self._import_job(path.name, "Читаем файл", s.large_file, preview)
        except (OSError, TableError, sqlite3.Error) as error:
            s.results, s.sheets = None, None
            self.app.refresh()
            info_dialog(self.app, "Не удалось прочитать файл", str(error))
            return
        s.file_name = path.name
        self.app.refresh()

    @staticmethod
    def _single_table(path, kind):
        # в общем файле берём лист нужного раздела, а не просто первый
        if path.suffix.lower() == ".xlsx":
            sheets = read_workbook(path)
            if kind.title.lower() in sheets:
                return sheets[kind.title.lower()]
        return read_table(path)

    def _build_preview(self, card):
        s = self.state
        total = sum(len(rows) for _, rows in s.results)
        ready = sum(r.status == ADD for _, rows in s.results for r in rows)
        errors = sum(r.status == ERROR for _, rows in s.results for r in rows)
        row = tk.Frame(card, bg=c["surface"])
        row.pack(fill="x", pady=(8, 0))
        Btn(row, "Отмена", None, self.cancel_import).pack(side="right")
        Btn(row, f"Загрузить строк: {ready}", "check", self.apply_import, "primary", disabled=not ready).pack(side="right", padx=(0, 8))
        label(row, s.file_name, bg="surface", anchor="w").pack(side="left", fill="x", expand=True, padx=(0, 10))
        if errors:
            text = f"Строк с ошибками: {errors}. Они не будут загружены. Исправьте их в файле и загрузите файл ещё раз."
            note(card, text, "warning").pack(fill="x", pady=(8, 0))
        elif not total:
            note(card, "В файле нет строк с данными, только заголовок.", "neutral").pack(fill="x", pady=(8, 0))
        if not total:
            return
        pager = tk.Frame(card, bg=c["surface"])
        pages = (total + IMPORT_PAGE_SIZE - 1) // IMPORT_PAGE_SIZE
        if pages > 1:
            pager.pack(fill="x", pady=(6, 0))
        scroll = Scroll(self, horizontal=True)
        scroll.pack(fill="both", expand=True)

        def show_page(page):
            for child in (*pager.winfo_children(), *scroll.inner.winfo_children()):
                child.destroy()
            if pages > 1:
                label(pager, f"Страница {page + 1} из {pages}", bg="surface").pack(side="left")
                for text, target in (("Назад", page - 1), ("Далее", page + 1), ("В конец", pages - 1)):
                    Btn(pager, text, command=lambda n=target: show_page(n),
                        disabled=not 0 <= target < pages or target == page).pack(side="left", padx=(6, 0))
            start = page * IMPORT_PAGE_SIZE
            for kind, rows in s.results:
                visible = rows[max(0, start):max(0, start + IMPORT_PAGE_SIZE)]
                if visible:
                    if len(s.results) > 1:
                        label(scroll.inner, kind.title, 10, True, anchor="w").pack(fill="x", pady=(8, 4))
                    self._build_sheet_preview(scroll.inner, kind, visible)
                start -= len(rows)
            scroll.canvas.yview_moveto(0)

        show_page(0)

    def _build_sheet_preview(self, parent, kind, results):
        head = [col.title for col in kind.columns]
        filled = [i for i in range(len(head)) if any(r.values[i] for r in results)]
        rows = []
        for i, r in enumerate(results):
            status = {ADD: "ok", ERROR: "conflict"}.get(r.status, "warning")
            cells = [r.values[n] for n in filled]
            cells.append(lambda holder, t=r.message, k=status: badge(holder, t, k))
            rows.append({"id": i, "cells": cells})
        DataTable(parent, [*[head[n] for n in filled], "Результат"], rows).pack(fill="x", anchor="w")

    def cancel_import(self):
        self.state.results = None
        self.state.sheets = None
        self.app.refresh()

    def apply_import(self):
        s = self.state
        results, sheets, version = s.results, s.sheets, self.app.version_id
        if not results:
            return

        def apply(repo, stage):
            with repo.exclusive_snapshot():
                before = repo.snapshot()
                if sheets is not None:
                    done = import_workbook(repo, sheets, version)
                    count = sum(r.status == ADD for _, rows in done for r in rows)
                else:
                    count = apply_rows(repo, results[0][1])
                repo.conn.commit()
                memory = not repo.conn.execute("PRAGMA database_list").fetchone()[2]
                return before, count, repo.snapshot_digest(), repo.snapshot() if memory else None

        large = s.large_file or sum(len(rows) for _, rows in results) >= 500
        try:
            snapshot, count, digest, updated = self._import_job(s.file_name, "Загружаем данные", large, apply)
            if updated is not None:
                self.repo.restore(updated)
        except (OSError, TableError, sqlite3.Error) as error:
            info_dialog(self.app, "Не удалось загрузить данные", str(error))
            return
        self.app.remember_undo(snapshot, digest)
        s.results, s.sheets = None, None
        self.app.refresh()
        self.app.toast(f"Загружено строк: {count}", can_undo=True)
