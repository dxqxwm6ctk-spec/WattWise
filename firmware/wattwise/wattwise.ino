// WattWise final firmware for the lab room. Tiny and "dumb" on purpose:
//   1. read the sensors and the PZEM meter,
//   2. POST them to the backend every second   (POST /api/readings, site "lab"),
//   3. ask the backend what the relays should be (GET /api/sites/lab/commands) and obey,
//   4. show the status on the LEDs, the buzzer and the LCD.
// All the intelligence (AI, Policy Guard, approvals) lives in the backend.
//
// Safety in the firmware itself:
//   - Emergency stop button: relays go back to NORMAL at once, even without Wi-Fi.
//   - No answer from the backend for FAILSAFE_MS: relays go back to NORMAL.
//   - "NORMAL" = both loads ON (that is how the room works without the agent).
//
// Libraries: ArduinoJson (v7), DHT sensor library, LiquidCrystal I2C.
// Before uploading: copy config.example.h to config.h and fill it in.

#include <WiFi.h>
#include <HTTPClient.h>
#include <WiFiClientSecure.h>
#include <ArduinoJson.h>
#include <DHT.h>
#include <Wire.h>
#include <LiquidCrystal_I2C.h>
#include "config.h"

// Older config.h files do not have these two lines yet.
#ifndef DEVICE_KEY
#define DEVICE_KEY ""
#endif
#ifndef POWER_BEEP_W
#define POWER_BEEP_W 0   // 0 = off
#endif
#ifndef LOADS_ON_NC
#define LOADS_ON_NC false
#endif
// Only needed when the lamp and the fan are wired differently: put these two lines in config.h.
#ifndef LAMP_ON_NC
#define LAMP_ON_NC LOADS_ON_NC
#endif
#ifndef FAN_ON_NC
#define FAN_ON_NC LOADS_ON_NC
#endif

// ---- pins (see firmware/pins.md) ----
#define PZEM_RX_PIN 16
#define PZEM_TX_PIN 17
#define RELAY_LAMP_PIN 26
#define RELAY_FAN_PIN 25
#define PIR_PIN 27
#define DHT_PIN 4
#define LDR_PIN 34
// On our LDR module the raw number goes UP when it gets darker (tested on the real kit).
// The backend expects "bigger = brighter", so we flip it. Set to false if your module is the other way.
#define LDR_DARK_IS_HIGH true
#define DOOR_PIN 32   // SIMULATED door contact (push button)
#define ESTOP_PIN 33
#define BUZZER_PIN 23
#define LED_GREEN 18
#define LED_YELLOW 19
#define LED_RED 5

const char* SITE = "lab";
const char* ROOM = "lab";
const unsigned long SEND_EVERY_MS = 1000;
const unsigned long FAILSAFE_MS = 15000;      // same idea as STALE_READING_S in the backend
const unsigned long PIR_HOLD_MS = 60000;      // "occupied" stays true for 1 min after the last motion


// ---------- PZEM meter ----------
// We ask the PZEM directly (Modbus), the same way as firmware test 14. The PZEM004Tv30 library
// waits only 100 ms for the answer; here we wait up to PZEM_WAIT_MS.
const unsigned long PZEM_WAIT_MS = 500;
struct PzemReading {
  float volts, amps, watts, kwh, hertz, pf;
};
int pzemBytes = 0;   // how many bytes came back last time (0 = silence)

uint16_t pzemCrc(const uint8_t* data, int len) {
  uint16_t crc = 0xFFFF;
  for (int i = 0; i < len; i++) {
    crc ^= data[i];
    for (int b = 0; b < 8; b++) crc = (crc & 1) ? (crc >> 1) ^ 0xA001 : crc >> 1;
  }
  return crc;
}

// 32-bit values arrive low word first.
uint32_t pzemLong(const uint8_t* p) {
  return ((uint32_t)p[2] << 24) | ((uint32_t)p[3] << 16) | ((uint32_t)p[0] << 8) | p[1];
}

