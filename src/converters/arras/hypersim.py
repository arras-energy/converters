# pylint: disable=line-too-long
# (the reference URLs in the docstring are kept on one line)
"""OPAL-RT HYPERSIM import and export for `arras.model.Model`

HYPERSIM designs (`.ecf`) are binary files whose layout OPAL-RT does not
publish, so they are neither read nor written here. HYPERSIM instead does
the conversion itself, through its Python API (`HyWorksApiGRPC`), with the
scripts this module writes:

- `write(model, "case.ecf")` writes the `module pypower` objects of a model
  as a PSS/E RAW case `case.raw` (revision 35 by default; HYPERSIM imports
  revisions 32, 34, and 35) and the script `case_hypersim.py`, which
  creates the design `case.ecf` from it with HYPERSIM's PSS/E network import
  (`HyWorksApi.importPSSE()`).
- `extract_script("case.ecf")` writes the script `case_extract.py`, which
  opens the design in HYPERSIM and writes its devices, their parameters,
  and the signals connected to their pins as `case_hypersim.json`;
  `read(model, "case.ecf")` (or `read(model, "case_hypersim.json")`) adds
  them to a model as `module pypower` objects.

Syntax
------

    from arras.model import Model
    import converters.arras.hypersim as hypersim
    m = Model("case14.py")
    hypersim.write(m, "case14.ecf")                 # writes case14.raw and case14_hypersim.py
    hypersim.extract_script("case14.ecf")           # writes case14_extract.py
    notes = hypersim.read(Model(), "case14.ecf")    # reads case14_hypersim.json

On the computer where HYPERSIM is installed, in the folder of the files:

    C:\\OPAL-RT\\HYPERSIM\\<version>\\Windows\\PythonHS\\python.exe case14_hypersim.py
    C:\\OPAL-RT\\HYPERSIM\\<version>\\Windows\\PythonHS\\python.exe case14_extract.py

Each script takes the HYPERSIM installation folder as its argument, or from
the `HYPERSIM_DIR` environment variable, when `HyWorksApiGRPC` is not
already on the Python path.

Description
-----------

Given a model with `module pypower` objects, `write()` is expected to
satisfy:

1. The RAW file holds the buses, loads (`Pd`, `Qd`), fixed shunts (`Gs`,
   `Bs`), generators, lines, and 2-winding transformers of the model, as
   `converters.arras.psse.write()` writes them, and
   `converters.arras.psse.read()` reads it back into the same tables.
2. The script runs `startAndConnectHypersim()`, `newDesign()`,
   `importPSSE()` with the options given (`replace_machines`,
   `group_machines`), `saveDesignAs()`, `closeDesign()`, and
   `closeHyperWorks()`, with paths relative to its own folder, so the
   files can be copied to another computer.
3. The returned text is the script.

Given an extract written by the extract script, `read()` is expected to
satisfy:

1. Each signal connected to a network pin (`net_1`, `net_2`, ...) of a
   converted device is a bus, numbered from 1 in the natural order of the
   signal names (`BUS2` before `BUS10`); signals named `GND`, `ground`, or
   `0` are not buses.
2. Lines (PI sections, constant parameter lines) become branches with
   their positive sequence `R`, `L`, `C` per km times their length: from
   sequence values (`Rseq`, `Lseq`, `Cseq`, zero then positive), from
   matrices by phase (mean self value less mean mutual value), or from
   values per mode (the second).
3. 2-winding transformers become branches with the ratio of their rated
   winding voltages to the bus base voltages and the leakage impedance of
   both windings referred to the secondary.
4. Loads become bus loads (`P0`, `Q0` of dynamic loads, `P`, `Q` of PQ
   loads), shunt R, L, C to ground become bus shunts, and closed breakers
   and switches become branches of reactance `_hypersim.SMALL_IMPEDANCE`.
5. Sources, machines, and load flow equivalents become generators with the
   load flow settings of their mask: `Swing` makes the bus the reference
   bus (`V`, `Angle`), `PV` a PV bus (`P`, `V`, `Qmin`, `Qmax`), `PQ` a
   generator of fixed `P` and `Q` on a PQ bus.
6. Bus base voltages come from the sources, then lines, then loads, then
   transformer windings connected to the bus, and then from the buses
   joined to it by lines and switches.
7. The returned notes list the bus numbering and what was not converted.

What is not promised
--------------------

- Nothing here has been run with HYPERSIM. The scripts use only functions
  that OPAL-RT documents (HYPERSIM API reference, 2025), but the layout of
  the values that `getAllComponentParameters()` and `getDevicePins()`
  return is not documented: the extract script keeps them as they come
  (`raw`) and reads parameter names, labels, units, and pin signals from
  common keys, which may have to be changed for a HYPERSIM version.
- The attribute names that the reader looks for are those of HYPERSIM's
  library documentation where it gives them (`length`, `vBase`, `fBase`,
  `R`, `L`, `C`, `Rseq`, `Lseq`, `Cseq`, `P0`, `Q0`, `ConnexPrim`); the
  others are assumptions, and the parameter labels of the documentation are
  tried when no name matches. `read()` takes the table as `blocks`
  (`_hypersim.BLOCKS` layout) to change them.
- Devices are classified by their type when the extract has one, else by
  their pins and parameters. Devices of other kinds (controls, sensors,
  faults, power electronics, 3-winding transformers, single phase devices)
  are counted in the notes and not converted. Delta winding phase shifts,
  magnetizing impedance, tap changer positions, breaker states, and the
  voltage dependence of loads are not converted.
- `write()` writes only what PSS/E RAW holds: generator costs and DC lines
  are listed in the notes and left out. HYPERSIM's import may add or
  change devices (machines, controls) according to its own mapping.

Examples
--------

    >>> import os, tempfile
    >>> from arras.model import Model
    >>> import converters.arras.ppcase as ppcase
    >>> import converters.arras.hypersim as hypersim
    >>> m = Model()
    >>> _ = ppcase.read(m, "src/converters/arras/_test/data/case14.py")
    >>> folder = tempfile.mkdtemp()
    >>> script = hypersim.write(m, os.path.join(folder, "case14.ecf"))
    >>> sorted(os.listdir(folder))
    ['case14.raw', 'case14_hypersim.py']
    >>> [x for x in script.splitlines() if "importPSSE" in x]
    ['print(HyWorksApi.importPSSE(RAW, replaceMachines=False,']
    >>> n = Model()
    >>> notes = hypersim.read(n, "src/converters/arras/_test/data/hypersim_case14.json")
    >>> notes[0]
    '14 bus(es) numbered in the natural order of their signal names (1 = BUS1, 14 = BUS14)'

References
----------

- HYPERSIM API reference (https://www.opal-rt.com/docs/hypersim/automation-api-and-scripting/hypersim-api-references)
- HYPERSIM PSS/E import, compatibility and limitations
  (https://www.opal-rt.com/docs/hypersim/model-and-simulation/import-models-from-external-software-or-code/import-from-pss-e)
- HYPERSIM library blocks reference: PI Section, Constant Param, 2 Winding 3
  Phase Linear Transformer, Dynamic Load, PQ Load with Load Flow, AC V
  Source, Synchronous Machine, Load Flow Equivalent
  (https://www.opal-rt.com/docs/hypersim/library-blocks-reference)
"""

