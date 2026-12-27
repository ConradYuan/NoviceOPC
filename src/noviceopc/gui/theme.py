"""The app's look: one light stylesheet built from a handful of tokens, applied once at startup.

Everything visual that is shared between windows lives here, so a colour is changed in one place instead of in nine
inline `setStyleSheet` calls. Widgets opt in through an object name (``lessonCard``, ``stepRail``) or a `role`
property (``primary``, ``ghost``, ``secondary``); :func:`set_role` sets the property and repolishes, which is what Qt
needs for a property selector to take effect after the widget was already shown.

The base style is Fusion: the native Windows style ignores most sizing and radius rules, and the same QSS then looks
different on macOS and Linux. Fusion plus this sheet gives the same window everywhere.

Nothing here paints: the canvas draws itself from the palette, and a palette-based widget keeps working because this
module sets the palette as well as the sheet.
"""
from __future__ import annotations

from PySide6.QtGui import QColor, QFont, QFontDatabase, QPalette
from PySide6.QtWidgets import QApplication, QWidget

# ---------------------------------------------------------------------------- tokens
WINDOW = "#f4f6f8"           # the app background: everything that is not a surface
SURFACE = "#ffffff"          # cards, docks, panels, inputs
SURFACE_ALT = "#f8f9fb"      # table headers, alternating rows
SURFACE_HOVER = "#eef1f5"    # hover on a flat control
SURFACE_ACTIVE = "#e3e8ef"   # pressed flat control
BORDER = "#e3e6eb"
BORDER_STRONG = "#d6dbe2"
BORDER_FOCUS = "#2563eb"
TEXT = "#1f2328"
TEXT_SECONDARY = "#5b6470"
TEXT_MUTED = "#8b949e"
TEXT_DISABLED = "#a9b1ba"
ACCENT = "#2563eb"
ACCENT_HOVER = "#1f57d6"
ACCENT_ACTIVE = "#1a4cbf"
ACCENT_TEXT = "#1746a2"
ACCENT_SOFT = "#e8f0fe"
ACCENT_SOFT_HOVER = "#dbe8ff"
SUCCESS = "#1f7a4d"
DANGER = "#c0392b"
WARNING = "#8a5a00"
HANDLE = "#cdd3db"
HANDLE_HOVER = "#b0b9c4"

RADIUS_SMALL = 6
RADIUS = 8
RADIUS_LARGE = 12

UI_FONTS = (
    "Microsoft YaHei UI", "Microsoft YaHei",      # Windows, with Chinese glyphs
    "PingFang SC", "Hiragino Sans GB",            # macOS
    "Noto Sans CJK SC", "Source Han Sans SC", "WenQuanYi Micro Hei",   # Linux
    "Segoe UI", "Inter",                          # Latin-only fallbacks
    "SimHei",
)
UI_POINT_SIZE = 10