// true = a complete, correct answer.
bool readPzem(PzemReading& out) {
  uint8_t ask[8] = {0xF8, 0x04, 0x00, 0x00, 0x00, 0x0A, 0, 0};
  uint16_t crc = pzemCrc(ask, 6);
  ask[6] = crc & 0xFF;
  ask[7] = crc >> 8;
  while (Serial2.available()) Serial2.read();   // forget old bytes
  Serial2.write(ask, 8);

  uint8_t got[25];
  pzemBytes = 0;
  unsigned long started = millis();
  while (pzemBytes < 25 && millis() - started < PZEM_WAIT_MS) {
    if (Serial2.available()) got[pzemBytes++] = Serial2.read();
    else delay(1);
  }
  if (pzemBytes != 25 || pzemCrc(got, 23) != (uint16_t)(got[23] | (got[24] << 8))) return false;
  out.volts = ((got[3] << 8) | got[4]) / 10.0;
  out.amps = pzemLong(got + 5) / 1000.0;
  out.watts = pzemLong(got + 9) / 10.0;
  out.kwh = pzemLong(got + 13) / 1000.0;
  out.hertz = ((got[17] << 8) | got[18]) / 10.0;
  out.pf = ((got[19] << 8) | got[20]) / 100.0;
  return true;
}
DHT dht(DHT_PIN, DHT11);
LiquidCrystal_I2C lcd(LCD_ADDR, 16, 2);

// Desired relay states (true = load ON). Start in the normal state.
bool lampOn = true, fanOn = true;
bool approvalPending = false, agentStopped = false, alertBuzz = false;
unsigned long lastOk = 0, lastSend = 0, lastMotion = 0, lastDht = 0, lastPrint = 0;
bool serverOk = false;   // only used to print "Server OK" once
unsigned long roundTripMs = 0;   // how long one "send + ask" took, printed to check the speed
bool everOnline = false; // green LED only after the server really answered once
float tempC = NAN, humidity = NAN;
float lastPower = NAN;

// ---------- talking to the backend (local http:// or online https://) ----------
// For the online copy (Render) SERVER_URL starts with https://. setInsecure() encrypts the traffic but
// does not check the server certificate: simple and good enough for this student prototype.
WiFiClientSecure tls;
HTTPClient http;   // one for all requests: it keeps the connection open, so we do not wait for a new one each time

void beginRequest(const String& path) {
  String url = String(SERVER_URL) + path;
  if (url.startsWith("https://")) http.begin(tls, url);
  else http.begin(url);
  http.setReuse(true);
  http.setTimeout(8000);                                   // the cloud is slower than the laptop
  if (strlen(DEVICE_KEY) > 0) http.addHeader("X-Device-Key", DEVICE_KEY);
}

// The server may close a connection that we kept open. Then the first try fails at once: try once more.
bool shouldRetry(int code) {
  if (code >= 0) return false;
  http.end();
  tls.stop();                                  // never reuse a broken connection
  return code != HTTPC_ERROR_READ_TIMEOUT;     // a slow server is not a closed connection: do not wait twice
}

// ---------- relays ----------
// Most relay boards are 5 V and switch ON when their input is pulled LOW. The ESP32's HIGH is only
// 3.3 V, which can leave ~1.7 V across the board's input LED: the relay then never turns OFF.
// So for an active-low board the pin is open-drain: ON = pulled to GND, OFF = let go (no current).
void setupRelayPin(int pin) {
  pinMode(pin, RELAY_ACTIVE_LOW ? OUTPUT_OPEN_DRAIN : OUTPUT);
}

void writeRelay(int pin, bool loadOn, bool onNc) {
  bool relayOn = onNc ? !loadOn : loadOn;   // on the NC screw, the load runs while the relay is released
  bool level = RELAY_ACTIVE_LOW ? !relayOn : relayOn;
  digitalWrite(pin, level ? HIGH : LOW);   // open-drain HIGH = pin let go = relay OFF
}

void applyRelays() {
  writeRelay(RELAY_LAMP_PIN, lampOn, LAMP_ON_NC);
  writeRelay(RELAY_FAN_PIN, fanOn, FAN_ON_NC);
}

void backToNormal() {
  lampOn = true;
  fanOn = true;
  applyRelays();
}

// ---------- start-up checks (Serial Monitor, 115200) ----------
bool i2cAnswers(byte addr) {
  Wire.beginTransmission(addr);
  return Wire.endTransmission() == 0;
}

