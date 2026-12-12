import re

from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLayout,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from .combo import ComboBox
from .theme import colors as c

TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
NUMBERS_PER_ROW = 6


def caption(text, color="muted"):
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setStyleSheet(f"color: {c[color]}; background: transparent;")
    return label


def button(text, action, kind=None):
    widget = QPushButton(text)
    widget.setAutoDefault(False)
    if kind:
        widget.setProperty("kind", kind)
    widget.clicked.connect(action)
    return widget


def status_label(text, kind):
    fg, bg = {
        "warning": ("warn", "warn_soft"), "conflict": ("conflict", "conflict_soft"),
        "ok": ("ok", "ok_soft"), "neutral": ("muted", "hover"),
    }[kind]
    label = caption(text)
    label.setStyleSheet(f"background: {c[bg]}; color: {c[fg]}; padding: 4px 8px; border-radius: 6px;")
    return label


class Select(ComboBox):
    def __init__(self, items, value):
        super().__init__()
        self.setSizeAdjustPolicy(ComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        for key, title in items:
            self.addItem(str(title), key)
            if key == value:
                self.setCurrentIndex(self.count() - 1)

    def wheelEvent(self, event):
        event.ignore()


class Dialog(QDialog):
    def __init__(self, app, title):
        super().__init__(app)
        self.app = app
        self.setWindowTitle(title)
        self.setModal(True)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, app.testAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen))
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(16, 14, 16, 14)
        self.body.setSpacing(10)
        self.body.setSizeConstraint(QLayout.SizeConstraint.SetFixedSize)
        heading = QLabel(title)
        heading.setObjectName("title")
        self.body.addWidget(heading)

    def footer(self):
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addStretch()
        self.body.addLayout(row)
        return row

    def show(self):
        self.ensurePolished()
        self.body.activate()
        frame = self.app.geometry()
        x = frame.x() + (frame.width() - self.width()) // 2
        y = frame.y() + (frame.height() - self.height()) // 3
        self.move(max(x, 0), max(y, 0))
        super().show()


def info_dialog(app, title, text, kind="warning"):
    dialog = Dialog(app, title)
    note = status_label(text, kind)
    note.setWordWrap(True)
    note.setMaximumWidth(420)
    dialog.body.addWidget(note)
    dialog.footer().addWidget(button("Понятно", dialog.accept, "primary"))
    dialog.show()
    return dialog


def confirm_dialog(app, title, text, action_text, action, icon="delete"):
    dialog = Dialog(app, title)
    message = caption(text, "text")
    message.setWordWrap(True)
    message.setMaximumWidth(420)
    dialog.body.addWidget(message)
    row = dialog.footer()
    row.addWidget(button("Отмена", dialog.reject))
    row.addWidget(button(action_text, dialog.accept, "danger"))
    dialog.accepted.connect(action)
    dialog.show()
    return dialog


