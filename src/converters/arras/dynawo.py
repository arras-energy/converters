"""Dynawo job (`.jobs`) import for `arras.model.Model`

`read(model, source)` adds the network of a Dynawo simulation job to a
model as `module pypower` objects. A Dynawo job names its network, an IIDM
file, and its dynamic models (`.dyd` files with `.par` parameters); the
network is read as `converters.arras.powsybl` reads IIDM files, and the
dynamic models are listed in the notes. Dynawo is an input format only:
there is no `write()`.

Syntax
------

    from arras.model import Model
    import converters.arras.dynawo as dynawo
    m = Model()
    notes = dynawo.read(m, "IEEE14.jobs")               # the first job
    notes = dynawo.read(m, "IEEE14.jobs", job="name")   # a job by name

Description
-----------

Given a Dynawo jobs file, `read()` is expected to satisfy:

1. The jobs file is read with `xml.etree`; Dynawo is not needed. The job
   is the one named `job`, else the first of the file.
2. The network is the `iidmFile` of the job's `modeler/network`, relative
   to the folder of the jobs file, converted as
   `converters.arras.powsybl.read()` converts it (`pp_bus_N`, `pp_gen_N`,
   `pp_branch_N`, `pp_dcline_N`).
3. The returned notes start with the job name and the network file, then
   list the dynamic models of the job's `.dyd` files that were not
   converted, by library (`lib`) or Modelica model, then the notes of the
   network conversion.

What is not promised
--------------------

- Dynamic models, their parameters (`.par`), events, the network's
  dynamic parameters, solver settings, initial states (`initialState`
  dumps), and outputs are not converted; a note lists them.
- A Dynawo job that starts from a dump file has the network of its IIDM
  file, not of the dump.

Examples
--------

    >>> from arras.model import Model
    >>> import converters.arras.dynawo as dynawo
    >>> m = Model()
    >>> notes = dynawo.read(m, "src/converters/arras/_test/data/dynawo/IEEE14.jobs")
    >>> notes[0]
    "Dynawo job 'IEEE14 - Disconnect Group 2', network IEEE14.iidm"
    >>> len([x for x in m.objects if x.startswith("pp_bus_")])
    14

References
----------

- Dynawo (https://dynawo.github.io), MPL-2.0: jobs, dynamic models
  (`.dyd`), and parameters (`.par`) file formats
"""

import os
import xml.etree.ElementTree as ET

from arras.model import Model, ModelError

from converters.arras import _pypower
from converters.arras._iidm import load_iidm, iidm_to_ppc, IidmError

def _local(tag:str) -> str:
    return tag.rsplit("}", 1)[-1]

def _parse(path:str, what:str) -> ET.Element:
    try:
        return ET.parse(path).getroot()
    except OSError as err:
        raise ModelError(f"unable to read {what} '{path}' ({err})") from err
    except ET.ParseError as err:
        raise ModelError(f"invalid {what} '{path}' ({err})") from err

def jobs(source:str) -> list[str]:
    """Names of the jobs of a Dynawo jobs file

    Exceptions
    ----------
    - `arras.model.ModelError`: the file cannot be read or holds no jobs
    """
    root = _parse(source, "Dynawo jobs file")
    found = [x for x in root.iter() if _local(x.tag) == "job"]
    if _local(root.tag) != "jobs" or not found:
        raise ModelError(f"'{source}' is not a Dynawo jobs file")
    return [x.get("name", "") for x in found]

def read(model:Model, source:str, job:str|None=None) -> list[str]: # pylint: disable=too-many-locals,too-many-branches
    """Add the network of a Dynawo job to a model

    Arguments
    ---------
    - `model`: the model to add to (`arras.model.Model`)
    - `source`: Dynawo jobs file name (`.jobs`)
    - `job`: name of the job (default: the first)

    Returns
    -------
    - `list[str]`: the job and its network file, the dynamic models that
      were not converted, then notes on the network conversion

    Exceptions
    ----------
    - `arras.model.ModelError`: a file cannot be read, the job is not
      found or has no network, or the network is not a valid IIDM
      network; `module pypower` cannot be loaded
    """
    root = _parse(source, "Dynawo jobs file")
    found = [x for x in root.iter() if _local(x.tag) == "job"]
    if _local(root.tag) != "jobs" or not found:
        raise ModelError(f"'{source}' is not a Dynawo jobs file")
    if job is None:
        selected = found[0]
    else:
        matches = [x for x in found if x.get("name") == job]
        if not matches:
            names = ", ".join(x.get("name", "") for x in found)
            raise ModelError(f"job '{job}' is not in '{source}' (jobs: {names})")
        selected = matches[0]
    elements = {_local(x.tag): x for x in selected.iter()}
    network = elements.get("network")
    if network is None or not network.get("iidmFile"):
        raise ModelError(f"job '{selected.get('name')}' has no network")
    folder = os.path.dirname(source)
    iidm = os.path.join(folder, network.get("iidmFile"))
    notes = [f"Dynawo job '{selected.get('name')}', network {network.get('iidmFile')}"]
    if len(found) > 1 and job is None:
        notes.append(f"{len(found) - 1} other job(s) in the file not read")
    models:dict[str,int] = {}
    for dyn in [x for x in selected.iter() if _local(x.tag) == "dynModels"]:
        dyd = _parse(os.path.join(folder, dyn.get("dydFile", "")), "Dynawo dynamic models file")
        for item in dyd:
            kind = _local(item.tag)
            if kind == "blackBoxModel":
                name = item.get("lib", "?")
            elif kind in ("modelicaModel", "modelTemplateExpansion"):
                name = f"{kind} {item.get('templateId') or item.get('id')}"
            else:
                continue
            models[name] = models.get(name, 0) + 1
    if models:
        listed = ", ".join(f"{name} ({count})" for name, count in sorted(models.items()))
        notes.append(f"{sum(models.values())} dynamic model(s) not converted: {listed}")
    if network.get("parFile"):
        notes.append(f"network dynamic parameters ({network.get('parFile')}) not converted")
    if "initialState" in elements:
        notes.append("initial state dump not read: the network is that of the IIDM file")
    try:
        with open(iidm, "r", encoding="utf-8") as fh:
            text = fh.read()
    except (OSError, UnicodeDecodeError) as err:
        raise ModelError(f"unable to read network '{iidm}' ({err})") from err
    try:
        data, more = iidm_to_ppc(load_iidm(text))
    except IidmError as err:
        raise ModelError(f"invalid IIDM network '{iidm}': {err}") from err
    return notes + more + _pypower.from_ppc(model, data)
