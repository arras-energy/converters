# pylint: disable=line-too-long
# (doctest output and messages are kept on one line)
"""OpenSTEF forecast (`.csv`, `.json`) import for `arras.model.Model`

`read(model, source)` adds an OpenSTEF load forecast to a model as a
`tape` player that plays the forecast into a load of the model: the
forecast values are written to a player file, and a `player` object whose
parent is the load reads it. OpenSTEF forecasts are an input format only:
there is no `write()`.

Syntax
------

    from arras.model import Model
    import converters.arras.openstef as openstef
    m = Model()
    m.read("feeder.glm")
    notes = openstef.read(m, "forecast.csv", parent="load_12")
    notes = openstef.read(m, "forecast.csv", parent="load_12", column="quantile_P90",
        file="load_12_P90.player", name="load_12_P90")

Description
-----------

Given an OpenSTEF forecast written by pandas (`to_csv()`, or `to_json()`
in any orient), `read(model, source, parent, property, column, unit,
horizon, file, name)` is expected to satisfy:

1. The forecast is read as the parser (`converters.arras._openstef`)
   describes: the time column, the value columns (`quantile_PXX`,
   `forecast`, `stdev`, `load`, component forecasts), and the horizon of
   each row (`horizon` or `tAhead`). pandas and OpenSTEF need not be
   installed.
2. The column played is `column`, by default the median forecast
   (`forecast`, else `quantile_P50`). A forecast with several horizons
   gives the value at `horizon` (hours) when it is given, else the value
   at the shortest horizon of each time; missing values are skipped.
3. The load is `parent`, by default the object of the model named as the
   forecast's `customer`, `description`, or `pid` (OpenSTEF 3). The
   property played is `property` (with an optional `[UNIT]`), by default
   the active power of the load: `P.real` of a `pypower` load, or the
   `constant_power_X.real` of each phase X of a `powerflow` load, the
   forecast shared equally by its phases. Values are in `unit` (default
   `MW`, as OpenSTEF forecasts usually are), converted by the player to
   the unit of the property.
4. The player file is `file`, by default the source file name with the
   column and `.player` (`forecast.csv` → `forecast_quantile_P50.player`),
   in the source's folder: one line per time, `YYYY-MM-DD HH:MM:SS UTC`
   then the values. The `player` object (module `tape`) is named `name`,
   by default `PARENT_COLUMN`.
5. The returned notes list how the forecast was read: the column, the
   load and property, the number of values and the time range, and what
   was changed or skipped.

What is not promised
--------------------

- Only one column is played by a call: call `read()` again for other
  quantiles (with other `file` and `name`).
- Reactive power is not forecast by OpenSTEF and is not played.
- Parquet files are not read (pandas can write the same data frame to
  CSV); nor are OpenSTEF databases.

Examples
--------

    >>> import os, tempfile, shutil
    >>> from arras.model import Model
    >>> import converters.arras.openstef as openstef
    >>> folder = tempfile.mkdtemp()
    >>> _ = shutil.copy("src/converters/arras/_test/data/openstef/forecast_v4.csv", folder)
    >>> m = Model()
    >>> m.read_glm('''module pypower;
    ... object pypower.bus { name "b1"; bus_i 1; type 3; baseKV 13.8; }
    ... object pypower.load { name "L1"; parent "b1"; }''')
    >>> openstef.read(m, os.path.join(folder, "forecast_v4.csv"), parent="L1")[:2]
    ["column 'quantile_P50' played into L1.P.real[MW]", '96 value(s) from 2026-01-01 00:00:00 UTC to 2026-01-01 23:45:00 UTC']
    >>> m.get_property("L1_quantile_P50", "property")
    'P.real[MW]'
    >>> shutil.rmtree(folder)

References
----------

- OpenSTEF (https://github.com/OpenSTEF/openstef), MPL-2.0: forecast data
  frames of OpenSTEF 3 and OpenSTEF 4 (`openstef_core.datasets`)
- arras-tape: the `player` class and its file format
"""

import os

from arras.model import Model, ModelError

from converters.arras._openstef import load_forecast, median_column, series, player_text, ForecastError

