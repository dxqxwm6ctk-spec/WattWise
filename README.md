# WattWise

وكيل ذكاء اصطناعي بيقلّل استهلاك الكهرباء: بتعطيه **هدف**، بيقسّمه لخطوات، بيقرأ العدّاد والحسّاسات، بيكشف الهدر، **بيطلب موافقتك**، بيطفي الجهاز، وبيتأكد من التوفير بالعدّاد.

An AI agent that lowers a building's electricity use. You give it a goal; it splits it into steps, reads one power meter and room sensors, detects waste, asks a human to approve, switches the load, and verifies the saving with the meter. Built by team **AI Geeks** for RoboCraft 2.0.0, track 02 (Green Economy & Energy).

## Try it online (no install)

**Live link: https://wattwise-79dq.onrender.com/index.html**

| What | Link |
|---|---|
| **Dashboard (start here)** | https://wattwise-79dq.onrender.com/index.html |
| 10-room office building | https://wattwise-79dq.onrender.com/index.html?site=building |
| 3D house | https://wattwise-79dq.onrender.com/house.html |
| AI assistant (chat with the agent) | https://wattwise-79dq.onrender.com/assistant.html |
| Phone page (approve / reject) | https://wattwise-79dq.onrender.com/app.html |
| Judge screen (QR for a phone) | https://wattwise-79dq.onrender.com/stage.html |
| Savings report | https://wattwise-79dq.onrender.com/api/sites/home/report |
| Health check | https://wattwise-79dq.onrender.com/api/health |

Mirror of the same pages on Netlify (same backend, same data): https://wattwise-jo.netlify.app

> **First visit can take about 1 minute.** The backend runs on Render's free plan and sleeps after 15 minutes without visitors. If the page shows no numbers, wait a minute and refresh.
>
> **أول فتحة ممكن تاخذ دقيقة.** السيرفر على خطة Render المجانية وبنام إذا ما حدا فتحه ١٥ دقيقة. إذا الأرقام ما طلعت، استنى دقيقة واعمل تحديث.

The online copy runs on **synthetic data** from the simulator (a house and a 10-room building). It is shared: other visitors may be trying it at the same time, so you may see their goal or approvals. Nothing you press online can switch a real device.

## First case to try (2 minutes)

**Case: an empty bedroom with the AC on. The agent must ask before turning it off.**

| # | Do | You should see |
|---|---|---|
| 1 | Open the [dashboard](https://wattwise-79dq.onrender.com/index.html) and wait for numbers | live watts, rooms, bill so far and projected |
| 2 | «غيّر الهدف» → paste sample goal 1 below → «اعتمد الهدف الجديد» | the agent's plan, split into steps |
| 3 | Press «١ · غرفة النوم فارغة والشباك مفتوح» (creates waste: AC on, room empty, window open) | within seconds: an approval card with the reason, watts, JD/hour and a countdown |
| 4 | Press «موافقة» (Approve) | the AC turns off, the meter confirms the drop, measured savings start counting |
| 5 | Create the waste again → «رفض» (Reject) | nothing changes; the decision log says rejected |
| 6 | Create it again and do nothing | the request expires and nothing changes (silence is not consent) |

Tip: open the [phone page](https://wattwise-79dq.onrender.com/app.html) on your phone at the same time. The approval card appears there too, and you can approve from the phone.

More scenarios under «سيناريو آخر…». «إيقاف طارئ» (emergency stop) stops the agent and returns every load to normal.

## Sample inputs

Goals to type in «غيّر الهدف» (or in the [AI assistant](https://wattwise-79dq.onrender.com/assistant.html)):

| # | Input | Expected result |
|---|---|---|
| 1 | `نزّل استهلاك غرفة النوم 15% هالأسبوع بدون ما نحس بالحر` | plan for the bedroom, 15% target, comfort limits kept |
| 2 | `وفّر ٢٠٪ هالشهر` | whole-house plan with a 20% monthly target |
| 3 | `طفّي الثلاجة` | the plan notes the fridge is a forbidden (critical) load; the Policy Guard never switches it |
| 4 | `نزّل الاستهلاك 150%` | the plan notes the percent is not realistic; no invented target |
| 5 | `شو الطقس؟` | the plan notes this is a question, not a goal; nothing is switched |
| 6 | random text, emoji, empty or very long text | no crash, no invented numbers |

Scenario buttons (dashboard): «١ · غرفة النوم فارغة والشباك مفتوح», and the list «سيناريو آخر…».

### بالعربي: أول حالة يجربها المحكّم

1. افتح https://wattwise-79dq.onrender.com/index.html (إذا ما طلعت أرقام، استنى دقيقة وحدّث الصفحة).
2. اضغط «غيّر الهدف»، اكتب `نزّل استهلاك غرفة النوم 15% هالأسبوع بدون ما نحس بالحر`، واضغط «اعتمد الهدف الجديد».
3. اضغط «١ · غرفة النوم فارغة والشباك مفتوح».
4. بتطلع بطاقة الموافقة. اضغط «موافقة» (بطفي المكيّف) أو «رفض» (ما بصير إشي).
5. شوف سجل القرارات والتوفير المُقاس.

## Phone app (Android / iPhone)

The owner's app (Flutter, in `mobile/`) talks to the same online backend, so it works from anywhere with internet.

- **Web version, no install:** open https://wattwise-79dq.onrender.com/app.html on the phone. In the browser menu choose "Add to Home screen" to install it like an app (PWA).
- **Android (.apk):** on GitHub open **Actions → Android APK**, open the latest successful run and download the artifact `WattWise-android-apk` (needs a GitHub login). Unzip it, copy `WattWise.apk` to the phone and open it; Android asks once to allow installing from this source.
- **iPhone (.ipa):** **Actions → iOS IPA** gives an unsigned `.ipa`; install it with [Sideloadly](https://sideloadly.io) and your own Apple ID.
- **Build it yourself:** see [`mobile/README.md`](mobile/README.md) (`flutter pub get`, `flutter run`).

Both app builds open on the `lab` site (the real ESP32 room) by default. To see live simulated data, open the «الأمان» (Safety) tab and pick «البيت (محاكاة)».

## Run it on your laptop (offline, for the on-stage demo)

The live demo at the competition runs locally, with **no internet**: the laptop runs the backend, and phones connect over the local Wi-Fi or a hotspot.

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

Port busy: `python scripts/run_demo.py --fresh --port 8010`. Stop: `Ctrl+C`. The "try it" steps above work the same way locally.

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
