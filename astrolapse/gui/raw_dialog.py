"""Explicit RAW decoding settings shared by every frame in a sequence."""
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QFormLayout, QHBoxLayout,
    QLabel, QComboBox, QDoubleSpinBox, QLineEdit, QPushButton, QFileDialog,
    QDialogButtonBox, QMessageBox, QWidget)

from astrolapse.core.raw_decoder import RawSettings


class RawSettingsDialog(QDialog):
    def __init__(self, settings, parent=None):
        super().__init__(parent)
        self.setWindowTitle("RAW decoding settings")
        self.resize(620, 470)
        layout = QVBoxLayout(self)
        note = QLabel("RAW extensions are candidate inputs, not camera compatibility promises. "
            "Decoding depends on the installed LibRaw version or external converter. "
            "Original RAW files are never modified.")
        note.setWordWrap(True)
        layout.addWidget(note)
        form = QFormLayout()
        self.backend = QComboBox()
        self.backend.addItem("rawpy / LibRaw", "rawpy")
        self.backend.addItem("External RawTherapee (explicit fallback)", "rawtherapee")
        self.backend.setCurrentIndex(self.backend.findData(settings.backend))
        form.addRow("Decoder", self.backend)
        self.initial = settings
        self.wb_source = QComboBox()
        self.wb_source.addItem("As shot (camera WB of first frame, locked)", "first_frame")
        self.wb_source.addItem("Custom gains", "custom")
        self.wb_source.setCurrentIndex(self.wb_source.findData(settings.white_balance_source))
        form.addRow("White balance", self.wb_source)
        self.gains_widget = QWidget()
        gains = QFormLayout(self.gains_widget)
        gains.setContentsMargins(0, 0, 0, 0)
        self.white_balance = []
        for name, value in zip(("Red", "Green", "Blue", "Second green"), settings.white_balance):
            control = QDoubleSpinBox()
            control.setDecimals(6)
            control.setRange(0.000001, 32)
            control.setValue(value)
            self.white_balance.append(control)
            gains.addRow(name, control)
        form.addRow("Fixed rawpy gains", self.gains_widget)
        self.gain_note = QLabel("Channel order is R, G, B, G2. As shot reads the camera white balance of "
            "the first RAW at import and applies it to every frame, avoiding colour flicker from "
            "in-camera auto white balance. Custom gains start from the locked as-shot values. "
            "Unit gains (1,1,1,1) are not calibrated: raw sensor balance looks green.")
        self.gain_note.setWordWrap(True)
        form.addRow(self.gain_note)
        self.rawtherapee_path = QLineEdit(settings.rawtherapee_path)
        executable = QHBoxLayout()
        executable.addWidget(self.rawtherapee_path)
        self.executable_browse = QPushButton("Browse…")
        self.executable_browse.clicked.connect(self.choose_executable)
        executable.addWidget(self.executable_browse)
        form.addRow("RawTherapee CLI", executable)
        self.pp3_path = QLineEdit(settings.pp3_path)
        profile = QHBoxLayout()
        profile.addWidget(self.pp3_path)
        self.profile_browse = QPushButton("Browse…")
        self.profile_browse.clicked.connect(self.choose_profile)
        profile.addWidget(self.profile_browse)
        form.addRow("Fixed processing profile", profile)
        self.profile_note = QLabel("RawTherapee uses the selected profile for fixed white balance. "
            "The profile must request consistent sRGB output without automatic exposure; "
            "unsupported profile settings produce a decoding error. rawpy gains are inactive in this mode.")
        self.profile_note.setWordWrap(True)
        form.addRow(self.profile_note)
        layout.addLayout(form)
        result_note = QLabel("Changing RAW settings for a loaded RAW sequence rescans it in the background "
            "and discards its old analysis. Cancellation retains the previous project and settings.")
        result_note.setWordWrap(True)
        layout.addWidget(result_note)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.backend.currentIndexChanged.connect(self.update_controls)
        self.wb_source.currentIndexChanged.connect(self.update_controls)
        self.update_controls()

    def update_controls(self):
        rawpy = self.backend.currentData() == "rawpy"
        self.wb_source.setEnabled(rawpy)
        self.gains_widget.setEnabled(rawpy and self.wb_source.currentData() == "custom")
        self.gain_note.setEnabled(rawpy)
        for control in (self.rawtherapee_path, self.executable_browse, self.pp3_path,
                        self.profile_browse, self.profile_note):
            control.setEnabled(not rawpy)

    def choose_executable(self):
        filename, _ = QFileDialog.getOpenFileName(self, "Choose RawTherapee CLI", self.rawtherapee_path.text(),
                                                 "Executable (*.exe);;All files (*)")
        if filename:
            self.rawtherapee_path.setText(filename)

    def choose_profile(self):
        filename, _ = QFileDialog.getOpenFileName(self, "Choose fixed processing profile", self.pp3_path.text(),
                                                 "RawTherapee profile (*.pp3);;All files (*)")
        if filename:
            self.pp3_path.setText(filename)

    def settings(self):
        common = {"backend": self.backend.currentData(),
                  "rawtherapee_path": self.rawtherapee_path.text().strip(),
                  "pp3_path": self.pp3_path.text().strip()}
        if self.wb_source.currentData() == "custom":
            return RawSettings(**common, white_balance=tuple(control.value() for control in self.white_balance),
                               white_balance_source="custom")
        # Keep already locked gains so confirming unchanged settings does not rescan.
        locked = self.initial.white_balance_source == "first_frame"
        return RawSettings(**common, white_balance_source="first_frame",
            white_balance=self.initial.white_balance if locked else (1.0, 1.0, 1.0, 1.0),
            white_balance_reference=self.initial.white_balance_reference if locked else "")

    def accept(self):
        try:
            self.settings()
        except ValueError as error:
            QMessageBox.warning(self, "Invalid RAW settings", str(error))
            return
        super().accept()
