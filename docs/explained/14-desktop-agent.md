# 14 – Desktop agent

## What it does

`python -m backend.agent` listens for the glove's gesture events. It looks up which command the
gesture means in the current mode, presses the matching keys on the PC, and sends an ack back to the
glove so the glove can measure the round trip. Each executed command is logged in InfluxDB as
`command_exec`.

## How it works

```
gc/glove01/event/gesture  {"gesture":"swipe_right","mode":"navigate","seq":7,...}
        │
        ▼  Agent.on_message()                                       (agent.py)
   decode + validate ──bad──▶ drop, count
        │
   seq already seen for glove01? ──yes──▶ ignore (QoS 1 duplicate)
        │
   mapping()["navigate"]["swipe_right"] = "next_window"             (mapping.py, live file)
        │                      └── not mapped ──▶ nothing, no ack
        ▼
   keyboard.press("next_window") → ALLOWLIST → alt+tab              (shortcuts.py, keyboard.py)
        │                      └── fails ──▶ no ack
        ▼
   publish gc/glove01/ack {"seq":7,"t_agent":...}   +   command_exec point (latency_ms)
```

1. `shortcuts.py` – `ALLOWLIST`: every command the agent can ever run, as a tuple of key names.
2. `mapping.py` – `validate()` checks modes, gestures and that every command is on the allow-list.
   `MappingFile` returns the mapping and re-reads the file only when its modification time changes.
   A broken edit is logged and the previous mapping is kept.
3. `agent.py` – `Agent` is pure logic. Mapping, keyboard, publish and sink are passed in, so tests
   use fakes. It keeps the recent `seq` numbers per device in a bounded `deque`.
4. `keyboard.py` – `PynputKeyboard` holds the keys in order and always releases them in reverse
   (in a `finally`, so Alt can't stay stuck down). `DryRunKeyboard` prints instead.
5. `__main__.py` – paho subscribes to `gc/+/event/gesture` and `gc/+/status`, and runs everything in
   paho's network thread. InfluxDB is optional.

## Why it is built this way

- **Allow-list, not keys in the mapping.** The mapping file is edited from a web page. If it could
  hold raw keys, anyone able to edit it could make the PC type anything. Here the worst a bad
  mapping can do is press a different harmless shortcut.
- **Duplicates.** QoS 1 means at least once delivery. If the agent's PUBACK gets lost, the broker sends
  the event again, and without the `seq` check one swipe would Alt+Tab twice. The memory is per device,
  because two gloves both have a `seq` 1. It's cleared when a glove reports online, because a rebooted
  glove starts again from 1.
- **Ack only what ran.** The ack means "executed". An unmapped gesture or a keyboard failure sends no
  ack, so the glove's statistics only count real commands.
- **Which latency is which.** The agent can't know when the glove sent the event (different clocks),
  so `latency_ms` measures only the agent's part: about 0.2 ms. The glove measures the whole round
  trip, event → ack, on its own clock.
- **TCP_NODELAY.** The first test gave 42 ms round trips on localhost. Mosquitto by default lets
  Nagle's algorithm hold small packets until the previous one is ACKed, and Windows delays ACKs by
  up to ~40 ms. With `set_tcp_nodelay true` the round trip dropped to 1 ms (median, 40 gestures). For an
  input device that difference is the whole latency budget.
- **Clock resolution.** On Windows, `time.monotonic()` advances in 15.6 ms steps, which showed up as
  RTTs of 0, 15, 31 and 46 ms. The fake glove now uses `time.perf_counter()`.

## Exam questions

1. *How does the agent avoid pressing a key twice for one gesture?* It remembers recent `seq` numbers
   per device (QoS 1 can redeliver) and ignores repeats. The memory resets when the device comes online.
2. *Why can't a mapping file make the PC run arbitrary keys?* It only contains command names. Each
   name is checked against the allow-list, and the keys are defined in code.
3. *What does `command_exec.latency_ms` measure, and why not the full latency?* Receive → keys
   pressed in the agent. Glove and PC clocks aren't synchronized, so the full latency is a round trip
   measured on the glove.
4. *Why was the first round trip 42 ms on a single machine?* Nagle's algorithm in Mosquitto plus
   delayed ACKs. `set_tcp_nodelay true` sends small packets at once: 1 ms.
5. *What happens if someone saves an invalid mapping while the agent runs?* The reload fails
   validation, the error is logged, and the previous mapping stays active.

## Try it

Run the agent with `--dry-run` and the fake glove, then edit `backend/agent/mapping.json` while it runs.
Map `navigate.swipe_right` to `"volume_up"` and watch the dry-run line change on the next swipe right.
Then try mapping it to `"ctrl+alt+del"`, and find the log line explaining why it was refused.
