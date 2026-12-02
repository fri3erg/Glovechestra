"""simulates the glove's mqtt traffic so the backend can be built and tested without hardware.

run from the repo root:  python -m tools.fake_glove --host localhost --device glove01

FakeGlove decides what to send and is tested without a broker; main() only moves bytes over mqtt.
"""

import argparse
import copy
import os
import random
import threading
import time
from typing import Callable, NamedTuple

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
        if kind == "ack":
            sent = self.sent_at.pop(payload["seq"], None)
            if sent is not None:  # qos 1 can deliver an ack twice; only the first counts
                self.rtts_ms.append(self.clock_ms() - sent)
            return []
        return []  # calibrate and record only matter on the real device


def main() -> None:
    p = argparse.ArgumentParser(description="publish fake glove traffic over mqtt")
    p.add_argument("--host", default=os.getenv("MQTT_HOST", "localhost"))
    p.add_argument("--port", type=int, default=int(os.getenv("MQTT_PORT", "1883")))
    p.add_argument("--device", default=os.getenv("DEVICE_ID", "glove01"))
    p.add_argument("--interval", type=float, default=1.0, help="seconds between gestures")
    p.add_argument("--per-arm", type=int, default=5, help="gestures before disarming")
    p.add_argument("--count", type=int, default=0, help="stop after this many gestures (0 = forever)")
    p.add_argument("--seed", type=int, default=None)
    args = p.parse_args()

    connected = threading.Event()
    start = time.monotonic()
    glove = FakeGlove(args.device, random.Random(args.seed),
                      clock_ms=lambda: int((time.monotonic() - start) * 1000))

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

    sent = 0
    try:
        while args.count == 0 or sent < args.count:
            publish(glove.set_armed(True))
            for _ in range(args.per_arm):
                time.sleep(args.interval)
                msg = glove.next_gesture()
                if msg:
                    publish(msg)
                    sent += 1
                if args.count and sent >= args.count:
                    break
            publish(glove.set_armed(False))
            time.sleep(args.interval)
    except KeyboardInterrupt:
        pass
    finally:
        # a clean disconnect does not trigger the last will, so say offline ourselves
        status = c.MQTT_KINDS["status"]
        client.publish(c.topic(args.device, "status"), c.encode("status", c.LAST_WILL),
                       qos=status.qos, retain=status.retain).wait_for_publish(2)
        client.loop_stop()
        client.disconnect()


if __name__ == "__main__":
    main()