import os

from arras.model import Model, ModelError

from converters.arras import _pypower
from converters.arras._rawwrite import dump_raw, RawWriteError
from converters.arras._hypersim import (load_extract, extract_to_ppc, ExtractError,
    IMPORT_SCRIPT, EXTRACT_SCRIPT, EXTRACT_FORMAT)

EXTRACT_SUFFIX = "_hypersim.json"
"""Suffix of the extract file name the extract script writes beside a design"""

def _stem(file:str) -> str:
    stem, ext = os.path.splitext(file)
    return stem if ext.lower() in (".ecf", ".raw", ".py", ".json") else file

def read(model:Model, source:str, blocks:dict|None=None, base_mva:float=100.0) -> list[str]:
    """Add the devices of a HYPERSIM design, from its extract, to a model

    Arguments
    ---------
    - `model`: the model to add to (`arras.model.Model`)
    - `source`: a design file name (`CASE.ecf`, whose extract
      `CASE_hypersim.json` must be beside it), an extract file name, or
      extract JSON text
    - `blocks`: quantities of each kind of device (default
      `converters.arras._hypersim.BLOCKS`)
    - `base_mva`: system base power (MVA)

    Returns
    -------
    - `list[str]`: notes on the bus numbering and what was not converted

    Exceptions
    ----------
    - `arras.model.ModelError`: the extract is missing, cannot be read, or
      cannot be converted; `module pypower` cannot be loaded
    """
    if isinstance(source, str) and source.lower().endswith(".ecf"):
        path = _stem(source) + EXTRACT_SUFFIX
        if not os.path.exists(path):
            raise ModelError(f"'{source}' is a HYPERSIM design, which cannot be read directly; "
                f"run the script of extract_script('{source}') with HYPERSIM to write '{path}'")
        source = path
    try:
        extract = load_extract(source)
        data, notes = extract_to_ppc(extract, blocks, base_mva)
    except ExtractError as err:
        raise ModelError(f"invalid HYPERSIM extract: {err}") from err
    except OSError as err:
        raise ModelError(f"unable to read '{source}' ({err})") from err
    return notes + _pypower.from_ppc(model, data)

