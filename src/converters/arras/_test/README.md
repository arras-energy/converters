# Tests of `converters.arras`

Run from the repository root:

    pip install -e ".[arras]" pytest
    pip install git+https://github.com/arras-energy/arras-pypower   # for the RAW and PY tests
    pytest src/converters/arras/_test

The tests use no network and take about a second. `conftest.py` turns off
module installs (`arras.model.Model.module_installer` is `None`) and resets
the class registry before each test. Tests marked with the `pypower` fixture
are skipped when no installed package provides `module pypower`.

| File | Checks |
| ---- | ------ |
| `conftest.py` | Fixtures: no module installs, empty class registry, `pypower` skip |
| `test_glm.py` | `converters.arras.glm`: macros, nested objects, `modify`, schedules, includes, round trip, same output as `arras.model.Model.write_glm()`, errors naming file and line |
| `test_gldjson.py` | `converters.arras.gldjson`: JSON sections, `FSO_MINIMAL`, round trip from a file, text, and dict, same output as `Model.to_json()` and `Model.write_json()`, errors |
| `test_ppc.py` | `converters.arras.ppc` and `_pypower`: IEEE 14-bus case, round trip of every table (with `gencost` and `dcline`) through PY and GLM, bus numbers filled from references, the case file is never run, errors |
| `test_psse.py` | `converters.arras.psse`: IEEE 14-bus (revision 33) and a revision 35 case, round trip through GLM, errors |
| `test_formats.py` | `converters.arras.read()`, `write()`, `format_of()`, and the docstring examples of every module |

The test data is described in `data/README.md`.
