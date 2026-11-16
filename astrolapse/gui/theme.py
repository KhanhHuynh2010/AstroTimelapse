"""Application-wide dark theme: Fusion style, one palette and one stylesheet.

Colours live here so widgets that paint themselves (chart, waveform, viewer)
match the rest of the interface.
"""
from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QApplication, QLabel

BACKGROUND = "#14171c"
SURFACE = "#1b1f26"
RAISED = "#262c36"
HOVER = "#303844"
BORDER = "#323a47"
TEXT = "#e6e9ee"
MUTED = "#93a0b2"
DISABLED = "#5c6675"
ACCENT = "#4c9aff"
ACCENT_HOVER = "#6aabff"
ACCENT_PRESSED = "#3b82dc"
SELECTION = "#2b5a8f"
WARNING = "#e3b55c"
VIEWER = "#0b0d10"
# Chart series: measured, target, corrected estimate.
SERIES = ("#6db3ff", "#f0c76b", "#6fd6a0")
GRID = "#2c3440"

_STYLESHEET = f"""
QMainWindow, QDialog {{ background: {BACKGROUND}; }}
QToolTip {{ background: {RAISED}; color: {TEXT}; border: 1px solid {BORDER}; padding: 4px 6px; }}

QToolBar {{ background: {SURFACE}; border: none; border-bottom: 1px solid {BORDER};
           padding: 6px 8px; spacing: 4px; }}
QToolBar::separator {{ background: {BORDER}; width: 1px; margin: 5px 6px; }}
QToolButton {{ color: {TEXT}; background: transparent; border: 1px solid transparent;
              border-radius: 6px; padding: 6px 11px; }}
QToolButton:hover {{ background: {HOVER}; }}
QToolButton:pressed {{ background: {RAISED}; }}
QToolButton:disabled {{ color: {DISABLED}; }}
QToolButton#primaryAction {{ background: {ACCENT}; color: #0b1220; font-weight: 600; }}
QToolButton#primaryAction:hover {{ background: {ACCENT_HOVER}; }}
QToolButton#primaryAction:pressed {{ background: {ACCENT_PRESSED}; }}
QToolButton#primaryAction:disabled {{ background: {RAISED}; color: {DISABLED}; }}

QPushButton {{ background: {RAISED}; color: {TEXT}; border: 1px solid {BORDER};
              border-radius: 6px; padding: 6px 14px; min-height: 18px; }}
QPushButton:hover {{ background: {HOVER}; border-color: #46505f; }}
QPushButton:pressed {{ background: {SURFACE}; }}
QPushButton:disabled {{ color: {DISABLED}; background: {SURFACE}; }}
QPushButton:default, QPushButton#primaryButton {{ background: {ACCENT}; border-color: {ACCENT};
              color: #0b1220; }}
QLineEdit {{ background: #10131a; color: {TEXT}; border: 1px solid {BORDER}; border-radius: 5px;
              padding: 4px 6px; selection-background-color: {SELECTION}; }}
QLineEdit:focus {{ border-color: {ACCENT}; }}
QPushButton:default:hover, QPushButton#primaryButton:hover {{ background: {ACCENT_HOVER}; }}
QPushButton:default:disabled, QPushButton#primaryButton:disabled {{ background: {RAISED};
              border-color: {BORDER}; color: {DISABLED}; }}

QWidget#sidePanel {{ background: {SURFACE}; }}
QLabel#sectionTitle {{ color: {MUTED}; font-size: 8pt; font-weight: 700; letter-spacing: 1px; }}
QLabel#mutedLabel {{ color: {MUTED}; }}
QLabel#warningLabel {{ color: {WARNING}; }}
QLabel#valueLabel {{ color: {TEXT}; font-weight: 600; }}
QLabel#viewer {{ background: {VIEWER}; color: {MUTED}; border: 1px solid {BORDER}; border-radius: 8px; }}

QListWidget, QTableWidget {{ background: {BACKGROUND}; border: 1px solid {BORDER}; border-radius: 6px;
              outline: none; }}
QListWidget::item {{ padding: 4px 6px; border-radius: 4px; }}
QListWidget::item:hover {{ background: {RAISED}; }}
QListWidget::item:selected, QTableWidget::item:selected {{ background: {SELECTION}; color: {TEXT}; }}
QTableWidget {{ gridline-color: {GRID}; alternate-background-color: {SURFACE}; }}
QHeaderView::section {{ background: {SURFACE}; color: {MUTED}; border: none;
              border-bottom: 1px solid {BORDER}; border-right: 1px solid {GRID}; padding: 5px 8px; }}
QTableCornerButton::section {{ background: {SURFACE}; border: none; }}

QTabWidget::pane {{ border: 1px solid {BORDER}; border-radius: 6px; top: -1px; background: {SURFACE}; }}
QTabBar::tab {{ background: transparent; color: {MUTED}; padding: 7px 16px; margin-right: 2px;
              border: 1px solid transparent; border-bottom: 2px solid transparent; }}
QTabBar::tab:hover {{ color: {TEXT}; }}
QTabBar::tab:selected {{ color: {TEXT}; border-bottom: 2px solid {ACCENT}; }}

QSlider::groove:horizontal {{ height: 4px; background: {HOVER}; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {ACCENT}; border-radius: 2px; }}
QSlider::sub-page:horizontal:disabled {{ background: {DISABLED}; }}
QSlider::handle:horizontal {{ background: {TEXT}; width: 14px; height: 14px; margin: -5px 0;
              border-radius: 7px; }}
QSlider::handle:horizontal:hover {{ background: #ffffff; }}
QSlider::handle:horizontal:disabled {{ background: {DISABLED}; }}

QProgressBar {{ background: {RAISED}; border: none; border-radius: 4px; min-height: 8px; max-height: 8px;
              min-width: 220px; color: transparent; }}
QProgressBar::chunk {{ background: {ACCENT}; border-radius: 4px; }}
QStatusBar {{ background: {SURFACE}; color: {MUTED}; border-top: 1px solid {BORDER}; }}
QStatusBar::item {{ border: none; }}

QSplitter::handle {{ background: {BORDER}; }}
QSplitter::handle:horizontal {{ width: 1px; }}
QScrollBar:vertical {{ background: transparent; width: 11px; margin: 0; }}
QScrollBar::handle:vertical {{ background: {HOVER}; border-radius: 4px; min-height: 28px; margin: 2px; }}
QScrollBar::handle:vertical:hover {{ background: #46505f; }}
QScrollBar:horizontal {{ background: transparent; height: 11px; margin: 0; }}
QScrollBar::handle:horizontal {{ background: {HOVER}; border-radius: 4px; min-width: 28px; margin: 2px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
"""


