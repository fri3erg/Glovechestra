"""fake but plausible recordings, to build and test the training pipeline before real data exists.

accuracy on this data means nothing: the shapes are made up to be learnable. what it does check is
that every stage (cutting, features, models, per-person validation, figures) works end to end.

axes (both imus): x along the forearm, y across the back of the hand, z out of the back of the hand.
- swipes move the whole arm: acceleration push-then-brake, plus the turn at the elbow on both imus
- flicks bend only the wrist: short and strong on the hand, almost nothing on the forearm
- rotations roll the wrist: the hand turns more than the forearm
each person gets their own strength, speed, noise and a small tilt of how the glove sits.
"""

import numpy as np

from analysis.dataset import Clip
from backend.common.contract import RECORD_LABELS, TRAINED_GESTURES

CLIP_S = 1.5  # one repetition after the countdown


def _rest(n: int, rng, noise: float, flex_open: np.ndarray) -> np.ndarray:
    f = np.zeros((n, 16))
    f[:, [2, 8]] = 1.0  # gravity on z, palm down
    f[:, 0:12] += rng.normal(0, 1, (n, 12)) * np.r_[[0.02] * 3, [2.0] * 3, [0.02] * 3, [2.0] * 3] * noise
    f[:, 12:16] = flex_open + rng.normal(0, 10, (n, 4))
    return f


def _tilt(f: np.ndarray, degrees: float) -> np.ndarray:
    """rotate x/y of every imu triple: the glove never sits the same way twice."""
    a = np.radians(degrees)
    rot = np.array([[np.cos(a), -np.sin(a)], [np.sin(a), np.cos(a)]])
    for base in (0, 3, 6, 9):
        f[:, base:base + 2] = f[:, base:base + 2] @ rot.T
    return f


def _gesture(label: str, n: int, amp: float) -> np.ndarray:
    """(n, 12) motion added on top of rest: hand acc, hand gyro, arm acc, arm gyro."""
    t = np.linspace(0, 1, n)
    half, full = np.sin(np.pi * t), np.sin(2 * np.pi * t)  # turn there and stop / push then brake
    g = np.zeros((n, 12))
    sign = -1 if label in ("swipe_left", "swipe_down", "rotate_ccw", "flick_down") else 1
    if label in ("swipe_left", "swipe_right"):
        g[:, 1], g[:, 7] = sign * 1.0 * full, sign * 0.8 * full        # y acceleration
        g[:, 5], g[:, 11] = sign * 150 * half, sign * 120 * half       # yaw at the elbow
    elif label in ("swipe_up", "swipe_down"):
        g[:, 2], g[:, 8] = sign * 1.0 * full, sign * 0.8 * full        # z acceleration
        g[:, 4], g[:, 10] = -sign * 150 * half, -sign * 120 * half     # pitch at the elbow
    elif label in ("rotate_cw", "rotate_ccw"):
        g[:, 3], g[:, 9] = sign * 250 * half, sign * 100 * half        # roll, wrist more than arm
    elif label in ("flick_up", "flick_down"):
        g[:, 4], g[:, 10] = -sign * 320 * half, -sign * 20 * half      # wrist bends, arm stays
        g[:, 2] = sign * 0.6 * full
    return g * amp


DURATION_S = {"swipe": 0.4, "rotate": 0.45, "flick": 0.2}


def _gesture_clip(label, rate, rng, person, seconds=CLIP_S) -> np.ndarray:
    n = int(seconds * rate)
    f = _rest(n, rng, person["noise"], person["flex_open"])
    dur = DURATION_S[label.split("_")[0]] * person["speed"] * rng.uniform(0.9, 1.1)
    k = max(3, int(dur * rate))
    start = int(rng.uniform(0.3, 0.6) * rate)
    f[start:start + k, 0:12] += _gesture(label, k, person["amp"] * rng.uniform(0.9, 1.1))
    return _tilt(f, person["tilt"])


def _none_clip(seconds, rate, rng, person) -> np.ndarray:
    """typing jitter, with a random bigger movement (reaching, drinking, scratching) every few seconds."""
    n = int(seconds * rate)
    f = _rest(n, rng, person["noise"], person["flex_open"])
    f[:, 3:6] += rng.normal(0, 12, (n, 3))  # typing shakes the hand a little
    i = int(rng.uniform(0.5, 2) * rate)
    while i < n:
        k = int(rng.uniform(0.3, 1.2) * rate)
        axis = rng.normal(size=3)
        axis /= np.linalg.norm(axis)
        shape = np.sin(np.pi * np.linspace(0, 1, k))[:, None] * rng.uniform(40, 170)
        end = min(n, i + k)
        f[i:end, 3:6] += (shape * axis)[: end - i]
        f[i:end, 9:12] += (shape * axis * rng.uniform(0.2, 1.0))[: end - i]
        f[i:end, 0:3] += rng.normal(0, 0.15, (end - i, 3))
        i += k + int(rng.uniform(1.5, 4) * rate)
    return _tilt(f, person["tilt"])


def random_person(rng) -> dict:
    """how one person moves and wears the glove."""
    return {"amp": rng.uniform(0.75, 1.3), "speed": rng.uniform(0.8, 1.25),
            "noise": rng.uniform(0.7, 1.5), "tilt": rng.uniform(-15, 15),
            "flex_open": rng.uniform(1200, 2200, 4)}


def recording(label: str, seconds: float, rate_hz: int, rng, person: dict) -> np.ndarray:
    """(n, 16) frames: one repetition 0.3-0.6 s in, then rest; or `none` activity throughout.
    also used by tools/fake_glove.py, so data recorded through the web app can be trained on."""
    if label == "none":
        return _none_clip(seconds, rate_hz, rng, person)
    return _gesture_clip(label, rate_hz, rng, person, seconds)


def synthetic_clips(persons: int = 4, reps: int = 20, seed: int = 0, rate_hz: int = 100,
                    none_seconds: float = 20) -> list[Clip]:
    rng = np.random.default_rng(seed)
    clips = []
    for p in range(1, persons + 1):
        name = f"p{p}"
        person = random_person(rng)
        for label in RECORD_LABELS:
            count = max(1, reps // 4) if label == "none" else reps
            for k in range(count):
                frames = recording(label, none_seconds if label == "none" else CLIP_S, rate_hz, rng, person)
                clips.append(Clip(person=name, session=f"{name}-{label}-{k}", label=label,
                                  rate_hz=rate_hz, frames=frames))
    assert {c.label for c in clips} == set(TRAINED_GESTURES) | {"none"}
    return clips