def _parent(model:Model, forecast, parent:str|None) -> str:
    if parent is not None:
        if parent not in model.objects:
            raise ModelError(f"object '{parent}' is not in the model")
        return parent
    for key in ("customer", "description", "pid"):
        for value in dict.fromkeys(forecast.text.get(key, [])):
            if value and value in model.objects:
                return value
    raise ModelError("the forecast names no object of the model (customer, description, or pid): give parent")

def _property(model:Model, parent:str, prop:str|None, unit:str) -> tuple[str,list[float]]:
    """The player property and the share of the value of each column"""
    if prop is not None:
        names = [x.strip() for x in prop.split(",")]
        return ",".join(x if "[" in x else f"{x}[{unit}]" for x in names), [1 / len(names)] * len(names)
    oclass = model.get_object(parent).oclass
    def has(key):
        return Model.property_type(oclass, key) is not None
    if has("P") and has("Z") and has("I"):
        return f"P.real[{unit}]", [1.0]
    if has("constant_power_A"):
        phases = [p for p in "ABC" if p in str(model.get_property(parent, "phases") or "ABC").upper()]
        return ",".join(f"constant_power_{p}.real[{unit}]" for p in phases), [1 / len(phases)] * len(phases)
    raise ModelError(f"object '{parent}' is not a pypower or powerflow load: give property")

def read(model:Model, source:str, parent:str|None=None, property:str|None=None, # pylint: disable=redefined-builtin,too-many-arguments,too-many-positional-arguments,too-many-locals
        column:str|None=None, unit:str="MW", horizon:float|None=None, file:str|None=None,
        name:str|None=None) -> list[str]:
    """Add an OpenSTEF forecast to a model as a player of a load

    Arguments
    ---------
    - `model`: the model to add to (`arras.model.Model`)
    - `source`: forecast file name (`.csv`, or `.json`)
    - `parent`: the load (default: the object named in the forecast)
    - `property`: the property played, `NAME[UNIT]`, or names separated
      by `,` that share the value (default: the active power of the load)
    - `column`: the forecast column (default: `forecast` or `quantile_P50`)
    - `unit`: the unit of the forecast values (default `MW`)
    - `horizon`: hours ahead of the forecast to play (default: the
      shortest of each time)
    - `file`: the player file to write (default: beside the source)
    - `name`: the player object's name (default: `PARENT_COLUMN`)

    Returns
    -------
    - `list[str]`: notes on how the forecast was read

    Exceptions
    ----------
    - `arras.model.ModelError`: the file cannot be read or written or is
      not an OpenSTEF forecast, the column or horizon is not in it, the
      load is not found, or `module tape` cannot be loaded
    """
    try:
        with open(source, "r", encoding="utf-8-sig") as fh:
            text = fh.read()
    except (OSError, UnicodeDecodeError) as err:
        raise ModelError(f"unable to read '{source}' ({err})") from err
    kind = "json" if text.lstrip().startswith(("{", "[")) else "csv"
    try:
        forecast = load_forecast(text, kind)
        column = column or median_column(forecast)
        points, notes = series(forecast, column, horizon)
    except ForecastError as err:
        raise ModelError(f"invalid OpenSTEF forecast: {err}") from err
    if not points:
        raise ModelError(f"the forecast has no '{column}' values")
    parent = _parent(model, forecast, parent)
    prop, scales = _property(model, parent, property, unit)
    if file is None:
        stem = os.path.splitext(source)[0]
        file = f"{stem}_{column}.player"
    try:
        with open(file, "w", encoding="utf-8") as fh:
            fh.write(player_text(points, scales, f"OpenSTEF forecast '{column}' of {os.path.basename(source)} ({unit})"))
    except OSError as err:
        raise ModelError(f"unable to write '{file}' ({err})") from err
    model.load_module("tape")
    name = name or f"{parent}_{column}"
    model.add_objects([{"class": "tape.player", "name": name, "parent": parent, "property": prop, "file": file}])
    first, last = points[0][0], points[-1][0]
    return [f"column '{column}' played into {parent}.{prop}",
        f"{len(points)} value(s) from {first:%Y-%m-%d %H:%M:%S} UTC to {last:%Y-%m-%d %H:%M:%S} UTC"] \
        + forecast.notes + notes
