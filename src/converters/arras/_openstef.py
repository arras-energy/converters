# pylint: disable=line-too-long
# (messages and patterns are kept on one line)
"""@private OpenSTEF forecast reader

`load_forecast(text, kind)` reads an OpenSTEF forecast, as pandas writes
an OpenSTEF forecast data frame to CSV (`to_csv()`) or JSON (`to_json()`,
orient `columns`, `index`, `split`, `records`, or `table`), into a
`Forecast`: UTC times, the value columns, a horizon per row when the
forecast has one, and the text columns of OpenSTEF 3 (`pid`, `customer`,
`description`, `type`, `algtype`).

The layouts of OpenSTEF (https://github.com/OpenSTEF/openstef, MPL-2.0):

  - OpenSTEF 4 (`openstef_core.datasets.ForecastDataset.to_pandas()`): a
    `timestamp` index, quantile columns `quantile_PXX` (`quantile_P50`
    the median), and optionally `load` (the measured load), `stdev`, and
    a `horizon` column (a lead time) when the forecast is versioned;
  - OpenSTEF 3 (`openstef.pipeline.create_forecast`): a time index,
    `forecast` (the median), `stdev`, quantile columns `quantile_PXX`,
    optionally `tAhead` (hours ahead) and component forecasts
    (`forecast_solar`, `forecast_wind_on_shore`, `forecast_other`), and
    the prediction job columns `pid`, `customer`, `description`, `type`,
    `algtype`.

Times are read as ISO 8601 text (with an offset, or UTC when it has none)
or epoch milliseconds (pandas JSON); horizons as pandas timedelta text
(`0 days 01:00:00`), ISO 8601 durations (`PT1H`), or hours (`tAhead`).
"""

import csv
import io
import json
import math
import re
from datetime import datetime, timezone

class ForecastError(ValueError):
    """Raised for an unreadable forecast"""

TEXT_COLUMNS = ("pid", "customer", "description", "type", "algtype", "quality")
"""OpenSTEF 3 prediction job columns (text)"""

TIME_COLUMNS = ("timestamp", "datetime", "date", "time", "index", "")
"""Names of the time column, in order of preference"""

HORIZON_COLUMNS = ("horizon", "tAhead", "tahead")

class Forecast: # pylint: disable=too-few-public-methods
    """A forecast: `times` (UTC), `values` by column, `horizons` (hours, or
    `None` per row), `text` by column, and `notes`"""

    def __init__(self):
        self.times:list[datetime] = []
        self.values:dict[str,list[float]] = {}
        self.horizons:list[float|None] = []
        self.text:dict[str,list[str]] = {}
        self.notes:list[str] = []

def parse_time(value, notes:set) -> datetime:
    """A UTC time from ISO 8601 text or epoch milliseconds"""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return datetime.fromtimestamp(value / 1000, tz=timezone.utc)
    text = str(value).strip()
    if re.fullmatch(r"\d{11,14}", text):
        return datetime.fromtimestamp(int(text) / 1000, tz=timezone.utc)
    try:
        when = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as err:
        raise ForecastError(f"'{text}' is not a time") from err
    if when.tzinfo is None:
        notes.add("times without a time zone read as UTC")
        when = when.replace(tzinfo=timezone.utc)
    return when.astimezone(timezone.utc)

def parse_horizon(value, column:str) -> float|None:
    """Hours ahead from a pandas timedelta, an ISO 8601 duration, seconds
    (pandas JSON milliseconds), or hours (`tAhead`)"""
    if value is None or value == "":
        return None
    if column.lower() == "tahead":
        return float(value)
    if isinstance(value, (int, float)):
        return float(value) / 3.6e6   # pandas JSON: milliseconds
    text = str(value).strip()
    match = re.fullmatch(r"(-?\d+) days? \+?(\d+):(\d+):(\d+(?:\.\d+)?)", text)
    if match:
        # pandas: whole days (negative for a negative lead time), then a
        # positive time of day
        days, hours, minutes, seconds = (float(x) for x in match.groups())
        return days * 24 + hours + minutes / 60 + seconds / 3600
    match = re.fullmatch(r"P(?:(\d+(?:\.\d+)?)D)?(?:T(?:(\d+(?:\.\d+)?)H)?(?:(\d+(?:\.\d+)?)M)?(?:(\d+(?:\.\d+)?)S)?)?", text)
    if match and any(match.groups()):
        days, hours, minutes, seconds = (float(x or 0) for x in match.groups())
        return days * 24 + hours + minutes / 60 + seconds / 3600
    try:
        return float(text)
    except ValueError as err:
        raise ForecastError(f"'{text}' is not a horizon") from err

def _number(value) -> float:
    if value is None or value == "":
        return math.nan
    try:
        return float(value)
    except (TypeError, ValueError):
        return math.nan

