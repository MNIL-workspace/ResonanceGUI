/*
  valve_only.ino  -  solenoid-valve-only firmware for the flow_module Arduino Uno
  (replaces flow_firm; original flash backup: firmware_tools/firmware_check/uno_flash_backup.hex)

  Hardware (same as flow_firm): valve CH1..CH4 -> D8..D11 (HIGH = energised)
  The pressure-regulator DACs (MCP4725 @0x60..0x63) are only zeroed at boot and never used.

  Serial 115200 baud, LF-terminated (CR ignored):
    S<ch><0|1>   set CH<ch> (1..4) explicitly OFF/ON      -> "S<ch><state>"
    A0           all channels OFF                          -> "S10".."S40"
    Q            query                                      -> "V abcd"
    H            heartbeat (keeps valves ON, see watchdog)  -> (nothing)
    anything else                                           -> "ERR <line>"
  Unsolicited:
    "Ready ValveOnly 1"   after reset (all outputs LOW)
    "V abcd"              every 200 ms, a..d = CH1..CH4 state (0/1)
    "TIMEOUT"             PC silent > 3 s while a valve was ON -> all OFF

  Safety:
    - all outputs LOW at power-up / reset
    - PC watchdog: if no valid line is received for 3 s, every valve turns OFF
    - AVR hardware watchdog (1 s) resets the MCU if the loop ever hangs
*/
#include <Wire.h>
#include <avr/wdt.h>

const uint8_t PINS[4] = {8, 9, 10, 11};
const unsigned long PC_TIMEOUT_MS = 3000;
const unsigned long REPORT_MS = 200;

bool state[4] = {false, false, false, false};
char line[24];
uint8_t len = 0;
bool overflow = false;
unsigned long lastRx = 0, lastReport = 0;

void setValve(uint8_t i, bool on) {
  state[i] = on;
  digitalWrite(PINS[i], on ? HIGH : LOW);
}

void allOff() {
  for (uint8_t i = 0; i < 4; i++) setValve(i, false);
}

void report() {
  Serial.print(F("V "));
  for (uint8_t i = 0; i < 4; i++) Serial.print(state[i] ? '1' : '0');
  Serial.println();
}

void zeroRegulatorDacs() {
  // Keep the unused pressure regulators at 0 V. Never block if the bus is dead.
  Wire.begin();
  Wire.setWireTimeout(3000, true);
  for (uint8_t a = 0x60; a <= 0x63; a++) {
    wdt_reset();
    Wire.beginTransmission(a);
    Wire.write(0x00);  // fast-write mode, DAC = 0
    Wire.write(0x00);
    Wire.endTransmission();
  }
}

void handle(const char *s) {
  if (s[0] == 'S' && s[1] >= '1' && s[1] <= '4' && (s[2] == '0' || s[2] == '1') && s[3] == 0) {
    uint8_t i = s[1] - '1';
    setValve(i, s[2] == '1');
    Serial.print('S'); Serial.print(i + 1); Serial.println(state[i] ? '1' : '0');
  } else if (s[0] == 'A' && s[1] == '0' && s[2] == 0) {
    allOff();
    for (uint8_t i = 0; i < 4; i++) { Serial.print('S'); Serial.print(i + 1); Serial.println('0'); }
  } else if (s[0] == 'Q' && s[1] == 0) {
    report();
  } else if (s[0] == 'H' && s[1] == 0) {
    // heartbeat only
  } else if (s[0] == 'C' && s[1] != 0 && s[2] == 0) {
    // flow_firm "C1"/"C0" accepted for compatibility (reporting is always on)
  } else {
    Serial.print(F("ERR ")); Serial.println(s);
    return;  // invalid lines do not feed the PC watchdog
  }
  lastRx = millis();
}

void setup() {
  wdt_disable();
  for (uint8_t i = 0; i < 4; i++) {
    digitalWrite(PINS[i], LOW);
    pinMode(PINS[i], OUTPUT);
  }
  Serial.begin(115200);
  wdt_enable(WDTO_1S);
  zeroRegulatorDacs();
  lastRx = lastReport = millis();
  Serial.println(F("Ready ValveOnly 1"));
  report();
}

void loop() {
  wdt_reset();
  while (Serial.available() > 0) {
    char c = Serial.read();
    if (c == '\r') continue;
    if (c == '\n') {
      line[len] = 0;
      if (overflow) { Serial.println(F("ERR long")); }
      else if (len) handle(line);
      len = 0; overflow = false;
    } else if (len < sizeof(line) - 1) {
      line[len++] = c;
    } else {
      overflow = true;
    }
  }
  unsigned long now = millis();
  if (now - lastRx > PC_TIMEOUT_MS) {
    bool any = state[0] || state[1] || state[2] || state[3];
    if (any) { allOff(); Serial.println(F("TIMEOUT")); }
    lastRx = now;  // re-arm; valves stay OFF until a new S command
  }
  if (now - lastReport >= REPORT_MS) {
    lastReport = now;
    report();
  }
}
