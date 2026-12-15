"""Opt-in valve panel shared by both main instrument windows."""
from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtWidgets import (QApplication, QCheckBox, QComboBox, QGridLayout, QGroupBox,
                             QLabel, QPushButton, QSpinBox)

from valve_control import CHANNELS, LEGACY, LEGACY_MS, TIMED, ValveWorker, available_ports


class ValvePanel(QGroupBox):
    off_failed = pyqtSignal()

    def __init__(self):
        super().__init__("솔레노이드 밸브 2·3 (선택)")
        self.worker = None
        self._ready = False
        grid = QGridLayout(self)
        self.ports = QComboBox()
        self.ports.setPlaceholderText("COM / USB")
        self.scan = QPushButton("포트 검색")
        self.connect_btn = QPushButton("밸브 연결")
        grid.addWidget(self.ports, 0, 0)
        grid.addWidget(self.scan, 0, 1)
        grid.addWidget(self.connect_btn, 0, 2)
        self.status = QLabel("미사용 · 자동 연결 안 함")
        self.status.setTextFormat(Qt.PlainText)
        self.status.setWordWrap(True)
        grid.addWidget(self.status, 1, 0, 1, 3)
        self.arm = QCheckBox("배선·정격 확인 후 펄스 허용")
        self.duration = QSpinBox()
        self.duration.setRange(20, 5000)
        self.duration.setValue(LEGACY_MS)
        self.duration.setSuffix(" ms")
        self.duration.setSingleStep(20)
        grid.addWidget(self.arm, 2, 0, 1, 2)
        grid.addWidget(self.duration, 2, 2)
        self.buttons = {}
        for col, (valve, channel) in enumerate(CHANNELS.items()):
            button = QPushButton(f"VALVE{valve} · CH{channel}")
            button.setToolTip(f"CH{channel} / D{channel + 7}")
            button.clicked.connect(lambda _, v=valve: self._pulse(v))
            self.buttons[valve] = button
            grid.addWidget(button, 3, col)
        self.off_btn = QPushButton("2·3 OFF")
        self.off_btn.setStyleSheet("font-weight:bold; color:#b13b25;")
        grid.addWidget(self.off_btn, 3, 2)
        self.scan.clicked.connect(self._scan)
        self.ports.currentIndexChanged.connect(self._update_controls)
        self.connect_btn.clicked.connect(self._toggle)
        self.arm.toggled.connect(self._update_controls)
        self.off_btn.clicked.connect(self._off)
        QApplication.instance().aboutToQuit.connect(self.shutdown)
        self._update_controls()

    def _update_controls(self):
        busy = self.worker is not None
        self.scan.setEnabled(not busy)
        self.ports.setEnabled(not busy)
        self.connect_btn.setText("연결 해제" if busy else "밸브 연결")
        self.connect_btn.setEnabled(busy or self.ports.currentIndex() >= 0)
        self.arm.setEnabled(self._ready)
        self.duration.setEnabled(self._ready and self.worker.firmware == TIMED)
        for button in self.buttons.values():
            button.setEnabled(self._ready and self.arm.isChecked())
        self.off_btn.setEnabled(busy and self.worker.firmware is not None)

    def _scan(self):
        self.ports.clear()
        try:
            names = available_ports()
        except Exception as exc:
            self.status.setText(f"USB 포트 검색 실패 · {exc}")
            return
        self.ports.addItems(names)
        self.ports.setCurrentIndex(-1)
        self.status.setText("포트 선택 · 연결 시 Arduino가 재시작될 수 있습니다."
                            if names else "사용 가능한 포트 없음")

    def _toggle(self):
        if self.worker:
            self.disconnect_board()
            return
        if self.ports.currentIndex() < 0:
            return
        self.duration.setValue(LEGACY_MS)
        self.worker = ValveWorker(self.ports.currentText(), self)
        self.worker.ready.connect(self._on_ready)
        self.worker.finished.connect(self._finished)
        self.status.setText("보드 확인 중 · 115200 baud")
        self._update_controls()
        self.worker.start()

    def _on_ready(self):
        if self.sender() is not self.worker or self.worker.isInterruptionRequested():
            return
        self._ready = True
        if self.worker.firmware == LEGACY:
            self.status.setText("flow_firm · OFF 응답 · PC가 200 ms 후 정지합니다. USB 단절 시 통전이 지속될 수 있습니다.")
        else:
            self.status.setText("ValveOnly · OFF 응답 · 보드 자동 정지")
        self._update_controls()

    def _pulse(self, valve):
        if not self._ready or not self.arm.isChecked():
            return
        if self.worker.pulse(valve, self.duration.value()):
            self._ready = False
            self.status.setText(f"VALVE{valve} · {self.duration.value()} ms · OFF 응답 대기")
            self._update_controls()

    def _off(self):
        if self.worker:
            self.worker.off()
            self._ready = False
            self.arm.setChecked(False)
            self.status.setText("2·3 OFF 응답 대기")
            self._update_controls()

    def disconnect_board(self):
        if self.worker and not self.worker.isInterruptionRequested():
            self.worker.disconnect_board()
            self._ready = False
            self.arm.setChecked(False)
            self.status.setText("밸브 연결 해제 중…")
            self._update_controls()

    def _finished(self):
        worker = self.worker
        self.worker = None
        self._ready = False
        self.arm.setChecked(False)
        if worker.error and worker.firmware:
            self.status.setText(f"OFF 미확인 · 외부 전원을 차단하고 확인하세요. {worker.error}")
            self.off_failed.emit()
        elif worker.error:
            self.status.setText(f"밸브 연결 실패 · {worker.error}")
        else:
            self.status.setText("밸브 연결 해제됨")
        self._update_controls()
        worker.deleteLater()

    def shutdown(self):
        """Do not let Qt destroy an active thread or hide an OFF failure on exit."""
        if not self.worker:
            return True
        self.disconnect_board()
        if not self.worker.wait(1800):
            return False
        return not (self.worker.firmware and self.worker.error)
