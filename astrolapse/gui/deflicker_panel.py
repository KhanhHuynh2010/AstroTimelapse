"""Deflicker controls without image-processing work on the GUI thread."""
from PySide6.QtCore import Signal
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QCheckBox, QLabel, QSlider,
                               QDoubleSpinBox, QPushButton, QComboBox)
from PySide6.QtCore import Qt

from astrolapse.core.deflicker_engine import DeflickerSettings
from .theme import section_title


class DeflickerPanel(QWidget):
    settings_changed = Signal()
    mode_changed = Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName("sidePanel")
        # A plain QWidget subclass only paints a stylesheet background with this.
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setMinimumWidth(220)
        self.setMaximumWidth(300)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(8)
        # Analyze stays usable while the controls below wait for an analysis.
        self.analyze_button = QPushButton("Analyze")
        self.analyze_button.setObjectName("primaryButton")
        layout.addWidget(self.analyze_button)
        layout.addSpacing(8)
        self.controls = QWidget()
        outer = layout
        layout = QVBoxLayout(self.controls)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        outer.addWidget(self.controls)
        layout.addWidget(section_title("Deflicker"))
        self.enabled = QCheckBox("Enable Deflicker")
        self.enabled.setChecked(True)
        layout.addWidget(self.enabled)
        self.strength_label = QLabel("Strength: 100%")
        layout.addWidget(self.strength_label)
        self.strength = QSlider(Qt.Orientation.Horizontal)
        self.strength.setRange(0, 100)
        self.strength.setValue(100)
        self.strength.setToolTip("How much of the calculated correction is applied")
        layout.addWidget(self.strength)
        layout.addWidget(QLabel("Correction limit"))
        self.ev_limit = QDoubleSpinBox()
        self.ev_limit.setRange(0, 10)
        self.ev_limit.setSingleStep(0.25)
        self.ev_limit.setValue(2)
        self.ev_limit.setSuffix(" EV")
        self.ev_limit.setToolTip("Largest exposure change applied to any frame")
        layout.addWidget(self.ev_limit)
        self.reset = QPushButton("Reset Settings")
        layout.addWidget(self.reset)
        layout.addSpacing(12)
        layout.addWidget(section_title("Preview"))
        self.mode = QComboBox()
        self.mode.addItems(["Original", "Corrected"])
        layout.addWidget(self.mode)
        layout = outer
        self.ev_label = QLabel("Analyze to calculate correction")
        self.ev_label.setObjectName("valueLabel")
        self.ev_label.setWordWrap(True)
        layout.addWidget(self.ev_label)
        layout.addStretch()
        note = QLabel("Images must be sRGB: untagged, or with an embedded sRGB profile (Lightroom/Photoshop "
                      "sRGB exports). Adobe RGB/ProPhoto/P3 are rejected. "
                      "Positive EV can clip highlights; inspect before exporting.")
        note.setObjectName("mutedLabel")
        note.setWordWrap(True)
        layout.addWidget(note)
        self.enabled.toggled.connect(lambda checked: self.settings_changed.emit())
        self.strength.valueChanged.connect(self._strength_changed)
        self.ev_limit.valueChanged.connect(lambda value: self.settings_changed.emit())
        self.mode.currentIndexChanged.connect(lambda index: self.mode_changed.emit())
        self.reset.clicked.connect(self.reset_settings)

    def _strength_changed(self, value):
        self.strength_label.setText(f"Strength: {value}%")
        self.settings_changed.emit()

    def settings(self):
        return DeflickerSettings(enabled=self.enabled.isChecked(),
            strength=self.strength.value() / 100, ev_limit=self.ev_limit.value())

    def set_settings(self, settings):
        for control, value in ((self.enabled, settings.enabled),
                               (self.strength, round(settings.strength * 100)),
                               (self.ev_limit, settings.ev_limit)):
            control.blockSignals(True)
            if isinstance(control, QCheckBox):
                control.setChecked(value)
            else:
                control.setValue(value)
            control.blockSignals(False)
        self.strength_label.setText(f"Strength: {self.strength.value()}%")

    def reset_settings(self):
        self.set_settings(DeflickerSettings())
        self.settings_changed.emit()

    def corrected(self):
        return self.mode.currentIndex() == 1

