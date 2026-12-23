// Copy this file to "config.h" (same folder) and fill in your values.
// config.h is in .gitignore: never commit your Wi-Fi password.

#pragma once

// 2.4 GHz Wi-Fi only (the ESP32 cannot see 5 GHz). A phone hotspot works.
#define WIFI_SSID "your-wifi-name"
#define WIFI_PASSWORD "your-wifi-password"

// Where the backend runs. Pick ONE:
//   local demo (laptop on the same Wi-Fi, works with no internet): "http://<laptop IP>:8000"
//     find the IP with "ipconfig" (Windows)
//   online copy on Render (needs internet):                        "https://wattwise-79dq.onrender.com"
#define SERVER_URL "http://192.168.1.10:8000"

// Online copy only: the same value as WATTWISE_DEVICE_KEY in the Render settings. Leave "" for local.
#define DEVICE_KEY ""

// From test 08: true if the relay LED turns on when the pin is LOW.
#define RELAY_ACTIVE_LOW true

// Which relay screw feeds the lamp and the fan? NO (normally open) = false, NC (normally closed) = true.
// Symptom of the wrong value: "on" in the dashboard switches the real lamp off. Change this one, not
// RELAY_ACTIVE_LOW: with false there, a 3.3 V pin may not release our 5 V relay board.
#define LOADS_ON_NC false

// Demo beep: the buzzer beeps while the PZEM measures this many watts or more. 0 = off.
#define POWER_BEEP_W 20

// From test 07: the address the I2C scan printed.
#define LCD_ADDR 0x27
