# pylint: disable=line-too-long
"""gridlabd JSON import and export for `arras.model.Model`

`read(model, data)` reads JSON in the format that gridlabd's `GldJsonWriter`
writes (`gridlabd -o FILE.json`) into a model; `to_json(model)` returns the
model in that format and `write(model, file)` writes it.

Syntax
------

    from arras.model import Model
    import converters.arras.gldjson as gldjson
    m = Model()
    gldjson.read(m, "case14.json")      # dict, JSON text, file name, or URL
    data = gldjson.to_json(m)           # dict
    text = gldjson.write(m, "out.json") # returns the JSON text; file is optional

Description
-----------

The code was copied from `arras.model.Model` (`read_json()`, `to_json()`,
`write_json()` and their helpers, `arras-energy/arras` 26.0.0) with the
methods turned into functions of a model. They are expected to satisfy:

1. `read()` registers the classes of the `classes` section
   (`Model.load_classes()`), creates the globals that are not defined with
   the type given, adds the schedules and filters, and adds the objects in id
   order with `Model.add_objects()`, so either every object is added or
   none is.
2. `to_json()` returns the sections `application`, `version`, `modules`,
   `header`, `classes`, `globals`, `schedules`, `filters` (when any), and
   `objects`, which `read()` reads back.
3. Each object lists its id, class, the header properties that are set, the
   properties that are set, and then, as gridlabd does, the class default
   (else the type default) of every other `PUBLIC` property of its class and
   parents, except properties with no default and `enduse` and `method`
   properties. When the `filesave_options` global has the `MINIMAL` bit
   (`arras.model.FSO_MINIMAL`), the defaults are left out.

What is not promised
--------------------

- A global value that cannot be converted is logged as a warning and
  skipped, not raised.
- Reading `write()` output back stores the class defaults that `write()`
  added as set values.

Examples
--------

    >>> from arras.oclass import Class
    >>> from arras.model import Model
    >>> import converters.arras.glm as glm
    >>> import converters.arras.gldjson as gldjson
    >>> Class.reset()
    >>> m = Model()
    >>> glm.read(m, "class meter { double power[kW]; } object meter { name m1; power 2 kW; }")
    >>> gldjson.to_json(m)["objects"]["m1"]
    {'id': '0', 'class': 'meter', 'power': '2 kW'}
    >>> n = Model()
    >>> gldjson.read(n, gldjson.write(m))
    >>> n.get_property("m1", "power")
    '2 kW'

References
----------

- `arras-energy/arras` `src/arras/model.py` (`Model.read_json()`, `Model.to_json()`)
- `arras-energy/gridlabd` `source/json.cpp` (`GldJsonWriter`)
"""

import re
import json
import logging
from typing import Any

import arras.urls
from arras.globals import GlobalsError
from arras.oclass import Class, Property, PROPERTY_TYPES, ACCESS
from arras.model import Model, ModelError, HEADER, JSON_ALIASES, FSO_MINIMAL

_logger = logging.getLogger(__file__)

_UNSIGNED = r"(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?"
_NUMBER = rf"[-+]?{_UNSIGNED}"
_DOUBLE = re.compile(rf"({_NUMBER}|[-+]?(?:nan|inf(?:inity)?))(?:\s*(\S+))?$", re.IGNORECASE)

def _json_data(data:dict|str) -> dict:
    """JSON data from a dict, JSON text, a file name, or a URL"""
    if isinstance(data, str):
        try:
            if data.lstrip().startswith("{"):
                data = json.loads(data)
            elif arras.urls.is_url(data):
                data = json.loads(arras.urls.fetch_text(data))
            else:
                with open(data, "r", encoding="utf-8") as fh:
                    data = json.load(fh)
        except (OSError, json.JSONDecodeError, arras.urls.UrlError) as err:
            raise ModelError(f"unable to read JSON ({err})") from err
    if not isinstance(data, dict) or data.get("application") != "gridlabd":
        raise ModelError("JSON data is not from gridlabd (no 'application': 'gridlabd')")
    return data

def read(model:Model, data:dict|str) -> None:
    """Read gridlabd JSON into the model (gridlabd `GldJsonWriter` format)

    Classes are registered with `load_classes()`. Globals that are not
    defined are created with the type given; a global value that cannot
    be converted is logged as a warning and skipped. Objects are added in
    id order and their values validated.

    Arguments
    ---------
    - `model`: the model to read into (`arras.model.Model`)
    - `data`: JSON dict, JSON text, JSON file name, or URL of a JSON file

    Exceptions
    ----------
    - `ModelError`: the data is not gridlabd JSON, a class is not known,
      or an object, property, or value is not valid
    """
    data = _json_data(data)
    model.load_classes(data)
    for name, info in data.get("globals", {}).items():
        _load_global(model, name, info)
    model.schedules.update(data.get("schedules", {}))
    model.filters.update(data.get("filters", {}))
    objects = sorted(data.get("objects", {}).items(), key=lambda x: int(x[1].get("id", 0)))
    batch = []
    for name, info in objects:
        values = {JSON_ALIASES.get(key, key): value for key, value in info.items()}
        if values.get("parent", "") == "":
            values.pop("parent", None)
        batch.append({**values, "name": name})
    model.add_objects(batch)

