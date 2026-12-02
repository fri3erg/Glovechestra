"""simulates the glove's mqtt traffic so the backend can be built and tested without hardware.

run from the repo root:  python -m tools.fake_glove --host localhost --device glove01

FakeGlove decides what to send and is tested without a broker; main() only moves bytes over
mqtt, http and coap.
"""

import argparse
import asyncio
import copy
import os
import random
import threading
import time
import urllib.error
import urllib.request
from typing import Callable, NamedTuple

import aiocoap
import paho.mqtt.client as mqtt

from backend.common import contract as c


class Message(NamedTuple):
    topic: str
    payload: bytes
    qos: int
    retain: bool


class FakeGlove:
    FW = "fake-0.1.0"

    def __init__(self, device_id: str, rng: random.Random, clock_ms: Callable[[], int]):
        self.device_id = device_id
        self.rng = rng
        self.clock_ms = clock_ms  # like esp_timer_get_time()/1000 on the device
        self.config = copy.deepcopy(c.DEFAULT_CONFIG)
        self.armed = False
        self.interaction_mode = c.MODES[0]
        self.seq = 0
        self.sent_at: dict[int, int] = {}  # seq -> send time, matched against acks
        self.rtts_ms: list[int] = []
        self.recording: str | None = None  # label being recorded in collect mode
        self.person = ""  # who is recording; the glove only passes it along
        self.sessions = 0

    def _msg(self, kind: str, payload: dict) -> Message:
        spec = c.MQTT_KINDS[kind]
        return Message(c.topic(self.device_id, kind), c.encode(kind, payload), spec.qos, spec.retain)

    def _status(self) -> Message:
        return self._msg("status", {"online": True, "fw": self.FW, "mode": self.config["mode"]})

    def _state(self) -> Message:
        return self._msg("config/state", self.config)

    def online_messages(self) -> list[Message]:
        """published right after connecting, like the real device."""
        return [self._status(), self._state()]

    def set_armed(self, armed: bool) -> Message:
        self.armed = armed
        return self._msg("event/clutch", {"armed": armed, "ts": self.clock_ms()})

    def next_gesture(self) -> Message | None:
        # the real device publishes nothing while disarmed or while collecting training data
        if not self.armed or self.config["mode"] != "infer":
            return None
        self.seq += 1
        now = self.clock_ms()
        self.sent_at[self.seq] = now
        return self._msg("event/gesture", {
            "gesture": self.rng.choice(c.GESTURES),
            "conf": round(self.rng.uniform(self.config["confidence_thr"], 1.0), 2),
            "mode": self.interaction_mode,
            "seq": self.seq,
            "ts": now,
        })

    def handle(self, full_topic: str, raw: bytes) -> list[Message]:
        """react to an incoming message; returns what to publish. raises ContractError on bad payloads."""
        device_id, kind = c.parse_topic(full_topic)
        if device_id != self.device_id:
            return []
        payload = c.decode(kind, raw)

        if kind == "config/set":
            self.config.update(copy.deepcopy(payload))
            return [self._state()]
        if kind == "cmd" and payload["cmd"] == "mode":
            self.config["mode"] = payload["value"]
            return [self._status(), self._state()]
        if kind == "cmd" and payload["cmd"] == "record":
            if payload["on"]:
                self.sessions += 1  # each recording is its own session in influx
            self.recording = payload["label"] if payload["on"] else None
            self.person = payload["person"]
            return []
        if kind == "ack":
            sent = self.sent_at.pop(payload["seq"], None)
            if sent is not None:  # qos 1 can deliver an ack twice; only the first counts
                self.rtts_ms.append(self.clock_ms() - sent)
            return []
        return []  # calibrate only matters on the real device

    # --- telemetry (sent over http or coap, per config["telemetry_protocol"]) ---

    def metrics_payload(self) -> dict:
        return {
            "device": self.device_id,
            "inference_us": self.rng.randint(600, 1200),
            "jitter_us": self.rng.randint(5, 120),
            "heap": self.rng.randint(110_000, 130_000),
            "rssi": self.rng.randint(-75, -45),
            "battery_v": round(4.2 - self.clock_ms() / 3_600_000 * 0.3, 3),  # slow drain
        }

    def samples_payload(self, n_frames: int) -> dict | None:
        """a window of random frames, only while recording in collect mode."""
        if self.recording is None or self.config["mode"] != "collect":
            return None
        frames = [
            [round(self.rng.gauss(0, 1), 3) for _ in range(6)]       # hand imu
            + [round(self.rng.gauss(0, 0.3), 3) for _ in range(6)]   # forearm imu
            + [self.rng.randint(1000, 3000) for _ in range(4)]       # flex adc
            for _ in range(n_frames)
        ]
        return {"device": self.device_id, "label": self.recording, "session": f"s{self.sessions}",
                "person": self.person, "rate_hz": self.config["sampling_rate_hz"], "frames": frames}


