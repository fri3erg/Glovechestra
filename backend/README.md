# backend

Python 3.11 services that run on the laptop next to the Docker stack.

- `common/`: the MQTT contract as code (topics, payload schemas, validation), shared by every service (step 03)
- `proxy/`: CoAP + HTTP servers and an MQTT subscriber that write everything to InfluxDB (step 06)
- `agent/`: desktop agent that turns gesture events into allow-listed key presses and acks them (step 14)
- `webapp/`: FastAPI + plain HTML/JS for calibrate, record, train, map and live view (steps 11, 15)

Configuration comes from the repo-root `.env` (see `.env.example`).
