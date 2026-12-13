"""Tests of `converters.arras.openstef` and `_openstef`

The test data are a daily load forecast written by OpenSTEF 4
(`openstef-core`) as CSV and JSON, a versioned forecast with two horizons,
and the same forecast in the layout of OpenSTEF 3 (`data/make_openstef.py`).
The players are run in a model (needs `module tape`, and `module pypower`
or `module powerflow`).
"""

import math
import os
import shutil
from datetime import datetime, timezone

import pytest

from arras.model import Model, ModelError
from arras.runner import Runner

import converters.arras as ca
from converters.arras import openstef
from converters.arras._openstef import (load_forecast, median_column, series, parse_time, parse_horizon,
    player_text, ForecastError)

DATA = os.path.join(os.path.dirname(__file__), "data", "openstef")

def _text(name):
    with open(os.path.join(DATA, name), encoding="utf-8") as fh:
        return fh.read()

def _copy(tmp_path, name):
    return shutil.copy(os.path.join(DATA, name), tmp_path)

UTC = timezone.utc
START = datetime(2026, 1, 1, tzinfo=UTC)

def test_layouts():
    """OpenSTEF 4 CSV and JSON, OpenSTEF 3 CSV"""
    csv4 = load_forecast(_text("forecast_v4.csv"))
    json4 = load_forecast(_text("forecast_v4.json"), "json")
    assert csv4.times == json4.times and len(csv4.times) == 96 and csv4.times[0] == START
    assert csv4.values == json4.values
    assert list(csv4.values) == ["quantile_P05", "quantile_P10", "quantile_P30", "quantile_P50", "quantile_P70",
        "quantile_P90", "quantile_P95", "load"]
    assert median_column(csv4) == "quantile_P50"
    v3 = load_forecast(_text("forecast_v3.csv"))
    assert median_column(v3) == "forecast"
    assert v3.text["customer"][0] == "L1" and v3.horizons[0] == 24.0
    assert "pid" not in v3.values and "tAhead" not in v3.values
    points, notes = series(v3, "forecast")
    assert len(points) == 95 and notes == ["1 missing 'forecast' value(s) skipped"]
    assert [x[1] for x in series(csv4, "quantile_P50")[0]] == [x[1] for x in series(v3, "quantile_P50")[0]]

def test_horizons():
    """Versioned forecasts: the shortest horizon, or the one asked for"""
    data = load_forecast(_text("forecast_v4_horizons.csv"))
    assert data.horizons[:2] == [1.0, 24.0]
    short, notes = series(data, "quantile_P50")
    assert notes == ["forecasts of several horizons: the shortest horizon of each time used"]
    day, notes = series(data, "quantile_P50", 24)
    assert notes == [] and len(short) == len(day) == 96
    assert day[0][1] == pytest.approx(short[0][1] * 1.05, abs=1e-4)
    with pytest.raises(ForecastError, match="at a horizon of 2 h"):
        series(data, "quantile_P50", 2)
    assert parse_horizon("PT1H30M", "horizon") == 1.5
    assert parse_horizon("-1 days +23:00:00", "horizon") == -1.0
    assert parse_horizon(3.6e6, "horizon") == 1.0
    assert parse_horizon("6", "tAhead") == 6.0

def test_times():
    """Time zones and epoch milliseconds"""
    notes = set()
    assert parse_time("2026-01-01T01:00:00+01:00", notes) == START
    assert parse_time(1767225600000, notes) == START
    assert not notes
    assert parse_time("2026-01-01 00:00:00", notes) == START
    assert notes == {"times without a time zone read as UTC"}
    assert player_text([(START, 1.5)], [0.5, 0.5], "x") == "# x\n2026-01-01 00:00:00 UTC,0.75,0.75\n"

@pytest.mark.usefixtures("tape", "pypower")
def test_pypower(tmp_path):
    """A player of the median forecast into a pypower load, run"""
    source = _copy(tmp_path, "forecast_v3.csv")
    m = Model()
    m.read_glm('''clock { timezone "UTC"; starttime "2026-01-01 00:00:00"; stoptime "2026-01-01 06:00:00"; }
module pypower;
object pypower.bus { name "b1"; bus_i 1; type 3; baseKV 13.8; Vm 1; }
object pypower.gen { parent "b1"; Vg 1; }
object pypower.load { name "L1"; parent "b1"; }
''')
    notes = openstef.read(m, source)
    assert notes == ["column 'forecast' played into L1.P.real[MW]",
        "95 value(s) from 2026-01-01 00:00:00 UTC to 2026-01-01 23:45:00 UTC",
        "1 missing 'forecast' value(s) skipped"]
    file = os.path.join(tmp_path, "forecast_v3_forecast.player")
    assert m.get_property("L1_forecast", "file") == file
    with open(file, encoding="utf-8") as fh:
        lines = fh.read().splitlines()
    assert lines[1] == "2026-01-01 00:00:00 UTC,3.4" and len(lines) == 96
    assert Runner(model=m).returncode == 0
    expected = [float(x.split(",")[1]) for x in lines if x.startswith("2026-01-01 06:00:00")][0]
    assert float(m.get_property("L1", "P").split("+")[0]) == pytest.approx(expected)

