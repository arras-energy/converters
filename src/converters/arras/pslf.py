"""GE PSLF EPC (`.epc`) import for `arras.model.Model`

`read(model, source)` adds the objects of a GE PSLF power flow case (the
EPC "Electric Power Case" text format, as written by PSLF and by
PowerWorld Simulator) to a model as `module pypower` objects. EPC is an
input format only: there is no `write()`.

Syntax
------

    from arras.model import Model
    import converters.arras.pslf as pslf
    m = Model()
    notes = pslf.read(m, "case.epc")      # file name or EPC text

Description
-----------

Given an EPC file, `read()` is expected to satisfy:

1. The case is converted to PYPOWER tables (buses, loads, fixed and line
   shunts, static var devices at their present admittance, generators,
   branches, multi-section lines, and 2- and 3-winding transformers), as
   the documentation of the parser (`converters.arras._pslf`) describes:
   sections of a multi-section line are joined through added buses, and
   a star bus is added for each 3-winding transformer that does not name
   an internal bus of the case.
2. The tables become `module pypower` objects as `converters.arras.ppcase`
   describes (`pp_bus_BUS_I`, `pp_gen_N`, `pp_branch_N`).
3. The returned notes start with the first line of the case title, then
   list what the PYPOWER format cannot hold and was dropped (names,
   owners, transformer magnetizing admittance, regulation settings,
   static var device control data, DC data, and the other sections), and
   any data that was replaced by a default.

What is not promised
--------------------

- PSLF has no cost data, so the model has no `gencost` objects.
- Current and impedance parts of loads become constant power loads at the
  bus voltage in the case (as `converters.arras.psse` does for PSS/E).
- Bus, branch, and machine names are not kept as object names.
- DC buses, lines, and converters are not converted.
- The field positions were checked on EPC files written by PSLF and
  PowerWorld Simulator, where PYPOWER power flow of the converted case
  reproduces the voltages of the case; the conversion of fields those
  files leave at their defaults (winding nominal voltages, transformer
  MVA bases, fixed taps, 3-winding transformers, static var devices) is
  taken from the PSLF field names and has not been compared with PSLF
  power flow results.

Examples
--------

    >>> from arras.model import Model
    >>> import converters.arras.pslf as pslf
    >>> m = Model()
    >>> notes = pslf.read(m, "src/converters/arras/_test/data/ieee14.epc")
    >>> notes[0]
    'PSLF case: IEEE 14-bus test case (PYPOWER case14) in PSLF EPC layout'
    >>> len([x for x in m.objects if x.startswith("pp_bus_")])
    14

References
----------

- GE Vernova, PSLF (Positive Sequence Load Flow) user's manual, EPC file
  format
- MATPOWER `psse2mpc` (https://matpower.org), BSD-3-Clause, for the load
  and 3-winding transformer conversions
"""

from arras.model import Model, ModelError

from converters.arras import _pypower
from converters.arras._pslf import parse_epc, EpcError

def read(model:Model, source:str) -> list[str]:
    """Add the objects of a PSLF EPC case to a model

    Arguments
    ---------
    - `model`: the model to add to (`arras.model.Model`)
    - `source`: EPC file name, or EPC text (any string that contains a
      newline)

    Returns
    -------
    - `list[str]`: the first line of the case title, then notes on the
      case data that was not converted or not added

    Exceptions
    ----------
    - `arras.model.ModelError`: the file cannot be read or is not a
      readable EPC case, or a value is not valid; `module pypower` cannot
      be loaded
    """
    if "\n" in source:
        text = source
    else:
        try:
            # PSLF names may be Latin-1
            with open(source, "r", encoding="utf-8", errors="replace") as fh:
                text = fh.read()
        except OSError as err:
            raise ModelError(f"unable to read '{source}' ({err})") from err
    try:
        data, notes = parse_epc(text)
    except EpcError as err:
        raise ModelError(f"invalid PSLF EPC file: {err}") from err
    title = data.pop("pslf_title")
    head = f"PSLF case: {title}" if title else "PSLF case (no title)"
    return [head] + notes + _pypower.from_ppc(model, data)
