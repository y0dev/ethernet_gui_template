"""Application theme: dark and light palettes, the stylesheet, and switching between them.

The palette is held in module constants (``theme.BG``, ``theme.OK``, …) that
pages read when they draw, so after :func:`set_mode` and :func:`apply_theme`
everything picks up the new colours. Listen to ``notifier.changed`` to restyle
inline colours you set yourself.

Modes: ``dark`` (default), ``light`` and ``system`` (follows the operating
system's light/dark setting, also when it changes while the app runs).
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontDatabase, QGuiApplication, QPalette
from PySide6.QtWidgets import QApplication

from ...core.config import PROJECT_ROOT

MODES = ("dark", "light", "system")
#: arrow images for spin boxes and drop-downs (a grey readable on both palettes)
ICONS = (PROJECT_ROOT / "resources" / "icons").as_posix()

#: every palette defines every key; ALT_ROW … PORTED are only used inside the app
PALETTES: dict[str, dict[str, str]] = {
    "dark": {
        "BG": "#14181e", "BG_ALT": "#1a2029", "BG_RAISED": "#212935", "BORDER": "#2e3846",
        "TEXT": "#d6dde6", "TEXT_DIM": "#8b97a7", "ACCENT": "#3d8bfd", "ACCENT_DIM": "#24538f",
        "OK": "#2fbf71", "WARN": "#e0a526", "ERROR": "#e5484d", "RX_COLOR": "#5fb3ff", "TX_COLOR": "#f0a35e",
        "ALT_ROW": "#1d242e", "SELECTION_TEXT": "#ffffff", "PRIMARY_HOVER": "#5a9dff",
        "SCROLL_HOVER": "#3d4a5c", "ANALYZED": "#9aa9bd", "READY": "#7fb2ff", "PORTED": "#b48cff",
    },
    "light": {
        "BG": "#f4f6f9", "BG_ALT": "#ffffff", "BG_RAISED": "#eceff3", "BORDER": "#cdd4dd",
        "TEXT": "#1c2330", "TEXT_DIM": "#5d6878", "ACCENT": "#2563eb", "ACCENT_DIM": "#cfe0fd",
        "OK": "#15803d", "WARN": "#b45309", "ERROR": "#dc2626", "RX_COLOR": "#0369a1", "TX_COLOR": "#c2410c",
        "ALT_ROW": "#f6f8fb", "SELECTION_TEXT": "#1c2330", "PRIMARY_HOVER": "#3b76f0",
        "SCROLL_HOVER": "#a9b3c0", "ANALYZED": "#5b6b80", "READY": "#1d4ed8", "PORTED": "#7c3aed",
    },
}

BG = BG_ALT = BG_RAISED = BORDER = TEXT = TEXT_DIM = ACCENT = ACCENT_DIM = ""
OK = WARN = ERROR = RX_COLOR = TX_COLOR = ""
ALT_ROW = SELECTION_TEXT = PRIMARY_HOVER = SCROLL_HOVER = ANALYZED = READY = PORTED = ""

#: keys accepted in project.json -> "theme"
THEME_KEYS = {
    "background": "BG", "panel": "BG_ALT", "input": "BG_RAISED", "border": "BORDER",
    "text": "TEXT", "text_dim": "TEXT_DIM", "accent": "ACCENT", "accent_dim": "ACCENT_DIM",
    "ok": "OK", "warning": "WARN", "error": "ERROR", "rx": "RX_COLOR", "tx": "TX_COLOR",
}

STATE_COLORS: dict[str, str] = {}
PORTING_STATUS_COLORS: dict[str, str] = {}
LOG_LEVEL_COLORS: dict[str, str] = {}

#: chosen mode (``dark``, ``light`` or ``system``) and the palette in use (``dark`` or ``light``)
MODE = "dark"
ACTIVE = "dark"
#: project.json -> theme overrides, applied on top of whichever palette is active
_OVERRIDES: dict[str, str] = {}


class _Notifier(QObject):
    #: the effective palette name (``dark`` or ``light``) after a change
    changed = Signal(str)


notifier = _Notifier()


def _rebuild_color_maps() -> None:
    """Refill the state, porting-status and log-level colour maps from the palette."""
    STATE_COLORS.clear()
    STATE_COLORS.update({"Connected": OK, "Listening": OK, "Connecting": WARN, "Disconnected": TEXT_DIM,
                         "Error": ERROR})
    PORTING_STATUS_COLORS.clear()
    PORTING_STATUS_COLORS.update({
        "Not Analyzed": TEXT_DIM, "Analyzed": ANALYZED, "Ready to Port": READY, "In Progress": ACCENT,
        "Ported": PORTED, "Verification Required": WARN, "Verified": OK, "Blocked": ERROR,
    })
    LOG_LEVEL_COLORS.clear()
    LOG_LEVEL_COLORS.update({"DEBUG": TEXT_DIM, "INFO": TEXT, "WARNING": WARN, "ERROR": ERROR, "CRITICAL": ERROR})


def system_prefers_dark() -> bool:
    """Report whether the operating system is set to a dark appearance.

    Returns:
        True for dark, and also when the system does not say (the app's default).
    """
    app = QGuiApplication.instance()
    if app is None:
        return True
    return QGuiApplication.styleHints().colorScheme() != Qt.ColorScheme.Light


def effective_mode(mode: str | None = None) -> str:
    """Resolve a mode to the palette it uses.

    Args:
        mode: ``dark``, ``light`` or ``system``; default the current :data:`MODE`.

    Returns:
        ``dark`` or ``light``.
    """
    mode = MODE if mode is None else mode
    if mode == "system":
        return "dark" if system_prefers_dark() else "light"
    return mode


def _load_palette() -> None:
    """Fill the module colours from the active palette plus the project overrides."""
    globals().update(PALETTES[ACTIVE])
    for key, value in _OVERRIDES.items():
        globals()[THEME_KEYS[key]] = value
    _rebuild_color_maps()


def set_mode(mode: str) -> str:
    """Choose dark, light or system colours (call :func:`apply_theme` to show them).

    Args:
        mode: ``dark``, ``light`` or ``system``.

    Returns:
        The palette now in use, ``dark`` or ``light``.

    Raises:
        ValueError: If the mode is unknown.
    """
    global MODE, ACTIVE, STYLESHEET
    if mode not in MODES:
        raise ValueError(f"theme must be one of {list(MODES)}, not {mode!r}")
    MODE = mode
    ACTIVE = effective_mode(mode)
    _load_palette()
    STYLESHEET = build_stylesheet()
    return ACTIVE


def configure_colors(overrides: dict[str, str]) -> None:
    """Apply colour overrides from ``project.json`` on top of every palette.

    Call this before any window is built.

    Args:
        overrides: Theme key to colour, e.g. ``{"accent": "#ff8800"}``. The
            keys are listed in ``THEME_KEYS``.

    Raises:
        ValueError: If a key is unknown or a value is not a valid colour.
    """
    global STYLESHEET
    unknown = sorted(set(overrides) - set(THEME_KEYS))
    if unknown:
        raise ValueError(f"unknown theme keys {unknown}; allowed: {sorted(THEME_KEYS)}")
    for key, value in overrides.items():
        if not QColor(value).isValid():
            raise ValueError(f"theme.{key}: {value!r} is not a colour")
    _OVERRIDES.clear()
    _OVERRIDES.update(overrides)
    _load_palette()
    STYLESHEET = build_stylesheet()


class LiveColors(Mapping):
    """A colour map whose values follow the current theme.

    ``LiveColors({"passed": "OK", "failed": "ERROR"})["passed"]`` is
    ``theme.OK`` at the time it is read, so module-level maps stay right
    after the theme is switched.
    """

    def __init__(self, names: dict[str, str]) -> None:
        """Map keys to theme constant names.

        Args:
            names: Key to constant name, e.g. ``{"passed": "OK"}``.
        """
        self._names = dict(names)

    def __getitem__(self, key: str) -> str:
        return globals()[self._names[key]]

    def __iter__(self) -> Iterator[str]:
        return iter(self._names)

    def __len__(self) -> int:
        return len(self._names)


_load_palette()



def monospace_font(point_size: int = 10) -> QFont:
    """Return the system's fixed-width font.

    Args:
        point_size: Font size in points.

    Returns:
        The monospace font.
    """
    font = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
    font.setPointSize(point_size)
    return font


def build_stylesheet() -> str:
    """Build the Qt stylesheet for the current palette.

    Returns:
        The stylesheet text.
    """
    return f"""
* {{ outline: 0; }}
QWidget {{ background: {BG}; color: {TEXT}; font-size: 10pt; }}
QMainWindow::separator {{ background: {BORDER}; width: 2px; height: 2px; }}
QToolTip {{ background: {BG_RAISED}; color: {TEXT}; border: 1px solid {BORDER}; padding: 4px; }}

QFrame#Sidebar {{ background: {BG_ALT}; border-right: 1px solid {BORDER}; }}
QListWidget#NavList {{ background: transparent; border: none; padding: 6px 0; }}
QListWidget#NavList::item {{ padding: 9px 14px; border-left: 3px solid transparent; color: {TEXT_DIM}; }}
QListWidget#NavList::item:hover {{ background: {BG_RAISED}; color: {TEXT}; }}
QListWidget#NavList::item:selected {{ background: {BG_RAISED}; color: {TEXT}; border-left: 3px solid {ACCENT}; }}
QLabel#AppTitle {{ font-size: 11pt; font-weight: 600; padding: 14px 14px 2px 14px; background: transparent; }}
QLabel#AppSubtitle {{ color: {TEXT_DIM}; font-size: 8pt; padding: 0 14px 10px 14px; background: transparent; }}

QLabel#PageTitle {{ font-size: 14pt; font-weight: 600; }}
QLabel#PageSubtitle {{ color: {TEXT_DIM}; }}
QLabel#Dim {{ color: {TEXT_DIM}; }}
QLabel#SectionTitle {{ color: {TEXT_DIM}; font-size: 8pt; font-weight: 600; letter-spacing: 1px; }}

QFrame#Card {{ background: {BG_ALT}; border: 1px solid {BORDER}; border-radius: 4px; }}
QLabel#CardValue {{ font-size: 18pt; font-weight: 600; background: transparent; }}
QLabel#CardLabel {{ color: {TEXT_DIM}; font-size: 8pt; background: transparent; }}

QPushButton {{
    background: {BG_RAISED}; border: 1px solid {BORDER}; border-radius: 3px;
    padding: 5px 12px; color: {TEXT};
}}
QPushButton:hover {{ border-color: {ACCENT}; }}
QPushButton:pressed {{ background: {ACCENT_DIM}; }}
QPushButton:disabled {{ color: {TEXT_DIM}; border-color: {BG_RAISED}; }}
QPushButton#Primary {{ background: {ACCENT}; border-color: {ACCENT}; color: white; }}
QPushButton#Primary:hover {{ background: {PRIMARY_HOVER}; }}
QPushButton#Primary:disabled {{ background: {BG_RAISED}; border-color: {BORDER}; color: {TEXT_DIM}; }}
QPushButton#Danger {{ border-color: {ERROR}; color: {ERROR}; }}
QPushButton#Danger:hover {{ background: {ERROR}; color: white; }}

QToolBar#ServerToolbar {{ background: {BG_ALT}; border-bottom: 1px solid {BORDER}; padding: 0; spacing: 0; }}
QFrame#ServerBar {{ background: {BG_ALT}; }}
QFrame#ServerBar QLabel {{ background: transparent; }}
QFrame#Card QFrame#ServerBar {{ background: transparent; }}
QPushButton:checked {{ background: {ACCENT_DIM}; border-color: {ACCENT}; }}

QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QPlainTextEdit, QTextEdit {{
    background: {BG_RAISED}; border: 1px solid {BORDER}; border-radius: 3px;
    padding: 4px 6px; selection-background-color: {ACCENT_DIM};
}}
QLineEdit:focus, QSpinBox:focus, QComboBox:focus, QPlainTextEdit:focus, QTextEdit:focus {{ border-color: {ACCENT}; }}
QComboBox QAbstractItemView {{ background: {BG_RAISED}; border: 1px solid {BORDER}; selection-background-color: {ACCENT_DIM}; }}
QSpinBox, QDoubleSpinBox {{ padding-right: 20px; }}
QSpinBox::up-button, QDoubleSpinBox::up-button, QSpinBox::down-button, QDoubleSpinBox::down-button {{
    subcontrol-origin: border; width: 18px; border: none; border-left: 1px solid {BORDER}; background: transparent;
}}
QSpinBox::up-button, QDoubleSpinBox::up-button {{ subcontrol-position: top right; border-top-right-radius: 3px; }}
QSpinBox::down-button, QDoubleSpinBox::down-button {{ subcontrol-position: bottom right; border-bottom-right-radius: 3px; }}
QSpinBox::up-button:hover, QDoubleSpinBox::up-button:hover,
QSpinBox::down-button:hover, QDoubleSpinBox::down-button:hover {{ background: {ACCENT_DIM}; }}
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {{ image: url({ICONS}/arrow-up.svg); width: 9px; height: 9px; }}
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {{ image: url({ICONS}/arrow-down.svg); width: 9px; height: 9px; }}
QComboBox {{ padding-right: 22px; }}
QComboBox::drop-down {{
    subcontrol-origin: padding; subcontrol-position: center right; width: 20px;
    border: none; border-left: 1px solid {BORDER};
}}
QComboBox::down-arrow {{ image: url({ICONS}/arrow-down.svg); width: 10px; height: 10px; }}
QCheckBox::indicator {{ width: 14px; height: 14px; border: 1px solid {BORDER}; background: {BG_RAISED}; border-radius: 2px; }}
QCheckBox::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; }}
QRadioButton::indicator {{ width: 12px; height: 12px; border: 1px solid {BORDER}; background: {BG_RAISED}; border-radius: 7px; }}
QRadioButton::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; }}

