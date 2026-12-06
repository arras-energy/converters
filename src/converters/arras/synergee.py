# pylint: disable=line-too-long
# (docstring examples print long notes)
"""SynerGEE (Synergi Electric) model database (`.mdb`) import for `arras.model.Model`

`read(model, source)` adds the network of a SynerGEE Electric model
database, a Microsoft Access file, and its equipment warehouse to a model
as `module powerflow` objects, the classes of gridlabd's powerflow module
that the `arras-powerflow` distribution provides. SynerGEE Electric is the
former name of DNV's Synergi Electric, whose databases have the same
layout. SynerGEE is an input format only: there is no `write()`.

Syntax
------

    from arras.model import Model
    import converters.arras.synergee as synergee
    m = Model()
    notes = synergee.read(m, "model.mdb")                            # Warehouse.mdb next to it
    notes = synergee.read(m, "model.mdb", warehouse="equipment.mdb") # or given
    notes = synergee.read(m, "model.mdb", voltage=12.47)             # nominal kV line to line

`converters.arras.read()` (and so `arras.model.Model`) reads a `.mdb` file
that has the SynerGEE model tables with this module, and other `.mdb`
files as CYME databases (`converters.arras.cyme`).

Description
-----------

Given a SynerGEE model database, `read()` is expected to satisfy:

1. The databases are read with the pure-Python `access-parser` package;
   neither SynerGEE nor Microsoft Access nor `mdbtools` is needed, and
   nothing in the files is run.
2. The equipment (conductors, pole configurations, transformer,
   regulator, and switch types) is read from `warehouse`; by default from
   the model database when it holds the equipment tables, else from a
   file named `Warehouse.mdb` (any case) in its folder.
3. Every section of the database is added, with its nodes as `node`
   objects (`node_ID`), its line, transformers, regulators, and switching
   devices as links between them, and its loads and shunt capacitors as
   `load` and `capacitor` objects under their nodes, as the documentation
   of the parser (`converters.arras._synergee`) describes. The source of
   each feeder, the node named after it, is a swing node.
4. Object names are the SynerGEE node, section, device, and equipment ids
   prefixed by the class (`overhead_line_1000068_OH`, `fuse_1004977`),
   blanks, `;`, braces, and quotes replaced by `_`.
5. Nominal voltages are carried from the feeders' nominal voltages (or
   `voltage`) through the transformers, and every link starts at the end
   nearer a source.
6. Either every object is added or, when `read()` raises, none is
   (`Model.add_objects()`).
7. `powerflow::line_capacitance` is set, so the power flow uses the cable
   and line susceptances.
8. The returned notes list what was not converted (distribution
   transformers, generators, conductors missing from the warehouse, ...)
   and the assumptions made.

What is not promised
--------------------

- Distribution transformers (`InstDTrans`), generators, motors, and the
  generation of large customers are not added; the section loads are on
  the primary network, as SynerGEE places them.
- Lines on a conductor that the warehouse does not have become closed
  switches (zero impedance), with a note giving their count and length.
- Overhead lines on bare conductors take the conductor positions of their
  pole configuration; SynerGEE's equivalent spacings (`UseEquivSpacing`)
  are not used.
- Regulator and transformer impedances other than the transformer's
  percent impedance, transformer taps and tap changers, switched
  capacitor modules, source impedances, and node coordinates are not
  converted.
- Node phases that are not supplied with the switch states of the
  database (behind open devices, or past sections that lack the phase)
  are not added, since the power flow cannot solve them; closing a
  switch in the converted model does not bring them back.
- The codes of spot load locations, phase positions, and delta load
  phases were worked out from one database (`_test/data/synergee`);
  codes other than those it uses follow the assumptions listed in the
  parser's documentation, and no SynerGEE power flow result was
  available to compare with.

Examples
--------

The sample feeder of NREL DiTTo's Synergi tests, in the test data of this
package:

    >>> from arras.model import Model
    >>> import converters.arras.synergee as synergee
    >>> m = Model()
    >>> notes = synergee.read(m, "src/converters/arras/_test/data/synergee/m4.mdb")
    >>> m.get_property("node_MIKILUA_4", "bustype")
    'SWING'
    >>> m.get_property("load_1000049_BB", "parent"), m.get_property("load_1000049_BB", "phases")
    ('node_1000049_BB_1', 'AN')
    >>> m.get_property("transformer_92257", "from"), m.get_property("transformer_92257", "to")
    ('node_2056803_OH_1', 'node_2000401_STEPTRANSFORMER')
    >>> m.get_property("node_2000401_STEPTRANSFORMER", "nominal_voltage")
    '6639.528096 V'
    >>> print(notes[-1])
    conductors not in the warehouse (DevConductors): #2 CU OH, #4 CU OH, #6 CU OH; their 35 section(s), 7846 ft, are closed switches

The feeder (12.47 kV, 11.5 kV past its autotransformer) is a real
Hawaiian Electric feeder; its regulators are bypassed in the database,
and a power flow of the converted model converges
(`_test/test_synergee.py`).

References
----------

- DNV, Synergi Electric (formerly SynerGEE Electric)
  (https://www.dnv.com/services/synergi-electric/)
- NREL DiTTo, Synergi reader (https://github.com/NREL/ditto), BSD-3-Clause
- W. H. Kersting, *Distribution System Modeling and Analysis*, CRC Press
  (exact lumped load model of a distributed load)
"""

from arras.model import Model, ModelError

from converters.arras._synergee import read_tables, build, has_tables, SynergeeError

def is_synergee(path:str) -> bool:
    """Whether a local file is a SynerGEE model database (an Access file
    with the `InstSection` and `Node` tables)"""
    return has_tables(path)

def read(model:Model, source:str, warehouse:str|None=None, voltage:float|None=None) -> list[str]:
    """Add the network of a SynerGEE model database to a model

    Arguments
    ---------
    - `model`: the model to add to (`arras.model.Model`)
    - `source`: SynerGEE model database file name (`.mdb`)
    - `warehouse`: SynerGEE warehouse database file name (default: the
      model database when it has the equipment tables, else
      `Warehouse.mdb` in its folder)
    - `voltage`: nominal line to line voltage of the feeders in kV
      (default: `NominalKvll` of each feeder)

    Returns
    -------
    - `list[str]`: notes on the data that was not converted and the
      assumptions made

    Exceptions
    ----------
    - `arras.model.ModelError`: a file cannot be read or is not a SynerGEE
      database, no warehouse is found, an equipment row is missing, or
      `module powerflow` cannot be loaded
    """
    try:
        tables = read_tables(source, warehouse)
        objects, notes = build(tables, voltage)
    except SynergeeError as err:
        raise ModelError(f"invalid SynerGEE database: {err}") from err
    model.load_module("powerflow")
    model.add_objects(objects)
    if "powerflow::line_capacitance" in model.globals:
        # the line susceptances of the database are used
        model.globals.set("powerflow::line_capacitance", "TRUE")
    return notes