@pytest.mark.usefixtures("tape", "powerflow")
def test_powerflow(tmp_path):
    """A quantile shared by the phases of a powerflow load"""
    source = _copy(tmp_path, "forecast_v4.json")
    m = Model()
    m.read_glm('''module powerflow;
object load { name "feeder_load"; phases "ABN"; nominal_voltage 7200 V; }
''')
    notes = openstef.read(m, source, parent="feeder_load", column="quantile_P90", unit="kW",
        file=str(tmp_path / "p90.player"), name="p90")
    assert notes[0] == "column 'quantile_P90' played into feeder_load.constant_power_A.real[kW],constant_power_B.real[kW]"
    with open(tmp_path / "p90.player", encoding="utf-8") as fh:
        assert fh.read().splitlines()[1] == "2026-01-01 00:00:00 UTC,1.7756,1.7756"
    assert m.get_property("p90", "parent") == "feeder_load"

@pytest.mark.usefixtures("tape", "pypower")
def test_read(tmp_path):
    """Properties given, the format table, and errors"""
    source = _copy(tmp_path, "forecast_v4.csv")
    m = Model()
    m.read_glm('''module pypower;
object pypower.bus { name "b1"; bus_i 1; type 3; baseKV 13.8; }
object pypower.bus { name "b2"; bus_i 2; type 1; baseKV 13.8; }
''')
    notes = openstef.read(m, source, parent="b2", property="Pd", column="load", horizon=None, name="measured")
    assert notes[0] == "column 'load' played into b2.Pd[MW]"
    assert ca.format_of("forecast.csv") == "openstef"
    with pytest.raises(ModelError, match="names no object of the model"):
        openstef.read(m, source)
    with pytest.raises(ModelError, match="not a pypower or powerflow load"):
        openstef.read(m, source, parent="b1")
    with pytest.raises(ModelError, match="'x' is not in the model"):
        openstef.read(m, source, parent="x")
    with pytest.raises(ModelError, match="column 'P99' is not a value column"):
        openstef.read(m, source, parent="b1", column="P99")
    with pytest.raises(ModelError, match="unable to read"):
        openstef.read(m, str(tmp_path / "missing.csv"))
    with pytest.raises(ModelError, match="unable to write"):
        openstef.read(m, source, parent="b1", property="Pd", file=str(tmp_path / "no" / "x.player"))

def test_errors():
    """Text that is not a forecast"""
    with pytest.raises(ForecastError, match="no time column"):
        load_forecast("a,b\n1,2\n")
    with pytest.raises(ForecastError, match="no value column"):
        load_forecast("timestamp,customer\n2026-01-01,L1\n")
    with pytest.raises(ForecastError, match="no rows"):
        load_forecast("timestamp,x\n")
    with pytest.raises(ForecastError, match="not a time"):
        load_forecast("timestamp,x\nyesterday,1\n")
    with pytest.raises(ForecastError, match="not JSON"):
        load_forecast("{", "json")
    with pytest.raises(ForecastError, match="not a forecast"):
        load_forecast("3", "json")
    with pytest.raises(ForecastError, match="no median"):
        median_column(load_forecast("timestamp,load\n2026-01-01,1\n"))
    records = load_forecast('[{"timestamp": "2026-01-01T00:00:00Z", "forecast": 1}]', "json")
    split = load_forecast('{"columns": ["forecast"], "index": [1767225600000], "data": [[1]]}', "json")
    table = load_forecast('{"schema": {}, "data": [{"timestamp": "2026-01-01T00:00:00Z", "forecast": 1}]}', "json")
    index = load_forecast('{"1767225600000": {"forecast": 1}}', "json")
    assert records.values == split.values == table.values == index.values == {"forecast": [1.0]}
    assert math.isnan(load_forecast("timestamp,forecast,x\n2026-01-01,1,\n2026-01-02,2,a\n").values.get("x", [math.nan])[0])
