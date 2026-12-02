# Glovechestra — specification

## 1. What the system does

A glove with sensors, wired to an ESP32 on the forearm, recognizes gestures on the device and sends
them to a PC, where a desktop agent presses the mapped keyboard shortcuts. No cursor: control is
keyboard-level (window switching, arrows, Enter, Esc, scrolling, media keys).

Demo: put on the glove, arm it with a fist, then switch windows, scroll a page and run a slideshow
with gestures only, while Grafana shows the events live.

Mandatory pipeline (course rule): edge processing on the ESP32 with FreeRTOS → MQTT + HTTP/CoAP →
InfluxDB → Grafana → forecasting evaluated with MAE/MSE.

## 2. Architecture

1. Glove + forearm unit (sensors, vibration motor, LiPo).
2. ESP32 firmware: sampling, recognition, clutch and modes, MQTT events, CoAP/HTTP telemetry.
3. Mosquitto broker (laptop, Docker).
4. Data proxy (Python): CoAP + HTTP servers and an MQTT subscriber; writes everything to InfluxDB.
5. InfluxDB 2.x (Docker).
6. Desktop agent (Python): gesture event → mapped shortcut → key press (pynput) → ack.
7. Web app (FastAPI + plain HTML/JS): calibrate, record, train, map, live view.
8. Analysis (Python): model training + C export; forecasting.
9. Grafana (Docker) on InfluxDB.

## 3. Hardware and pin map (ESP32 DevKitC / WROOM-32)

| Function | Part | Pins | Notes |
| --- | --- | --- | --- |
| Hand IMU | MPU-6050 @ 0x68 | SDA 21, SCL 22 | 4.7 kΩ pull-ups |
| Forearm IMU | MPU-6050 @ 0x69 (AD0 high) | SDA 21, SCL 22 | same bus |
| Flex: thumb, index, middle, ring | 2.2" flex + divider | GPIO 34, 35, 36, 39 | ADC1 only (ADC2 fails with Wi-Fi) |
| Battery level | 100 k / 100 k divider | GPIO 33 | ADC1 |
| Contact: thumb pad | conductive fabric | GND | common contact |
| Contact: index tip, middle tip | conductive fabric | GPIO 13, 14 | input, internal pull-up, LOW = touch |
| Contact: index slider, 3 pads | conductive fabric | GPIO 27, 32, 15 | same; slide = pad order in time |
| Vibration motor | 3 V coin motor, 2N2222A, 1N4148 | GPIO 25 (LEDC PWM) | 1 kΩ base resistor |
| Status LED | onboard | GPIO 2 | |

Power: LiPo 1000 mAh → TP4056 (protected) → slide switch → MT3608 boost set to 5.0 V → ESP32 5V pin.

## 4. Gestures and interaction

| Family | Gesture | Sensor | Recognition |
| --- | --- | --- | --- |
| Hand shape | fist held 0.5 s = **clutch** (arm/disarm) | flex | thresholds on calibrated % |
| Hand shape | open hand, point, V sign = **mode switch** | flex | thresholds / small tree |
| Swipe | left, right, up, down | hand IMU | classifier |
| Wrist | rotate (knob), flick up/down | hand − forearm IMU | classifier |
| Contact | thumb→index tap, double tap | pads | debounce + timing |
| Contact | thumb→middle tap | pads | debounce + timing |
| Contact | thumb slides along index | 3 pads | pad order + timing |

- Clutch: armed after a 0.5 s fist (1 buzz); disarms after `idle_disarm_s` (default 10 s) or another
  fist (2 buzzes). When disarmed, no gesture events are published.
