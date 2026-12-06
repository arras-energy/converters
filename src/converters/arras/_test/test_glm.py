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

GRIDLABD_GLM = """
class conductor { double resistance; }
class configuration { object conductor_1; object conductor_2; }
class line { object from; object to; object configuration; int16 strands; }
class node { double voltage; }
object conductor:
{
    name TLC 1/0 AA triplex;
    resistance 0.97;
}
object configuration:7 {
    name cfg;
    conductor_1 TLC 1/0 AA triplex;
    conductor_2 "TLC 1/0 AA triplex";
}
object node:1 { name n1; }
object node:2 { name n2; }
object node:3 { name n3; }
object line:10 { name l1; from node:1; to node:2; configuration configuration:7; strands 16.0; }
object line:10 { name l2; from node:2; to node:3; configuration configuration:7; strands 7; }
object line { name l3; from line:10; to node:3; configuration cfg; strands -2.00; }
"""

def test_gridlabd_glm(caplog):
    """GLM that gridlabd loads and arras objects cannot hold as written
    (contract item 4, arras-energy/converters#14): an anonymous `CLASS:`
    header, a name with spaces, `CLASS:ID` references to named objects,
    an id used twice, and integers written as decimals"""
    m = Model()
    with caplog.at_level("WARNING"):
        glm.read(m, GRIDLABD_GLM)
    assert list(m.objects) == ["TLC_1/0_AA_triplex", "cfg", "n1", "n2", "n3", "l1", "l2", "l3"]
    assert m.get_property("cfg", "conductor_1") == "TLC_1/0_AA_triplex"
    assert m.get_property("cfg", "conductor_2") == "TLC_1/0_AA_triplex"
    assert m.get_property("l1", "from") == "n1"
    assert m.get_property("l1", "configuration") == "cfg"
    assert m.get_property("l1", "strands") == "16"
    assert m.get_property("l3", "strands") == "-2"
    assert m.objects["l1"].id == 10 and m.objects["l2"].id != 10
    assert m.get_property("l3", "from") == "l2" # the later object with id 10, as in gridlabd
    assert "'TLC 1/0 AA triplex' as 'TLC_1/0_AA_triplex'" in caplog.text
    assert "line:10 as 'l2'" in caplog.text
    n = Model()
    glm.read(n, glm.write(m))
    assert {k: dict(v) for k, v in n.objects.items()} == {k: dict(v) for k, v in m.objects.items()}

def test_gridlabd_glm_unnamed_reused_id():
    """An unnamed object with an id already used takes the id in the load index"""
    m = Model()
    glm.read(m, "class item { object peer; }\nobject item:5 { }\nobject item:5 { }\nobject item { peer item:5; }\n")
    assert list(m.objects) == ["item:5", "item:6", "item:7"]
    assert m.get_property("item:7", "peer") == "item:6" # the later object with id 5, as in gridlabd

def test_gridlabd_glm_errors():
    """Names that read as the same name, and decimals with a fraction for integers"""
    with pytest.raises(ModelError, match="'a b' and 'a  b' both read as 'a_b'"):
        glm.read(Model(), "class item { double x; }\nobject item { name a b; }\nobject item { name a  b; }\n")
    with pytest.raises(ModelError, match="is not a valid int16"):
        glm.read(Model(), "class count { int16 n; }\nobject count { n 16.5; }\n")
