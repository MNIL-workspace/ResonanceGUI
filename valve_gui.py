"""Opt-in valve panel shared by both main instrument windows.

Nothing touches a serial port until the user presses 포트 검색 / 밸브 연결,
so the main GUI runs without errors when the valve board is not used.
"""
from PyQt5.QtCore import Qt, QTimer, pyqtSignal
from PyQt5.QtWidgets import (QApplication, QCheckBox, QComboBox, QGridLayout, QGroupBox,
                             QLabel, QPushButton)

from valve_control import (BAUD, CHANNELS, IDENTIFY_SECONDS, ValveWorker,
                           available_ports, port_descriptions)

LABEL = "·".join(str(v) for v in CHANNELS)   # e.g. "1·3"
AUTO_OFF_SECONDS = 5.0   # delay before valves close after Ping-Pong stops or the regulator goes to 0 V


def _diagnostic_text(worker):
    header = f"{worker.name} · {BAUD} baud · DTR {'ON' if worker.dtr or worker.dtr_retried else 'default'}"
    result = worker.error or f"{worker.firmware} · 수신 확인 · 명령 전송 없음"
    if not worker.rx_bytes:
        return f"{header}\n{result}"
    counts = f"RX {worker.rx_bytes} B · V {worker.report_frames}/2 · Ready {'O' if worker.ready_seen else 'X'}"
    sample = repr(worker.sample)[2:-1]
    return f"{header}\n{result}\n{counts}\nRX > {sample}"


