"""power-grid-model input data (`.json`) import for `arras.model.Model`

`read(model, source)` adds a power-grid-model network, its input data
serialized as JSON (`power_grid_model.utils.json_serialize()`), to a model
as `module pypower` objects. power-grid-model is an input format only:
there is no `write()`.

Syntax
------

    from arras.model import Model
    import converters.arras.pgm as pgm
    m = Model()
    notes = pgm.read(m, "network.json")   # file name or JSON text

Description
-----------

Given power-grid-model input data, `read()` is expected to satisfy:

1. The file is read with `json`; power-grid-model need not be installed.
   The row layout and the compact layout (`attributes`) are read; batch
   data and msgpack files are not.
2. The network is converted to PYPOWER tables on a 100 MVA base as the
   documentation of the parser (`converters.arras._pgm`) describes, so
   that a PYPOWER power flow gives power-grid-model's symmetric power flow:
   nodes (joined by closed links), lines, generic branches, two- and
   three-winding transformers at their taps, sources behind their
   impedance, loads, generators, and shunts.
3. Bus numbers follow the nodes; a three-winding transformer's star bus
   and the internal bus of each source are numbered after them. The
   first source's internal bus is the reference bus; its generator holds
   `u_ref`.
4. The tables become `module pypower` objects as `converters.arras.ppcase`
   describes (`pp_bus_N`, `pp_gen_N`, `pp_branch_N`).
5. The returned notes list what the PYPOWER format cannot hold and was
   changed or dropped.

What is not promised
--------------------

- Asymmetric data are converted as their symmetric equivalent: asymmetric
  loads and generators are the sums of their phases, and asymmetric lines
  are not converted; zero sequence and grounding data are dropped.
- Constant current loads become constant power loads, and tap regulators
  and voltage regulators are not converted.
- Node ids are not kept as object names.

Examples
--------

    >>> from arras.model import Model
    >>> import converters.arras.pgm as pgm
    >>> m = Model()
    >>> pgm.read(m, "src/converters/arras/_test/data/pgm_network.json")
    ['1 asymmetric load(s) and generator(s) converted as symmetric (the sum of their phases)']
    >>> len([x for x in m.objects if x.startswith("pp_bus_")])
    9

References
----------

- power-grid-model (https://power-grid-model.readthedocs.io), MPL-2.0:
  components and their electrical models, JSON serialization
"""

from arras.model import Model, ModelError

from converters.arras import _pypower
from converters.arras._pgm import parse_pgm, PgmError

def is_pgm(text:str) -> bool:
    """Check whether the start of a JSON text is power-grid-model input data"""
    start = text[:4096]
    return '"type"' in start and '"input"' in start and '"is_batch"' in start

def read(model:Model, source:str) -> list[str]:
    """Add a power-grid-model network to a model

    Arguments
    ---------
    - `model`: the model to add to (`arras.model.Model`)
    - `source`: JSON file name, or JSON text (any string that starts with
      `{`)

    Returns
    -------
    - `list[str]`: notes on the network data that was not converted or
      was changed

    Exceptions
    ----------
    - `arras.model.ModelError`: the file cannot be read or is not
      power-grid-model input data, a component refers to an undefined node,
      or a value is not valid; `module pypower` cannot be loaded
    """
    if source.lstrip().startswith("{"):
        text = source
    else:
        try:
            with open(source, "r", encoding="utf-8") as fh:
                text = fh.read()
        except (OSError, UnicodeDecodeError) as err:
            raise ModelError(f"unable to read '{source}' ({err})") from err
    try:
        data, notes = parse_pgm(text)
    except PgmError as err:
        raise ModelError(f"invalid power-grid-model data: {err}") from err
    return notes + _pypower.from_ppc(model, data)
