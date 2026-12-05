"""PowerWorld auxiliary (`.aux`) import for `arras.model.Model`

`read(model, source)` adds the power flow objects of a PowerWorld Simulator
auxiliary file to a model as `module pypower` objects. PowerWorld is an
input format only: there is no `write()`.

Syntax
------

    from arras.model import Model
    import converters.arras.powerworld as powerworld
    m = Model()
    notes = powerworld.read(m, "IEEE_14_bus.aux")   # file name or AUX text

Description
-----------

Given an auxiliary file, `read()` is expected to satisfy:

1. The DATA sections, with legacy (`DATA (BUS, [BusNum, ...])`) or concise
   (`Bus (Number, ...)`) headers and field names, are converted to PYPOWER
   tables (buses, loads, shunts, generators, branches and transformers) as
   the documentation of the parser (`converters.arras._powerworld`)
   describes.
2. The tables become `module pypower` objects as `converters.arras.ppcase`
   describes (`pp_bus_BUS_I`, `pp_gen_N`, `pp_branch_N`).
3. The returned notes start with the header format of the DATA sections
   the file was read as, then list what the PYPOWER format cannot hold, or
   the reader does not convert, and was dropped (names, other object
   types, SCRIPT sections, remote voltage regulation, transformer fixed
   taps, ...).

What is not promised
--------------------

- PowerWorld binary cases (`.pwb`, `.pwx`) cannot be read; save the case
  as an auxiliary file in PowerWorld Simulator first.
- Files whose objects are keyed by bus name (`BusName_NomVolt`, the
  "Secondary Keys" auxiliary format) or by `ObjectID` are not read.
- PowerWorld cost data is not converted, so the model has no `gencost`
  objects; DC lines, 3-winding transformer records, and line shunts are
  not converted.
- Bus types are worked out from the slack flag and the generators at each
  bus, since PowerWorld does not store them.
- Constant current and constant impedance loads become constant power
  loads at the bus voltage in the case (as for PSS/E RAW files).
- Bus, branch, and machine names are not kept as object names.

Examples
--------

    >>> from arras.model import Model
    >>> import converters.arras.powerworld as powerworld
    >>> m = Model()
    >>> notes = powerworld.read(m, "src/converters/arras/_test/data/IEEE_14_bus.aux")
    >>> notes[0]
    'PowerWorld AUX, legacy DATA sections'
    >>> len([x for x in m.objects if x.startswith("pp_bus_")])
    14

References
----------

- PowerWorld Simulator Auxiliary File Format,
  https://www.powerworld.com/WebHelp/Content/Other_Documents/Auxiliary-File-Format.pdf
- Record Specification and File Format for Specifying a Power Flow Case,
  https://www.powerworld.com/WebHelp/Content/Other_Documents/ExportFormatNetworkModel.pdf
"""

from arras.model import Model, ModelError

from converters.arras import _pypower
from converters.arras._powerworld import parse_aux, AuxError

def read(model:Model, source:str) -> list[str]:
    """Add the power flow objects of a PowerWorld auxiliary file to a model

    Arguments
    ---------
    - `model`: the model to add to (`arras.model.Model`)
    - `source`: AUX file name, or AUX text (any string that contains a
      newline)

    Returns
    -------
    - `list[str]`: the header format of the DATA sections the file was
      read as, then notes on the case data that was not converted or not
      added

    Exceptions
    ----------
    - `arras.model.ModelError`: the file cannot be read or is not a
      readable auxiliary file, or a value is not valid; `module pypower`
      cannot be loaded
    """
    if "\n" in source:
        text = source
    else:
        try:
            # PowerWorld writes names in the system code page
            with open(source, "r", encoding="utf-8", errors="replace") as fh:
                text = fh.read()
        except OSError as err:
            raise ModelError(f"unable to read '{source}' ({err})") from err
    try:
        data, notes = parse_aux(text)
    except AuxError as err:
        raise ModelError(f"invalid PowerWorld auxiliary file: {err}") from err
    style = data.pop("aux_format")
    return [f"PowerWorld AUX, {style} DATA sections"] + notes + _pypower.from_ppc(model, data)
