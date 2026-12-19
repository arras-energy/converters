# pylint: disable=line-too-long
# (the markdown table in the docstring is kept one row per line)
"""Arras model converters

The `converters.arras` package reads files into, and writes files from, an
Arras Energy model, the `arras.model.Model` class of
[`arras-energy/arras`](https://github.com/arras-energy/arras). Every
converter takes the model as its first argument.

Syntax
------

    from arras.model import Model
    import converters.arras as ca
    m = Model()
    ca.read(m, FILE, [format])          # the extension of FILE gives the format
    ca.write(m, FILE, [format])         # returns the text written
    ca.FORMAT.read(m, SOURCE)           # one format: glm, gldjson, psse, pslf, powerworld, ppcase, matpower, pandapower, pgm, powsybl, dynawo, cim, cyme, synergee, dew, opendss, dgs, etap, openstef, hypersim
    ca.FORMAT.write(m, [FILE])

From the shell (`converters.arras.cli`):

    arras-convert -i|--input INPUT -o|--output OUTPUT [-f|--from FORMAT] [-t|--to FORMAT]

`arras-convert` chooses each format from the extension when exactly one format
that can read the input (or write the output) has it; when more than one
has it (input `.json` and `.mdb`), `-f` or `-t` is required.

Arguments
---------
- `m`: the model (`arras.model.Model`)
- `FILE`: file name (`read()` also takes a URL of a GLM or JSON file)
- `format`: one of the keys of `FORMATS` (default: from the extension of
  `FILE`)

Formats
-------

| Format | Extension | Module | Read | Write | Content |
| ------ | --------- | ------ | :--: | :---: | ------- |
| `glm` | `.glm` | `converters.arras.glm` | ✔ | ✔ | Arras Energy (HiPAS GridLAB-D) GLM |
| `json` | `.json` | `converters.arras.gldjson` | ✔ | ✔ | gridlabd JSON (`GldJsonWriter`, `gridlabd -o FILE.json`) |
| `raw` | `.raw` | `converters.arras.psse` | ✔ | ✔ | PSS/E RAW power flow case, as `module pypower` objects (read: revisions 23–35; write: 32, 34, 35) |
| `epc` | `.epc` | `converters.arras.pslf` | ✔ | — | GE PSLF EPC power flow case, as `module pypower` objects |
| `aux` | `.aux` | `converters.arras.powerworld` | ✔ | — | PowerWorld auxiliary file (legacy or concise DATA sections), as `module pypower` objects |
| `py` | `.py` | `converters.arras.ppcase` | ✔ | ✔ | PYPOWER case file, as `module pypower` objects |
| `matpower` | `.m` | `converters.arras.matpower` | ✔ | ✔ | MATPOWER case file (versions 1 and 2), as `module pypower` objects |
| `pandapower` | `.json` | `converters.arras.pandapower` | ✔ | — | pandapower network (`pandapower.to_json()`), as `module pypower` objects |
| `pgm` | `.json` | `converters.arras.pgm` | ✔ | — | power-grid-model input data (JSON), as `module pypower` objects |
| `xiidm` | `.xiidm` | `converters.arras.powsybl` | ✔ | — | PowSyBl IIDM network (XML), as `module pypower` objects |
| `iidm` | `.iidm` | `converters.arras.powsybl` | ✔ | — | PowSyBl IIDM network (XML) |
| `jiidm` | `.jiidm` | `converters.arras.powsybl` | ✔ | — | PowSyBl IIDM network (JSON) |
| `dynawo` | `.jobs` | `converters.arras.dynawo` | ✔ | — | Dynawo job: its IIDM network, as `module pypower` objects (dynamic models are listed in the notes) |
| `cim` | `.xml` | `converters.arras.cim` | ✔ | — | CIM network: CGMES profiles (with the other profile files of the model beside it), as `module pypower` objects, or a distribution CIM file (CIMHub, GridAPPS-D), as `module powerflow` objects |
| `cgmes` | `.zip` | `converters.arras.cim` | ✔ | — | CIM network: an archive of CGMES profiles (or distribution CIM files) |
| `dss` | `.dss` | `converters.arras.opendss` | ✔ | — | OpenDSS script (with the files it redirects to), as `module powerflow` objects |
| `dgs` | `.dgs` | `converters.arras.powerfactory` | ✔ | — | DIgSILENT PowerFactory DGS export, as `module pypower` objects |
| `etap` | `.xlsx` | `converters.arras.etap` | ✔ | — | ETAP load flow report (Excel, CSV, or text export), as `module pypower` objects |
| `openstef` | `.csv` | `converters.arras.openstef` | ✔ | — | OpenSTEF load forecast (CSV or JSON), as a `module tape` player of a load of the model |
| `hypersim` | `.ecf` | `converters.arras.hypersim` | ✔ | ✔ | OPAL-RT HYPERSIM design, through HYPERSIM's Python API: read from the device extract `CASE_hypersim.json` that `hypersim.extract_script()` writes it with, written as a PSS/E RAW case and the script that imports it into HYPERSIM, as `module pypower` objects |
| `mdb` | `.mdb` | `converters.arras.cyme` | ✔ | — | CYME (CYMDIST) network database, as `module powerflow` objects |
| `synergee` | `.mdb` | `converters.arras.synergee` | ✔ | — | SynerGEE (Synergi Electric) model database and its equipment warehouse, as `module powerflow` objects |
| `dew` | `.dew` | `converters.arras.dew` | ✔ | — | EDD DEW/ISM model file with its equipment database (`.xlsx`), as `module powerflow` objects |

Description
-----------

Given a model and a file, `read()` and `write()` are expected to satisfy:

1. The format is `format` when given, else the one whose extension the
   file name (or URL) ends with; any other extension raises
   `arras.model.ModelError`. `read()` reads a local `.json` file whose
   start names a `pandapowerNet` object as `pandapower`, and other `.json`
   files as `json`, unless they are power-grid-model input data
   (`pgm`); `write()` and `format_of()` take `.json` as `json`.
   Likewise `read()` reads a local `.mdb` file that has the SynerGEE
   model tables (`InstSection`, `Node`) as `synergee`, and other `.mdb`
   files as `mdb` (CYME); `format_of()` takes `.mdb` as `mdb`. A local
   `.json` file that names itself a HYPERSIM extract is read as
   `hypersim`.
2. `read()` adds to the model; it does not clear it first. Each format's
   `read()` either adds every object of the file or, when it raises,
   leaves the objects of the model as they were (globals, modules, and
   classes set before the error stay set).
3. `write()` writes the file when one is given and always returns the text.
   HYPERSIM designs (`.ecf`) are the exception: `write()` writes the PSS/E
   case `CASE.raw` and the HYPERSIM script `CASE_hypersim.py` that creates
   the design, and returns the script.
4. Errors are raised as `arras.model.ModelError`, the exception the
   `Model` methods raise, so callers of `Model.read()` and `Model.write()`
   catch the same exception.
5. `read()` returns `None` for GLM and JSON, and the list of notes on data
   that was not converted for RAW, EPC, AUX, PY, MATPOWER, pandapower,
   power-grid-model, IIDM, Dynawo, CIM, CYME, SynerGEE, DEW, OpenDSS,
   PowerFactory, ETAP, OpenSTEF, and HYPERSIM files.

What is not promised
--------------------

- The GLM and JSON converters were copied from `arras.model.Model`
  (`arras-energy/arras` 26.0.0), and the GLM reader builds objects with
  the `Model` builder API (arras decision 6.21, arras-energy/arras#136),
  so they need an `arras` that has it. `Model.read()`, `Model.write()`,
  and the `Model` GLM and JSON methods call these converters.
- PSLF EPC, PowerWorld AUX, pandapower, CYME, SynerGEE, and DEW files are
  read only; PowerWorld binary cases (`.pwb`) and CYME ASCII
  exports cannot be read.
- CYME and SynerGEE databases need `module powerflow`, which the
  `arras-powerflow` distribution provides, and the `access-parser`
  package (a requirement of this distribution). `ca.read()` finds a
  SynerGEE model's warehouse only when it is named `Warehouse.mdb` and
  is in the same folder (or the model database holds the equipment);
  `converters.arras.synergee.read()` also takes it as an argument.
- DEW models need `module powerflow` and the `openpyxl` package (a
  requirement of this distribution), which reads their equipment
  database. The DEW file and database layouts are not published: the
  reader follows NREL DiTTo's DEW reader and was not tested on a model
  written by DEW (`converters.arras.dew`).
- OpenDSS scripts are parsed, not run: control elements do not act, and
  OpenDSS's switch of loads to constant impedance below `Vminpu` is not
  converted (`converters.arras.opendss`).
- PowerFactory DGS files are converted as PowSyBl converts them to IIDM,
  with the T model of transformers: HVDC, SVCs, motors, towers, and
  characteristics are not converted (`converters.arras.powerfactory`).
- ETAP networks are read from the input data pages of a load flow report
  exported to Excel or text (not from DataX spreadsheets or project
  databases); constant current loads become constant power loads
  (`converters.arras.etap`).
- OpenSTEF forecasts are added to an existing model: `read()` writes a
  player file beside the forecast and adds a `module tape` player whose
  parent is the load the forecast names (or `parent` of
  `converters.arras.openstef.read()`).
- HYPERSIM designs are binary and their layout is not published: they are
  converted by HYPERSIM itself, with the scripts `converters.arras.hypersim`
  writes, which have not been run with HYPERSIM here
  (`converters.arras.hypersim`). PSS/E RAW files are written in the
  revisions HYPERSIM imports (32, 34, 35), without generator costs and DC
  lines (`converters.arras.psse`).
- MATPOWER case files are parsed, not run: only literal assignments are
  read (`converters.arras.matpower`).
- IIDM networks are read from XML or JSON (not binary IIDM) without
  PowSyBl; element ids are not kept (`converters.arras.powsybl`). A
  Dynawo job gives only its network: dynamic models and their parameters
  are not converted (`converters.arras.dynawo`).
- CGMES networks become `module pypower` objects through IIDM's grid
  model; distribution CIM networks become `module powerflow` objects
  (`converters.arras.cim`).
- power-grid-model data are converted as their symmetric (positive
  sequence) equivalent (`converters.arras.pgm`).
- RAW, EPC, AUX, PY, MATPOWER, pandapower, power-grid-model, IIDM, Dynawo, CGMES, PowerFactory, ETAP, and HYPERSIM files need `module pypower`, which the `arras-pypower`
  distribution provides, and OpenSTEF forecasts `module tape` (`arras-tape`); `Model.load_module()` installs it when no
  installed package provides it and `Model.module_installer` is set.

Installation
------------

    pip install "converters[arras] @ git+https://github.com/arras-energy/converters"

The `arras` extra installs `arras-energy/arras`; the other converters of
this distribution do not need it.

Data flow
---------

```mermaid
flowchart LR
    GLM[".glm"] <--> glm[converters.arras.glm] <--> M[(arras.model.Model)]
    JSON[".json"] <--> gldjson[converters.arras.gldjson] <--> M
    RAW[".raw"] <--> psse[converters.arras.psse] <--> P[ppc dict] <--> M
    EPC[".epc"] --> pslf[converters.arras.pslf] --> P
    AUX[".aux"] --> powerworld[converters.arras.powerworld] --> P
    PY[".py"] <--> ppcase[converters.arras.ppcase] <--> P
    MAT[".m"] <--> matpower[converters.arras.matpower] <--> P
    PP[".json (pandapower)"] --> pandapower[converters.arras.pandapower] --> P
    PGM[".json (power-grid-model)"] --> pgm[converters.arras.pgm] --> P
    IIDM[".xiidm .iidm .jiidm"] --> powsybl[converters.arras.powsybl] --> P
    JOBS[".jobs + .iidm (Dynawo)"] --> dynawo[converters.arras.dynawo] --> P
    CGMES[".xml .zip (CGMES)"] --> cim[converters.arras.cim] --> P
    CIMD[".xml (distribution CIM)"] --> cim --> M
    MDB[".mdb (CYME)"] --> cyme[converters.arras.cyme] --> M
    SYN[".mdb (SynerGEE)"] --> synergee[converters.arras.synergee] --> M
    DEW[".dew + .xlsx (DEW)"] --> dew[converters.arras.dew] --> M
    DSS[".dss (OpenDSS)"] --> opendss[converters.arras.opendss] --> M
    DGS[".dgs (PowerFactory)"] --> powerfactory[converters.arras.powerfactory] --> P
    ETAP[".xlsx .csv .txt (ETAP report)"] --> etap[converters.arras.etap] --> P
    OSTEF[".csv .json (OpenSTEF forecast)"] --> openstef[converters.arras.openstef] --> T[tape player] --> M
    HYX["_hypersim.json (HYPERSIM extract)"] --> hypersim[converters.arras.hypersim] --> P
    hypersim --> HYW[".raw + _hypersim.py (HYPERSIM import script)"]
```

Examples
--------

    >>> import os, tempfile
    >>> from arras.oclass import Class
    >>> from arras.model import Model
    >>> import converters.arras as ca
    >>> Class.reset()
    >>> m = Model()
    >>> ca.glm.read(m, "class meter { double power[kW]; } object meter { name m1; power 2 kW; }")
    >>> path = os.path.join(tempfile.mkdtemp(), "meter.json")
    >>> _ = ca.write(m, path)
    >>> n = Model()
    >>> ca.read(n, path)
    >>> n.get_property("m1", "power")
    '2 kW'
    >>> ca.format_of("case14.py"), ca.format_of("https://example.com/model.glm")
    ('py', 'glm')
"""

