"""Continuous channel-A fixed-NCO readout via the existing signed mixdown preset."""
from __future__ import annotations

import csv
from datetime import datetime, timezone
import math
import time

import numpy as np


def record_fixed_drive(controller, path, frequency, drive, *, stopped, preview, drive_output="DAC_A",
                       settle_s=.6, timeout_s=3., now=time.monotonic, pause=time.sleep):
    """Write uncalibrated I/Q to a new file and release the FPGA on every exit.

    Host receive time is shared by all pairs in a UDP packet. It is not a
    sample clock. Retain packet and pair indices rather than guessing that rate.
    """
    if not math.isfinite(frequency) or not 0 < frequency < 6_250_000:
        raise ValueError("구동 주파수는 0–6.25 MHz 범위 안이어야 합니다.")
    if not math.isfinite(drive) or not 0 < drive <= 1:
        raise ValueError("Drive는 0 초과 1 이하의 FS 비율이어야 합니다.")
    if not controller.connected or controller.channel != 0 or controller.receiver is not None:
        raise RuntimeError("사용 중이 아닌 채널 A FPGA 연결이 필요합니다.")
    if controller.last_parameters and controller.last_parameters.mode.run:
        raise RuntimeError("기존 FPGA 구동을 먼저 정지하세요.")
    if stopped():
        return 0

    count = 0
    # Open before any hardware operation and never overwrite an existing run.
    with open(path, "x", newline="", encoding="utf-8-sig") as handle:
        writer = csv.writer(handle)
        try:
            controller.stop_output()
            if stopped():
                return 0
            controller.start_stream(signal="signed")
            controller.apply_verified_sweep_preset(frequency, frequency, drive,
                                                   drive_output=drive_output)
            if stopped():
                return 0
            actual = controller.set_fixed_frequency(frequency)
            for key, value in (
                ("Acquisition_mode", "FPGA fixed NCO, signed mixdown I/Q"),
                ("FPGA_drive_output", controller.last_parameters.mode.drive_output),
                ("Start_UTC", datetime.now(timezone.utc).isoformat()),
                ("Requested_drive_Hz", frequency), ("Programmed_drive_Hz", actual),
                ("Drive_fraction_full_scale", drive), ("PLL_tracking", False),
                ("Sweep_preset_AGC_bit", controller.last_parameters.mode.enable_agc),
                ("Time_source", "host UDP arrival, equal within each packet; no FPGA sample timestamps"),
                ("Settling_s", settle_s),
            ):
                writer.writerow(["# Metadata", key, value])
            writer.writerow(["HostPacketTime_s", "ReceivedPairIndex", "Drive_Hz",
                             "I_counts", "Q_counts", "Magnitude_counts", "Phase_deg",
                             "PacketIndex", "PairInPacket", "SequenceClass",
                             "MissingPacketsBefore"])
            handle.flush()
            if stopped():
                return 0
            controller.start_fixed(stream=True)
            zero = now()
            last_good = last_ui = zero
            while not stopped():
                if controller.receiver is None or controller.receiver.error is not None:
                    raise RuntimeError(f"FPGA UDP 수신 실패: {getattr(controller.receiver, 'error', None)}")
                if controller.dropped_local_batches:
                    raise RuntimeError("FPGA 로컬 수신 큐 손실: 기록을 중단했습니다.")
                batches = controller.drain_stream(64)
                for batch in batches:
                    if stopped():
                        break
                    t = batch.host_monotonic_s - zero
                    if (batch.channel != controller.channel or t < settle_s or
                            batch.sequence_classification in ("duplicate", "reordered")):
                        continue
                    words = np.asarray(batch.values)
                    if not len(words) or len(words) % 2 or not np.all(np.isfinite(words)):
                        raise RuntimeError("유효한 I/Q 쌍이 아닌 UDP payload를 받았습니다.")
                    i, q = words[::2], words[1::2]
                    magnitude = np.hypot(i, q)
                    phase = np.degrees(np.arctan2(q, i))
                    phase[magnitude == 0] = np.nan
                    writer.writerows(
                        (f"{t:.9f}", count + k, actual, int(x), int(y), r, phi,
                         batch.packet_index, k, batch.sequence_classification,
                         batch.missing_packets if k == 0 else 0)
                        for k, (x, y, r, phi) in enumerate(zip(i, q, magnitude, phase)))
                    count += len(i)
                    last_good = now()
                    if last_good - last_ui >= .15:
                        handle.flush()
                        # Circular phase: report phase of the complex packet mean.
                        mx, my = i.mean(), q.mean()
                        preview(t, float(magnitude.mean()),
                                math.degrees(math.atan2(my, mx)) if mx or my else math.nan,
                                count, actual)
                        last_ui = last_good
                if now() - last_good > settle_s + timeout_s:
                    raise TimeoutError("유효한 FPGA I/Q 입력이 수신되지 않습니다.")
                if not batches:
                    pause(.01)
        finally:
            # Try both even if the initial configuration only partly succeeded.
            try:
                controller.stop_output()
            except Exception as exc:
                raise RuntimeError(f"FPGA 출력 정지 미확인: 장비에서 출력 OFF를 확인하세요. ({exc})") from exc
            finally:
                controller.stop_stream()
    return count
