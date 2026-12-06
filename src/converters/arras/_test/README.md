# Tests of `converters.arras`

Run from the repository root:

    pip install -e ".[test]"
    pip install --no-deps "arras @ git+https://github.com/arras-energy/arras" \
        "arras-pypower @ git+https://github.com/arras-energy/arras-pypower"   # arras-pypower: RAW, EPC, AUX, PY, and pandapower tests
    pip install flask numpy pandas "pypower8 @ git+https://github.com/eudoxys/pypower8"   # their other requirements
    pytest src/converters/arras/_test

`arras` requires `converters` from git, which pip cannot install next to
this checkout, so `arras` and `arras-pypower` are installed without
dependencies. The third line lists their other requirements as of
2026-12-05; `.github/workflows/validate-arras.yaml` reads them from the
installed metadata.

The tests use no network and take about a second. `conftest.py` turns off
module installs (`arras.model.Model.module_installer` is `None`) and resets
the class registry before each test. Tests marked with the `pypower` fixture
are skipped when no installed package provides `module pypower`.

| File | Checks |
| ---- | ------ |
| `conftest.py` | Fixtures: no module installs, empty class registry, `pypower` skip |
| `test_glm.py` | `converters.arras.glm`: macros, nested objects, `modify`, schedules, includes, round trip, same output as `arras.model.Model.write_glm()`, errors naming file and line, GLM that gridlabd loads and `arras` objects cannot hold as written (anonymous `CLASS:` headers, names with whitespace, `CLASS:ID` references through the load index, reused ids, decimal integers; #14) |
| `test_gldjson.py` | `converters.arras.gldjson`: JSON sections, `FSO_MINIMAL`, round trip from a file, text, and dict, same output as `Model.to_json()` and `Model.write_json()`, errors |
| `test_ppcase.py` | `converters.arras.ppcase` and `_pypower`: IEEE 14-bus case, round trip of every table (with `gencost` and `dcline`) through PY and GLM, bus numbers filled from references, the case file is never run, errors |
| `test_psse.py` | `converters.arras.psse`: IEEE 14-bus (revision 33) and a revision 35 case, round trip through GLM, errors |
| `test_pslf.py` | `converters.arras.pslf` and `_pslf`: IEEE 14-bus EPC case against `case14.py`, a case with every converted record type with values worked out by hand, continuation lines and header counts, round trip through GLM, errors |
| `test_powerworld.py` | `converters.arras.powerworld`: IEEE 14-bus (legacy headers) read to the same tables as `case14.py`, a concise-header case (split sections, wrapped records, `same`, transformer-base impedances and taps, breakers, remote regulation, SUBDATA and SCRIPT skipped), round trip through GLM, errors |
| `test_pandapower.py` | `converters.arras.pandapower`: pandapower IEEE 14-bus network against `case14.py`, power flow of four networks (three of pandapower 3, one of pandapower 2) against the pandapower results in the files (with `pypower8`), every converted element type and its notes, round trip through GLM, `.json` format detection, errors |
| `test_formats.py` | `converters.arras.read()`, `write()`, `format_of()`, and the docstring examples of every module |

The test data is described in `data/README.md`.
