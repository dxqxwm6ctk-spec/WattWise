# WattWise

وكيل ذكاء اصطناعي بيقلّل استهلاك الكهرباء: بتعطيه **هدف**، بيقسّمه لخطوات، بيقرأ العدّاد والحسّاسات، بيكشف الهدر، **بيطلب موافقتك**، بيطفي الجهاز، وبيتأكد من التوفير بالعدّاد.

An AI agent that lowers a building's electricity use. You give it a goal; it splits it into steps, reads one power meter and room sensors, detects waste, asks a human to approve, switches the load, and verifies the saving with the meter. Built by team **AI Geeks** for RoboCraft 2.0.0, track 02 (Green Economy & Energy).

## Run it

Needs Python 3.11+. No internet, API key or hardware needed: a simulator sends synthetic readings through the same API as the ESP32.

```bash
git clone https://github.com/dxqxwm6ctk-spec/WattWise.git
cd WattWise
python -m venv .venv
# Windows: .venv\Scripts\activate      macOS / Linux: source .venv/bin/activate
pip install -r requirements.txt
python scripts/run_demo.py --fresh
```

| Page | Address |
|---|---|
| Dashboard | http://127.0.0.1:8000/index.html |
| 10-room building | http://127.0.0.1:8000/index.html?site=building |
| 3D house | http://127.0.0.1:8000/house.html |
| Judge screen (QR for a phone) | http://127.0.0.1:8000/stage.html |
| Phone page (same Wi-Fi) | http://&lt;laptop IP&gt;:8000/app.html |
| Savings report | http://127.0.0.1:8000/api/sites/home/report |

Port busy: `python scripts/run_demo.py --fresh --port 8010`. Stop: `Ctrl+C`.

## Try it (3 minutes)

| # | Do | You should see |
|---|---|---|
| 1 | Wait about a minute | live watts, rooms, bill so far and projected |
| 2 | «غيّر الهدف» → type `نزّل استهلاك غرفة النوم 15% هالأسبوع بدون ما نحس بالحر` → «اعتمد الهدف الجديد» | the agent's plan in steps |
| 3 | Press «١ · غرفة النوم فارغة والشباك مفتوح» | within seconds: an approval card with the reason, watts, JD/hour and a countdown |
| 4 | «موافقة» | the AC turns off, the meter confirms the drop, measured savings start counting |
| 5 | Create the waste again → «رفض» | nothing changes; the log says rejected |
| 6 | Create it again and wait | the request expires and nothing changes |

More scenarios under «سيناريو آخر…». «إيقاف طارئ» stops the agent and returns every load to normal.

Unexpected goals are handled without crashing or inventing numbers: a question (`شو الطقس؟`), a forbidden load (`طفّي الثلاجة`), an impossible percent (`150%`), random text, empty or very long text.

## Tests

```bash
python -m pytest -q
```

218 tests: Policy Guard, bill math, agent flow, goal parsing, LLM layer (fake provider), anomaly detection, forecast, M&V and report.

## LLM (optional)

Copy `.env.example` to `.env` and set `ANTHROPIC_API_KEY` (never commit `.env`). Monthly cap: `LLM_MONTHLY_BUDGET_USD` (default 5). Without a key, offline, or over the cap, the rule-based planner takes over. The LLM never switches a device; the Policy Guard and your approval decide.

## Hardware (lab kit)

ESP32 + PIR, DHT11, LDR, buttons, buzzer, LCD, 2-channel relay, PZEM-004T meter. Firmware in `firmware/wattwise`, one test sketch per part in `firmware/00_…09_`, wiring in `docs/wiring.md`. Same API as the simulator: `POST /api/readings`, `GET /api/sites/{site}/commands`. Mains wiring is done only by an electrician, in a closed box with an RCBO.

## What is real today

- Verified on the bench: ESP32, PIR, DHT11, LDR, buttons, buzzer, LCD, relay (switched a lamp on mains).
- The PZEM meter is not working yet (being replaced), so **no real power reading exists**. Without a meter the agent takes no automatic action.
- The house and the building are simulated: all their numbers are synthetic. The door contact is a push button.
- Savings are counted only after the meter confirms a drop. The 15% is a target, not a result.
- Tariff tiers in `config/tariff.json` must still be checked against a real, anonymized bill. CO2 factor 0.516 kg/kWh (IFI / UNFCCC, see `docs/data_sources.md`).
- AI coding assistants helped write this code; every part is documented in `docs/explain/` so the team can explain it.

## طريقة التجربة بالعربي

1. شغّل `python scripts/run_demo.py --fresh` وافتح لوحة التحكم.
2. اضغط «غيّر الهدف»، اكتب هدف مثل «وفّر ٢٠٪ هالشهر»، واضغط «اعتمد الهدف الجديد».
3. اضغط «١ · غرفة النوم فارغة والشباك مفتوح».
4. بتطلع بطاقة الموافقة. اضغط «موافقة» أو «رفض».
5. شوف سجل القرارات والتوفير المُقاس.

## Layout

| Folder | What |
|---|---|
| `backend/` | FastAPI app, agent, Policy Guard, approvals, bill math |
| `simulator/` | digital twin, posts the same data as the ESP32 |
| `frontend/` | dashboard, 3D house, judge screen, phone page (PWA) |
| `mobile/` | owner's Flutter app, see `mobile/README.md` |
| `config/` | sites, rooms, devices, tariff |
| `firmware/` | ESP32 sketches |
| `docs/` | proposal, Phase 2 documents, "how this works" notes, data sources, wiring |
| `scripts/` | `run_demo.py`, `record_demo_video.py` |
| `tests/` | pytest suite |

## API

Same for the ESP32 and the simulator. Main endpoints:

- `POST /api/readings`: `{site, meter:{power_w, energy_kwh, voltage_v, current_a, freq_hz}, rooms:[{room_id, temp_c, light, occupied, window_open}], estop_pressed}` (`meter` may be missing: sensors only)
- `GET /api/sites/{site}/commands`: relay states, `approval_pending` (buzzer + yellow LED), `alert_buzz`, `estop`
- `GET /api/sites/{site}/state`: everything the pages show
- `POST /api/sites/{site}/goal`, `/approvals/{id}/approve`, `/approvals/{id}/reject`, `/estop`, `/estop/release`, `/reset`, `/devices/{id}/toggle`
- Schedules, heater, pump, commands, bill analysis and report: see `backend/main.py`
