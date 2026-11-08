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
        self.gain_note = QLabel("Channel order is R, G, B, G2. Unit gains (1,1,1,1) are not calibrated "
            "or camera as-shot white balance. Set gains appropriate to your sequence. "
            "Automatic white balance and automatic brightness are disabled.")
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
        self.update_controls()

    def update_controls(self):
        rawpy = self.backend.currentData() == "rawpy"
        self.gains_widget.setEnabled(rawpy)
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
        return RawSettings(backend=self.backend.currentData(),
            rawtherapee_path=self.rawtherapee_path.text().strip(), pp3_path=self.pp3_path.text().strip(),
            white_balance=tuple(control.value() for control in self.white_balance))

    def accept(self):
        try:
            self.settings()
        except ValueError as error:
            QMessageBox.warning(self, "Invalid RAW settings", str(error))
            return
        super().accept()