def _load_global(model:Model, name:str, info:dict) -> None:
    value = info.get("value")
    try:
        if not model.globals.isdefined(name):
            ptype = info.get("type", "char1024")
            keywords = {key: int(val, 0) for key, val in info.get("keywords", {}).items()} or None
            match = _DOUBLE.match(str(value)) if ptype == "double" else None
            model.globals.create(name, ptype=ptype if ptype in PROPERTY_TYPES else "char1024",
                access=info.get("access", "PUBLIC") if info.get("access") in ACCESS else "PUBLIC",
                keywords=keywords, unit=match.group(2) if match else None)
        if value is not None and model.globals.get(name) != value:
            model.globals.set(name, value)
    except (GlobalsError, ValueError) as err:
        _logger.warning("global '%s' not set (%s)", name, err)

def to_json(model:Model) -> dict:
    """The model as a dict in gridlabd's JSON format

    Each object lists its id, class, the header properties that are set,
    the properties that are set, and then, as gridlabd does, the class
    default (else the type default) of every other `PUBLIC` property of
    its class and parents (own properties first), except properties with
    no default and `enduse` and `method` properties. When the
    `filesave_options` global has the `MINIMAL` bit (`FSO_MINIMAL`), the
    defaults are left out.
    """
    data: dict[str,Any] = {"application": "gridlabd", "version": _version(model)}
    data["modules"] = {name: {"major": str(info["major"]), "minor": str(info["minor"]),
        **({"url": info["url"]} if info.get("url") else {})} for name, info in model.modules.items()}
    data["header"] = {name: {"type": ptype, "access": "PROTECTED"} for name, ptype in HEADER.items()}
    data["classes"] = {oclass.name: _class_json(oclass) for oclass in _class_order(model)}
    data["globals"] = _globals_json(model)
    data["schedules"] = dict(model.schedules)
    if model.filters:
        data["filters"] = dict(model.filters)
    data["objects"] = {}
    minimal = model.globals.find("filesave_options").value & FSO_MINIMAL
    for name, obj in model.objects.items():
        item = {"id": obj["id"], "class": obj["class"]}
        for key in HEADER:
            if key in obj and key not in item:
                item[{"in_svc": "in", "out_svc": "out"}.get(key, key)] = obj[key]
        item.update({key: value for key, value in obj.items() if key not in HEADER})
        if not minimal:
            for prop in obj.oclass.properties(inherit=True):
                default = _default(prop)
                if prop.name not in item and prop.access == "PUBLIC" and default is not None \
                        and prop.ptype not in ("enduse", "method"):
                    item[prop.name] = default
        data["objects"][name] = item
    return data

def write(model:Model, file:str|None=None, indent:int|None=4) -> str:
    """Write the model as gridlabd JSON

    Arguments
    ---------
    - `file`: file name (default: only return the text)
    - `indent`: JSON indentation

    Returns
    -------
    - `str`: the JSON text
    """
    text = json.dumps(to_json(model), indent=indent) + "\n"
    if file is not None:
        with open(file, "w", encoding="utf-8") as fh:
            fh.write(text)
    return text

def _version(model:Model) -> str:
    return ".".join(str(model.globals.getvalue(f"version.{x}") or 0) for x in ("major","minor","patch"))

def _class_order(model:Model) -> list[Class]:
    return sorted(model.classes.values(), key=lambda oclass: oclass.id)

def _globals_json(model:Model) -> dict:
    result = {}
    for name in model.globals:
        var = model.globals.find(name)
        value = model.globals.get(name)
        if var is None or value is None or var.name != name:
            continue
        item: dict[str,Any] = {"type": var.ptype}
        if var.keywords:
            item["keywords"] = {key: f"0x{code & 0xffffffffffffffff:x}" for key, code in var.keywords.items()}
        item["access"] = var.access
        item["value"] = value[1:-1] if value.startswith('"') and value.endswith('"') else value
        result[name] = item
    return result

#
# GLM

def _default(prop:Property) -> str|None:
    """Value of a property that is not set: the class default, else the type
    default (gridlabd zeroes the memory of properties added by a GLM `class`
    block, which have no default)"""
    return prop.default if prop.default is not None else PROPERTY_TYPES[prop.ptype][1]

def _class_json(oclass:Class) -> dict:
    """Class entry of gridlabd's JSON `classes` section (`write_classes()`)"""
    result: dict[str,Any] = {}
    if oclass.parent is not None:
        result["parent"] = oclass.parent.name
    result["trl"] = str(oclass.trl)
    if oclass.module is not None:
        result["module"] = oclass.module
    for prop in oclass.properties():
        item: dict[str,Any] = {"type": prop.ptype, "access": prop.access}
        if prop.keywords:
            item["keywords"] = {key: f"0x{value & 0xffffffff:x}" for key, value in prop.keywords.items()}
        flags = "|".join(key for key in ("RECALC","CHARSET","EXTENDED","DEPRECATED","DEPRECATED_NONOTICE","REQUIRED","OUTPUT","DYNAMIC") if prop.has_flag(key))
        if flags:
            item["flags"] = flags
        if prop.unit is not None:
            item["unit"] = prop.unit
        if prop.default is not None and prop.default != PROPERTY_TYPES[prop.ptype][1]:
            item["default"] = prop.default
        if prop.description is not None:
            item["description"] = prop.description
        result[prop.name] = item
    return result
