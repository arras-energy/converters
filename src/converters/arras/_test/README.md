# Tests of `converters.arras`

Run from the repository root:

    pip install -e ".[test]"
    pip install --no-deps "arras @ git+https://github.com/arras-energy/arras" \
        "arras-pypower @ git+https://github.com/arras-energy/arras-pypower" \
        "arras-powerflow @ git+https://github.com/arras-energy/arras-powerflow"   # arras-pypower: RAW, EPC, AUX, PY, MATPOWER, pandapower, power-grid-model, IIDM, Dynawo, and CGMES tests; arras-powerflow: CYME, SynerGEE, DEW, distribution CIM, and OpenDSS tests
    pip install flask numpy scipy pandas "pypower8 @ git+https://github.com/eudoxys/pypower8"   # their other requirements
    pytest src/converters/arras/_test

`arras` requires `converters` from git, which pip cannot install next to
this checkout, so `arras`, `arras-pypower`, and `arras-powerflow` are
installed without dependencies. The third line lists their other requirements as of
2026-12-05; `.github/workflows/validate-arras.yaml` reads them from the
installed metadata.

The tests use no network and take a few seconds. `conftest.py` turns off
module installs (`arras.model.Model.module_installer` is `None`) and resets
the class registry before each test. Tests marked with the `pypower` fixture
are skipped when no installed package provides `module pypower`, and
those marked with the `powerflow` fixture when none provides
`module powerflow`. Each test also starts with no loaded modules
(`arras.module.Module.reset()`), since a power flow run calls the solvers
of every module in the module registry.

