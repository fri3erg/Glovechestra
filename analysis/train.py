"""train and evaluate the gesture classifiers (PLAN step 12, SPEC.md §7 and §9).

    python -m analysis.train --source synthetic        # pipeline check, numbers mean nothing
    python -m analysis.train --source influx           # real recordings, settings from .env

leave-one-person-out: train on everyone but one person, test on that person, repeat for each. it
answers the question that matters for a glove: does it work for someone it has never seen?
writes metrics, tables and confusion matrices to analysis/out/, plus the final models (trained on
everyone) for the c export in step 13.
"""

import argparse
import json
import os
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.base import clone
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import accuracy_score, confusion_matrix, f1_score
from sklearn.model_selection import LeaveOneGroupOut
from sklearn.tree import DecisionTreeClassifier

from analysis.dataset import Dataset, build_examples
from analysis.features import FEATURE_NAMES
from analysis.segment import Trigger
from backend.common import contract as c

LABELS = list(c.TRAINED_GESTURES) + ["none"]
OUT = Path(__file__).parent / "out"


def make_models() -> dict:
    """sizes picked for the esp32: depth limits keep the exported c code to a few tens of kb.
    class_weight=balanced because none clips give many more windows than gesture clips."""
    return {
        "tree": DecisionTreeClassifier(max_depth=10, min_samples_leaf=2, class_weight="balanced",
                                       random_state=0),
        "forest": RandomForestClassifier(n_estimators=30, max_depth=8, min_samples_leaf=2,
                                         class_weight="balanced", random_state=0, n_jobs=-1),
    }


def _nodes(model) -> int:
    trees = model.estimators_ if hasattr(model, "estimators_") else [model]
    return int(sum(t.tree_.node_count for t in trees))


def evaluate(ds: Dataset, models: dict) -> dict:
    persons = sorted(set(ds.groups))
    if len(persons) < 2:
        raise ValueError(f"leave-one-person-out needs at least 2 persons, got {persons}")
    results = {}
    for name, model in models.items():
        y_pred = np.empty_like(ds.y)
        per_person = {}
        for train, test in LeaveOneGroupOut().split(ds.X, ds.y, ds.groups):
            fitted = clone(model).fit(ds.X[train], ds.y[train])
            y_pred[test] = fitted.predict(ds.X[test])
            per_person[str(ds.groups[test][0])] = float(accuracy_score(ds.y[test], y_pred[test]))
        f1s = f1_score(ds.y, y_pred, labels=LABELS, average=None, zero_division=0)
        final = clone(model).fit(ds.X, ds.y)  # on everyone: the one that goes on the glove
        results[name] = {
            "accuracy": float(accuracy_score(ds.y, y_pred)),
            "macro_f1": float(f1_score(ds.y, y_pred, labels=LABELS, average="macro", zero_division=0)),
            "per_person": per_person,
            "per_class_f1": dict(zip(LABELS, map(float, f1s))),
            "confusion": confusion_matrix(ds.y, y_pred, labels=LABELS).tolist(),
            "nodes": _nodes(final),
            "model": final,
        }
    return results


def _plot_confusion(path: Path, name: str, matrix: list) -> None:
    import matplotlib
    matplotlib.use("Agg")  # no window: files only
    import matplotlib.pyplot as plt

    m = np.array(matrix, dtype=float)
    rows = m.sum(axis=1, keepdims=True)
    norm = np.divide(m, rows, out=np.zeros_like(m), where=rows > 0)  # each true class sums to 1
    fig, ax = plt.subplots(figsize=(7, 6))
    ax.imshow(norm, cmap="Blues", vmin=0, vmax=1)
    ax.set_xticks(range(len(LABELS)), LABELS, rotation=45, ha="right")
    ax.set_yticks(range(len(LABELS)), LABELS)
    ax.set_xlabel("predicted")
    ax.set_ylabel("true")
    ax.set_title(f"{name}: leave-one-person-out")
    for i in range(len(LABELS)):
        for j in range(len(LABELS)):
            if m[i, j]:
                ax.text(j, i, int(m[i, j]), ha="center", va="center",
                        color="white" if norm[i, j] > 0.5 else "black", fontsize=8)
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)


