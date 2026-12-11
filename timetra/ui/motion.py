from collections.abc import Callable
from time import monotonic
from tkinter import Misc

FRAME_MS = 16
MOTION_MS = 150


class Transition:
    """Один живой переход на виджет; следующий заменяет незаконченный."""

    def __init__(self, widget: Misc):
        self.widget = widget
        self.job: str | None = None
        widget.bind("<Destroy>", self._on_destroy, add="+")

    def cancel(self):
        if self.job is not None:
            self.widget.after_cancel(self.job)
            self.job = None

    def start(self, update: Callable[[float], None], done: Callable[[], None] | None = None, *, duration=MOTION_MS):
        self.cancel()
        start = monotonic()
        update(0)

        def tick():
            self.job = None
            progress = min(1.0, (monotonic() - start) * 1000 / duration)
            update(1 - (1 - progress) ** 3)
            if progress < 1:
                self.job = self.widget.after(FRAME_MS, tick)
            elif done is not None:
                done()

        self.job = self.widget.after(FRAME_MS, tick)

    def _on_destroy(self, event):
        if event.widget is self.widget:
            self.cancel()
