# Glovechestra — build plan

One step at a time. Each step ends with: the acceptance check passing, a commit (when the user asks),
and `docs/explained/NN-<name>.md` walked through with the user. Weeks match the team timeline
(exam 11 Feb 2027, submit by 8 Feb).

| # | Step | Owner | Week | Done when |
| --- | --- | --- | --- | --- |
| 01 | Repo skeleton, `.gitignore`, `.example` config files, README with how to run | Elia | W1 | repo builds nothing yet but the layout matches SPEC §10 |
| 02 | Docker stack: Mosquitto, InfluxDB, Grafana with provisioned datasource | Matteo | W1 | `docker compose up` → Grafana sees InfluxDB |
| 03 | MQTT contract as code: `backend/common/contract.py` (topics, payload schemas, validation) + `tools/fake_glove.py` | Elia | W1 | fake glove publishes valid events; tests validate payloads |
| 04 | Firmware base: ESP-IDF project, Wi-Fi, config struct + NVS, `config` task, status with last will | Elia | W2 | device online/offline visible in MQTT; `config/set` changes a value and `config/state` echoes it |
| 05 | Firmware sensing: I2C driver for 2× MPU-6050, flex ADCs, `imu_sampler` at 100 Hz with timer + ring buffer, jitter measurement | Elia | W2 | jitter and sample rate printed; no lost frames at 100 Hz |
| 06 | Data proxy: HTTP + CoAP servers, MQTT subscriber, InfluxDB writer, `telemetry_stats` | Elia | W3 | fake glove data lands in all measurements |
| 07 | Firmware telemetry: CoAP and HTTP clients, switch at runtime, `monitor` task, `/metrics` | Elia | W3 | Grafana shows device metrics; switching protocol works live |
| 08 | First Grafana dashboard | Matteo | W3 | **milestone: ESP32 event visible in Grafana** |
| 09 | Contacts: `contact_scanner` (debounce, tap, double tap, slide) as a pure state machine + tests | Elia | W4 | unit tests pass; taps detected on hardware |
| 10 | Clutch + modes state machine, flex calibration, `haptics` task with buzz patterns | Elia | W4 | arm/disarm and mode switch work with buzz feedback |
| 11 | Collect mode: labelled windows to `/samples`; web app Calibrate + Record pages | Elia | W5 | a guided recording session fills `imu_raw` |
| 12 | Training pipeline: load from InfluxDB, features, tree + forest, leave-one-person-out, confusion matrix | Elia | W6 | report-ready figures generated |
| 13 | Model export to C + on-device inference in `recognizer`, `inference_us` metric | Elia | W6 | **milestone: gestures recognized on the device** |
| 14 | Desktop agent: mapping, allow-listed shortcuts, ack, `command_exec` latency | Elia | W7 | glove gesture presses a key on the PC; latency logged |
| 15 | Web app: Train, Map, Live pages | Elia | W7 | mapping edited in the browser changes agent behaviour live |
| 16 | Forecasting: baselines, ARIMA, RF on lags; MAE/MSE; writes `forecast` | Matteo | W7 | **milestone: demo works end to end** |
| 17 | Full Grafana dashboards (all panels in SPEC §6), exported as JSON in `infra/grafana/` | Matteo | W6–W7 | dashboards load from provisioning on a fresh stack |
| 18 | Evaluation scripts in `analysis/eval/` (SPEC §9) | both | W8 | each experiment produces a figure + table |
| 19 | README final pass, zip script, demo checklist | both | W9–W10 | fresh clone → running demo by following the README |

## Notes for each step

- Before coding a step, restate in two lines what it will do and which files it touches; wait for "go".
- Prefer the simplest thing that meets the spec; extensions (BLE keyboard, TFLite Micro, WoT Thing,
  adaptive sampling) only after step 17, and only if the user asks.
- If hardware is not ready for a step, build against `tools/fake_glove.py` and mark what still needs a
  hardware test.
