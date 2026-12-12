import bisect
from dataclasses import dataclass, replace
from typing import Any
from zlib import crc32

from PySide6.QtCore import QEasingCurve, QEvent, QPoint, QPropertyAnimation, QRect, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import QAbstractScrollArea, QFrame, QToolTip

from timetra.services.checks import CONFLICT

from .row_outline import RowOutline
from .theme import colors as c

SUBJECT_COLORS = (
    "#397de3",
    "#8b5ad3",
    "#189874",
    "#c38524",
    "#148dae",
    "#df7951",
    "#559743",
    "#bc588c",
    "#5868c9",
    "#a56c45",
)
ODD, EVEN = 1, 2
COL_WIDTH = 128
SPLIT_COL_WIDTH = 190  # две половины по неделям должны оставаться читаемыми
SIDE_WIDTH = 92
SPLIT_SIDE_WIDTH = 112
WEEK_TAGS = {ODD: "Нечётная", EVEN: "Чётная"}
HEAD_HEIGHT = 44
SCORE_HEIGHT = 40
CARD_GAP = 3
MIN_ROW_HEIGHT = 66
DRAG_THRESHOLD = 6
TIP_DELAY_MS = 500


@dataclass
class Column:
    title: str
    subtitle: str
    day: int
    class_id: int | None = None
    teacher_id: int | None = None
    room_id: int | None = None


@dataclass
class _Card:
    lesson: Any
    twin: Any
    tag: str | None
    lines: list[str]
    rect: QRect


