# Glovechestra

A sensorized glove wired to an ESP32 on the forearm. The ESP32 recognizes hand gestures on the device
and sends them over MQTT to a PC, where a desktop agent presses the mapped keyboard shortcut. There is
no cursor: control is keyboard-level (window switching, arrows, Enter, Esc, scrolling, media keys).

University of Bologna, Internet of Things 2025/26. Team: Elia Friberg, Matteo Raggi.

```
glove + ESP32 ──MQTT──▶ Mosquitto ──▶ desktop agent ──▶ key press
   (FreeRTOS)  ──CoAP/HTTP──▶ data proxy ──▶ InfluxDB ──▶ Grafana, forecasting, web app
```

- What we build: [SPEC.md](SPEC.md)
- In what order: [PLAN.md](PLAN.md)
- Step-by-step explanations: [docs/explained/](docs/explained/)

## Repository layout

| Folder | Contents |
| --- | --- |
| `firmware/` | ESP-IDF project (C, FreeRTOS) |
| `backend/common/` | MQTT contract as code, shared by all services |
| `backend/proxy/` | CoAP + HTTP + MQTT → InfluxDB |
| `backend/agent/` | desktop agent |
| `backend/webapp/` | FastAPI + static frontend |
| `analysis/` | training, C export, forecasting, `eval/` |
| `infra/` | `docker-compose.yml`, Grafana provisioning |
| `tools/` | `fake_glove.py`, simulates the device without hardware |
| `docs/explained/` | one explanation per build step |
| `data/` | recorded datasets (git-ignored) |
| `report/` | IEEE LaTeX source |

## How to run

Filled in as the build steps land.

### Requirements

- Docker with Docker Compose
- Python 3.11
- ESP-IDF v5.x (for the firmware)

### Configuration

1. Copy `.env.example` to `.env` and set the passwords and the InfluxDB token.
2. Copy `firmware/sdkconfig.defaults.local.example` to `firmware/sdkconfig.defaults.local` and set the
   Wi-Fi network and the laptop's IP address.

Both copies are git-ignored; never commit them.

### Python environment

From the repo root:

```bash
python -m venv .venv
.venv/Scripts/activate        # Windows (Git Bash); on Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
```

### Fake glove (no hardware needed)

Publishes the same MQTT traffic as the ESP32 (status, config, clutch and gesture events) and answers
`config/set`, `cmd` and `ack`. Needs a running broker (see Backend stack).

```bash
python -m tools.fake_glove --host localhost --device glove01 --interval 1 --per-arm 5
```

`--count N` stops after N gestures, `--duration S` after S seconds; `--seed` makes the gesture
sequence repeatable. It also posts `/metrics` (and `/samples` while recording in `collect` mode) to the
proxy over HTTP or CoAP, following `telemetry_protocol` in its config; `--no-telemetry` turns that off.
Recorded frames have the shapes of `analysis/synthetic.py`, so a session recorded with the fake glove
can be trained on, and calibrate steps get made-up results.

### Data proxy

Receives telemetry over HTTP (8080) and CoAP (UDP 5683), listens to `gc/#` on MQTT, and writes it all
to InfluxDB. Needs the broker and InfluxDB running and the InfluxDB settings in `.env`.

```bash
python -m backend.proxy
```

Switch the glove between HTTP and CoAP live by publishing `{"telemetry_protocol":"coap"}` to
`gc/glove01/config/set`.

### Desktop agent

Turns gesture events into key presses on this PC, acks them, and logs `command_exec` to InfluxDB
(skipped if `INFLUXDB_TOKEN` is not set).

```bash
python -m backend.agent --dry-run   # prints the keys instead of pressing them
python -m backend.agent             # presses for real
```

Use `--dry-run` with the fake glove: its random gestures would otherwise Alt+Tab your desktop. The
mapping is in `backend/agent/mapping.json` (created from `mapping.default.json` on first start) and is
reloaded when the file changes. Only commands listed in `backend/agent/shortcuts.py` are allowed.

### Web app

Pages for everything around the glove. Needs the broker; recording also needs the proxy and InfluxDB,
which store what the glove posts.

```bash
python -m backend.webapp      # then open http://127.0.0.1:8000
```

- **Calibrate**: one button per step (open hand, fist, still, pads). The glove measures and reports
  back; open and fist set the flex range.
- **Record**: enter who is wearing the glove and how many repetitions. The page switches the glove to
  `collect` and runs a shuffled plan, with a 3 s countdown and a beep before each recording. The server
  times each recording (1.5 s, or 20 s for `none`), so closing the tab can't leave the glove recording.
- **Train**: runs `analysis.train` on the InfluxDB recordings (or synthetic data) and shows accuracy,
  macro F1, per-person and per-class results and the confusion matrices.
- **Map**: the gesture × mode → command table of the desktop agent. Saving writes the agent's mapping
  file (`MAPPING_FILE`, default `backend/agent/mapping.json`); the agent uses it from the next gesture.
- **Live**: the clutch state, mode and last gesture of the chosen glove, recent gestures with the
  command each one pressed, and Grafana panels listed in `GRAFANA_PANELS`.

It listens on 127.0.0.1 only (`WEBAPP_HOST`/`WEBAPP_PORT` in `.env`), because the pages can put the
glove in collect mode.

### Training the gesture classifiers

Cuts recordings into motion-triggered windows, extracts features, and evaluates a decision tree and a
random forest with leave-one-person-out validation. Writes tables, confusion matrices and the final
models to `analysis/out/` (git-ignored).

```bash
python -m analysis.train --source synthetic   # made-up data: checks the pipeline, numbers mean nothing
python -m analysis.train --source influx      # real recordings from InfluxDB (settings from .env)
```

The window settings default to the device's (`--window-ms`, `--pre-trigger-ms`, `--trigger-dps`,
`--cooldown-ms`), so the accuracy vs latency trade-off can be explored without reflashing.

### Backend stack

Step 02.

### Firmware

Step 04.
