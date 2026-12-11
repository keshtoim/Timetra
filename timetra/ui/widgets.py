import tkinter as tk
from collections.abc import Callable, Hashable
from dataclasses import dataclass
from tkinter import ttk
from typing import cast

from timetra.ui.motion import Transition
from timetra.ui.theme import colors as c
from timetra.ui.theme import font, icon_font

# коды значков шрифта Segoe MDL2 Assets
ICONS = {
    "calendar": "", "warning": "", "book": "", "list": "", "swap": "",
    "settings": "", "help": "", "add": "", "edit": "", "delete": "",
    "undo": "", "check": "", "close": "", "copy": "", "star": "",
    "upload": "", "download": "", "wand": "", "save": "",
    "replace": "", "collapse": "", "expand": "", "day": "", "people": "", "home": "",
}

tips_enabled = True
_TIP_DELAY_MS = 500
RADIUS = 7
CORNER_SAMPLES = 4
SEG_GAP = 3


def set_tips_enabled(value: bool) -> None:
    global tips_enabled
    tips_enabled = value


class Tooltip:
    def __init__(self, widget: tk.Misc, text: str) -> None:
        self.widget = widget
        self.text = text
        self.window = None
        self.job = None
        widget.bind("<Enter>", self._schedule, add="+")
        widget.bind("<Leave>", self._hide, add="+")
        widget.bind("<ButtonPress>", self._hide, add="+")
        widget.bind("<Destroy>", self._hide, add="+")

    def _schedule(self, _event=None):
        if tips_enabled and self.text and not self.job:
            self.job = self.widget.after(_TIP_DELAY_MS, self._show)

    def _show(self):
        self.job = None
        if not self.widget.winfo_exists():
            return
        self.window = tk.Toplevel(self.widget)
        self.window.wm_overrideredirect(True)
        self.window.attributes("-topmost", True)
        tk.Label(
            self.window, text=self.text, bg=c["tip_bg"], fg=c["tip_fg"], font=font(9),
            padx=8, pady=4, wraplength=300, justify="left",
        ).pack()
        x = self.widget.winfo_rootx()
        y = self.widget.winfo_rooty() + self.widget.winfo_height() + 4
        self.window.wm_geometry(f"+{x}+{y}")

    def _hide(self, _event=None):
        if self.job:
            self.widget.after_cancel(self.job)
            self.job = None
        if self.window:
            self.window.destroy()
            self.window = None


def tip(widget: tk.Misc, text: str | None) -> None:
    if text:
        Tooltip(widget, text)


def _blend(a: str, b: str, share: float) -> str:
    channels = [int(a[i:i + 2], 16) * share + int(b[i:i + 2], 16) * (1 - share) for i in (1, 3, 5)]
    return "#%02x%02x%02x" % tuple(round(x) for x in channels)


def _corner_image(widget, right: bool, bottom: bool, fill: str, border: str, outside: str) -> tk.PhotoImage:
    """Угол со сглаживанием: у Canvas его нет, скруглённый полигон получается зубчатым."""
    cache = widget._root().__dict__.setdefault("round_corners", {})
    key = (right, bottom, fill, border, outside)
    if key in cache:
        return cache[key]
    samples = range(CORNER_SAMPLES)
    rows = []
    for y in range(RADIUS):
        row = []
        for x in range(RADIUS):
            inner = edge = 0
            for sy in samples:
                for sx in samples:
                    dx = RADIUS - (x + (sx + 0.5) / CORNER_SAMPLES)
                    dy = RADIUS - (y + (sy + 0.5) / CORNER_SAMPLES)
                    distance = (dx * dx + dy * dy) ** 0.5
                    if distance <= RADIUS - 1:
                        inner += 1
                    elif distance <= RADIUS:
                        edge += 1
            total = CORNER_SAMPLES * CORNER_SAMPLES
            color = _blend(fill, outside, inner / total)
            if edge:
                # доля рамки поверх уже смешанного цвета
                color = _blend(border, color, edge / total)
            row.append(color)
        rows.append(row[::-1] if right else row)
    if bottom:
        rows.reverse()
    image = tk.PhotoImage(master=widget._root(), width=RADIUS, height=RADIUS)
    image.put(" ".join("{" + " ".join(row) + "}" for row in rows))
    cache[key] = image
    return image


