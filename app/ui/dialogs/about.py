"""Help > About: icon, name, version, description, developer, runtime versions, log folder."""

from __future__ import annotations

import platform
from pathlib import Path

import PySide6
from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices, QIcon
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ...project import ProjectProfile


class AboutDialog(QDialog):
    """The About box, laid out from the project profile."""

    def __init__(self, profile: ProjectProfile, log_dir: Path, parent: QWidget | None = None) -> None:
        """Build the dialog.

        Args:
            profile: Project profile (name, version, description, developer, icon).
            log_dir: Folder the log files are written to.
            parent: Optional parent widget.
        """
        super().__init__(parent)
        self.log_dir = Path(log_dir)
        self.setWindowTitle(f"About {profile.app_name}")
        self.setMinimumWidth(640)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(20, 20, 20, 16)
        top = QHBoxLayout()
        top.setSpacing(20)

        icon_label = QLabel()
        icon_label.setFixedSize(96, 96)
        icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        path = profile.icon_path()
        icon = QIcon(str(path)) if path is not None and path.is_file() else QApplication.windowIcon()
        if not icon.isNull():
            icon_label.setPixmap(icon.pixmap(88, 88))
        top.addWidget(icon_label, 0, Qt.AlignmentFlag.AlignTop)

        text = QVBoxLayout()
        self.name_label = QLabel(profile.app_name)
        self.name_label.setStyleSheet("font-size: 18pt; font-weight: 600;")
        self.version_label = QLabel(f"Version {profile.version}")
        self.version_label.setStyleSheet("font-size: 11pt;")
        text.addWidget(self.name_label)
        text.addWidget(self.version_label)
        self.description_label = QLabel(profile.description or profile.app_subtitle)
        self.description_label.setWordWrap(True)
        self.description_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        text.addSpacing(6)
        text.addWidget(self.description_label)
        text.addSpacing(6)

        grid = QGridLayout()
        grid.setHorizontalSpacing(24)
        grid.setVerticalSpacing(4)
        rows = [("Python", platform.python_version()), ("Qt (PySide6)", PySide6.__version__),
                ("Log files", str(self.log_dir))]
        if profile.developer:
            rows.insert(0, ("Developer", profile.developer))
        self.values: dict[str, QLabel] = {}
        for r, (name, value) in enumerate(rows):
            key = QLabel(name)
            key.setObjectName("Dim")
            val = QLabel(value)
            val.setToolTip(value)
            val.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            grid.addWidget(key, r, 0, Qt.AlignmentFlag.AlignTop)
            grid.addWidget(val, r, 1)
            self.values[name] = val
        grid.setColumnStretch(1, 1)
        text.addLayout(grid)
        top.addLayout(text, 1)
        outer.addLayout(top)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.open_logs_button = QPushButton("Open Log Folder")
        self.open_logs_button.clicked.connect(self.open_log_folder)
        self.close_button = QPushButton("Close")
        self.close_button.setDefault(True)
        self.close_button.clicked.connect(self.accept)
        buttons.addWidget(self.open_logs_button)
        buttons.addWidget(self.close_button)
        outer.addSpacing(10)
        outer.addLayout(buttons)

    def open_log_folder(self) -> bool:
        """Open the log folder in the file manager, creating it if needed.

        Returns:
            True if the file manager was asked to open it.
        """
        self.log_dir.mkdir(parents=True, exist_ok=True)
        return QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.log_dir)))
