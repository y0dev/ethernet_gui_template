"""Help > How to: the step-by-step guides in ``docs/guides``, readable inside the app.

Each menu entry opens :class:`HowToDialog` on one guide. The dialog lists every
guide on the left and shows the selected one (Markdown, with its images and
links between guides) on the right.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QSplitter,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from ...core.config import PROJECT_ROOT

GUIDES_DIR = PROJECT_ROOT / "docs" / "guides"

#: (menu text, file in docs/guides); None is a separator
GUIDES: list[tuple[str, str] | None] = [
    ("Add DLL functions to the Operations Menu", "dll-hooks.md"),
    ("Write Python menu hooks", "menu-hooks.md"),
    ("Pick a layout for the menu", "menu-templates.md"),
    None,
    ("Configure the server (and share it as YAML)", "device-operations.md"),
    ("Decode your device's frames", "protocol-decoder.md"),
    None,
    ("Build your own page", "custom-page.md"),
    ("Set up a database page", "database-page.md"),
    ("Rename the app, change colours, arrange pages", "branding-and-layout.md"),
    ("Build a standalone executable", "build-executable.md"),
    None,
    ("All guides", "README.md"),
]


def guide_entries() -> list[tuple[str, str]]:
    """Return the guides without separators.

    Returns:
        ``(title, file name)`` pairs in menu order.
    """
    return [g for g in GUIDES if g is not None]


class HowToDialog(QDialog):
    """A guide reader: guide list on the left, the guide on the right."""

    def __init__(self, parent: QWidget | None = None, guides_dir: Path = GUIDES_DIR) -> None:
        """Build the reader; call :meth:`show_guide` to pick a guide.

        Args:
            parent: Optional parent widget.
            guides_dir: Folder holding the guide Markdown files.
        """
        super().__init__(parent)
        self.guides_dir = Path(guides_dir)
        self.setWindowTitle("How to")
        self.resize(1100, 760)
        layout = QVBoxLayout(self)
        split = QSplitter()
        self.list = QListWidget()
        for title, name in guide_entries():
            item = QListWidgetItem(title)
            item.setData(Qt.ItemDataRole.UserRole, name)
            self.list.addItem(item)
        self.list.currentItemChanged.connect(
            lambda item, _prev: item is not None and self.show_guide(item.data(Qt.ItemDataRole.UserRole)))
        self.browser = QTextBrowser()
        self.browser.setOpenExternalLinks(True)
        self.browser.setSearchPaths([str(self.guides_dir), str(self.guides_dir.parent / "images")])
        split.addWidget(self.list)
        split.addWidget(self.browser)
        split.setStretchFactor(1, 1)
        split.setSizes([280, 820])
        layout.addWidget(split, 1)

        row = QHBoxLayout()
        self.back_button = QPushButton("‹ Back")
        self.back_button.clicked.connect(self.browser.backward)
        self.browser.backwardAvailable.connect(self.back_button.setEnabled)
        self.back_button.setEnabled(False)
        self.missing = QLabel("")
        self.missing.setObjectName("Dim")
        close = QPushButton("Close")
        close.clicked.connect(self.close)
        row.addWidget(self.back_button)
        row.addWidget(self.missing, 1)
        row.addWidget(close)
        layout.addLayout(row)

    def show_guide(self, name: str) -> bool:
        """Show one guide and select it in the list.

        Args:
            name: File name in the guides folder, e.g. ``dll-hooks.md``.

        Returns:
            False if the file is missing (a message is shown instead).
        """
        for i in range(self.list.count()):
            item = self.list.item(i)
            if item.data(Qt.ItemDataRole.UserRole) == name and self.list.currentRow() != i:
                self.list.blockSignals(True)
                self.list.setCurrentRow(i)
                self.list.blockSignals(False)
        path = self.guides_dir / name
        if not path.is_file():
            self.browser.setMarkdown(f"# Guide not found\n\n`{path}` is missing. The guides ship in "
                                     "`docs/guides` next to the application.")
            self.missing.setText(f"missing: {path}")
            return False
        self.missing.setText(str(path))
        self.browser.setSource(QUrl.fromLocalFile(str(path)))
        return True
