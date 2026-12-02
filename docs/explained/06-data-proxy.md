# 06 – Data proxy

## What it does

`python -m backend.proxy` is the single entry point for data into InfluxDB. It receives telemetry
(`/samples`, `/metrics`) over both HTTP and CoAP and listens to the glove's MQTT events. It validates
everything against the contract and writes it to InfluxDB. It also records how many bytes each
telemetry request cost on each protocol, which feeds the HTTP vs CoAP comparison in the report.

## How it works

```
               HTTP :8080  ─┐
ESP32 / fake      (FastAPI) │
glove          CoAP :5683  ─┼──▶ Proxy.on_telemetry() ─┐
                 (aiocoap)  │                          ├──▶ points.py ──▶ InfluxSink ──▶ InfluxDB
     MQTT gc/#  ────────────┴──▶ Proxy.on_mqtt()      ─┘    (Point objects)   (batches of 500 / 1 s)
     (paho thread)
```

1. `service.py` – `Proxy` holds the logic and knows nothing about the network.
   - `on_mqtt(topic, raw)`: parse the topic, `decode()` the payload, and store gestures, clutch and
     status. Config, cmd and ack are control traffic and are skipped. It never raises: a bad message
     is counted in `rejected` and logged.
   - `on_telemetry(kind, raw, protocol, wire_bytes)`: decode, build the points plus one
     `telemetry_stats` point, and write them. It raises `ContractError`, so the server can answer 400.
2. `points.py` – one function per measurement, each turning a validated payload into InfluxDB `Point`s.
   `samples()` makes one point per frame, spacing the timestamps back from "now" by 1/`rate_hz`.
3. `http_server.py` – FastAPI with `POST /samples` and `/metrics`. It answers 204 on success and
   400 with the reason on failure. `wire_size()` adds up the request line, headers and body.
4. `coap_server.py` – an aiocoap `Site` with one resource per endpoint. It answers 2.04 Changed or
   4.00 Bad Request. `coap_wire_size()` computes the size per block.
5. `influx_sink.py` – the batching writer. `__main__.py` starts paho in its own thread, and runs
   CoAP and HTTP (uvicorn) together in one asyncio loop.
6. `tools/fake_glove.py` now also has a `TelemetrySender` thread. It sends `/metrics` every
   `telemetry_period_s`, and `/samples` (1 s of frames per post) while recording in `collect` mode.
   It uses whichever protocol `config["telemetry_protocol"]` says at that moment.

## Why it is built this way

- **One `Proxy`, three doors.** HTTP, CoAP and MQTT all end in the same two methods, so the stored data
  can't differ by transport, and the logic is unit-tested without any server.
- **Times come from the proxy.** The glove's `ts` is milliseconds since boot, which InfluxDB can't
  place on a calendar. The proxy stamps the arrival time; for a 1 s window of frames that's accurate
  to about the network delay.
- **Floats are always cast to `float`.** InfluxDB fixes a field's type on the first write. JSON sends
  `1` for a confidence of 1.0; if that arrived first, every later `0.93` would be rejected as a type
  conflict.
- **Batching.** At 100 Hz a recording produces 100 points a second. Writing each one as its own HTTP
  request to InfluxDB would be slow; the sink sends up to 500 at once, at least every second.
- **Counting `wire_bytes`, not just the payload.** HTTP's cost is mostly headers: a 95-byte `/metrics`
  body is about 274 bytes as an HTTP request, but about 105 as CoAP (4-byte header + token + options).
  Comparing payloads alone would hide the difference the course wants us to measure.
- **Block-wise transfer (RFC 7959).** A 1 s window of samples is about 10 KB, too big for one UDP
  datagram. CoAP splits it into 1024-byte blocks. Each block is confirmed with *2.31 Continue*, and the
  server reassembles them. Each block repeats the header, which `coap_wire_size()` counts.
- **Windows binding.** aiocoap's Windows transport can't listen on `0.0.0.0`, so the proxy binds
  `127.0.0.1` (for the fake glove) and the laptop's LAN address (for the ESP32). Linux and Docker are
  unaffected.

## Problems found while testing end to end

- On Windows, `localhost` resolves to IPv6 `::1` first. The proxy listens on IPv4, so HTTP took 3 s
  and CoAP failed. The fake glove now uses `127.0.0.1`.
- A CoAP request to an unreachable server retransmits for up to ~90 s, which froze the fake glove's
  telemetry thread. It now gives up after 5 s. The firmware will need the same kind of limit.
- InfluxDB's automatic first-run setup failed on this laptop (see `infra/README.md`).

Verified result: all measurements arrive. 4 s of recording in `collect` mode gave exactly 400
`imu_raw` frames, and the protocol switched from HTTP to CoAP live on a `config/set`.

## Exam questions

1. *Why does the proxy set timestamps instead of using the device's `ts`?* The device has no wall
   clock (no NTP yet), only time since boot. Arrival time is close enough for telemetry; latency is
   measured separately as a round trip.
2. *How big is the HTTP vs CoAP difference, and where does it come from?* About 274 vs 105 bytes for
   a `/metrics` message. HTTP is text with headers on every request, over TCP (plus the handshake,
   not counted). CoAP has a 4-byte binary header and compact options, over UDP.
3. *How does CoAP send 10 KB over UDP?* Block-wise transfer: the client sends numbered 1024-byte
   blocks with a Block1 option, the server answers 2.31 Continue for each, then 2.04 for the last.
4. *What happens if the glove sends a bad `/metrics` payload?* HTTP 400 or CoAP 4.00 with the
   contract error text; nothing is written. A bad MQTT message is dropped and counted, and the
   subscriber keeps running.
5. *Why is the InfluxDB writer batched?* To cut the number of requests: one write per 500 points or
   per second instead of one per point.

## Try it

With the stack and proxy running, start the fake glove, then publish
`{"telemetry_protocol":"coap"}` and later `{"telemetry_protocol":"http"}` to `gc/glove01/config/set`.
In InfluxDB Data Explorer, chart `telemetry_stats` → `wire_bytes` grouped by `protocol`. Then change
`BLOCK_SIZE` to 512 in `coap_server.py`, and work out how `wire_bytes` for `/samples` should change
before you look.
