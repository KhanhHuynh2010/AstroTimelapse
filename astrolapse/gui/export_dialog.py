"""Choose a new output folder and corrected-sequence encoding settings."""
from pathlib import Path

from PySide6.QtWidgets import (QDialog, QVBoxLayout, QFormLayout, QHBoxLayout,
    QLabel, QLineEdit, QPushButton, QComboBox, QSpinBox, QDialogButtonBox,
    QFileDialog, QMessageBox)

from astrolapse.export.image_exporter import ExportSettings
from .video_dialog import unused_path


class ImageExportDialog(QDialog):
    def __init__(self, folder, settings, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Export corrected image sequence")
        self.resize(580, 220)
        layout = QVBoxLayout(self)
        note = QLabel("Choose a new folder name. Existing folders are never overwritten. "
                      "All frames must export successfully before the folder is published.")
        note.setWordWrap(True)
        layout.addWidget(note)
        form = QFormLayout()
        destination = QHBoxLayout()
        self.folder = QLineEdit(str(unused_path(Path(folder).parent / "AstroLapse-export")))
        destination.addWidget(self.folder)
        browse = QPushButton("Choose parent…")
        browse.clicked.connect(self.choose_parent)
        destination.addWidget(browse)
        form.addRow("New output folder", destination)
        self.format = QComboBox()
        self.format.addItems(["TIFF 16-bit", "TIFF 8-bit", "JPEG 8-bit"])
        self.format.setCurrentIndex(2 if settings.format == "jpeg" else (0 if settings.bit_depth == 16 else 1))
        form.addRow("Format", self.format)
        self.quality = QSpinBox()
        self.quality.setRange(1, 100)
        self.quality.setValue(settings.jpeg_quality)
        form.addRow("JPEG quality", self.quality)
        self.format.currentIndexChanged.connect(lambda: self.quality.setEnabled(self.format.currentIndex() == 2))
        self.quality.setEnabled(self.format.currentIndex() == 2)
        layout.addLayout(form)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Start Export")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def choose_parent(self):
        parent = QFileDialog.getExistingDirectory(self, "Choose parent for the new output folder",
                                                  str(Path(self.folder.text()).parent))
        if parent:
            self.folder.setText(str(unused_path(Path(parent) / "AstroLapse-export")))

    def accept(self):
        path = Path(self.folder.text().strip())
        if not self.folder.text().strip() or path.exists() or not path.parent.is_dir():
            QMessageBox.warning(self, "Invalid destination", "Enter a new folder inside an existing parent folder.")
            return
        super().accept()

    def settings(self):
        index = self.format.currentIndex()
        return ExportSettings(format="jpeg" if index == 2 else "tiff",
                              bit_depth=16 if index == 0 else 8,
                              jpeg_quality=self.quality.value())

    def destination(self):
        return Path(self.folder.text().strip())
