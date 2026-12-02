# backend/webapp

FastAPI app with a plain HTML/JS frontend. Pages: Calibrate and Record (step 11); Train, Map and Live
(step 15). Run with `python -m backend.webapp`.

- `plan.py`: the recording plan, session ids, instructions and timings (pure, tested on its own).
- `hub.py`: glove state from MQTT (status, config/state, calibration) and the commands sent to them.
- `app.py`: the HTTP API and the server-sent events stream the pages listen to.
- `static/`: the pages; `common.js` holds the device picker and the event stream shared by all of them.
