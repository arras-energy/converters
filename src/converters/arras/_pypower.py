# pylint: disable=line-too-long
"""@private PYPOWER case data (`ppc`) to and from `module pypower` objects

`from_ppc(model, data)` adds the objects of a PYPOWER case dict to a model;
`to_ppc(model)` returns the PYPOWER case dict of the `module pypower`
objects of a model. `parse_py(text, name)` extracts the case dict from a
PYPOWER case file without running it.

The column tables, value formats, object names (`pp_bus_N`, `pp_gen_N`,
`pp_branch_N`, `pp_gencost_N`, `pp_dcline_N`), and the `.py` parser were
copied from `arras-energy/arras-pypower` `src/pypower/editor/case.py`
(commit `d84c330`, 2026-12-04: `COLUMNS`, `GLM_UNITS`, `_glm_value()`,
`_dump_glm()`, `_dump_py()`, `_eval()`, `_parse_py()`), so models read by
either package have the same objects.
"""

import ast
import math
import re
import logging
from typing import Any

from arras.model import Model, ModelError

_logger = logging.getLogger(__file__)

BUS_TYPES = {1:"PQ", 2:"PV", 3:"REF", 4:"NONE"}
"""PYPOWER bus type codes and their `module pypower` keywords"""

GEN_STATUS = {1:"IN_SERVICE", 0:"OUT_OF_SERVICE"}
"""Generator status codes and their `module pypower` keywords"""

BRANCH_STATUS = {1:"IN", 0:"OUT"}
"""Branch status codes and their `module pypower` keywords"""

COST_MODELS = {1:"PIECEWISE", 2:"POLYNOMIAL"}
"""Cost model codes and their `module pypower` keywords"""

DCLINE_STATUS = {1:"IN", 0:"OUT"}
"""DC line status codes and their `module pypower` keywords"""

KEYWORD_CODES = {"PQREF": 1, "UNKNOWN": 0}
"""`module pypower` keywords that have no PYPOWER code of their own and the
code they are written as"""

COLUMNS = {
    "bus": ["bus_i", "type", "Pd", "Qd", "Gs", "Bs", "area", "Vm", "Va", "baseKV", "zone", "Vmax", "Vmin"],
    "gen": ["bus", "Pg", "Qg", "Qmax", "Qmin", "Vg", "mBase", "status", "Pmax", "Pmin", "Pc1", "Pc2",
        "Qc1min", "Qc1max", "Qc2min", "Qc2max", "ramp_agc", "ramp_10", "ramp_30", "ramp_q", "apf"],
    "branch": ["fbus", "tbus", "r", "x", "b", "rateA", "rateB", "rateC", "ratio", "angle", "status",
        "angmin", "angmax"],
    "dcline": ["fbus", "tbus", "status", "Pf", "Pt", "Qf", "Qt", "Vf", "Vt", "Pmin", "Pmax",
        "QminF", "QmaxF", "QminT", "QmaxT", "loss0", "loss1"],
}
"""PYPOWER columns of each table, in PYPOWER order (`pypower.idx_*`)"""

INTEGERS = {"bus": {"bus_i", "area", "zone"}, "gen": {"bus"}, "branch": {"fbus", "tbus"}, "dcline": {"fbus", "tbus"}}
"""Columns that hold integers"""

ENUMS = {"bus": {"type": BUS_TYPES}, "gen": {"status": GEN_STATUS},
    "branch": {"status": BRANCH_STATUS}, "dcline": {"status": DCLINE_STATUS}}
"""Columns that `module pypower` holds as enumerations"""

UNITS = {
    "bus": {"Pd":"MW", "Qd":"MVAr", "Gs":"MW", "Bs":"MVAr", "Vm":"pu.kV",
        "Va":"deg", "baseKV":"kV", "Vmax":"pu.kV", "Vmin":"pu.kV"},
    "gen": {"Pg":"MW", "Qg":"MVAr", "Qmax":"MVAr", "Qmin":"MVAr", "Vg":"pu.kV",
        "mBase":"MVA", "Pmax":"MW", "Pmin":"MW", "Pc1":"MW", "Pc2":"MW",
        "Qc1min":"MVAr", "Qc1max":"MVAr", "Qc2min":"MVAr", "Qc2max":"MVAr",
        "ramp_agc":"MW/min", "ramp_10":"MW", "ramp_30":"MW",
        "ramp_q":"MVAr/min"},
    "branch": {"r":"pu.Ohm", "x":"pu.Ohm", "b":"pu.S", "rateA":"MVA",
        "rateB":"MVA", "rateC":"MVA", "ratio":"pu", "angle":"deg",
        "angmin":"deg", "angmax":"deg"},
    "dcline": {"Vf":"pu.V", "Vt":"pu.V", "Pmin":"MW", "Pmax":"MW",
        "QminF":"MVAr", "QmaxF":"MVAr", "QminT":"MVAr", "QmaxT":"MVAr",
        "loss0":"MW", "loss1":"MW/MW"},
}
"""Units of the `module pypower` properties for the PYPOWER columns"""