| File | Checks |
| ---- | ------ |
| `conftest.py` | Fixtures: no module installs, empty class registry, `pypower` skip |
| `test_dynawo.py` | `converters.arras.dynawo`: two Dynawo IEEE 14-bus cases (`data/dynawo/`): job selection, notes on dynamic models and parameters, the network read as `converters.arras.powsybl` reads it, a network split by node-breaker voltage levels, a power flow that holds the generator set points (with `pypower8`), the `.jobs` format, errors |
| `test_glm.py` | `converters.arras.glm`: macros, nested objects, `modify`, schedules, includes, round trip, same output as `arras.model.Model.write_glm()`, errors naming file and line, GLM that gridlabd loads and `arras` objects cannot hold as written (anonymous `CLASS:` headers, names with whitespace, `CLASS:ID` references through the load index, reused ids, decimal integers; #14) |
| `test_gldjson.py` | `converters.arras.gldjson`: JSON sections, `FSO_MINIMAL`, round trip from a file, text, and dict, same output as `Model.to_json()` and `Model.write_json()`, errors |
| `test_ppcase.py` | `converters.arras.ppcase` and `_pypower`: IEEE 14-bus case, round trip of every table (with `gencost` and `dcline`) through PY and GLM, bus numbers filled from references, the case file is never run, errors |
| `test_matpower.py` | `converters.arras.matpower` and `_matpower`: MATPOWER's IEEE 14-bus case against `case14.py` and its power flow against PYPOWER's (with `pypower8`), a case with DC lines, a version 1 case (column defaults, `Inf`, commas, continuation lines, arithmetic, statements not run), comments and block comments, notes, round trip through MATPOWER and GLM, `.m` format, errors |
| `test_pgm.py` | `converters.arras.pgm` and `_pgm`: a power-grid-model network (`data/make_pgm.py`) in the row and compact layouts, its PYPOWER power flow (with `pypower8`) against power-grid-model's (within 1e-9 pu and 1e-7 degrees); lines, links, transformers with taps, clocks, and magnetizing admittance, three-winding transformers, sources behind their impedance, load types, shunts, notes, `.json` detection, errors |
| `test_powsybl.py` | `converters.arras.powsybl` and `_iidm`: six IIDM networks (XML 1.0 and 1.18, JSON) from `data/make_iidm.py`, their PYPOWER power flows (with `pypower8`) against the OpenLoadFlow voltages in the files (within 2e-6 pu and 2e-5 degrees, 0.01 degrees in an island whose OpenLoadFlow slack has no regulating generator); bus-breaker and node-breaker buses, lines, two- and three-winding transformers, phase shifters, magnetizing admittance, generators, SVCs, batteries, linear and non-linear shunts, boundary and tie lines, VSC and LCC HVDC lines, islands and slack buses, remote regulation, notes, XML and JSON layouts, `.xiidm`/`.iidm`/`.jiidm` formats, errors |
| `test_psse.py` | `converters.arras.psse`: IEEE 14-bus (revision 33) and a revision 35 case, round trip through GLM, errors |
| `test_pslf.py` | `converters.arras.pslf` and `_pslf`: IEEE 14-bus EPC case against `case14.py`, a case with every converted record type with values worked out by hand, continuation lines and header counts, round trip through GLM, errors |
| `test_powerworld.py` | `converters.arras.powerworld`: IEEE 14-bus (legacy headers) read to the same tables as `case14.py`, a concise-header case (split sections, wrapped records, `same`, transformer-base impedances and taps, breakers, remote regulation, SUBDATA and SCRIPT skipped), round trip through GLM, errors |
| `test_opendss.py` | `converters.arras.opendss` and `_opendss`: value parsing (RPN, arrays, matrices, bus specifications, quoting), a script with every converted element and command (sources behind their impedance, line codes and units, matrices, switches, `Open`, `Disable`, `Edit`, property assignments, `XfmrCode`, `like=`, winding edits, load models and ZIPV, capacitors, PV systems, storage); with `arras-powerflow`, the IEEE 13- and 123-node feeders against OpenDSS's solution (within 2e-4 and 1e-4 pu, 0.01 degrees); errors |
| `test_powerfactory.py` | `converters.arras.powerfactory` and `_dgs`: the PYPOWER power flow (with `pypower8`) of two DGS networks against PowerFactory's own solution in the files (a phase shifting transformer with magnetizing admittance; a three-winding transformer at a measured tap), the IEEE 14-bus network, shunt and load models, medium voltage loads, the parser (decimal comma, matrices, empty columns, versions), Latin-1 files, `.dgs` reading through `converters.arras.read()`, notes, errors |
| `test_etap.py` | `converters.arras.etap` and `_etap`: a six-bus ETAP load flow report (`data/make_etap.py`) as Excel, text, and CSV: buses, the four load groups, joined buses, generation types, transformer taps and phase shifts (a transformer listed from its secondary), branch connections, its PYPOWER power flow (with `pypower8`) against the report's load flow page; cell splitting of text reports, names cut short, `.xlsx` reading through `converters.arras.read()`, errors |
| `test_pandapower.py` | `converters.arras.pandapower`: pandapower IEEE 14-bus network against `case14.py`, power flow of four networks (three of pandapower 3, one of pandapower 2) against the pandapower results in the files (with `pypower8`), every converted element type and its notes, round trip through GLM, `.json` format detection, errors |
| `test_cim.py` | `converters.arras.cim`, `_cgmes`, `_cimdist`, `_feeder`: three CGMES networks from `data/make_cgmes.py`, their PYPOWER power flows (with `pypower8`) against the SV voltages (within 1e-5 pu and 2e-4 degrees, 0.01 degrees in one island whose OpenLoadFlow slack has no regulating generator); RDF merging of profiles, profile file names, the IIDM layout of CGMES, node-breaker buses without the TP profile, files, folders, and archives; CIMHub's extended IEEE 13-node feeder in distribution CIM: objects and notes, and with `arras-powerflow` its power flow against OpenDSS (within 3e-4 pu and 0.02 degrees); feeder builder errors, errors |
| `test_cyme.py` | `converters.arras.cyme` and `_cyme`: the IEEE 13- and 123-node feeders in CYME (`autotest/IEEE-13-cyme.mdb`, `autotest/IEEE-123-cyme.mdb`): object counts and notes, conductor positions, spacings, conductors, matrix lines, regulators, transformers, switches, capacitors, wye and delta ZIP loads, the distributed load, the nominal voltage given or taken from a regulator; with `arras-powerflow`, `read()` and power flows: the IEEE 13-node voltages against the published results (within 0.0003 pu and 0.06 degrees), the IEEE 123-node regulator voltage and voltage range; errors |
| `test_dew.py` | `converters.arras.dew` and `_dew`: the IEEE 13-node feeder as a DEW model (`data/ieee13.dew`, database `data/ieee13.xlsx`): records, database tables, object counts and notes, spacings with the phases on their positions, conductors, concentric neutral cables, a sequence impedance spacing, the regulator, transformer, switch, capacitors, wye and delta loads, the total load; small models: nodes fed by nodes, series components in a row, open switches and blown fuses, components not converted, single phase, D:D, Y:D, zero impedance and 3-wire secondary transformers, tape shielded cables; the default database; with `arras-powerflow`, `read()` and the power flow against the published voltages (within 0.001 pu and 0.04 degrees, loads at constant power); errors |
| `test_synergee.py` | `converters.arras.synergee` and `_synergee`: a small feeder built as tables (source voltage, devices in series and the turning of links toward the source, zero-length sections, open ends and unsupplied phases, overhead lines from conductors and pole positions, cables from sequence impedances, a missing conductor, a delta-wye transformer, manual and automatic regulators, a capacitor, spot, distributed, delta, and large customer loads, metric units, errors); the sample feeder (`data/synergee/m4.mdb` and its warehouse): notes, object counts, the autotransformer, regulators, loads, the warehouse search; with `arras-powerflow`, `ca.read()` and `Model(file)` of the sample, a power flow of the small feeder (regulator ratio) and of the sample (voltage range, feeder head power) |
| `test_formats.py` | `converters.arras.read()`, `write()`, `format_of()`, and the docstring examples of every module |

The test data is described in `data/README.md`; the CYME tests read the
two databases of the gridlabd converter tests in `autotest/`.
