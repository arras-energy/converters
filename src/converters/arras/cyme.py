"""CYME network database (`.mdb`) import for `arras.model.Model`

`read(model, source)` adds the network of a CYME (CYMDIST) database, a
Microsoft Access file, to a model as `module powerflow` objects, the
classes of gridlabd's powerflow module that the `arras-powerflow`
distribution provides. CYME is an input format only: there is no
`write()`.

Syntax
------

    from arras.model import Model
    import converters.arras.cyme as cyme
    m = Model()
    notes = cyme.read(m, "network.mdb")              # nominal voltage from the database
    notes = cyme.read(m, "network.mdb", voltage=4.16) # or given, kV line to line

Description
-----------

Given a CYME database, `read()` is expected to satisfy:

1. The database is read with the pure-Python `access-parser` package;
   neither CYME nor Microsoft Access nor `mdbtools` is needed, and nothing
   in the file is run.
2. Every network of the database is added, with its nodes as `node`
   objects (`node_ID`), its lines, transformers, regulators, and switching
   devices as links between them, and its loads and shunt capacitors as
   `load` and `capacitor` objects under their nodes, as the documentation
   of the parser (`converters.arras._cyme`) describes. Head nodes and
   source nodes are swing nodes.
3. Object names are the CYME node, device, and equipment ids prefixed by
   the class (`overhead_line_L632_633`, `transformer_configuration_...`),
   blanks, `;`, braces, and quotes replaced by `_`.
4. Nominal voltages are carried from the source (or `voltage`) through
   the transformers.
5. Either every object is added or, when `read()` raises, none is
   (`Model.add_objects()`).
6. `powerflow::line_capacitance` is set, so the power flow uses the line
   and cable susceptances of the database.
7. The returned notes list what was not converted (device types, source
   impedances, switched capacitor banks, ...) and the assumptions made
   (regulators keep their tap positions, ...).

What is not promised
--------------------

- The CYME ASCII export (self-contained `.txt` files) and SXST files are
  not read.
- Device types other than lines, cables, two-winding transformers,
  regulators, switches, breakers, reclosers, sectionalizers, fuses, shunt
  capacitors, and loads are not converted (series devices among them
  become closed switches, so the network stays connected); generators,
  motors, and photovoltaic units are not added.
- Regulators are converted with `Control MANUAL` at the tap positions of
  the database; their control settings are converted but not used.
- Node coordinates are not converted.
- The connection codes of transformers were worked out from the IEEE
  test feeders in CYME; codes the parser does not know are converted as
  `WYE_WYE`, with a note.

Examples
--------

The IEEE 13-node test feeder in CYME, from the tests of the gridlabd
converters at the root of this repository:

    >>> from arras.model import Model
    >>> import converters.arras.cyme as cyme
    >>> m = Model()
    >>> for note in cyme.read(m, "autotest/IEEE-13-cyme.mdb"):
    ...     print(note)
    regulators keep the tap positions of the database (Control MANUAL)
    source impedances not converted: the swing nodes hold the source voltage
    >>> m.get_property("node_650", "bustype")
    'SWING'
    >>> m.get_property("load_LOAD634", "parent"), m.get_property("load_LOAD634", "constant_power_A")
    ('node_634', '+160000+110000j VA')

A power flow of this model gives the node voltages that the IEEE
publishes for the feeder within their rounding (0.0002 pu and 0.05
degrees; `_test/test_cyme.py`).

References
----------

- W. H. Kersting, "Radial distribution test feeders", IEEE PES Winter
  Meeting 2001, and the IEEE PES test feeders
  (https://cmte.ieee.org/pes-testfeeders/resources/)
- W. H. Kersting, *Distribution System Modeling and Analysis*, CRC Press
  (exact lumped load model of a distributed load)
- NREL DiTTo, CYME reader (https://github.com/NREL/ditto), BSD-3-Clause
- gridlabd `converters/mdb-cyme2glm.py` in this repository
"""

from arras.model import Model, ModelError

from converters.arras._cyme import read_tables, build, CymeError

def read(model:Model, source:str, voltage:float|None=None) -> list[str]:
    """Add the network of a CYME database to a model

    Arguments
    ---------
    - `model`: the model to add to (`arras.model.Model`)
    - `source`: CYME database file name (`.mdb`)
    - `voltage`: nominal line to line voltage of the sources in kV
      (default: from the source equipment of the database, else the rating
      of a regulator or shunt capacitor)

    Returns
    -------
    - `list[str]`: notes on the data that was not converted and the
      assumptions made

    Exceptions
    ----------
    - `arras.model.ModelError`: the file cannot be read or is not a CYME
      database, a device or equipment row is missing, or `module powerflow`
      cannot be loaded
    """
    try:
        tables = read_tables(source)
        objects, notes = build(tables, voltage)
    except CymeError as err:
        raise ModelError(f"invalid CYME database: {err}") from err
    model.load_module("powerflow")
    model.add_objects(objects)
    if "powerflow::line_capacitance" in model.globals:
        # the line susceptances of the database are used
        model.globals.set("powerflow::line_capacitance", "TRUE")
    return notes
