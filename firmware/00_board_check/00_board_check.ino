// Test 0: board check. NO wires needed, only the USB cable.
// Proves: the board package, the board/port choice and the upload all work.
// Expected: the small blue LED on the board blinks once per second,
// and the Serial Monitor (115200) prints "WattWise board check: 1, 2, 3 ...".
// If your board has no blue LED, the Serial Monitor text alone is enough.

#define ONBOARD_LED 2   // most ESP32 DevKit boards have a blue LED on GPIO2

int counter = 0;

void setup() {
  Serial.begin(115200);
  pinMode(ONBOARD_LED, OUTPUT);
  Serial.println("Test 0: board check");
}

void loop() {
  counter++;
  digitalWrite(ONBOARD_LED, HIGH);
  Serial.printf("WattWise board check: %d\n", counter);
  delay(500);
  digitalWrite(ONBOARD_LED, LOW);
  delay(500);
}