- Modes: Navigate, Media, Present (each with its own buzz pattern). Mode is part of every event.
- Mapping gesture × mode → shortcut lives in the web app / agent, not in firmware.
- Gesture names in events (source of truth: `backend/common/contract.py`):
  - trained (IMU classifier): `swipe_left`, `swipe_right`, `swipe_up`, `swipe_down`, `rotate_cw`,
    `rotate_ccw`, `flick_up`, `flick_down`; recording also uses `none`.
  - contact rules: `tap_index`, `double_tap_index`, `tap_middle`, `slide_forward`, `slide_back`.
  - mode names: `navigate`, `media`, `present`. The fist is not a gesture event: it goes to `event/clutch`.

## 5. Firmware

### Tasks

| Task | Prio | Core | Rate | Does | Talks via |
| --- | --- | --- | --- | --- | --- |
| `imu_sampler` | 6 | 1 | 100 Hz, hardware timer | reads both IMUs + flex ADCs | ring buffer + task notify to `recognizer` |
| `contact_scanner` | 5 | 1 | 200 Hz | debounce pads, detect tap / double tap / slide | gesture queue |
| `recognizer` | 4 | 1 | per motion trigger (window 600 ms, 100 ms of it before the trigger) | features → classifier; hand-shape thresholds; clutch + mode state machine | gesture queue, event group bit ARMED |
| `comm` | 3 | 0 | event-driven | MQTT pub/sub, CoAP/HTTP telemetry | gesture queue, telemetry queue |
| `config` | 2 | 0 | on message | applies parameters | mutex on shared config struct |
| `haptics` | 2 | 0 | on request | buzz patterns | command queue |
| `monitor` | 1 | 0 | 1 Hz | battery, heap, RSSI, sampling jitter, inference time | telemetry queue |

The report must justify the number of tasks and each communication mechanism; keep a short comment at
each task's creation saying why it exists and why it uses that mechanism.

Device modes: `collect` (streams labelled raw windows for training) and `infer` (events + statistics only).

### MQTT (QoS 1 for events and config; status retained with last will)

| Topic | Dir | Payload |
| --- | --- | --- |
| `gc/<id>/event/gesture` | dev → | `{"gesture":"swipe_left","conf":0.93,"mode":"navigate","seq":41,"ts":123456}` |
| `gc/<id>/event/clutch` | dev → | `{"armed":true,"ts":...}` |
| `gc/<id>/status` | dev →, retained | `{"online":true,"fw":"0.1.0","mode":"infer"}`; last will `{"online":false}` |
| `gc/<id>/config/set` | → dev | any subset of the parameters below |
| `gc/<id>/config/state` | dev →, retained | all current parameters |
| `gc/<id>/cmd` | → dev | `{"cmd":"calibrate","step":"open"}`, `{"cmd":"record","label":"swipe_left","on":true,"person":"elia","session":"elia-20261202-153012-07"}`, `{"cmd":"mode","value":"collect"}` |
| `gc/<id>/calibration` | dev → | `{"step":"open","ok":true,"values":[1510,1622,1480,1705]}`, the result of a calibrate cmd |
| `gc/<id>/ack` | agent → | `{"seq":41,"t_agent":...}` (device computes round-trip latency) |

Calibrate steps: `open`, `fist`, `pads`, `still` (hand at rest, for IMU offsets). Every payload is
validated by `backend/common/contract.py`; unknown fields are rejected.

- Calibration: the glove measures each step itself (about 1 s of readings), stores it in NVS and
  publishes the result on `calibration` (not retained, so a page opened later never sees a stale
  result). `values` per step:
  - `open`: the 4 flex counts with the hand open, which become `flex_min`;
  - `fist`: the 4 counts with a fist, which become `flex_max`;
  - `still`: 6 gyro offsets in °/s (hand x, y, z, then forearm x, y, z);
  - `pads`: 1 or 0 for each pad touched within 10 s (index tip, middle tip, slider 1–3).

  `ok` is false when the hand moved during the step, a fist reads too close to the open hand, or a pad
  was not touched. After `open` and `fist` the glove also republishes `config/state`. "min" and
  "max" mean open and fist, not the smaller and larger number: a sensor can read lower when bent.
