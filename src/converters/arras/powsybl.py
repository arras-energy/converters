"""PowSyBl IIDM network (`.xiidm`, `.iidm`, `.jiidm`) import for `arras.model.Model`

`read(model, source)` adds a PowSyBl network saved in the IIDM format
(XML or JSON) to a model as `module pypower` objects. IIDM is an input
format only: there is no `write()`.

Syntax
------

    from arras.model import Model
    import converters.arras.powsybl as powsybl
    m = Model()
    notes = powsybl.read(m, "network.xiidm")   # file name, or XML or JSON text

Description
-----------

Given an IIDM network, `read()` is expected to satisfy:

1. The file is read with `xml.etree` or `json`; PowSyBl and Java are not
   needed. XML files of IIDM versions 1.0 to 1.18 and JSON files are
   read; binary IIDM (`.biidm`) is not.
2. The network is converted to PYPOWER tables on a 100 MVA base as the
   documentation of the parser (`converters.arras._iidm`) describes:
   buses of bus-breaker and node-breaker voltage levels, lines, two- and
   three-winding transformers at their current taps, generators,
   loads, batteries, shunt and static var compensators, boundary (dangling)
   lines and tie lines, and HVDC lines with VSC or LCC converter stations
   (as `dcline` rows). Subnetworks are read with the network.
3. Buses are numbered from 1 in file order; a three-winding
   transformer's star bus and a boundary line's boundary bus are added
   where they appear.
4. The reference bus is the bus of the `slackTerminal` extension when it
   holds a voltage regulating generator, else the bus of the largest
   voltage regulating generator of its island; islands with none are not
   solved (bus type 4).
5. The tables become `module pypower` objects as `converters.arras.ppcase`
   describes (`pp_bus_N`, `pp_gen_N`, `pp_branch_N`, `pp_dcline_N`).
6. The returned notes list what the PYPOWER format cannot hold and was
   changed or dropped (regulating tap changers and shunts fixed at their
   steps, remote voltage regulation made local, voltage dependent loads,
   capability curves, disconnected elements, detailed DC networks, ...).

What is not promised
--------------------

- Element ids and names are not kept as object names.
- A PYPOWER power flow of the model matches PowSyBl OpenLoadFlow's
  (with no slack distribution, reactive limits, or tap, shunt, and phase
  shifter regulation, and local voltage regulation) when the slack buses
  agree: the tests find the bus voltages within 2e-6 pu and 2e-5
  degrees on six networks (`_test/data/make_iidm.py`), except the angles
  of an island whose PowSyBl slack bus holds no voltage regulating
  generator.
- Operational limits other than the permanent limits (temporary limits,
  limit groups that are not selected) are not converted; branch ratings
  are the permanent limit of side 1, else of side 2.
- Costs are not part of IIDM: there are no `gencost` objects.

Examples
--------

    >>> from arras.model import Model
    >>> import converters.arras.powsybl as powsybl
    >>> m = Model()
    >>> powsybl.read(m, "src/converters/arras/_test/data/ieee14.xiidm")
    []
    >>> m.get_property("pp_bus_1", "type"), m.get_property("pp_bus_1", "Vm")
    ('REF', '1.06 pu.kV')

References
----------

- PowSyBl grid model and IIDM formats
  (https://powsybl.readthedocs.io/projects/powsybl-core), MPL-2.0
"""

from arras.model import Model, ModelError

from converters.arras import _pypower
from converters.arras._iidm import load_iidm, iidm_to_ppc, IidmError

def read(model:Model, source:str) -> list[str]:
    """Add a PowSyBl IIDM network to a model

    Arguments
    ---------
    - `model`: the model to add to (`arras.model.Model`)
    - `source`: IIDM file name (XML or JSON), or XML or JSON text (any
      string that starts with `<` or `{`)

    Returns
    -------
    - `list[str]`: notes on the network data that was not converted or
      was changed

    Exceptions
    ----------
    - `arras.model.ModelError`: the file cannot be read or is not an IIDM
      network, an element refers to one that is not defined, or a value is
      not valid; `module pypower` cannot be loaded
    """
    text = _text(source)
    try:
        data, notes = iidm_to_ppc(load_iidm(text))
    except IidmError as err:
        raise ModelError(f"invalid IIDM network: {err}") from err
    return notes + _pypower.from_ppc(model, data)

def _text(source:str) -> str:
    if source.lstrip()[:1] in ("<", "{"):
        return source
    try:
        with open(source, "r", encoding="utf-8") as fh:
            return fh.read()
    except (OSError, UnicodeDecodeError) as err:
        raise ModelError(f"unable to read '{source}' ({err})") from err
