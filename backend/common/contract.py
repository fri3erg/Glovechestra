"""mqtt topics and json payloads shared by the device and every backend service (SPEC.md Â§5).

this file is the contract between the firmware and the backend: if a payload changes here, the
firmware and SPEC.md must change in the same commit.
"""

import json
import math
import re
from dataclasses import dataclass
from typing import Any, Callable

PREFIX = "gc"

# --- vocabulary ---

MODES = ("navigate", "media", "present")  # interaction modes, chosen with hand shapes
DEVICE_MODES = ("collect", "infer")  # collect streams labelled data, infer only sends events

# gestures the classifier learns from imu windows (SPEC.md Â§7)
TRAINED_GESTURES = (
    "swipe_left", "swipe_right", "swipe_up", "swipe_down",
    "rotate_cw", "rotate_ccw",
    "flick_up", "flick_down",
)
# gestures found by rules on the contact pads (SPEC.md Â§4)
CONTACT_GESTURES = (
    "tap_index", "double_tap_index", "tap_middle",
    "slide_forward", "slide_back",
)
GESTURES = TRAINED_GESTURES + CONTACT_GESTURES

# labels for recording training data: the trained gestures plus "none" (typing, drinking...)
RECORD_LABELS = TRAINED_GESTURES + ("none",)

CALIBRATE_STEPS = ("open", "fist", "pads", "still")  # still = hand at rest, for imu offsets
TELEMETRY_PROTOCOLS = ("http", "coap")
SAMPLING_RATES_HZ = (25, 50, 100)
# frame layout, in g, Â°/s and raw adc counts; also the imu_raw field names in influx
FRAME_FIELDS = (
    "hand_ax", "hand_ay", "hand_az", "hand_gx", "hand_gy", "hand_gz",
    "arm_ax", "arm_ay", "arm_az", "arm_gx", "arm_gy", "arm_gz",
    "flex1", "flex2", "flex3", "flex4",
)
FRAME_LEN = len(FRAME_FIELDS)  # 6 hand imu + 6 forearm imu + 4 flex values
ADC_MAX = 4095  # esp32 adc is 12 bit

LAST_WILL = {"online": False}

DEFAULT_CONFIG = {
    "sampling_rate_hz": 100,
    # motion trigger: when hand gyro magnitude crosses trigger_dps, classify one window that starts
    # pre_trigger_ms before the crossing and lasts window_ms; then ignore triggers for cooldown_ms
    "window_ms": 600,
    "pre_trigger_ms": 100,
    "trigger_dps": 80.0,
    "cooldown_ms": 250,
    "confidence_thr": 0.8,
    "clutch_hold_ms": 500,
    "idle_disarm_s": 10,
    "telemetry_protocol": "http",
    "telemetry_period_s": 5,
    "mode": "infer",
    "flex_min": [0, 0, 0, 0],
    "flex_max": [ADC_MAX] * 4,
}


class ContractError(ValueError):
    """a topic or payload that does not match the contract."""


# --- topics ---

@dataclass(frozen=True)
class TopicSpec:
    qos: int
    retain: bool


# qos 1: events and config must arrive at least once; the device dedups with seq.
# retained: a client that connects later still sees the last status and config.
MQTT_KINDS = {
    "event/gesture": TopicSpec(qos=1, retain=False),
    "event/clutch": TopicSpec(qos=1, retain=False),
    "status": TopicSpec(qos=1, retain=True),
    "config/set": TopicSpec(qos=1, retain=False),
    "config/state": TopicSpec(qos=1, retain=True),
    "cmd": TopicSpec(qos=1, retain=False),
    "ack": TopicSpec(qos=1, retain=False),
    # not retained: a stale "ok" replayed to a page opened later would look like a fresh result
    "calibration": TopicSpec(qos=1, retain=False),
}


def _check_device_id(device_id: str) -> None:
    # '/' would add a topic level, '+' and '#' are mqtt wildcards
    if not device_id or any(ch in device_id for ch in "/+#"):
        raise ContractError(f"invalid device id: {device_id!r}")


def topic(device_id: str, kind: str) -> str:
    """gc/<device_id>/<kind>, e.g. gc/glove01/event/gesture."""
    _check_device_id(device_id)
    if kind not in MQTT_KINDS:
        raise ContractError(f"unknown topic kind: {kind!r}")
    return f"{PREFIX}/{device_id}/{kind}"


def subscription(kind: str) -> str:
    """the same topic for every device, e.g. gc/+/event/gesture."""
    if kind not in MQTT_KINDS:
        raise ContractError(f"unknown topic kind: {kind!r}")
    return f"{PREFIX}/+/{kind}"


