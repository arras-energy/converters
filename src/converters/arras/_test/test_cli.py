"""Tests of `converters.arras.cli` (the `arras-convert` command)"""

import os
import subprocess
import sys

import pytest

from arras.model import Model, ModelError
import converters.arras as ca
from converters.arras.cli import main, choose_format

DATA = os.path.join(os.path.dirname(__file__), "data")

def data(name:str) -> str:
    """Path of a test data file"""
    return os.path.join(DATA, name)

GLM = "class meter { double power[kW]; } object meter { name m1; power 2 kW; }"

def _read_only_extension() -> str:
    """An extension that formats read but no format writes"""
    writable = {spec["extension"] for spec in ca.FORMATS.values() if spec["write"] is not None}
    return sorted({spec["extension"] for spec in ca.FORMATS.values()} - writable)[0]

@pytest.fixture
def glm_file(tmp_path):
    """A small GLM file"""
    path = tmp_path / "meter.glm"
    path.write_text(GLM, encoding="utf-8")
    return str(path)

def test_choose_unique_extension():
    assert choose_format("case.glm", None, "read") == "glm"
    assert choose_format("case.glm", None, "write") == "glm"
    assert choose_format("case14.py", None, "read") == "py"
    assert choose_format("case14.m", None, "write") == "matpower"
    assert choose_format("CASE.RAW", None, "read") == "raw"
    assert choose_format("https://example.com/model.glm", None, "read") == "glm"

def test_choose_output_json_is_unique():
    # only gldjson writes .json, so the output choice is not ambiguous
    assert choose_format("model.json", None, "write") == "json"

@pytest.mark.parametrize("file,option", [("model.json", "-f|--from"), ("feeder.mdb", "-f|--from")])
def test_choose_ambiguous_input(file, option):
    with pytest.raises(ModelError, match=option):
        choose_format(file, None, "read")

def test_choose_ambiguous_names_candidates():
    with pytest.raises(ModelError, match="json, pandapower, pgm"):
        choose_format("model.json", None, "read")
    with pytest.raises(ModelError, match="mdb, synergee"):
        choose_format("feeder.mdb", None, "read")

def test_choose_ambiguous_output(monkeypatch):
    # two writable formats with one extension need -t
    formats = dict(ca.FORMATS)
    formats["json2"] = dict(formats["json"])
    monkeypatch.setattr(ca, "FORMATS", formats)
    with pytest.raises(ModelError, match="-t|--to"):
        choose_format("model.json", None, "write")
    assert choose_format("model.json", "json2", "write") == "json2"

def test_choose_unknown_extension():
    with pytest.raises(ModelError, match="-f|--from"):
        choose_format("model.xyz", None, "read")
    with pytest.raises(ModelError, match="-t|--to"):
        choose_format(f"model{_read_only_extension()}", None, "write")
    with pytest.raises(ModelError, match="-t|--to"):
        choose_format("model", None, "write")

def test_choose_given_format():
    assert choose_format("model.txt", "glm", "read") == "glm"
    assert choose_format("model.json", "pandapower", "read") == "pandapower"
    with pytest.raises(ModelError, match="not supported"):
        choose_format("model.glm", "nosuch", "read")
    with pytest.raises(ModelError, match="cannot be written"):
        choose_format("model.json", "pandapower", "write")

def test_convert_glm_to_json(glm_file, tmp_path):
    out = str(tmp_path / "meter.json")
    assert main(["-i", glm_file, "-o", out]) == 0
    m = Model()
    ca.read(m, out)
    assert m.get_property("m1", "power") == "2 kW"

def test_convert_long_options(glm_file, tmp_path):
    out = str(tmp_path / "meter.out")
    assert main(["--input", glm_file, "--output", out, "--to", "glm"]) == 0
    m = Model()
    ca.read(m, out, "glm")
    assert m.get_property("m1", "power") == "2 kW"

def test_convert_from_option(tmp_path):
    src = tmp_path / "meter.txt"
    src.write_text(GLM, encoding="utf-8")
    out = str(tmp_path / "meter.glm")
    assert main(["-i", str(src), "-f", "glm", "-o", out]) == 0
    assert os.path.exists(out)

def test_convert_ambiguous_input_needs_from(tmp_path, capsys):
    out = str(tmp_path / "case14.glm")
    assert main(["-i", data("case14_pandapower.json"), "-o", out]) == 1
    err = capsys.readouterr().err
    assert err.startswith("ERROR [arras-convert]: ")
    assert "-f|--from" in err and err.count("\n") == 1
    assert not os.path.exists(out)

def test_convert_pandapower(pypower, tmp_path, capsys): # pylint: disable=unused-argument,redefined-outer-name
    out = str(tmp_path / "case14.glm")
    assert main(["-i", data("case14_pandapower.json"), "-f", "pandapower", "-o", out, "-v"]) == 0
    assert "NOTE [arras-convert]: pandapower version" in capsys.readouterr().err
    m = Model()
    ca.read(m, out)
    assert m.get_object("pp_bus_14") is not None

def test_convert_py_to_matpower(pypower, tmp_path, capsys): # pylint: disable=unused-argument,redefined-outer-name
    out = str(tmp_path / "case14.m")
    assert main(["-i", data("case14.py"), "-o", out]) == 0
    assert capsys.readouterr().err == ""
    with open(out, encoding="utf-8") as fh:
        assert "mpc.bus" in fh.read()

def test_convert_errors(glm_file, tmp_path, capsys):
    assert main(["-i", glm_file, "-o", str(tmp_path / f"meter{_read_only_extension()}")]) == 1
    assert "-t|--to" in capsys.readouterr().err
    assert main(["-i", str(tmp_path / "missing.glm"), "-o", str(tmp_path / "x.glm")]) == 1
    assert capsys.readouterr().err.startswith("ERROR [arras-convert]: ")
    with pytest.raises(SystemExit) as exc:
        main(["-o", str(tmp_path / "x.glm")])
    assert exc.value.code == 2

def test_convert_debug_raises(tmp_path):
    with pytest.raises(ModelError):
        main(["-i", "model.json", "-o", str(tmp_path / "x.glm"), "-d"])

def test_console_script(glm_file, tmp_path):
    out = str(tmp_path / "meter.json")
    result = subprocess.run([sys.executable, "-m", "converters.arras.cli", "-i", glm_file, "-o", out],
        capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stderr
    assert os.path.exists(out)
