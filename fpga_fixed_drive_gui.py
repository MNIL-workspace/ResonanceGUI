"""Dedicated fixed-drive dialog; no pressure writes or particle triggering."""
from collections import deque
from datetime import datetime
from threading import Event

import pyqtgraph as pg
from PyQt5.QtCore import QThread, pyqtSignal
from PyQt5.QtWidgets import (QDialog, QDoubleSpinBox, QFormLayout, QHBoxLayout,
                             QLabel, QPushButton, QVBoxLayout)

from fpga_fixed_drive import record_fixed_drive
from raw_binary import RAW_SAVE_FILTERS, with_raw_extension
from fpga_i18n import FileDialog


class FixedDriveWorker(QThread):
    preview = pyqtSignal(float, float, float, int, float)
    result = pyqtSignal(str)

    def __init__(self, controller, path, frequency, drive, drive_output, parent=None):
        super().__init__(parent)
        self.controller = controller
        self.path, self.frequency, self.drive = path, frequency, drive
        self.drive_output = drive_output
        self.stop_requested = Event()

    def run(self):
        try:
            count = record_fixed_drive(self.controller, self.path, self.frequency, self.drive,
                                       drive_output=self.drive_output,
                                       stopped=self.stop_requested.is_set, preview=self.preview.emit)
            self.result.emit(f"종료 · 수신 {count:,}쌍 · {self.path}")
        except Exception as exc:
            self.result.emit(f"중단: {exc} · 생성된 CSV에는 중단 전 데이터가 남을 수 있습니다.")


class FixedDriveDialog(QDialog):
    def __init__(self, parent, controller, center_hz, drive, drive_output):
        super().__init__(parent)
        self.controller = controller
        self.drive_output = drive_output
        self.worker = None
        self.history = (deque(maxlen=300), deque(maxlen=300), deque(maxlen=300))
        self.setWindowTitle("FPGA 고정 주파수 구동 · I/Q")
        self.resize(760, 620)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        layout.addLayout(form)
        self.frequency = QDoubleSpinBox()
        self.frequency.setDecimals(4)
        self.frequency.setRange(1, 6_249_999)
        self.frequency.setValue(center_hz)
        self.frequency.setSuffix(" Hz")
        self.drive = QDoubleSpinBox()
        self.drive.setDecimals(4)
        self.drive.setRange(.0001, 1)
        self.drive.setSingleStep(.001)
        self.drive.setValue(drive if drive > 0 else .005)
        self.drive.setSuffix(" FS")
        form.addRow("Drive Output", QLabel(self.drive_output))
        form.addRow("구동 주파수", self.frequency)
        form.addRow("Drive (전압 아님)", self.drive)
        note = QLabel("PLL 추적 없이 구동합니다. 센서 응답은 FPGA mixdown counts입니다. "
                      "그래프는 패킷 요약, CSV는 수신한 I/Q 쌍을 저장합니다.")
        note.setWordWrap(True)
        layout.addWidget(note)
        self.curves = []
        for label, unit in (("Magnitude", "counts"), ("Phase", "deg")):
            plot = pg.PlotWidget()
            plot.setLabel("left", label, units=unit)
            plot.setLabel("bottom", "Host UDP arrival", units="s")
            self.curves.append(plot.plot(pen=pg.mkPen("#63b4ff", width=2)))
            layout.addWidget(plot)
        row = QHBoxLayout()
        self.start_button = QPushButton("CSV 선택 및 시작")
        self.stop_button = QPushButton("정지")
        self.stop_button.setEnabled(False)
        self.start_button.clicked.connect(self.start)
        self.stop_button.clicked.connect(self.stop)
        row.addWidget(self.start_button)
        row.addWidget(self.stop_button)
        layout.addLayout(row)
        self.status = QLabel("대기 · 시작 전까지 출력하지 않습니다.")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)

    def start(self):
        if self.worker is not None:
            return
        path, selected = FileDialog.getSaveFileName(
            self, "고정 주파수 I/Q 저장", datetime.now().strftime("fpga_fixed_%Y%m%d_%H%M%S.rgraw"),
            RAW_SAVE_FILTERS)
        if not path:
            return
        path = with_raw_extension(path, selected)
        for history in self.history:
            history.clear()
        for curve in self.curves:
            curve.setData([], [])
        self.worker = FixedDriveWorker(self.controller, path, self.frequency.value(),
                                       self.drive.value(), self.drive_output, parent=self)
        self.worker.preview.connect(self.update_preview)
        self.worker.result.connect(self.status.setText)
        self.worker.finished.connect(self._worker_finished)
        for widget in (self.start_button, self.drive, self.frequency):
            widget.setEnabled(False)
        self.stop_button.setEnabled(True)
        self.status.setText("FPGA 설정 중…")
        self.worker.start()

    def update_preview(self, t, magnitude, phase, count, actual):
        for history, value in zip(self.history, (t, magnitude, phase)):
            history.append(value)
        for curve, values in zip(self.curves, self.history[1:]):
            curve.setData(list(self.history[0]), list(values))
        if self.worker and not self.worker.stop_requested.is_set():
            self.status.setText(f"구동 {actual:,.4f} Hz · 수신 {count:,}쌍")

    def stop(self):
        if self.worker is not None:
            self.worker.stop_requested.set()
            self.stop_button.setEnabled(False)
            self.status.setText("FPGA 출력 정지 및 파일 닫는 중…")

    def _worker_finished(self):
        worker, self.worker = self.worker, None
        worker.deleteLater()
        self.stop_button.setEnabled(False)
        for widget in (self.start_button, self.drive, self.frequency):
            widget.setEnabled(True)

    def reject(self):
        if self.worker is not None:
            self.stop()
            return
        super().reject()

    def closeEvent(self, event):
        if self.worker is not None:
            self.stop()
            event.ignore()
            return
        super().closeEvent(event)
