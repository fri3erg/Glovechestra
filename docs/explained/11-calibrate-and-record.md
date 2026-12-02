# 11 – Calibrate and Record (web app)

## What it does

`python -m backend.webapp` serves three pages:

- **Gloves** lists every glove seen over MQTT.
- **Calibrate** asks the glove to measure the open hand, the fist, the hand at rest and the pads, and
  shows each result.
- **Record** runs a guided session: a shuffled list of gestures, a countdown and a beep, one repetition
  per recording.

The recordings travel glove → proxy → InfluxDB `imu_raw`, ready for step 12's training. The ESP32 half
of this step (collect mode in the firmware) waits for ESP-IDF; the fake glove stands in for it.

## How it works

```
browser ──HTTP──▶ app.py ──▶ hub.py ──MQTT cmd──▶ glove ──/samples (HTTP|CoAP)──▶ proxy ──▶ InfluxDB
   ▲                            │                   │
   └──── server-sent events ◀───┴──── status, config/state, calibration ◀──┘
```

A recording, step by step:

1. `record.html` asks `POST /api/plan` for a shuffled list of labels.
2. For each label it counts down 3 s, beeps, and calls `POST /api/devices/<id>/record`.
3. `hub.start_recording()` checks that the glove is online and in `collect`. It makes a session id
   (`elia-20261202-153012-07`) and publishes `{"cmd":"record","on":true,...}`.
4. `app.py` waits 1.5 s (20 s for `none`), then `hub.stop_recording()` publishes the same command with
   `"on":false`. The wait sits in a `try/finally`, so "off" is sent even if the request is cancelled.
5. The glove posts frames every second and the rest on stop. The proxy stamps them and makes sure a
   chunk never overlaps the previous one of the same session.

The files involved:

- **`plan.py`** is pure: `record_plan()`, `session_id()`, `seconds_for()`, and the on-screen
  instructions.
- **`hub.py`**:
  - `on_mqtt()` keeps the glove state and turns messages into events;
  - `events_since()` lets the event stream catch up;
  - commands go through `contract.encode`, so a bad value is never published.
- **`app.py`**:
  - the routes, mapping `ContractError` to 422 and `RecordingBusy` to 409;
  - `/api/events` is a server-sent events stream that starts from the newest event.
- **`static/`**: the pages. `common.js` holds `api()`, the device picker, `waitFor()` and `beep()`.

Calibrate: `{"cmd":"calibrate","step":"open"}` → the glove averages about 1 s of readings → it
publishes `gc/<id>/calibration` `{"step":"open","ok":true,"values":[...]}`, plus a new `config/state`
with `flex_min` updated.

## Why it is built this way

- **The web app names the session.** The glove only knows "ms since boot", and its counter restarted at
  `s1` after every reboot. Two days of `s1` would merge into one recording with mixed labels.
- **The server times the recording, not the browser.** If the tab closes or the laptop sleeps, the
  `finally` still sends "off". A browser timer would leave the glove recording.
- **Recording is refused unless the glove is in `collect` mode**, because in `infer` the glove ignores
  `record` and the data would be lost silently. A 409 error is better than an empty dataset.
- **Shuffled order.** In a fixed order (10 × swipe_left, then 10 × swipe_right…), tiredness, sweat and
  the glove slowly slipping would line up with the labels, and the model could learn those instead of
  the gesture.
- **Calibration results on their own topic, not retained.** Retained messages are for state ("the glove
  is online"). A result is an event: replayed to a page opened later, an old "ok" would look like a
  fresh one. For the same reason the event stream starts from now, and only a reconnect resumes with
  `Last-Event-ID`.
- **Server-sent events instead of WebSockets.** Updates only go server → browser, and commands are plain
  POSTs. SSE is one long HTTP response, the browser reconnects by itself, and it needs no extra library.
- **MQTT stays on the server.** The browser never connects to the broker, so the broker needs no
  WebSocket listener and the browser holds no MQTT credentials.
- **127.0.0.1 only**, because the pages can switch the glove's mode and start recordings.
- **Host and Origin checks.** Listening on 127.0.0.1 isn't enough on its own. With DNS rebinding, a
  malicious site points its own name at 127.0.0.1 and then calls the API from your browser. The browser
  still sends the site's name as `Host`, so every request must name `localhost` or `127.0.0.1`. A POST
  whose `Origin` is another site is refused with 403 (cross-site request forgery).

## Checked end to end

Fake glove + proxy + InfluxDB + web app, driven through the same API the pages use:

- All four calibrate steps returned results, and open and fist updated `config/state`.
- Recording in `infer` mode returned 409; a bad person name returned 422.
- 16 gesture recordings and one `none` arrived in InfluxDB intact: about 150 and 2000 frames.
- Two more recordings went over CoAP, in 10 KB block-wise posts.
- Every gesture recording triggered a window, and all of them became training examples.
- Where two chunks meet, the timestamps have one gap of 30–95 ms and never an overlap.

The pages' JavaScript was syntax-checked but not clicked through in a browser yet.

## Exam questions

1. *Why does the web app, not the glove, choose the session id?* The glove has no clock and its counter
   resets on reboot. The server has the date and makes ids unique across days and reboots.
2. *What happens if the browser is closed in the middle of a recording?* The request is cancelled, but
   the server's `finally` publishes "record off". The glove stops and sends the rest of the frames.
3. *Why aren't calibration results retained, while `status` is?* `status` is current state, which a new
   subscriber needs. A calibration result is a one-off event, and replaying it later would be misleading.
4. *Why shuffle the recording order?* So that slow changes during a session (tiredness, the glove
   shifting) aren't tied to one label. Otherwise the classifier could learn them instead of the gesture.
5. *How can two chunks of a recording end up overlapping, and how is it prevented?* Frames are stamped
   backwards from each chunk's arrival. A slow post followed by a fast one would overlap. The proxy
   makes each chunk start after the previous one ended.

## Try it

In `backend/webapp/plan.py`, set `COUNTDOWN_S = 5` and restart the web app. The Record page counts from
5 without any change to the JavaScript. Why? (Hint: look at what `/api/info` returns and where
`record.html` reads it.)
