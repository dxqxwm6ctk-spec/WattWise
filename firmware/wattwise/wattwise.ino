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
// Libraries: ArduinoJson (v7), PZEM004Tv30, DHT sensor library, LiquidCrystal I2C.
// Before uploading: copy config.example.h to config.h and fill it in.

#include <WiFi.h>
#include <HTTPClient.h>
#include <WiFiClientSecure.h>
#include <ArduinoJson.h>
#include <PZEM004Tv30.h>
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

PZEM004Tv30 pzem(Serial2, PZEM_RX_PIN, PZEM_TX_PIN);
DHT dht(DHT_PIN, DHT11);
LiquidCrystal_I2C lcd(LCD_ADDR, 16, 2);

// Desired relay states (true = load ON). Start in the normal state.
bool lampOn = true, fanOn = true;
bool approvalPending = false, agentStopped = false, alertBuzz = false;
unsigned long lastOk = 0, lastSend = 0, lastMotion = 0, lastDht = 0, lastPrint = 0;
bool serverOk = false;   // only used to print "Server OK" once
float tempC = NAN, humidity = NAN;
float lastPower = NAN;

// ---------- talking to the backend (local http:// or online https://) ----------
// For the online copy (Render) SERVER_URL starts with https://. setInsecure() encrypts the traffic but
// does not check the server certificate: simple and good enough for this student prototype.
WiFiClientSecure tls;

void beginRequest(HTTPClient& http, const String& path) {
  String url = String(SERVER_URL) + path;
  if (url.startsWith("https://")) http.begin(tls, url);
  else http.begin(url);
  http.setTimeout(8000);                                   // the cloud is slower than the laptop
  if (strlen(DEVICE_KEY) > 0) http.addHeader("X-Device-Key", DEVICE_KEY);
}

// ---------- relays ----------
// Most relay boards are 5 V and switch ON when their input is pulled LOW. The ESP32's HIGH is only
// 3.3 V, which can leave ~1.7 V across the board's input LED: the relay then never turns OFF.
// So for an active-low board the pin is open-drain: ON = pulled to GND, OFF = let go (no current).
void setupRelayPin(int pin) {
  pinMode(pin, RELAY_ACTIVE_LOW ? OUTPUT_OPEN_DRAIN : OUTPUT);
}

void writeRelay(int pin, bool loadOn) {
  bool relayOn = LOADS_ON_NC ? !loadOn : loadOn;   // on the NC screw, the load runs while the relay is released
  bool level = RELAY_ACTIVE_LOW ? !relayOn : relayOn;
  digitalWrite(pin, level ? HIGH : LOW);   // open-drain HIGH = pin let go = relay OFF
}

void applyRelays() {
  writeRelay(RELAY_LAMP_PIN, lampOn);
  writeRelay(RELAY_FAN_PIN, fanOn);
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
  Serial.printf("Wi-Fi name: %s\n", WIFI_SSID);
  Serial.printf("DEVICE_KEY: %s\n", strlen(DEVICE_KEY) > 0 ? "set" : "EMPTY (the online server will refuse the readings)");
}

// One line every 5 seconds to check the wiring without the dashboard.
void printSensors() {
  Serial.printf("temp=%.1f hum=%.0f light=%d motion=%d door=%s stop=%s lamp=%s fan=%s\n",
                tempC, humidity, analogRead(LDR_PIN), digitalRead(PIR_PIN),
                digitalRead(DOOR_PIN) == LOW ? "PRESSED" : "-", digitalRead(ESTOP_PIN) == LOW ? "PRESSED" : "-",
                lampOn ? "on" : "off", fanOn ? "on" : "off");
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
void connectWifi() {
  if (WiFi.status() == WL_CONNECTED) return;
  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  lcd.clear();
  lcd.print("WiFi...");
  unsigned long start = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - start < 10000) {
    delay(250);
    if (digitalRead(ESTOP_PIN) == LOW) backToNormal();
  }
  lcd.clear();
  if (WiFi.status() == WL_CONNECTED) {
    Serial.printf("WiFi OK, IP %s\n", WiFi.localIP().toString().c_str());
    lcd.print(WiFi.localIP().toString());
  } else {
    Serial.println("WiFi failed, will retry -> check the name, the password, and that it is 2.4 GHz");
    lcd.print("No WiFi");
  }
}