def write(model:Model, file:str, revision:int=35, replace_machines:bool=False,
        group_machines:bool=True) -> str:
    """Write a model as a PSS/E RAW case and the HYPERSIM script that imports it

    Arguments
    ---------
    - `model`: the model to write (`arras.model.Model`)
    - `file`: the design the script creates (`CASE.ecf`); the files written
      are `CASE.raw` and `CASE_hypersim.py`
    - `revision`: PSS/E revision of the RAW file (32, 34, or 35)
    - `replace_machines`: HYPERSIM replaces machines by ideal voltage
      sources (`importPSSE(replaceMachines=...)`)
    - `group_machines`: HYPERSIM groups machines with their controls
      (`importPSSE(groupMachinesWithControls=...)`)

    Returns
    -------
    - `str`: the script text

    Exceptions
    ----------
    - `arras.model.ModelError`: the model has no `pypower.bus` objects, the
      revision is not 32, 34, or 35, or a generator or branch refers to a
      bus that is not defined
    """
    stem = _stem(file)
    base = os.path.basename(stem)
    raw_file, script_file = stem + ".raw", stem + "_hypersim.py"
    try:
        text, notes = dump_raw(_pypower.to_ppc(model), revision, title=base)
    except RawWriteError as err:
        raise ModelError(f"unable to write the PSS/E case: {err}") from err
    script = IMPORT_SCRIPT.format(design=base + ".ecf", raw=base + ".raw",
        script=os.path.basename(script_file), replace_machines=bool(replace_machines),
        group_machines=bool(group_machines))
    if notes:
        script = script.replace('"""\n\nimport json',
            "\nNot written to the RAW file:\n\n" + "\n".join(f"- {x}" for x in notes)
            + '\n"""\n\nimport json', 1)
    with open(raw_file, "w", encoding="utf-8") as fh:
        fh.write(text)
    with open(script_file, "w", encoding="utf-8") as fh:
        fh.write(script)
    return script

def extract_script(design:str, file:str|None=None) -> str:
    """Write the HYPERSIM script that writes the extract of a design

    Arguments
    ---------
    - `design`: the design (`CASE.ecf`); the script writes `CASE_hypersim.json`
      beside it
    - `file`: the script file (default `CASE_extract.py` beside the design;
      `""` writes no file)

    Returns
    -------
    - `str`: the script text
    """
    stem = _stem(design)
    base = os.path.basename(stem)
    if file is None:
        file = stem + "_extract.py"
    script = EXTRACT_SCRIPT.format(design=base + ".ecf", output=base + EXTRACT_SUFFIX,
        script=os.path.basename(file) if file else base + "_extract.py")
    if file:
        with open(file, "w", encoding="utf-8") as fh:
            fh.write(script)
    return script

def is_extract(text:str) -> bool:
    """Check whether the start of a JSON text names a HYPERSIM extract"""
    return f'"{EXTRACT_FORMAT}"' in text
