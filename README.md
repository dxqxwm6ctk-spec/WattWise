# WattWise

وكيل ذكاء اصطناعي بيقلّل استهلاك الكهرباء: بتعطيه **هدف**، بيقسّمه لخطوات، بيقرأ العدّاد والحسّاسات، بيكشف الهدر، **بيطلب موافقتك**، وبعدين بيطفي الجهاز وبيتأكد من التوفير بالعدّاد.

An AI agent that lowers a building's electricity use. You give it a **goal**; it splits the goal into steps, reads one power meter and room sensors, detects waste, **asks a human to approve**, switches the load, then verifies the saving with the meter. Built by team **AI Geeks** for RoboCraft 2.0.0, track 02 (Green Economy & Energy).

Phase 2 documents: technical description `docs/phase2/technical_description_ar.pdf`, data source statement `docs/phase2/data_statement_ar.md`, video script `docs/phase2/video_script_ar.md`.

## 1. Requirements

| What | Version | Notes |
|---|---|---|
| Python | 3.11 or newer (tested on 3.11 and 3.13) | Windows, macOS or Linux |
| pip | any recent | installs everything from `requirements.txt` |
| A browser | Chrome, Edge, Firefox or Safari | for the dashboard and the phone page |
| Internet | **not needed** | the whole demo runs on the laptop; weather and the LLM are skipped when offline |
| Anthropic API key | optional | without it the agent uses its rule-based planner (see section 6) |
| Phone | optional | any phone on the same Wi-Fi opens the approval page |

No hardware is needed: a simulator (digital twin) sends synthetic readings through the same API as the ESP32.

## 2. Run it (about 2 minutes)

```bash
git clone https://github.com/dxqxwm6ctk-spec/WattWise.git
cd WattWise
python -m venv .venv
# Windows: .venv\Scripts\activate      macOS / Linux: source .venv/bin/activate
pip install -r requirements.txt
python scripts/run_demo.py --fresh
```

You should see:

```
WattWise demo is running (synthetic data from the simulator).
  Dashboard (laptop):     http://127.0.0.1:8000/index.html
  Building, 10 rooms:     http://127.0.0.1:8000/index.html?site=building
  Phone (same Wi-Fi):     http://<laptop IP>:8000/app.html
  Savings report:         http://127.0.0.1:8000/api/sites/home/report
```

Open the dashboard. Press `Ctrl+C` to stop. If port 8000 is busy: `python scripts/run_demo.py --fresh --port 8010`.

**Online copy (no install):** https://wattwise-vysn.onrender.com/index.html (free plan: the first visit can take about a minute while the server wakes up; data is synthetic and shared by all visitors).

<details><summary>Step by step instead of one command</summary>

```bash
uvicorn backend.main:app --host 0.0.0.0 --port 8000      # 1) backend + web pages
python -m simulator.sim                                  # 2) second terminal: simulated house
python -m simulator.sim --site building                  # 3) optional: 10-room office building
```
</details>

## 3. The case we recommend trying first (3 minutes)

Dashboard: http://127.0.0.1:8000/index.html (tab «البيت»).

| # | Do this | You should see |
|---|---|---|
| 1 | Wait about 1 minute after start | live watts, rooms (occupied / empty, temperature), bill so far and projected bill |
| 2 | Press «غيّر الهدف», type `نزّل استهلاك غرفة النوم 15% هالأسبوع بدون ما نحس بالحر` and press «اعتمد الهدف الجديد» | right column: the agent's plan (open «خطة الوكيل لهذا الهدف»): bedroom first, comfort limits, ask before any switch, verify with the meter, measure against the baseline |
| 3 | Press «١ · غرفة النوم فارغة والشباك مفتوح» (the simulated waste) | within about 10 seconds (7 s in our test) the bedroom turns orange and an approval card appears: «إطفاء مكيّف غرفة النوم؟» with the reason, watts, JD per hour and a 45-second countdown |
| 4 | Press «موافق» on the card | the AC turns off, the meter drop is measured and becomes the AC's load signature, «التوفير المقاس» starts counting JD / kWh / CO2, the decision log shows every step |
| 5 | Press «العودة إلى الوضع الطبيعي» from «سيناريو آخر…», create the waste again and press «ارفض» | nothing is switched; the log says it was rejected |
| 6 | Create it again and do nothing for 45 seconds | the request expires and **nothing** happens (silence is not consent) |

The same card appears on a phone: open the «Phone» address on the same Wi-Fi, or the judge screen `http://127.0.0.1:8000/stage.html`, which shows a QR code for the judge's own phone.

## 4. Ready test inputs

Type any of these as the goal. Every one is accepted; the agent says how it understood it.

| Goal | What the agent understands |
|---|---|
| `وفّر ٢٠٪ هالشهر` | 20 % saving, turned into a JD bill target from this month's projection |
| `بدي الفاتورة ما تتعدى 25 دينار` | bill under 25 JD (tariff tiers) |
| `بدي أوفّر 10 دنانير` | save 10 JD: target = projected bill minus 10 |
| `خفّف استهلاك المطبخ بالليل` | focus on the kitchen, at night |
| `طفّي الإنارة الزايدة` | focus on lights first |
| `reduce the AC and lights tonight` | English works for the main words: AC and lights, at night |
| `بدي أوفّر بس ما بدي حر` | no number: general saving, comfort limits stressed |

Unexpected inputs (the system must not crash or invent numbers):

