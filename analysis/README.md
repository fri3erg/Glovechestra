# analysis

- training (step 12): `segment.py` (motion trigger, the reference for the firmware), `features.py`,
  `dataset.py` (InfluxDB rows → recordings → windows), `synthetic.py` (fake recordings),
  `train.py` (decision tree + random forest, leave-one-person-out, figures in `out/`)
- export: write the trained model to `firmware/components/model/model.h` (step 13)
- forecasting: baselines, ARIMA and random forest on lags, scored with MAE and MSE (step 16, Matteo)
- `eval/`: one script per experiment in `SPEC.md` §9, each writing a figure and a table (step 18)
