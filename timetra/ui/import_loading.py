import tkinter as tk

from .theme import colors, font


class ImportLoading(tk.Frame):
    def __init__(self, parent, filename, large=False, stage="Читаем файл"):
        super().__init__(parent, bg=colors["surface"])
        self._filename = filename
        self._stage = stage
        self._canvas = None
        self._frame = 0
        self._label = tk.Label(self, width=12, anchor="w", bg=colors["surface"],
                               fg=colors["text"], font=font(11, bold=True))
        self._label.pack()
        self._animate()
        self.bind("<Destroy>", self._stop)
        if large:
            self.set_large()

    def set_stage(self, text):
        self._stage = text
        if self._canvas is not None:
            self._label.configure(text=text)

    def set_large(self):
        if self._canvas is not None:
            return
        self.after_cancel(self._timer)
        c = colors
        board = self._canvas = tk.Canvas(self, width=176, height=78, bg=c["surface"],
                                         highlightthickness=0, borderwidth=0)
        self._label.pack_forget()
        board.pack(pady=(8, 4))
        tk.Label(self, text=self._filename, bg=c["surface"], fg=c["text"],
                 wraplength=320, font=font(11, bold=True)).pack()
        self._label.configure(text=self._stage, width=0, anchor="center", wraplength=320,
                              fg=c["muted"], font=font())
        self._label.pack(pady=(2, 8))

        for col in range(4):
            x = 8 + 40 * col
            board.create_rectangle(x, 5, x + 36, 11, fill=c["border"], outline="")
            for row in range(3):
                y = 16 + 19 * row
                occupied = (col, row) in ((0, 0), (1, 1), (2, 0), (3, 2))
                board.create_rectangle(x, y, x + 36, y + 15, outline=c["border"],
                                       fill=c["accent_soft"] if occupied else c["surface"])
        board.create_rectangle(0, 0, 36, 15, fill=c["accent"], outline="", tags="lesson")
        board.create_line(6, 7, 24, 7, fill=c["on_accent"], width=2, tags="lesson")
        self._frame = 0
        self._animate()

    def _stop(self, event):
        if event.widget is self:
            self.after_cancel(self._timer)

    def _animate(self):
        if self._canvas is None:
            self._label.configure(text="Загрузка" + "." * (self._frame % 4))
            delay = 300
        else:
            # Плавная посадка в ячейку и короткая пауза до следующего урока.
            remaining = max(0, 1 - (self._frame % 52) / 32) ** 3
            self._canvas.moveto("lesson", 88 + 90 * remaining, 35 - 18 * remaining)
            delay = 32
        self._frame += 1
        self._timer = self.after(delay, self._animate)
