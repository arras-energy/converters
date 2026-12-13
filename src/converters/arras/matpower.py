"""MATPOWER case file (`.m`) import and export for `arras.model.Model`

`read(model, source)` adds the data of a MATPOWER case file to a model as
`module pypower` objects; `write(model, file)` writes the `module pypower`
objects of a model as a MATPOWER version 2 case file.

Syntax
------

    from arras.model import Model
    import converters.arras.matpower as matpower
    m = Model()
    notes = matpower.read(m, "case14.m")      # file name or MATLAB text
    text = matpower.write(m, "out.m")         # returns the text; file is optional

Description
-----------

Given a MATPOWER case file, `read()` is expected to satisfy:

1. The file is parsed, not run (MATLAB or Octave is not needed). The case
   is read from the literal assignments of the case function: the fields
   of the struct it returns in version 2 files (`mpc.bus = [ ... ];`), or
   the variables it returns in version 1 files (`function [baseMVA, bus,
   gen, branch, areas, gencost] = case9`). Matrix values are numbers,
   `Inf`, `NaN`, or arithmetic of them.
2. Version 1 tables are converted to version 2 as MATPOWER's
   `loadcase()` does (generator columns after `Pmin` are 0, branch angle
   limits are -360 and 360 degrees); version 2 generator rows with fewer
   than 21 columns get zeros, and branch rows with 11 columns get the
   angle limits.
3. The tables become `module pypower` objects as `converters.arras.ppcase`
   describes (`pp_bus_N`, `pp_gen_N`, `pp_branch_N`, `pp_gencost_N`,
   `pp_dcline_N`): MATPOWER and PYPOWER tables have the same columns.
4. The returned notes list what was not converted: other fields
   (`bus_name`, `gentype`, `genfuel`, ...), `areas` and `dclinecost`
   tables, assignments to other variables, and statements that were not
   evaluated.

`write()` is expected to write a version 2 case file that `read()`,
MATPOWER, and Octave read back into the same table rows: the function is
named for the file (`case` when the name is not a MATLAB identifier).

What is not promised
--------------------

- Case files that compute their tables (indexed assignments such as
  `mpc.gen(:, PMAX) = 100;`, loops, function calls) are read without those
  statements; a note counts them.
- Bus names and other added fields are not kept.
- `write()` writes only the `module pypower` objects `bus`, `gen`,
  `branch`, `gencost`, and `dcline`.

Examples
--------

    >>> from arras.model import Model
    >>> import converters.arras.matpower as matpower
    >>> m = Model()
    >>> matpower.read(m, "src/converters/arras/_test/data/case14.m")
    ["'bus_name' (14 values) not added: module pypower has no property for it"]
    >>> m.get_property("pp_bus_1", "type"), m.get_property("pp_branch_1", "x")
    ('REF', '0.05917 pu.Ohm')
    >>> matpower.write(m).split("mpc.bus = [")[1].split("\\n")[1].split()
    ['1', '3', '0', '0', '0', '0', '1', '1.06', '0', '0', '1', '1.06', '0.94;']

References
----------

- MATPOWER case format: `caseformat` (https://matpower.org,
  https://github.com/MATPOWER/matpower `lib/caseformat.m`)
"""

import os
import re

from arras.model import Model, ModelError

from converters.arras import _pypower
from converters.arras._matpower import parse_m, dump_m, CaseError

def read(model:Model, source:str) -> list[str]:
    """Add the data of a MATPOWER case file to a model

    Arguments
    ---------
    - `model`: the model to add to (`arras.model.Model`)
    - `source`: MATPOWER case file name, or MATLAB text (any string that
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
        text = source
    else:
        try:
            with open(source, "r", encoding="utf-8", errors="replace") as fh:
                text = fh.read()
        except OSError as err:
            raise ModelError(f"unable to read '{source}' ({err})") from err
    try:
        data, notes = parse_m(text)
    except CaseError as err:
        raise ModelError(f"invalid MATPOWER case: {err}") from err
    return notes + _pypower.from_ppc(model, data)

def write(model:Model, file:str|None=None, name:str|None=None) -> str:
    """Write the `module pypower` objects of a model as a MATPOWER case file

    Arguments
    ---------
    - `model`: the model to write (`arras.model.Model`)
    - `file`: file name (default: only return the text)
    - `name`: name of the case function (default: the file name without
      its extension, else `case`)

    Returns
    -------
    - `str`: the MATLAB text

    Exceptions
    ----------
    - `arras.model.ModelError`: the model has no `pypower.bus` objects
    """
    data = _pypower.to_ppc(model)
    if name is None:
        name = os.path.splitext(os.path.basename(file))[0] if file else "case"
    if not re.fullmatch(r"[A-Za-z]\w*", name):
        name = "case"
    text = dump_m(data, name)
    if file is not None:
        with open(file, "w", encoding="utf-8") as fh:
            fh.write(text)
    return text
