"""OpenDSS script (`.dss`) import for `arras.model.Model`

`read(model, source)` runs the definition commands of an OpenDSS script
and adds the circuit to a model as `module powerflow` objects. OpenDSS is
an input format only: there is no `write()`.

Syntax
------

    from arras.model import Model
    import converters.arras.opendss as opendss
    m = Model()
    notes = opendss.read(m, "Master.dss")   # redirected files are read too

Description
-----------

Given an OpenDSS script, `read()` is expected to satisfy:

1. The script is parsed, not run by OpenDSS (OpenDSS is not needed):
   `New`, `Edit`, `~`, `Redirect`, `Compile`, `Open`, `Close`, `Disable`,
   `Enable`, property assignments, and the base frequency of `Set` are
   applied; other commands (`Solve`, `Show`, ...) are skipped. `!` and
   `//` comments, quoted and bracketed values, RPN expressions in
   parentheses, `like=`, and `XfmrCode` are handled.
2. The circuit is converted as the documentation of the parser
   (`converters.arras._opendss`) describes: the source behind its
   impedance, lines by matrix or sequence impedances, switches, two-winding
   transformers, regulators at their taps, capacitors, ZIP loads, and
   generators, PV systems, and storage as loads of opposite sign.
3. The objects are `module powerflow` objects named after the buses and
   elements (`node_650`, `overhead_line_650632`, `transformer_xfm1`,
   `regulator_reg1`, `load_671`, ...), with nominal voltages carried from
   the source through the transformers, and `powerflow::line_capacitance`
   set to TRUE.
4. The returned notes list what was not converted or was changed.

What is not promised
--------------------

- Control elements (`RegControl` taps, `CapControl`, fuses, reclosers,
  relays) do not act: the model has the taps and states of the script.
- Lines from geometry and wire data, transformers with three windings
  (split-phase service), and loads on split-phase secondaries are not
  converted; load and generation shapes are not used.
- Tested on the IEEE 13- and 123-node feeders of OpenDSS and CIMHub's
  extended IEEE 13-node feeder, against OpenDSS's own solution
  (`converters.arras._test.test_opendss`).

Examples
--------

    >>> from arras.model import Model
    >>> import converters.arras.opendss as opendss
    >>> m = Model()
    >>> notes = opendss.read(m, "src/converters/arras/_test/data/opendss/13Bus/IEEE13Nodeckt.dss")
    >>> notes[0]
    '1 regulators keep the taps of the script (Control MANUAL)'
    >>> m.get_property("node_650", "nominal_voltage")
    '2401.77712 V'

References
----------

- OpenDSS (https://opendss.epri.com), EPRI: command and element reference
"""

import os

from arras.model import Model, ModelError

from converters.arras._opendss import Script, script_to_feeder, DssError

def read(model:Model, source:str) -> list[str]:
    """Add the circuit of an OpenDSS script to a model

    Arguments
    ---------
    - `model`: the model to add to (`arras.model.Model`)
    - `source`: OpenDSS script file name (its redirected files are read
      from its folder)

    Returns
    -------
    - `list[str]`: notes on the data that was not converted

    Exceptions
    ----------
    - `arras.model.ModelError`: a file cannot be read, the script defines
      no circuit, or an element is not valid; `module powerflow` cannot be
      loaded
    """
    try:
        with open(source, "r", encoding="utf-8", errors="replace") as fh:
            text = fh.read()
    except OSError as err:
        raise ModelError(f"unable to read '{source}' ({err})") from err
    try:
        script = Script()
        script.run(text, os.path.dirname(source) or ".")
        objects, notes = script_to_feeder(script).build()
    except DssError as err:
        raise ModelError(f"invalid OpenDSS script: {err}") from err
    model.load_module("powerflow")
    model.add_objects(objects)
    if "powerflow::line_capacitance" in model.globals:
        model.globals.set("powerflow::line_capacitance", "TRUE")
    return notes
