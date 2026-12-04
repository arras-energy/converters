"""Tests of `converters.arras.glm`"""

import pytest

from arras.model import Model, ModelError

import converters.arras.glm as glm

MODEL = """
clock {
    timezone "UTC0";
    starttime "2020-01-01 00:00:00 UTC";
    stoptime "2020-01-02 00:00:00 UTC";
}
#define N=2
class meter {
    double power[kW];
    enumeration {OFF=0, ON=1} status;
    set {A=1, B=2, C=4} phases;
}
schedule sched {
    * * * * * 1.0;
}
object meter:10 {
    name "m1";
    power 1.5 MW;
    status ON;
    phases AB;
    object meter {
        name "m2";
        power ${N} kW;
    };
}
#ifdef N
modify m2.status ON;
#endif
"""

def test_read_write_round_trip():
    m = Model()
    glm.read(m, MODEL)
    assert list(m.objects) == ["m1", "m2"]
    assert m.get_property("m1", "power") == "1500.0 kW"
    assert m.get_property("m2", "parent") == "m1"
    assert m.get_property("m2", "power") == "2 kW"
    assert m.get_property("m2", "status") == "ON"
    assert m.objects["m1"].id == 10
    assert "sched" in m.schedules
    text = glm.write(m)
    n = Model()
    glm.read(n, text)
    assert {k: dict(v) for k, v in n.objects.items()} == {k: dict(v) for k, v in m.objects.items()}
    assert glm.write(n) == text

def test_same_as_arras_model():
    """`Model.read_glm()` and `Model.write_glm()` give what the converter
    gives (they call it since arras-energy/arras#136); the first line is
    the generator comment"""
    a, b = Model(), Model()
    a.read_glm(MODEL)
    glm.read(b, MODEL)
    assert glm.write(b).split("\n", 1)[1] == a.write_glm().split("\n", 1)[1]

def test_write_file_and_include(tmp_path):
    m = Model()
    glm.read(m, MODEL)
    path = tmp_path / "model.glm"
    text = glm.write(m, str(path))
    assert path.read_text(encoding="utf-8") == text
    main = tmp_path / "main.glm"
    main.write_text('#include "model.glm"\n', encoding="utf-8")
    n = Model()
    glm.read(n, str(main))
    assert set(n.objects) == {"m1", "m2"}

def test_for_loop():
    m = Model()
    glm.read(m, "class item { double x; }\n#for NAME in a b c\nobject item { name ${NAME}; }\n#done\n")
    assert list(m.objects) == ["a", "b", "c"]

def test_errors_name_file_and_line(tmp_path):
    path = tmp_path / "bad.glm"
    path.write_text("class item { double x; }\nobject item {\n  y 1;\n}\n", encoding="utf-8")
    with pytest.raises(ModelError, match=r"bad\.glm\(3\).*has no property 'y'"):
        glm.read(Model(), str(path))
    with pytest.raises(ModelError, match="not a supported GLM directive"):
        glm.read(Model(), "nonsense {\n}\n")
    with pytest.raises(ModelError, match="unable to read"):
        glm.read(Model(), str(tmp_path / "missing.glm"))
    with pytest.raises(ModelError, match="is not found"):
        glm.read(Model(), "class item { object other; }\nobject item { other nobody; }\n")
