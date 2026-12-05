"""EDD DEW/ISM model (`.dew`) import for `arras.model.Model`

`read(model, source, database)` adds the network of an EDD DEW
(Distributed Engineering Workstation) model file, the text form of a DEW
Integrated System Model (ISM), to a model as `module powerflow` objects,
the classes of gridlabd's powerflow module that the `arras-powerflow`
distribution provides. The model file refers to the rows of a DEW
equipment database, which `read()` takes as an Excel workbook. DEW is an
input format only: there is no `write()`.

Syntax
------

    from arras.model import Model
    import converters.arras.dew as dew
    m = Model()
    notes = dew.read(m, "feeder.dew")                    # database feeder.xlsx or DataBase.xlsx
    notes = dew.read(m, "feeder.dew", "equipment.xlsx")  # or given

Description
-----------

Given a DEW model file and its equipment database, `read()` is expected
to satisfy:

1. The database is a workbook with one sheet per table (`PTXFRM`,
   `PTLINECOND`, ...), the first row of each its column names, as NREL
   DiTTo's DEW reader reads it. When it is not given, it is the workbook
   with the name of the model file and the extension `.xlsx`, else
   `DataBase.xlsx` or `database.xlsx` in the folder of the model file.
   The workbook is read with `openpyxl` (a requirement of this
   distribution); DEW is not needed.
2. Every node, substation, line, switch, fuse, transformer, regulator,
   capacitor, and load of the model is added, as the documentation of the
   parser (`converters.arras._dew`) describes: nodes as `node` objects
   (`node_NAME`), lines, switches, fuses, transformers, and regulators as
   links from the node that feeds them to the node they feed, capacitors
   and loads as children of the node that feeds them. The nodes that
   substations feed are swing nodes.
3. Object names are the DEW component names (`$CMPNAM`, else the serial
   number, else the component id) prefixed by the class
   (`overhead_line_650632`), blanks, `;`, braces, and quotes replaced by
   `_`; library objects are named after their database rows
   (`overhead_line_conductor_64`, `line_spacing_50_BAC`, ...).
4. Nominal voltages are carried from the substations through the
   transformers.
5. Either every object is added or, when `read()` raises, none is
   (`Model.add_objects()`).
6. `powerflow::line_capacitance` is set, so the power flow uses the
   capacitance of the lines and cables.
7. The returned notes list what was not converted and the assumptions
   made (regulators keep their tap positions, loads are constant power,
   ...).

What is not promised
--------------------

- EDD does not publish the DEW file or database layouts. The record
  fields and database columns read are those of NREL DiTTo's DEW reader
  (written for DEW 10.62.0), and their units were worked out from the
  IEEE test feeder equipment of DiTTo's database. The reader was tested
  only on a model written for its tests (the IEEE 13-node feeder,
  `_test/data/ieee13.dew`), not on a model written by DEW.
- The network is traced from the feeding component of each component
  (`$CMP` field 32, else 34); other DEW trace fields are not used.
- Component types other than those listed above are not converted;
  a component that is not converted and feeds other components raises.
  Underground lines of tape shielded or bare cables given by their
  conductors become closed switches (with a note); spacings that give
  sequence impedances (`TMUTSPC` 2) are converted for any line.
- Loads are constant power; DEW load models, regulator and capacitor
  controls, and coordinates are not converted. Transformer connections
  other than Y:Y, D:D, D:Y, and single phase are converted as `WYE_WYE`,
  with a note.
- DEW databases kept in other forms (Access, SQL) must be exported to a
  workbook first.

Examples
--------

The IEEE 13-node test feeder, as a DEW model written for the tests of
this package, with the equipment database of NREL DiTTo:

    >>> from arras.model import Model
    >>> import converters.arras.dew as dew
    >>> m = Model()
    >>> for note in dew.read(m, "src/converters/arras/_test/data/ieee13.dew"):
    ...     print(note)
    regulators keep the tap positions of the model (Control MANUAL)
    loads are constant power
    coordinates are not converted
    >>> m.get_property("node_650", "bustype")
    'SWING'
    >>> m.get_property("load_634", "parent"), m.get_property("load_634", "constant_power_A")
    ('node_634', '+160000+110000j VA')

A power flow of this model gives the node voltages that the IEEE
publishes for the feeder within 0.001 pu and 0.04 degrees, though the
feeder's constant current and constant impedance loads are constant
power loads here (`_test/test_dew.py`).

References
----------

- NREL DiTTo, DEW reader and database (https://github.com/NREL/ditto,
  `ditto/readers/dew`), BSD-3-Clause
- W. H. Kersting, "Radial distribution test feeders", IEEE PES Winter
  Meeting 2001, and the IEEE PES test feeders
  (https://cmte.ieee.org/pes-testfeeders/resources/)
- Electrical Distribution Design, DEW/ISM (https://www.edd-us.com/dew-ism/)
"""

import os

from arras.model import Model, ModelError

from converters.arras._dew import read_components, read_database, build, DewError

def database_of(source:str) -> str:
    """The equipment database of a model file, when none is given

    Exceptions
    ----------
    - `arras.model.ModelError`: none of the workbooks is there
    """
    folder = os.path.dirname(os.path.abspath(source))
    names = [os.path.splitext(source)[0] + ".xlsx",
        os.path.join(folder, "DataBase.xlsx"), os.path.join(folder, "database.xlsx")]
    for name in names:
        if os.path.isfile(name):
            return name
    raise ModelError(f"no DEW equipment database for '{source}': "
        f"give it, or put it in {names[0]} or {names[1]}")

def read(model:Model, source:str, database:str|None=None) -> list[str]:
    """Add the network of a DEW model file to a model

    Arguments
    ---------
    - `model`: the model to add to (`arras.model.Model`)
    - `source`: DEW model file name (`.dew`)
    - `database`: DEW equipment database workbook (`.xlsx`; default:
      `database_of(source)`)

    Returns
    -------
    - `list[str]`: notes on the data that was not converted and the
      assumptions made

    Exceptions
    ----------
    - `arras.model.ModelError`: a file cannot be read or is not a DEW
      model or database, a component or equipment row is missing, or
      `module powerflow` cannot be loaded
    """
    try:
        components = read_components(source)
        tables = read_database(database or database_of(source))
        objects, notes = build(components, tables)
    except DewError as err:
        raise ModelError(f"invalid DEW model: {err}") from err
    model.load_module("powerflow")
    model.add_objects(objects)
    if "powerflow::line_capacitance" in model.globals:
        # the line capacitances are used
        model.globals.set("powerflow::line_capacitance", "TRUE")
    return notes
