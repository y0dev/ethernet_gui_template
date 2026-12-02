"""View > Sidebar > Arrange pages…: reorder the sidebar and choose which pages it shows."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

KEY_ROLE = Qt.ItemDataRole.UserRole


class ArrangePagesDialog(QDialog):
    """A checklist of pages: drag or use Up/Down to order, untick to hide."""

    def __init__(self, pages: list[tuple[str, str]], order: list[str], hidden: set[str],
                 default_order: list[str], parent: QWidget | None = None) -> None:
        """Build the list in the current order.

        Args:
            pages: ``(key, title)`` of every page.
            order: Current sidebar order of the keys.
            hidden: Keys currently hidden.
            default_order: Order restored by Reset.
            parent: Optional parent widget.
        """
        super().__init__(parent)
        self.setWindowTitle("Arrange pages")
        self.setMinimumSize(360, 420)
        self.titles = dict(pages)
        self.default_order = list(default_order)
        layout = QVBoxLayout(self)
        hint = QLabel("Drag pages, or use Up / Down, to set the sidebar order. Untick a page to hide it.")
        hint.setObjectName("Dim")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        body = QHBoxLayout()
        self.list = QListWidget()
        self.list.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.list.setDefaultDropAction(Qt.DropAction.MoveAction)
        body.addWidget(self.list, 1)
        side = QVBoxLayout()
        self.up_button = QPushButton("Up")
        self.down_button = QPushButton("Down")
        self.show_all_button = QPushButton("Show all")
        self.reset_button = QPushButton("Reset")
        self.up_button.clicked.connect(lambda: self.move(-1))
        self.down_button.clicked.connect(lambda: self.move(1))
        self.show_all_button.clicked.connect(self.show_all)
        self.reset_button.clicked.connect(lambda: self.fill(self.default_order, set()))
        for b in (self.up_button, self.down_button, self.show_all_button, self.reset_button):
            side.addWidget(b)
        side.addStretch(1)
        body.addLayout(side)
        layout.addLayout(body, 1)

        self.error = QLabel("")
        self.error.setObjectName("Dim")
        layout.addWidget(self.error)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._validate_and_accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.fill(order, hidden)

    def fill(self, order: list[str], hidden: set[str]) -> None:
        """Show the pages in ``order``, ticked unless hidden.

        Args:
            order: Page keys in sidebar order; pages missing from it go last.
            hidden: Keys to show unticked.
        """
        self.list.clear()
        keys = [k for k in order if k in self.titles] + [k for k in self.titles if k not in order]
        for key in keys:
            item = QListWidgetItem(self.titles[key])
            item.setData(KEY_ROLE, key)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsDragEnabled)
            item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsDropEnabled)
            item.setCheckState(Qt.CheckState.Unchecked if key in hidden else Qt.CheckState.Checked)
            self.list.addItem(item)
        self.list.setCurrentRow(0)

    def move(self, step: int) -> None:
        """Move the selected page up (-1) or down (+1).

        Args:
            step: Rows to move.
        """
        row = self.list.currentRow()
        target = row + step
        if row < 0 or not 0 <= target < self.list.count():
            return
        item = self.list.takeItem(row)
        self.list.insertItem(target, item)
        self.list.setCurrentRow(target)

    def show_all(self) -> None:
        """Tick every page."""
        for i in range(self.list.count()):
            self.list.item(i).setCheckState(Qt.CheckState.Checked)

    def order(self) -> list[str]:
        """Return the page keys in the order shown.

        Returns:
            Every key, visible or not.
        """
        return [self.list.item(i).data(KEY_ROLE) for i in range(self.list.count())]

    def hidden(self) -> set[str]:
        """Return the keys of the unticked pages.

        Returns:
            Hidden page keys.
        """
        return {self.list.item(i).data(KEY_ROLE) for i in range(self.list.count())
                if self.list.item(i).checkState() != Qt.CheckState.Checked}

    def _validate_and_accept(self) -> None:
        """Refuse to hide every page."""
        if len(self.hidden()) >= self.list.count():
            self.error.setText("Keep at least one page visible.")
            return
        self.accept()
