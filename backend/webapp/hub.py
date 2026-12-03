"""the web app's view of the gloves (from mqtt) and the commands it sends them.

on_mqtt runs on paho's thread and the api on uvicorn's event loop, so all state sits behind one lock.
"""

import itertools
import logging
import threading
from collections import deque
from datetime import datetime
from typing import Callable

from backend.common import contract as c
from backend.webapp.plan import session_id

log = logging.getLogger("webapp")

Publish = Callable[[str, bytes, int, bool], None]  # topic, payload, qos, retain


class RecordingBusy(Exception):
    """the glove can't record right now (offline, wrong mode, already recording)."""


class Hub:
    EVENTS_KEPT = 500  # what a page that reconnects can catch up on
    # what the web app subscribes to: glove state for calibrate/record, and the live traffic
    KINDS = ("status", "config/state", "calibration", "event/gesture", "event/clutch", "ack")

    def __init__(self, publish: Publish, now: Callable[[], datetime] = datetime.now):
        self.publish = publish
        self.now = now
        self.lock = threading.Lock()
        self.devices: dict[str, dict] = {}
        self.events: deque[tuple[int, dict]] = deque(maxlen=self.EVENTS_KEPT)
        self.event_ids = itertools.count(1)
        self.recording: dict[str, dict] = {}  # device -> the record cmd that is running
        self.sessions = itertools.count(1)
        self.rejected = 0

    # --- from the gloves ---

    def on_mqtt(self, topic: str, raw: bytes) -> None:
        """never raises: one bad message must not stop the mqtt loop."""
        try:
            device, kind = c.parse_topic(topic)
            payload = c.decode(kind, raw)
        except c.ContractError as e:
            with self.lock:
                self.rejected += 1
            log.warning("dropped %s: %s", topic, e)
            return
        with self.lock:
            dev = self.devices.setdefault(device, {"online": False, "fw": None, "mode": None, "config": None,
                                                   "armed": False, "interaction_mode": None,
                                                   "last_gesture": None})
            if kind == "status":
                dev.update(payload)  # the last will only has online=false, the rest stays as it was
                if not payload["online"]:
                    self.recording.pop(device, None)
                    dev["armed"] = False  # a glove that dropped off can't be pressing anything
                self._event({"type": "status", "device": device, **dev})
            elif kind == "config/state":
                dev["config"] = payload
                self._event({"type": "config", "device": device, "config": payload})
            elif kind == "calibration":
                self._event({"type": "calibration", "device": device, **payload})
            elif kind == "event/gesture":
                dev["last_gesture"] = payload
                dev["interaction_mode"] = payload["mode"]  # the glove reports it only with gestures
                self._event({"type": "gesture", "device": device, **payload})
            elif kind == "event/clutch":
                dev["armed"] = payload["armed"]
                self._event({"type": "clutch", "device": device, **payload})
            elif kind == "ack":  # the agent pressed the command for this seq
                self._event({"type": "ack", "device": device, **payload})

    def _event(self, event: dict) -> None:
        self.events.append((next(self.event_ids), event))

    def last_event_id(self) -> int:
        with self.lock:
            return self.events[-1][0] if self.events else 0

    def events_since(self, last_id: int) -> list[tuple[int, dict]]:
        with self.lock:
            return [(i, e) for i, e in self.events if i > last_id]

    def snapshot(self) -> dict:
        with self.lock:
            return {d: {**v, "recording": d in self.recording} for d, v in self.devices.items()}

    # --- to the gloves ---

    def _send_cmd(self, device: str, cmd: dict) -> None:
        # validated before it leaves: a bad value is refused here, never published
        spec = c.MQTT_KINDS["cmd"]
        self.publish(c.topic(device, "cmd"), c.encode("cmd", cmd), spec.qos, spec.retain)

    def set_mode(self, device: str, value: str) -> None:
        self._send_cmd(device, {"cmd": "mode", "value": value})

    def calibrate(self, device: str, step: str) -> None:
        self._send_cmd(device, {"cmd": "calibrate", "step": step})

    def start_recording(self, device: str, label: str, person: str) -> str:
        with self.lock:
            dev = self.devices.get(device)
            # the glove ignores record unless it is in collect mode: the recording would be lost silently
            if not dev or not dev["online"]:
                raise RecordingBusy(f"{device} is not online")
            if dev["mode"] != "collect":
                raise RecordingBusy(f"{device} is in {dev['mode']} mode, switch it to collect first")
            if device in self.recording:
                raise RecordingBusy(f"{device} is already recording")
            cmd = {"cmd": "record", "label": label, "on": True, "person": person,
                   "session": session_id(person, self.now(), next(self.sessions))}
            c.validate("cmd", cmd)  # before claiming the glove, so a bad label leaves it free
            self.recording[device] = cmd
            self._event({"type": "recording", "device": device, **cmd})
        self._send_cmd(device, cmd)
        return cmd["session"]

    def stop_recording(self, device: str) -> str:
        with self.lock:
            cmd = self.recording.pop(device, None)
            if cmd is None:
                raise RecordingBusy(f"{device} is not recording")
            off = {**cmd, "on": False}
            self._event({"type": "recording", "device": device, **off})
        self._send_cmd(device, off)
        return off["session"]