// Prints every I2C address that answers. If the LCD is not at LCD_ADDR, tries the other usual one.
void startLcd() {
  int found = 0;
  for (byte a = 1; a < 127; a++) {
    if (i2cAnswers(a)) {
      Serial.printf("I2C: found a device at 0x%02X\n", a);
      found++;
    }
  }
  byte addr = LCD_ADDR;
  if (!i2cAnswers(addr)) {
    byte other = addr == 0x27 ? 0x3F : 0x27;
    if (i2cAnswers(other)) addr = other;
  }
  if (found == 0) Serial.println("LCD: NOT found. Check SDA=D21, SCL=D22, VCC=5V, GND.");
  else if (!i2cAnswers(addr)) Serial.println("LCD: not at 0x27 or 0x3F. Put the address above in LCD_ADDR.");
  else Serial.printf("LCD: OK at 0x%02X. Lit but no text? Turn the small blue screw on its back.\n", addr);
  lcd = LiquidCrystal_I2C(addr, 16, 2);
  lcd.init();
  lcd.backlight();
  lcd.print("WattWise lab");
  lcd.setCursor(0, 1);
  lcd.print("Starting...");
}

// Says which settings this board was flashed with. Never prints the password or the key.
void printSettings() {
  Serial.println("\n=== WattWise lab ===");
  Serial.printf("Server: %s\n", SERVER_URL);
  Serial.printf("Wi-Fi name: \"%s\" (%d letters)\n", WIFI_SSID, (int)strlen(WIFI_SSID));
  Serial.printf("DEVICE_KEY: %s\n", strlen(DEVICE_KEY) > 0 ? "set" : "EMPTY! Fill it in config.h, or the online server refuses the readings");
  Serial.printf("Relay: active-low=%s, lamp on %s, fan on %s\n", RELAY_ACTIVE_LOW ? "true" : "FALSE (should be true)",
                LAMP_ON_NC ? "NC" : "NO", FAN_ON_NC ? "NC" : "NO");
}

// Writes a full 16-letter LCD line, so nothing from the old text stays behind it.
void lcdLine(int row, const char* text) {
  char line[17];
  snprintf(line, sizeof line, "%-16.16s", text);
  lcd.setCursor(0, row);
  lcd.print(line);
}

// One line every 5 seconds to check the wiring without the dashboard.
void printSensors() {
  Serial.printf("temp=%.1f hum=%.0f light=%d motion=%d door=%s stop=%s lamp=%s fan=%s server=%lums\n",
                tempC, humidity, analogRead(LDR_PIN), digitalRead(PIR_PIN),
                digitalRead(DOOR_PIN) == LOW ? "PRESSED" : "-", digitalRead(ESTOP_PIN) == LOW ? "PRESSED" : "-",
                lampOn ? "on" : "off", fanOn ? "on" : "off", roundTripMs);
}

void printServerResult(int code) {
  if (code == 200) {
    if (!serverOk) Serial.println("Server OK: readings are arriving");
  } else if (code == 401) {
    Serial.println("POST failed: 401 -> DEVICE_KEY is not the same as on Render");
  } else {
    Serial.printf("POST failed: %d -> check SERVER_URL and the internet (Render may need a minute to wake up)\n", code);
  }
  serverOk = code == 200;
}

// ---------- Wi-Fi ----------
volatile int wifiReason = 0;           // why the last attempt failed (a code from the ESP32 Wi-Fi driver)
const char* wifiProblem = "Connecting...";   // short text for the LCD (max 16 letters)
int wifiFails = 0;

void onWifiDisconnected(WiFiEvent_t event, WiFiEventInfo_t info) {
  int reason = info.wifi_sta_disconnected.reason;
  if (reason != WIFI_REASON_ASSOC_LEAVE) wifiReason = reason;   // ASSOC_LEAVE = we stopped it ourselves
}

bool wifiSettingsFilled() {
  return strlen(WIFI_SSID) > 0 && strcmp(WIFI_SSID, "your-wifi-name") != 0
      && strcmp(WIFI_PASSWORD, "your-wifi-password") != 0;
}