class FormDialog(Dialog):
    def __init__(self, app, title, fields, check, save, *, resizable=False):
        super().__init__(app, title)
        self.fields = fields
        self.check = check
        self.save = save
        self.inputs = {}
        content = QWidget()
        stack = QVBoxLayout(content)
        stack.setContentsMargins(0, 0, 0, 0)
        stack.setSpacing(8)
        for field in fields:
            self._build_field(stack, field)
        stack.addStretch()
        if resizable:
            self.body.setSizeConstraint(QLayout.SizeConstraint.SetDefaultConstraint)
            self.area = QScrollArea()
            self.area.setFrameShape(QFrame.Shape.NoFrame)
            self.area.setWidgetResizable(True)
            self.area.setWidget(content)
            self.body.addWidget(self.area, 1)
            for control in content.findChildren(QWidget):
                control.installEventFilter(self)
        else:
            self.body.addWidget(content)
        self.error = caption("", "conflict")
        self.error.setWordWrap(True)
        self.error.hide()
        self.body.addWidget(self.error)
        row = self.footer()
        row.addWidget(button("Отмена", self.reject))
        submit = button("Сохранить", self.submit, "primary")
        submit.setDefault(True)
        row.addWidget(submit)
        if resizable:
            self.ensurePolished()
            self.setMinimumSize(max(320, row.sizeHint().width() + 32), 200)
            hint = content.sizeHint()
            width = min(hint.width() + 20, max(320, app.width() * 3 // 4))
            height = min(hint.height() + 20, max(160, app.height() * 2 // 3))
            self.resize(width + 32, height + self.sizeHint().height() - self.area.sizeHint().height())
        else:
            self.error.setMaximumWidth(420)
        self.show()
        first = next(iter(self.inputs.values()), None)
        if isinstance(first, QLineEdit):
            first.setFocus()

    def eventFilter(self, control, event):
        if event.type() == QEvent.Type.FocusIn:
            self.area.ensureWidgetVisible(control, 0, 4)
        return super().eventFilter(control, event)

    def _build_field(self, stack, field):
        kind = field.get("type", "text")
        value = field.get("value")
        box = QVBoxLayout()
        box.setSpacing(3)
        stack.addLayout(box)
        box.addWidget(caption(field["label"] + (" *" if field.get("required") else "")))
        if kind in ("checks", "numbers", "grid"):
            grid = QGridLayout()
            grid.setSpacing(4)
            grid.setAlignment(Qt.AlignmentFlag.AlignLeft)
            box.addLayout(grid)
            widget = self._group(grid, field, value)
        else:
            if kind == "select":
                items = field["items"]
                if "empty" in field:
                    items = [(None, field["empty"]), *items]
                widget = Select(items, value)
            else:
                widget = QLineEdit("" if value is None else str(value))
            widget.setMinimumWidth(widget.fontMetrics().horizontalAdvance("0") * 40)
            box.addWidget(widget)
        if field.get("hint"):
            hint = caption(field["hint"])
            hint.setWordWrap(True)
            hint.setMaximumWidth(420)
            box.addWidget(hint)
        self.inputs[field["key"]] = widget

    def _group(self, grid, field, value):
        inputs = {}
        if field["type"] == "grid":
            for col, (_, title) in enumerate(field["cols"], 1):
                grid.addWidget(caption(title), 0, col, Qt.AlignmentFlag.AlignCenter)
            for row, (slot, title) in enumerate(field["rows"], 1):
                grid.addWidget(caption(title), row, 0)
                for col, (day, _) in enumerate(field["cols"], 1):
                    check = QCheckBox()
                    check.setChecked((day, slot) in (value or ()))
                    grid.addWidget(check, row, col, Qt.AlignmentFlag.AlignCenter)
                    inputs[day, slot] = check
        elif field["type"] == "checks":
            for i, (key, title) in enumerate(field["items"]):
                check = QCheckBox(title)
                check.setChecked(key in (value or ()))
                grid.addWidget(check, i // 2, i % 2)
                inputs[key] = check
        else:
            for i, (key, title) in enumerate(field["items"]):
                row, col = divmod(i, NUMBERS_PER_ROW)
                grid.addWidget(caption(title), row * 2, col)
                current = (value or {}).get(key)
                entry = QLineEdit("" if current is None else str(current))
                entry.setFixedWidth(entry.fontMetrics().horizontalAdvance("00000") + 20)
                grid.addWidget(entry, row * 2 + 1, col)
                inputs[key] = entry
        return inputs

    def values(self):
        result = {}
        for field in self.fields:
            kind, widget = field.get("type", "text"), self.inputs[field["key"]]
            if kind == "select":
                result[field["key"]] = widget.currentData()
            elif kind in ("checks", "grid"):
                result[field["key"]] = [k for k, var in widget.items() if var.isChecked()]
            elif kind == "numbers":
                result[field["key"]] = {k: entry.text().strip() for k, entry in widget.items()}
            else:
                result[field["key"]] = widget.text().strip()
        return result

    def _validate(self, values):
        for field in self.fields:
            kind, name, value = field.get("type", "text"), field["label"], values[field["key"]]
            if kind == "numbers":
                parsed = {}
                titles = dict(field["items"])
                for key, text in value.items():
                    if not text:
                        continue
                    try:
                        score = int(text) if text.isdecimal() else None
                    except ValueError:
                        score = None
                    if score is None or score < field.get("min", 0):
                        return f"В поле «{name}», {titles[key]}: нужно целое число от {field.get('min', 0)}"
                    parsed[key] = score
                values[field["key"]] = parsed
                continue
            if field.get("required") and value in ("", None):
                return f"Заполните поле «{name}»"
            if value == "" and kind in ("number", "time"):
                values[field["key"]] = "" if kind == "time" else None
                continue
            if kind == "number":
                try:
                    number = int(value)
                except ValueError:
                    return f"В поле «{name}» должно быть целое число"
                if ("min" in field and number < field["min"]) or ("max" in field and number > field["max"]):
                    return f"В поле «{name}» число должно быть от {field.get('min', '…')} до {field.get('max', '…')}"
                values[field["key"]] = number
            if kind == "time" and not TIME_RE.match(value):
                return f"В поле «{name}» укажите время, например 08:30"
        return None

    def submit(self):
        values = self.values()
        message = self._validate(values) or (self.check(values) if self.check else None)
        if message:
            self.error.setText(message)
            self.error.show()
            return
        self.accept()
        self.save(values)