# ---------------------------------------------------------------------------- the sheet
QSS = f"""
/* ------------------------------------------------------------------ base */
QMainWindow, QDialog {{ background: {WINDOW}; }}
QWidget {{ color: {TEXT}; }}
QMainWindow::separator {{ background: transparent; width: 6px; height: 6px; }}

QLabel {{ background: transparent; }}
QLabel[role="secondary"] {{ color: {TEXT_SECONDARY}; }}
QLabel[role="muted"] {{ color: {TEXT_MUTED}; }}
QLabel[role="title"] {{ font-weight: 600; }}
QLabel[role="subtitle"] {{ color: {TEXT_SECONDARY}; }}
QLabel[role="wallTitle"] {{ font-size: 22px; font-weight: 700; }}
QLabel[role="shelfTitle"] {{ font-size: 16px; font-weight: 600; }}
QLabel[role="hint"] {{ color: {WARNING}; }}
QLabel[role="ok"] {{ color: {SUCCESS}; font-weight: 600; }}
QLabel[role="bad"] {{ color: {DANGER}; font-weight: 600; }}
QLabel[role="done"], QLabel[role="todo"] {{          /* a state chip: the text alone, on a soft pill */
    border-radius: 9px; padding: 1px 9px;
}}
QLabel[role="done"] {{ color: {SUCCESS}; background: #e9f6ef; }}
QLabel[role="todo"] {{ color: {TEXT_MUTED}; background: {SURFACE_ALT}; }}

QToolTip {{
    background: {TEXT}; color: {SURFACE}; border: 0; border-radius: {RADIUS_SMALL}px; padding: 5px 8px;
}}

/* ------------------------------------------------------------------ menus */
QMenuBar {{ background: {SURFACE}; border: 0; border-bottom: 1px solid {BORDER}; padding: 3px 8px; }}
QMenuBar::item {{ background: transparent; padding: 5px 10px; border-radius: {RADIUS_SMALL}px; }}
QMenuBar::item:selected {{ background: {SURFACE_HOVER}; }}
QMenuBar::item:pressed {{ background: {ACCENT_SOFT}; color: {ACCENT_TEXT}; }}
QMenu {{
    background: {SURFACE}; border: 1px solid {BORDER_STRONG}; border-radius: {RADIUS}px; padding: 6px;
}}
QMenu::item {{ padding: 6px 24px 6px 14px; border-radius: {RADIUS_SMALL}px; }}
QMenu::item:selected {{ background: {ACCENT_SOFT}; color: {ACCENT_TEXT}; }}
QMenu::item:disabled {{ color: {TEXT_DISABLED}; }}
QMenu::separator {{ height: 1px; background: {BORDER}; margin: 6px 8px; }}
QMenu::indicator {{ width: 14px; height: 14px; left: 6px; }}

/* ------------------------------------------------------------------ toolbar */
QToolBar {{
    background: {SURFACE}; border: 0; border-bottom: 1px solid {BORDER};
    padding: 4px 6px; spacing: 2px;
}}
QToolBar::separator {{ background: {BORDER}; width: 1px; margin: 5px 5px; }}
QToolBar QLabel {{ color: {TEXT_SECONDARY}; padding: 0 2px 0 6px; }}
QToolButton {{
    background: transparent; border: 0; border-radius: {RADIUS}px;
    padding: 5px 7px; color: #31363c;
}}
QToolButton:hover {{ background: {SURFACE_HOVER}; }}
QToolButton:pressed {{ background: {SURFACE_ACTIVE}; }}
QToolButton:checked {{ background: {ACCENT_SOFT}; color: {ACCENT_TEXT}; }}
QToolButton:disabled {{ color: {TEXT_DISABLED}; }}
QToolBar QToolButton#qt_toolbar_ext_button {{                   /* the » that holds what does not fit */
    background: {SURFACE_ALT}; border: 1px solid {BORDER}; border-radius: {RADIUS_SMALL}px; padding: 3px 6px;
}}
QToolBar QToolButton#qt_toolbar_ext_button:hover {{ background: {SURFACE_HOVER}; }}

/* ------------------------------------------------------------------ tabs */
QTabWidget::pane {{
    background: {SURFACE}; border: 1px solid {BORDER}; border-radius: {RADIUS_LARGE}px; top: -1px;
}}
QTabWidget::tab-bar {{ left: 6px; }}
QTabBar {{ background: transparent; }}
QTabBar::tab {{
    background: transparent; color: {TEXT_SECONDARY};
    padding: 8px 14px; margin: 2px 2px 0 0; border: 0;
    border-bottom: 2px solid transparent; border-top-left-radius: {RADIUS}px;
    border-top-right-radius: {RADIUS}px;
}}
QTabBar::tab:hover {{ color: {TEXT}; background: {SURFACE_HOVER}; }}
QTabBar::tab:selected {{ color: {ACCENT_TEXT}; border-bottom: 2px solid {ACCENT}; font-weight: 600; }}
QTabBar::tab:disabled {{ color: {TEXT_DISABLED}; }}
QTabBar QToolButton {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: {RADIUS_SMALL}px; }}

/* ------------------------------------------------------------------ docks */
QDockWidget {{
    color: {TEXT_SECONDARY}; titlebar-close-icon: none; titlebar-normal-icon: none;
}}
QDockWidget::title {{
    background: {SURFACE}; padding: 7px 10px;
    border: 1px solid {BORDER}; border-top-left-radius: {RADIUS_LARGE}px;
    border-top-right-radius: {RADIUS_LARGE}px; text-align: left;
}}
QDockWidget > QWidget {{ background: {SURFACE}; }}
QDockWidget::close-button, QDockWidget::float-button {{
    background: transparent; border: 0; border-radius: {RADIUS_SMALL}px; padding: 2px;
}}
QDockWidget::close-button:hover, QDockWidget::float-button:hover {{ background: {SURFACE_HOVER}; }}

/* ------------------------------------------------------------------ buttons */
QPushButton {{
    background: {SURFACE}; color: {TEXT}; border: 1px solid {BORDER_STRONG};
    border-radius: {RADIUS}px; padding: 6px 14px; min-height: 18px;
}}
QPushButton:hover {{ background: {SURFACE_ALT}; border-color: #c3cad4; }}
QPushButton:pressed {{ background: {SURFACE_ACTIVE}; }}
QPushButton:focus {{ border-color: {BORDER_FOCUS}; }}
QPushButton:disabled {{ color: {TEXT_DISABLED}; background: {WINDOW}; border-color: {BORDER}; }}
QPushButton[role="primary"] {{
    background: {ACCENT}; color: {SURFACE}; border: 1px solid {ACCENT}; font-weight: 600;
}}
QPushButton[role="primary"]:hover {{ background: {ACCENT_HOVER}; border-color: {ACCENT_HOVER}; }}
QPushButton[role="primary"]:pressed {{ background: {ACCENT_ACTIVE}; border-color: {ACCENT_ACTIVE}; }}
QPushButton[role="primary"]:disabled {{
    background: #b7c8ee; border-color: #b7c8ee; color: {SURFACE};
}}
QPushButton[role="ghost"] {{
    background: transparent; border: 1px solid transparent; color: {ACCENT_TEXT};
}}
QPushButton[role="ghost"]:hover {{ background: {ACCENT_SOFT}; }}
QPushButton[role="ghost"]:pressed {{ background: {ACCENT_SOFT_HOVER}; }}
QPushButton[role="ghost"]:disabled {{ color: {TEXT_DISABLED}; background: transparent; }}
QPushButton[role="danger"] {{ color: {DANGER}; border-color: #e7c4bf; }}
QPushButton[role="danger"]:hover {{ background: #fdf1ef; }}

/* ------------------------------------------------------------------ inputs */
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QPlainTextEdit, QTextEdit, QAbstractSpinBox {{
    background: {SURFACE}; color: {TEXT}; border: 1px solid {BORDER_STRONG};
    border-radius: {RADIUS}px; padding: 4px 8px;
    selection-background-color: {ACCENT_SOFT_HOVER}; selection-color: {TEXT};
}}
QLineEdit:hover, QComboBox:hover, QSpinBox:hover, QDoubleSpinBox:hover {{ border-color: #c3cad4; }}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus,
QPlainTextEdit:focus, QTextEdit:focus {{
    border: 1px solid {BORDER_FOCUS}; background: {SURFACE};
}}
QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled,
QPlainTextEdit:disabled, QTextEdit:disabled {{
    color: {TEXT_DISABLED}; background: {WINDOW}; border-color: {BORDER};
}}
QComboBox {{ padding-right: 22px; }}
QComboBox::drop-down {{ border: 0; width: 20px; }}
/* The arrow is Fusion's own. An earlier rule zeroed its size, which deleted the only cue that a box opens a list:
   "中文" and "标准" then read as plain text fields. */
QComboBox QAbstractItemView {{
    background: {SURFACE}; border: 1px solid {BORDER_STRONG}; border-radius: {RADIUS}px;
    padding: 4px; outline: 0;
    selection-background-color: {ACCENT_SOFT}; selection-color: {ACCENT_TEXT};
}}
QSpinBox::up-button, QDoubleSpinBox::up-button,
QSpinBox::down-button, QDoubleSpinBox::down-button {{
    background: transparent; border: 0; width: 16px;
}}
QSpinBox::up-button:hover, QDoubleSpinBox::up-button:hover,
QSpinBox::down-button:hover, QDoubleSpinBox::down-button:hover {{ background: {SURFACE_HOVER}; }}
QPlainTextEdit, QTextEdit {{ padding: 6px 8px; }}
QTextBrowser#winMetrics {{ padding: 1px 6px; }}

/* ------------------------------------------------------------------ item views */
QListWidget, QListView, QTreeView, QTableWidget, QTableView {{
    background: {SURFACE}; border: 1px solid {BORDER}; border-radius: {RADIUS_LARGE}px;
    alternate-background-color: {SURFACE_ALT}; outline: 0;
    selection-background-color: {ACCENT_SOFT}; selection-color: {ACCENT_TEXT};
}}
QListWidget::item, QListView::item {{ padding: 5px 8px; border-radius: {RADIUS_SMALL}px; }}
QListWidget::item:hover, QListView::item:hover {{ background: {SURFACE_HOVER}; }}
QListWidget::item:selected, QListView::item:selected {{
    background: {ACCENT_SOFT}; color: {ACCENT_TEXT};
}}
QTableView::item:selected, QTreeView::item:selected {{
    background: {ACCENT_SOFT}; color: {ACCENT_TEXT};
}}
QHeaderView {{ background: transparent; }}
QHeaderView::section {{
    background: {SURFACE_ALT}; color: {TEXT_SECONDARY}; border: 0;
    border-bottom: 1px solid {BORDER}; padding: 6px 8px; font-weight: 600;
}}
QHeaderView::section:first {{ border-top-left-radius: {RADIUS_LARGE}px; }}
QHeaderView::section:last {{ border-top-right-radius: {RADIUS_LARGE}px; }}
QTableCornerButton::section {{ background: {SURFACE_ALT}; border: 0; }}
QTableView QTableCornerButton::section {{ border-bottom: 1px solid {BORDER}; }}

/* ------------------------------------------------------------------ scroll bars */
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {HANDLE}; border-radius: 4px; min-height: 28px; }}
QScrollBar::handle:horizontal {{ background: {HANDLE}; border-radius: 4px; min-width: 28px; }}
QScrollBar::handle:hover {{ background: {HANDLE_HOVER}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; background: transparent; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QScrollArea {{ background: transparent; border: 0; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}

/* ------------------------------------------------------------------ progress, splitter, groups */
QProgressBar {{
    background: {SURFACE_ACTIVE}; border: 0; border-radius: 4px;
    height: 8px; color: {TEXT_SECONDARY}; text-align: center;
}}
QProgressBar::chunk {{ background: {ACCENT}; border-radius: 4px; }}
QSplitter::handle {{ background: transparent; }}
QSplitter::handle:horizontal {{ width: 6px; }}
QSplitter::handle:vertical {{ height: 6px; }}
QSplitter::handle:hover {{ background: {ACCENT_SOFT}; }}
QGroupBox {{
    background: {SURFACE}; border: 1px solid {BORDER}; border-radius: {RADIUS_LARGE}px;
    margin-top: 14px; padding: 12px 12px 12px 12px;
}}
QGroupBox::title {{
    subcontrol-origin: margin; subcontrol-position: top left;
    left: 12px; padding: 0 4px; color: {TEXT_SECONDARY}; font-weight: 600;
}}
QSlider::groove:horizontal {{ height: 4px; background: {SURFACE_ACTIVE}; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {ACCENT}; border-radius: 2px; }}
QSlider::handle:horizontal {{
    width: 14px; height: 14px; margin: -6px 0; border-radius: 8px;
    background: {SURFACE}; border: 2px solid {ACCENT};
}}
QSlider::handle:horizontal:hover {{ background: {ACCENT_SOFT}; }}
QStatusBar {{ background: {SURFACE}; border-top: 1px solid {BORDER}; color: {TEXT_SECONDARY}; }}
QStatusBar::item {{ border: 0; }}

/* ------------------------------------------------------------------ the library */
QFrame#lessonCard {{
    background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 14px;
}}
QFrame#lessonCard:hover {{ border: 1px solid {ACCENT}; background: #fbfcff; }}
QWidget#cardWall {{ background: {WINDOW}; }}
QWidget#stepRail {{
    background: {SURFACE}; border: 1px solid {BORDER}; border-radius: {RADIUS_LARGE}px;
}}
QWidget#pageHeader {{
    background: {SURFACE}; border-bottom: 1px solid {BORDER}; padding: 0 4px;
}}
"""


