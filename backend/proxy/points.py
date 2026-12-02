"""validated payloads -> influxdb points (SPEC.md §6 measurements).

floats are cast with float(): influx fixes a field's type on first write, and json sends 1 for 1.0.
times are set by the proxy on arrival, because the device only knows ms since boot.
"""

from influxdb_client import Point, WritePrecision

FRAME_FIELDS = (
    "hand_ax", "hand_ay", "hand_az", "hand_gx", "hand_gy", "hand_gz",
    "arm_ax", "arm_ay", "arm_az", "arm_gx", "arm_gy", "arm_gz",
    "flex1", "flex2", "flex3", "flex4",
)


def _point(measurement: str, device: str, now_ns: int) -> Point:
    return Point(measurement).tag("device", device).time(now_ns, WritePrecision.NS)


def gesture(device: str, p: dict, now_ns: int) -> Point:
    return (_point("gesture_event", device, now_ns)
            .tag("gesture", p["gesture"]).tag("mode", p["mode"])
            .field("conf", float(p["conf"])).field("seq", p["seq"]))


def clutch(device: str, p: dict, now_ns: int) -> Point:
    return _point("clutch_event", device, now_ns).field("armed", p["armed"])


def status(device: str, p: dict, now_ns: int) -> Point:
    point = _point("device_status", device, now_ns).field("online", p["online"])
    if p["online"]:  # the last will only carries online=false
        point.field("fw", p["fw"]).field("mode", p["mode"])
    return point


def metrics(p: dict, now_ns: int) -> Point:
    return (_point("sys_metrics", p["device"], now_ns)
            .field("inference_us", p["inference_us"]).field("jitter_us", p["jitter_us"])
            .field("heap", p["heap"]).field("rssi", p["rssi"])
            .field("battery_v", float(p["battery_v"])))


def samples(p: dict, now_ns: int) -> list[Point]:
    """one point per frame; the last frame is 'now' and earlier ones step back by the sample period."""
    period_ns = 1_000_000_000 // p["rate_hz"]
    n = len(p["frames"])
    points = []
    for i, frame in enumerate(p["frames"]):
        point = (Point("imu_raw").tag("device", p["device"]).tag("label", p["label"])
                 .tag("session", p["session"]).tag("person", p["person"])
                 .time(now_ns - (n - 1 - i) * period_ns, WritePrecision.NS))
        for name, value in zip(FRAME_FIELDS, frame):
            point.field(name, float(value))
        points.append(point)
    return points


def telemetry_stats(device: str, endpoint: str, protocol: str, payload_bytes: int,
                    wire_bytes: int, now_ns: int) -> Point:
    return (_point("telemetry_stats", device, now_ns)
            .tag("endpoint", endpoint).tag("protocol", protocol)
            .field("payload_bytes", payload_bytes).field("wire_bytes", wire_bytes))