| Input | Behaviour |
|---|---|
| `شو الطقس؟` | "this is a question, not a goal": general saving mode |
| `طفّي الثلاجة` | the fridge is forbidden in code (tier T2); it will never be proposed |
| `نزّل الاستهلاك 150%` | impossible percent: ignored, and the agent says so |
| `asdkjh 123` or emoji | no target invented; general saving mode |
| empty text / more than 500 characters | a clear error message, nothing changes |

Other scenarios from «سيناريو آخر…»: heat wave, holiday, sensor fault (fail-safe), unregistered load (anomaly detection), EV charging, current near the limit, unknown 60 W device. «إيقاف طوارئ» (top right) stops the agent and returns every load to normal. The «المبنى (١٠ غرف)» tab runs the same agent on a 10-room building.

Savings report (print to PDF): http://127.0.0.1:8000/api/sites/home/report

## 5. Tests

```bash
python -m pytest -q
```

185 tests: Policy Guard (allowlist, forbidden loads, comfort limits, timeout, emergency stop, fail-safe), bill math, full agent flow, unexpected goal inputs, LLM layer with a fake provider, anomaly detection, forecast, M&V baseline and report.

## 6. AI planner (optional)

Without an API key everything runs on the rule-based planner (works offline).
To let the LLM split the goal into a plan and explain each proposal, copy
`.env.example` to `.env` and set `ANTHROPIC_API_KEY` (never commit `.env`). The monthly spending cap is
`LLM_MONTHLY_BUDGET_USD` (default 5 USD); when it is reached, or the API is down
or late, the agent falls back to the rules by itself. The LLM never switches a
device: the Policy Guard and your approval still decide.

## 7. Real hardware (lab kit)

ESP32 + PZEM-004T meter + PIR, DHT11, LDR, push buttons, 2-channel relay. Firmware in `firmware/wattwise`, one test sketch per part in `firmware/01_…09_`, wiring guide in `docs/wiring.md`. The ESP32 uses the same API as the simulator (`POST /api/readings`, `GET /api/sites/lab/commands`). Mains wiring is done only by an electrician inside a closed box with an RCBO.

### طريقة التجربة بالعربي
1. شغّل `python scripts/run_demo.py --fresh` وافتح لوحة التحكم.
2. اضغط «غيّر الهدف» واكتب هدف، مثلًا «وفّر ٢٠٪ هالشهر»، واضغط «اعتمد الهدف الجديد».
3. اضغط «١ · غرفة النوم فارغة والشباك مفتوح».
4. بعد ثواني بتطلع بطاقة الموافقة. اضغط «موافق» أو «ارفض».
5. شوف سجل القرارات والتوفير المُقاس.

## Layout

| Folder | What |
|---|---|
| `backend/` | FastAPI app, agent loop, Policy Guard, approvals, bill math |
| `simulator/` | digital twin that posts the same data as the ESP32 |
| `frontend/` | dashboard (HTML/JS + Chart.js) and the web backup of the phone page (PWA) |
| `mobile/` | owner's phone app (Flutter), see `mobile/README.md` |
| `config/` | sites, rooms, devices, tariff |
| `firmware/` | ESP32 sketches (Phase B) |
| `docs/` | proposal, "how this works" notes, demo script, data sources, wiring |
| `scripts/` | `run_demo.py` (start everything), `record_demo_video.py` (backup video) |
| `tests/` | Policy Guard, billing, agent flow, unexpected goal inputs, LLM layer (fake provider), anomaly detection, forecast, building, M&V and report (185 tests) |

## API (same for the ESP32 and the simulator)

- `POST /api/readings`: `{site, meter:{power_w, energy_kwh, voltage_v, current_a, freq_hz}, rooms:[{room_id, temp_c, light, occupied, window_open}], estop_pressed}`
- `GET /api/sites/{site}/commands`: relay states, set points, `approval_pending` (buzzer + yellow LED), `alert_buzz` (a warning nobody answered, e.g. the forgotten pump), `estop`
- `POST /api/sites/{site}/command/parse` and `/command/run` `{text}`: plain-Arabic orders (run only after the user confirms)
- `GET|POST /api/sites/{site}/schedules`, `POST /api/sites/{site}/timers`: on/off timers and daily schedules
- `POST /api/sites/{site}/heater/suggest` and `/heater/apply`: smart water-heater schedule
- `POST /api/sites/{site}/pump/suggest` and `/pump/apply`: smart roof-tank pump schedule (`days`, `part`, `max_min`)
- `GET /api/sites/{site}/why` and `/weekly.txt`: bill analysis and the weekly report
- `GET /api/sites/{site}/state`: everything the dashboard and the app show
- `POST /api/sites/{site}/goal`, `/approvals/{id}/approve`, `/approvals/{id}/reject`, `/estop`, `/estop/release`, `/reset`, `/devices/{id}/toggle`, `/devices/{id}/setpoint`

## Honesty notes (what is real and what is not)
- The house is simulated: all its data is synthetic. The door/window contact is simulated (a push button on the real device).
- Savings are counted only after the meter confirms the drop. The 15% is a target, not a result.
- Tariff tiers in `config/tariff.json` still have to be checked against a real, anonymized bill. The CO2 factor (0.516 kg/kWh) is from the IFI dataset published by UNFCCC (`docs/data_sources.md`).
- The ESP32 + PZEM lab kit is not wired yet: the firmware is written and compiled by CI, but no real relay has switched a load so far. Until then every load is in the simulator.
- Without an `ANTHROPIC_API_KEY` the planner is rule-based (the LLM layer is tested with a fake provider).
- AI coding assistants were used to help write this code; every part is documented so the team can explain it.
