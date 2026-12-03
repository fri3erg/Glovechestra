# 15 – Train, Map and Live (web app)

## What it does

Three more pages in the web app:

- **Train** runs the step 12 pipeline with one click and shows the results.
- **Map** edits which command each gesture presses in each mode. The desktop agent uses the new table
  from the next gesture.
- **Live** shows what the glove is doing right now and what the agent did about it, with room for
  Grafana panels.

## How it works

```
Map page ──PUT /api/mapping──▶ app.py ──agent_mapping.save()──▶ mapping.json ◀── agent (polls its mtime)

Train page ──POST /api/train──▶ trainer.py ──subprocess──▶ python -m analysis.train ──▶ analysis/out/
     ▲                              │                                                    │
     └── GET /api/train every 1 s ──┴── log lines, state ◀────── metrics.json, confusion_*.png

glove ──event/gesture, event/clutch──▶ broker ──▶ hub.py ──SSE──▶ Live page
agent ──ack──────────────────────────▶ broker ──▶ hub.py ──SSE──▶ Live page (row ticked "pressed ✓")
```

- **Map**
  - `GET /api/mapping` returns the mapping, the modes, the gestures and the allow-listed commands with
    their keys.
  - `PUT /api/mapping` calls `backend/agent/mapping.save()`:
    1. check the table with the agent's `validate()`;
    2. write it to a temporary file next to the real one;
    3. `os.replace()` it over the real file.
  - The agent's `MappingFile` sees the new mtime on the next gesture and reloads.
- **Train**
  - `Trainer.start()` accepts only `synthetic` or `influx`, and one run at a time (409 otherwise).
  - A thread starts the process and collects its output lines.
  - `status()` adds `metrics.json` from the last finished run.
  - Figures are served only by name (`tree`/`forest`), never by a path taken from the URL.
- **Live**
  - The hub now also subscribes to `event/gesture`, `event/clutch` and `ack`.
  - It keeps `armed`, `interaction_mode` and `last_gesture` for each glove, and forwards everything as
    events.
  - The page looks up each gesture's command in the mapping, and ticks the row when an `ack` with the
    same `seq` arrives.

## Why it is built this way

- **The web app writes the agent's file instead of sending the mapping over MQTT.** Both run on the PC
  whose keyboard is being pressed, and the agent already reloads the file when it changes. There is no
  new topic, and nothing on the network can change what keys get pressed.
- **Validate, then swap the file in one step.** Writing in place could let the agent read half a file.
  `os.replace` is atomic: the agent sees either the old table or the new one. Validation uses the
  agent's own function, so the page can't save anything the agent would refuse.
- **Training in a separate process.** It keeps every core busy for a while. In a thread it would slow
  the web app, and a crash or out-of-memory error would take the web app down too. As a process it
  can fail on its own, and the page shows its log.
- **The source is a fixed word, not free text,** because it becomes part of a command line.
- **The Live page reuses the event stream from step 11**, and the agent's acks show that a gesture
  actually pressed something. That is the end-to-end proof for the demo.
- **Grafana panels are links from `.env`**, accepted only if they are http(s). A `javascript:` URL in
  an iframe would run inside our page.

## Checked end to end

Broker + fake glove (gesturing in `navigate`) + agent `--dry-run` + web app:

- I saved a mapping with every navigate gesture set to `mute`. The agent logged "mapping reloaded" in
  the same second, and all 17 later gestures pressed `media_volume_mute`. This is the PLAN acceptance
  check.
- An invalid command (`shutdown`) got 422 and the file was left as it was.
- The Live event stream got all 17 gestures and their 17 acks.
- A synthetic training started from the web app finished in 3 s and served both confusion matrices.

The pages' JavaScript was syntax-checked but not clicked through in a browser.

## Exam questions

1. *How does a change on the Map page reach the agent without a restart?* The page saves
   `mapping.json` atomically. The agent compares the file's modification time on each gesture and
   reloads it when it changed. An invalid file keeps the previous mapping.
2. *Why `os.replace` instead of writing the file directly?* Replace is atomic on the same disk: a reader
   gets the whole old file or the whole new one, never half of each.
3. *Why run training as a separate process?* It isolates a heavy, failure-prone job. The web app stays
   responsive, and a crash in training doesn't take the pages down.
4. *What does the "pressed ✓" on the Live page prove?* That the agent received the gesture and pressed
   its command. The ack is sent only after the keys are pressed, and is matched to the gesture by `seq`.
5. *Why can't the Map page make the agent type arbitrary keys?* The mapping holds command names, and
   both the page and the agent check them against the allow-list in `shortcuts.py`.

## Try it

Add a command `"close_tab": ("ctrl", "w")` to `ALLOWLIST` in `backend/agent/shortcuts.py` and restart
the web app. It appears in every drop-down on the Map page without any change to the page. Where does
the page get the list from?
