"""PSS/E RAW (`.raw`) import and export for `arras.model.Model`

`read(model, source)` adds the objects of a Siemens PTI PSS/E power flow case
(revisions 23 through 35) to a model as `module pypower` objects;
`write(model, file)` writes the `module pypower` objects of a model as a
case of revision 32, 34, or 35.

Syntax
------

    from arras.model import Model
    import converters.arras.psse as psse
    m = Model()
    notes = psse.read(m, "IEEE_14_bus.raw")   # file name or RAW text
    text = psse.write(m, "out.raw")           # returns the RAW text; file is optional

Description
-----------

Given a RAW file, `read()` is expected to satisfy:

1. The case is converted to PYPOWER tables as MATPOWER's `psse2mpc` does
   (buses, loads, fixed and switched shunts, generators, branches, 2- and
   3-winding transformers, with a star bus added for each 3-winding
   transformer, and two-terminal DC lines), with the additions listed in
   the documentation of the parser (`converters.arras._psse`, copied from
   `arras-energy/arras-pypower`).
2. The tables become `module pypower` objects as `converters.arras.ppcase`
   describes (`pp_bus_BUS_I`, `pp_gen_N`, `pp_branch_N`, `pp_dcline_N`).
3. The returned notes start with the PSS/E revision the file was read as,
   then list what the PYPOWER format cannot hold and was
   dropped (names, owners, transformer magnetizing admittance, remote
   voltage regulation, switched shunt blocks, VSC and multi-terminal DC
   lines, FACTS devices, ...).

`write()` is expected to write a file of the revision given (35 by
default) that `read()` reads back into the same `bus`, `gen`, and `branch`
tables (bus base voltages of 0 kV are written as 1 kV), as
`converters.arras._rawwrite` describes: bus loads become constant power
loads, bus shunts fixed shunts, branches with a ratio or an angle 2-winding
transformers with impedances on the system base.

What is not promised
--------------------

- `write()` leaves out what a RAW file cannot hold, and says so in the
  notes it logs: generator costs, DC lines, branch angle limits, line
  charging of transformers, and generator columns after `Pmin`. Bus,
  branch, and machine names are written as `BUS N`, circuit `1`, `2`, ...,
  and machine `1`, `2`, ...
- PSS/E has no cost data, so the model has no `gencost` objects.
- Constant current and constant admittance loads become constant power
  loads at the bus voltage in the case (as in `psse2mpc`).
- Bus, branch, and machine names are not kept as object names.

Examples
--------

    >>> from arras.model import Model
    >>> import converters.arras.psse as psse
    >>> m = Model()
    >>> notes = psse.read(m, "src/converters/arras/_test/data/IEEE_14_bus.raw")
    >>> notes[0]
    'PSS/E revision 33'
    >>> len([x for x in m.objects if x.startswith("pp_bus_")])
    14
    >>> print(psse.write(m).splitlines()[0])
    0, 100, 35, 0, 1, 60     / PSS(R)E-35  written by converters.arras

References
----------

- PSS/E program operation manual, power flow raw data file contents
  (revisions 32 to 35)
- MATPOWER `psse2mpc` (https://matpower.org), BSD-3-Clause
- `arras-energy/arras-pypower` `src/pypower/editor/_psse.py`
"""

import logging
import os

from arras.model import Model, ModelError

from converters.arras import _pypower
from converters.arras._psse import parse_raw, RawError
from converters.arras._rawwrite import dump_raw, RawWriteError, REVISIONS as _REVISIONS

_logger = logging.getLogger(__file__)

REVISIONS = _REVISIONS
"""PSS/E revisions `write()` writes: 32, 34, and 35, those OPAL-RT HYPERSIM imports"""

def read(model:Model, source:str) -> list[str]:
    """Add the objects of a PSS/E RAW case to a model

    Arguments
    ---------
    - `model`: the model to add to (`arras.model.Model`)
    - `source`: RAW file name, or RAW text (any string that contains a
      newline)

    Returns
    -------
    - `list[str]`: the PSS/E revision the file was read as, then notes on
      the case data that was not converted or not added

    Exceptions
    ----------
    - `arras.model.ModelError`: the file cannot be read or is not a
      readable RAW case, or a value is not valid; `module pypower` cannot
      be loaded
    """
    if "\n" in source:
        text = source
    else:
        try:
            # PSS/E names may be Latin-1
            with open(source, "r", encoding="utf-8", errors="replace") as fh:
                text = fh.read()
        except OSError as err:
            raise ModelError(f"unable to read '{source}' ({err})") from err
    try:
        data, notes = parse_raw(text)
    except RawError as err:
        raise ModelError(f"invalid PSS/E RAW file: {err}") from err
    revision = data.pop("psse_revision")
    return [f"PSS/E revision {revision}"] + notes + _pypower.from_ppc(model, data)

def write(model:Model, file:str|None=None, revision:int=35) -> str:
    """Write the `module pypower` objects of a model as a PSS/E RAW case

    Arguments
    ---------
    - `model`: the model to write (`arras.model.Model`)
    - `file`: file name (default: only return the text)
    - `revision`: PSS/E revision (`REVISIONS`: 32, 34, or 35)

    Returns
    -------
    - `str`: the RAW text

    Exceptions
    ----------
    - `arras.model.ModelError`: the model has no `pypower.bus` objects, the
      revision cannot be written, or a generator or branch refers to a bus
      that is not defined
    """
    title = os.path.splitext(os.path.basename(file))[0] if file else ""
    try:
        text, notes = dump_raw(_pypower.to_ppc(model), revision, title=title)
    except RawWriteError as err:
        raise ModelError(f"unable to write the PSS/E case: {err}") from err
    for note in notes:
        _logger.warning(note)
    if file is not None:
        with open(file, "w", encoding="utf-8") as fh:
            fh.write(text)
    return text
