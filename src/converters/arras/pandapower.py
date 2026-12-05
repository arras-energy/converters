"""pandapower network (`.json`) import for `arras.model.Model`

`read(model, source)` adds the elements of a pandapower network saved as
JSON (`pandapower.to_json()`; tested with files of pandapower 2.14 and
3.5) to a model as `module pypower` objects. pandapower is an input format
only: there is no `write()`.

Syntax
------

    from arras.model import Model
    import converters.arras.pandapower as pandapower
    m = Model()
    notes = pandapower.read(m, "network.json")   # file name or JSON text

Description
-----------

Given a pandapower JSON network, `read()` is expected to satisfy:

1. The file is read with `json`; nothing in it is run, and pandapower need
   not be installed. Other pandapower file formats (pickle, Excel, SQL)
   are not read.
2. The network is converted to PYPOWER tables as pandapower's
   `to_ppc(trafo_model="pi")` does (buses, loads, static generators,
   storage, motors, shunts, wards and extended wards, external grids,
   generators, lines, 2- and 3-winding transformers with tap changers,
   impedances, bus-bus and branch switches, and polynomial and
   piecewise linear costs), with a two-terminal `dcline` row for each DC
   line, and with the differences listed in the documentation of the
   parser (`converters.arras._pandapower`).
3. Bus numbers are the pandapower bus index plus 1; buses added for
   3-winding transformer star points, extended ward internal buses, and
   open branch ends are numbered after the largest.
4. The tables become `module pypower` objects as `converters.arras.ppcase`
   describes (`pp_bus_N`, `pp_gen_N`, `pp_branch_N`, `pp_gencost_N`,
   `pp_dcline_N`), and bus coordinates become the `latitude` and
   `longitude` of the buses.
5. The returned notes start with the pandapower version that wrote the
   file, then list what the PYPOWER format cannot hold and was dropped
   (voltage dependent load fractions, iron losses and line shunt
   conductance, tap characteristics, DC grids, FACTS devices, ...).

What is not promised
--------------------

- Element names are not kept as object names, and element types and
  `std_type` names are not kept.
- A power flow of the model matches pandapower's (`runpp()`) only where
  the notes report nothing dropped: iron losses, line shunt conductance,
  and voltage dependent loads change the solution, and PYPOWER's power
  flow does not solve DC lines (pandapower models each as a pair of
  generators).
- Costs of static generators, loads, storage, and DC lines, and reactive
  power costs, are not converted.

Examples
--------

    >>> from arras.model import Model
    >>> import converters.arras.pandapower as pandapower
    >>> m = Model()
    >>> notes = pandapower.read(m, "src/converters/arras/_test/data/case14_pandapower.json")
    >>> notes[0]
    'pandapower version 3.5.6'
    >>> len([x for x in m.objects if x.startswith("pp_bus_")])
    14

References
----------

- pandapower `pd2ppc.py`, `build_bus.py`, `build_gen.py`,
  `build_branch.py`, `converter/pypower/to_ppc.py`
  (https://www.pandapower.org), BSD-3-Clause
"""

from arras.model import Model, ModelError

from converters.arras import _pypower
from converters.arras._pandapower import parse_net, NetError

def is_pandapower(text:str) -> bool:
    """Check whether the start of a JSON text is a pandapower network"""
    return '"pandapowerNet"' in text[:4096]

def read(model:Model, source:str) -> list[str]:
    """Add the elements of a pandapower JSON network to a model

    Arguments
    ---------
    - `model`: the model to add to (`arras.model.Model`)
    - `source`: JSON file name, or JSON text (any string that starts with
      `{`)

    Returns
    -------
    - `list[str]`: the pandapower version that wrote the file, then notes
      on the network data that was not converted or not added

    Exceptions
    ----------
    - `arras.model.ModelError`: the file cannot be read or is not a
      pandapower network, an element refers to a bus that is not defined,
      or a value is not valid; `module pypower` cannot be loaded
    """
    if source.lstrip().startswith("{"):
        text = source
    else:
        try:
            with open(source, "r", encoding="utf-8") as fh:
                text = fh.read()
        except OSError as err:
            raise ModelError(f"unable to read '{source}' ({err})") from err
    try:
        data, notes = parse_net(text)
    except NetError as err:
        raise ModelError(f"invalid pandapower network: {err}") from err
    version = data.pop("pandapower_version")
    return [f"pandapower version {version}"] + notes + _pypower.from_ppc(model, data)
