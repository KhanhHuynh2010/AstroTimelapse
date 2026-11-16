"""Per-frame capture metadata and analysis values in a read-only table."""
import math
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QAbstractItemView, QHeaderView, QTableWidget, QTableWidgetItem

from astrolapse.core.frame_metadata import capture_intervals, format_shutter

COLUMNS = ("#", "File", "ISO", "Shutter", "Aperture", "Interval (s)", "Captured",
           "Luminance (EV)", "Target (EV)", "Correction (EV)")
_ANALYSIS_COLUMN = 7


def _ev(value):
    return "" if value is None else f"{math.log2(max(value, 1e-10)):+.3f}"


class FrameTable(QTableWidget):
    frame_selected = Signal(int)

    def __init__(self):
        super().__init__(0, len(COLUMNS))
        self.setHorizontalHeaderLabels(COLUMNS)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.verticalHeader().setVisible(False)
        self.verticalHeader().setDefaultSectionSize(20)
        self.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.horizontalHeader().setStretchLastSection(True)
        self.currentCellChanged.connect(self._current_changed)

    def _current_changed(self, row, column, previous_row, previous_column):
        if row >= 0 and row != previous_row:
            self.frame_selected.emit(row)

    def _set(self, row, column, text, align_right=True):
        item = self.item(row, column)
        if item is not None:
            # Reuse cells: dragging Strength updates every row on each step,
            # and most texts do not change.
            if item.text() != text:
                item.setText(text)
            return
        item = QTableWidgetItem(text)
        if align_right:
            item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.setItem(row, column, item)

    def set_sequence(self, sequence):
        self.blockSignals(True)
        self.setUpdatesEnabled(False)
        try:
            frames = sequence.frames if sequence else []
            metadata = sequence.metadata if sequence and len(sequence.metadata) == len(frames) else []
            intervals = capture_intervals(metadata) if metadata else [None] * len(frames)
            # Rebuild from empty so cells of a previous sequence are not reused.
            self.setRowCount(0)
            self.setRowCount(len(frames))
            for row, path in enumerate(frames):
                meta = metadata[row] if metadata else None
                interval = intervals[row]
                self._set(row, 0, str(row + 1))
                self._set(row, 1, Path(path).name, align_right=False)
                self._set(row, 2, f"{meta.iso:g}" if meta and meta.iso else "n/a")
                self._set(row, 3, format_shutter(meta.exposure_time if meta else None))
                self._set(row, 4, f"f/{meta.f_number:g}" if meta and meta.f_number else "n/a")
                self._set(row, 5, "" if interval is None else f"{interval:g}")
                self._set(row, 6, meta.captured.isoformat(sep=" ") if meta and meta.captured else "",
                          align_right=False)
                for column in range(_ANALYSIS_COLUMN, len(COLUMNS)):
                    self._set(row, column, "")
        finally:
            self.setUpdatesEnabled(True)
            self.blockSignals(False)

    def set_analysis(self, analysis, corrections):
        """Show measured/target brightness in EV and the per-frame correction."""
        self.setUpdatesEnabled(False)
        try:
            for row in range(self.rowCount()):
                frame = analysis.frames[row] if analysis and row < len(analysis.frames) else None
                target = analysis.target[row] if analysis and row < len(analysis.target) else None
                ev = corrections[row] if corrections and row < len(corrections) else None
                if frame is not None and frame.error:
                    self._set(row, _ANALYSIS_COLUMN, "failed")
                    self.item(row, _ANALYSIS_COLUMN).setToolTip(frame.error)
                else:
                    self._set(row, _ANALYSIS_COLUMN, _ev(frame.brightness if frame else None))
                    if self.item(row, _ANALYSIS_COLUMN).toolTip():
                        self.item(row, _ANALYSIS_COLUMN).setToolTip("")
                self._set(row, _ANALYSIS_COLUMN + 1, _ev(target))
                self._set(row, _ANALYSIS_COLUMN + 2, "" if ev is None else f"{ev:+.3f}")
        finally:
            self.setUpdatesEnabled(True)

    def set_current(self, index):
        if 0 <= index < self.rowCount() and index != self.currentRow():
            self.blockSignals(True)
            self.setCurrentCell(index, 0)
            self.blockSignals(False)
            self.scrollToItem(self.item(index, 0))
