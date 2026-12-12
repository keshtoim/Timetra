from concurrent.futures import ThreadPoolExecutor
from queue import Empty, SimpleQueue
from time import monotonic

from PySide6.QtCore import QEvent, QEventLoop, Qt, QTimer
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QFrame, QLabel, QVBoxLayout, QWidget

from .theme import colors as c


class _Board(QWidget):
    frame = 0

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setPen(QColor(c["border"]))
        for col in range(4):
            x = 8 + 40 * col
            painter.fillRect(x, 5, 36, 6, QColor(c["border"]))
            for row in range(3):
                occupied = (col, row) in ((0, 0), (1, 1), (2, 0), (3, 2))
                painter.setBrush(QColor(c["accent_soft" if occupied else "surface"]))
                painter.drawRect(x, 16 + 19 * row, 36, 15)
        remaining = max(0, 1 - (self.frame % 52) / 32) ** 3
        x, y = round(88 + 90 * remaining), round(35 - 18 * remaining)
        painter.fillRect(x, y, 36, 15, QColor(c["accent"]))
        painter.fillRect(x + 6, y + 7, 18, 2, QColor(c["on_accent"]))
        painter.end()


class ImportLoading(QFrame):
    def __init__(self, parent, filename, large=False, stage="Читаем файл"):
        super().__init__(parent)
        self.setObjectName("panel")
        self.setGeometry(parent.rect())
        self._filename = filename
        self._stage = stage
        self._board = None
        self._dots = 0
        self._box = QVBoxLayout(self)
        self._box.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._label = QLabel("Загрузка")
        self._label.setStyleSheet(f"color:{c['text']}; font-weight:600")
        self._label.setMinimumWidth(self._label.fontMetrics().horizontalAdvance("Загрузка..."))
        self._box.addWidget(self._label)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._animate)
        self._timer.start(300)
        if large:
            self.set_large()

    def set_stage(self, text):
        self._stage = text
        if self._board is not None:
            self._label.setText(text)

    def set_large(self):
        if self._board is not None:
            return
        self._board = _Board()
        self._board.setFixedSize(176, 78)
        self._box.insertWidget(0, self._board, alignment=Qt.AlignmentFlag.AlignCenter)
        name = QLabel()
        name.setTextFormat(Qt.TextFormat.PlainText)
        name.setText(name.fontMetrics().elidedText(self._filename, Qt.TextElideMode.ElideMiddle, 320))
        name.setStyleSheet(f"color:{c['text']}; font-weight:600")
        self._box.insertWidget(1, name, alignment=Qt.AlignmentFlag.AlignCenter)
        self._label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._label.setStyleSheet(f"color:{c['muted']}")
        self._label.setText(self._stage)
        self._timer.start(32)

    def _animate(self):
        if self._board is None:
            self._dots = (self._dots + 1) % 4
            self._label.setText("Загрузка" + "." * self._dots)
        else:
            self._board.frame += 1
            self._board.update()

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.Close:
            event.ignore()
            return True
        if event.type() == QEvent.Type.Resize and watched is self.parentWidget():
            self.setGeometry(watched.rect())
        return False

    def run(self, work):
        window = self.window()
        enabled = window.isEnabled()
        window.installEventFilter(self)
        parent = self.parentWidget()
        assert parent is not None
        parent.installEventFilter(self)
        window.setEnabled(False)
        self.show()
        self.raise_()
        stages = SimpleQueue()
        loop = QEventLoop()
        poll = QTimer(self)
        started = monotonic()
        try:
            with ThreadPoolExecutor(max_workers=1) as executor:
                future = executor.submit(work, stages.put)

                def check():
                    if future.done():
                        loop.quit()
                        return
                    if monotonic() - started > 1:
                        self.set_large()
                    try:
                        while True:
                            self.set_stage(stages.get_nowait())
                    except Empty:
                        pass

                poll.timeout.connect(check)
                poll.start(20)
                loop.exec()
                return future.result()
        finally:
            poll.stop()
            self._timer.stop()
            self.hide()
            window.removeEventFilter(self)
            parent.removeEventFilter(self)
            window.setEnabled(enabled)
            self.deleteLater()
