"""what a guided recording session asks for, and in what order (PLAN step 11, SPEC.md §5).

pure functions: no mqtt, no web, so they are tested on their own.
"""

import random
from datetime import datetime

from backend.common.contract import CALIBRATE_STEPS, RECORD_LABELS, TRAINED_GESTURES

COUNTDOWN_S = 3  # "3, 2, 1" on screen before each recording
GESTURE_S = 1.5  # one repetition: the gesture starts right after the countdown
NONE_S = 20  # long stretch of everyday movement, cut by the same motion trigger later

INSTRUCTIONS = {
    # recording labels
    "swipe_left": "Move the whole hand to the left, then stop.",
    "swipe_right": "Move the whole hand to the right, then stop.",
    "swipe_up": "Move the whole hand up, then stop.",
    "swipe_down": "Move the whole hand down, then stop.",
    "rotate_cw": "Turn the wrist clockwise, like opening a jar lid the wrong way.",
    "rotate_ccw": "Turn the wrist anticlockwise.",
    "flick_up": "Flick the hand up at the wrist; keep the forearm still.",
    "flick_down": "Flick the hand down at the wrist; keep the forearm still.",
    "none": "Do normal things: type, reach for a cup, scratch, rest. No gestures.",
    # calibrate steps
    "open": "Spread the fingers flat and keep them still.",
    "fist": "Make a firm fist and hold it.",
    "pads": "Touch each pad with the thumb: index tip, middle tip, then the three slider pads.",
    "still": "Rest the hand and forearm on the table, don't move.",
}
assert set(INSTRUCTIONS) == set(RECORD_LABELS) | set(CALIBRATE_STEPS)


def seconds_for(label: str) -> float:
    return NONE_S if label == "none" else GESTURE_S


def record_plan(reps: int, none_reps: int, rng: random.Random) -> list[str]:
    """every gesture `reps` times plus `none_reps` none recordings, shuffled: in a fixed order,
    tiredness and the glove slowly shifting would line up with one label and the model would learn them."""
    plan = [g for g in TRAINED_GESTURES for _ in range(reps)] + ["none"] * none_reps
    rng.shuffle(plan)
    return plan


def session_id(person: str, when: datetime, n: int) -> str:
    """unique across reboots and days: the glove's own counter restarted at 1 after every boot."""
    return f"{person}-{when:%Y%m%d-%H%M%S}-{n:02d}"