DCLINE_GLM = {"Vf":"Vfrom", "Vt":"Vto", "Pmin":"Pmin", "Pmax":"Pmax", "QminF":"Qminf",
    "QmaxF":"Qmaxf", "QminT":"Qmint", "QmaxT":"Qmaxt", "loss0":"loss0", "loss1":"loss1"}
"""`dcline` properties of the `dcline` columns `Vf` .. `loss1`"""

PREFIX = "pp"
"""Prefix of the object names (`pp_bus_N`, ...)"""

#
# PYPOWER case -> model
#
def from_ppc(model:Model, data:dict) -> list[str]: # pylint: disable=too-many-branches
    """Add the objects of a PYPOWER case dict to a model

    Loads `module pypower` (`Model.load_module()`), sets `pypower::version`
    and `pypower::baseMVA`, and adds `bus`, `gen`, `branch`, `gencost`, and
    `dcline` objects with `Model.add_objects()`, so either every object is
    added or none is.

    Arguments
    ---------
    - `model`: the model to add to
    - `data`: PYPOWER case dict (`version`, `baseMVA`, `bus`, `gen`,
      `branch`, and optionally `gencost`, `dcline`)

    Returns
    -------
    - `list[str]`: notes on the case data that was not added

    Exceptions
    ----------
    - `arras.model.ModelError`: `module pypower` cannot be loaded, the
      case lacks a table, or a value is not valid
    """
    for key in ("baseMVA", "bus", "gen", "branch"):
        if key not in data:
            raise ModelError(f"PYPOWER case has no '{key}'")
    model.load_module("pypower")
    if "pypower::version" in model.globals:
        model.globals.set("pypower::version", str(data.get("version", "2")).strip("'\""))
    if "pypower::baseMVA" in model.globals:
        model.globals.set("pypower::baseMVA", f"{_fmt(float(data['baseMVA']))} MVA")
    notes = []
    where = {}
    geodata = data.get("geodata") or []
    for row in geodata:
        where.setdefault(int(row[0]), (float(row[1]), float(row[2])))
    if len(where) < len(geodata):
        notes.append(f"{len(geodata)-len(where)} geodata row(s) after the first of a bus not added")
    if data.get("geotags"):
        notes.append(f"geodata values {data['geotags']} not added")
    objects = []
    for row in _rows(data["bus"]):
        values = _values("bus", row)
        if int(row[0]) in where:
            values["latitude"], values["longitude"] = (_fmt(x) for x in where[int(row[0])])
        objects.append({"class": "pypower.bus", "name": _bus(row[0]), **values})
    gens = _rows(data["gen"])
    for n, row in enumerate(gens):
        objects.append({"class": "pypower.gen", "name": f"{PREFIX}_gen_{n+1}",
            "parent": _bus(row[0]), **_values("gen", row)})
    for n, row in enumerate(_rows(data["branch"])):
        objects.append({"class": "pypower.branch", "name": f"{PREFIX}_branch_{n+1}",
            "from": _bus(row[0]), "to": _bus(row[1]), **_values("branch", row)})
    for n, row in enumerate(_rows(data.get("gencost", []))):
        objects.append({"class": "pypower.gencost", "name": f"{PREFIX}_gencost_{n+1}",
            "parent": f"{PREFIX}_gen_{n % len(gens) + 1 if gens else n + 1}", **_cost(row)})
    for n, row in enumerate(_rows(data.get("dcline", []))):
        values = _values("dcline", row)
        for key in ("Pf", "Pt", "Qf", "Qt"):
            values.pop(key)
        # Sfrom = PF + j QF and Sto = PT + j QT, the MVA at each end, as the
        # pypower.dcline class documents and arras-pypower solves them (#46);
        # gridlabd's column order (Sfrom = Pf + j Pt) is not used
        values["Sfrom"] = f"{_complex(row[3], row[5])} MVA"
        values["Sto"] = f"{_complex(row[4], row[6])} MVA"
        objects.append({"class": "pypower.dcline", "name": f"{PREFIX}_dcline_{n+1}",
            "from": _bus(row[0]), "to": _bus(row[1]),
            **{DCLINE_GLM.get(key, key): value for key, value in values.items()}})
    for key in ("dclinecost", "storage", "areas", "series"):
        if data.get(key):
            notes.append(f"'{key}' data not added: module pypower has no class for it")
    model.add_objects(objects)
    for note in notes:
        _logger.warning(note)
    return notes

