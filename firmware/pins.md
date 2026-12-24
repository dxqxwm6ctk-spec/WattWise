# Pin map used by every sketch

Check every number against the silkscreen on YOUR board before wiring. If a label
is different, change the `#define` at the top of the sketch, not the wire.

| Part | ESP32 pin |
|---|---|
| PZEM VCC | 3V3 (not 5V) |
| PZEM TX -> ESP32 RX2 (straight wire, no divider, because VCC is 3.3V) | GPIO16 |
| PZEM RX <- ESP32 TX2 | GPIO17 |
| Relay IN1 (lamp) | GPIO26 |
| Relay IN2 (fan) | GPIO25 |
| PIR HC-SR501 OUT | GPIO27 |
| DHT11 DATA | GPIO4 |
| LDR module AO | GPIO34 |
| Door button (SIMULATED door contact) | GPIO32 |
| Emergency stop button | GPIO33 |
| Buzzer | GPIO23 |
| LED green / yellow / red (each with 220 ohm) | GPIO18 / GPIO19 / GPIO5 |
| LCD 1602 I2C SDA / SCL | GPIO21 / GPIO22 |

## Verified on the real hardware
- 2-channel relay module (Tongling JQC-3FF-S-Z, 10A 250VAC, JD-VCC jumper on): **active-LOW** (relay LED on when IN = LOW). Keep `RELAY_ACTIVE_LOW true`. If on/off is inverted at the real lamp, change `LOADS_ON_NC` instead.
- PZEM-004T-100A **V4.0** (ring CT, board printed `VCC=3.3-5.0V`): powered from **3V3**, so TX/RX are 3.3V and no divider is needed. Never move VCC to 5V with this wiring: TX would then put 5V on GPIO16. `firmware/wattwise` reads it directly over Modbus and waits up to 500 ms for the answer. On 2026-12-24 a bench sketch that reads it the same way got 221.4 V.