def _palette():
    palette = QPalette()
    roles = QPalette.ColorRole
    for role, colour in ((roles.Window, BACKGROUND), (roles.WindowText, TEXT), (roles.Base, "#10131a"),
                         (roles.AlternateBase, SURFACE), (roles.Text, TEXT), (roles.Button, RAISED),
                         (roles.ButtonText, TEXT), (roles.BrightText, "#ffffff"),
                         (roles.Highlight, SELECTION), (roles.HighlightedText, "#ffffff"),
                         (roles.ToolTipBase, RAISED), (roles.ToolTipText, TEXT),
                         (roles.PlaceholderText, DISABLED), (roles.Link, ACCENT),
                         (roles.Light, HOVER), (roles.Midlight, RAISED), (roles.Mid, BORDER),
                         (roles.Dark, "#0d1014"), (roles.Shadow, "#000000")):
        palette.setColor(role, QColor(colour))
    for role in (roles.WindowText, roles.Text, roles.ButtonText):
        palette.setColor(QPalette.ColorGroup.Disabled, role, QColor(DISABLED))
    return palette


def section_title(text):
    """Small upper-case heading for a group of controls."""
    label = QLabel(text.upper())
    label.setObjectName("sectionTitle")
    return label


def apply_theme(app=None):
    """Style the whole application once; later calls are no-ops."""
    app = app or QApplication.instance()
    if app is None or app.property("astrolapse_theme"):
        return
    app.setStyle("Fusion")
    app.setPalette(_palette())
    font = QFont("Segoe UI")
    font.setPointSizeF(9.5)
    app.setFont(font)
    app.setStyleSheet(_STYLESHEET)
    app.setProperty("astrolapse_theme", True)
