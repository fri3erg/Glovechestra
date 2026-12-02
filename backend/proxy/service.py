"""the proxy's logic, independent of the network: every input ends up here as raw bytes."""

import logging
import time
from typing import Callable, Protocol

from influxdb_client import Point

from backend.common import contract as c
from backend.proxy import points

log = logging.getLogger("proxy")


class Sink(Protocol):
    def write(self, points: list[Point]) -> None: ...


class Proxy:
    def __init__(self, sink: Sink, clock_ns: Callable[[], int] = time.time_ns):
        self.sink = sink
        self.clock_ns = clock_ns
        self.rejected = 0  # bad messages dropped, shown in the log

    def on_mqtt(self, topic: str, raw: bytes) -> None:
        """never raises: one bad message must not stop the mqtt loop."""
        try:
            device, kind = c.parse_topic(topic)
            payload = c.decode(kind, raw)
        except c.ContractError as e:
            self.rejected += 1
            log.warning("dropped %s: %s", topic, e)
            return
        now = self.clock_ns()
        if kind == "event/gesture":
            self.sink.write([points.gesture(device, payload, now)])
        elif kind == "event/clutch":
            self.sink.write([points.clutch(device, payload, now)])
        elif kind == "status":
            self.sink.write([points.status(device, payload, now)])
        # config, cmd and ack are control traffic, not data: nothing to store here

    def on_telemetry(self, kind: str, raw: bytes, protocol: str, wire_bytes: int) -> None:
        """kind is 'samples' or 'metrics'. raises ContractError so the server can answer 400."""
        payload = c.decode(kind, raw)
        now = self.clock_ns()
        data = points.samples(payload, now) if kind == "samples" else [points.metrics(payload, now)]
        stats = points.telemetry_stats(payload["device"], kind, protocol, len(raw), wire_bytes, now)
        self.sink.write(data + [stats])