def _rows(table:Any) -> list[list]:
    if hasattr(table, "tolist"):
        table = table.tolist()
    return [list(row) for row in table]

def _bus(number:Any) -> str:
    return f"{PREFIX}_bus_{int(number)}"

def _values(table:str, row:list) -> dict[str,str]:
    """Property values of a table row"""
    result = {}
    for name, value in zip(COLUMNS[table], row):
        options = ENUMS[table].get(name)
        if options is not None:
            result[name] = options.get(int(value), str(int(value)))
        elif name in INTEGERS[table]:
            result[name] = str(int(value))
        else:
            text = _fmt(float(value))
            unit = UNITS[table].get(name)
            result[name] = f"{text} {unit}" if unit else text
    return result

def _cost(row:list) -> dict[str,str]:
    model, startup, shutdown, ncost = int(row[0]), float(row[1]), float(row[2]), int(row[3])
    size = 2 * ncost if model == 1 else ncost
    return {"model": COST_MODELS.get(model, "UNKNOWN"), "startup": f"{_fmt(startup)} $",
        "shutdown": f"{_fmt(shutdown)} $", "costs": ",".join(_fmt(float(x)) for x in row[4:4+size])}

#
# model -> PYPOWER case
#
def to_ppc(model:Model) -> dict: # pylint: disable=too-many-branches,too-many-locals
    """The PYPOWER case dict of the `module pypower` objects of a model

    Rows are in the order of the objects in the model. A `gen` without a
    `bus` number takes the `bus_i` of its parent bus, a `branch` or
    `dcline` without `fbus` or `tbus` takes the `bus_i` of its `from` or
    `to` bus, and a `gencost` row is placed at the row of its parent
    generator. Properties that are not set have the class defaults.

    Returns
    -------
    - `dict`: `version`, `baseMVA`, `bus`, `gen`, `branch`, and `gencost`
      and `dcline` when the model has such objects (lists of rows)

    Exceptions
    ----------
    - `arras.model.ModelError`: the model has no `pypower.bus` object, or a
      `gencost` object's parent is not a generator
    """
    def objects(cname):
        return [name for name, obj in model.objects.items()
            if obj.oclass.name == cname and obj.oclass.module == "pypower"]
    buses = objects("bus")
    if not buses:
        raise ModelError("the model has no pypower.bus objects")
    version = model.globals.get("pypower::version") if "pypower::version" in model.globals else None
    base = model.globals.get("pypower::baseMVA") if "pypower::baseMVA" in model.globals else None
    data:dict[str,Any] = {"version": str(version or "2").strip('"'),
        "baseMVA": _number(base) if base else 100.0}
    data["bus"] = [_row(model, "bus", name) for name in buses]
    gens = objects("gen")
    data["gen"] = []
    for name in gens:
        row = _row(model, "gen", name)
        parent = model.objects[name].get("parent")
        if row[0] == 0 and parent in model.objects:
            row[0] = int(_number(model.get_property(parent, "bus_i")))
        data["gen"].append(row)
    data["branch"] = [_ends(model, name, _row(model, "branch", name)) for name in objects("branch")]
    costs = objects("gencost")
    if costs:
        rows:list[list|None] = [None] * len(gens)
        extra = []
        for name in costs:
            parent = model.objects[name].get("parent")
            row = _cost_row(model, name)
            if parent in gens and rows[gens.index(parent)] is None:
                rows[gens.index(parent)] = row
            elif parent in gens:
                extra.append(row)
            else:
                raise ModelError(f"{name}: parent '{parent}' is not a pypower.gen object")
        missing = [gens[n] for n, row in enumerate(rows) if row is None]
        if missing and not extra:
            _logger.warning("generators without gencost get zero cost: %s", ", ".join(missing))
        table = [row if row is not None else [2, 0.0, 0.0, 1, 0.0] for row in rows] + extra
        width = max(len(row) for row in table)
        data["gencost"] = [row + [0.0] * (width - len(row)) for row in table]
    dclines = objects("dcline")
    if dclines:
        data["dcline"] = []
        for name in dclines:
            row = []
            for column in COLUMNS["dcline"]:
                if column in ("Pf", "Pt", "Qf", "Qt"):
                    row.append(0.0)
                else:
                    row.append(_value(model, "dcline", name, DCLINE_GLM.get(column, column), column))
            pf, qf = _complex_value(model.get_property(name, "Sfrom"))
            pt, qt = _complex_value(model.get_property(name, "Sto"))
            row[3:7] = [pf, pt, qf, qt]
            data["dcline"].append(_ends(model, name, row))
    return data

