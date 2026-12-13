"""Tests of `converters.arras.dynawo` (need `module pypower`)

The test data are two IEEE 14-bus cases of the Dynawo non-regression
tests (`data/dynawo/`): one job with a bus-breaker network, and a jobs
file with two jobs and a network split by node-breaker voltage levels.
"""

import os

import pytest

from arras.model import Model, ModelError

import converters.arras as ca
import converters.arras.dynawo as dynawo
import converters.arras.powsybl as powsybl
from converters.arras import _pypower

DATA = os.path.join(os.path.dirname(__file__), "data", "dynawo")

def _path(*names):
    return os.path.join(DATA, *names)

@pytest.mark.usefixtures("pypower")
def test_ieee14():
    m = Model()
    notes = dynawo.read(m, _path("IEEE14.jobs"))
    assert notes == ["Dynawo job 'IEEE14 - Disconnect Group 2', network IEEE14.iidm",
        "18 dynamic model(s) not converted: DYNModelOmegaRef (1), EventSetPointBoolean (1), "
        "GeneratorSynchronousFourWindingsProportionalRegulations (3), "
        "GeneratorSynchronousThreeWindingsProportionalRegulations (2), LoadAlphaBeta (11)",
        "network dynamic parameters (IEEE14.par) not converted",
        "no slack terminal: the bus of the largest regulating generator of each island is the reference"]
    # the network is read as the IIDM converter reads it
    n = Model()
    powsybl.read(n, _path("IEEE14.iidm"))
    ours, theirs = _pypower.to_ppc(m), _pypower.to_ppc(n)
    for table in ("bus", "gen", "branch"):
        assert len(ours[table]) == len(theirs[table])
        for a, b in zip(ours[table], theirs[table]):
            assert a == pytest.approx(b)
    assert len(ours["bus"]) == 14 and len(ours["gen"]) == 5 and len(ours["branch"]) == 20

@pytest.mark.usefixtures("pypower")
def test_jobs():
    path = _path("split", "IEEE14.jobs")
    assert dynawo.jobs(path) == ["IEEE14 split - force nodes 1 to 5", "IEEE14 split - force nodes 6 to 14"]
    m = Model()
    notes = dynawo.read(m, path)
    assert notes[:2] == ["Dynawo job 'IEEE14 split - force nodes 1 to 5', network IEEE14_split.iidm",
        "1 other job(s) in the file not read"]
    n = Model()
    notes = dynawo.read(n, path, job="IEEE14 split - force nodes 6 to 14")
    assert notes[2] == "network dynamic parameters (network_force6to14.par) not converted"
    # node-breaker voltage levels of IIDM 1.0; the network has two islands
    data = _pypower.to_ppc(n)
    assert len(data["bus"]) == 14 and len(data["branch"]) == 17
    assert [x[1] for x in data["bus"]].count(3) == 2

def test_power_flow():
    """The converted case solves; generator buses hold their set points"""
    np = pytest.importorskip("numpy")
    runpf = pytest.importorskip("pypower8.runpf").runpf
    ppoption = pytest.importorskip("pypower8.ppoption").ppoption
    from converters.arras._iidm import load_iidm, iidm_to_ppc # pylint: disable=import-outside-toplevel
    with open(_path("IEEE14.iidm"), encoding="utf-8") as fh:
        data, _ = iidm_to_ppc(load_iidm(fh.read()))
    case = {"version": "2", "baseMVA": data["baseMVA"],
        **{x: np.array(data[x], float) for x in ("bus", "gen", "branch")}}
    result, success = runpf(case, ppoption(VERBOSE=0, OUT_ALL=0))
    assert success
    for gen in data["gen"]:
        assert result["bus"][int(gen[0]) - 1, 7] == pytest.approx(gen[5])

@pytest.mark.usefixtures("pypower")
def test_format():
    m = Model()
    assert ca.read(m, _path("IEEE14.jobs"))[0].startswith("Dynawo job")

def test_errors(tmp_path):
    with pytest.raises(ModelError, match="unable to read Dynawo jobs file"):
        dynawo.read(Model(), "no-such-file.jobs")
    path = tmp_path / "bad.jobs"
    path.write_text("<jobs", encoding="utf-8")
    with pytest.raises(ModelError, match="invalid Dynawo jobs file"):
        dynawo.read(Model(), str(path))
    path.write_text("<other/>", encoding="utf-8")
    with pytest.raises(ModelError, match="is not a Dynawo jobs file"):
        dynawo.read(Model(), str(path))
    path.write_text('<jobs><job name="a"><modeler/></job></jobs>', encoding="utf-8")
    with pytest.raises(ModelError, match="job 'a' has no network"):
        dynawo.read(Model(), str(path))
    with pytest.raises(ModelError, match=r"job 'b' is not in .* \(jobs: a\)"):
        dynawo.read(Model(), str(path), job="b")
    path.write_text('<jobs><job name="a"><modeler><network iidmFile="x.iidm"/></modeler></job></jobs>',
        encoding="utf-8")
    with pytest.raises(ModelError, match="unable to read network"):
        dynawo.read(Model(), str(path))
    (tmp_path / "x.iidm").write_text("<network/>", encoding="utf-8")
    with pytest.raises(ModelError, match="invalid IIDM network .*no AC buses"):
        dynawo.read(Model(), str(path))
    path.write_text('<jobs><job name="a"><modeler><network iidmFile="x.iidm"/>'
        '<dynModels dydFile="none.dyd"/></modeler></job></jobs>', encoding="utf-8")
    with pytest.raises(ModelError, match="unable to read Dynawo dynamic models file"):
        dynawo.read(Model(), str(path))