class TelemetrySender:
    """posts /metrics and /samples to the proxy, over the protocol the config currently says."""

    def __init__(self, glove: FakeGlove, host: str, http_port: int, coap_port: int):
        self.glove = glove
        # on windows "localhost" tries ipv6 ::1 first, while the proxy listens on ipv4: slow or failing
        self.host = "127.0.0.1" if host == "localhost" else host
        self.http_port = http_port
        self.coap_port = coap_port

    def run(self, stop: threading.Event) -> None:
        asyncio.run(self._loop(stop))  # own event loop, in its own thread

    async def _loop(self, stop: threading.Event) -> None:
        self.coap = await aiocoap.Context.create_client_context()
        last_metrics = float("-inf")
        try:
            while not stop.is_set():
                await asyncio.sleep(1.0)
                # one second of frames per post, like a 1 s window on the device
                samples = self.glove.samples_payload(self.glove.config["sampling_rate_hz"])
                if samples:
                    await self._send("samples", samples)
                if time.monotonic() - last_metrics >= self.glove.config["telemetry_period_s"]:
                    last_metrics = time.monotonic()
                    await self._send("metrics", self.glove.metrics_payload())
        finally:
            await self.coap.shutdown()

    async def _send(self, kind: str, payload: dict) -> None:
        body = c.encode(kind, payload)
        protocol = self.glove.config["telemetry_protocol"]
        t0 = time.perf_counter()
        try:
            if protocol == "coap":
                # payloads over ~1 kB go out as several blocks (coap block-wise transfer)
                # coap retransmits on its own for up to ~90 s; the device gives up much sooner
                response = await asyncio.wait_for(self.coap.request(aiocoap.Message(
                    code=aiocoap.POST, uri=f"coap://{self.host}:{self.coap_port}/{kind}",
                    payload=body)).response, timeout=5)
                result = "ok" if response.code.is_successful() else f"{response.code} {response.payload.decode()}"
            else:
                result = await asyncio.to_thread(self._http_post, kind, body)
        except TimeoutError:
            result = "failed: no answer in 5 s"
        except Exception as e:  # proxy down: report and keep going, like the device would
            result = f"failed: {e}"
        print(f"=> {protocol} /{kind} {len(body)} B {result} ({(time.perf_counter() - t0) * 1000:.0f} ms)")

    def _http_post(self, kind: str, body: bytes) -> str:
        req = urllib.request.Request(f"http://{self.host}:{self.http_port}/{kind}", data=body,
                                     headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=5):
                return "ok"
        except urllib.error.HTTPError as e:
            return f"{e.code} {e.read().decode(errors='replace')}"