def _row(model:Model, table:str, name:str) -> list:
    return [_value(model, table, name, column, column) for column in COLUMNS[table]]

def _value(model:Model, table:str, name:str, prop:str, column:str) -> int|float:
    text = model.get_property(name, prop)
    options = ENUMS[table].get(column)
    if options is not None:
        codes = {value: key for key, value in options.items()} | KEYWORD_CODES
        text = (text or "").strip('"')
        return codes[text] if text in codes else int(_number(text))
    value = _number(text)
    return int(value) if column in INTEGERS[table] else value

def _ends(model:Model, name:str, row:list) -> list:
    """Fill `fbus` and `tbus` from the `from` and `to` objects when they are 0"""
    obj = model.objects[name]
    for index, key in ((0, "from"), (1, "to")):
        if row[index] == 0 and obj.get(key) in model.objects:
            row[index] = int(_number(model.get_property(obj[key], "bus_i")))
    return row

def _cost_row(model:Model, name:str) -> list:
    model_code = _value_enum(model.get_property(name, "model"))
    costs = [float(x) for x in (model.get_property(name, "costs") or "").strip('"').split(",") if x.strip()]
    ncost = len(costs) // 2 if model_code == 1 else len(costs)
    return [model_code, _number(model.get_property(name, "startup")),
        _number(model.get_property(name, "shutdown")), ncost] + costs

def _value_enum(text:str|None) -> int:
    text = (text or "").strip('"')
    codes = {value: key for key, value in COST_MODELS.items()} | KEYWORD_CODES
    return codes[text] if text in codes else int(_number(text))

_NUMBER = re.compile(r"\s*([-+]?(?:(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?|inf(?:inity)?|nan))", re.IGNORECASE)
_COMPLEX = re.compile(r"\s*([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)"
    r"(?:\s*([-+]\s*(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)\s*([ijdr]))?")

def _number(text:str|None) -> float:
    """The number at the start of a property value (its unit is dropped)"""
    match = _NUMBER.match((text or "0").strip('"'))
    if match is None:
        raise ModelError(f"'{text}' is not a number")
    return float(match.group(1))

def _complex_value(text:str|None) -> tuple[float,float]:
    """`(real, imag)` of a complex property value (rectangular or polar)"""
    match = _COMPLEX.match((text or "0").strip('"'))
    if match is None:
        raise ModelError(f"'{text}' is not a complex number")
    real = float(match.group(1))
    if match.group(2) is None:
        return real, 0.0
    imag = float(match.group(2).replace(" ", ""))
    if match.group(3) in "ij":
        return real, imag
    angle = math.radians(imag) if match.group(3) == "d" else imag
    return real * math.cos(angle), real * math.sin(angle)

def _complex(real:float, imag:float) -> str:
    """Text of a complex value `a+bj`"""
    sign = "-" if imag < 0 or (imag == 0 and math.copysign(1, imag) < 0) else "+"
    return f"{_fmt(float(real))}{sign}{_fmt(abs(float(imag)))}j"

def _fmt(value:int|float) -> str:
    """Compact text of a number"""
    if isinstance(value, int):
        return str(value)
    if math.isinf(value):
        return "Inf" if value > 0 else "-Inf"
    return f"{value:.10g}"