import os

from arras.model import Model, ModelError
import arras.urls

from converters.arras import glm, gldjson, psse, pslf, powerworld, ppcase, matpower, pandapower, pgm, powsybl, dynawo, cim, cyme, synergee, dew, opendss, powerfactory, etap, openstef, hypersim

FORMATS = {
    "glm": {"extension": ".glm", "module": glm, "read": glm.read, "write": glm.write},
    "json": {"extension": ".json", "module": gldjson, "read": gldjson.read, "write": gldjson.write},
    "raw": {"extension": ".raw", "module": psse, "read": psse.read, "write": psse.write},
    "epc": {"extension": ".epc", "module": pslf, "read": pslf.read, "write": None},
    "aux": {"extension": ".aux", "module": powerworld, "read": powerworld.read, "write": None},
    "py": {"extension": ".py", "module": ppcase, "read": ppcase.read, "write": ppcase.write},
    "matpower": {"extension": ".m", "module": matpower, "read": matpower.read, "write": matpower.write},
    "pandapower": {"extension": ".json", "module": pandapower, "read": pandapower.read, "write": None},
    "pgm": {"extension": ".json", "module": pgm, "read": pgm.read, "write": None},
    "xiidm": {"extension": ".xiidm", "module": powsybl, "read": powsybl.read, "write": None},
    "iidm": {"extension": ".iidm", "module": powsybl, "read": powsybl.read, "write": None},
    "jiidm": {"extension": ".jiidm", "module": powsybl, "read": powsybl.read, "write": None},
    "dynawo": {"extension": ".jobs", "module": dynawo, "read": dynawo.read, "write": None},
    "cim": {"extension": ".xml", "module": cim, "read": cim.read, "write": None},
    "cgmes": {"extension": ".zip", "module": cim, "read": cim.read, "write": None},
    "mdb": {"extension": ".mdb", "module": cyme, "read": cyme.read, "write": None},
    "synergee": {"extension": ".mdb", "module": synergee, "read": synergee.read, "write": None},
    "dew": {"extension": ".dew", "module": dew, "read": dew.read, "write": None},
    "dss": {"extension": ".dss", "module": opendss, "read": opendss.read, "write": None},
    "dgs": {"extension": ".dgs", "module": powerfactory, "read": powerfactory.read, "write": None},
    "etap": {"extension": ".xlsx", "module": etap, "read": etap.read, "write": None},
    "openstef": {"extension": ".csv", "module": openstef, "read": openstef.read, "write": None},
    "hypersim": {"extension": ".ecf", "module": hypersim, "read": hypersim.read, "write": hypersim.write},
}
"""Formats: file extension, module, and the `read` and `write` functions
(`None` when the format cannot be written); `format_of()` takes the first
format with an extension"""