def parse_topic(full_topic: str) -> tuple[str, str]:
    """'gc/glove01/config/set' -> ('glove01', 'config/set')."""
    parts = full_topic.split("/", 2)
    if len(parts) != 3 or parts[0] != PREFIX:
        raise ContractError(f"not a {PREFIX}/ topic: {full_topic!r}")
    _, device_id, kind = parts
    _check_device_id(device_id)
    if kind not in MQTT_KINDS:
        raise ContractError(f"unknown topic kind: {kind!r}")
    return device_id, kind


# --- field checks: each returns an error message, or None when the value is fine ---

Check = Callable[[Any], str | None]


def _is_int(v: Any) -> bool:
    # bool is a subclass of int in python, but true is never a valid count
    return isinstance(v, int) and not isinstance(v, bool)


def _is_number(v: Any) -> bool:
    # nan fails every < and > comparison, so it would slip past range checks
    return _is_int(v) or (isinstance(v, float) and math.isfinite(v))


def int_range(lo: int | None = None, hi: int | None = None) -> Check:
    def check(v):
        if not _is_int(v):
            return "must be an integer"
        if lo is not None and v < lo:
            return f"must be >= {lo}"
        if hi is not None and v > hi:
            return f"must be <= {hi}"
        return None
    return check


def number_range(lo: float | None = None, hi: float | None = None, hi_open: bool = False) -> Check:
    def check(v):
        if not _is_number(v):
            return "must be a number"
        if lo is not None and v < lo:
            return f"must be >= {lo}"
        if hi is not None and (v >= hi if hi_open else v > hi):
            return f"must be {'<' if hi_open else '<='} {hi}"
        return None
    return check


def one_of(*allowed: Any) -> Check:
    def check(v):
        return None if v in allowed and not isinstance(v, bool) else f"must be one of {list(allowed)}"
    return check


def is_bool(v: Any) -> str | None:
    return None if isinstance(v, bool) else "must be true or false"


def non_empty_str(v: Any) -> str | None:
    return None if isinstance(v, str) and v else "must be a non-empty string"


def int_list(length: int, lo: int, hi: int) -> Check:
    item = int_range(lo, hi)

    def check(v):
        if not isinstance(v, list) or len(v) != length:
            return f"must be a list of {length} integers"
        bad = [i for i, x in enumerate(v) if item(x)]
        return f"items {bad} must be integers in {lo}..{hi}" if bad else None
    return check


PERSON_RE = re.compile(r"[a-z0-9_-]{1,32}")


def person_id(v: Any) -> str | None:
    # stored as an influx tag and used to split training data by person
    if isinstance(v, str) and PERSON_RE.fullmatch(v):
        return None
    return "must be 1-32 characters of a-z, 0-9, _ or -"


SESSION_RE = re.compile(r"[a-z0-9_-]{1,64}")


def session_id(v: Any) -> str | None:
    # an influx tag too; the web app makes it unique, e.g. elia-20261202-153012-07
    if isinstance(v, str) and SESSION_RE.fullmatch(v):
        return None
    return "must be 1-64 characters of a-z, 0-9, _ or -"


def number_list(max_len: int) -> Check:
    def check(v):
        if not isinstance(v, list) or len(v) > max_len or not all(map(_is_number, v)):
            return f"must be a list of at most {max_len} numbers"
        return None
    return check


def frames(v: Any) -> str | None:
    if not isinstance(v, list) or not v:
        return "must be a non-empty list of frames"
    for i, frame in enumerate(v):
        if not isinstance(frame, list) or len(frame) != FRAME_LEN or not all(map(_is_number, frame)):
            return f"frame {i} must be a list of {FRAME_LEN} numbers"
    return None


# --- payload schemas: field -> check ---

CONFIG_FIELDS: dict[str, Check] = {
    "sampling_rate_hz": one_of(*SAMPLING_RATES_HZ),
    "window_ms": int_range(100, 5000),
    "pre_trigger_ms": int_range(0, 1000),
    "trigger_dps": number_range(1, 2000),
    "cooldown_ms": int_range(0, 5000),
    "confidence_thr": number_range(0, 1),
    "clutch_hold_ms": int_range(100, 5000),
    "idle_disarm_s": int_range(1, 3600),
    "telemetry_protocol": one_of(*TELEMETRY_PROTOCOLS),
    "telemetry_period_s": int_range(1, 3600),
    "mode": one_of(*DEVICE_MODES),
    "flex_min": int_list(4, 0, ADC_MAX),
    "flex_max": int_list(4, 0, ADC_MAX),
}

