"""the proxy's logic, independent of the network: every input ends up here as raw bytes."""

import logging
import time
from collections import OrderedDict
from typing import Callable, Protocol

from influxdb_client import Point

from backend.common import contract as c
from backend.proxy import points

log = logging.getLogger("proxy")


class Sink(Protocol):
    def write(self, points: list[Point]) -> None: ...


class Proxy:
    SESSIONS_KEPT = 64  # recordings are sequential, so a few recent ones are plenty

    def __init__(self, sink: Sink, clock_ns: Callable[[], int] = time.time_ns):
        self.sink = sink
        self.clock_ns = clock_ns
        self.rejected = 0  # bad messages dropped, shown in the log
        # (device, session) -> time of the last frame written, oldest first
        self.session_end: OrderedDict[tuple[str, str], int] = OrderedDict()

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
        if kind == "samples":
            data = points.samples(payload, self._chunk_end(payload, now))
        else:
            data = [points.metrics(payload, now)]
        stats = points.telemetry_stats(payload["device"], kind, protocol, len(raw), wire_bytes, now)
        self.sink.write(data + [stats])

    def _chunk_end(self, p: dict, now: int) -> int:
        """time of the chunk's last frame: its arrival, but never so early that it overlaps the
        previous chunk of the same recording (a slow post followed by a fast one would interleave)."""
        key = (p["device"], p["session"])
        period = 1_000_000_000 // p["rate_hz"]
        prev = self.session_end.pop(key, None)
        end = now if prev is None else max(now, prev + len(p["frames"]) * period)
        self.session_end[key] = end
        while len(self.session_end) > self.SESSIONS_KEPT:
            self.session_end.popitem(last=False)
        return end