class RoundFrame(tk.Canvas):
    """Контейнер со скруглёнными углами. Содержимое должно отступать от краёв, иначе закроет углы."""

    def __init__(self, parent, fill, border, **kw):
        super().__init__(parent, bg=parent.cget("bg"), highlightthickness=0, width=1, height=1, **kw)
        self.fill_color, self.border_color = fill, border
        self.bind("<Configure>", lambda _e: self._draw())

    def _draw(self):
        self.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        if w < RADIUS * 2 or h < RADIUS * 2:
            return
        fill, border, outside = self.fill_color, self.border_color, self.cget("bg")
        self.create_rectangle(RADIUS, 0, w - RADIUS, h, fill=fill, outline="")
        self.create_rectangle(0, RADIUS, w, h - RADIUS, fill=fill, outline="")
        self.create_line(RADIUS, 0, w - RADIUS, 0, fill=border)
        self.create_line(RADIUS, h - 1, w - RADIUS, h - 1, fill=border)
        self.create_line(0, RADIUS, 0, h - RADIUS, fill=border)
        self.create_line(w - 1, RADIUS, w - 1, h - RADIUS, fill=border)
        for right in (False, True):
            for bottom in (False, True):
                x, y = w - RADIUS if right else 0, h - RADIUS if bottom else 0
                image = _corner_image(self, right, bottom, fill, border, outside)
                self.create_image(x, y, image=image, anchor="nw")

    def paint(self, fill=None, border=None):
        self.fill_color = fill or self.fill_color
        self.border_color = border or self.border_color
        for child in self.winfo_children():
            if isinstance(child, tk.Label):
                child.configure(bg=self.fill_color)
        self._draw()


class Btn(RoundFrame):
    """Кнопка со значком и подписью: у tk.Button нет разных шрифтов для значка и текста."""

    def __init__(self, parent, text, icon=None, command=None, kind="normal", tooltip=None, disabled=False):
        palette = {
            "normal": (c["surface"], c["text"], c["border"]),
            "primary": (c["accent"], c["on_accent"], c["accent"]),
            "danger": (c["surface"], c["conflict"], c["conflict"]),
        }[kind]
        self.bg_color, fg, border = palette
        self.command = None if disabled else command
        if disabled:
            fg = c["muted"]
        super().__init__(parent, self.bg_color, border, takefocus=not disabled, cursor="arrow" if disabled else "hand2")
        self.parts = [self]
        if icon:
            label = tk.Label(self, text=ICONS[icon], font=icon_font(), bg=self.bg_color, fg=fg)
            label.pack(side="left", padx=(9, 0), pady=4)
            self.parts.append(label)
        label = tk.Label(self, text=text, font=font(10, kind == "primary"), bg=self.bg_color, fg=fg)
        label.pack(side="left", padx=(5 if icon else 10, 10), pady=4)
        self.parts.append(label)
        self.hover_color = self.bg_color if kind == "primary" or disabled else c["hover"]
        for part in self.parts:
            part.bind("<ButtonRelease-1>", self._click)
            part.bind("<Enter>", lambda _e: self.paint(self.hover_color))
            part.bind("<Leave>", lambda _e: self.paint(self.bg_color))
        self.bind("<Return>", self._click)
        self.bind("<space>", self._click)
        self.bind("<FocusIn>", lambda _e: self.paint(border=c["accent"]))
        self.bind("<FocusOut>", lambda _e: self.paint(border=border))
        tip(self, tooltip)

    def _click(self, _event=None):
        if self.command:
            self.command()


class _TabStrip(tk.Frame):
    def __init__(self, parent, **kw):
        super().__init__(parent, bg=parent.cget("bg"), **kw)
        self.selected_box: RoundFrame | None = None

    def animate_selection(self):
        box = self.selected_box
        if box is None:
            return
        surface, accent = c["surface"], c["accent"]

        def tint(progress):
            # Оставляем вкладку выделенной уже на первом кадре, чтобы надпись не теряла контраст.
            color = accent if progress == 1 else _blend(accent, surface, 0.84 + 0.16 * progress)
            box.paint(color, color)

        Transition(box).start(tint)