def ui_font() -> QFont:
    """The first installed family that has Chinese glyphs, at the sheet's point size."""
    families = set(QFontDatabase.families())
    for name in UI_FONTS:
        if name in families:
            return QFont(name, UI_POINT_SIZE)
    font = QFont()
    font.setPointSize(UI_POINT_SIZE)
    return font


def palette() -> QPalette:
    """The same colours as the sheet, for the widgets that paint themselves (the canvas does)."""
    pal = QPalette()
    pal.setColor(QPalette.ColorRole.Window, QColor(WINDOW))
    pal.setColor(QPalette.ColorRole.WindowText, QColor(TEXT))
    pal.setColor(QPalette.ColorRole.Base, QColor(SURFACE))
    pal.setColor(QPalette.ColorRole.AlternateBase, QColor(SURFACE_ALT))
    pal.setColor(QPalette.ColorRole.Text, QColor(TEXT))
    pal.setColor(QPalette.ColorRole.Button, QColor(SURFACE))
    pal.setColor(QPalette.ColorRole.ButtonText, QColor(TEXT))
    pal.setColor(QPalette.ColorRole.BrightText, QColor(SURFACE))
    pal.setColor(QPalette.ColorRole.Highlight, QColor(ACCENT))
    pal.setColor(QPalette.ColorRole.HighlightedText, QColor(SURFACE))
    # Rich-text anchors take their colour from the palette, not from the sheet, and a fresh QPalette hands out pure
    # #0000ff for a link and #ff00ff for a visited one -- the inspector's "EPE? · 阈值? · 碎片?" row looked like a
    # web page from 1998 next to the accent-coloured buttons. Same hue family as the accent instead, and no magenta.
    pal.setColor(QPalette.ColorRole.Link, QColor(ACCENT))
    pal.setColor(QPalette.ColorRole.LinkVisited, QColor(ACCENT_TEXT))
    pal.setColor(QPalette.ColorRole.ToolTipBase, QColor(TEXT))
    pal.setColor(QPalette.ColorRole.ToolTipText, QColor(SURFACE))
    pal.setColor(QPalette.ColorRole.PlaceholderText, QColor(TEXT_MUTED))
    pal.setColor(QPalette.ColorRole.Mid, QColor(BORDER))
    pal.setColor(QPalette.ColorRole.Midlight, QColor(BORDER))
    pal.setColor(QPalette.ColorRole.Dark, QColor(BORDER_STRONG))
    for role in (QPalette.ColorRole.WindowText, QPalette.ColorRole.Text, QPalette.ColorRole.ButtonText,
                 QPalette.ColorRole.Link):
        pal.setColor(QPalette.ColorGroup.Disabled, role, QColor(TEXT_DISABLED))
    return pal


def apply(app: QApplication) -> None:
    """Put the app on Fusion, hand it the palette and the sheet, and pick a font that has Chinese glyphs."""
    app.setStyle("Fusion")           # the native style ignores most of the sheet's sizing and radius rules
    app.setPalette(palette())
    app.setFont(ui_font())
    app.setStyleSheet(QSS)


def set_role(widget: QWidget, role: str) -> None:
    """Give a widget a `role` and repolish it: a property selector does not re-evaluate on its own."""
    if widget.property("role") == role:
        return
    widget.setProperty("role", role)
    style = widget.style()
    style.unpolish(widget)
    style.polish(widget)
    widget.update()