SCHEMAS: dict[str, dict[str, Check]] = {
    "event/gesture": {
        "gesture": one_of(*GESTURES),
        "conf": number_range(0, 1),
        "mode": one_of(*MODES),
        "seq": int_range(0),
        "ts": int_range(0),
    },
    "event/clutch": {"armed": is_bool, "ts": int_range(0)},
    "ack": {"seq": int_range(0), "t_agent": int_range(0)},
    "samples": {
        "device": non_empty_str,
        "label": one_of(*RECORD_LABELS),
        "session": session_id,
        "person": person_id,
        "rate_hz": one_of(*SAMPLING_RATES_HZ),
        "frames": frames,
    },
    # result of a calibrate cmd. values: open/fist -> 4 flex counts, still -> 6 gyro offsets in °/s
    # (hand x,y,z then forearm x,y,z), pads -> 1/0 per pad touched (index, middle, 3 slider pads)
    "calibration": {"step": one_of(*CALIBRATE_STEPS), "ok": is_bool, "values": number_list(FRAME_LEN)},
    "metrics": {
        "device": non_empty_str,
        "inference_us": int_range(0),
        "jitter_us": int_range(0),
        "heap": int_range(0),
        "rssi": int_range(-127, 0),
        "battery_v": number_range(0, 5),
    },
}

STATUS_ONLINE_FIELDS: dict[str, Check] = {"online": is_bool, "fw": non_empty_str, "mode": one_of(*DEVICE_MODES)}

CMD_FIELDS: dict[str, dict[str, Check]] = {
    "calibrate": {"step": one_of(*CALIBRATE_STEPS)},
    "record": {"label": one_of(*RECORD_LABELS), "on": is_bool, "person": person_id, "session": session_id},
    "mode": {"value": one_of(*DEVICE_MODES)},
}

ALL_KINDS = tuple(MQTT_KINDS) + ("samples", "metrics")


def _check_fields(payload: dict, fields: dict[str, Check], required: bool) -> list[str]:
    errors = [f"{name}: unexpected field" for name in payload if name not in fields]
    for name, check in fields.items():
        if name not in payload:
            if required:
                errors.append(f"{name}: missing")
            continue
        problem = check(payload[name])
        if problem:
            errors.append(f"{name}: {problem} (got {payload[name]!r})")
    return errors


def _errors(kind: str, payload: dict) -> list[str]:
    if kind == "config/set":  # any subset of the parameters
        return _check_fields(payload, CONFIG_FIELDS, required=False)
    if kind == "config/state":  # always the full set
        errors = _check_fields(payload, CONFIG_FIELDS, required=True)
        if not errors and payload["pre_trigger_ms"] >= payload["window_ms"]:
            errors.append("pre_trigger_ms: must be shorter than window_ms")
        return errors
    if kind == "status":
        if payload == LAST_WILL:  # the broker publishes this when the device drops off
            return []
        return _check_fields(payload, STATUS_ONLINE_FIELDS, required=True)
    if kind == "cmd":
        name = payload.get("cmd")
        if not isinstance(name, str) or name not in CMD_FIELDS:  # a list here can't be a dict key
            return [f"cmd: must be one of {list(CMD_FIELDS)} (got {name!r})"]
        return _check_fields(payload, {"cmd": one_of(name), **CMD_FIELDS[name]}, required=True)
    return _check_fields(payload, SCHEMAS[kind], required=True)


def validate(kind: str, payload: Any) -> dict:
    """returns the payload unchanged, or raises ContractError listing every problem."""
    if kind not in ALL_KINDS:
        raise ContractError(f"unknown payload kind: {kind!r}")
    if not isinstance(payload, dict):
        raise ContractError(f"{kind}: payload must be a json object")
    errors = _errors(kind, payload)
    if errors:
        raise ContractError(f"{kind}: " + "; ".join(errors))
    return payload


def encode(kind: str, payload: dict) -> bytes:
    """validate, then compact json: the esp32 parses it, so small is better."""
    validate(kind, payload)
    return json.dumps(payload, separators=(",", ":"), allow_nan=False).encode()


def _reject_constant(name: str) -> None:
    raise ValueError(f"{name} is not valid json")


def decode(kind: str, raw: bytes | str) -> dict:
    """parse + validate; any bad input ends as ContractError, so callers need only one except."""
    try:
        # python accepts NaN / Infinity by default, but they are not json
        payload = json.loads(raw, parse_constant=_reject_constant)
    except (ValueError, RecursionError) as e:  # ValueError covers JSONDecodeError and bad utf-8
        raise ContractError(f"{kind}: invalid json: {type(e).__name__}: {str(e)[:100]}") from e
    return validate(kind, payload)
