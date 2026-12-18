# 솔레노이드 밸브(VALVE2·3) 변경 기록

이 파일에는 밸브 관련 변경을 할 때마다 **의도 → 시도 → 변경**을 기록합니다. 최신 항목이 위에 옵니다.

---

## 2026-12-18 · #7 분석 스크립트 폴더를 GitHub에서 제외 (Claude)

### 의도
- 사용자 요청: `analysis/`, `analysis_outputs/`, `diagnostics/`를 GitHub에 올리지 않습니다.
- 확인해 보니 이 세 폴더의 스크립트는 최상위 GUI 코드나 테스트 어디에서도 import하지 않았습니다. `analysis_outputs`, `diagnostics`라는 이름은 코드에서 결과를 저장할 위치로만 쓰입니다. 들어 있는 것은 특정 실험용 일회성 스크립트 54개(`.py`)이고, PC에만 있는 실험 데이터를 읽어야 실행됩니다.

### 바꾼 것
- `.gitignore`: 세 폴더의 `.py`를 허용하던 9줄을 지우고, 로컬에만 둔다는 주석으로 바꿨습니다.
- `README.md`: 한국어와 영어 저장소 범위 설명에 세 폴더가 제외된다는 내용을 추가했습니다.
- PC의 파일은 지우거나 옮기지 않았습니다.

### git 반영 순서 (사용자, #5의 순서를 이것으로 대체)
`.gitignore`만으로는 **이미 올라가 있는 파일**이 빠지지 않습니다. 그래서 `git rm --cached`로 git의 추적 목록에서만 뺍니다. PC의 파일은 지워지지 않습니다.
```
git add -A
git rm -r --cached analysis analysis_outputs diagnostics
git commit -m "ValveOnly valves 1/3, 5 s auto-close, ΔP reverse button, firmware tools; stop tracking analysis scripts"
git pull
git push
```
- 이 순서를 그대로 시뮬레이션했습니다(`3599b3b` 위에 PC 트리를 커밋 → `origin/main` 병합). 결과는 다음과 같았습니다.
  - 충돌 없이 자동 병합되었습니다.
  - 병합 후 세 폴더의 추적 파일은 0개였습니다.
  - 로컬 파일(예: `diagnostics/` 22개)은 그대로 남았습니다.
  - `git status`가 깨끗했습니다.
- GitHub 최신 버전에서는 사라지지만, 예전 커밋 기록에는 남아 있습니다.

---

## 2026-12-18 · #6 에어레귤레이터 "차압 반전 ⇄" 버튼 (Claude)

### 의도
- 사용자 요청: 압력조절기로 차압을 걸어 유체를 흘리는 중에, **버튼 하나로 차압 방향을 반대로** 바꿀 수 있게 합니다.

### 동작 설계
- 버튼은 **지금 출력 중인** AO0/AO1 전압을 그대로 맞바꿉니다(`pressure_commands` 기준).
  - 차압 크기를 그대로 유지하기 위해서입니다. Ping-Pong 균형 보정처럼 Base ± ΔV/2와 다른 값이 적용되어 있어도 마찬가지입니다.
  - 아직 적용하지 않은 스핀박스 값은 쓰지 않습니다.
- 반전한 뒤에는 방향 선택(콤보)을 새 출력 방향에 맞춥니다. 그래서 다음에 "양쪽 적용"을 눌러도 같은 방향이 유지됩니다.
- 적용 중인 차압이 없으면(AO0 = AO1) 출력은 바꾸지 않고 방향 선택만 바꾸며, 그 사실을 표시합니다.
- 기존 `_write_pressure_pair()`로 출력합니다. 그래서 차압 자동 유지 중 차단, 0~10 V 검사, DAQ 오류 처리, 이벤트 기록, 밸브 자동 닫힘 취소가 모두 기존 "양쪽 적용"과 똑같이 적용됩니다. 쓰기에 실패하면 방향 선택도 바꾸지 않습니다.
- 차압 자동 유지가 실행 중일 때는 다른 수동 압력 버튼과 함께 비활성화됩니다.
- Ping-Pong 중에 누르면 수동 압력 변경으로 처리됩니다. 대기 중인 자동 반전은 취소되고, Ping-Pong은 계속 실행됩니다.