__all__ = ["FORMATS", "format_of", "read", "write", "glm", "gldjson", "psse", "pslf", "powerworld", "ppcase", "matpower", "pandapower", "pgm", "powsybl", "dynawo", "cim", "cyme", "synergee", "dew", "opendss", "powerfactory", "etap", "openstef", "hypersim", "ModelError"]

def format_of(file:str) -> str:
    """The format of a file name or URL, from its extension

    Exceptions
    ----------
    - `arras.model.ModelError`: the extension is not one of `FORMATS`
    """
    ext = arras.urls.extension(file) if arras.urls.is_url(file) else os.path.splitext(file)[1].lower()
    for name, spec in FORMATS.items():
        if spec["extension"] == ext:
            return name
    raise ModelError(f"file type '{ext}' is not supported (use {', '.join(x['extension'] for x in FORMATS.values())})")

def _spec(file:str, fmt:str|None) -> tuple[str,dict]:
    if fmt is None:
        fmt = format_of(file)
    if fmt not in FORMATS:
        raise ModelError(f"format '{fmt}' is not supported (use {', '.join(FORMATS)})")
    return fmt, FORMATS[fmt]

def read(model:Model, file:str, format:str|None=None) -> list[str]|None: # pylint: disable=redefined-builtin
    """Read a file into a model

    Arguments
    ---------
    - `model`: the model to read into (`arras.model.Model`)
    - `file`: file name, or URL of a GLM or JSON file
    - `format`: format name (`FORMATS`; default: from the extension)

    Returns
    -------
    - `list[str]|None`: notes on data not converted (RAW, EPC, AUX, PY,
      MATPOWER, pandapower, power-grid-model, IIDM, Dynawo, CIM, CYME, SynerGEE, DEW,
      OpenDSS, PowerFactory, ETAP, OpenSTEF, and HYPERSIM), else `None`

    Exceptions
    ----------
    - `arras.model.ModelError`: the format is not supported, or the file
      cannot be read or is not valid
    """
    if format is None and format_of(file) == "json" and _is_hypersim_file(file):
        format = "hypersim"
    elif format is None and format_of(file) == "json" and _is_pandapower_file(file):
        format = "pandapower"
    elif format is None and format_of(file) == "json" and _is_pgm_file(file):
        format = "pgm"
    elif format is None and format_of(file) == "mdb" and not arras.urls.is_url(file) and synergee.is_synergee(file):
        format = "synergee"
    return _spec(file, format)[1]["read"](model, file)

