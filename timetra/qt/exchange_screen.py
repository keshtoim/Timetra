import sqlite3
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QBoxLayout,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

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

from .combo import ComboBox
from .import_loading import ImportLoading
from .row_outline import Table
from .theme import colors as c

PREVIEW_ROWS = 6
IMPORT_PAGE_SIZE = 25
ALL = "all"
GRID = "grid"
XLSX_ONLY = [("Excel (.xlsx)", "*.xlsx")]
FILE_TYPES = [
    ("Excel (.xlsx)", "*.xlsx"),
    ("Excel 97-2003 (.xls)", "*.xls"),
    ("Таблица CSV (.csv)", "*.csv"),
    ("Текст (.txt)", "*.txt"),
]
FORMATS = [
    (".xlsx", ".xlsx", "Файл Excel, подходит в большинстве случаев"),
    (".xls", ".xls", "Для старых версий Excel"),
    (".csv", ".csv", "Простая таблица для других программ"),
    (".txt", ".txt", "Обычный текст"),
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


def _button(row, text, action, primary=False, tip=""):
    button = QPushButton(text)
    if primary:
        button.setProperty("kind", "primary")
    button.setToolTip(tip)
    button.clicked.connect(action)
    row.addWidget(button)
    return button


def _segments(row, items, selected, callback):
    for key, text, *tip in items:
        button = _button(row, text, lambda checked, k=key: callback(k), tip=tip[0] if tip else "")
        button.setCheckable(True)
        button.setChecked(key == selected)


def _hint(layout, text):
    label = QLabel(text)
    label.setObjectName("muted")
    label.setWordWrap(True)
    layout.addWidget(label)
    return label


def _table(head, rows):
    table = Table(len(rows), len(head))
    table.setHorizontalHeaderLabels(head)
    table.verticalHeader().hide()
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    for i, row in enumerate(rows):
        for j, value in enumerate(row):
            cell = QTableWidgetItem(str(value))
            cell.setToolTip(cell.text())
            table.setItem(i, j, cell)
    table.horizontalHeader().setMaximumSectionSize(550)
    table.resizeColumnsToContents()
    table.horizontalHeader().setStretchLastSection(True)
    return table


def _filters(types):
    return ";;".join(f"{label} ({pattern})" for label, pattern in types)


class ExchangeScreen(QWidget):
    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.repo = app.repo
        self.state = app.exchange_state
        self.body = QVBoxLayout(self)
        title = QLabel("Импорт и экспорт")
        title.setObjectName("title")
        self.body.addWidget(title)
        _hint(self.body, "Сохраните данные в файл или загрузите их из таблицы, которая у вас уже есть.")
        tabs = QHBoxLayout()
        self.body.addLayout(tabs)
        _segments(
            tabs,
            [("export", "Сохранить в файл"), ("import", "Загрузить из файла")],
            self.state.direction,
            self._set_direction,
        )
        tabs.addStretch()
        panel = QFrame()
        panel.setObjectName("panel")
        self.body.addWidget(panel)
        self.card = QVBoxLayout(panel)
        self.toolbar = QBoxLayout(QBoxLayout.Direction.TopToBottom)
        self.card.addLayout(self.toolbar)
        selector = QHBoxLayout()
        self.toolbar.addLayout(selector)
        exporting = self.state.direction == "export"
        _hint(selector, "Что сохранить" if exporting else "Что загрузить")
        combo = ComboBox()
        combo.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        combo.setMinimumWidth(145)
        combo.setMaximumWidth(350)
        for key, title in self._kind_items():
            combo.addItem(title, key)
        combo.setCurrentIndex(combo.findData(self.state.export_kind if exporting else self.state.import_kind))
        callback = self._set_export_kind if exporting else self._set_import_kind
        combo.currentIndexChanged.connect(lambda index: callback(combo.itemData(index)))
        selector.addWidget(combo, 1)
        self.action_row = QHBoxLayout()
        self.toolbar.addLayout(self.action_row)
        if exporting:
            self._build_export()
        else:
            self._build_import()
        self.action_row.addStretch()
        if (exporting and self.state.export_kind == GRID) or (not exporting and self.state.results is None):
            self.body.addStretch()

    def resizeEvent(self, event):
        compact = self.width() < self.action_row.minimumSize().width() + 390
        self.toolbar.setDirection(QBoxLayout.Direction.TopToBottom if compact else QBoxLayout.Direction.LeftToRight)
        super().resizeEvent(event)

    def _set_direction(self, value):
        self.state.direction = value
        self.cancel_import()

    def _build_export(self):
        s = self.state
        if s.export_kind not in (GRID, ALL):
            _hint(self.action_row, "Формат файла")
            _segments(self.action_row, FORMATS, s.fmt, self._set_format)
        _button(self.action_row, "Сохранить файл", self.save_export, primary=True)
        if s.export_kind == GRID:
            _hint(
                self.card,
                "Оформленная таблица Excel для печати: дни и уроки по строкам, классы по столбцам, "
                "чётная и нечётная недели рядом. Такой файл можно потом загрузить обратно.",
            )
        elif s.export_kind == ALL:
            _hint(self.card, "Один файл Excel, каждый раздел на своём листе. Такой файл можно потом загрузить обратно.")
            sheets = export_workbook(self.repo, self.app.version_id)
            self.body.addWidget(_table(["Лист", "Строк"], [(title, len(rows)) for title, _, rows in sheets]), 1)
        else:
            head, rows = export_table(self.repo, kind_by_key(s.export_kind), self.app.version_id)
            _hint(self.card, f"Так будет выглядеть файл. Всего строк: {len(rows)}")
            if rows:
                self.body.addWidget(_table(head, rows[:PREVIEW_ROWS]), 1)
            else:
                _hint(self.body, "Пока нечего сохранять: здесь нет данных.")
                self.body.addStretch()

    def _kind_items(self):
        whole_files = [(GRID, "Общее расписание школы: сетка .xlsx"), (ALL, "Всё сразу: один файл .xlsx")]
        if self.state.direction == "import":
            return [(k.key, k.title) for k in book_kinds()] + whole_files
        return whole_files + [(k.key, k.title) for k in KINDS]

    def _set_export_kind(self, value):
        self.state.export_kind = value
        self.app.refresh()

    def _set_format(self, value):
        self.state.fmt = value
        self.app.refresh()

    def _save_path(self, title, filename, types=XLSX_ONLY):
        path, selected = QFileDialog.getSaveFileName(self, title, filename, _filters(types))
        if not path:
            return None
        result = Path(path)
        if not result.suffix:
            ext = next(
                (pattern[1:] for _, pattern in types if selected.endswith(f"({pattern})")), Path(filename).suffix
            )
            result = result.with_suffix(ext)
        return result

    def write_grid(self, path: Path, empty: bool):
        self._save(path, write_schedule_grid, self.repo, self.app.version_id, path, empty)

    def _save(self, path, writer, *args):
        try:
            writer(*args)
        except (OSError, TableError) as error:
            QMessageBox.warning(self.app, "Не удалось сохранить", str(error))
            return
        self.app.toast(f"Файл сохранён: {path.name}")

    def save_export(self):
        title = "Куда сохранить файл"
        key = self.state.export_kind
        if key == GRID:
            if path := self._save_path(title, "Расписание школы.xlsx"):
                self.write_grid(path, False)
        elif key == ALL:
            if path := self._save_path(title, "Timetra - все данные.xlsx"):
                self._save(path, write_workbook, path, export_workbook(self.repo, self.app.version_id))
        else:
            kind = kind_by_key(key)
            fmt = self.state.fmt
            types = sorted(FILE_TYPES, key=lambda t: t[1] != f"*{fmt}")
            if path := self._save_path(title, f"{kind.title}{fmt}", types):
                self._save(path, write_table, path, *export_table(self.repo, kind, self.app.version_id))

    def _build_import(self):
        s = self.state
        _button(
            self.action_row,
            "Скачать шаблон",
            self.save_template,
            tip="Сохранить пустую таблицу с нужными столбцами. В Excel на втором листе есть пояснения",
        )
        _button(
            self.action_row,
            "Выбрать файл",
            self.choose_file,
            tip="Подойдут файлы .xlsx" if s.import_kind in (ALL, GRID) else "Подойдут файлы .xlsx, .xls, .csv и .txt",
        )
        if s.results is None:
            hint = {
                GRID: "Шаблон — сетка с вашими классами и звонками. Сначала заполните справочники и нагрузку: уроки из сетки сверяются с ними.",
                ALL: "Заполните нужные листы шаблона и загрузите файл. Пустые листы будут пропущены.",
            }.get(
                s.import_kind,
                "Заполните шаблон и загрузите его. При загрузке по частям идите по списку сверху вниз, начиная с кабинетов.",
            )
            _hint(self.card, hint)
        else:
            self._build_preview()

    def _set_import_kind(self, value):
        self.state.import_kind = value
        self.cancel_import()

    def save_template(self):
        title = "Куда сохранить шаблон"
        key = self.state.import_kind
        if key == GRID:
            if path := self._save_path(title, "Шаблон - расписание школы.xlsx"):
                self.write_grid(path, True)
        elif key == ALL:
            if path := self._save_path(title, "Шаблон Timetra - все данные.xlsx"):
                self._save(path, write_workbook, path, template_workbook(), workbook_help())
        else:
            kind = kind_by_key(key)
            if path := self._save_path(title, f"Шаблон - {kind.title}.xlsx", FILE_TYPES):
                self._save(path, write_table, path, [col.title for col in kind.columns], [], template_help(kind))

    def choose_file(self):
        types = (
            XLSX_ONLY
            if self.state.import_kind in (ALL, GRID)
            else [("Таблицы", "*.xlsx *.xls *.csv *.txt"), *FILE_TYPES]
        )
        path, _ = QFileDialog.getOpenFileName(self, "Выберите файл", "", _filters(types))
        if path:
            self.load_file(Path(path))

    def _import_job(self, filename, stage, large, work):
        db_path = self.repo.conn.execute("PRAGMA database_list").fetchone()[2]
        seed = None if db_path else self.repo.snapshot()

        def run(stage):
            with closing(sqlite3.connect(db_path or ":memory:")) as conn:
                conn.row_factory = sqlite3.Row
                repo = Repo(conn)
                if seed is not None:
                    repo.restore(seed)
                conn.execute("PRAGMA foreign_keys = ON")
                return work(repo, stage)

        return ImportLoading(self, filename, large=large, stage=stage).run(run)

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
            QMessageBox.warning(self.app, "Не удалось прочитать файл", str(error))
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

    def _build_preview(self):
        s = self.state
        total = sum(len(rows) for _, rows in s.results)
        ready = sum(r.status == ADD for _, rows in s.results for r in rows)
        errors = sum(r.status == ERROR for _, rows in s.results for r in rows)
        row = QHBoxLayout()
        self.card.addLayout(row)
        name = QLabel()
        name.setTextFormat(Qt.TextFormat.PlainText)
        name.setText(s.file_name)
        name.setToolTip(s.file_name)
        name.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        row.addWidget(name, 1)
        _button(row, f"Загрузить строк: {ready}", self.apply_import, primary=True).setEnabled(bool(ready))
        _button(row, "Отмена", self.cancel_import)
        if errors:
            text = f"Строк с ошибками: {errors}. Они не будут загружены. Исправьте их в файле и загрузите файл ещё раз."
            warning = _hint(self.card, text)
            warning.setStyleSheet(f"color:{c['warn']}; background:{c['warn_soft']}; padding:6px")
        if not total:
            _hint(self.card, "В файле нет строк с данными, только заголовок.")
            self.body.addStretch()
            return
        self.pages = (total + IMPORT_PAGE_SIZE - 1) // IMPORT_PAGE_SIZE
        if self.pages > 1:
            pager = QHBoxLayout()
            self.card.addLayout(pager)
            self.page_label = QLabel()
            pager.addWidget(self.page_label)
            self.back = _button(pager, "Назад", lambda: self._show_page(self.page - 1))
            self.forward = _button(pager, "Далее", lambda: self._show_page(self.page + 1))
            self.last = _button(pager, "В конец", lambda: self._show_page(self.pages - 1))
            pager.addStretch()
        self.preview_scroll = QScrollArea()
        self.preview_scroll.setWidgetResizable(True)
        self.body.addWidget(self.preview_scroll, 1)
        self._show_page(0)

    def _show_page(self, page):
        self.page = page
        if self.pages > 1:
            self.page_label.setText(f"Страница {page + 1} из {self.pages}")
            self.back.setEnabled(page > 0)
            self.forward.setEnabled(page < self.pages - 1)
            self.last.setEnabled(page < self.pages - 1)
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 0, 0)
        start = page * IMPORT_PAGE_SIZE
        for kind, rows in self.state.results:
            visible = rows[max(0, start) : max(0, start + IMPORT_PAGE_SIZE)]
            if visible:
                if len(self.state.results) > 1:
                    layout.addWidget(QLabel(kind.title))
                layout.addWidget(self._sheet_preview(kind, visible))
            start -= len(rows)
        layout.addStretch()
        self.preview_scroll.setWidget(content)
        self.preview_scroll.verticalScrollBar().setValue(0)

    @staticmethod
    def _sheet_preview(kind, results):
        head = [col.title for col in kind.columns]
        filled = [i for i in range(len(head)) if any(r.values[i] for r in results)]
        head = [head[n] for n in filled] + ["Результат"]
        rows = [[r.values[n] for n in filled] + [r.message] for r in results]
        table = _table(head, rows)
        for i, result in enumerate(results):
            status = {ADD: "ok", ERROR: "conflict"}.get(result.status, "warn")
            cell = table.item(i, len(filled))
            assert cell is not None
            cell.setForeground(QColor(c[status]))
            cell.setBackground(QColor(c[status + "_soft"]))
        table.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        table.setFixedHeight(
            table.verticalHeader().length()
            + table.horizontalHeader().sizeHint().height()
            + table.horizontalScrollBar().sizeHint().height()
            + 2 * table.frameWidth()
        )
        return table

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
            QMessageBox.warning(self.app, "Не удалось загрузить данные", str(error))
            return
        self.app.remember_undo(snapshot, digest)
        s.results, s.sheets = None, None
        self.app.refresh()
        self.app.toast(f"Загружено строк: {count}", can_undo=True)
