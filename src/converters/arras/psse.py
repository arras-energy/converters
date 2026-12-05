"""PSS/E RAW (`.raw`) import for `arras.model.Model`

`read(model, source)` adds the objects of a Siemens PTI PSS/E power flow case
(revisions 23 through 35) to a model as `module pypower` objects. PSS/E is an
input format only: there is no `write()`.

Syntax
------

    from arras.model import Model
    import converters.arras.psse as psse
    m = Model()
    notes = psse.read(m, "IEEE_14_bus.raw")   # file name or RAW text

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

What is not promised
--------------------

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

References
----------

- MATPOWER `psse2mpc` (https://matpower.org), BSD-3-Clause
- `arras-energy/arras-pypower` `src/pypower/editor/_psse.py`
"""

from arras.model import Model, ModelError

from converters.arras import _pypower
from converters.arras._psse import parse_raw, RawError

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
