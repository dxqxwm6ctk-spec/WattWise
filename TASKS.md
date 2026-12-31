# WattWise tasks

Tick only what is verified working. Deadlines: Phase 1 proposal 30.11, prototype 15.12.

## Phase 0: setup
- [x] Read CLAUDE.md, create this file
- [x] Repo skeleton (backend, simulator, firmware, frontend, docs, tests)
- [x] Backend runs (`uvicorn backend.main:app`), `/api/health` answers
- [ ] Ask the organizers (ieeerasjadara@gmail.com) to confirm AI coding assistants are allowed (draft ready: `docs/outreach/organizers_email_ai_tools.md`, team sends it)

## Phase A: software, no hardware
- [x] SQLite schema (rooms, devices, meter/room readings, approvals, audit log, goals)
- [x] Simulator (digital twin of a 6-room house) posting through the same API as the ESP32
- [x] Scenarios: bedroom empty + window open, heat wave, holiday, sensor fault
- [x] Policy Guard in plain code: allowlist, T2 critical loads, comfort limits, estop, safe mode, fail-safe
- [x] Approval flow: request, approve, reject, timeout = no action
- [x] Audit log shown in the UI
- [x] Rule-based planner (waste = load on in an empty room), with Arabic explanation and numbers
- [x] Goal input: the agent splits it into 7 steps and shows their live status
- [x] Verification with the meter after each action; measured step becomes the load signature (NILM-lite)
- [x] Teach mode: the AI learns a room's appliances from watt steps + power factor, asks in Arabic chat, saves fingerprints only after the user's yes (rules + optional LLM reading of replies); recognises them afterwards (`backend/nilm.py`, `backend/teach.py`)
- [x] Unknown-device alert (no saved fingerprint) with a question to label it; fridge cycling and relay switches are not flagged; simulator: PZEM on one room's breaker, synthetic unlabeled devices, "stranger device" scenario
- [x] "جاري التعرّف على البصمة…" card while the meter changes, then the result (dashboard, 3D house, phone page, Flutter home)
- [ ] AI (LLM) names an unknown device from its fingerprint (phone charger, laptop, washer...), rules only as fallback: code + tests with a fake model done; not yet tried with the real API key
- [ ] Claude key on Render only (`ANTHROPIC_API_KEY`), checked at `/api/ai/status`, hourly call cap + Console spend limit: code + tests done; waiting for the real key (`docs/deploy/claude_key_ar.md`)
- [x] Measured savings (kWh, JOD) from verified actions only; baseline line = actual + verified held-off loads
- [x] Add-device flow: measure a new device's signature on the main meter
- [x] Dashboard (plain HTML/JS + Chart.js) implementing the "WattWise Home" design
- [x] Web approval page (PWA, works offline on the local network) as backup for the Flutter app
- [x] Tests: Policy Guard, bill math, end-to-end agent flow, LLM layer, anomaly detection, forecast, 10-room building, M&V and report, schedules and commands, offline mode, savings counter, warnings, smart plugs, teach mode, EV charging, schedules (171 passing)
- [x] Flutter phone app with the 4 screens from the design (home, devices, bill, safety), same API (tested as a web build against the simulator)
- [x] Flutter app: live animated device cards (fan spins, lamp glows, heater waves), "running now" strip, counting watts (tested as a web build against the simulator)
- [ ] Run the Flutter app on a real Android phone on the local Wi-Fi
- [x] LLM planner + explainer with tool use, spending cap, provider abstraction, rule-based fallback (tested with a fake provider; 38 tests passing)
- [ ] Try the LLM planner with a real API key (team puts the key in `.env`)
- [x] Open-Meteo weather tool (optional when offline; offline path verified, online call not reachable from the dev sandbox)
- [x] Anomaly detection: residual (meter minus known signatures) learned per hour and occupancy with running mean/std; alert-only; simulator scenario "unknown_load"
- [x] Short-horizon load forecast (now + hourly profile blend, accuracy measured against the meter every hour; weather not used yet)
- [ ] Lab-mode page polish (the design's "WattWise.dc.html")
- [x] Simulator: 10-room office building as a third site (`--site building`), config only, same agent code
- [x] New design: goal in plain words -> plan with T0/T1 tags, approval card shows the gentler alternative
- [x] Rule-based goal reading (`backend/goal.py`): percent, bill, rooms, device kinds, period, comfort; the plan differs per goal and the named rooms/kinds are handled first; "15%" no longer read as 15 JD
- [x] Power factor in the load signature (`backend/nilm.py`): meter `pf`, step PF learned at verification and in add-device, (P, Q) matching; simulator sends a synthetic PF; dashboard shows PF
- [x] Typed/spoken commands (rule-based Arabic parsing), each action checked by the Policy Guard, runs only after confirm (mic via the browser in the web pages)
- [x] Timers and daily on/off schedules run in the backend, checked when saved and again when they fire; smart water-heater schedule suggestion (max 3 h window)
- [x] "Why is my bill like this?" analysis and a weekly text report to download
- [x] Same features in the phone web page and the Flutter app (new Schedules tab); AC set temperature removed from the UI (on/off only)
- [x] Schedule screen split into Home / Building / Lab, devices grouped by room, per-device control, weekday schedules, review-and-confirm before saving (web dashboard + phone page verified; Flutter checked by the CI build)
- [x] Lab schedules and timers run on the server with no meter (PZEM) and in Jordan time on Render; quick timers: run for / off after / on after / off for, any minutes (1 to 720); user-set "room empty for N minutes" before we notify (web + phone page verified locally; Flutter passes `flutter analyze`)
- [ ] Schedules survive Render restarts: copied to a Supabase table and restored on start (`backend/backup.py`, `tests/test_backup.py` passing); tick after the live restart check on Render
- [x] Interactive 3D house page (`house.html`, three.js bundled offline): realistic rooms, furniture, lighting and day/night, animated devices, energy flow, click-to-zoom, approval card, NILM step recognition, guided "how it works" tour that drives the real system; phone mockup on the dashboard moved behind a "معاينة الموبايل" button
- [x] Home EV charger (simulated 7.4 kW): session recognised by its meter step, measured kWh, start/end notifications, smart-charging proposal (evening peak, approval, resume timer), excluded from savings
- [x] Assistant chat as the app's first page (and `assistant.html` on the website): ready-made questions, multi-turn follow-ups ("طفّيه"), plans that wait for "نعم" and are re-checked by the Policy Guard, the agent's approvals and warnings shown as its messages, mic on both, with a Claude key, Claude answers every message as an agent with tools (read home/bill/savings/schedules/alerts, prepare plans, set the goal, attach the report), rules as the offline fallback (`tests/test_chat.py`; Flutter passes `flutter analyze` and `flutter test`)
- [ ] Show the interactive house inside the Flutter app (WebView or native)
- [x] Judge screen `stage.html`: goal by voice/typing, live plan steps, QR that opens the approval page on the judge's phone (phone buzzes and jumps to the card), live savings counter
- [x] Offline mode: internet check every 10 s, red banner with what keeps working locally, LLM and weather step aside, rehearsal switch labelled "simulated"; full flow verified with the internet blocked
- [x] Goal in percent ("وفّر ٢٠٪") becomes a bill target from this month's projection (was misread as 20 JD)
- [x] Savings counter: today's measured JOD / kWh / kg CO2 + "if 1000 Jordanian homes" projection, clearly labelled (12 new tests)
- [x] Agent warnings (tier 0): danger near the current limit (10 A PZEM/relay in the lab, simulated 25 A breaker in the house), high power, 80 % / 95 % of the cheaper tariff tier with the expected crossing day, device left on too long, unknown device (from anomaly detection), readings lost. Shown on the dashboard (+ browser notification on localhost) and as local notifications in the Flutter app; "طفّيه؟" only creates an approval request. Tests in `tests/test_alerts.py`
- [ ] Try the Flutter notifications on a real Android phone and on the sideloaded iPhone build
- [x] WiFi smart plugs added by the user (no electrician): drivers for Shelly, TP-Link Tapo/Kasa, Tuya/Smart Life, Sonoff (Tasmota or DIY) and a simulated plug; LAN scan; 3-step "add smart plug" wizard in the phone web page (dashboard opens it); per-plug watts feed the load signature and verification; Policy Guard blocks offline plugs and loads above the plug rating; high-power / heater warning (contactor stays recommended) + tests
- [ ] Smart plug wizard in the Flutter app: written (`add_plug_wizard.dart`), not compiled here yet (`flutter analyze`)
- [ ] Try one real smart plug (Shelly or Tuya) on the local Wi-Fi
- [ ] Voice input inside the Flutter app (needs a speech package; the web pages already have the mic)

## New look (redesign, branch `redesign/dashboard-new-look`)
- [x] Phase 1: dashboard in the app palette: side menu, approval card as the hero (countdown ring), 3 key numbers, goal + 7-step line, rooms with switches, savings chart, phone layout with menu button (checked in Chrome at 1440 px and 390 px against the simulator; approve flow verified)
- [x] Phase 2: judges' stage screen (4-panel story, dark stage mode), approval outcome states (pending / verified / rejected / expired / blocked), loading and server-lost states, emergency-stop restart without switching anything (`/estop/release` + test), phone page in the app palette with the approval card first (checked in Chrome 1920 px, 1440 px, 390 px)
- [x] Phase 3: smart water pump: roof room + 750 W pump in the home simulator, planner (water days + part of day -> one window per day, capped by max run time, weekly kWh/JD estimated), Policy Guard caps a pump window at 1 hour, "forgot the pump?" warning (usual time learned from past runs) on the dashboard and phone with a live timer, `alert_buzz` for the device buzzer (firmware beeps), "أطفئها؟" only asks, scenario «نسيان مضخة الخزان شغّالة», 14 tests in `tests/test_pump.py`
- [ ] Try the pump warning buzzer on the real ESP32 (the lab has no pump; the field is sent to whichever device polls the site)
- [x] Phase 4: 3D house: add-device panel (12 types incl. water pump, own name, room; learn the step from the meter or open the smart-plug wizard; access approval / manual / protected; pump warning time), new device appears at once with its power line; roof deck with tank + pump (water rises in the pipe, tank fills, running timer); page in the app palette with an emergency stop; 6 tests in `tests/test_add_device.py` (checked in Chrome, home / building / lab)
- [x] Phase 5: printable savings report in the new look (A4 print rules, measured saving first, honest data badge, CO₂ source), final check of all pages (no console errors) — 206 tests pass

## Bill photo analysis
- [x] Bill photo -> Claude vision reads kWh, period, tiers, amount (structured JSON); code checks it against the tariff and the meter; photo never stored (tests with a fake model)
- [x] Manual entry fallback (kWh, days, JOD) when there is no key, no internet, or the budget is spent
- [x] Web dashboard + phone page (upload/camera) and Flutter app (camera/gallery, `image_picker`)
- [x] "ليش الفاتورة هيك؟" compares with the last bill
- [ ] Try it with a real key on a real (anonymized) bill photo

## Data to fill (team)
- [ ] Verify tariff tiers in `config/tariff.json` against a real, anonymized bill
- [x] CO2 grid emission factor for Jordan: 0.516 kg/kWh, IFI dataset v2.0 (UNFCCC), in `config/tariff.json`
- [ ] One week of real measurements for the problem statement

## Phase 2 submission (due 15.12, 23:59 Amman)
- [x] Read the Phase 2 guide; requirements and gap list in project files `phase2/requirements_ar.md`
- [x] README in the shape the guide asks for: requirements, run steps, ready test inputs, recommended first case
- [x] Unexpected goal inputs: no invented bill targets, honest notes on the dashboard (`tests/test_goal_inputs.py`)
- [x] Simulator meter start scales with the day of the month (projected bill looked like 390 JD early in the month)
- [x] Technical description, 2 pages (`docs/phase2/technical_description_ar.pdf`), team AI Geeks
- [x] Data source statement (`docs/phase2/data_statement_ar.md`)
- [x] Video script (kept outside the repo, in the team project files)
- [ ] Make `main` the default branch on GitHub (team: Settings > General > Default branch)
- [ ] Put an API key on Render so the LLM planner runs for real
- [ ] A team member who did not build it runs it from the README only
- [ ] Record the video (under 10 minutes) and upload it
- [ ] Fill the submission form (leader email + access code)

## Phase B: hardware at low voltage (when the kit arrives)
- [x] Blink LED, then PIR, DHT11, LDR, buttons, buzzer, LCD (verified on the bench)
- [x] Relay test (active-LOW); with mains by the electrician, socket 1 switched a lamp
- [ ] PZEM-004T: first unit burned (mains on the CT screws), second gives no UART answer and is being replaced
- [x] Add a device to the lab live (e.g. a phone charger): watts from its label while the PZEM is out (marked as an estimate, no relay: watch only); drawn with its power line in the 3D and plan views; web + phone page + Flutter (`flutter analyze` clean, checked in a web build)
- [x] Relay socket check (`backend/swap.py`): when a relay switches and the step does not match its device (charger in the fan's socket), ask "new device?" with the fingerprint guess (rules or AI) and move the relay to it; verified with the simulator playing the lab (`--site lab --socket fan=charger`), 6 tests
- [ ] Socket check on the real lab: needs the PZEM reading
- [ ] Final firmware: POST readings, poll commands (written in `firmware/wattwise`, plus test sketches 01-09 and `docs/wiring.md`; compiled by CI only, not yet on a board)

## Phase C: mains (electrician only)
- [ ] Electrician wires the 220 V side in a closed box with the RCBO
- [ ] Wiring checked by the electrician / supervisor before first power-up

## Phase D: proof and story
- [x] M&V baseline model (Ridge on hour, occupancy, temperature; ASHRAE G14 checks; refuses to report when data or model is not good enough) + tests
- [x] Savings report: `/api/sites/{site}/report` (HTML, print to PDF); sample from the simulator in project files
- [ ] "How this works" notes for every part (`docs/explain/`)
- [ ] Phase 1 proposal text (Arabic) in `docs/proposal/` (draft written; placeholders for bill, measurement, team still open)
- [x] Demo script and backup plan (`docs/demo/demo_script_ar.md`), one-command launcher (`scripts/run_demo.py`), fonts vendored for offline, recorded backup video and pre-generated report in project files
- [ ] Team rehearses the demo twice and times it
- [x] Optional online copy: `render.yaml` (Render Blueprint) + `scripts/cloud_start.py` (backend on `$PORT` + simulators)
- [x] Online copy deployed on Render, connected to GitHub: every push to main redeploys it by itself (no laptop needed)
- [x] Flutter app uses the Render server by default; the laptop on the Wi-Fi is only the offline fallback
- [x] Supabase backup of the user's data on the online copy (`backend/backup.py`, table `wattwise_backup` created with RLS); 6 tests with a fake Supabase
- [x] Phone app schedule: after "راجع الجدول" the review card with "أكّد واحفظ" was below the screen (hidden behind the bottom bar); it now scrolls into view, and after saving the list scrolls into view. Checked in a Flutter web build with Playwright (preview -> confirm -> saved)
- [x] Supabase backup live on Render: keys added, PR #47 merged; verified in the lab on 14.12: lamp turned off, Render restarted, lamp stayed off and the audit log came back (this was the "lamp turns itself back on" bug: Render wiped the SQLite file on restart)
- [x] Supabase keep-alive GitHub Action (daily): merged to main, 2 repo secrets added, first manual run on 14.12 succeeded ("Supabase answered")
- [x] Chat: the + button sends a bill (camera, gallery, PDF) and WattWise answers with its analysis (before, + only started a new chat). Tested with a fake model, in the Flutter widget tests and in a browser
- [ ] Chat bill reading checked with a real bill on the live server and on the phone
- [x] App: button in the header shows the server in use (online / local) and changes it; the choice is saved and never switched silently. Flutter tests
- [ ] Finding the laptop by itself on a real Wi-Fi with an iPhone