// The emergency stop button must keep working while we wait for the Wi-Fi.
void waitSafely(unsigned long ms) {
  unsigned long start = millis();
  while (millis() - start < ms) {
    if (digitalRead(ESTOP_PIN) == LOW) backToNormal();
    delay(20);
  }
}

// Looks for our network, prints the names it sees, and says in plain words what is wrong.
void explainWifiFailure(int reason) {
  bool wrongPassword = reason == WIFI_REASON_4WAY_HANDSHAKE_TIMEOUT || reason == WIFI_REASON_HANDSHAKE_TIMEOUT
                    || reason == WIFI_REASON_AUTH_FAIL || reason == WIFI_REASON_AUTH_EXPIRE;
  WiFi.scanNetworks(true);             // true = in the background
  int n = WIFI_SCAN_RUNNING;
  unsigned long start = millis();
  while (n == WIFI_SCAN_RUNNING && millis() - start < 8000) {
    waitSafely(100);
    n = WiFi.scanComplete();
  }
  String wanted = WIFI_SSID, similar = "";
  int best = -1;                       // our network with the strongest signal
  for (int i = 0; i < n; i++) {
    String name = WiFi.SSID(i), a = name, b = wanted;
    a.trim();
    b.trim();
    if (name == wanted) {
      if (best < 0 || WiFi.RSSI(i) > WiFi.RSSI(best)) best = i;
    } else if (a.length() > 0 && a.equalsIgnoreCase(b)) {
      similar = name;                  // same letters, but capitals or spaces are different
    }
  }

  Serial.printf("WiFi failed (code %d). Looking for \"%s\":\n", reason, WIFI_SSID);
  if (n < 0) {
    Serial.println("  -> the scan did not work, will try again");
    wifiProblem = wrongPassword ? "Wrong password?" : "WiFi failed";
  } else if (best < 0 && similar.length() > 0) {
    Serial.printf("  -> NOT found, but \"%s\" is here. Copy the name exactly (capitals and spaces).\n", similar.c_str());
    wifiProblem = "Check WiFi name";
  } else if (best < 0) {
    Serial.println("  -> NOT found. Wrong name, too far, or a 5 GHz network (the ESP32 needs 2.4 GHz).");
    wifiProblem = "Name not found";
  } else {
    int signal = WiFi.RSSI(best);
    Serial.printf("  -> found, signal %d dBm (%s)\n", signal, signal > -75 ? "good" : "weak, move closer");
    if (WiFi.encryptionType(best) == WIFI_AUTH_WPA2_ENTERPRISE) {
      Serial.println("  -> it asks for a user name (university type). Use a phone hotspot instead.");
      wifiProblem = "Use a hotspot";
    } else if (wrongPassword) {
      Serial.println("  -> the password is probably wrong. Check WIFI_PASSWORD (capitals count).");
      wifiProblem = "Wrong password?";
    } else {
      wifiProblem = signal > -75 ? "WiFi refused us" : "Weak signal";
    }
  }
  if (wifiFails % 5 == 1) {            // the full list only now and then
    Serial.println("  2.4 GHz networks the ESP32 can see:");
    for (int i = 0; i < n && i < 12; i++) Serial.printf("    \"%s\"  %d dBm\n", WiFi.SSID(i).c_str(), (int)WiFi.RSSI(i));
  }
  WiFi.scanDelete();
}

void connectWifi() {
  if (WiFi.status() == WL_CONNECTED) return;
  if (!wifiSettingsFilled()) {
    if (wifiFails++ % 10 == 0) Serial.println("STOP: fill in WIFI_SSID and WIFI_PASSWORD in config.h, save (Ctrl+S), upload again.");
    wifiProblem = "Fill config.h";
    return;
  }
  // Stop the old attempt completely, or the driver says "sta is connecting, cannot set config".
  WiFi.disconnect();
  waitSafely(300);
  wifiReason = 0;
  Serial.printf("WiFi: connecting to \"%s\"...\n", WIFI_SSID);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  lcd.clear();
  lcd.print("WiFi...");
  unsigned long start = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - start < 15000) waitSafely(200);
  lcd.clear();
  if (WiFi.status() == WL_CONNECTED) {
    wifiFails = 0;
    Serial.printf("WiFi OK, IP %s\n", WiFi.localIP().toString().c_str());
    lcd.print(WiFi.localIP().toString());
  } else {
    int reason = wifiReason;
    wifiFails++;
    WiFi.disconnect();                 // a scan is refused while still connecting
    waitSafely(300);
    explainWifiFailure(reason);
  }
}