def write_report(out: Path, ds: Dataset, results: dict) -> None:
    out.mkdir(parents=True, exist_ok=True)
    plain = {name: {k: v for k, v in r.items() if k != "model"} for name, r in results.items()}
    (out / "metrics.json").write_text(json.dumps(plain, indent=2))
    pd.DataFrame([{"model": n, "accuracy": r["accuracy"], "macro_f1": r["macro_f1"], "nodes": r["nodes"],
                   **{f"acc_{p}": a for p, a in r["per_person"].items()}}
                  for n, r in results.items()]).to_csv(out / "results.csv", index=False)
    pd.DataFrame({n: r["per_class_f1"] for n, r in results.items()}).to_csv(out / "per_class_f1.csv")
    counts = pd.crosstab(pd.Series(ds.y, name="label"), pd.Series(ds.groups, name="person"))
    counts["dropped_clips"] = [ds.dropped.get(label, 0) for label in counts.index]
    counts.to_csv(out / "dataset.csv")
    for name, r in results.items():
        _plot_confusion(out / f"confusion_{name}.png", name, r["confusion"])


def save_models(out: Path, results: dict, trigger: Trigger) -> None:
    import joblib

    for name, r in results.items():
        joblib.dump({"model": r["model"], "labels": LABELS, "features": FEATURE_NAMES,
                     "trigger": trigger.__dict__}, out / f"model_{name}.joblib")


def main() -> None:
    p = argparse.ArgumentParser(description="train and evaluate the gesture classifiers")
    p.add_argument("--source", choices=("synthetic", "influx"), default="synthetic")
    p.add_argument("--out", type=Path, default=OUT)
    p.add_argument("--persons", type=int, default=4, help="synthetic only")
    p.add_argument("--reps", type=int, default=30, help="synthetic only: repetitions per gesture")
    p.add_argument("--seed", type=int, default=0, help="synthetic only")
    for key in ("window_ms", "pre_trigger_ms", "cooldown_ms"):
        p.add_argument(f"--{key.replace('_', '-')}", type=int, default=c.DEFAULT_CONFIG[key])
    p.add_argument("--trigger-dps", type=float, default=c.DEFAULT_CONFIG["trigger_dps"])
    args = p.parse_args()

    trigger = Trigger(args.window_ms, args.pre_trigger_ms, args.trigger_dps, args.cooldown_ms)
    if args.source == "synthetic":
        from analysis.synthetic import synthetic_clips
        clips = synthetic_clips(persons=args.persons, reps=args.reps, seed=args.seed)
    else:
        from dotenv import load_dotenv
        from analysis.dataset import clips_from_frame, load_influx
        load_dotenv()
        clips = clips_from_frame(load_influx(os.environ["INFLUXDB_URL"], os.environ["INFLUXDB_TOKEN"],
                                             os.environ["INFLUXDB_ORG"], os.environ["INFLUXDB_BUCKET"]))

    ds = build_examples(clips, trigger)
    print(f"{len(clips)} recordings -> {len(ds.y)} windows from {len(set(ds.groups))} persons"
          + (f"; dropped (no trigger): {ds.dropped}" if ds.dropped else ""))
    results = evaluate(ds, make_models())
    write_report(args.out, ds, results)
    save_models(args.out, results, trigger)
    for name, r in results.items():
        per = ", ".join(f"{k} {v:.2f}" for k, v in r["per_person"].items())
        print(f"{name:6} accuracy {r['accuracy']:.3f}  macro F1 {r['macro_f1']:.3f}  "
              f"nodes {r['nodes']}  per person: {per}")
    print(f"written to {args.out}")


if __name__ == "__main__":
    main()