class ValvePanel(QGroupBox):
    off_failed = pyqtSignal()

    def __init__(self):
        super().__init__(f"솔레노이드 밸브 {LABEL} (선택)")
        self.worker = None
        self._ready = False
        self._auto_off_reason = self._auto_off_done = ""
        self._auto_off_timer = QTimer(self)
        self._auto_off_timer.setSingleShot(True)
        self._auto_off_timer.timeout.connect(self._auto_off_now)
        grid = QGridLayout(self)
        self.ports = QComboBox()
        self.ports.setPlaceholderText("COM / USB")
        self.scan = QPushButton("포트 검색")
        self.connect_btn = QPushButton("밸브 연결")
        grid.addWidget(self.ports, 0, 0)
        grid.addWidget(self.scan, 0, 1)
        grid.addWidget(self.connect_btn, 0, 2)
        self.dtr = QCheckBox("DTR 사용 (보드 재시작)")
        self.dtr.setToolTip("응답이 없으면 연결 중 자동으로 한 번 시도합니다.")
        self.diagnose = QPushButton("수신 진단")
        self.diagnose.setToolTip("밸브 명령을 보내지 않고 USB 응답만 확인합니다.")
        grid.addWidget(self.dtr, 1, 0, 1, 2)
        grid.addWidget(self.diagnose, 1, 2)
        self.status = QLabel("미사용 · 자동 연결 안 함")
        self.status.setTextFormat(Qt.PlainText)
        self.status.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.status.setWordWrap(True)
        grid.addWidget(self.status, 2, 0, 1, 3)
        self.arm = QCheckBox("배선·정격 확인 후 밸브 조작 허용")
        grid.addWidget(self.arm, 3, 0, 1, 3)
        self.buttons = {}
        for col, (valve, channel) in enumerate(CHANNELS.items()):
            button = QPushButton()
            button.setCheckable(True)
            button.setToolTip(f"보드 CH{channel} / D{channel + 7} · 누르면 ON 유지, 다시 누르면 OFF")
            button.clicked.connect(lambda checked, v=valve: self._set(v, checked))
            self.buttons[valve] = button
            grid.addWidget(button, 4, col)
        self.off_btn = QPushButton(f"{LABEL} OFF")
        self.off_btn.setStyleSheet("font-weight:bold; color:#b13b25;")
        grid.addWidget(self.off_btn, 4, 2)
        self.scan.clicked.connect(self._scan)
        self.ports.currentIndexChanged.connect(lambda: self.dtr.setChecked(False))
        self.ports.currentIndexChanged.connect(self._update_controls)
        self.connect_btn.clicked.connect(lambda: self._toggle())
        self.diagnose.clicked.connect(lambda: self._toggle(listen_only=True))
        self.arm.toggled.connect(self._update_controls)
        self.off_btn.clicked.connect(self._off)
        QApplication.instance().aboutToQuit.connect(self.shutdown)
        self._show_states({v: False for v in CHANNELS})
        self._update_controls()

    # ---------- UI state ----------
    def _show_states(self, states):
        for valve, button in self.buttons.items():
            on = bool(states.get(valve))
            button.blockSignals(True)
            button.setChecked(on)
            button.blockSignals(False)
            button.setText(f"VALVE{valve} · CH{CHANNELS[valve]} {'ON' if on else 'OFF'}")
            button.setStyleSheet("background:#2e8b57; color:white; font-weight:bold;" if on else "")

    def _update_controls(self):
        busy = self.worker is not None
        listening = busy and self.worker.listen_only
        selected = self.ports.currentIndex() >= 0
        self.scan.setEnabled(not busy)
        self.ports.setEnabled(not busy)
        self.dtr.setEnabled(not busy)
        self.diagnose.setText("진단 취소" if listening else "수신 진단")
        self.diagnose.setEnabled(listening or (not busy and selected))
        self.connect_btn.setText("연결 해제" if busy and not listening else "밸브 연결")
        self.connect_btn.setEnabled(not listening and (busy or selected))
        self.arm.setEnabled(self._ready)
        for button in self.buttons.values():
            button.setEnabled(self._ready and self.arm.isChecked())
        self.off_btn.setEnabled(self._ready)

    def _scan(self):
        self.ports.clear()
        try:
            names = available_ports()
        except Exception as exc:
            self.status.setText(f"USB 포트 검색 실패 · {exc}")
            return
        try:
            info = port_descriptions()
        except Exception:
            info = {}
        for name in names:
            self.ports.addItem(name)
            if info.get(name):
                self.ports.setItemData(self.ports.count() - 1, info[name], Qt.ToolTipRole)
        self.ports.setCurrentIndex(-1)
        if names:
            listing = " / ".join(f"{n}: {info[n]}" if info.get(n) else n for n in names)
            self.status.setText(f"포트 선택 (Arduino/CH340/USB-SERIAL 항목) · {listing}")
        else:
            self.status.setText("사용 가능한 포트 없음")

    # ---------- actions ----------
    def _toggle(self, *, listen_only=False):
        if self.worker:
            self.disconnect_board()
            return
        if self.ports.currentIndex() < 0:
            return
        self.worker = ValveWorker(self.ports.currentText(), self, listen_only=listen_only,
                                  dtr=self.dtr.isChecked())
        self.worker.ready.connect(self._on_ready)
        self.worker.state_changed.connect(self._on_state)
        self.worker.notice.connect(self._on_notice)
        self.worker.finished.connect(self._finished)
        self.status.setText(f"보드 확인 중 · {BAUD} baud · 최대 {IDENTIFY_SECONDS * 2} s")
        self._update_controls()
        self.worker.start()

    def _on_ready(self):
        if self.sender() is not self.worker or self.worker.isInterruptionRequested():
            return
        self._ready = True
        self.status.setText(f"ValveOnly 연결됨 ({self.worker.name}) · 모든 밸브 OFF 확인. "
                            "PC 통신이 3초 끊기면 보드가 자동으로 밸브를 끕니다.")
        self._update_controls()

    def _on_state(self, states):
        if self.sender() is not self.worker:
            return
        self._show_states(states)
        if self._ready:
            on = [f"VALVE{v}" for v, s in states.items() if s]
            if on:
                self.status.setText("ON: " + ", ".join(on))
            elif self._auto_off_done:
                self.status.setText(f"{self._auto_off_done} · VALVE{LABEL} 자동 OFF 완료")
            else:
                self.status.setText(f"VALVE{LABEL} OFF")
            self._auto_off_done = ""

    def _on_notice(self, text):
        if self.sender() is self.worker:
            self.status.setText(text)

    def _set(self, valve, on):
        if not (self._ready and self.arm.isChecked() and self.worker.set_valve(valve, on)):
            self._show_states(self.worker.valve_states() if self.worker else {})
            return
        # Button reflects the board echo, not the click.
        self._show_states(self.worker.valve_states())
        self.status.setText(f"VALVE{valve} {'ON' if on else 'OFF'} 응답 대기")

    def _off(self):
        if self.worker and self.worker.off():
            self.arm.setChecked(False)
            self.status.setText(f"VALVE{LABEL} OFF 응답 대기")

    # ---------- automatic close requested by the main window ----------
    def schedule_off(self, reason, delay_s=None):
        """Close every valve after ``delay_s`` (default AUTO_OFF_SECONDS).

        Does nothing when no board is connected, so callers never need to care
        whether the optional valve panel is in use. A new request restarts the delay.
        """
        if not (self._ready and self.worker):
            return False
        delay_s = AUTO_OFF_SECONDS if delay_s is None else float(delay_s)
        self._auto_off_reason = reason
        self._auto_off_timer.start(max(0, round(delay_s * 1000)))
        self.status.setText(f"{reason} → {delay_s:g}초 후 밸브 자동 OFF 예정")
        return True

    def cancel_scheduled_off(self, reason=""):
        if not self._auto_off_timer.isActive():
            return False
        self._auto_off_timer.stop()
        self.status.setText("밸브 자동 OFF 취소" + (f" · {reason}" if reason else ""))
        return True

    def auto_off_pending(self):
        return self._auto_off_timer.isActive()

    def _auto_off_now(self):
        if not (self.worker and self._ready):
            return
        was_on = any(self.worker.valve_states().values())
        if self.worker.off():   # A0 is sent even if nothing looks ON
            self.arm.setChecked(False)
            if was_on:
                self._auto_off_done = self._auto_off_reason
                self.status.setText(f"{self._auto_off_reason} · 밸브 자동 OFF 요청")
            else:
                self.status.setText(f"{self._auto_off_reason} · 밸브 이미 OFF")

    def disconnect_board(self):
        if self.worker and not self.worker.isInterruptionRequested():
            self.worker.disconnect_board()
            self._auto_off_timer.stop()
            self._ready = False
            self.arm.setChecked(False)
            self.status.setText("밸브 OFF 후 연결 해제 중…")
            self._update_controls()

    def _finished(self):
        self._auto_off_timer.stop()
        worker = self.worker
        self.worker = None
        self._ready = False
        self.arm.setChecked(False)
        self._show_states({})
        if worker.error and worker.firmware and not worker.listen_only:
            self.status.setText(f"OFF 미확인 · 보드는 3초 후 자동 OFF합니다. 확인하세요. {worker.error}")
            self.off_failed.emit()
        elif worker.error or worker.listen_only:
            self.status.setText(_diagnostic_text(worker))
        else:
            self.status.setText(f"VALVE{LABEL} OFF · 연결 해제됨")
        self._update_controls()
        worker.deleteLater()

    def shutdown(self):
        """Do not let Qt destroy an active thread or hide an OFF failure on exit."""
        if not self.worker:
            return True
        self.disconnect_board()
        if not self.worker.wait(4000):
            return False
        return not (self.worker and self.worker.firmware and self.worker.error)


class ValveUSBCheck(ValvePanel):
    """Standalone receiver. No FPGA, DAQ or valve output controls."""
    def __init__(self):
        super().__init__()
        self.setWindowTitle("ResonanceGUI · Valve USB")
        self.setTitle("Arduino USB 수신 진단 · 명령 전송 없음")
        self.resize(560, 220)
        for widget in (self.connect_btn, self.arm, self.off_btn, *self.buttons.values()):
            widget.hide()
        self.layout().addWidget(QLabel("밸브 전원과 공압을 차단하고 보드 USB만 연결하세요."), 3, 0, 1, 3)
        self.status.setText("포트 검색 → 밸브 보드 포트 선택 → 수신 진단")

    def _toggle(self, *, listen_only=True):
        super()._toggle(listen_only=True)

    def closeEvent(self, event):
        if not self.shutdown():
            event.ignore()
            return
        super().closeEvent(event)


if __name__ == "__main__":
    import sys
    app = QApplication(sys.argv)
    window = ValveUSBCheck()
    window.show()
    sys.exit(app.exec_())