// ---------- one reading -> backend ----------
bool sendReading(bool estopPressed) {
  JsonDocument doc;
  doc["site"] = SITE;
  doc["source"] = "device";
  doc["estop_pressed"] = estopPressed;

  PzemReading pzem;
  if (!readPzem(pzem)) {
    // No answer from the PZEM: send the room sensors only, with no "meter".
    // The backend stores them, but with no meter data the agent takes no automatic action.
    if (millis() - lastPrint >= 5000) {
      Serial.printf("PZEM: no answer (%d bytes). Normal while the 220 V side is off.\n", pzemBytes);
      Serial.println("  220 V is on? The electrician checks the L and N screws on the meter, with the plug out.");
    }
    lastPower = NAN;
  } else {
    lastPower = pzem.watts;
    JsonObject meter = doc["meter"].to<JsonObject>();
    meter["power_w"] = pzem.watts;
    meter["energy_kwh"] = pzem.kwh;
    meter["voltage_v"] = pzem.volts;
    meter["current_a"] = pzem.amps;
    meter["freq_hz"] = pzem.hertz;
    meter["pf"] = pzem.pf;  // power factor: helps tell the lamp from the fan
  }

  JsonObject room = doc["rooms"].to<JsonArray>().add<JsonObject>();
  room["room_id"] = ROOM;
  if (!isnan(tempC)) room["temp_c"] = tempC;
  if (!isnan(humidity)) room["humidity"] = humidity;
  int rawLight = analogRead(LDR_PIN);                        // 0..4095
  room["light"] = LDR_DARK_IS_HIGH ? 4095 - rawLight : rawLight; // bigger = brighter
  room["occupied"] = millis() - lastMotion < PIR_HOLD_MS;   // only occupied / empty, nothing else
  room["window_open"] = digitalRead(DOOR_PIN) == LOW;        // SIMULATED door contact

  String body;
  serializeJson(doc, body);
  int code = 0;
  for (int attempt = 0; attempt < 2; attempt++) {
    beginRequest("/api/readings");
    http.addHeader("Content-Type", "application/json");
    code = http.POST(body);
    if (!shouldRetry(code)) break;
  }
  if (code > 0) http.getString();   // read the whole answer, or the connection cannot be used again
  http.end();
  printServerResult(code);
  return code == 200;
}

// ---------- backend -> relay states ----------
bool pollCommands() {
  int code = 0;
  for (int attempt = 0; attempt < 2; attempt++) {
    beginRequest(String("/api/sites/") + SITE + "/commands");
    code = http.GET();
    if (!shouldRetry(code)) break;
  }
  if (code != 200) {
    http.end();
    Serial.printf("GET commands failed: %d\n", code);
    return false;
  }
  JsonDocument doc;
  DeserializationError err = deserializeJson(doc, http.getString());
  http.end();
  if (err) return false;
  lampOn = doc["relays"]["lamp"] | true;
  fanOn = doc["relays"]["fan"] | true;
  approvalPending = doc["approval_pending"] | false;
  alertBuzz = doc["alert_buzz"] | false;   // e.g. "forgot the pump?" warning nobody answered
  agentStopped = doc["estop"] | false;
  applyRelays();
  return true;
}