def _is_pgm_file(file:str) -> bool:
    """Check whether a local JSON file holds power-grid-model input data"""
    if arras.urls.is_url(file):
        return False
    try:
        with open(file, "r", encoding="utf-8") as fh:
            return pgm.is_pgm(fh.read(4096))
    except (OSError, UnicodeDecodeError):
        return False

def _is_hypersim_file(file:str) -> bool:
    """Check whether a local JSON file holds a HYPERSIM extract"""
    if arras.urls.is_url(file):
        return False
    try:
        with open(file, "r", encoding="utf-8") as fh:
            return hypersim.is_extract(fh.read(4096))
    except (OSError, UnicodeDecodeError):
        return False

def _is_pandapower_file(file:str) -> bool:
    """Check whether a local JSON file holds a pandapower network"""
    if arras.urls.is_url(file):
        return False
    try:
        with open(file, "r", encoding="utf-8") as fh:
            return pandapower.is_pandapower(fh.read(4096))
    except (OSError, UnicodeDecodeError):
        return False

def write(model:Model, file:str, format:str|None=None) -> str: # pylint: disable=redefined-builtin
    """Write a model to a file

    Arguments
    ---------
    - `model`: the model to write (`arras.model.Model`)
    - `file`: file name
    - `format`: format name (`FORMATS`; default: from the extension)

    Returns
    -------
    - `str`: the text written

    Exceptions
    ----------
    - `arras.model.ModelError`: the format is not supported or cannot be
      written (`epc`, `aux`, `pandapower`, `pgm`, `xiidm`, `iidm`, `jiidm`,
      `dynawo`, `cim`, `cgmes`, `mdb`, `synergee`, `dew`, `dss`, `dgs`, `etap`, `openstef`)
    """
    fmt, spec = _spec(file, format)
    if spec["write"] is None:
        raise ModelError(f"format '{fmt}' cannot be written")
    return spec["write"](model, file)