class ScheduleGrid(QAbstractScrollArea):
    def __init__(self, parent, screen, columns, slots, lessons, levels, scores=None, days=None):
        super().__init__(parent)
        self.owner = screen
        self.columns, self.slots = columns, slots
        self.levels = levels
        self.scores = scores
        self.split = bool(days)
        self.rows = [(d["id"], d["name"], s) for d in days for s in slots] if days else [(None, "", s) for s in slots]
        self.bold = QFont(self.font())
        self.bold.setPointSize(max(10, self.font().pointSize()))
        self.bold.setWeight(QFont.Weight.DemiBold)
        self.small = QFont(self.font())
        self.small.setPointSize(self.bold.pointSize() - 1)
        self.flag = QFont(self.small)
        self.flag.setBold(True)
        self.title_line = QFontMetrics(self.bold).height()
        self.line = QFontMetrics(self.small).height() + 1
        self.by_cell = {}
        row_index = {(day, s["id"]): r for r, (day, _name, s) in enumerate(self.rows)}
        for row in lessons:
            for i, col in enumerate(columns):
                if self._matches(row, col):
                    r = row_index.get((row["weekday_id"] if self.split else None, row["lesson_slot_id"]))
                    if r is not None:
                        self.by_cell.setdefault((i, r), []).append(row)
        base_side = SPLIT_SIDE_WIDTH if self.split else SIDE_WIDTH
        self.side_width = (
            max(base_side, QFontMetrics(self.bold).horizontalAdvance("Понедельник") + 16) if days else base_side
        )
        self.min_col = SPLIT_COL_WIDTH if self.split else COL_WIDTH
        self.col_width = self.min_col
        self.search_query = ""
        self.matches = set()
        self.head_height = max(HEAD_HEIGHT, self.line + self.title_line + 6)
        self.selected_lesson = self.hover = self.hover_cell = self.target = None
        self.press = None
        self.dragging = False
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.viewport().setMouseTracking(True)
        self._layout()
        # Проверка свободного места может обращаться к БД. Не повторяем её в paintEvent.
        self.states = {
            (i, r): screen.cell_state(self._col_for(col, day), slot["id"])
            for r, (day, _, slot) in enumerate(self.rows)
            for i, col in enumerate(columns)
        }
        self._pending = screen.state.grid_pos
        self._first_show = True
        self._animations = {}
        for bar in (self.horizontalScrollBar(), self.verticalScrollBar()):
            animation = QPropertyAnimation(bar, b"value", self)
            animation.setDuration(125)
            animation.setEasingCurve(QEasingCurve.Type.OutCubic)
            self._animations[bar] = animation
        self.outline = RowOutline(self, self._row_bounds)

    def _row_bounds(self, point):
        y = point.y() - self.head_height
        if y < 0:
            return None
        offset = self.verticalScrollBar().value()
        row = bisect.bisect_right(self.row_tops, y + offset) - 1
        if row < 0 or y + offset >= self.rows_bottom:
            return None
        top = self.head_height + max(0, self.row_tops[row] - offset)
        return QRect(0, top, self.viewport().width(), self.head_height + self._row_bottom(row) - offset - top)

    def _matches(self, row, col):
        if not self.split and row["weekday_id"] != col.day:
            return False
        if col.class_id:
            return row["class_id"] == col.class_id
        if col.teacher_id:
            return row["teacher_id"] == col.teacher_id
        return row["classroom_id"] == col.room_id

    def _cell_parts(self, cards):
        """Уроки клетки: (на обе недели, только нечётная, только чётная).

        Урок на обе недели хранится двумя строками, показываем его одной карточкой, если кабинет совпадает.
        """
        if not self.split:
            return [(x, None) for x in cards], [], []
        both, odd, even, used = [], [], [], set()
        for lesson in sorted(cards, key=lambda x: (x["subgroup"], x["week_type_id"])):
            if lesson["id"] in used:
                continue
            twin = next(
                (
                    x
                    for x in cards
                    if x["id"] not in used
                    and x["workload_id"] == lesson["workload_id"]
                    and x["week_type_id"] != lesson["week_type_id"]
                    and x["classroom_id"] == lesson["classroom_id"]
                ),
                None,
            )
            if twin:
                used.update((lesson["id"], twin["id"]))
                both.append((lesson, twin))
            else:
                (odd if lesson["week_type_id"] == ODD else even).append((lesson, None))
        return both, odd, even

    def _level(self, lesson, twin):
        levels = [self.levels[x["id"]] for x in (lesson, twin) if x and x["id"] in self.levels]
        return next((x for x in levels if x[0] == CONFLICT), levels[0] if levels else None)

    def _card_lines(self, lesson, twin=None, tag=None):
        view = self.owner.state.view
        group = f", гр. {lesson['subgroup']}" if lesson["subgroup"] else ""
        if view == "teachers":
            first = f"{lesson['class_name']}{group}"
        elif view == "rooms":
            first = f"{lesson['class_name']}, {lesson['teacher_short']}"
        else:
            first = f"{lesson['teacher_short']}{group}"
        lines = [tag, first] if tag else [first]
        if view != "rooms":
            lines.append(f"каб. {lesson['room_number']}" if lesson["room_number"] else "без кабинета")
        level = self._level(lesson, twin)
        if level:
            # третий элемент — своя пометка, например «Замена» на вкладке «На дату»
            lines.append(level[2] if len(level) > 2 else "Накладка" if level[0] == CONFLICT else "Проверьте")
        return lines

    def _layout(self):
        self.cards = {}
        heights = [max(MIN_ROW_HEIGHT, self.title_line * 2 + self.line + 8)] * len(self.rows)
        for key, lessons in self.by_cell.items():
            _i, r = key
            both, odd, even = self._cell_parts(lessons)
            stack = self.cards[key] = []
            start = CARD_GAP
            for items, tag in ((both, None), (odd, WEEK_TAGS[ODD]), (even, WEEK_TAGS[EVEN])):
                y = start
                for lesson, twin in items:
                    lines = self._card_lines(lesson, twin, tag)
                    height = self.title_line + self.line * len(lines) + 8
                    stack.append(_Card(lesson, twin, tag, lines, QRect(0, y, 0, height)))
                    y += height + CARD_GAP
                if not tag:
                    start = y
                heights[r] = max(heights[r], y)
        self.row_tops = []
        self.rows_bottom = 0
        for height in heights:
            self.row_tops.append(self.rows_bottom)
            self.rows_bottom += height
        self._size_cards()

    def _size_cards(self):
        for stack in self.cards.values():
            for card in stack:
                left = self.col_width // 2 + 1 if card.tag == WEEK_TAGS[EVEN] else CARD_GAP
                right = self.col_width // 2 - 1 if card.tag == WEEK_TAGS[ODD] else self.col_width - CARD_GAP - 1
                card.rect.setLeft(left)
                card.rect.setRight(right)

    def mark_matches(self, query) -> int:
        self.search_query = query.strip().casefold()
        self.matches.clear()
        if self.search_query:
            for stack in self.cards.values():
                for card in stack:
                    lesson = card.lesson
                    fields = (
                        lesson["subject_name"],
                        lesson["subject_short"],
                        lesson["teacher_short"],
                        self.owner.teacher_names.get(lesson["teacher_id"]),
                        lesson["class_name"],
                        lesson["room_number"],
                    )
                    if any(self.search_query in str(value).casefold() for value in fields if value):
                        self.matches.add(lesson["id"])
        self.viewport().update()
        return len(self.matches)

    def _card_at(self, x, y):
        cell = self.cell_at(x, y)
        if cell:
            i, r = cell[2:]
            for card in self.cards.get((i, r), ()):
                if card.rect.contains(int(x % self.col_width), int(y - self.row_tops[r])):
                    return card
        return None

    def card_at(self, x, y):
        card = self._card_at(x, y)
        return card.lesson if card else None

    def _row_bottom(self, r):
        return self.row_tops[r + 1] if r + 1 < len(self.row_tops) else self.rows_bottom

    def _col_for(self, col, day):
        return replace(col, day=day) if day else col

    def cell_at(self, x, y):
        """Столбец и слот по координатам холста, None вне сетки."""
        col = int(x // self.col_width)
        if not (0 <= col < len(self.columns)) or not (0 <= y < self.rows_bottom):
            return None
        row = bisect.bisect_right(self.row_tops, y) - 1
        day, _name, slot = self.rows[row]
        return self._col_for(self.columns[col], day), slot["id"], col, row

    def week_at(self, x):
        """Половина клетки под курсором: левая — нечётная неделя, правая — чётная."""
        return ODD if x % self.col_width < self.col_width / 2 else EVEN

    def resizeEvent(self, event):
        super().resizeEvent(event)
        w = max(1, self.viewport().width() - self.side_width)
        h = max(1, self.viewport().height() - self.head_height)
        width = max(self.min_col, w // max(1, len(self.columns)))
        if width != self.col_width:
            self.col_width = width
            self._size_cards()
        self.total_width = self.col_width * len(self.columns)
        self.total_height = self.rows_bottom + (SCORE_HEIGHT if self.scores else 0)
        self.horizontalScrollBar().setPageStep(w)
        self.verticalScrollBar().setPageStep(h)
        self.horizontalScrollBar().setRange(0, max(0, self.total_width - w))
        self.verticalScrollBar().setRange(0, max(0, self.total_height - h))

    def showEvent(self, event):
        super().showEvent(event)
        if self._pending is not None:
            pos, self._pending = self._pending, None
            self.restore_position(pos)
        if self._first_show and self.owner.state.flash:
            self.reveal(self.owner.state.flash)
        self._first_show = False

    def save_position(self):
        if self._pending is None:
            self.owner.state.grid_pos = (
                self.horizontalScrollBar().value() / max(1, self.total_width),
                self.verticalScrollBar().value() / max(1, self.total_height),
            )

    def restore_position(self, pos):
        if not self.isVisible():
            self._pending = pos
            return
        for animation in self._animations.values():
            animation.stop()
        self.horizontalScrollBar().setValue(round(self.total_width * pos[0]))
        self.verticalScrollBar().setValue(round(self.total_height * pos[1]))
        self.save_position()

    def reveal(self, lesson_ids):
        for (i, r), stack in self.cards.items():
            for card in stack:
                if any(x and x["id"] in lesson_ids for x in (card.lesson, card.twin)):
                    x = i * self.col_width + card.rect.left()
                    y = self.row_tops[r] + card.rect.top()
                    height = self.rows_bottom + (SCORE_HEIGHT if self.scores else 0)
                    self.restore_position(
                        (max(0, x - 40) / (self.col_width * len(self.columns)), max(0, y - 40) / height)
                    )
                    return

    def scrollContentsBy(self, dx, dy):
        self.hover = self.hover_cell = None
        QToolTip.hideText()
        self.save_position()
        self.viewport().update()

    def wheel(self, delta, shift=False):
        bar = self.horizontalScrollBar() if shift else self.verticalScrollBar()
        animation = self._animations[bar]
        start = animation.endValue() if animation.state() == animation.State.Running else bar.value()
        animation.stop()
        step = self.col_width if shift else MIN_ROW_HEIGHT
        animation.setStartValue(bar.value())
        animation.setEndValue(max(0, min(bar.maximum(), start - round(delta * step / 120))))
        animation.start()

    def wheelEvent(self, event):
        pixels, angle = event.pixelDelta(), event.angleDelta()
        shift = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        if not pixels.isNull():
            for animation in self._animations.values():
                animation.stop()
            h, v = self.horizontalScrollBar(), self.verticalScrollBar()
            h.setValue(h.value() - (pixels.x() or (pixels.y() if shift else 0)))
            if not shift:
                v.setValue(v.value() - pixels.y())
        else:
            self.wheel(angle.y() or angle.x(), shift or bool(angle.x()))
        event.accept()

    def _text(self, p, rect, text, font, color="text", center=False):
        p.setFont(font)
        p.setPen(QColor(c[color]))
        align = Qt.AlignmentFlag.AlignCenter if center else Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        p.drawText(rect, align, p.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, rect.width()))

    def paintEvent(self, event):
        view = self.viewport()
        left, top = self.horizontalScrollBar().value(), self.verticalScrollBar().value()
        side, head, w = self.side_width, self.head_height, self.col_width
        columns = range(left // w, min(len(self.columns), (left + view.width() - side) // w + 1))
        rows = range(
            max(0, bisect.bisect_right(self.row_tops, top) - 1),
            bisect.bisect_left(self.row_tops, top + view.height() - head),
        )
        border = QColor(c["border"])
        with QPainter(view) as p:
            p.fillRect(view.rect(), QColor(c["surface"]))
            p.save()
            p.setClipRect(side, head, max(0, view.width() - side), max(0, view.height() - head))
            for i in columns:
                x = side + i * w - left
                for r in rows:
                    y = head + self.row_tops[r] - top
                    self._paint_cell(p, i, r, QRect(x, y, w, self._row_bottom(r) - self.row_tops[r]))
                if self.scores:
                    y = head + self.rows_bottom - top
                    value = self.scores[i]
                    p.fillRect(x, y, w, SCORE_HEIGHT, QColor(c["bg"]))
                    self._text(p, QRect(x + 8, y, w - 16, 26), str(value), self.small)
                    p.fillRect(x + 8, y + 26, w - 16, 5, border)
                    p.fillRect(
                        x + 8, y + 26, round((w - 16) * value / max(1, max(self.scores))), 5, QColor(c["accent"])
                    )
            p.restore()
            p.save()
            p.setClipRect(0, head, view.width(), max(0, view.height() - head))
            for r in rows:
                day, name, slot = self.rows[r]
                y = head + self.row_tops[r] - top + 4
                if self.split and (not r or self.rows[r - 1][0] != day):
                    if r:
                        p.fillRect(0, y - 4, view.width(), 2, QColor(c["accent"]))
                    self._text(p, QRect(8, y, side - 12, self.title_line), name, self.bold, "accent")
                    y += self.title_line
                self._text(p, QRect(8, y, side - 12, self.title_line), f"{slot['number']} урок", self.bold)
                if slot["starts_at"]:
                    span = f"{slot['starts_at']}–{slot['ends_at'] or ''}"
                    self._text(p, QRect(8, y + self.title_line, side - 10, self.line), span, self.small, "muted")
                p.fillRect(0, head + self._row_bottom(r) - top - 1, side, 1, border)
            if self.scores:
                rect = QRect(0, head + self.rows_bottom - top, side, SCORE_HEIGHT)
                p.fillRect(rect, QColor(c["bg"]))
                self._text(p, rect.adjusted(8, 0, 0, 0), "Баллы дня", self.flag)
            p.restore()
            self._text(p, QRect(8, 0, side - 10, head), "День и урок" if self.split else "Урок", self.bold)
            p.fillRect(0, head - 1, view.width(), 1, border)
            p.fillRect(side - 1, 0, 1, view.height(), border)
            p.setClipRect(side, 0, max(0, view.width() - side), head)
            for i in columns:
                x, col = side + i * w - left, self.columns[i]
                rect = QRect(x + 4, 0, w - 8, head)
                if col.subtitle:
                    rect.setHeight(head - self.line)
                    self._text(p, rect.translated(0, self.line), col.subtitle, self.small, "muted", True)
                self._text(p, rect, col.title, self.bold, center=True)
                p.fillRect(x + w - 1, 0, 1, head, border)

    def _paint_cell(self, p, i, r, rect):
        kind, label = self.states[i, r]
        color = {"free": "ok", "warn": "warn", "bad": "conflict"}.get(kind)
        if color:
            p.fillRect(rect, QColor(c[color + "_soft"]))
        p.fillRect(rect.right(), rect.y(), 1, rect.height(), QColor(c["border"]))
        p.fillRect(rect.x(), rect.bottom(), rect.width(), 1, QColor(c["border"]))
        stack = self.cards.get((i, r), ())
        for card in stack:
            self._paint_card(p, card, card.rect.translated(rect.topLeft()))
        if not stack:
            if label:
                p.setFont(self.small)
                p.setPen(QColor(c[color or "text"]))
                p.drawText(rect.adjusted(5, 1, -5, -1), Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, label)
            elif self.hover_cell == (i, r) and not self.owner.state.pick:
                self._text(p, rect, "+ Добавить", self.small, "accent", True)
        if self.target == (i, r):
            p.setPen(QPen(QColor(c["accent"]), 2, Qt.PenStyle.DashLine))
            p.drawRect(rect.adjusted(2, 2, -2, -2))

    def _paint_card(self, p, card, rect):
        lesson = card.lesson
        level = self._level(lesson, card.twin)
        flash = any(x and x["id"] in self.owner.state.flash for x in (lesson, card.twin))
        flag = "conflict" if level and level[0] == CONFLICT else "warn"
        fill, outline = (flag + "_soft", flag) if level else ("surface", "border")
        if self.selected_lesson == lesson["id"]:
            fill = "selected_bg"
            if not level:
                outline = "accent"
        elif self.hover == lesson["id"] and not level:
            fill = "hover"
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setBrush(QColor(c[fill]))
        p.setPen(QPen(QColor(c["accent" if flash else outline]), 3 if flash else 1))
        p.drawRoundedRect(QRectF(rect).adjusted(0.5, 0.5, -0.5, -0.5), 5, 5)
        x, y, width = rect.x() + 8, rect.y() + 4, rect.width() - 14
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(SUBJECT_COLORS[crc32(lesson["subject_name"].encode()) % len(SUBJECT_COLORS)]))
        p.drawEllipse(QPoint(x + 3, y + self.title_line // 2), 3, 3)
        self._text(p, QRect(x + 11, y, width - 11, self.title_line), lesson["subject_short"], self.bold)
        y += self.title_line
        for n, line in enumerate(card.lines):
            warning = level and n == len(card.lines) - 1
            color = flag if warning else "accent" if card.tag and not n else "muted"
            self._text(p, QRect(x, y, width, self.line), line, self.flag if warning else self.small, color)
            y += self.line
        if lesson["id"] in self.matches:
            p.fillRect(rect.left() + 3, rect.top() + 4, 3, rect.height() - 8, QColor(c["accent"]))
        if self.hover == lesson["id"]:
            p.setPen(QColor(c["muted"]))
            p.drawLine(rect.left() + 6, rect.top() + 2, rect.right() - 2, rect.top() + 2)
            p.drawLine(rect.right() - 2, rect.top() + 2, rect.right() - 2, rect.bottom() - 3)
        p.restore()

    def _body_point(self, pos):
        if not self.viewport().rect().contains(pos) or pos.x() < self.side_width or pos.y() < self.head_height:
            return -1, -1
        return (
            pos.x() - self.side_width + self.horizontalScrollBar().value(),
            pos.y() - self.head_height + self.verticalScrollBar().value(),
        )

    def cell_at_root(self, x_root, y_root):
        pos = self.viewport().mapFromGlobal(QPoint(x_root, y_root))
        return self.cell_at(*self._body_point(pos))

    def week_at_root(self, x_root):
        x = self.viewport().mapFromGlobal(QPoint(x_root, 0)).x()
        return self.week_at(x - self.side_width + self.horizontalScrollBar().value())

    def show_drop_target(self, cell):
        target = cell[2:] if cell else None
        if self.target != target:
            self.target = target
            self.viewport().update()

    def viewportEvent(self, event):
        if event.type() == QEvent.Type.Leave:
            self.hover = self.hover_cell = None
            self.viewport().update()
        elif event.type() == QEvent.Type.ToolTip:
            card = self._card_at(*self._body_point(event.pos()))
            if card and not self.press:
                level = self._level(card.lesson, card.twin)
                prefix = f"{level[1]}. " if level else ""
                text = f"{prefix}Нажмите, чтобы изменить, или перетащите на другое место"
                QToolTip.showText(event.globalPos(), text, self.viewport())
            else:
                QToolTip.hideText()
            return True
        return super().viewportEvent(event)

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            return super().mousePressEvent(event)
        pos = event.position().toPoint()
        x, y = self._body_point(pos)
        if not self.cell_at(x, y):
            return
        QToolTip.hideText()
        lesson = self.card_at(x, y)
        self.selected_lesson = lesson["id"] if lesson else None
        self.press = pos, lesson
        self.dragging = False
        self.viewport().update()

    def mouseMoveEvent(self, event):
        pos = event.position().toPoint()
        x, y = self._body_point(pos)
        cell = self.cell_at(x, y)
        if self.press:
            origin, lesson = self.press
            delta = pos - origin
            if lesson and max(abs(delta.x()), abs(delta.y())) > DRAG_THRESHOLD:
                self.dragging = True
                self.hover = self.hover_cell = None
                self.viewport().setCursor(Qt.CursorShape.SizeAllCursor)
            if self.dragging:
                self.show_drop_target(cell)
            return
        lesson = self.card_at(x, y)
        hover = lesson["id"] if lesson else None
        key = cell[2:] if cell else None
        if (hover, key) != (self.hover, self.hover_cell):
            QToolTip.hideText()
            self.hover, self.hover_cell = hover, key
            self.viewport().update()

    def mouseReleaseEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton or not self.press:
            return super().mouseReleaseEvent(event)
        _, lesson = self.press
        self.press = None
        x, y = self._body_point(event.position().toPoint())
        cell = self.cell_at(x, y)
        if self.dragging:
            self.dragging = False
            self.viewport().unsetCursor()
            self.show_drop_target(None)
            if cell:
                self.owner.move_lesson(lesson, cell[0], cell[1])
            return
        if not cell:
            return
        if self.split:
            self.owner.state.week = self.week_at(x)
        if lesson:
            self.owner.lesson_clicked(lesson, cell)
        else:
            self.owner.cell_clicked(cell[0], cell[1])