class Seg(_TabStrip):
    """Группа кнопок, из которых выбрана одна."""

    def __init__(self, parent, options, value, command):
        super().__init__(parent, highlightthickness=0)
        for i, option in enumerate(options):
            val, text, *rest = option
            selected = val == value
            fill = c["accent"] if selected else c["surface"]
            box = RoundFrame(self, fill, c["accent"] if selected else c["border"], cursor="hand2")
            if selected:
                self.selected_box = box
            box.grid(row=0, column=i, padx=(0, 0 if i == len(options) - 1 else SEG_GAP))
            label = tk.Label(
                box, text=text, font=font(10, selected), takefocus=True, bg=fill,
                fg=c["on_accent"] if selected else c["text"],
            )
            label.pack(padx=10, pady=4)
            handler = lambda _e, v=val: command(v)
            for part in (box, label):
                part.bind("<ButtonRelease-1>", handler)
                if not selected:
                    part.bind("<Enter>", lambda _e, b=box: b.paint(c["hover"]))
                    part.bind("<Leave>", lambda _e, b=box: b.paint(c["surface"]))
            label.bind("<Return>", handler)
            label.bind("<space>", handler)
            tip(label, rest[0] if rest else None)


class ViewTabs(_TabStrip):
    """Крупные вкладки с пояснением: выбор вида нельзя пропустить, как маленькую кнопку в ряду."""

    def __init__(self, parent, options, value, command):
        super().__init__(parent)
        for i, (val, icon, title, hint) in enumerate(options):
            selected = val == value
            fill = c["accent"] if selected else c["surface"]
            fg = c["on_accent"] if selected else c["text"]
            sub_fg = c["on_accent"] if selected else c["muted"]
            box = RoundFrame(self, fill, c["accent"] if selected else c["border"], cursor="hand2")
            if selected:
                self.selected_box = box
            box.grid(row=0, column=i, sticky="nsew", padx=(0, 0 if i == len(options) - 1 else SEG_GAP * 2))
            self.columnconfigure(i, weight=1, uniform="tabs")
            glyph = tk.Label(box, text=ICONS[icon], font=icon_font(15), fg=fg, bg=fill)
            glyph.grid(row=0, column=0, rowspan=2, padx=(11, 8), pady=7)
            name = tk.Label(box, text=title, font=font(11, True), fg=fg, bg=fill, anchor="w", takefocus=True)
            name.grid(row=0, column=1, sticky="sw", padx=(0, 8), pady=(7, 0))
            sub = tk.Label(box, text=hint, font=font(8), fg=sub_fg, bg=fill, anchor="w")
            sub.grid(row=1, column=1, sticky="nw", padx=(0, 8), pady=(0, 7))
            handler = lambda _e, v=val: command(v)
            for part in (box, glyph, name, sub):
                part.bind("<ButtonRelease-1>", handler)
                if not selected:
                    part.bind("<Enter>", lambda _e, b=box: b.paint(c["hover"]))
                    part.bind("<Leave>", lambda _e, b=box: b.paint(c["surface"]))
            name.bind("<Return>", handler)
            name.bind("<space>", handler)


class Select(ttk.Combobox):
    """Выпадающий список, работающий со значениями, а не с подписями."""

    def __init__(self, parent, items, value=None, command=None, width=None, tooltip=None):
        self.items = list(items)
        labels = [label for _v, label in self.items]
        width = width or min(40, max([len(label) for label in labels] + [8]) + 2)
        super().__init__(parent, values=labels, state="readonly", width=width, font=font())
        self.set_value(value)
        if command:
            self.bind("<<ComboboxSelected>>", lambda _e: command(self.value()))
        # колесо мыши иначе незаметно меняет значение при прокрутке страницы
        self.bind("<MouseWheel>", lambda _e: "break")
        tip(self, tooltip)

    def set_value(self, value):
        for i, (val, _label) in enumerate(self.items):
            if val == value:
                self.current(i)
                return
        if self.items:
            self.current(0)

    def value(self):
        index = self.current()
        return self.items[index][0] if index >= 0 else None