def main() -> None:
    p = argparse.ArgumentParser(description="publish fake glove traffic over mqtt")
    p.add_argument("--host", default=os.getenv("MQTT_HOST", "localhost"))
    p.add_argument("--port", type=int, default=int(os.getenv("MQTT_PORT", "1883")))
    p.add_argument("--device", default=os.getenv("DEVICE_ID", "glove01"))
    p.add_argument("--interval", type=float, default=1.0, help="seconds between gestures")
    p.add_argument("--per-arm", type=int, default=5, help="gestures before disarming")
    p.add_argument("--count", type=int, default=0, help="stop after this many gestures (0 = forever)")
    p.add_argument("--duration", type=float, default=0, help="stop after this many seconds (0 = forever)")
    p.add_argument("--seed", type=int, default=None)
    p.add_argument("--proxy-host", default=os.getenv("PROXY_HOST"), help="defaults to --host")
    p.add_argument("--http-port", type=int, default=int(os.getenv("PROXY_HTTP_PORT", "8080")))
    p.add_argument("--coap-port", type=int, default=int(os.getenv("PROXY_COAP_PORT", "5683")))
    p.add_argument("--no-telemetry", action="store_true", help="mqtt only, no proxy needed")
    args = p.parse_args()

    connected = threading.Event()
    # perf_counter: time.monotonic ticks in ~15.6 ms steps on windows, too coarse for latency
    start = time.perf_counter()
    glove = FakeGlove(args.device, random.Random(args.seed),
                      clock_ms=lambda: int((time.perf_counter() - start) * 1000))

    def publish(msg: Message) -> None:
        client.publish(msg.topic, msg.payload, qos=msg.qos, retain=msg.retain)
        print(f"-> {msg.topic} {msg.payload.decode()}")

    def on_connect(client, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            print(f"connect failed: {reason_code}")
            return
        for kind in ("config/set", "cmd", "ack"):
            client.subscribe(c.topic(args.device, kind), qos=1)
        for msg in glove.online_messages():
            publish(msg)
        connected.set()

    def on_message(client, userdata, msg):
        print(f"<- {msg.topic} {msg.payload.decode(errors='replace')}")
        try:
            for out in glove.handle(msg.topic, msg.payload):
                publish(out)
        except c.ContractError as e:
            print(f"   rejected: {e}")
        if glove.rtts_ms and c.parse_topic(msg.topic)[1] == "ack":
            print(f"   rtt {glove.rtts_ms[-1]} ms")

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"fake-{args.device}")
    # the broker publishes this for us if we vanish without disconnecting
    client.will_set(c.topic(args.device, "status"), c.encode("status", c.LAST_WILL),
                    qos=1, retain=True)
    client.on_connect = on_connect
    client.on_message = on_message
    client.connect(args.host, args.port, keepalive=10)
    client.loop_start()
    # start gesturing only after status is out, so listeners see "online" before any event
    if not connected.wait(timeout=10):
        raise SystemExit(f"no connection to {args.host}:{args.port}")

    stop = threading.Event()
    if not args.no_telemetry:
        sender = TelemetrySender(glove, args.proxy_host or args.host, args.http_port, args.coap_port)
        threading.Thread(target=sender.run, args=(stop,), daemon=True).start()

    def done() -> bool:
        return ((args.count and sent >= args.count)
                or (args.duration and time.perf_counter() - start >= args.duration))

    sent = 0
    try:
        while not done():
            publish(glove.set_armed(True))
            for _ in range(args.per_arm):
                time.sleep(args.interval)
                msg = glove.next_gesture()  # None while collecting: then only telemetry flows
                if msg:
                    publish(msg)
                    sent += 1
                if done():
                    break
            publish(glove.set_armed(False))
            time.sleep(args.interval)
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        # a clean disconnect does not trigger the last will, so say offline ourselves
        status = c.MQTT_KINDS["status"]
        client.publish(c.topic(args.device, "status"), c.encode("status", c.LAST_WILL),
                       qos=status.qos, retain=status.retain).wait_for_publish(2)
        client.loop_stop()
        client.disconnect()


if __name__ == "__main__":
    main()
