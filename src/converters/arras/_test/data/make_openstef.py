"""Write the OpenSTEF forecast test files (`openstef/`)

    python make_openstef.py FOLDER

Needs `openstef-core` (4.10.0, with pandas 3.1.2) and `pyyaml`. A
hand-made daily load forecast (96 quarter hours of 2026-01-01, UTC) with
the quantiles of an OpenSTEF model:

- `forecast_v4.csv`: an OpenSTEF 4 `ForecastDataset` (quantile columns and
  the measured `load`), written by `to_pandas().to_csv()`;
- `forecast_v4.json`: the same, written by `to_pandas().to_json()`
  (orient `columns`, epoch milliseconds);
- `forecast_v4_horizons.csv`: a versioned dataset, each time forecast 1 h
  and 24 h ahead (`horizon` column), the 24 h forecast 5 % higher;
- `forecast_v3.csv`: the same forecast in the layout of OpenSTEF 3
  (`openstef.postprocessing.postprocessing`): `forecast`, `stdev`,
  quantiles, `tAhead`, and the prediction job columns (`pid` 307,
  `customer` "L1"), with the index written as `datetime` and one missing
  value.
"""

import math
import os
import sys
from datetime import timedelta

import pandas as pd

from openstef_core.datasets import ForecastDataset

QUANTILES = (0.05, 0.1, 0.3, 0.5, 0.7, 0.9, 0.95)
Z = {0.05: -1.645, 0.1: -1.2816, 0.3: -0.5244, 0.5: 0.0, 0.7: 0.5244, 0.9: 1.2816, 0.95: 1.645}

def profile():
    """Median (MW) and standard deviation of the hand-made daily load"""
    index = pd.date_range("2026-01-01", periods=96, freq="15min", tz="UTC", name="timestamp")
    hours = [t.hour + t.minute / 60 for t in index]
    median = [round(3.0 + 1.2 * math.sin(math.pi * (h - 6) / 12) ** 2 * (h > 6) + 0.4 * math.cos(math.pi * h / 12), 4)
        for h in hours]
    stdev = [round(0.05 + 0.02 * m, 4) for m in median]
    return index, median, stdev

def quantiles(median, stdev, scale=1.0):
    """Quantile columns"""
    return {f"quantile_P{int(q * 100):02d}": [round((m + Z[q] * s) * scale, 4) for m, s in zip(median, stdev)]
        for q in QUANTILES}

def main(folder):
    """Write the files"""
    out = os.path.join(folder, "openstef")
    os.makedirs(out, exist_ok=True)
    index, median, stdev = profile()
    data = pd.DataFrame({**quantiles(median, stdev), "load": [round(m * 1.01, 4) for m in median]}, index=index)
    dataset = ForecastDataset(data, sample_interval=timedelta(minutes=15))
    frame = dataset.to_pandas()
    frame.to_csv(os.path.join(out, "forecast_v4.csv"))
    with open(os.path.join(out, "forecast_v4.json"), "w", encoding="utf-8") as fh:
        fh.write(frame.to_json(date_format="epoch"))
    rows = []
    for ahead, scale in ((timedelta(hours=1), 1.0), (timedelta(hours=24), 1.05)):
        part = pd.DataFrame(quantiles(median, stdev, scale), index=index)
        part["horizon"] = ahead
        rows.append(part)
    versioned = pd.concat(rows).sort_index(kind="stable")
    versioned.index.name = "timestamp"
    ForecastDataset(versioned, sample_interval=timedelta(minutes=15)).to_pandas().to_csv(
        os.path.join(out, "forecast_v4_horizons.csv"))
    v3 = pd.DataFrame({"forecast": median, "stdev": stdev, **quantiles(median, stdev)}, index=index)
    v3.index.name = "datetime"
    v3.iloc[10, 0] = float("nan")
    v3["tAhead"] = 24.0
    v3["pid"] = 307
    v3["customer"] = "L1"
    v3["description"] = "Test substation"
    v3["type"] = "demand"
    v3["algtype"] = "xgb_quantile"
    v3.to_csv(os.path.join(out, "forecast_v3.csv"))

if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(__file__))
