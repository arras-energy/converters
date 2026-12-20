"""PYPOWER case file (`.py`) import and export for `arras.model.Model`

`read(model, source)` adds the objects of a PYPOWER case file to a model as
`module pypower` objects; `write(model, file)` writes the `module pypower`
objects of a model as a PYPOWER case file.

Syntax
------

    from arras.model import Model
    import converters.arras.ppcase as ppcase
    m = Model()
    ppcase.read(m, "case14.py")           # file name or Python text
    text = ppcase.write(m, "out.py")      # returns the Python text; file is optional

Description
-----------

Given a PYPOWER case file, `read()` is expected to satisfy:

1. The file is parsed with `ast` and never run. The case is the dict
   assigned to a variable (`ppc = {...}`, optionally followed by
   `ppc[key] = ...`) or returned as a dict literal, in the function named
   for the file first (`case14()` in `case14.py`).
2. `module pypower` is loaded (`Model.load_module()`; the `arras-pypower`
   distribution provides it), and `pypower::version` and
   `pypower::baseMVA` are set from the case.
3. Each `bus` row becomes a `pypower.bus` object named `pp_bus_BUS_I`; each
   `gen` row a `pypower.gen` object `pp_gen_N` (counted from 1) whose
   parent is its bus; each `branch` row a `pypower.branch` object
   `pp_branch_N` with `from` and `to` set to its buses; each `gencost` row a
   `pypower.gencost` object `pp_gencost_N` whose parent is generator N; and
   each `dcline` row a `pypower.dcline` object `pp_dcline_N`. Values carry
   the units of the `pypower` properties, and status and type codes become
   their keywords.
4. Either every object is added or none is (`Model.add_objects()`).

`write()` is expected to write a file that `read()` and PYPOWER read back
into the same table rows: the function is named for the file (`case` when
the name is not a Python identifier) and returns `ppc`.

What is not promised
--------------------

- `dclinecost`, `storage`, `areas`, `series`, and geodata values other than
  each bus's first location have no `pypower` class: `read()` returns a
  note for each and does not add them.
- `write()` writes only the `module pypower` objects `bus`, `gen`,
  `branch`, `gencost`, and `dcline`; other objects of the model are left
  out.
- `dcline` objects hold `Sfrom = PF + j QF` and `Sto = PT + j QT` (MVA
  into the line at its 'from' end and out of it at its 'to' end), as the
  `pypower.dcline` class documents and `arras-pypower` solves them (#46).
  GLM files written with gridlabd's column order (`Sfrom = Pf + j Pt`,
  `Sto = Qf + j Qt`: `gridlabd convert -t pypower`, and Arras PyPower and
  these converters before #46) are read with their flows swapped.

Examples
--------

    >>> from arras.model import Model
    >>> import converters.arras.ppcase as ppcase
    >>> m = Model()
    >>> ppcase.read(m, "src/converters/arras/_test/data/case14.py")
    []
    >>> m.get_property("pp_bus_1", "type"), m.get_property("pp_gen_1", "parent")
    ('REF', 'pp_bus_1')
    >>> print(ppcase.write(m).split("ppc[\\"bus\\"]")[1].split("\\n")[1])
            [1, 3, 0, 0, 0, 0, 1, 1.06, 0, 0, 1, 1.06, 0.94],

References
----------

- PYPOWER case format: `pypower.caseformat` (https://github.com/rwl/PYPOWER)
- `arras-energy/arras-pypower` `src/pypower/editor/case.py` (`Case.load()`, `Case._dump_py()`)
"""

import io
import os

from arras.model import Model, ModelError

from converters.arras import _pypower

def read(model:Model, source:str) -> list[str]:
    """Add the objects of a PYPOWER case file to a model

    Arguments
    ---------
    - `model`: the model to add to (`arras.model.Model`)
    - `source`: PYPOWER case file name, or Python text (any string that
      contains a newline)

    Returns
    -------
    - `list[str]`: notes on the case data that was not added

    Exceptions
    ----------
    - `arras.model.ModelError`: the file cannot be read, holds no case, or a
      value is not valid; `module pypower` cannot be loaded
    """
    if "\n" in source:
        text, name = source, "case"
    else:
        try:
            with open(source, "r", encoding="utf-8") as fh:
                text = fh.read()
        except OSError as err:
            raise ModelError(f"unable to read '{source}' ({err})") from err
        name = os.path.splitext(os.path.basename(source))[0]
    return _pypower.from_ppc(model, _pypower.parse_py(text, name))

def write(model:Model, file:str|None=None, name:str|None=None) -> str:
    """Write the `module pypower` objects of a model as a PYPOWER case file

    Arguments
    ---------
    - `model`: the model to write (`arras.model.Model`)
    - `file`: file name (default: only return the text)
    - `name`: name of the case function (default: the file name without
      its extension, else `case`)

    Returns
    -------
    - `str`: the Python text

    Exceptions
    ----------
    - `arras.model.ModelError`: the model has no `pypower.bus` objects
    """
    data = _pypower.to_ppc(model)
    if name is None:
        name = os.path.splitext(os.path.basename(file))[0] if file else "case"
    if not name.isidentifier():
        name = "case"
    fmt = _pypower._fmt # pylint: disable=protected-access
    out = io.StringIO()
    out.write(f'''"""PYPOWER case {name} (written by converters.arras.ppcase)"""

from numpy import array

def {name}():
    """Power flow data for {len(data["bus"])} bus, {len(data["gen"])} generator case.

    @return: PYPOWER case dict
    """
    ppc = {{"version": '{data["version"]}'}}

    ## system MVA base
    ppc["baseMVA"] = {fmt(data["baseMVA"])}
''')
    for table in ("bus", "gen", "branch", "gencost", "dcline"):
        if not data.get(table):
            continue
        header = " ".join(_pypower.COLUMNS[table]) if table != "gencost" \
            else "model startup shutdown ncost c(n-1) ... c0 (or x1 y1 ... xn yn)"
        out.write(f"\n    ## {table} data\n    # {header}\n")
        out.write(f'    ppc["{table}"] = array([\n')
        rows = [", ".join(fmt(_tidy(v)) for v in row) for row in data[table]]
        out.write("".join(f"        [{r}],\n" for r in rows))
        out.write("    ])\n")
    out.write("\n    return ppc\n")
    text = out.getvalue()
    if file is not None:
        with open(file, "w", encoding="utf-8") as fh:
            fh.write(text)
    return text

def _tidy(value:int|float) -> int|float:
    """Whole floats are written as integers, as PYPOWER case files do"""
    if isinstance(value, float) and value.is_integer() and abs(value) < 1e15:
        return int(value)
    return value
