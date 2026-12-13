// Test 10: PZEM + buzzer. The buzzer beeps while the measured power is 20 W or more.
// Uses the same wiring as the full project (firmware/pins.md):
//   PZEM TX -> GPIO16 (RX2), PZEM RX <- GPIO17 (TX2), buzzer -> GPIO23,
//   relay IN1 (lamp) -> GPIO26, relay IN2 (fan) -> GPIO25.
// Library: "PZEM004Tv30" by Jakub Mandula.
//
// What you should see in the Serial Monitor (115200):
//   one short beep at start            -> the buzzer itself works
//   V=230.0  W=40.0  ... BEEP          -> the PZEM reads, and 40 W >= 20 W, so it beeps
//   no answer from the PZEM            -> the PZEM does not reply (no beep, nothing is measured)
//
// The 220 V side is wired by the electrician only, inside the closed box.

#include <PZEM004Tv30.h>

#define PZEM_RX_PIN 16
#define PZEM_TX_PIN 17
#define BUZZER_PIN 23
#define RELAY_LAMP_PIN 26
#define RELAY_FAN_PIN 25

// Same value as in firmware/wattwise/config.h. In our lab it is false (the lamp was inverted with true).
#define RELAY_ACTIVE_LOW false

const float BEEP_FROM_W = 20.0;  // beep when the power is at least this many watts

PZEM004Tv30 pzem(Serial2, PZEM_RX_PIN, PZEM_TX_PIN);

void relay(int pin, bool on) {
  bool level = RELAY_ACTIVE_LOW ? !on : on;
  digitalWrite(pin, level ? HIGH : LOW);
  pinMode(pin, OUTPUT);
}

void setup() {
  Serial.begin(115200);
  Serial.println("Test 10: PZEM + buzzer (beeps at 20 W or more)");
  pinMode(BUZZER_PIN, OUTPUT);
  relay(RELAY_LAMP_PIN, true);   // lamp ON, so there is something to measure
  relay(RELAY_FAN_PIN, false);   // fan OFF for now
  tone(BUZZER_PIN, 2000, 200);   // start beep: proves the buzzer works
}

void loop() {
  float w = pzem.power();
  if (isnan(w)) {
    Serial.println("no answer from the PZEM (no beep)");
  } else {
    bool beep = w >= BEEP_FROM_W;
    Serial.printf("V=%.1f  A=%.3f  W=%.1f  PF=%.2f  %s\n",
                  pzem.voltage(), pzem.current(), w, pzem.pf(), beep ? "BEEP" : "");
    if (beep) tone(BUZZER_PIN, 2000, 300);
  }
  delay(1000);
}
