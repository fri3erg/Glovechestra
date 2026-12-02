"""motion-triggered windows: the reference the firmware's recognizer must match (SPEC.md §7).

the device keeps a ring buffer of frames. when the hand gyro magnitude reaches trigger_dps it takes
one window that starts pre_trigger_ms before that sample and lasts window_ms, classifies it once,
and ignores the gyro until the window has ended plus cooldown_ms. training cuts recordings with this
same function, so the model learns from exactly the windows the device will see.
"""

import math
from dataclasses import dataclass

import numpy as np

HAND_GYRO = slice(3, 6)  # frame layout: hand acc 0-2, hand gyro 3-5, arm acc 6-8, arm gyro 9-11, flex 12-15


@dataclass(frozen=True)
class Trigger:
    window_ms: int
    pre_trigger_ms: int
    trigger_dps: float
    cooldown_ms: int

    @classmethod
    def from_config(cls, cfg: dict) -> "Trigger":
        return cls(cfg["window_ms"], cfg["pre_trigger_ms"], cfg["trigger_dps"], cfg["cooldown_ms"])

    def samples(self, rate_hz: int) -> tuple[int, int, int]:
        """(window, pre, cooldown) in samples, rounded up so nothing gets shorter than asked."""
        def n(ms: int) -> int:
            return math.ceil(ms * rate_hz / 1000)
        return n(self.window_ms), n(self.pre_trigger_ms), n(self.cooldown_ms)


def gyro_magnitude(frames: np.ndarray) -> np.ndarray:
    """|ω| of the hand imu in °/s, one value per frame. the forearm gyro is left out on purpose:
    walking or moving the whole arm shouldn't start a window by itself."""
    return np.linalg.norm(frames[:, HAND_GYRO], axis=1)


def segment(frames: np.ndarray, rate_hz: int, trigger: Trigger) -> list[tuple[int, int]]:
    """[(start, end), ...] sample indexes of each triggered window, end exclusive.

    a plain loop on purpose: it reads like the c version will, one sample at a time."""
    window, pre, cooldown = trigger.samples(rate_hz)
    after = window - pre
    magnitude = gyro_magnitude(frames)
    windows = []
    next_allowed = 0
    for i, m in enumerate(magnitude):
        if i < next_allowed or m < trigger.trigger_dps:
            continue
        if i - pre < 0 or i + after > len(frames):
            # the recording started or ended mid-motion: no full window here. the device never hits
            # this, its ring buffer always has history; keep looking, no cooldown
            continue
        windows.append((i - pre, i + after))
        next_allowed = i + after + cooldown
    return windows
