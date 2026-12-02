"""window -> feature vector (SPEC.md §7). step 13 ports this to c, so it stays plain arithmetic.

channels: hand imu (6), forearm imu (6), and hand minus forearm (6), which isolates the wrist's own
motion from the whole arm moving. flex sensors are left out: hand shapes are recognized by flex
thresholds, and flex readings differ a lot between people.
"""

import numpy as np

AXES = ("ax", "ay", "az", "gx", "gy", "gz")
CHANNELS = [f"hand_{a}" for a in AXES] + [f"arm_{a}" for a in AXES] + [f"rel_{a}" for a in AXES]
STATS = ("mean", "std", "min", "max", "energy", "ptp")
CORRELATIONS = [f"hand_{s}_corr_{p}" for s in ("acc", "gyro") for p in ("xy", "xz", "yz")]
FEATURE_NAMES = [f"{ch}_{st}" for ch in CHANNELS for st in STATS] + CORRELATIONS


def _corr(a: np.ndarray, b: np.ndarray) -> float:
    """pearson correlation; 0 when an axis doesn't move (the formula would divide by zero)."""
    sa, sb = a.std(), b.std()
    if sa == 0 or sb == 0:
        return 0.0
    return float(((a - a.mean()) * (b - b.mean())).mean() / (sa * sb))


def extract(window: np.ndarray) -> np.ndarray:
    """window: (n_samples, 16) frames -> (114,) features in FEATURE_NAMES order."""
    hand, arm = window[:, 0:6], window[:, 6:12]
    channels = np.hstack([hand, arm, hand - arm])  # (n, 18)
    stats = np.stack([
        channels.mean(axis=0),
        channels.std(axis=0),  # population std (ddof=0), like a simple c loop
        channels.min(axis=0),
        channels.max(axis=0),
        (channels ** 2).mean(axis=0),  # energy
        channels.max(axis=0) - channels.min(axis=0),  # peak to peak
    ], axis=1)  # (18, 6): row per channel, matching FEATURE_NAMES
    corrs = [_corr(hand[:, base + i], hand[:, base + j])
             for base in (0, 3) for i, j in ((0, 1), (0, 2), (1, 2))]
    return np.concatenate([stats.ravel(), corrs])