def _records(text:str, kind:str) -> list[dict]:
    """Rows of a CSV or JSON forecast as dicts"""
    if kind == "csv":
        rows = list(csv.DictReader(io.StringIO(text)))
        if not rows:
            raise ForecastError("the CSV file has no rows")
        return rows
    try:
        data = json.loads(text)
    except json.JSONDecodeError as err:
        raise ForecastError(f"not JSON ({err})") from err
    if isinstance(data, list):                                  # records
        return data
    if not isinstance(data, dict):
        raise ForecastError("the JSON text is not a forecast")
    if "schema" in data and "data" in data:                     # table
        return data["data"]
    if {"columns", "data"} <= set(data):                        # split
        index = data.get("index", [None] * len(data["data"]))
        return [{"": t, **dict(zip(data["columns"], row))} for t, row in zip(index, data["data"])]
    first = next(iter(data.values()), None)
    if isinstance(first, dict):
        keys = list(data)
        if all(_is_time_key(k) for k in keys):                 # index
            return [{"": k, **v} for k, v in data.items()]
        times = list(first)                                     # columns
        return [{"": t, **{c: data[c].get(t) for c in keys}} for t in times]
    raise ForecastError("the JSON text is not a forecast")

def _is_time_key(key:str) -> bool:
    return bool(re.fullmatch(r"\d{11,14}|\d{4}-\d\d-\d\d.*", str(key)))

def load_forecast(text:str, kind:str="csv") -> Forecast: # pylint: disable=too-many-locals,too-many-branches
    """A forecast from CSV (`kind` `csv`) or JSON (`json`) text

    Exceptions
    ----------
    - `ForecastError`: the text has no time column or no value column, or
      a time or a horizon is not valid
    """
    rows = _records(text, kind)
    columns = list(dict.fromkeys(k for row in rows for k in row))
    time_column = next((c for name in TIME_COLUMNS for c in columns if c.lower() == name), None)
    if time_column is None:
        raise ForecastError(f"no time column (one of {', '.join(repr(x) for x in TIME_COLUMNS if x)})")
    horizon = next((c for c in columns if c in HORIZON_COLUMNS), None)
    out = Forecast()
    notes:set[str] = set()
    names = [c for c in columns if c not in (time_column, horizon)]
    for name in names:
        if name in TEXT_COLUMNS:
            out.text[name] = []
        else:
            out.values[name] = []
    for row in rows:
        out.times.append(parse_time(row.get(time_column), notes))
        out.horizons.append(parse_horizon(row.get(horizon), horizon) if horizon else None)
        for name, column in out.text.items():
            column.append("" if row.get(name) is None else str(row.get(name)))
        for name, numbers in out.values.items():
            numbers.append(_number(row.get(name)))
    out.values = {k: v for k, v in out.values.items() if any(not math.isnan(x) for x in v)}
    if not out.values:
        raise ForecastError("no value column")
    out.notes = sorted(notes)
    return out

def median_column(forecast:Forecast) -> str:
    """The column of the median forecast: `forecast` (OpenSTEF 3), else
    `quantile_P50`

    Exceptions
    ----------
    - `ForecastError`: the forecast has neither
    """
    for name in ("forecast", "quantile_P50"):
        if name in forecast.values:
            return name
    raise ForecastError(f"no median forecast column ('forecast' or 'quantile_P50'): give one of {', '.join(forecast.values)}")

def series(forecast:Forecast, column:str, horizon:float|None=None) -> tuple[list[tuple[datetime,float]],list[str]]:
    """The values of a column by time, one value per time: at the given
    horizon (hours), or at the shortest horizon of each time

    Exceptions
    ----------
    - `ForecastError`: the column is not a value column, or no row has the
      horizon
    """
    if column not in forecast.values:
        raise ForecastError(f"column '{column}' is not a value column of the forecast (use {', '.join(forecast.values)})")
    notes = []
    best:dict[datetime,tuple[float,float]] = {}
    skipped = 0
    for when, ahead, value in zip(forecast.times, forecast.horizons, forecast.values[column]):
        if horizon is not None and (ahead is None or abs(ahead - horizon) > 1e-9):
            continue
        if math.isnan(value):
            skipped += 1
            continue
        key = ahead if ahead is not None else 0.0
        if when not in best or key < best[when][0]:
            best[when] = (key, value)
    if horizon is not None and not best:
        raise ForecastError(f"no '{column}' value at a horizon of {horizon:g} h")
    per_time:dict[datetime,int] = {}
    for when, ahead in zip(forecast.times, forecast.horizons):
        if ahead is not None:
            per_time[when] = per_time.get(when, 0) + 1
    if horizon is None and any(n > 1 for n in per_time.values()):
        notes.append("forecasts of several horizons: the shortest horizon of each time used")
    if skipped:
        notes.append(f"{skipped} missing '{column}' value(s) skipped")
    return sorted((t, v) for t, (_, v) in best.items()), notes

def player_text(points:list[tuple[datetime,float]], scales:list[float], header:str="") -> str:
    """The text of a `tape` player file: one line per time, `TIME UTC`,
    then the value times each scale"""
    lines = [f"# {header}"] if header else []
    for when, value in points:
        values = ",".join(f"{value * s:.10g}" for s in scales)
        lines.append(f"{when.strftime('%Y-%m-%d %H:%M:%S')} UTC,{values}")
    return "\n".join(lines) + "\n"