### 바꾼 것
- `resonance_gui.py`
  - "양쪽 적용" 옆에 `차압 반전 ⇄` 버튼(`pressure_reverse_btn`)과 툴팁을 추가했습니다.
  - `reverse_pressure_direction()`을 추가했습니다.
  - 긴급 정지 후 다시 활성화할 버튼 목록에 이 버튼을 넣었습니다.
- `pressure_feedback_gui.py`: 차압 자동 유지 중 잠금 목록에 이 버튼을 추가했습니다.
- `fpga_i18n_catalog.py`: 버튼, 툴팁, 상태 문구의 영어 번역을 추가했습니다(영어 모드 테스트 대응).
- `test_pressure_reverse.py`(새 파일): 테스트 6개를 작성했습니다.
  - 두 창(HF2LI·FPGA)에서 반전과 재반전
  - 적용하지 않은 설정값은 무시
  - 차압이 없을 때 방향 선택만 변경
  - 쓰기 실패 시 변경 없음
  - 자동 유지 중 잠금
  - Ping-Pong 중 동작
- `README.md`: 한국어와 영어 설명에 버튼 안내를 추가했습니다.

---

## 2026-12-18 · #5 GitHub main과 병합 검토 + 5초 자동 닫힘 (Claude)

### 의도
- GitHub `shrimpking6034/ResonanceGUI`의 main(`edde15c`, PR #2 `.rgraw` 저장 포함)과 지금까지의 밸브 변경점이 충돌하지 않는지 확인하고, 문제가 있으면 고칩니다.
- 사용자 요청: **오토 Ping-Pong이 멈추거나 에어레귤레이터를 0 V로 설정하면, 5초 뒤 솔레노이드 밸브도 닫히게** 합니다.

### 검토 결과 (수정 전)
- PC 폴더는 git 클론이고, HEAD는 12/16 13:56에 fast-forward한 `3599b3b`(Codex 밸브 1차 버전)였습니다. 이후의 밸브 작업은 커밋되지 않은 상태였습니다.
- main은 `3599b3b` 이후 19개 파일을 바꿨습니다. PC에서 커밋되지 않은 수정과 겹치는 파일은 `README.md`와 `fpga_i18n_catalog.py` 두 개뿐이었고, 3-way 병합을 시뮬레이션하니 **텍스트 충돌은 없었습니다**. 나머지 17개 파일은 PC에서 수정된 적이 없었습니다.
- 다음과 같은 **실제 문제**를 발견했습니다.
  1. main의 `test_fpga_i18n.py`는 영어 모드에서 모든 버튼·라벨·그룹 제목에 한글이 남아 있으면 실패합니다. 그런데 밸브 패널의 새 문구가 번역 목록에 없어서 이 테스트가 실패할 상황이었습니다.
  2. `.gitignore`가 지정한 파일만 올리는 방식이라 `firmware_tools/`와 `VALVE_CHANGES.md`가 GitHub에 올라가지 않았습니다. 이 상태로는 GUI가 필요로 하는 ValveOnly 펌웨어 소스가 저장소에 없게 됩니다.
  3. README의 밸브 절이 옛 방식(펄스, `VLV1`, VALVE2 = CH3)을 설명하고 있었습니다.

### 바꾼 것
**5초 자동 닫힘 (새 기능)**
- `valve_gui.py`
  - `AUTO_OFF_SECONDS = 5.0`을 추가했습니다.
  - `schedule_off(reason)`, `cancel_scheduled_off()`, `auto_off_pending()`을 추가했습니다.
  - 보드가 연결되어 있을 때만 동작합니다. 연결되어 있지 않으면 아무 일도 하지 않으므로 에러가 나지 않습니다.
  - 요청이 다시 들어오면 5초를 처음부터 다시 셉니다.
  - 시간이 되면 `A0`으로 모든 밸브를 끄고 조작 허용 체크를 해제합니다. 연결은 유지합니다.
  - 상태 표시줄에 "Ping-Pong 정지됨 → 5초 후 밸브 자동 OFF 예정" → "Ping-Pong 정지됨 · VALVE1·3 자동 OFF 완료"처럼 진행 상황과 이유를 보여 줍니다.
- `resonance_gui.py` (FPGA와 HF2LI 창이 함께 사용)
  - `_disarm_pingpong()`: Ping-Pong이 멈추는 모든 경로가 이 함수를 거칩니다. 정지 버튼, 무검출 자동 정지, Plotter·PLL 정지, Baseline 시작, 긴급 정지가 모두 해당합니다. 여기서 자동 닫힘을 예약합니다.
  - `_write_pressure_pair()`: AO0과 AO1이 모두 0 V가 되면 예약하고, 0이 아닌 압력을 쓰면 예약을 취소합니다.
  - `start_pingpong()`: 대기 중인 자동 닫힘을 취소합니다.
  - `_schedule_valve_auto_off()`와 `_cancel_valve_auto_off()` 보조 함수를 추가했습니다.
- `pressure_feedback_gui.py`: 차압 자동 유지가 0 V로 끝날 때도 예약합니다.
- 긴급 정지와 연결 해제는 지금처럼 **즉시** 밸브를 끕니다. 5초 예약보다 먼저 실행됩니다.

**충돌과 문제 수정**
- `fpga_i18n_catalog.py`
  - 쓰지 않게 된 Codex 시절 밸브 문구 13개를 지웠습니다.
  - ValveOnly 패널과 자동 닫힘 문구의 영어 번역 약 50개를 추가했습니다.
  - 자동 닫힘의 이유 문구는 `Ping-Pong 정지됨`으로 정했습니다. 기존 버튼 문구 `Ping-Pong 정지`("Stop Ping-Pong")와 겹치지 않게 하기 위해서입니다.
- `.gitignore`
  - `VALVE_CHANGES.md`, `firmware_tools/valve_only/*.ino`, 현재 펌웨어에 쓰는 스크립트 9개를 허용했습니다.
  - `firmware_tools/firmware_check/`(로그, 원래 펌웨어 백업 hex)와 옛 펌웨어 진단용 일회성 스크립트(serial_probe, semantics_test, reset_off, force_off)는 계속 로컬에만 둡니다. 특히 semantics_test는 밸브를 켜는 명령을 보냅니다.
- `README.md`: 한국어와 영어 밸브 절을 ValveOnly, VALVE1·3(CH2·CH4), 3초 워치독, 5초 자동 닫힘 기준으로 다시 썼습니다.
- `test_valve_control.py`: 테스트 6개를 추가했습니다.
  - 0 V 설정 후 5초 뒤 닫힘
  - 0V 버튼 경로
  - 5초 안에 압력을 다시 설정하면 취소
  - Ping-Pong 정지 시 닫힘
  - Ping-Pong 시작 시 취소
  - 보드가 없을 때 아무 일도 하지 않음

**PC 동기화**
- PC 작업 폴더를 **main(`edde15c`) + 밸브 작업** 상태로 맞췄습니다. main이 바꾼 19개 파일은 main 버전에 밸브 수정을 더한 내용으로 썼고, 새 파일 `raw_binary.py`, `raw_convert.py`도 넣었습니다. 줄 끝은 기존 체크아웃과 같은 CRLF입니다.
- git 기록(커밋, pull, push)은 건드리지 않았습니다. 아래 "git 반영 순서"를 따라 진행하세요.

### git 반영 순서 (사용자)
```
git add -A
git commit -m "ValveOnly solenoid valves 1/3, 5 s auto-close, firmware tools"
git pull            # main과 같은 내용이라 자동 병합됨
git push
```

### 테스트
- 전체 단위 테스트: `firmware_tools/firmware_check/run_all_tests.bat`, 결과는 `all_tests_log.txt`. 2026-12-18 11:12에 #5와 #6을 포함해 실행했습니다.
  - 447개 중 445개 통과, 실패 1개, 건너뜀 1개. 건너뛴 것은 `test_particle_review`의 실험 CSV 미배포 항목입니다.
  - 밸브·자동 닫힘(`test_valve_control`), 차압 반전(`test_pressure_reverse`), 영어 모드(`test_fpga_i18n`) 36개는 **모두 통과**했습니다.
  - 실패한 `test_sweep_comparison.GuiTests.test_edit_export_and_reopen_without_hardware`는 이번 변경과 관계가 없습니다.
    - 이 테스트는 "Sweep 비교 도구가 `fpga_backend`를 import하지 않는다"는 것을 `sys.modules`로 확인합니다.
    - 그런데 전체 테스트를 한 프로세스에서 실행하면, 알파벳 순으로 먼저 도는 main의 `test_fpga_backend.py` 등이 이미 `fpga_backend`를 불러온 상태입니다.
    - 따라서 main만으로 전체 테스트를 돌려도 같은 이유로 실패하는 **기존 테스트 격리 문제**입니다. 밸브 코드(`valve_control.py`, `valve_gui.py`)는 `fpga_backend`를 import하지 않습니다.
  - session_storage 테스트에 찍힌 `FAILED ...` 줄들은 변환기가 의도적으로 거부할 때 내는 출력이고, 해당 테스트는 모두 `ok`였습니다.

---

## 2026-12-17 · #4 GUI 밸브를 VALVE1·3(CH2·CH4)으로 변경 (Claude)

### 의도
- 현장에서 확인해 보니 VALVE3(CH4)은 동작했지만 CH3(D10)에 꽂은 밸브는 동작하지 않았습니다.
- 사용자가 밸브를 CH2에 바꿔 꽂으니 동작했습니다. 그래서 GUI에서 쓰는 밸브를 **VALVE1 = CH2(D9), VALVE3 = CH4(D11)**로 바꿉니다.

### 시도한 것과 결과
- 백업해 둔 원래 펌웨어를 분석했습니다. `pinMode`와 `digitalWrite` 호출을 찾아보니 원래 펌웨어도 D8~D11을 밸브 출력으로 썼습니다. 즉 ValveOnly 펌웨어와 핀 배치가 같고, 펌웨어 문제는 아닙니다.
- 채널 스캔(`firmware_tools/Channel_Scan.bat`, `channel_scan.py`)을 실행했습니다. 18:10에 CH1~CH4를 하나씩 3초간 켜고 껐고, 보드 응답은 모두 정상(`V 1000`→`V 0100`→`V 0010`→`V 0001`)이었습니다. 끝난 뒤에는 모두 OFF였습니다.
  - 따라서 펌웨어는 CH3에도 출력을 내고 있습니다. CH3 쪽이 동작하지 않는 원인은 **보드의 CH3 출력 회로나 커넥터**(하드웨어)로 추정합니다. 아직 수리하지 않았습니다.
  - 시작할 때 나온 `ERR ...` 한 줄은 포트를 열 때 섞여 들어간 잡음 바이트입니다. 동작에는 영향이 없었습니다.

### 바꾼 것
- `valve_control.py`: `CHANNELS = {1: 2, 3: 4}`로 바꿨습니다(이전 `{2: 3, 3: 4}`). 설명 주석도 실제 배선에 맞게 고쳤습니다.
- `valve_gui.py`: 패널 제목, OFF 버튼, 상태 문구가 `CHANNELS`에서 자동으로 만들어지도록 바꿨습니다(`LABEL`). 이제 "솔레노이드 밸브 1·3", "VALVE1 · CH2", "1·3 OFF"로 표시됩니다.
- `test_valve_control.py`: 테스트도 VALVE1(CH2)과 VALVE3(CH4) 기준으로 바꿨습니다. 단위 테스트 13개가 모두 통과했습니다(`firmware_tools/Run_Unit_Tests.bat`, 실제 포트는 쓰지 않음).
- `firmware_tools/live_worker_check.py`: `CHANNELS`를 따라 밸브를 시험하도록 바꿨습니다.
- 펌웨어(ValveOnly 1)는 바꾸지 않았습니다.

### 적용 방법
- ResonanceGUI를 완전히 종료한 뒤 다시 실행하세요.
- 나중에 채널을 또 바꿔야 하면 `valve_control.py`의 `CHANNELS` 한 줄만 고치면 됩니다. GUI 표시는 자동으로 따라 바뀝니다.

---

## 2026-12-16 · #3 밸브 전용 펌웨어(ValveOnly)로 교체하고 GUI 맞춤 (Claude)

### 의도
- 이 Arduino는 솔레노이드 밸브 제어에만 쓰기로 했습니다.
- 기존 펌웨어는 명령을 받을 때마다 상태가 뒤집히는 토글 방식이고, PC 연결이 끊겨도 밸브가 켜진 채로 남습니다. 이를 **명확하고 안전한 전용 펌웨어**로 바꿉니다.
- 사용자가 공압을 분리하고 밸브 전원을 끈 상태에서 진행했습니다.

### 시도한 것과 결과
1. **기존 펌웨어의 명령 방식 확인** (`firmware_tools/semantics_test.py`, CH3만 사용)
   - CH3이 OFF인 상태에서 `S31`, `S31`, `S32`를 차례로 보냈더니 응답이 `S31`, `S30`, `S31`이었습니다.
   - 따라서 **토글 방식이 확정**되었습니다. 명령 뒤의 숫자는 무시되고, 응답의 숫자가 새 상태를 뜻합니다.
   - 시험 후 CH3은 다시 OFF로 돌려놓았습니다.
2. **ValveOnly 펌웨어 작성** (`firmware_tools/valve_only/valve_only.ino`)
   - 밸브 핀 배치는 기존과 같습니다: CH1~4 = D8~D11, HIGH = 통전.
   - 압력 레귤레이터 DAC(MCP4725 0x60~0x63)는 부팅할 때 0 V로 한 번만 설정하고 이후로는 쓰지 않습니다. I2C에 대기 제한(timeout)을 두어 DAC가 없어도 멈추지 않습니다.
   - 명령: `S<ch><0|1>`은 **명시적으로 ON/OFF**, `A0`은 전체 OFF, `Q`는 상태 조회, `H`는 하트비트입니다. 형식이 틀린 명령에는 `ERR`로 응답합니다.
   - 보고: 부팅 시 `Ready ValveOnly 1`, 이후 200 ms마다 `V abcd`(CH1~4 상태)를 보냅니다.
   - 안전 장치:
     - 전원을 켜거나 리셋하면 모든 출력이 LOW입니다.
     - **PC에서 3초 동안 아무 명령도 오지 않으면 모든 밸브를 끄고** `TIMEOUT`을 보냅니다.
     - AVR 하드웨어 워치독(1초)이 있어서 프로그램이 멈추면 보드가 자동으로 재시작합니다.
3. **업로드** (`firmware_tools/Upload_ValveOnly.bat`)
   - Arduino IDE에 포함된 arduino-cli(arduino:avr 1.8.8)로 컴파일하고 COM3에 업로드했습니다. 프로그램 크기는 4606 B(14%)입니다.
   - 실기 확인(`check_valve_only.py`):
     - `Ready ValveOnly 1` 수신 정상
     - `S31`을 두 번 보내도 두 번 모두 `S31`로 응답해 상태가 유지됨
     - `S30`은 OFF, `A0`은 전체 OFF, `S32`와 `X`는 `ERR`로 정상 응답
     - 밸브를 켠 채 PC가 4초 동안 아무것도 보내지 않자 `TIMEOUT`과 함께 `V 0000`이 됨 → **통과**
4. **GUI 실기 확인** (`firmware_tools/Run_Valve_Tests.bat`)
   - 단위 테스트 13개가 모두 통과했습니다.
   - 실제 보드에 연결해 VALVE2 ON/OFF, VALVE3 ON/OFF, 4초 대기, 연결 해제를 거치는 동안 오류가 없었습니다.
   - 처음 실행에서는 포트를 열 때 섞여 들어간 잡음 바이트 때문에 보드가 `ERR`로 응답했고, GUI가 이를 치명적 오류로 처리했습니다. 연결 직후 빈 줄을 보내 보드의 수신 버퍼를 비우고, `ERR`은 명령 응답을 기다리는 중에만 오류로 보도록 고쳤습니다.

### 바꾼 것
**보드 펌웨어**
- flow_firm 변형판을 ValveOnly 1로 교체했습니다. 원본은 `firmware_tools/firmware_check/uno_flash_backup.hex`에 있습니다.

**`valve_control.py`** (ValveOnly 프로토콜로 재작성)
- 연결 판정: `V abcd`를 2개 받으면 ValveOnly로 인정합니다. 2.5초 동안 아무 데이터가 없으면 DTR로 한 번 리셋합니다.
- 구 flow_firm(토글 방식)을 감지하면 **명령을 하나도 보내지 않고** 펌웨어 업로드가 필요하다고 안내합니다.
- 연결하면 빈 줄로 버퍼를 비우고, `A0`을 보낸 뒤 CH1~4가 모두 OFF로 응답하는지 확인합니다. 그다음에 버튼을 활성화합니다.
- ON/OFF는 `S3x`/`S4x`를 보내고 같은 값의 응답이 와야 확정합니다. 버튼 표시는 `V` 보고를 따릅니다.
- 연결 중에는 0.5초마다 `H`를 보냅니다. GUI가 강제 종료되거나 USB가 빠지면 보드가 3초 후 스스로 밸브를 끕니다.
- `V` 보고가 1.5초 넘게 없으면 연결이 끊긴 것으로 판단합니다. 연결 해제, 긴급 정지, 종료 때는 `A0`을 보내고 응답을 확인합니다.

**`valve_gui.py`**
- 상태 문구를 ValveOnly에 맞게 바꿨습니다.
- 보드 워치독이 작동하거나 보드가 재시작되면 그 사실을 상태 표시줄에 알립니다.

**`test_valve_control.py`**
- 테스트용 가짜 보드를 ValveOnly처럼 동작하도록 바꿨습니다.
- 테스트를 추가했습니다: 구 펌웨어에는 명령을 보내지 않는지, 하트비트를 보내는지, 포트를 열 때 잡음 바이트가 들어와도 문제없는지.

**`firmware_tools/`**
- `valve_only/`, `Upload_ValveOnly.bat`, `check_valve_only.py`, `Run_Valve_Tests.bat`, `live_worker_check.py`, `semantics_test.py`를 추가했습니다.

### 원래 펌웨어로 되돌리는 방법
- avrdude로 `uno_flash_backup.hex`를 다시 쓰면 됩니다. 예: `avrdude -p atmega328p -c arduino -P COM3 -b 115200 -U flash:w:uno_flash_backup.hex:i`
- 되돌린 뒤에는 이 GUI의 밸브 기능을 쓸 수 없습니다. 구 펌웨어로 판단해 명령을 보내지 않기 때문입니다.

### 남은 확인 사항 (현장)
- 밸브 전원을 켠 상태에서 VALVE2와 VALVE3이 실제로 의도한 밸브인지 확인하세요. 보드의 CH3/D10과 CH4/D11에 해당합니다.
- `V`의 1이 실제로 밸브가 통전된 상태인지도 확인하세요.
- 밸브는 GUI가 연결되어 있는 동안에만 ON을 유지합니다. 연결이 끊기면 3초 안에 꺼지도록 설계했습니다.

---

## 2026-12-16 · #2 보드 펌웨어 원격 확인 (Claude, 읽기 위주)

### 의도
- GUI 연결 시 "수신 0 B"가 나온 원인을 원격으로 찾습니다. 보드를 직접 만질 수 없는 상황입니다.

### 시도한 것과 결과
1. **펌웨어 읽기와 백업** (`firmware_tools/Read_Uno_Firmware.bat`, 읽기만 함)
   - Arduino IDE에 포함된 avrdude 8.0으로 COM3의 ATmega328P 플래시 32 KB를 읽었습니다.
   - 결과: `firmware_tools/firmware_check/uno_flash_backup.hex` (원래 펌웨어 복원용)
   - 부트로더 통신이 정상이었으므로 보드와 USB에는 이상이 없습니다.
   - 안에 든 문자열을 보니 flow_firm 계열이 맞지만 **zip에 있는 소스와는 다른 빌드**였습니다. `Ready`, `%d` 서식 문자열, `!` 디버그 출력이 없고, `S1`~`S4`, `P `, ` kPa` 문자열이 있습니다.
2. **시리얼 수신 확인** (`firmware_tools/serial_probe.py`)
   - 포트를 열어도, DTR을 켜도 **0 B**였습니다. 이 빌드는 `Ready`를 보내지 않고, PC 텔레메트리가 기본으로 꺼져 있습니다.
   - `C1`을 보내자 그 즉시 `P a, b, c, d, `가 100 ms마다 나오기 시작했습니다. **"수신 0 B"의 원인은 바로 이것입니다.**
   - `S30`을 보내자 응답이 **`S31`**, `S40`에는 **`S41`**이었습니다. 즉 이 빌드는 `S<ch><상태>` 형식으로 응답하고, `S30`이 OFF가 아니라 **ON이 되었습니다.** 토글 방식이거나 0/1이 반대일 가능성이 있습니다.
   - 따라서 #1에서 고친 GUI(`S30`=OFF로 가정)를 이 보드에 연결하면 밸브가 켜질 수 있었습니다. 이 문제는 #3에서 해결했습니다.
3. **안전 조치** (`firmware_tools/Force_Valves_OFF.bat`)
   - 보드가 보내는 응답을 확인하며 CH3과 CH4를 끄도록 명령을 보냈습니다. 최종 응답은 `S30`과 `S40`이었습니다.
   - 응답의 0이 실제로 무통전을 뜻하는지(배선이 active-low인지)는 현장에서 확인해야 합니다.
   - 참고: `Reset_Valves_OFF.bat`(DTR 리셋)를 실행했을 때 텔레메트리가 끊긴 것으로 보아 보드가 리셋된 것으로 추정되지만, 확정하지는 못했습니다.

### 바꾼 것
- 새 폴더 `firmware_tools/`를 만들었습니다. 진단 스크립트와 백업 hex가 들어 있습니다.
- GUI 코드는 이번 단계에서 바꾸지 않았습니다.

### 다음 단계(#3)
- 이 빌드의 S 명령이 토글인지, 0/1이 반대인지 한 번 확인해야 합니다. 이때 밸브가 0.1초 정도 켜질 수 있습니다.
- 확인한 결과에 맞춰 `valve_control.py`를 수정합니다. 연결할 때 `C1`을 먼저 보내고, `S<ch><상태>` 응답을 기준으로 동작하도록 바꿉니다.

---

## 2026-12-16 · #1 flow_firm 프로토콜 기준으로 밸브 제어 재작성 (Claude)

### 배경 / 의도
- 전임자 자료(`flow_module.zip`)를 확인한 결과, 밸브 보드는 Arduino + `flow_firm/flow_firm.ino` 펌웨어입니다.
  - 115200 baud, 줄 끝은 CRLF
  - `S<ch>1` / `S<ch>0`: CH 출력 **ON/OFF 유지(래칭)**, `S<ch>x`: 토글. CH1~4는 각각 D8~D11에 연결됩니다.
  - 응답(echo)은 `main2.ch3_sol.txt="ON"` 형식입니다.
  - `P a, b, c, d, `: 100 ms마다 압력 텔레메트리(heartbeat)를 보냅니다. `C1`이면 켜지고 `C0`이면 꺼집니다.
  - 부팅하면 약 1초간 HMI 로딩을 거친 뒤 `Ready`를 보냅니다.
  - `R<ch><kPa>`는 압력 레귤레이터 명령입니다. **사용하지 않기로 해서 GUI에서 전송하지 않습니다.**
- 사용자 요구사항
  1. VALVE2, VALVE3을 ResonanceGUI에서 사용할 수 있어야 합니다.
  2. 밸브를 쓰지 않을 때는 에러가 나지 않아야 합니다.
  3. 압력 레귤레이터 기능은 사용하지 않습니다.
- 기존(Codex) 코드의 문제점
  - 실제로는 존재하지 않는 `ValveOnly` 펌웨어(`P<ch> <ms>`, `VLV1 xxxx`)를 가정하고 있었습니다. zip 어디에도 이 펌웨어가 없습니다.
  - flow_firm으로는 **200 ms 펄스만** 보낼 수 있었습니다. 밸브를 열린 상태로 유지하는 기능이 없었습니다.
  - 연결로 인정하려면 `P` 프레임을 3개 받아야 했습니다. 응답이 없을 때 DTR 재시작이나 텔레메트리 요청(`C1`) 같은 재시도도 없었습니다.
  - 캡처 화면의 "No flow_firm / ValveOnly data"는 지금 소스에 없는 문구입니다. 13:57에 코드가 수정되기 **전에 실행한 프로그램**의 화면으로 보입니다.

### 시도한 것
- 펌웨어 소스를 기준으로 PC↔보드 명령과 응답을 정리했습니다. 위 '배경' 항목을 참고하세요.
- 이 작업 환경에는 PyQt5가 없고 실제 보드도 없어서 실행 테스트는 하지 못했습니다. 문법 검사(`py_compile`)만 통과했습니다.

### 변경한 것
**`valve_control.py`** (전면 재작성)
- `ValveOnly` 관련 코드를 제거하고 flow_firm 전용으로 바꿨습니다.
- 동작 방식을 펄스에서 **ON/OFF 유지**로 바꿨습니다.
  - `set_valve(2|3, on)`: `S31`/`S30`(VALVE2 = CH3 = D10), `S41`/`S40`(VALVE3 = CH4 = D11)을 보내고 echo로 확인합니다.
- 연결(식별) 과정을 보강했습니다.
  - `Ready`, `P` 프레임 2개, 또는 sol echo 중 하나만 받아도 flow_firm으로 인정합니다.
  - 3초 동안 아무 데이터도 없으면 DTR을 한 번 켭니다. 그러면 보드가 재시작하고 모든 출력이 LOW가 된 뒤 `Ready`를 보냅니다.
  - 데이터는 오는데 `P`가 없으면 `C1`을 보내 텔레메트리를 켭니다. 이 명령은 밸브를 움직이지 않습니다.
- 안전 관련 처리
  - 연결 직후 CH3과 CH4에 OFF를 보내고 확인합니다. 확인이 안 되면 조작 버튼을 활성화하지 않습니다.
  - 연결 해제, 긴급 정지, 프로그램 종료 때 CH3과 CH4에 OFF를 보내고 echo로 확인합니다.
  - `P` heartbeat가 3초 넘게 없거나 USB 오류가 나면 OFF를 시도한 뒤 "OFF 미확인"을 표시합니다.
  - 보드가 재시작(`Ready`)되면 표시 상태를 OFF로 맞춥니다.
- `port_descriptions()`를 추가했습니다. 포트 검색 때 CH340, Arduino 같은 장치 설명을 함께 보여 줍니다.

**`valve_gui.py`**
- 펄스 시간 입력칸을 없앴습니다. VALVE2와 VALVE3 버튼은 **토글 방식**이며 보드 echo를 받으면 ON(녹색) 또는 OFF로 표시됩니다.
- "2·3 OFF" 버튼은 두 밸브를 모두 끄고 조작 허용 체크를 해제합니다.
- 포트 목록에 장치 설명을 표시합니다.
- 포트 검색이나 연결 버튼을 누르기 전에는 시리얼 포트에 접근하지 않습니다. 그래서 밸브를 쓰지 않을 때는 에러가 나지 않습니다(기존 동작 유지).

**`test_valve_control.py`**
- 새 동작에 맞게 다시 작성했습니다.
  - 미사용 시 포트에 접근하지 않음
  - ON/OFF 유지
  - 연결 해제, 긴급 정지, 종료 시 OFF
  - 무응답 보드에 DTR 재시도
  - `C1` 요청
  - OFF echo가 없을 때
  - USB 단절
  - 수신 진단 중 명령을 보내지 않음

### 백업
- 변경 전 원본은 `backup_valve_20261216/` 폴더에 그대로 복사해 두었습니다. 되돌리려면 이 폴더의 파일을 원래 위치에 덮어쓰면 됩니다.

### 확인 방법 (사용자 PC)
1. 실행 중인 ResonanceGUI를 **완전히 종료한 뒤 다시 실행**합니다. 예전 프로세스로는 바뀐 코드가 적용되지 않습니다.
2. Arduino IDE의 시리얼 모니터 같은, 같은 COM 포트를 잡고 있는 프로그램을 닫습니다. LabVIEW `pressureController.exe`도 닫습니다.
3. 포트 검색에서 CH340, Arduino, USB-SERIAL이라고 표시된 포트를 고른 뒤 **수신 진단**을 누릅니다. `flow_firm · 수신 확인`이 나오면 정상입니다.
4. **밸브 연결**을 누르고 조작 허용을 체크한 뒤 VALVE2·VALVE3을 ON/OFF합니다.
5. 단위 테스트는 `python -m unittest test_valve_control -v`로 실행합니다.

### 남은 주의점
- flow_firm은 출력을 **유지**하는 펌웨어입니다. PC가 강제 종료되거나 USB가 뽑히면 밸브가 ON 상태로 남을 수 있습니다. 이때는 보드 리셋이나 전원 차단으로 OFF해야 합니다.
- 보드 라벨과 CH 번호의 대응(VALVE2 = CH3 = D10, VALVE3 = CH4 = D11)은 기존 코드의 가정을 그대로 따랐습니다. 처음 사용할 때 실제로 어느 밸브가 동작하는지 꼭 확인하세요. 다르다면 `valve_control.py`의 `CHANNELS`만 바꾸면 됩니다.
