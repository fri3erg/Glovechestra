# backend/webapp

FastAPI app with a plain HTML/JS frontend. Pages: Gloves, Calibrate and Record (step 11); Train, Map
and Live (step 15). Run with `python -m backend.webapp`.

- `plan.py`: the recording plan, session ids, instructions and timings (pure, tested on its own).
- `hub.py`: glove state from MQTT (status, config, calibration, gestures, clutch, acks) and the
  commands sent to the gloves.
- `trainer.py`: runs `analysis.train` in a separate process, one run at a time.
- `app.py`: the HTTP API and the server-sent events stream the pages listen to. The map endpoints use
  the agent's own `validate()` and `save()` from `backend/agent/mapping.py`.
- `static/`: the pages; `common.js` holds the menu, the device picker and the event stream.
