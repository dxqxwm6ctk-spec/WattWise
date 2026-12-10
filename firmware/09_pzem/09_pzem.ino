// Test 9: PZEM-004T energy meter, LOW-VOLTAGE side only.
// Our module: PZEM-004T-100A (V4.0) with the ring current transformer. Same library and protocol.
// Library: "PZEM004Tv30" by Jakub Mandula (search "PZEM-004T" in the Library Manager).
//
// IMPORTANT: the PZEM measures only when its other side is wired to 220 V. That side is wired
// by the electrician inside the closed box. Without it, this test only checks the
// communication: you will see "no answer" or NaN values until mains is connected. That is normal.
//
// Wiring (TTL side, 4 pins). V4.0 is printed "VCC=3.3-5.0V", so we power it from 3.3V and
// its TX is then 3.3V too: NO resistor divider needed.
//   PZEM VCC -> 3V3,  PZEM GND -> GND,
//   PZEM TX  -> GPIO16 (RX2),  PZEM RX <- GPIO17 (TX2).
// (Older v3.0 boards powered from 5V need a 1k/2k divider on PZEM TX -> GPIO16.)
//
// Expected with mains and a load on: voltage ~230 V, power in W, and the power factor PF.
// PF ~1.00 for a normal lamp or heater, lower (e.g. 0.6-0.9) for a fan. WattWise uses PF to tell them apart.

#include <PZEM004Tv30.h>

#define PZEM_RX_PIN 16  // ESP32 receives here (from PZEM TX)
#define PZEM_TX_PIN 17  // ESP32 sends here (to PZEM RX)

PZEM004Tv30 pzem(Serial2, PZEM_RX_PIN, PZEM_TX_PIN);

void setup() {
  Serial.begin(115200);
  Serial.println("Test 9: PZEM-004T");
}

void loop() {
  float v = pzem.voltage();
  if (isnan(v)) {
    Serial.println("no answer from the PZEM (normal if 220 V is not connected yet; else check TX/RX)");
  } else {
    Serial.printf("V=%.1f  A=%.3f  W=%.1f  kWh=%.3f  Hz=%.1f  PF=%.2f\n",
                  v, pzem.current(), pzem.power(), pzem.energy(), pzem.frequency(), pzem.pf());
  }
  delay(1000);
}
