"""Colori e foglio di stile di FG DJ STUDIO, presi dal logo."""

from pathlib import Path

from PySide6.QtGui import QColor

from sistema import FONT, MAC, MONO


BLACK = "#07050c"
PANEL = "#120e1a"
RAISED = "#1c1628"
LINE = "#2e2540"
PURPLE = "#9d1fff"
BRIGHT = "#b95cff"
DEEP = "#4a0f85"
WHITE = "#f4f0fa"
MUTED = "#988fac"
GREEN = "#54e0a0"
AMBER = "#ffb84d"

# Come nel logo: la F bianca e la G viola. Deck A viola, deck B bianco.
DECK_COLORS = (QColor(PURPLE), QColor("#dcd4ea"))
DECK_BRIGHT = (QColor("#e0b3ff"), QColor("#ffffff"))

STYLE = f"""
* {{ font-family: "{FONT}"; font-size: 12px; }}
QMainWindow, QWidget {{ background-color: {BLACK}; color: {WHITE}; }}
QLabel, QCheckBox, QSlider {{ background-color: transparent; }}
QToolTip {{
    background: {RAISED}; color: {WHITE}; border: 1px solid {PURPLE};
}}

QFrame#topBar, QFrame#strip {{
    background-color: {PANEL}; border: 1px solid {LINE};
    border-radius: 6px;
}}
QFrame#deckA, QFrame#deckB, QFrame#mixerPanel, QFrame#sidePanel {{
    background-color: {PANEL}; border: 1px solid {LINE};
    border-radius: 8px;
}}
QFrame#deckA {{ border-top: 2px solid {PURPLE}; }}
QFrame#deckB {{ border-top: 2px solid #dcd4ea; }}
QFrame#deckA QWidget, QFrame#deckB QWidget, QFrame#mixerPanel QWidget,
QFrame#topBar QWidget, QFrame#strip QWidget {{
    background-color: transparent;
}}

QLabel#wordmark {{ font-size: 21px; font-weight: 900; font-style: italic; }}
QLabel#statusLabel {{ color: {BRIGHT}; font-weight: bold; }}
QLabel#clock {{ font-family: {MONO}; font-size: 17px; color: {WHITE}; }}
QLabel#caption {{ color: {MUTED}; font-size: 9px; font-weight: bold; }}
QLabel#sectionTitle {{
    color: {BRIGHT}; font-size: 14px; font-weight: 900;
}}
QLabel#deckLetterA, QLabel#deckLetterB {{
    font-size: 17px; font-weight: 900; border-radius: 4px;
}}
QFrame#deckA QLabel#deckLetterA {{ background: {PURPLE}; color: white; }}
QFrame#deckB QLabel#deckLetterB {{ background: #dcd4ea; color: {BLACK}; }}
QLabel#trackName {{ font-size: 15px; font-weight: bold; }}
QLabel#artistName {{ color: {MUTED}; }}
QLabel#bpm {{ font-size: 21px; font-weight: 900; color: {BRIGHT}; }}
QLabel#bpmB {{ font-size: 21px; font-weight: 900; color: {WHITE}; }}
QLabel#keyLabel {{ color: {GREEN}; font-weight: bold; }}
QLabel#timeLabel {{ font-family: {MONO}; font-size: 13px; }}
QLabel#deckStatus {{ color: {MUTED}; font-size: 9px; font-weight: bold; }}
QLabel#styleNote {{ color: {AMBER}; }}
QCheckBox#styleCheck {{ font-weight: bold; spacing: 9px; }}

QGroupBox {{
    background-color: {PANEL}; border: 1px solid {LINE};
    border-radius: 8px; margin-top: 18px; padding: 10px 12px;
    font-weight: bold; color: {BRIGHT};
}}
QGroupBox::title {{
    subcontrol-origin: margin; left: 12px; padding: 0 6px;
}}
QGroupBox QLabel, QGroupBox QCheckBox {{ background: transparent; }}

QTabWidget::pane {{
    border: 1px solid {LINE}; border-radius: 6px; background: {BLACK};
    top: -1px;
}}
QTabBar::tab {{
    background: {PANEL}; color: {MUTED}; padding: 7px 16px;
    margin-right: 3px; font-weight: bold;
    border: 1px solid {LINE}; border-bottom: none;
    border-top-left-radius: 6px; border-top-right-radius: 6px;
}}
QTabBar::tab:selected {{
    background: {DEEP}; color: white; border-top: 2px solid {BRIGHT};
}}
QTabBar::tab:hover:!selected {{ background: {RAISED}; color: {WHITE}; }}

QPushButton {{
    background-color: {RAISED}; color: {WHITE}; border: 1px solid #3d3254;
    border-radius: 5px; padding: 6px 11px; font-weight: bold;
}}
QPushButton:focus {{ outline: none; border-color: #6d5796; }}
QPushButton:hover {{ background-color: #2a203c; border-color: {PURPLE}; }}
QPushButton:pressed {{ background-color: {DEEP}; }}
QPushButton:disabled {{ color: #5d5470; border-color: #241d33; }}
QPushButton:checked {{
    background-color: {PURPLE}; border-color: {BRIGHT}; color: white;
}}
QPushButton::menu-indicator {{ width: 9px; subcontrol-position: right; }}
QPushButton#primaryButton {{
    background-color: #6a12b8; border: 1px solid {BRIGHT}; color: white;
}}
QPushButton#primaryButton:hover {{ background-color: {PURPLE}; }}
QPushButton#autoButton {{ padding: 7px 18px; border-color: {PURPLE}; }}
QPushButton#autoButton:checked {{
    background-color: {PURPLE}; border: 1px solid #e0b3ff;
}}
QPushButton#small {{ padding: 3px 4px; font-size: 11px; }}

QFrame#deckA QPushButton, QFrame#deckB QPushButton {{
    background-color: {RAISED};
}}
QFrame#deckA QPushButton:hover, QFrame#deckB QPushButton:hover {{
    background-color: #2f2444;
}}
QFrame#deckA QPushButton:checked {{
    background-color: {PURPLE}; color: white; border-color: {BRIGHT};
}}
QFrame#deckB QPushButton:checked {{
    background-color: #dcd4ea; color: {BLACK}; border-color: white;
}}
/* Stem: acceso quando si sente, spento quando è muto. */
QFrame#deckA QPushButton#stemPad, QFrame#deckB QPushButton#stemPad {{
    padding: 3px 4px; font-size: 10px;
}}
QFrame#deckA QPushButton#stemPad {{
    background-color: {DEEP}; border-color: {PURPLE}; color: white;
}}
QFrame#deckB QPushButton#stemPad {{
    background-color: #4c4459; border-color: #dcd4ea; color: white;
}}
QFrame#deckA QPushButton#stemPad:checked,
QFrame#deckB QPushButton#stemPad:checked {{
    background-color: {BLACK}; border-color: #2e2540; color: #6b6180;
}}

QLineEdit, QTextEdit, QListWidget, QTreeWidget, QComboBox {{
    background-color: #0c0913; color: {WHITE}; border: 1px solid {LINE};
    border-radius: 5px; padding: 6px;
    selection-background-color: {DEEP}; selection-color: white;
}}
QLineEdit:focus {{ border-color: {PURPLE}; }}
QListWidget::item, QTreeWidget::item {{
    padding: 4px 3px; border: none;
}}
QTreeWidget {{ alternate-background-color: #110d1a; padding: 2px; }}
QListWidget::item:selected, QTreeWidget::item:selected {{
    background-color: {DEEP}; color: white;
}}
QListWidget::item:hover:!selected, QTreeWidget::item:hover:!selected {{
    background-color: #1a1427;
}}
QHeaderView {{ background: {PANEL}; }}
QHeaderView::section {{
    background: {PANEL}; color: {MUTED}; border: none;
    border-right: 1px solid {LINE}; border-bottom: 1px solid {LINE};
    padding: 4px 6px; font-size: 10px; font-weight: bold;
}}
QComboBox QAbstractItemView, QMenu {{
    background: {PANEL}; color: {WHITE}; border: 1px solid {PURPLE};
    selection-background-color: {DEEP};
}}
QMenu::item {{ padding: 6px 22px; }}
QMenu::item:selected {{ background: {DEEP}; }}

QSlider::groove:horizontal {{
    height: 4px; background: #33294a; border-radius: 2px;
}}
QSlider::sub-page:horizontal {{ background: {PURPLE}; border-radius: 2px; }}
QSlider::handle:horizontal {{
    background: {WHITE}; border: 1px solid {PURPLE}; width: 9px;
    margin: -6px 0; border-radius: 3px;
}}
QFrame#deckB QSlider::sub-page:horizontal {{ background: #8f86a3; }}
QSlider#crossfader::sub-page:horizontal {{ background: #33294a; }}
QSlider#crossfader::handle:horizontal {{ width: 18px; margin: -9px 0; }}
QSlider::groove:vertical {{
    width: 4px; background: #33294a; border-radius: 2px;
}}
QSlider::handle:vertical {{
    background: {WHITE}; border: 1px solid {PURPLE}; height: 11px;
    margin: 0 -9px; border-radius: 3px;
}}

QProgressBar {{
    background: {RAISED}; border: 1px solid {LINE}; border-radius: 5px;
    text-align: center; max-height: 17px; font-size: 11px;
}}
QProgressBar::chunk {{ background-color: #7317c4; border-radius: 4px; }}
QCheckBox::indicator, QTreeWidget::indicator {{
    width: 14px; height: 14px; background: #0c0913;
    border: 1px solid #5c4b80; border-radius: 3px;
}}
QCheckBox::indicator:hover, QTreeWidget::indicator:hover {{ border-color: {BRIGHT}; }}
QCheckBox::indicator:checked, QTreeWidget::indicator:checked {{
    background: {PURPLE}; border-color: {BRIGHT};
}}
QSplitter::handle {{ background: {BLACK}; }}
QScrollBar:vertical {{ background: transparent; width: 9px; }}
QScrollBar:horizontal {{ background: transparent; height: 9px; }}
QScrollBar::handle {{
    background: #44376191; background: #443761; border-radius: 4px;
    min-height: 28px; min-width: 28px;
}}
QScrollBar::handle:hover {{ background: {PURPLE}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
""".replace("background: #44376191; ", "")

if MAC:
    # Lo stile del Mac disegna la freccia dei menu come un puntino.
    ARROW = (Path(__file__).resolve().parent / "assets/freccia.png").as_posix()
    STYLE += f"""
QPushButton::menu-indicator {{
    image: url("{ARROW}"); width: 8px; height: 5px; right: 6px;
}}
"""