- Recording: the web app names each session (`<person>-<date>-<time>-<n>`, unique across reboots)
  and sends it in the record cmd; the glove copies it into `/samples`.

`ts` is milliseconds since boot (`esp_timer_get_time()/1000`); the device keeps `seq` → send time to compute RTT on ack.

### Telemetry (same JSON over CoAP or HTTP, chosen by `telemetry_protocol`)

- `POST /samples`: `{"device":"<id>","label":"swipe_left","session":"elia-20261202-153012-07","person":"elia","rate_hz":100,"frames":[[ax,ay,az,gx,gy,gz, ax2,ay2,az2,gx2,gy2,gz2, f1,f2,f3,f4], ...]}`
  - units: acceleration in g, angular rate in °/s (both IMUs), flex as raw 12-bit ADC counts.
  - one recording = one session: a single repetition of a gesture (~1.5 s after a countdown), or a
    longer stretch of `none` activity.
  - while recording, the glove posts every `rate_hz` frames (1 s), and the rest when the recording
    stops.
- `POST /metrics`: `{"device":"<id>","inference_us":..., "jitter_us":..., "heap":..., "rssi":..., "battery_v":...}`
- Proxy: HTTP on port 8080, CoAP on UDP 5683.

### Runtime parameters

`sampling_rate_hz` (25/50/100), `window_ms`, `pre_trigger_ms`, `trigger_dps`, `cooldown_ms`,
`confidence_thr`, `clutch_hold_ms`,
`idle_disarm_s`, `telemetry_protocol` (`http`|`coap`), `telemetry_period_s`, `mode` (`collect`|`infer`),
`flex_min[4]`, `flex_max[4]`. Persist calibration in NVS.

## 6. Backend

- `infra/docker-compose.yml`: Mosquitto (1883), InfluxDB 2.x (8086, bucket `glovechestra`), Grafana (3000, provisioned datasource + dashboards from `infra/grafana/`).
- Proxy: logs protocol and payload size per message into `telemetry_stats`.
  - Point times are set by the proxy on arrival (the device only knows ms since boot); `/samples`
    frames are spaced back from the arrival time by 1/`rate_hz`. A chunk of the same session always
    starts after the previous chunk's last frame, so uneven network delays can't interleave them.
  - `wire_bytes` is the application-layer request size: for HTTP the request line + headers + body,
    for CoAP the header + token + options + payload, summed over blocks (block-wise transfer, 1024 B
    blocks). TCP/UDP/IP headers are not counted.
  - On Windows aiocoap can't bind `0.0.0.0`, so CoAP binds `127.0.0.1` and the LAN address.

### InfluxDB measurements

| Measurement | Tags | Fields | Written by |
| --- | --- | --- | --- |
| `imu_raw` | device, label, session, person | hand_ax..hand_gz, arm_ax..arm_gz, flex1–flex4 (all float) | proxy |
| `gesture_event` | device, gesture, mode | conf, seq | proxy |
| `clutch_event` | device | armed | proxy |
| `device_status` | device | online, fw, mode | proxy |
| `command_exec` | device, command | seq, latency_ms | agent |
| `sys_metrics` | device | inference_us, jitter_us, heap, rssi, battery_v | proxy |
| `telemetry_stats` | device, protocol, endpoint | payload_bytes, wire_bytes; rtt_ms (measured on the device, step 07) | proxy |
| `forecast` | target, model | predicted, actual | forecasting |

Float fields are always written as floats: InfluxDB fixes a field's type on first write, and JSON
sends `1` for `1.0`.