def label(parent, text, size=10, bold=False, color="text", bg="bg", **kw):
    return tk.Label(parent, text=text, font=font(size, bold), fg=c[color], bg=c[bg], **kw)


def icon_label(parent, icon, color="text", bg="bg", size=11):
    return tk.Label(parent, text=ICONS[icon], font=icon_font(size), fg=c[color], bg=c[bg])


def badge(parent, text, kind="neutral", icon=None):
    fg, bg = {
        "conflict": (c["conflict"], c["conflict_soft"]), "warning": (c["warn"], c["warn_soft"]),
        "ok": (c["ok"], c["ok_soft"]), "neutral": (c["muted"], c["hover"]),
    }[kind]
    frame = tk.Frame(parent, bg=bg)
    if icon:
        tk.Label(frame, text=ICONS[icon], font=icon_font(9), fg=fg, bg=bg).pack(side="left", padx=(6, 0))
    tk.Label(frame, text=text, font=font(9, True), fg=fg, bg=bg, padx=6, pady=1).pack(side="left")
    return frame


def note(parent, text, kind="neutral", bg_parent=None):
    fg, bg = {
        "conflict": (c["conflict"], c["conflict_soft"]), "warning": (c["warn"], c["warn_soft"]),
        "ok": (c["ok"], c["ok_soft"]), "neutral": (c["muted"], c["hover"]),
    }[kind]
    frame = tk.Frame(parent, bg=bg)
    glyph = {"conflict": "warning", "warning": "warning", "ok": "check", "neutral": "help"}[kind]
    tk.Label(frame, text=ICONS[glyph], font=icon_font(10), fg=fg, bg=bg).pack(side="left", padx=(8, 0), pady=5, anchor="n")
    tk.Label(
        frame, text=text, font=font(10), fg=fg, bg=bg, wraplength=420, justify="left", padx=6, pady=5,
    ).pack(side="left", fill="x")
    return frame


class Scroll(tk.Frame):
    """Прокручиваемая область. Колесо мыши обрабатывает общий обработчик в App."""

    def __init__(self, parent, horizontal=False, bg="bg", **kw):
        super().__init__(parent, bg=c[bg], **kw)
        self.canvas = tk.Canvas(self, bg=c[bg], highlightthickness=0)
        self.inner = tk.Frame(self.canvas, bg=c[bg])
        self.window = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.vbar = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self.vbar.set)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.vbar.grid(row=0, column=1, sticky="ns")
        self.horizontal = horizontal
        if horizontal:
            self.hbar = ttk.Scrollbar(self, orient="horizontal", command=self.canvas.xview)
            self.canvas.configure(xscrollcommand=self.hbar.set)
            self.hbar.grid(row=1, column=0, sticky="ew")
        self.rowconfigure(0, weight=1)
        self.columnconfigure(0, weight=1)
        self.inner.bind("<Configure>", self._on_inner)
        self.canvas.bind("<Configure>", self._on_canvas)

    def _on_inner(self, _event):
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def _on_canvas(self, event):
        # без горизонтальной прокрутки содержимое занимает всю ширину
        width = max(event.width, self.inner.winfo_reqwidth()) if self.horizontal else event.width
        self.canvas.itemconfigure(self.window, width=width)

    def wheel(self, delta, shift=False):
        step = -1 if delta > 0 else 1
        if shift and self.horizontal:
            self.canvas.xview_scroll(step * 3, "units")
        elif self.inner.winfo_reqheight() > self.canvas.winfo_height():
            self.canvas.yview_scroll(step * 3, "units")

    def position(self):
        return self.canvas.xview()[0], self.canvas.yview()[0]

    def restore_position(self, pos):
        self.canvas.update_idletasks()
        self.canvas.xview_moveto(pos[0])
        self.canvas.yview_moveto(pos[1])


@dataclass
class TableSelection:
    key: Hashable | None = None


