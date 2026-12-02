"""the agent's logic: gesture event -> allow-listed command -> key press -> ack + command_exec.

no mqtt, influx or real keyboard in here: they are passed in, so this is unit-tested.
"""

import logging
import time
from collections import deque
from typing import Callable, Protocol

from influxdb_client import Point, WritePrecision

from backend.agent.mapping import Mapping
from backend.common import contract as c

log = logging.getLogger("agent")


class Keyboard(Protocol):
    def press(self, command: str) -> None: ...


def parse_devices(text: str) -> set[str] | None:
    """'glove01, glove02' -> {'glove01', 'glove02'}; empty -> None (accept any device)."""
    devices = {d.strip() for d in text.split(",") if d.strip()}
    return devices or None


class Agent:
    SEEN_LIMIT = 256  # recent seqs per device; duplicates arrive within moments, not hundreds later

    def __init__(self, mapping: Callable[[], Mapping], keyboard: Keyboard,
                 publish: Callable[[str, bytes], None], sink=None,
                 clock_ms: Callable[[], int] = lambda: time.time_ns() // 1_000_000,
                 allowed_devices: set[str] | None = None):
        self.mapping = mapping
        self.keyboard = keyboard
        self.publish = publish
        self.sink = sink  # None: run without influx
        self.clock_ms = clock_ms
        # only gloves we expect may press keys. this is not authentication (a device id is easy to
        # fake); that needs broker credentials and acls. it stops strangers and stray test devices.
        self.allowed_devices = allowed_devices
        self.seen: dict[str, deque[int]] = {}
        self.rejected = 0

    def on_message(self, topic: str, raw: bytes) -> None:
        """never raises: a bad message must not stop the mqtt loop."""
        received = time.perf_counter()
        try:
            device, kind = c.parse_topic(topic)
            payload = c.decode(kind, raw)
        except c.ContractError as e:
            self.rejected += 1
            log.warning("dropped %s: %s", topic, e)
            return
        if self.allowed_devices is not None and device not in self.allowed_devices:
            self.rejected += 1
            log.warning("dropped %s: device %r is not in AGENT_DEVICES", topic, device)
            return
        if kind == "status" and payload["online"]:
            self.seen.pop(device, None)  # a rebooted glove counts seq from 1 again
        elif kind == "event/gesture":
            self._on_gesture(device, payload, received)

    def _on_gesture(self, device: str, event: dict, received: float) -> None:
        seen = self.seen.setdefault(device, deque(maxlen=self.SEEN_LIMIT))
        if event["seq"] in seen:
            log.info("duplicate %s seq %s ignored", device, event["seq"])
            return
        seen.append(event["seq"])

        command = self.mapping().get(event["mode"], {}).get(event["gesture"])
        if command is None:
            log.info("%s in %s is not mapped", event["gesture"], event["mode"])
            return
        try:
            self.keyboard.press(command)
        except Exception as e:  # no ack: the glove should see the command did not run
            log.error("pressing %s failed: %s", command, e)
            return
        latency_ms = (time.perf_counter() - received) * 1000  # the agent's share of end-to-end latency

        ack = {"seq": event["seq"], "t_agent": self.clock_ms()}
        self.publish(c.topic(device, "ack"), c.encode("ack", ack))
        log.info("%s %s/%s -> %s (%.1f ms)", device, event["mode"], event["gesture"], command, latency_ms)
        if self.sink is not None:
            self.sink.write([
                Point("command_exec").tag("device", device).tag("command", command)
                .field("seq", event["seq"]).field("latency_ms", float(latency_ms))
                .time(ack["t_agent"], WritePrecision.MS)
            ])
