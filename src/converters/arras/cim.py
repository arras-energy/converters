"""CIM network (`.xml`, `.zip`) import for `arras.model.Model`

`read(model, source)` adds a CIM network to a model: a transmission
network in the CGMES profiles (IEC 61970-600, CIM 16 or CIM 100) as
`module pypower` objects, or a distribution network (CIM100 as CIMHub and
GridAPPS-D write it) as `module powerflow` objects. CIM is an input
format only: there is no `write()`.

Syntax
------

    from arras.model import Model
    import converters.arras.cim as cim
    m = Model()
    notes = cim.read(m, "case_EQ.xml")       # with case_SSH.xml, case_TP.xml, ... beside it
    notes = cim.read(m, "case.zip")          # the profiles in one archive
    notes = cim.read(m, "folder")            # every .xml file of a folder
    notes = cim.read(m, "feeder.xml")        # a distribution CIM file

Description
-----------

Given CIM RDF/XML documents, `read()` is expected to satisfy:

1. The documents are read with `xml.etree` and merged by object id
   (`rdf:ID`, `rdf:about`); `.zip` archives are read with `zipfile`. A
   file whose name ends with a CGMES profile (`_EQ`, `_SSH`, `_TP`, `_SV`,
   ...) is read with the other profile files of its folder that have the
   same model name; a boundary set (`_EQ_BD`, `_TP_BD`) is read when it is
   in the same folder or archive.
2. A network without the classes of distribution CIM (`EnergySource`,
   `TransformerTank`, phase impedances) or with topological nodes or
   synchronous machines is a CGMES network: it is converted to IIDM's
   grid model as PowSyBl imports CGMES (documented in
   `converters.arras._cgmes`), then to PYPOWER tables as
   `converters.arras.powsybl` converts IIDM, and added as `module pypower`
   objects (`pp_bus_N`, ...). The voltages of the SV profile are the
   buses' initial voltages.
3. Other networks are distribution networks, converted as
   `converters.arras._cimdist` describes, and added as `module powerflow`
   objects (`node_NAME`, `overhead_line_NAME`, ...) with
   `powerflow::line_capacitance` set to TRUE.
4. The returned notes start with the kind of network and the number of
   documents, then list what was not converted.

What is not promised
--------------------

- CGMES: DC networks (converters are AC loads at their set points),
  operational limits other than permanent current limits, dynamics,
  diagram, and geographical profiles are not converted. Element ids are
  not kept as object names.
- Distribution CIM: lines given by wire and spacing assets, split-phase
  secondaries, transformers with three windings, source impedances, and
  regulator controls (taps are fixed) are not converted.
- Tested on CGMES files written by pypowsybl (and the ENTSO-E MicroGrid
  conformity models, outside the tests) and on CIMHub's extended IEEE
  13-node feeder (`converters.arras._test.test_cim`).

Examples
--------

    >>> from arras.model import Model
    >>> import converters.arras.cim as cim
    >>> m = Model()
    >>> notes = cim.read(m, "src/converters/arras/_test/data/cgmes/ieee14_EQ.xml")
    >>> notes[0]
    'CGMES network (4 documents)'
    >>> len([x for x in m.objects if x.startswith("pp_bus_")])
    14

References
----------

- ENTSO-E Common Grid Model Exchange Standard (CGMES) 2.4.15 and 3.0
- PowSyBl CGMES import (https://powsybl.readthedocs.io), MPL-2.0
- CIMHub (https://github.com/GRIDAPPSD/CIMHub): distribution CIM profile
"""

import os
import zipfile

from arras.model import Model, ModelError

from converters.arras import _pypower
from converters.arras._cgmes import load_rdf, is_cgmes, cgmes_to_iidm, profile_stem, CimError
from converters.arras._cimdist import cimdist_to_feeder
from converters.arras._iidm import iidm_to_ppc, IidmError

def documents(source:str) -> list[tuple[str,str]]:
    """The (name, text) of the CIM documents of a source: a `.zip`
    archive, a folder, or a file and the profile files beside it

    Exceptions
    ----------
    - `arras.model.ModelError`: the source cannot be read
    """
    try:
        if os.path.isdir(source):
            names = sorted(os.path.join(source, x) for x in os.listdir(source)
                if x.lower().endswith(".xml"))
            return [(x, _read(x)) for x in names]
        if source.lower().endswith(".zip"):
            with zipfile.ZipFile(source) as archive:
                return [(x, archive.read(x).decode("utf-8")) for x in sorted(archive.namelist())
                    if x.lower().endswith(".xml")]
        folder, base = os.path.split(source)
        stem = profile_stem(base)
        if stem is None:
            return [(source, _read(source))]
        names = [os.path.join(folder, x) for x in sorted(os.listdir(folder or "."))
            if x.lower().endswith(".xml") and (profile_stem(x) == stem or "_BD" in x.upper())]
        if not os.path.exists(source):
            raise OSError(f"no such file: '{source}'")
        return [(x, _read(x)) for x in names]
    except (OSError, zipfile.BadZipFile, UnicodeDecodeError) as err:
        raise ModelError(f"unable to read '{source}' ({err})") from err

def _read(path:str) -> str:
    with open(path, "r", encoding="utf-8") as fh:
        return fh.read()

def read(model:Model, source:str) -> list[str]:
    """Add a CIM network to a model

    Arguments
    ---------
    - `model`: the model to add to (`arras.model.Model`)
    - `source`: a CIM XML file (with the other CGMES profile files of its
      model beside it), a `.zip` archive of CIM XML files, or a folder of
      them

    Returns
    -------
    - `list[str]`: the kind of network and the number of documents, then
      notes on the data that was not converted

    Exceptions
    ----------
    - `arras.model.ModelError`: the source cannot be read or holds no CIM
      network, or a value is not valid; `module pypower` (CGMES) or
      `module powerflow` (distribution) cannot be loaded
    """
    docs = documents(source)
    if not docs:
        raise ModelError(f"'{source}' holds no CIM documents")
    try:
        store = load_rdf([text for _, text in docs])
        if is_cgmes(store):
            network, notes = cgmes_to_iidm(store)
            data, more = iidm_to_ppc(network)
            head = [f"CGMES network ({len(docs)} documents)"]
            return head + notes + more + _pypower.from_ppc(model, data)
        objects, notes = cimdist_to_feeder(store).build()
    except (CimError, IidmError) as err:
        raise ModelError(f"invalid CIM network: {err}") from err
    model.load_module("powerflow")
    model.add_objects(objects)
    if "powerflow::line_capacitance" in model.globals:
        model.globals.set("powerflow::line_capacitance", "TRUE")
    return [f"distribution CIM network ({len(docs)} documents)"] + notes