#
# PYPOWER .py files (never run)
#
_NAMES = {"inf":math.inf, "Inf":math.inf, "INF":math.inf, "nan":math.nan,
    "pi":math.pi, "True":1, "False":0}

def _eval(node:ast.AST, env:dict) -> Any: # pylint: disable=too-many-return-statements,too-many-branches
    """Evaluate a literal-only expression tree"""
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float, str)):
        return node.value
    if isinstance(node, (ast.List, ast.Tuple)):
        return [_eval(x, env) for x in node.elts]
    if isinstance(node, ast.Dict):
        return {_eval(k, env): _eval(v, env) for k, v in zip(node.keys, node.values)}
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        val = _eval(node.operand, env)
        return -val if isinstance(node.op, ast.USub) else val
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Pow)):
        a, b = _eval(node.left, env), _eval(node.right, env)
        if not all(isinstance(x, (int, float)) for x in (a, b)):
            raise ModelError("arithmetic on non-numbers")
        ops = {ast.Add:lambda:a+b, ast.Sub:lambda:a-b, ast.Mult:lambda:a*b,
            ast.Div:lambda:a/b, ast.Pow:lambda:a**b if abs(b) < 64 else math.nan}
        return ops[type(node.op)]()
    if isinstance(node, ast.Name):
        if node.id in env:
            return env[node.id]
        if node.id in _NAMES:
            return _NAMES[node.id]
    if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) \
            and node.value.id in ("np", "numpy", "math") and node.attr in _NAMES:
        return _NAMES[node.attr]
    if isinstance(node, ast.Call):
        func = node.func.attr if isinstance(node.func, ast.Attribute) else \
            node.func.id if isinstance(node.func, ast.Name) else None
        if func in ("array", "matrix", "asarray") and node.args:
            return _eval(node.args[0], env)
        if func in ("float", "int") and len(node.args) == 1:
            val = _eval(node.args[0], env)
            return float(val) if func == "float" else int(val)
    raise ModelError(f"unsupported expression at line {getattr(node, 'lineno', '?')}")

def _is_case(data:dict) -> bool:
    """Check that a dict has the required PYPOWER case keys"""
    return all(k in data for k in ("baseMVA", "bus", "gen", "branch"))

def parse_py(text:str, name:str) -> dict:
    """Extract the case dict from a PYPOWER case file without running it

    The case is either assigned to a variable (`ppc = {...}`, optionally
    followed by `ppc[key] = ...`) or returned as a dict literal
    (`return {...}`). The function named `name` is searched first, then the
    other functions, then the module body.

    Exceptions
    ----------
    - `arras.model.ModelError`: the text is not Python or holds no case
    """
    # pylint: disable=too-many-branches,too-many-nested-blocks
    try:
        tree = ast.parse(text)
    except SyntaxError as err:
        raise ModelError(f"invalid Python: {err}") from err
    funcs = [x for x in tree.body if isinstance(x, ast.FunctionDef)]
    bodies = [f.body for f in funcs if f.name == name] + [f.body for f in funcs] + [tree.body]
    for body in bodies:
        env:dict[str,Any] = {}
        data = None
        target = None
        for stmt in body:
            if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1:
                tgt = stmt.targets[0]
                try:
                    if isinstance(tgt, ast.Name):
                        value = _eval(stmt.value, env)
                        env[tgt.id] = value
                        if isinstance(value, dict) and target is None:
                            target, data = tgt.id, value
                    elif isinstance(tgt, ast.Subscript) and isinstance(tgt.value, ast.Name) \
                            and tgt.value.id == target:
                        key = _eval(tgt.slice, env)
                        data[key] = _eval(stmt.value, env) # pylint: disable=unsupported-assignment-operation
                except ModelError as err:
                    _logger.debug("skipping statement at line %s: %s", stmt.lineno, err)
            elif isinstance(stmt, ast.Return) and stmt.value is not None:
                try:
                    value = _eval(stmt.value, env)
                except ModelError as err:
                    _logger.debug("skipping statement at line %s: %s", stmt.lineno, err)
                    continue
                if isinstance(value, dict) and _is_case(value):
                    return value
        if data and _is_case(data):
            return data
    raise ModelError("no PYPOWER case (a dict with baseMVA, bus, gen, branch) found")
