# analysis

- training: load labelled windows from InfluxDB, extract features, train decision tree and random
  forest, leave-one-person-out validation (step 12)
- export: write the trained model to `firmware/components/model/model.h` (step 13)
- forecasting: baselines, ARIMA and random forest on lags, scored with MAE and MSE (step 16, Matteo)
- `eval/`: one script per experiment in `SPEC.md` §9, each writing a figure and a table (step 18)