QTableView, QTreeView, QListView {{
    background: {BG_ALT}; alternate-background-color: {ALT_ROW}; border: 1px solid {BORDER};
    gridline-color: {BORDER}; selection-background-color: {ACCENT_DIM}; selection-color: {SELECTION_TEXT};
}}
QHeaderView::section {{
    background: {BG_RAISED}; color: {TEXT_DIM}; border: none; border-right: 1px solid {BORDER};
    border-bottom: 1px solid {BORDER}; padding: 5px 6px; font-weight: 600;
}}
QTableCornerButton::section {{ background: {BG_RAISED}; border: none; }}

QTabWidget::pane {{ border: 1px solid {BORDER}; top: -1px; }}
QTabBar::tab {{ background: {BG_ALT}; color: {TEXT_DIM}; padding: 6px 14px; border: 1px solid {BORDER}; border-bottom: none; }}
QTabBar::tab:selected {{ background: {BG}; color: {TEXT}; border-top: 2px solid {ACCENT}; }}

QGroupBox {{ border: 1px solid {BORDER}; border-radius: 4px; margin-top: 14px; padding-top: 8px; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 8px; padding: 0 4px; color: {TEXT_DIM}; }}

QDockWidget {{ titlebar-close-icon: none; }}
QDockWidget::title {{ background: {BG_RAISED}; padding: 5px 8px; border-bottom: 1px solid {BORDER}; }}
QStatusBar {{ background: {BG_ALT}; border-top: 1px solid {BORDER}; color: {TEXT_DIM}; }}
QStatusBar QLabel {{ background: transparent; padding: 0 8px; }}
QMenuBar {{ background: {BG_ALT}; border-bottom: 1px solid {BORDER}; }}
QMenuBar::item:selected, QMenu::item:selected {{ background: {ACCENT_DIM}; }}
QMenu {{ background: {BG_RAISED}; border: 1px solid {BORDER}; }}
QToolBar {{ background: {BG}; border: none; spacing: 6px; }}
QSplitter::handle {{ background: {BORDER}; }}
QScrollBar:vertical {{ background: {BG}; width: 10px; margin: 0; }}
QScrollBar:horizontal {{ background: {BG}; height: 10px; margin: 0; }}
QScrollBar::handle {{ background: {BORDER}; border-radius: 4px; min-height: 24px; min-width: 24px; }}
QScrollBar::handle:hover {{ background: {SCROLL_HOVER}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: none; }}
"""


STYLESHEET = build_stylesheet()


def apply_theme(app: QApplication) -> None:
    """Apply the Fusion style, palette and stylesheet to the application.

    Call again after :func:`set_mode`; ``notifier.changed`` then tells
    widgets with inline colours to restyle. In ``system`` mode the theme
    follows the operating system's light/dark switch from then on.

    Args:
        app: Running Qt application.
    """
    app.setStyle("Fusion")
    palette = QPalette()
    roles = {
        QPalette.ColorRole.Window: BG, QPalette.ColorRole.WindowText: TEXT,
        QPalette.ColorRole.Base: BG_ALT, QPalette.ColorRole.AlternateBase: ALT_ROW,
        QPalette.ColorRole.Text: TEXT, QPalette.ColorRole.Button: BG_RAISED,
        QPalette.ColorRole.ButtonText: TEXT, QPalette.ColorRole.Highlight: ACCENT_DIM,
        QPalette.ColorRole.HighlightedText: SELECTION_TEXT, QPalette.ColorRole.ToolTipBase: BG_RAISED,
        QPalette.ColorRole.ToolTipText: TEXT, QPalette.ColorRole.PlaceholderText: TEXT_DIM,
        QPalette.ColorRole.Link: ACCENT,
    }
    for role, color in roles.items():
        palette.setColor(role, QColor(color))
    app.setPalette(palette)
    app.setStyleSheet(build_stylesheet())
    _watch_system(app)
    notifier.changed.emit(ACTIVE)


_WATCHING: list[bool] = []


def _watch_system(app: QApplication) -> None:
    """Re-apply the theme when the OS switches light/dark while the mode is ``system``."""
    if _WATCHING:
        return
    _WATCHING.append(True)

    def on_scheme_changed(_scheme) -> None:
        if MODE == "system" and effective_mode() != ACTIVE:
            set_mode("system")
            apply_theme(app)

    QGuiApplication.styleHints().colorSchemeChanged.connect(on_scheme_changed)