- Desktop agent: subscribes to `gc/+/event/gesture`, looks up mapping (`mapping.json`, pushed by the
  web app), presses keys with pynput from an **allow-list** of shortcuts only, publishes ack, writes
  `command_exec`.
  - The mapping names commands from `backend/agent/shortcuts.py` (e.g. `next_window`, `play_pause`),
    never raw keys. The default is `backend/agent/mapping.default.json`; the live `mapping.json` is
    git-ignored and reloaded when it changes; an invalid file keeps the previous mapping.
  - Ack only for gestures that pressed a command. Duplicates (same device + `seq`, possible with QoS 1)
    are pressed once; a device's `seq` memory resets when its status goes online (reboot restarts `seq`).
  - `command_exec.latency_ms` is the agent's own stage (message received → keys pressed); the full
    round trip is measured on the device from `seq` → ack.
  - Mosquitto must run with `set_tcp_nodelay true`: without it, the event → ack round trip measured
    42 ms median on localhost instead of 1 ms (Nagle's algorithm + delayed ACKs).
- Web app pages: Calibrate (sends each calibrate step and shows the glove's `calibration` result),
  Record (guided countdown sessions in shuffled order, device in `collect` mode), Train (runs training, shows accuracy and
  confusion matrix, exports model header), Map (gesture × mode → shortcut table), Live (current gesture,
  mode, armed state, Grafana panels embedded).
- Grafana panels: gesture timeline, count per gesture, mode and armed state, end-to-end latency,
  inference time and jitter, battery, HTTP vs CoAP size and RTT, forecast vs actual.

## 7. Recognition model

- Classes: swipes (4), wrist rotate, flick up/down, plus `none` (typing, drinking, scratching…).
- Windows are **motion-triggered** (changed from 1 s sliding windows, which reported a swipe 0.5–1.5 s
  late): when the hand gyro magnitude reaches `trigger_dps`, one window of `window_ms` is taken,
  starting `pre_trigger_ms` before the crossing, and classified once; triggers are ignored until the
  window ends plus `cooldown_ms`. `analysis/segment.py` is the reference implementation; the firmware
  port must give the same windows on the same input.
- Training examples: the first triggered window of each gesture recording, and every triggered window
  of a `none` recording. Gesture recordings with no trigger are dropped and counted.
- Features per window and IMU: mean, std, min, max, energy, peak-to-peak per axis; axis correlations;
  hand minus forearm.
- Models: decision tree and random forest (scikit-learn), leave-one-person-out validation.
- Export to C (emlearn or micromlgen, or a small custom exporter) → `firmware/components/model/model.h`;
  must fit in a few tens of KB; measure inference time on device.
- Optional: 1D-CNN with TensorFlow Lite Micro, compared on accuracy, time and memory.

## 8. Forecasting (owner: Matteo)

- Target A: gestures per 1-minute bin → next N bins. Target B: battery voltage → time until empty.
- Models: naive and moving-average baselines, ARIMA (statsmodels), random forest on lags.
- Metrics: MAE and MSE on the held-out end of each series; results written to `forecast`.

## 9. Evaluation (feeds the report's Results)

Recognition accuracy (+F1, confusion matrix, leave-one-person-out); with vs without calibration;
false activations per minute over 10 min of desk work, with vs without clutch; end-to-end latency
(median, p95, by stage); on-device cost (inference µs, jitter, RAM/flash); HTTP vs CoAP (bytes, RTT,
loss); sampling 25/50/100 Hz × two window lengths (accuracy vs latency vs battery); forecasting MAE/MSE vs
baseline. Each has a script in `analysis/eval/` that reads InfluxDB and writes figures for the report.

## 10. Repo layout

```
glovechestra/
  firmware/            ESP-IDF project (main/, components/: imu, flex, contacts, recognizer, comm, haptics, model)
  backend/proxy/       CoAP + HTTP + MQTT → InfluxDB
  backend/agent/       desktop agent
  backend/webapp/      FastAPI + static frontend
  analysis/            training, C export, forecasting, eval/
  infra/               docker-compose.yml, grafana/ provisioning
  tools/fake_glove.py  simulates the device without hardware
  docs/explained/      step-by-step explanations for the team
  data/                recorded datasets (git-ignored if large)
  report/              IEEE LaTeX source
```