// ---------- status: LEDs, buzzer, LCD ----------
void showStatus(bool online) {
  digitalWrite(LED_GREEN, online && !approvalPending && !agentStopped);
  digitalWrite(LED_YELLOW, approvalPending);
  digitalWrite(LED_RED, !online || agentStopped);
  if (approvalPending && (millis() / 500) % 4 == 0) tone(BUZZER_PIN, 2000, 80);
  // A warning: two low beeps every 3 seconds (different from the approval beep).
  else if (alertBuzz && (millis() % 3000) < 400 && (millis() % 200) < 80) tone(BUZZER_PIN, 1200, 60);
  // Optional demo beep: the PZEM measures POWER_BEEP_W watts or more (set in config.h, 0 = off).
  else if (POWER_BEEP_W > 0 && !isnan(lastPower) && lastPower >= POWER_BEEP_W) tone(BUZZER_PIN, 2000, 150);

  // Row 1: watts, temperature, humidity. "---" = the PZEM or the DHT11 gives no reading.
  char watts[8] = "  ---", temp[8] = "--.-", hum[8] = "--", line[40];
  if (!isnan(lastPower)) snprintf(watts, sizeof watts, "%5.0f", lastPower);
  if (!isnan(tempC)) snprintf(temp, sizeof temp, "%4.1f", tempC);
  if (!isnan(humidity)) snprintf(hum, sizeof hum, "%2.0f", humidity);
  snprintf(line, sizeof line, "%sW %sC %s%%", watts, temp, hum);
  lcdLine(0, line);

  // Row 2: the most important message.
  if (agentStopped) lcdLine(1, "STOP: agent off");
  else if (WiFi.status() != WL_CONNECTED) lcdLine(1, wifiProblem);
  else if (!online) lcdLine(1, "No server: SAFE");
  else if (approvalPending) lcdLine(1, "Approve on phone");
  else if (alertBuzz) lcdLine(1, "Warning: see app");
  else {
    snprintf(line, sizeof line, "L:%s F:%s", lampOn ? "on" : "off", fanOn ? "on" : "off");
    lcdLine(1, line);
  }
}

void setup() {
  Serial.begin(115200);
  printSettings();
  // Relay pins: set the "normal" level before enabling the output, so nothing clicks at boot.
  setupRelayPin(RELAY_LAMP_PIN);
  setupRelayPin(RELAY_FAN_PIN);
  applyRelays();   // both loads start ON (normal)
  pinMode(PIR_PIN, INPUT);
  pinMode(DOOR_PIN, INPUT_PULLUP);
  pinMode(ESTOP_PIN, INPUT_PULLUP);
  pinMode(BUZZER_PIN, OUTPUT);
  pinMode(LED_GREEN, OUTPUT);
  pinMode(LED_YELLOW, OUTPUT);
  pinMode(LED_RED, OUTPUT);
  analogReadResolution(12);
  Serial2.begin(9600, SERIAL_8N1, PZEM_RX_PIN, PZEM_TX_PIN);
  dht.begin();
  Wire.begin(21, 22);
  startLcd();
  delay(1500);   // time to read the start message
  tls.setInsecure();
  WiFi.mode(WIFI_STA);
  WiFi.setSleep(false);                // faster answers (we are on USB power)
  WiFi.setAutoReconnect(false);        // connectWifi() does the retries, so two attempts never overlap
  WiFi.onEvent(onWifiDisconnected, ARDUINO_EVENT_WIFI_STA_DISCONNECTED);
  connectWifi();
  lastOk = millis();
}

void loop() {
  unsigned long now = millis();
  if (digitalRead(PIR_PIN) == HIGH) lastMotion = now;

  // Emergency stop works locally, before anything else, even with no Wi-Fi.
  bool estop = digitalRead(ESTOP_PIN) == LOW;
  if (estop) backToNormal();

  if (now - lastDht >= 2000) {   // the DHT11 is slow
    lastDht = now;
    float t = dht.readTemperature(), h = dht.readHumidity();
    if (!isnan(t)) tempC = t;
    if (!isnan(h)) humidity = h;
  }

  if (now - lastSend >= SEND_EVERY_MS) {
    lastSend = now;
    connectWifi();
    unsigned long started = millis();
    bool ok = WiFi.status() == WL_CONNECTED && sendReading(estop) && !estop && pollCommands();
    roundTripMs = millis() - started;
    if (ok || (estop && WiFi.status() == WL_CONNECTED)) lastOk = millis();
    if (ok) everOnline = true;
    if (millis() - lastOk > FAILSAFE_MS) {
      backToNormal();   // fail-safe: no server -> no agent decisions
      approvalPending = false;
    }
    showStatus(everOnline && WiFi.status() == WL_CONNECTED && millis() - lastOk <= FAILSAFE_MS);
    if (millis() - lastPrint >= 5000) {
      printSensors();
      lastPrint = millis();
    }
  }
}