class DataTable(tk.Frame):
    """Таблица с кнопками прямо в строке: людям проще, чем выделять строку и искать кнопку."""

    def __init__(self, parent, columns, rows, actions=None, *, selection: TableSelection | None = None):
        super().__init__(parent, bg=c["surface"], highlightthickness=1, highlightbackground=c["border"])
        self.selection = selection
        self._selected: Hashable | None = None
        self._row_keys: dict[int, Hashable] = {}
        self._row_widgets: dict[Hashable, tuple[int, list[tk.Frame | tk.Label | Btn]]] = {}
        self._band = tk.Frame(self, bg=c["selected_bg"]) if selection is not None else None
        self._columnspan = len(columns) + int(bool(actions))
        for col, title in enumerate(columns):
            text, hint = title if isinstance(title, tuple) else (title, None)
            head = label(self, text, 9, True, "muted", "surface", padx=10, pady=6, anchor="w")
            head.grid(row=0, column=col, sticky="ew")
            tip(head, hint)
            self.columnconfigure(col, weight=1)
        row_index = 1
        for row in rows:
            key = row.get("selection_key", row["id"]) if selection is not None else None
            parts: list[tk.Frame | tk.Label | Btn] = []
            tk.Frame(self, bg=c["border"], height=1).grid(
                row=row_index, column=0, columnspan=len(columns) + 1, sticky="ew"
            )
            row_index += 1
            for col, value in enumerate(row["cells"]):
                if callable(value):
                    cell = tk.Frame(self, bg=c["surface"])
                    make_widget = cast(Callable[[tk.Frame], tk.Widget], value)
                    make_widget(cell).pack(anchor="w")
                    cell.grid(row=row_index, column=col, sticky="w", padx=10, pady=4)
                    if key is not None:
                        self._bind_cell(cell)
                else:
                    text = "—" if value in (None, "") else str(value)
                    cell = label(self, text, bg="surface", anchor="w", padx=10, pady=6, wraplength=320, justify="left")
                    cell.grid(row=row_index, column=col, sticky="ew")
                    if key is not None:
                        self._bind_row_event(cell)
                if key is not None:
                    if col == 0:
                        cell.configure(takefocus=True)
                    parts.append(cell)
            if actions:
                box = tk.Frame(self, bg=c["surface"])
                for text, icon, command in actions:
                    button = Btn(box, text, icon, lambda cmd=command, row_id=row["id"], k=key: self._run_action(k, cmd, row_id))
                    button.pack(side="left", padx=(0, 6))
                    parts.append(button)
                box.grid(row=row_index, column=len(columns), sticky="e", padx=(4, 6), pady=3)
                if key is not None:
                    self._bind_row_event(box)
                    parts.append(box)
            if key is not None:
                self._row_keys[row_index] = key
                self._row_widgets[key] = (row_index, parts)
            row_index += 1
        if selection is not None and self._band is not None:
            self._bind_row_event(self._band)
            for event in ("<ButtonPress-1>", "<Return>", "<space>"):
                self.bind(event, self._select_at_event)
            if selection.key in self._row_widgets:
                self._select_row(selection.key)
            else:
                selection.key = None

    def _bind_row_event(self, widget):
        # Все ячейки передают событие таблице через общий bindtag, без отдельного обработчика на каждую.
        tags = widget.bindtags()
        widget.bindtags((*tags[:-1], str(self), tags[-1]))

    def _bind_cell(self, widget):
        self._bind_row_event(widget)
        for child in widget.winfo_children():
            self._bind_cell(child)

    def _select_at_event(self, event):
        y = event.widget.winfo_rooty() - self.winfo_rooty()
        if event.type == tk.EventType.ButtonPress:
            y += event.y
        _, index = self.grid_location(0, y)
        self._select_row(self._row_keys.get(index))

    def _run_action(self, key, command, row_id):
        self._select_row(key)
        command(row_id)

    def _select_row(self, key):
        if key is None or key == self._selected or self.selection is None or self._band is None:
            return
        if self._selected is not None:
            self._paint_row(self._selected, c["surface"])
        index, _ = self._row_widgets[key]
        self._band.grid(row=index, column=0, columnspan=self._columnspan, sticky="nsew")
        self._band.lower()
        self._paint_row(key, c["selected_bg"])
        self._selected = self.selection.key = key

    def _paint_row(self, key, color):
        for widget in self._row_widgets[key][1]:
            widget.configure(bg=color)
            if isinstance(widget, Btn):
                widget.paint()
