"""Tests of `converters.arras.etap` and `_etap`

The test data are a hand-made six-bus network in the layout of an ETAP
load flow report (`data/make_etap.py`), as an Excel workbook and as text,
with a LOAD FLOW REPORT page of its PYPOWER power flow (needs `pypower8`).
"""

import csv
import os

import pytest

from arras.model import Model, ModelError

import converters.arras as ca
from converters.arras import etap
from converters.arras._etap import text_rows, sheet_rows, load_report, report_to_ppc, EtapError, is_number
from converters.arras._test.test_powsybl import solve

DATA = os.path.join(os.path.dirname(__file__), "data", "etap")

def _path(name):
    return os.path.join(DATA, name)

def _text(name):
    with open(_path(name), encoding="utf-8") as fh:
        return fh.read()

def _ppc(name):
    return report_to_ppc(load_report(etap._rows(_path(name)))) # pylint: disable=protected-access

NOTES = ["1 bus(es) with constant current or generic loads converted as constant power",
    "6 bus voltage(s) of the load flow report used as initial voltages",
    "1 tie breaker(s) and switches closed (their buses joined)"]

@pytest.mark.parametrize("name", ["etap_lf.xlsx", "etap_lf.txt"])
def test_report(name):
    """The network of the report and its power flow"""
    data, notes = _ppc(name)
    assert notes == NOTES
    assert data["bus_name"] == ["Utility Bus", "Main 4.16", "MCC-1", "Gen Bus", "LV Panel"]
    # loads: constant kVA (with the joined bus MCC-1A and the constant
    # current load of LV Panel), constant Z as a shunt
    assert [x[2:6] for x in data["bus"]] == [[0, 0, 0, 0], [2.0, 1.2, 0, 0], [0.3, 0.1, 0.5, -0.3],
        [0, 0, 0, 0], [pytest.approx(0.45), pytest.approx(0.27), 0, 0]]
    assert [x[1] for x in data["bus"]] == [3, 1, 1, 2, 1]
    assert [x[:6] for x in data["gen"]] == [[1, 0, 0, 9999, -9999, 1.0], [4, 1.0, 0, 1.5, -1.5, 1.01]]
    # T1: a 2.5 % primary tap; T2 listed from its secondary, 30 degrees
    assert [(x[0], x[1], x[8], x[9]) for x in data["branch"]] == [(1, 2, 1.025, 0), (5, 3, 1.0, -30.0),
        (2, 3, 0, 0), (2, 4, 0, 0)]
    assert data["branch"][2][4] == pytest.approx(4e-6)
    expected = [(b[7], b[8]) for b in data["bus"]]
    result = solve({k: v for k, v in data.items() if k != "bus_name"})
    for (_, _, vm, va), (v, a) in zip(result, expected):
        assert vm == pytest.approx(v, abs=6e-6)
        assert va == pytest.approx(a, abs=0.051)

def test_read(tmp_path):
    """The public reader, CSV files, and the format table"""
    m = Model()
    assert etap.read(m, _path("etap_lf.xlsx")) == NOTES
    assert len([x for x in m.objects if x.startswith("pp_branch_")]) == 4
    n = Model()
    etap.read(n, _path("etap_lf.txt"))
    assert sorted(n.objects) == sorted(m.objects)
    o = Model()
    ca.read(o, _path("etap_lf.xlsx"))
    assert sorted(o.objects) == sorted(m.objects)
    assert ca.format_of("LF.XLSX") == "etap"
    import openpyxl # pylint: disable=import-outside-toplevel
    book = openpyxl.load_workbook(_path("etap_lf.xlsx"), read_only=True)
    file = tmp_path / "lf.csv"
    with open(file, "w", newline="", encoding="utf-8") as fh:
        csv.writer(fh).writerows([["" if v is None else v for v in row] for row in book.active.iter_rows(values_only=True)])
    book.close()
    p = Model()
    assert etap.read(p, str(file)) == NOTES
    assert sorted(p.objects) == sorted(m.objects)

def test_text_rows():
    """Cells of text lines"""
    rows = text_rows("Bus 1      22.900 Swing    1\n   10161.66 11482.67 15333.33  Std Pos. Seq.\n")
    assert [t for _, t in rows[0]] == ["Bus 1", "22.900", "Swing", "1"]
    assert [t for _, t in rows[1]] == ["10161.66", "11482.67", "15333.33", "Std Pos. Seq."]
    assert rows[0][0][0] == 2.5
    assert is_number("1,234.5") and not is_number("Bus")
    assert sheet_rows([[["A", 1, 2.5, None, True]]]) == [[(0.0, "A"), (1.0, "1"), (2.0, "2.5"), (4.0, "True")]]

def _report(branch="LV", swing="Swing"):
    return text_rows(f"""Bus Input Data
ID              kV        Sub-sys   % Mag.    Ang.      MW        Mvar
LV Panel        0.48      1         100.0     0.0       0.1       0.05
LV Panel 2      0.48      1         100.0     0.0
Source          13.8      1         100.0     0.0
Generation Bus
ID              kV        Type      Sub-sys   % Mag.    Angle
Source          13.8      {swing}   1         100.0     0.0
2-Winding Transformer Input Data
ID              MVA       Prim. kV Sec. kV    %Z        X/R
Branch Connections
ID              Type      From Bus  To Bus    R         X         Z
T1              2W XFMR   Source    {branch}  50.0      300.0     304.1
""")

def test_names():
    """Names cut short, and transformers without input data"""
    data, notes = report_to_ppc(load_report(_report("LV Panel 2")))
    assert data["branch"][0][:2] == [3, 2]
    assert notes == ["1 transformer(s) without 2-winding transformer input data at nominal ratio"]
    with pytest.raises(EtapError, match="'LV' is ambiguous"):
        report_to_ppc(load_report(_report("LV")))
    with pytest.raises(EtapError, match="'Load' is not in"):
        report_to_ppc(load_report(_report("Load")))
    with pytest.raises(EtapError, match="no swing bus"):
        report_to_ppc(load_report(_report("LV Panel 2", "Voltage Control")))

def test_errors(tmp_path):
    """Files that are not ETAP load flow reports"""
    with pytest.raises(EtapError, match="no Bus Input Data or Branch Connections"):
        load_report(text_rows("Bus Input Data\nID  kV\n"))
    file = tmp_path / "x.txt"
    file.write_text("nothing here\n", encoding="utf-8")
    with pytest.raises(ModelError, match="invalid ETAP report"):
        etap.read(Model(), str(file))
    with pytest.raises(ModelError, match="unable to read"):
        etap.read(Model(), str(tmp_path / "missing.xlsx"))
    with pytest.raises(ModelError, match="unable to read"):
        etap.read(Model(), str(tmp_path / "missing.txt"))
