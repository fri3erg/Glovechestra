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

### Backend stack

Step 02.

### Firmware

Step 04.
