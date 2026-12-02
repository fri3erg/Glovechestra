# 12 – Training pipeline

## What it does

`python -m analysis.train` turns labelled recordings into two gesture classifiers, a decision tree
and a random forest, and measures how well each works on a person it was not trained on. It writes
the confusion matrices and tables for the report, plus the trained models that step 13 converts to C
for the glove. Until real recordings exist it runs on synthetic ones, which check the pipeline but say
nothing about real accuracy.

## How it works

```
InfluxDB imu_raw ──load_influx()──▶ rows ──clips_from_frame()──▶ recordings (one per session)
  (or synthetic_clips())                                              │
                                                                      ▼  segment()   motion trigger
                                    gesture recording → first window,  none → every window
                                                                      │
                                                                      ▼  extract()   114 features
                                                     X, y, groups (= person)
                                                                      │
                     LeaveOneGroupOut: for each person, train on the others, test on them
                                                                      │
                     accuracy, macro F1, per-person, per-class F1, confusion matrix, model size
                                                                      │
                     analysis/out/: metrics.json, results.csv, per_class_f1.csv, dataset.csv,
                                    confusion_*.png, model_*.joblib (trained on everyone)
```

1. `segment.py` – `Trigger` holds the four device settings (from `DEFAULT_CONFIG`). `segment()` walks
   the samples one by one. When the hand gyro magnitude reaches `trigger_dps`, it cuts
   `[i − pre, i − pre + window)` and ignores the gyro until that window has ended plus the cooldown.
   A crossing too near the start or end of a recording is skipped without starting a cooldown.
2. `features.py` – 18 channels (hand, forearm, hand minus forearm) × 6 statistics (mean, std,
   min, max, energy, peak-to-peak) + 6 hand axis correlations = 114 numbers per window.
3. `dataset.py` – groups InfluxDB rows by person and session into recordings. It recovers the sample
   rate from the timestamps, cuts each recording and builds `X`, `y` and `groups`. Gesture recordings
   that never trigger are counted in `dropped`.
4. `synthetic.py` – made-up recordings with a distinct motion per gesture, and a different strength,
   speed, noise and glove tilt per person.
5. `train.py` – `make_models()`, `evaluate()`, `write_report()`, `save_models()`.

## Why it is built this way

- **Motion-triggered windows instead of 1 s sliding windows.** A sliding window with 50% overlap
  recognizes a swipe 0.5–1.5 s after it happens. Triggering on motion classifies once, about 0.5 s
  after the gesture starts. The glove also does no classification work while the hand is still.
- **One function for training and the glove.** The model only works if the glove cuts windows exactly
  as the training data was cut. `segment.py` is a plain loop so it ports line by line to C, and step
  13 tests the C version against it.
- **Leave-one-person-out.** A random train/test split would put windows from the same person, even the
  same session, on both sides, and report inflated accuracy. Holding out a whole person answers
  "will it work for the examiner?".
- **`class_weight="balanced"`.** A `none` recording gives several windows while a gesture gives one.
  Without balancing, the model would lean towards `none`.
- **Size limits** (tree depth 10; forest of 30 trees at depth 8). Every node becomes C code on the
  ESP32, so `nodes` is reported next to accuracy: the tree had 19 nodes and the forest about 750 on
  synthetic data.
- **The forearm gyro doesn't trigger.** Moving the whole arm (walking, reaching) shouldn't start a
  window by itself. The hand gyro does, and the hand-minus-forearm features tell a wrist flick from an
  arm swipe.
- **No flex features.** Hand shapes are handled by flex thresholds, and flex values differ a lot
  between hands, which would hurt the leave-one-person-out results.

## Results so far

On synthetic data (4 persons × 30 repetitions): tree 99.6%, forest 100%. That only shows the
pipeline works, because the made-up gestures are easy by construction. I also posted synthetic
recordings to the proxy over HTTP and trained from InfluxDB: all 198 recordings came back intact.
Real numbers need real recordings (step 11's Record page).

## Exam questions

1. *Why leave-one-person-out instead of a random split?* Windows from one person, and the same
   session, are very similar. A random split tests on near-copies of the training data. Holding out a
   person measures what happens with a new user.
2. *What triggers a window, and why not the forearm?* The hand gyro magnitude crossing `trigger_dps`.
   Arm-only movement (walking, reaching) shouldn't start a classification.
3. *Why must the firmware use the same segmentation code?* The model learned from windows cut a certain
   way. Windows shifted or of a different length look like different gestures to it.
4. *What does `class_weight="balanced"` fix?* Unequal class counts: `none` recordings produce many
   windows, so errors on rare classes are weighted up.
5. *Why report the node count?* Each node becomes code and flash on the ESP32. A more accurate but much
   larger forest may not fit or may be too slow, which step 13 measures.

## Try it

Run `python -m analysis.train --source synthetic --trigger-dps 300`. Many gesture recordings no
longer trigger: look at `dropped_clips` in `analysis/out/dataset.csv`. Which gestures disappear first,
and why? (Hint: compare their peak rates in `synthetic.py`.)
