# ResonanceGUI

공진기 주파수 스윕, 공진 피팅, PLL 추적 및 입자 신호 분석을 위한 Python 데스크톱 애플리케이션입니다. Zurich Instruments HF2LI와 SMR FPGA 기반 측정 환경을 지원합니다.

A Python desktop application for resonator frequency sweeps, resonance fitting, PLL tracking, and particle signal analysis. It supports measurement setups based on the Zurich Instruments HF2LI and an SMR FPGA controller.

[한국어](#한국어) · [English](#english)

## 한국어

### 주요 기능

- **공진 측정:** 주파수 스윕, 진폭·위상 표시, 공진 피크 검출, 공진 주파수 및 Q 추정.
- **PLL 및 실시간 기록:** PLL 파라미터 설정, 주파수 추적, 실시간 Plotter 및 CSV 내보내기.
- **HF2LI 측정:** LabOne C API를 통한 HF2LI 제어, NI-DAQ를 이용한 공압 제어 및 압력 모니터링.
- **FPGA 측정:** TCP 레지스터 제어, UDP 스트림 수신, 자동 모드 스윕, 초기 공진 탐색 및 PLL 보정 도구.
- **오프라인 분석:** 기준 잡음·드리프트·Allan 편차 분석, 입자 이벤트 검출·검토, 스윕 결과 비교 및 그래프 내보내기.
- **언어 선택:** FPGA 메인 GUI에서 한국어·영어 전환 지원.

### 설치

Python 3.10 이상을 사용하세요. HF2LI로 측정하려면 64비트 Windows와 LabOne이 필요합니다.

프로젝트 폴더에서 PowerShell을 열고 실행합니다.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

NI-DAQ 기능을 사용할 경우 Python 패키지와 별도로 NI-DAQmx 드라이버도 설치해야 합니다.

```powershell
.\.venv\Scripts\python.exe -m pip install nidaqmx
```

HF2LI에는 LabOne 설치와 실행 중인 HF2 Data Server가 필요합니다. 기본 서버 주소는 `localhost:8005`입니다. `zi_hf2_api.py`는 `ctypes`로 네이티브 C API를 호출하며, 기본 DLL 경로는 다음과 같습니다.

```text
C:\Program Files\Zurich Instruments\LabOne\API\C\lib\ziAPI-win64.dll
```

설치 위치가 다르면 `zi_hf2_api.py`의 `DLL_PATH`를 확인하세요. 이 프로젝트의 HF2LI 연결은 `zhinst` Python 패키지를 사용하지 않습니다.

### 실행

파일 탐색기에서 아래 `.bat` 파일을 더블클릭하거나 프로젝트 폴더의 PowerShell에서 실행하세요.

| 용도 | Windows 실행 파일 |
| --- | --- |
| HF2LI 메인 GUI | `Run_HF2LI_ResonanceGUI.bat` |
| FPGA 메인 GUI | `Run_FPGA_ResonanceGUI.bat` |
| FPGA 전용 GUI 및 시뮬레이터 | `Run_FPGA_Simulator.bat` |
| 기준 잡음 오프라인 분석 | `Run_Baseline_Offline.bat` |
| 입자 신호 검토 | `Run_Particle_Review.bat` |
| 핑퐁 논문용 분석 | `Run_PingPong_Review.bat` |
| 스윕 비교 | `Run_Sweep_Comparison.bat` |

실행 파일은 프로젝트의 `.venv\Scripts\python.exe`를 우선 사용하고, 해당 파일이 없으면 PATH의 `python`을 사용합니다. 장비 없이 FPGA 동작을 살펴보려면 `Run_FPGA_Simulator.bat`를 실행한 뒤 `Simulator` 모드를 선택하세요.

PowerShell에서 저장된 CSV를 바로 열 수 있습니다.

```powershell
.\Run_Baseline_Offline.bat "path\to\recording.csv"
.\Run_Particle_Review.bat "path\to\recording.csv"
```

### 장비 연결 및 측정 순서

1. 사용할 장비의 드라이버·서버 또는 네트워크 연결을 준비합니다.
2. 해당 메인 GUI를 실행하고 장비, 채널 및 출력 설정을 확인합니다.
3. 스윕으로 공진 피크를 찾고 피팅 결과의 공진 주파수와 Q를 확인합니다.
4. PLL 파라미터를 설정한 후 추적 상태를 확인하고 Plotter에서 데이터를 기록합니다.
5. 데이터를 저장한 뒤 오프라인 도구에서 잡음·입자 이벤트·스윕 결과를 분석합니다.

HF2LI 장치 검색과 별개로 NI-DAQ의 기본 별칭은 `Dev1`이며, `resonance_gui.py`의 `AUTO_DETECT_DAQ`는 기본적으로 `False`입니다. 다른 PC에서는 NI-MAX의 별칭과 채널 배선을 확인하세요. HF2LI 구동 출력 상한은 코드에서 10 Vpk, 공압 제어 출력은 0–10 V로 제한되며, 실제 사용값은 연결된 장비의 허용 범위에 맞춰 설정해야 합니다.

FPGA 메인 GUI에서 **1. 구동 피에조 → Drive Output**으로 NCO 출력 채널을 선택합니다. 기본값은 `DAC_A`이며 마지막 선택을 저장합니다. `DAC_B`로 변경하면 다음 스윕, 보정 또는 PLL 시작부터 적용됩니다. 실행 중인 PLL은 재시작하세요. ADC 입력과 SMR 채널은 그대로 유지됩니다.

FPGA 기본 네트워크 설정은 `fpga_transport.py`의 `NetworkProfile`에 정의되어 있습니다.

| 항목 | 기본값 |
| --- | --- |
| FPGA 주소 | `192.168.100.2` |
| PC 인터페이스 주소 | `192.168.100.1` |
| TCP 포트 | `30` |
| UDP 멀티캐스트 그룹 | `224.1.1.1` |
| UDP 포트 | `5007` |

PC 네트워크 인터페이스 및 방화벽 설정을 측정 환경과 맞추세요. FPGA TCP 서버는 단일 클라이언트를 사용하므로 다른 제어 프로그램의 연결을 종료한 뒤 접속합니다.

### 솔레노이드 밸브 2·3 (선택)

FPGA 및 HF2LI 메인 창 왼쪽의 **솔레노이드 밸브 2·3 (선택)**에서 수동 펄스를 보낼 수 있습니다. 밸브를 쓰지 않을 때는 설정할 필요가 없습니다. 시작할 때 포트를 검색하거나 열지 않으며, 마지막 연결과 펄스 허용 상태를 복원하지 않습니다. 이 패널은 PyQt5의 QtSerialPort를 사용하고 NI-DAQ이나 압력 조절기에 명령을 보내지 않습니다. 스윕이나 Ping-Pong이 밸브를 자동 구동하지 않습니다.

1. 첫 확인은 **부하 전원과 공압을 차단하고 잔압을 제거한 뒤 코일을 분리**한 상태에서 합니다. 포트를 열면 Arduino가 재시작될 수 있습니다. 코일과 드라이버 정격은 확인되지 않았으므로 24 V로 가정하지 마세요.
2. 시리얼 모니터와 Valve.html 등 같은 포트를 사용하는 프로그램을 닫습니다. **포트 검색 → 해당 COM 포트 선택 → 밸브 연결**을 누릅니다. 프로그램은 115200 baud, 8N1, LF로 통신합니다. `flow_firm`의 주기적 P 데이터 또는 `ValveOnly`의 VLV1을 식별한 뒤 두 출력에 OFF를 보내고 응답을 기다립니다.
3. 보드 표기 **VALVE2 → CH3 / D10**, **VALVE3 → CH4 / D11**을 가정합니다. 실제 커넥터 순서와 구동 극성을 확인하세요. OFF 응답은 펌웨어 상태이며 실제 코일 전류와 밸브의 개폐 상태는 확인할 수 없습니다.
4. **배선·정격 확인 후 펄스 허용**을 체크하고 원하는 밸브 버튼을 한 번 누릅니다. 한 번에 하나만 동작합니다. **2·3 OFF**는 두 채널에 OFF를 요청하고 펄스 허용을 해제합니다. 연결 해제, 긴급 정지 및 종료 시에도 두 채널의 OFF를 시도합니다.

| 펌웨어 | 펄스 명령 | 정지 방식 |
|---|---|---|
| 기존 `flow_firm` | `S31` / `S41` | PC가 약 200 ms 후 `S30`과 `S40`을 보냅니다. 실제 통전 시간은 통신·보드 갱신 주기에 따라 달라집니다. |
| `ValveOnly` | `P3 200` / `P4 200` 등 | 20~5000 ms 범위에서 보드가 자동 정지합니다. |

**기존 펌웨어는 USB 단절이나 PC 중단 시 계속 통전될 수 있습니다.** 별도 전원 차단 수단을 준비하고, OFF 미확인 시 외부 전원을 차단하여 확인하세요. 재연결은 수동입니다.

### 데이터와 저장 위치

- Plotter CSV에는 `Time_s`, `Frequency_Hz`와 진폭·위상·PLL·압력 등의 열이 포함됩니다. 일부 열은 측정 장치에 따라 값이 없을 수 있습니다. 파일 앞부분에는 메타데이터 행이 들어갈 수 있습니다.
- **원본 기록 형식 (`.rgraw`):** Plotter 원본은 기록 중 바이너리로 쌓이고, "전체 세션 저장"의 기본 형식도 `.rgraw`입니다. 시간·주파수는 float64 그대로, 나머지 측정 열은 float32(유효숫자 약 7자리), 반복되는 문자열은 코드로 저장해 한 행이 124 B입니다 (CSV는 약 450 B). 1800 Sa/s 기준 시간당 약 0.8 GB (CSV 약 2.9 GB)입니다. 저장 대화상자에서 CSV를 고르면 예전과 같은 CSV로 저장됩니다.
- **임시 기록 폴더:** "전체 원본을 임시 파일에 기록" 옆에서 고릅니다. 비워 두면 시스템 임시 폴더를 쓰고, 첫 `.rgraw` 저장 후 그 저장 폴더로 자동 지정됩니다. 기록을 멈춘 뒤 같은 드라이브에 `.rgraw`로 저장하면 복사 없이 이름만 바뀌므로 디스크를 두 배로 쓰지 않습니다. 기록 중에 저장하면 그 시점까지의 사본이 만들어지고 기록은 계속됩니다. 저장하지 않은 기록은 다음 시작이나 종료 때 삭제됩니다. 프로그램이 비정상 종료되면 `resonance_plotter_unsaved_*.rgraw`가 남고, 완전히 기록된 행은 모두 읽을 수 있습니다.
- **분석 도구 호환:** Baseline 분석, 오프라인 노이즈 분석, Offline Particle Review, Ping-Pong 리뷰, Baseline 비교는 `.rgraw`와 CSV를 모두 엽니다. 분석 결과 파일은 계속 CSV/JSON입니다.
- **변환기:** `.\.venv\Scripts\python.exe raw_convert.py 파일또는폴더`는 `.rgraw`를 같은 이름의 CSV로 바꿉니다. `--to-binary`를 붙이면 기존 CSV를 `.rgraw`로 줄입니다 (원본 CSV는 지우지 않습니다). 숫자 열에 숫자가 아닌 값이 있으면 변환하지 않고 알려 줍니다 (`--lossy`를 붙이면 그 값을 NaN으로 저장). 기존 출력 파일은 `--overwrite` 없이는 덮어쓰지 않습니다.
- 기준 잡음 및 입자 분석의 핵심 입력 열은 `Time_s`와 `Frequency_Hz`입니다. 기준 잡음 분석에는 중복 없이 증가하는 시간값과 유한한 수치가 필요합니다.
- 스윕 및 분석 도구는 기능에 따라 CSV, NPZ, JSON과 그래프 파일을 저장합니다. 저장 위치는 각 도구의 내보내기 기능에서 선택합니다.
- 소스 실행 시 GUI 상태는 `.resonance_state/`에 보관됩니다.
- 원시 측정 CSV와 `outputs/`, `diagnostics/` 등의 생성 산출물은 `.gitignore`로 제외됩니다. 실험 데이터는 별도로 백업하세요.

### 코드 구성 및 검증

| 파일 또는 그룹 | 역할 |
| --- | --- |
| `resonance_gui.py`, `zi_hf2_api.py`, `hf2_features.py` | HF2LI GUI 및 장비 연동 |
| `resonance_fpga_gui.py`, `fpga_*` | FPGA GUI, 제어, 스트리밍, 자동 스윕 및 보정 |
| `resonance_fit.py`, `sweep_math.py`, `pll_design.py`, `beam_modes.py` | 공진 피팅, 스윕 계산, PLL 설계 및 빔 모드 계산 |
| `baseline_analysis.py`, `baseline_offline*`, `experiment_analysis.py` | 잡음 및 실험 분석 |
| `particle_review*` | 입자 이벤트 검출, 검토 및 내보내기 |
| `sweep_comparison*` | 저장된 스윕 비교 및 그래프 생성 |
| `session_storage.py`, `allan_export.py` | 세션 저장 및 Allan 결과 내보내기 |
| `test_*.py` | 자동화 테스트 |

장비 연결 없이 실행하는 단위 테스트 예시:

```powershell
.\.venv\Scripts\python.exe -m unittest test_resonance_models test_baseline_analysis test_fpga_stream test_fpga_transport
```

`fpga_live_*.py`와 장비 진단 스크립트는 실제 장비를 대상으로 할 수 있습니다. 실행 전 해당 스크립트의 연결·출력 동작을 확인하세요.

## English

### Features

- **Resonance measurements:** frequency sweeps, amplitude and phase plots, peak detection, resonance frequency and Q estimation.
- **PLL and live recording:** PLL parameter control, frequency tracking, live plotting, and CSV export.
- **HF2LI integration:** control through the LabOne C API, with NI-DAQ pneumatic control and pressure monitoring.
- **FPGA integration:** TCP register control, UDP streaming, automatic mode sweeps, initial resonance search, and PLL refinement tools.
- **Offline analysis:** baseline noise, drift and Allan deviation analysis, particle event detection and review, sweep comparison, and graph export.
- **Language selection:** Korean and English in the FPGA main GUI.

### Installation

Use Python 3.10 or later. HF2LI measurements require 64-bit Windows and LabOne.

Open PowerShell in the project directory:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

For NI-DAQ features, install the NI-DAQmx driver as well as its Python package:

```powershell
.\.venv\Scripts\python.exe -m pip install nidaqmx
```

HF2LI measurements require LabOne and a running HF2 Data Server, using `localhost:8005` by default. The `ctypes` wrapper in `zi_hf2_api.py` loads the native C API from:

```text
C:\Program Files\Zurich Instruments\LabOne\API\C\lib\ziAPI-win64.dll
```

Check `DLL_PATH` in that module if LabOne is installed elsewhere. This project's HF2LI connection does not use the `zhinst` Python package.

### Running the tools

Double-click a launcher in File Explorer or run it from PowerShell in the project directory.

| Tool | Windows launcher |
| --- | --- |
| HF2LI main GUI | `Run_HF2LI_ResonanceGUI.bat` |
| FPGA main GUI | `Run_FPGA_ResonanceGUI.bat` |
| Dedicated FPGA GUI and simulator | `Run_FPGA_Simulator.bat` |
| Offline baseline analysis | `Run_Baseline_Offline.bat` |
| Particle signal review | `Run_Particle_Review.bat` |
| Ping-pong figure review | `Run_PingPong_Review.bat` |
| Sweep comparison | `Run_Sweep_Comparison.bat` |

Launchers use the project's `.venv\Scripts\python.exe` when available and fall back to `python` on PATH. To explore the FPGA workflow without hardware, run `Run_FPGA_Simulator.bat` and select `Simulator` mode.

To open a saved CSV directly from PowerShell, pass its path to the launcher.

```powershell
.\Run_Baseline_Offline.bat "path\to\recording.csv"
.\Run_Particle_Review.bat "path\to\recording.csv"
```

### Hardware setup and workflow

1. Prepare the required drivers, server, or network connection.
2. Open the appropriate main GUI and verify the device, channels, and output settings.
3. Run a sweep, select a resonance peak, and check the fitted resonance frequency and Q.
4. Configure the PLL, check tracking behavior, and record data with the Plotter.
5. Export the recording and use the offline tools to analyze noise, particle events, or sweep results.

The NI-DAQ alias defaults to `Dev1`, with `AUTO_DETECT_DAQ = False` in `resonance_gui.py`, independently of HF2LI discovery. Check NI-MAX aliases and wiring when moving to another PC. The code limits HF2LI drive output to 10 Vpk and pneumatic control output to 0–10 V; choose operating values appropriate for the connected equipment.

Default FPGA networking is defined by `NetworkProfile` in `fpga_transport.py`:

| Setting | Default |
| --- | --- |
| FPGA address | `192.168.100.2` |
| PC interface address | `192.168.100.1` |
| TCP port | `30` |
| UDP multicast group | `224.1.1.1` |
| UDP port | `5007` |

Match the PC network interface and firewall settings to the measurement setup. The FPGA TCP server accepts one client, so disconnect other control software before connecting.

### Optional solenoid valves 2 and 3

In either main GUI, open **Solenoid valves 2 & 3 (optional)**. No port is scanned or opened at startup. Neither connection nor arming is restored. This manual panel uses PyQt5 QtSerialPort, independently of NI-DAQ, pressure control and Ping-Pong.

- First disconnect load power and air, vent residual pressure and disconnect the coils. Opening USB may reset the Arduino. Verify wiring, polarity and supply ratings before energizing. Do not assume 24 V.
- Close other serial clients. Select **Scan ports → board port → Connect valves**. The worker listens at 115200 baud, 8N1, LF for periodic `flow_firm` P frames or `ValveOnly` VLV1 frames. Both OFF replies are required before arming.
- Verify the assumed connector mapping **VALVE2 → CH3 / D10**, **VALVE3 → CH4 / D11**. Replies indicate firmware state only. Arm, then press one valve button for a pulse. **2·3 OFF** stops and disarms both outputs. Disconnect, emergency stop and exit also request OFF.
- With `ValveOnly`, the board times 20–5000 ms pulses. With `flow_firm`, the PC sends OFF after approximately 200 ms. **USB or PC failure can leave the legacy coil energized.** Keep an independent power cutoff available and disconnect external power if OFF is unconfirmed.

### Data and storage

- Plotter CSV exports contain `Time_s`, `Frequency_Hz`, and amplitude, phase, PLL, and pressure fields. Some fields may be unavailable for a given device. Metadata rows may precede the column header.
- **Raw recording format (`.rgraw`):** Plotter raw rows are spooled in binary and "전체 세션 저장" saves `.rgraw` by default. Time and frequency stay float64, other measured columns are float32 (about 7 significant digits) and repeated strings are stored as codes: 124 B per row instead of about 450 B in CSV, about 0.8 GB/h at 1800 Sa/s instead of 2.9 GB/h. Choose CSV in the save dialog for the previous CSV layout.
- **Spool folder:** set next to "전체 원본을 임시 파일에 기록". Empty uses the system temp folder and is set to the first `.rgraw` save folder. Saving `.rgraw` after the Plotter stops, on the same drive, renames the spool instead of copying it, so a save does not need twice the space. Saving while recording writes a snapshot and recording continues. Unsaved spools are deleted at the next start or on exit. After a crash `resonance_plotter_unsaved_*.rgraw` remains and every complete row is readable.
- **Analysis compatibility:** Baseline analysis, offline noise analysis, Offline Particle Review, Ping-Pong review and baseline comparison open both `.rgraw` and CSV. Analysis outputs remain CSV/JSON.
- **Converter:** `.\.venv\Scripts\python.exe raw_convert.py FILE_OR_FOLDER` writes a CSV beside each `.rgraw`. `--to-binary` shrinks existing CSV recordings to `.rgraw` (the CSV is kept). Non-numeric cells in numeric columns stop the conversion unless `--lossy` stores them as NaN. Existing outputs are not overwritten without `--overwrite`.
- The core input columns for baseline and particle analysis are `Time_s` and `Frequency_Hz`. Baseline analysis requires strictly increasing timestamps and finite numeric values.
- Sweep and analysis tools export CSV, NPZ, JSON, and graph files depending on the feature. Choose the destination through each tool's export controls.
- GUI state is stored in `.resonance_state/` when running from source.
- `.gitignore` excludes raw measurement CSV files and generated artifacts in directories such as `outputs/` and `diagnostics/`. Back up experimental data separately.

### Offline particle review

Offline Particle Review now shares its detector with the live GUI. Open
`Run_Particle_Review.bat`, select a 4–10 peak mode or the legacy single-dip mode,
check the particle-free initial blank, and run **빠른 블록 분석**. Detection SG
settings are separate from the SG comparison tab. **실시간 방식 재생** runs
the same snapshots at 0.25 s intervals without waiting in wall-clock time;
it is intended for comparisons. Matching the live sample interval reproduces
the live detector's maximum 4 kSa/s analysis stream. Unchecking that option
uses every raw sample. Display downsampling never changes detection input.

Files above 32 MB are imported in chunks into `.particle_review_cache/`
beside the source CSV. Subsequent opens reuse memory-mapped float64 columns
and dictionary-encoded text. The original CSV is never modified. A change
to its path, size, modification time or header fingerprint invalidates reuse.
The first import still parses the full CSV and requires additional disk space.
Loading and analysis support cancellation between chunks/blocks. Close the
review tool before manually removing its cache directory on Windows.

Review CSV/JSON exports retain detector settings, frozen thresholds, metric
type, confirmation times and processing information. Peak prominence is
distinct from local baseline depth; existing depth-based mass sensitivity
is not automatically applied to prominence. Live raw exports now record
detector settings, calibration history and analysis endpoints. Old recordings
without those settings cannot guarantee exact reconstruction of historical
live decisions. Exact plateaus and missing samples are reported as quality
information, without silently removing data or changing thresholds.

Multi-peak integration intervals include the outside flanks of the first and
last dip. Their extent is estimated from the measured outer half-prominence
widths (approximately three Gaussian sigma), bounded by the peak spacing.
`first_peak_time_s` / `last_peak_time_s` retain the dip minima for duplicate
and live acceptance checks; `event_start_s` / `event_end_s` describe the full
integration interval. This change updates duration without moving the
representative peak or detection confirmation time. Reanalyze older automatic
results to obtain the new bounds; saved manual selections remain unchanged.

To benchmark full files and compare their first 120 seconds against replay:

```powershell
.\.venv\Scripts\python.exe benchmark_particle_review.py PS400um_pingpong --last 5
.\.venv\Scripts\python.exe -m unittest test_particle_detection_shared test_live_particle_mode7 test_live_performance
```

### Source layout and validation

| Files | Purpose |
| --- | --- |
| `resonance_gui.py`, `zi_hf2_api.py`, `hf2_features.py` | HF2LI GUI and device integration |
| `resonance_fpga_gui.py`, `fpga_*` | FPGA GUI, control, streaming, automatic sweeps, and refinement |
| `resonance_fit.py`, `sweep_math.py`, `pll_design.py`, `beam_modes.py` | Resonance fitting, sweep calculations, PLL design, and beam modes |
| `baseline_analysis.py`, `baseline_offline*`, `experiment_analysis.py` | Noise and experiment analysis |
| `particle_review*` | Particle event detection, review, and export |
| `sweep_comparison*` | Saved sweep comparison and graph generation |
| `session_storage.py`, `allan_export.py` | Session storage and Allan result export |
| `test_*.py` | Automated tests |

Example unit tests that do not require connected hardware:

```powershell
.\.venv\Scripts\python.exe -m unittest test_resonance_models test_baseline_analysis test_fpga_stream test_fpga_transport
```

The `fpga_live_*.py` scripts and device diagnostics may interact with real hardware. Check their connection and output behavior before running them.

### FPGA fixed-frequency drive and continuous input

On the FPGA app, stop PLL, sweeps, the Plotter, and automatic pressure
control. Connect to the channel-A board and open **고정 주파수 구동 · I/Q** beside
the reconnect control. Confirm the DAC selected in **Drive Output** before starting.
The CSV records this channel as `FPGA_drive_output`. The PLL center and current drive are initial suggestions,
not automatically applied. Choose a frequency and a bench-verified drive
fraction, select a new output file (`.rgraw` by default, 32 B per I/Q pair
instead of about 100 B in CSV; choose CSV in the dialog for the old layout,
or convert later with `raw_convert.py`), then click **정지** when finished. Nothing is driven
just by opening the dialog. No pressure outputs are changed by this mode.

This uses the existing sweep preset's signed mixdown stream (including its AGC
flag), but leaves the NCO at one frequency and does not run PLL tracking. Live
curves show packet-level magnitude and phase summaries. The CSV retains each
received I/Q pair, magnitude, phase and packet provenance after a short
settling period. Counts are not calibrated volts; the I/Q stream is not raw ADC
waveform. CSV time is host packet arrival, not device sample time (all pairs
in one packet share it). Do not use this file as a PLL-frequency trace in
Offline Particle Review. The new continuous acquisition path requires a bench
check with the installed firmware. If the TCP connection is lost or a stop
write fails, verify the output is off at the instrument.
