# 03 – MQTT contract and fake glove

## What it does

`backend/common/contract.py` turns the topics and payloads of `SPEC.md` §5 into code: it builds and
parses topic names and checks every JSON payload field by field. `tools/fake_glove.py` pretends to be
the ESP32 on MQTT, so the proxy, agent and web app can be built before the hardware exists.

## How it works

```
fake_glove.py                         broker                    agent / checker
  connect (last will = offline) ───▶  stores the will
  status online, config/state  ───▶  retained ─────────────▶  sees them even if it connects later
  clutch armed, gesture seq=1  ───▶  ──────────────────────▶  decode() validates
                               ◀───  ack seq=1  ◀──────────  publish ack
  rtt = now − sent_at[1]
  disconnect without warning   ───▶  publishes the will: {"online": false}
```

**contract.py**
1. Vocabulary: `GESTURES`, `MODES`, `DEVICE_MODES`, `RECORD_LABELS`, `CALIBRATE_STEPS`, `DEFAULT_CONFIG`.
2. Topics: `topic("glove01", "event/gesture")` → `gc/glove01/event/gesture`; `subscription(kind)` →
   `gc/+/<kind>` for services that listen to every glove; `parse_topic()` goes the other way.
   `MQTT_KINDS` stores the QoS and retain flag of each topic.
3. Payloads: each kind has a schema `{field: check}`. A check is a small function returning an error
   message or `None`. `validate()` runs every check and reports *all* problems at once.
4. Special cases in `_errors()`: `config/set` accepts any subset, `config/state` needs every field,
   `status` accepts the last will `{"online": false}`, and `cmd` picks its fields from the `cmd` value.
5. `encode()` = validate + compact JSON bytes; `decode()` = parse + validate.

**fake_glove.py**
1. `FakeGlove` holds the device state (config, armed, interaction mode, `seq`, send times) and returns
   the messages to publish. It never touches the network, so it is unit-tested.
2. `main()` connects with paho-mqtt, sets the last will, subscribes to its own `config/set`, `cmd` and
   `ack`, waits until the online status is out, then loops: arm → N gestures → disarm.

## Why it is built this way

- **One contract, imported everywhere.** If the agent and the proxy each parsed JSON their own way,
  a renamed field would break one silently. Here a bad payload fails loudly with the field name.
- **Unknown fields are errors.** A typo like `"confidence"` instead of `"conf"` would otherwise pass and
  the value would be lost.
- **`True` is not a number.** In Python `bool` is a subclass of `int`, so `{"seq": true}` would pass a
  naive `isinstance(v, int)`.
- **QoS 1** for events and config: at least once delivery. Duplicates are possible, so the device
  keeps `seq` and the fake glove ignores a second ack for the same `seq`. QoS 2 (exactly once) costs a
  4-message handshake, too slow for interactive input.
- **Retained status and config/state**: the broker keeps the last value, so a web app opened later
  immediately knows if the glove is online and how it is configured.
- **Last will**: the broker publishes `{"online": false}` if the glove disappears without disconnecting
  (battery dies, Wi-Fi drops). On a clean exit the will is *not* sent, so the fake glove publishes
  offline itself.
- **RTT instead of one-way latency**: the glove's `ts` is milliseconds since boot, not wall time, so the
  device can't compare clocks with the PC. It measures the round trip from send to ack on its own clock.
- **Pure class + thin network wrapper**: the logic is tested in milliseconds without a broker.
- **Wait for the connection before publishing events**: during testing, the first clutch event went
  out before the online status because the loop started before `on_connect` ran. A
  `threading.Event` now holds the loop until the status is published.

## Spec changes in this step

The contract needed concrete names that `SPEC.md` didn't list, so they were added to SPEC §4–5:
- gesture names, with directions for wrist rotate (`rotate_cw`/`rotate_ccw`) and the index slide
  (`slide_forward`/`slide_back`), because scrolling and volume need both directions;
- calibrate steps `open`, `fist`, `pads`, `still`.

## Exam questions

1. *Why QoS 1 and not 0 or 2?* 0 can lose a gesture; 2 adds a 4-way handshake per message. 1 gives
   at-least-once delivery, and `seq` handles duplicates.
2. *What is a retained message, and which topics use it?* The broker keeps the last message on the
   topic and sends it to new subscribers. `status` and `config/state`, because they describe current
   state, not events.
3. *How does the backend know the glove went offline?* The last will, registered at connect, is
   published by the broker when the keep-alive expires without a clean disconnect.
4. *How is latency measured without synchronized clocks?* The device stores the send time per `seq` and
   subtracts it when the matching ack arrives: a round trip on one clock.
5. *What happens if the firmware sends `"conf": 1.2`?* `decode()` raises `ContractError: event/gesture:
   conf: must be <= 1 (got 1.2)`; the service logs and drops it.

## Try it

Start a broker (`docker run --rm -p 1883:1883 eclipse-mosquitto:2 mosquitto -c /mosquitto-no-auth.conf`;
in Git Bash prefix it with `MSYS_NO_PATHCONV=1`), run the fake glove, then publish
`{"sampling_rate_hz": 60}` to `gc/glove01/config/set` (e.g. with MQTT Explorer). Find the line in
`contract.py` that rejects it, and allow 200 Hz.