// ---------- one reading -> backend ----------
bool sendReading(bool estopPressed) {
  JsonDocument doc;
  doc["site"] = SITE;
  doc["source"] = "device";
  doc["estop_pressed"] = estopPressed;

  float p = pzem.power();
  if (isnan(p)) {
    // No answer from the PZEM: send the room sensors only, with no "meter".
    // The backend stores them, but with no meter data the agent takes no automatic action.
    if (millis() - lastPrint >= 5000) Serial.println("PZEM: no answer (normal until the 220 V side is on)");
    lastPower = NAN;
  } else {
    lastPower = p;
    JsonObject meter = doc["meter"].to<JsonObject>();
    meter["power_w"] = p;
    meter["energy_kwh"] = pzem.energy();
    meter["voltage_v"] = pzem.voltage();
    meter["current_a"] = pzem.current();
    meter["freq_hz"] = pzem.frequency();
    meter["pf"] = pzem.pf();  // power factor: helps tell the lamp from the fan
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
  HTTPClient http;
  beginRequest(http, "/api/readings");
  http.addHeader("Content-Type", "application/json");
  int code = http.POST(body);
  http.end();
  printServerResult(code);
  return code == 200;
}

// ---------- backend -> relay states ----------
bool pollCommands() {
  HTTPClient http;
  beginRequest(http, String("/api/sites/") + SITE + "/commands");
  int code = http.GET();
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

  lcd.setCursor(0, 0);
  char line[17];
  if (isnan(lastPower)) snprintf(line, sizeof line, "--- W %s       ", online ? "" : "OFF");
  else snprintf(line, sizeof line, "%5.0fW %4.1fC    ", lastPower, isnan(tempC) ? 0.0 : tempC);
  lcd.print(line);
  lcd.setCursor(0, 1);
  if (agentStopped) lcd.print("STOP: agent off ");
  else if (!online) lcd.print("No server: SAFE ");
  else if (approvalPending) lcd.print("Approve on phone");
  else if (alertBuzz) lcd.print("Warning: see app");
  else {
    snprintf(line, sizeof line, "L:%s F:%s       ", lampOn ? "on " : "off", fanOn ? "on " : "off");
    lcd.print(line);
  }
}

void setup() {
  Serial.begin(115200);
  printSettings();
  // Relay pins: set the "normal" level before enabling the output, so nothing clicks at boot.
  setupRelayPin(RELAY_LAMP_PIN);
  setupRelayPin(RELAY_FAN_PIN);
  writeRelay(RELAY_LAMP_PIN, true);
  writeRelay(RELAY_FAN_PIN, true);
  pinMode(PIR_PIN, INPUT);
  pinMode(DOOR_PIN, INPUT_PULLUP);
  pinMode(ESTOP_PIN, INPUT_PULLUP);
  pinMode(BUZZER_PIN, OUTPUT);
  pinMode(LED_GREEN, OUTPUT);
  pinMode(LED_YELLOW, OUTPUT);
  pinMode(LED_RED, OUTPUT);
  analogReadResolution(12);
  dht.begin();
  Wire.begin(21, 22);
  startLcd();
  delay(1500);   // time to read the start message
  tls.setInsecure();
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
    bool ok = WiFi.status() == WL_CONNECTED && sendReading(estop) && !estop && pollCommands();
    if (ok || (estop && WiFi.status() == WL_CONNECTED)) lastOk = now;
    if (millis() - lastOk > FAILSAFE_MS) {
      backToNormal();   // fail-safe: no server -> no agent decisions
      approvalPending = false;
    }
    showStatus(millis() - lastOk <= FAILSAFE_MS);
    if (millis() - lastPrint >= 5000) {
      printSensors();
      lastPrint = millis();
    }
  }
}
