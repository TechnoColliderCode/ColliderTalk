"""ColliderTalk dark theme — Discord/Google Meet inspired."""

DARK_BG = "#0d0d0d"
BG_SECONDARY = "#1a1a1a"
BG_TERTIARY = "#252525"
BG_HOVER = "#2f2f2f"
ACCENT = "#00d4aa"
ACCENT_DIM = "#00b894"
ACCENT_GLOW = "rgba(0, 212, 170, 0.15)"
FOCUS_BLUE = "#4da3ff"
FOCUS_BLUE_GLOW = "rgba(77, 163, 255, 0.14)"
RED = "#ea4335"
GREEN = "#00d4aa"
YELLOW = "#fbbc04"
TEXT = "#e0e0e0"
TEXT_DIM = "#888888"
BORDER = "#2a2a2a"

MAIN_STYLESHEET = f"""
QMainWindow, QWidget {{
    background-color: {DARK_BG};
    color: {TEXT};
    font-family: 'Segoe UI', 'SF Pro Display', system-ui, sans-serif;
    font-size: 13px;
}}

QScrollBar:vertical {{
    background: transparent;
    width: 8px;
    margin: 0;
}}
QScrollBar::handle:vertical {{
    background: #333;
    min-height: 30px;
    border-radius: 4px;
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0;
}}
QScrollBar:horizontal {{
    background: transparent;
    height: 8px;
    margin: 0;
}}
QScrollBar::handle:horizontal {{
    background: #333;
    min-width: 30px;
    border-radius: 4px;
}}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
    width: 0;
}}

QPushButton {{
    border: none;
    border-radius: 6px;
    padding: 6px 14px;
    font-weight: 500;
}}
QPushButton:hover {{
    background-color: {BG_HOVER};
}}
QPushButton:pressed {{
    background-color: {BG_TERTIARY};
}}

QLineEdit, QSpinBox, QComboBox {{
    background-color: {BG_TERTIARY};
    color: {TEXT};
    border: 1px solid #333;
    border-radius: 6px;
    padding: 6px 10px;
    selection-background-color: {ACCENT};
    selection-color: #000;
}}
QLineEdit:focus, QSpinBox:focus, QComboBox:on {{
    border-color: {ACCENT};
}}

QComboBox QAbstractItemView {{
    background-color: {BG_SECONDARY};
    color: {TEXT};
    border: 1px solid {BORDER};
    selection-background-color: {BG_TERTIARY};
    selection-color: {TEXT};
}}

QCheckBox {{
    spacing: 8px;
    color: {TEXT};
}}
QCheckBox::indicator {{
    width: 18px;
    height: 18px;
    border-radius: 4px;
    border: 2px solid #555;
    background: {BG_TERTIARY};
}}
QCheckBox::indicator:checked {{
    background: {ACCENT};
    border-color: {ACCENT};
}}

QLabel {{
    color: {TEXT};
}}

QTabWidget::pane {{
    border: none;
    background: {BG_SECONDARY};
}}
QTabBar::tab {{
    background: {BG_SECONDARY};
    color: {TEXT_DIM};
    border: none;
    padding: 8px 16px;
    font-weight: 500;
}}
QTabBar::tab:selected {{
    color: {ACCENT};
    border-bottom: 2px solid {ACCENT};
}}
QTabBar::tab:hover {{
    color: {TEXT};
}}

QListWidget {{
    background: {BG_SECONDARY};
    border: none;
    outline: none;
}}
QListWidget::item {{
    padding: 8px 12px;
    border-radius: 6px;
    margin: 2px 4px;
    color: {TEXT_DIM};
}}
QListWidget::item:hover {{
    background: {BG_TERTIARY};
    color: {TEXT};
}}
QListWidget::item:selected {{
    background: {BG_TERTIARY};
    color: {ACCENT};
}}

QTreeWidget {{
    background: {BG_SECONDARY};
    border: none;
    outline: none;
    color: {TEXT};
}}
QTreeWidget::item {{
    padding: 6px 8px;
    border-radius: 4px;
}}
QTreeWidget::item:hover {{
    background: {BG_TERTIARY};
}}
QTreeWidget::item:selected {{
    background: {BG_TERTIARY};
    color: {ACCENT};
}}
QTreeWidget::branch {{
    background: transparent;
}}

QHeaderView::section {{
    background: {BG_TERTIARY};
    color: {TEXT};
    border: none;
    border-bottom: 1px solid {BORDER};
    padding: 6px 10px;
    font-weight: 600;
}}

QTableWidget {{
    background: {BG_SECONDARY};
    border: none;
    gridline-color: {BORDER};
    color: {TEXT};
}}
QTableWidget::item {{
    padding: 6px 10px;
}}
QTableWidget::item:selected {{
    background: {BG_TERTIARY};
    color: {ACCENT};
}}

QSplitter::handle {{
    background: {BORDER};
}}
QSplitter::handle:horizontal {{
    width: 1px;
}}
QSplitter::handle:vertical {{
    height: 1px;
}}

QToolTip {{
    background-color: {BG_TERTIARY};
    color: {TEXT};
    border: 1px solid {BORDER};
    padding: 4px 8px;
    border-radius: 4px;
}}
"""
