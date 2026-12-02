"""recordings -> training examples.

a clip is one recording (one session): a single gesture repetition, or a stretch of "none" activity.
each clip is cut with the motion trigger; a gesture clip gives its first window, a none clip all of
its windows. person is kept as the group for leave-one-person-out validation.
"""

from collections import Counter
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from analysis.features import FEATURE_NAMES, extract
from analysis.segment import Trigger, segment
from backend.common.contract import FRAME_FIELDS, SAMPLING_RATES_HZ


@dataclass
class Clip:
    person: str
    session: str
    label: str
    rate_hz: int
    frames: np.ndarray  # (n, 16)


@dataclass
class Dataset:
    X: np.ndarray  # (n_examples, n_features)
    y: np.ndarray  # labels
    groups: np.ndarray  # person of each example
    dropped: dict[str, int] = field(default_factory=dict)  # gesture clips with no trigger, per label


def _rate_from_times(times: pd.Series) -> int:
    """the proxy spaces frames by exactly 1/rate, so the median gap gives the rate back."""
    gap_s = times.sort_values().diff().dropna().median().total_seconds()
    measured = 1 / gap_s
    return min(SAMPLING_RATES_HZ, key=lambda r: abs(r - measured))


def clips_from_frame(df: pd.DataFrame) -> list[Clip]:
    """rows of imu_raw (one per frame, columns _time, person, session, label + frame fields) -> clips."""
    clips = []
    for (person, session), rows in df.groupby(["person", "session"], sort=True):
        labels = rows["label"].unique()
        if len(labels) != 1:
            raise ValueError(f"session {session} of {person} has more than one label: {list(labels)}")
        rows = rows.sort_values("_time")
        clips.append(Clip(person=person, session=session, label=labels[0],
                          rate_hz=_rate_from_times(rows["_time"]),
                          frames=rows[list(FRAME_FIELDS)].to_numpy(dtype=float)))
    return clips


def build_examples(clips: list[Clip], trigger: Trigger) -> Dataset:
    X, y, groups = [], [], []
    dropped = Counter()
    for clip in clips:
        windows = segment(clip.frames, clip.rate_hz, trigger)
        if clip.label != "none":
            if not windows:
                dropped[clip.label] += 1  # the gesture was too gentle to trigger: report, don't guess
                continue
            windows = windows[:1]  # one repetition per clip; the device would classify its first window
        for start, end in windows:
            X.append(extract(clip.frames[start:end]))
            y.append(clip.label)
            groups.append(clip.person)
    X = np.array(X) if X else np.empty((0, len(FEATURE_NAMES)))
    return Dataset(X, np.array(y), np.array(groups), dict(dropped))


def load_influx(url: str, token: str, org: str, bucket: str, start: str = "-3650d") -> pd.DataFrame:
    """every imu_raw frame, one row per frame (fields pivoted into columns)."""
    from influxdb_client import InfluxDBClient

    query = f'''
from(bucket: "{bucket}")
  |> range(start: {start})
  |> filter(fn: (r) => r._measurement == "imu_raw")
  |> pivot(rowKey: ["_time"], columnKey: ["_field"], valueColumn: "_value")
  |> drop(columns: ["_start", "_stop", "_measurement"])
'''
    with InfluxDBClient(url=url, token=token, org=org, timeout=120_000) as client:
        result = client.query_api().query_data_frame(query)
    if isinstance(result, list):  # one frame per table when the series differ
        result = pd.concat(result, ignore_index=True) if result else pd.DataFrame()
    return result
