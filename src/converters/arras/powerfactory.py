"""DIgSILENT PowerFactory DGS (`.dgs`) import for `arras.model.Model`

`read(model, source)` adds a network exported from PowerFactory as a DGS
file (ASCII, DGS 5 to 7) to a model as `module pypower` objects. DGS is an
input format only: there is no `write()`.

Syntax
------

    from arras.model import Model
    import converters.arras.powerfactory as powerfactory
    m = Model()
    notes = powerfactory.read(m, "network.dgs")

Description
-----------

Given a DGS file, `read()` is expected to satisfy:

1. The file is read as text (UTF-8, or Latin-1 when it is not UTF-8):
   tables start with a `$$Class;column(type);...` header, values may use a
   decimal comma, and matrix attributes (`mTaps:i:j`) are read.
2. The network is converted to the IIDM grid model as PowSyBl imports DGS,
   then to PYPOWER tables on a 100 MVA base
   (`converters.arras._iidm.iidm_to_ppc()`), as the documentation of the
   parser (`converters.arras._dgs`) describes: terminals joined by closed
   couplers, lines, common impedances, two-winding transformers (the T
   model of their leakage impedance and magnetizing admittance, at their
   taps or measured taps), three-winding transformers, loads, medium
   voltage loads, synchronous machines, static generators, external
   grids, and shunts. A PYPOWER power flow of the converted network gives
   the voltages PowerFactory reports for the test networks (within 3e-6 pu
   and 1e-3 degrees).
3. Buses are numbered in the order of the terminals; a three-winding
   transformer's star bus is numbered after them. The reference bus is
   the terminal of the machine with `ip_ctrl` 1 or bus type `SL`, or,
   when there is none, of the regulating machine of largest active power.
   Terminal voltages of a PowerFactory solution (`m:u`, `m:phiu`) are the
   initial voltages.
4. The tables become `module pypower` objects as `converters.arras.ppcase`
   describes (`pp_bus_N`, `pp_gen_N`, `pp_branch_N`).
5. The returned notes list what the PYPOWER format cannot hold and was
   changed or dropped, and the classes that were not converted.

What is not promised
--------------------

- Only the classes listed above are converted: HVDC, motors, SVCs,
  series capacitors, towers and line geometries, and characteristics
  (`ChaRef`) are not.
- Loads are constant power loads (load types are not applied), automatic
  tap changers and voltage controllers are fixed at their current state,
  and zero sequence data are dropped.
- PowerFactory binary (`.pfd`) and XML (`.dz`) exports are not read.

Examples
--------

    >>> from arras.model import Model
    >>> import converters.arras.powerfactory as powerfactory
    >>> m = Model()
    >>> notes = powerfactory.read(m, "src/converters/arras/_test/data/powerfactory/ieee14.dgs")
    >>> notes[0].split(":")[0]
    '1 network(s) without a reference machine'
    >>> len([x for x in m.objects if x.startswith("pp_branch_")])
    20

References
----------

- DIgSILENT PowerFactory, DGS interface (DGS 5 to 7 ASCII format)
- PowSyBl PowerFactory converter (https://github.com/powsybl/powsybl-core,
  `powerfactory`), MPL-2.0: the conversion of DGS classes to IIDM
"""

from arras.model import Model, ModelError

from converters.arras import _pypower
from converters.arras._dgs import load_dgs, dgs_to_iidm, DgsError
from converters.arras._iidm import iidm_to_ppc, IidmError

def read(model:Model, source:str) -> list[str]:
    """Add a PowerFactory DGS network to a model

    Arguments
    ---------
    - `model`: the model to add to (`arras.model.Model`)
    - `source`: DGS file name, or DGS text (any string that contains a
      `$$` table header)

    Returns
    -------
    - `list[str]`: notes on the network data that was not converted or
      was changed

    Exceptions
    ----------
    - `arras.model.ModelError`: the file cannot be read or is not a DGS
      file, an element refers to an undefined object, or a value is not
      valid; `module pypower` cannot be loaded
    """
    if "$$" in source and "\n" in source:
        text = source
    else:
        try:
            with open(source, "rb") as fh:
                raw = fh.read()
        except OSError as err:
            raise ModelError(f"unable to read '{source}' ({err})") from err
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            text = raw.decode("latin-1")
    try:
        network, notes = dgs_to_iidm(load_dgs(text))
        data, more = iidm_to_ppc(network)
    except (DgsError, IidmError) as err:
        raise ModelError(f"invalid DGS data: {err}") from err
    return notes + more + _pypower.from_ppc(model, data)
