from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QApplication

LIGHT = {
    "bg": "#F2F6F4", "surface": "#FFFFFF", "border": "#D3DEDA", "text": "#1E2A27", "muted": "#56665F",
    "accent": "#0F6E5C", "on_accent": "#FFFFFF", "accent_soft": "#DCEDE8", "hover": "#E8F0ED",
    "selected_bg": "#CFEAD2",
    "conflict": "#B83A3A", "conflict_soft": "#F9E7E6", "warn": "#8F5B00", "warn_soft": "#F6ECD6",
    "ok": "#2C7A3F", "ok_soft": "#E1F0E4", "tip_bg": "#1E2A27", "tip_fg": "#F2F6F4",
}
DARK = {
    "bg": "#16211E", "surface": "#1F2D29", "border": "#35463F", "text": "#E6EEEA", "muted": "#9FB0A9",
    "accent": "#5FCFB4", "on_accent": "#0D2420", "accent_soft": "#24413A", "hover": "#29392F",
    "selected_bg": "#2E4D36",
    "conflict": "#F28B82", "conflict_soft": "#3E2624", "warn": "#E3B552", "warn_soft": "#3A3120",
    "ok": "#86D08F", "ok_soft": "#223A2A", "tip_bg": "#E6EEEA", "tip_fg": "#16211E",
}


LIGHT.update(bg="#F4F7F6", border="#DFE7E4", text="#192E2B", muted="#586C69", accent_soft="#DCF1E9",
             conflict="#B23540", conflict_soft="#FFEDEE")
DARK.update(bg="#15181C", surface="#202529", border="#353E43", text="#EDF4F2", muted="#A8B9B7",
            accent="#79DCCA", accent_soft="#203F39", conflict="#FF9299", conflict_soft="#462B32")
colors = dict(LIGHT)


def apply_theme(settings):
    app = QApplication.instance()
    assert isinstance(app, QApplication)
    dark = settings.theme == "dark" or (
        settings.theme == "system" and app.styleHints().colorScheme() == Qt.ColorScheme.Dark
    )
    colors.update(DARK if dark else LIGHT)
    palette = QPalette()
    for role, key in {
        "Window": "bg", "Base": "surface", "AlternateBase": "bg", "Button": "surface",
        "WindowText": "text", "Text": "text", "ButtonText": "text", "PlaceholderText": "muted",
        "Highlight": "accent", "HighlightedText": "on_accent", "ToolTipBase": "tip_bg", "ToolTipText": "tip_fg",
    }.items():
        palette.setColor(QPalette.ColorRole[role], QColor(colors[key]))
    app.setPalette(palette)
    app.setFont(QFont("Segoe UI", 12 if settings.big_text else 10))
    app.setStyleSheet(STYLE % colors)


STYLE = """
QLabel#title {font: 600 16pt 'Segoe UI';}
QLabel#muted {color:%(muted)s;}
QFrame#panel, QTableView, QListView, QTreeView, QGroupBox {
 background:%(surface)s; border:1px solid %(border)s; border-radius:6px; gridline-color:%(border)s;
}
QGroupBox {margin-top:12px; padding-top:9px;}
QGroupBox::title {subcontrol-origin:margin; left:10px;}
QScrollArea {border:0;}
QHeaderView::section {background:%(surface)s; border:0; border-bottom:1px solid %(border)s;
 padding:6px; font-weight:600;}
QTableView, QListView, QTreeView {selection-background-color:%(selected_bg)s; selection-color:%(text)s;}
QPushButton, QToolButton, QComboBox, QLineEdit, QAbstractSpinBox {
 border:1px solid %(border)s; background:%(surface)s; border-radius:5px; padding:5px 8px; min-height:19px;
}
QAbstractSpinBox, QComboBox {padding-right:20px;}
QComboBox {combobox-popup:0; padding-right:27px;}
QComboBox::drop-down {border:none; width:26px; background:transparent;}
QComboBox::down-arrow {image:none; width:0; height:0;}
QAbstractSpinBox QLineEdit {border:none; padding:0;}
QPushButton:hover, QToolButton:hover, QComboBox:hover {background:%(hover)s;}
QPushButton[kind=primary], QPushButton:checked, QToolButton:checked {
 background:%(accent)s; color:%(on_accent)s; border-color:%(accent)s;}
QPushButton[kind=danger] {background:%(conflict_soft)s; color:%(conflict)s;}
QPushButton:pressed {background:%(accent_soft)s; color:%(accent)s;}
QPushButton:disabled, QToolButton:disabled {background:%(bg)s; color:%(muted)s;}
QPushButton:focus, QLineEdit:focus, QComboBox:focus, QAbstractSpinBox:focus {border-color:%(accent)s;}
QTabWidget::pane {border:1px solid %(border)s; background:%(surface)s;}
QTabBar::tab {padding:7px 9px; border-bottom:2px solid transparent;}
QTabBar::tab:selected {color:%(accent)s; border-bottom-color:%(accent)s;}
QToolTip, QFrame#toast, QFrame#toast QLabel {background:%(tip_bg)s; color:%(tip_fg)s; border-radius:6px;}
QToolTip {padding:5px;}
"""
