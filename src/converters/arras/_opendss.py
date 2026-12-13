# pylint: disable=too-many-lines,line-too-long
"""@private OpenDSS script reader

`Script` runs the definition commands of an OpenDSS script (`.dss`):
`New`, `Edit`, `~`/`More`, `Redirect`, `Compile`, `Set`, `Open`, `Close`,
`Disable`, `Enable`, and direct property assignments
(`Transformer.Reg1.Taps=[1 1.0625]`); solution, plotting, and export
commands are skipped. It keeps the elements and their properties (names
and property names are case insensitive), and `script_to_feeder()`
converts them into a `converters.arras._feeder.Feeder`, whose `build()`
gives `module powerflow` objects:

  - `Vsource` (the circuit's source): a swing node at `basekv` times `pu`
    and `angle`, behind its source impedance (`R1`, `X1`, `R0`, `X0`, else
    from `MVAsc3`, `MVAsc1`, `x1r1`, `x0r0`);
  - `Line`: its phases and their order from `bus1`, `length` and `units`,
    and the impedance of its `linecode` or its own (`rmatrix`, `xmatrix`,
    `cmatrix`, else `r1`, `x1`, `r0`, `x0`, `c1`, `c0`) per unit length;
    lines with `switch=yes` are switches;
  - two-winding `Transformer`s (and `XfmrCode`s): `conns`, `kvs`, `kvas`,
    `%rs` (or `%loadloss`), `xhl`; one-phase ones are `SINGLE_PHASE`;
  - transformers controlled by a `RegControl` are regulators, one for the
    transformers between the same buses, at the taps of the controlled
    winding (fixed, `Control MANUAL`), with the control's `vreg`, `band`,
    `ptratio`, `CTprim`, `R`, and `X`;
  - `Capacitor`: `kvar`, `kv`, `conn` on the phases of `bus1`;
  - `Load`: `kW` and `kvar` (or `pf`, or `kVA`) shared by the phases of
    `bus1` (phase pairs when delta), model 1 constant power, 2 constant
    impedance, 5 constant current, 8 ZIP (`zipv`), others constant power;
  - `PVSystem` (`Pmpp` times `irradiance`, at most `kVA`, at `pf`),
    `Storage` (`kWrated` and `%charge`/`%discharge` by `State`), and
    `Generator` (`kW`, `kvar` or `pf`): loads of opposite sign.

Elements that are disabled (`enabled=no`, `Disable`) are skipped; lines
opened by `Open` are switches open on all phases. Transformers with three
windings (split-phase service transformers), lines given by geometry and
wire data, and the equipment on split-phase secondaries are not converted.
"""

import math
import os
import re
from typing import Any

from converters.arras._feeder import Feeder, FeederError

class DssError(ValueError):
    """Raised for an OpenDSS script that cannot be read"""

UNITS = {"mi": 1609.344, "kft": 304.8, "km": 1000.0, "m": 1.0, "meter": 1.0, "ft": 0.3048, "in": 0.0254,
    "cm": 0.01, "mm": 0.001, "none": 1.0, "": 1.0}
"""Meters per OpenDSS length unit"""

POSITIONAL = {
    "line": ["bus1", "bus2", "linecode", "length", "phases"],
    "load": ["phases", "bus1", "kv", "kw", "pf", "model"],
    "capacitor": ["bus1", "bus2", "phases", "kvar", "kv", "conn"],
    "vsource": ["bus1", "basekv", "pu", "angle", "frequency", "phases", "mvasc3", "mvasc1"],
    "linecode": ["nphases", "r1", "x1", "r0", "x0", "c1", "c0", "units"],
    "transformer": ["phases", "windings", "wdg", "bus", "conn", "kv", "kva", "tap", "%r"],
    "regcontrol": ["transformer", "winding", "vreg", "band", "ptratio"],
}
"""Positional property order of the classes converted"""

WINDING_PROPS = {"bus", "conn", "kv", "kva", "tap", "%r", "rneut", "xneut", "r"}
ARRAY_PROPS = {"buses": "bus", "conns": "conn", "kvs": "kv", "kvas": "kva", "taps": "tap", "%rs": "%r"}

_OPS = {"+", "-", "*", "/", "^", "sqrt", "sqr", "inv", "ln", "exp", "log10", "pi", "atan", "acos", "asin", "cos", "sin", "tan"}

#
# values
#
def _rpn(tokens:list[str]) -> float:
    stack:list[float] = []
    for token in tokens:
        low = token.lower()
        if low in ("+", "-", "*", "/", "^"):
            b, a = stack.pop(), stack.pop()
            if low == "+":
                stack.append(a + b)
            elif low == "-":
                stack.append(a - b)
            elif low == "*":
                stack.append(a * b)
            elif low == "/":
                stack.append(a / b)
            else:
                stack.append(a ** b)
        elif low == "pi":
            stack.append(math.pi)
        elif low in ("sqrt", "sqr", "inv", "ln", "exp", "log10", "atan", "acos", "asin", "cos", "sin", "tan"):
            a = stack.pop()
            stack.append({"sqrt": math.sqrt, "sqr": lambda x: x * x, "inv": lambda x: 1 / x, "ln": math.log, "exp": math.exp,
                "log10": math.log10, "atan": lambda x: math.degrees(math.atan(x)), "acos": lambda x: math.degrees(math.acos(x)),
                "asin": lambda x: math.degrees(math.asin(x)), "cos": lambda x: math.cos(math.radians(x)),
                "sin": lambda x: math.sin(math.radians(x)), "tan": lambda x: math.tan(math.radians(x))}[low](a))
        else:
            stack.append(float(token))
    if len(stack) != 1:
        raise DssError(f"'{' '.join(tokens)}' is not one value")
    return stack[0]

def _strip(value:str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] + value[-1] in ('""', "''", "()", "[]", "{}"):
        return value[1:-1].strip()
    return value

def number(value:Any, default:float=math.nan) -> float:
    """A number, or an RPN expression in parentheses"""
    if value is None or value == "":
        return default
    if isinstance(value, (int, float)):
        return float(value)
    text = _strip(str(value))
    tokens = text.replace(",", " ").split()
    try:
        if len(tokens) > 1:
            return _rpn(tokens)
        return float(tokens[0]) if tokens else default
    except (ValueError, IndexError, ZeroDivisionError, OverflowError, DssError) as err:
        raise DssError(f"'{value}' is not a number") from err

def numbers(value:Any) -> list[float]:
    """A list of numbers (`[a b c]`, `(a, b)`, `"a b"`)"""
    if value is None or value == "":
        return []
    text = _strip(str(value))
    tokens = [x for x in re.split(r"[\s,|]+", text) if x]
    if any(x.lower() in _OPS for x in tokens):
        return [_rpn(tokens)]
    try:
        return [float(x) for x in tokens]
    except ValueError as err:
        raise DssError(f"'{value}' is not a list of numbers") from err

def strings(value:Any) -> list[str]:
    """A list of words (`[a b]`)"""
    if value is None:
        return []
    return [x for x in re.split(r"[\s,]+", _strip(str(value))) if x]

def matrix(value:Any, n:int) -> list[list[float]]:
    """A symmetric matrix from its lower triangle (`a | b c | d e f`), its
    full rows, or its n*n values"""
    text = _strip(str(value))
    try:
        rows = [[float(x) for x in re.split(r"[\s,]+", row.strip()) if x] for row in text.split("|")]
    except ValueError as err:
        raise DssError(f"'{value}' is not a matrix") from err
    if len(rows) == 1 and len(rows[0]) == n * n and n > 1:
        rows = [rows[0][i*n:(i+1)*n] for i in range(n)]
    if len(rows) != n:
        raise DssError(f"'{value}' is not a {n}x{n} matrix")
    if all(len(row) == n for row in rows):
        return rows
    if any(len(row) != i + 1 for i, row in enumerate(rows)):
        raise DssError(f"'{value}' is not a {n}x{n} matrix")
    return [[rows[max(i, j)][min(i, j)] for j in range(n)] for i in range(n)]

def flag(value:Any, default:bool=False) -> bool:
    """A yes/no value"""
    if value is None or value == "":
        return default
    return str(value).strip().lower()[:1] in ("y", "t", "1")

def bus_spec(value:str) -> tuple[str,list[int]]:
    """The bus name and node numbers of a bus specification"""
    parts = str(value).strip().split(".")
    return parts[0].lower(), [int(x) for x in parts[1:] if x.strip().isdigit()]

#
# script
#
def _tokens(text:str) -> list[str]:
    """Words of a command, keeping quoted and bracketed values whole"""
    out = []
    word = ""
    depth = 0
    quote = ""
    closing = {"(": ")", "[": "]", "{": "}"}
    stack = []
    for char in text:
        if quote:
            word += char
            if char == quote:
                quote = ""
            continue
        if char in "\"'" and depth == 0:
            quote = char
            word += char
            continue
        if char in closing:
            stack.append(closing[char])
            depth += 1
            word += char
            continue
        if stack and char == stack[-1]:
            stack.pop()
            depth -= 1
            word += char
            continue
        if depth == 0 and char in " \t,":
            if word:
                out.append(word)
            word = ""
            continue
        if depth == 0 and char == "=":
            if word:
                out.append(word)
            out.append("=")
            word = ""
            continue
        word += char
    if word:
        out.append(word)
    return out

def _pairs(tokens:list[str]) -> list[tuple[str|None,str]]:
    """(property, value) pairs; positional values have no property"""
    out = []
    n = 0
    while n < len(tokens):
        if n + 2 < len(tokens) + 1 and n + 1 < len(tokens) and tokens[n+1] == "=":
            value = tokens[n+2] if n + 2 < len(tokens) else ""
            out.append((tokens[n].lower(), value))
            n += 3
        else:
            out.append((None, tokens[n]))
            n += 1
    return out

def _comment(line:str) -> str:
    """A line without its comment (`!` or `//` outside quotes)"""
    quote = ""
    for n, char in enumerate(line):
        if quote:
            if char == quote:
                quote = ""
        elif char in "\"'":
            quote = char
        elif char == "!" or line.startswith("//", n):
            return line[:n]
    return line

class Script: # pylint: disable=too-many-instance-attributes
    """The elements of an OpenDSS script"""

    SKIP = {"solve", "calcvoltagebases", "calcv", "buscoords", "latlongcoords", "show", "plot", "export", "makebuslist",
        "sample", "reset", "get", "help", "var", "cd", "summary", "visualize", "closedi", "clear", "clearall", "set",
        "batchedit", "fileedit", "interpolate", "relcalc", "redirectfile", "?", "about", "save", "variable", "zsc", "totals",
        "currents", "voltages", "powers", "losses", "makeposseq", "aligncomponents", "formedit", "nodediff",
        "rephase", "setbusxy", "updatestorage", "obfuscate", "estimate", "reconductor", "addbusmarker", "guids", "lambdas",
        "cleanup", "ysc", "zsc10", "zsccommon", "seqcurrents", "seqpowers", "seqvoltages", "showbuses", "takesample",
        "uuids", "vdiffs", "allocateloads", "capacity", "di_plot", "compareCases", "yearlycurves", "zsc012"}

    def __init__(self):
        self.objects:dict[tuple[str,str],dict] = {}
        self.order:list[tuple[str,str]] = []
        self.active:tuple[str,str]|None = None
        self.opened:set[tuple[str,str]] = set()
        self.disabled:set[tuple[str,str]] = set()
        self.batch = 0
        self.frequency = 60.0
        self.skipped:dict[str,int] = {}
        self.circuit = ""

    def run(self, text:str, folder:str=".", depth:int=0): # pylint: disable=too-many-branches,too-many-locals,too-many-statements
        """Run the commands of a script text"""
        if depth > 20:
            raise DssError("redirections nested too deeply")
        lines = [_comment(x) for x in text.replace("\r", "").split("\n")]
        block = False
        for raw in lines:
            line = raw.strip()
            if line.startswith("/*"):
                block = True
            if block:
                if "*/" in line:
                    block = False
                continue
            if not line:
                continue
            tokens = _tokens(line)
            if not tokens:
                continue
            verb = tokens[0].lower()
            if verb in ("~", "more", "m"):
                if self.active is None:
                    raise DssError(f"'{line}' continues no element")
                self._assign(self.active, _pairs(tokens[1:]))
            elif verb == "new":
                self._new(tokens[1:])
            elif verb == "edit":
                key = self._key(tokens[1])
                if key not in self.objects:
                    raise DssError(f"'{tokens[1]}' is not defined")
                self.active = key
                self._assign(key, _pairs(tokens[2:]))
            elif verb in ("redirect", "compile", "include"):
                path = os.path.join(folder, _strip(tokens[1]) if len(tokens) > 1 else "")
                try:
                    with open(path, "r", encoding="utf-8", errors="replace") as fh:
                        sub = fh.read()
                except OSError as err:
                    raise DssError(f"unable to read '{path}' ({err})") from err
                self.run(sub, os.path.dirname(path), depth + 1)
            elif verb in ("open", "close"):
                pairs = _pairs(tokens[1:])
                target = next((v for k, v in pairs if k in (None, "object")), None)
                if target is not None:
                    key = self._key(target)
                    (self.opened.add if verb == "open" else self.opened.discard)(key)
            elif verb in ("disable", "enable"):
                key = self._key(tokens[1]) if len(tokens) > 1 else None
                if key is not None:
                    (self.disabled.add if verb == "disable" else self.disabled.discard)(key)
            elif verb == "set" or verb.startswith("set"):
                for k, v in _pairs(tokens[1:]):
                    if k in ("defaultbasefrequency", "basefrequency"):
                        self.frequency = number(v, 60.0)
            elif "." in verb and "=" in tokens:
                # Class.name.property=value
                target, prop = tokens[0].rsplit(".", 1)
                key = self._key(target)
                if key not in self.objects:
                    raise DssError(f"'{target}' is not defined")
                self._assign(key, [(prop.lower(), tokens[2] if len(tokens) > 2 else "")])
            elif verb in self.SKIP or verb in ("batchedit",):
                if verb == "batchedit":
                    self.batch += 1
            else:
                self.skipped[verb] = self.skipped.get(verb, 0) + 1

    @staticmethod
    def _key(text:str) -> tuple[str,str]:
        text = _strip(text)
        if "." not in text:
            raise DssError(f"'{text}' does not name an element (Class.name)")
        cls, name = text.split(".", 1)
        return cls.lower(), _strip(name).lower()

    def _new(self, tokens:list[str]):
        if not tokens:
            raise DssError("New names no element")
        pairs = _pairs(tokens)
        if pairs[0][0] == "object":
            target, rest = pairs[0][1], pairs[1:]
        elif pairs[0][0] is None:
            target, rest = pairs[0][1], pairs[1:]
        else:
            raise DssError(f"New names no element ('{tokens[0]}')")
        key = self._key(target)
        if key[0] == "circuit":
            key = ("vsource", "source")
            self.circuit = target
        if key not in self.objects:
            self.order.append(key)
        self.objects[key] = {"_windings": [{}], "_wdg": 0}
        self.active = key
        self._assign(key, rest)

    def _assign(self, key:tuple[str,str], pairs:list[tuple[str|None,str]]): # pylint: disable=too-many-branches,too-many-locals,too-many-nested-blocks
        obj = self.objects[key]
        positional = POSITIONAL.get(key[0], [])
        index = obj.get("_pos", 0)
        for prop, value in pairs: # pylint: disable=too-many-nested-blocks
            if prop is None:
                if index >= len(positional):
                    continue
                prop = positional[index]
                index += 1
            else:
                if prop in positional:
                    index = positional.index(prop) + 1
            if prop == "like":
                other = self.objects.get((key[0], _strip(value).lower()))
                if other is None:
                    raise DssError(f"{key[0]}.{key[1]}: like={value} is not defined")
                obj.update({k: (list(map(dict, v)) if k == "_windings" else v) for k, v in other.items()})
            elif key[0] in ("transformer", "xfmrcode") and prop == "wdg":
                n = int(number(value)) - 1
                while len(obj["_windings"]) <= n:
                    obj["_windings"].append({})
                obj["_wdg"] = n
            elif key[0] in ("transformer", "xfmrcode") and prop in WINDING_PROPS:
                obj["_windings"][obj["_wdg"]][prop] = value
            elif key[0] in ("transformer", "xfmrcode") and prop in ARRAY_PROPS:
                values = strings(value)
                while len(obj["_windings"]) < len(values):
                    obj["_windings"].append({})
                for n, item in enumerate(values):
                    obj["_windings"][n][ARRAY_PROPS[prop]] = item
            elif key[0] == "transformer" and prop == "xfmrcode":
                code = self.objects.get(("xfmrcode", _strip(value).lower()))
                if code is None:
                    raise DssError(f"{key[0]}.{key[1]}: xfmrcode={value} is not defined")
                for k, v in code.items():
                    if k == "_windings":
                        while len(obj["_windings"]) < len(v):
                            obj["_windings"].append({})
                        for n, w in enumerate(v):
                            for wk, wv in w.items():
                                if wk != "bus":
                                    obj["_windings"][n].setdefault(wk, wv)
                    elif not k.startswith("_"):
                        obj.setdefault(k, v)
            else:
                obj[prop] = value
        obj["_pos"] = index

    def elements(self, cls:str) -> list[tuple[str,dict]]:
        """(name, properties) of the enabled elements of a class, in order"""
        return [(name, self.objects[(c, name)]) for c, name in self.order if c == cls and (c, name) not in self.disabled
            and flag(self.objects[(c, name)].get("enabled"), True)]

#
# script -> feeder
#
LETTERS = {1: "A", 2: "B", 3: "C"}

def _phases(nodes:list[int], count:int) -> str:
    """Phase letters of the nodes of a bus, in order (default 1, 2, 3)"""
    nodes = [x for x in nodes if x != 0] or list(range(1, count + 1))
    letters = [LETTERS.get(x) for x in nodes[:count]]
    if None in letters:
        raise DssError(f"nodes {nodes} are not phases 1, 2, 3")
    return "".join(letters)

def _sequence(z1:complex, z0:complex, n:int) -> list[list[complex]]:
    if n == 1:
        return [[z1]]
    return [[(2 * z1 + z0) / 3 if i == j else (z0 - z1) / 3 for j in range(n)] for i in range(n)]

class _Convert: # pylint: disable=too-many-instance-attributes
    """Conversion state"""

    def __init__(self, script:Script):
        self.s = script
        self.feeder = Feeder(script.frequency)
        self.regulated:dict[str,tuple[str,dict]] = {}
        for name, rc in script.elements("regcontrol"):
            target = _strip(rc.get("transformer", "")).lower()
            if target:
                self.regulated[target] = (name, rc)

    def note(self, text:str, count:int=1):
        """Count a note"""
        self.feeder.note(text, count)

    def source(self): # pylint: disable=too-many-locals
        """The circuit's source"""
        sources = self.s.elements("vsource")
        if not sources:
            raise DssError("the script defines no circuit")
        for name, src in sources:
            bus, _ = bus_spec(src.get("bus1", "sourcebus"))
            kv = number(src.get("basekv"), 115.0)
            pu = number(src.get("pu"), 1.0)
            angle = number(src.get("angle"), 0.0)
            if "r1" in src or "x1" in src:
                z1 = complex(number(src.get("r1"), 1.65), number(src.get("x1"), 6.6))
                z0 = complex(number(src.get("r0"), 1.9), number(src.get("x0"), 5.7))
            else:
                mva3, mva1 = number(src.get("mvasc3"), 2000.0), number(src.get("mvasc1"), 2100.0)
                x1r1, x0r0 = number(src.get("x1r1"), 4.0), number(src.get("x0r0"), 3.0)
                zb = kv ** 2
                z1m = zb / mva3
                z1 = z1m * complex(1, x1r1) / abs(complex(1, x1r1))
                # MVAsc1 = 3 V^2 / |2 Z1 + Z0|
                z0m = abs(3 * zb / mva1 - 2 * z1)
                z0 = z0m * complex(1, x0r0) / abs(complex(1, x0r0))
            self.feeder.source(bus, kv * pu * 1000, angle, kv * 1000, z1, z0)
            if name != "source":
                self.note("additional voltage source(s) converted as swing nodes")

    def linecode(self, line:dict) -> tuple[dict,str]:
        """The impedance properties of a line and their length unit"""
        code = self.s.objects.get(("linecode", _strip(line.get("linecode", "")).lower())) if line.get("linecode") else None
        if line.get("linecode") and code is None:
            raise DssError(f"linecode '{line.get('linecode')}' is not defined")
        props = dict(code or {})
        unit = str(props.get("units", "")).lower()
        own = {k: v for k, v in line.items() if k in ("r1", "x1", "r0", "x0", "c1", "c0", "b1", "b0", "rmatrix", "xmatrix", "cmatrix")}
        if own:
            props.update(own)
            if "units" in line and not code:
                unit = str(line.get("units", "")).lower()
        return props, unit

    def lines(self): # pylint: disable=too-many-locals,too-many-branches
        """Lines and switches"""
        for name, line in self.s.elements("line"):
            if line.get("geometry") or line.get("spacing"):
                self.note("line(s) given by geometry or spacing and wire data replaced by closed switches")
            b1, n1 = bus_spec(line.get("bus1", ""))
            b2, _ = bus_spec(line.get("bus2", ""))
            if not b1 or not b2:
                raise DssError(f"line '{name}' has no buses")
            props, lc_unit = self.linecode(line)
            count = int(number(line.get("phases"), number(props.get("nphases"), 3.0)))
            phases = _phases(n1, count)
            if ("line", name) in self.s.opened or flag(line.get("switch")) or line.get("geometry") or line.get("spacing"):
                closed = "" if ("line", name) in self.s.opened else phases
                if ("line", name) in self.s.opened:
                    self.note("line(s) opened by the script converted as open switches")
                self.feeder.switch("switch", name, b1, b2, phases, closed, number(line.get("normamps"), 0.0))
                continue
            line_unit = str(line.get("units", "")).lower() or lc_unit
            z_unit = lc_unit or line_unit
            if line_unit not in UNITS or z_unit not in UNITS:
                raise DssError(f"line '{name}': unit '{line_unit or z_unit}' is not known")
            length = number(line.get("length"), 1.0) * UNITS[line_unit]
            per_m = 1 / UNITS[z_unit]
            n = count
            if "rmatrix" in props or "xmatrix" in props:
                rm = matrix(props.get("rmatrix", "0"), n) if "rmatrix" in props else [[0.0] * n for _ in range(n)]
                xm = matrix(props.get("xmatrix", "0"), n) if "xmatrix" in props else [[0.0] * n for _ in range(n)]
                z = [[complex(rm[i][j], xm[i][j]) * per_m for j in range(n)] for i in range(n)]
                cm = matrix(props["cmatrix"], n) if "cmatrix" in props else [[0.0] * n for _ in range(n)]
                y = [[2 * math.pi * self.feeder.frequency * cm[i][j] * 1e-9 * per_m for j in range(n)] for i in range(n)]
            else:
                z1 = complex(number(props.get("r1"), 0.058), number(props.get("x1"), 0.1206)) * per_m
                z0 = complex(number(props.get("r0"), 0.1784), number(props.get("x0"), 0.4047)) * per_m
                if "b1" in props or "b0" in props:
                    b1_, b0_ = number(props.get("b1"), 0.0) * 1e-6, number(props.get("b0"), 0.0) * 1e-6
                else:
                    w = 2 * math.pi * self.feeder.frequency * 1e-9
                    b1_, b0_ = number(props.get("c1"), 3.4) * w, number(props.get("c0"), 1.6) * w
                z = _sequence(z1, z0, n)
                y = [[x.real for x in row] for row in _sequence(complex(b1_ * per_m), complex(b0_ * per_m), n)]
            self.feeder.line(name, b1, b2, phases, length, z, y, number(line.get("normamps"), number(props.get("normamps"), 0.0)))

    def transformers(self): # pylint: disable=too-many-locals,too-many-branches,too-many-statements
        """Transformers and regulators"""
        regulators:dict[tuple,list] = {}
        for name, tr in self.s.elements("transformer"):
            windings = tr["_windings"]
            count = int(number(tr.get("windings"), len(windings)))
            if count != 2:
                self.note("transformer(s) with three windings (split-phase service) not converted")
                continue
            while len(windings) < 2:
                windings.append({})
            phases_n = int(number(tr.get("phases"), 3.0))
            b = [bus_spec(w.get("bus", "")) for w in windings[:2]]
            if not b[0][0] or not b[1][0]:
                raise DssError(f"transformer '{name}' has no buses")
            kv = [number(w.get("kv"), 12.47) for w in windings[:2]]
            kva = number(windings[0].get("kva"), number(tr.get("kva"), 1000.0))
            conns = [str(w.get("conn", "wye")).lower() for w in windings[:2]]
            if "%loadloss" in tr:
                r = number(tr["%loadloss"]) / 100
            else:
                r = sum(number(w.get("%r"), 0.2) for w in windings[:2]) / 100
            x = number(tr.get("xhl", tr.get("x12")), 7.0) / 100
            phases = _phases(b[0][1], phases_n)
            if name in self.regulated:
                rc_name, rc = self.regulated[name]
                w = int(number(rc.get("winding"), 2.0)) - 1
                tap = number(windings[min(w, 1)].get("tap"), 1.0)
                regulators.setdefault((b[0][0], b[1][0]), []).append((name, phases, tap, rc_name, rc, kv))
                continue
            delta = [c.startswith("d") or c == "ll" for c in conns]
            if phases_n == 1:
                connect = "SINGLE_PHASE"
                if any(delta) or len([x for x in b[0][1] if x]) > 1:
                    self.note("single-phase transformer(s) between phases converted as connected to the first phase")
            else:
                connect = {(True, False): "DELTA_GWYE", (True, True): "DELTA_DELTA", (False, False): "WYE_WYE"}.get(tuple(delta))
                if connect is None:
                    self.note("wye-delta transformer(s) converted as WYE_WYE")
                    connect = "WYE_WYE"
            taps = [number(w.get("tap"), 1.0) for w in windings[:2]]
            if any(abs(t - 1) > 1e-12 for t in taps):
                self.note("transformer tap(s) other than 1 not converted")
            self.feeder.transformer(name, b[0][0], b[1][0], phases, connect, kva, kv[0], kv[1], r, x)
        for (a, c), items in regulators.items():
            letters = "".join(sorted(set("".join(x[1] for x in items))))
            taps = {}
            for _, phases, tap, *_ in items:
                for p in phases:
                    taps[p] = int(round((tap - 1) / 0.00625))
            rc = items[0][4]
            name = items[0][0] if len(items) == 1 else f"{a}_{c}"
            ratio = items[0][5][1] / items[0][5][0]
            self.feeder.regulator(name, a, c, letters, taps, 0.625, 16, number(rc.get("vreg"), 120.0),
                number(rc.get("band"), 3.0), number(rc.get("ptratio"), 60.0), number(rc.get("ctprim"), 300.0),
                (number(rc.get("r"), 0.0), number(rc.get("x"), 0.0)), ratio=ratio)
            self.note("regulators keep the taps of the script (Control MANUAL)")

    def capacitors(self):
        """Shunt capacitors"""
        for name, cap in self.s.elements("capacitor"):
            bus, nodes = bus_spec(cap.get("bus1", ""))
            n = int(number(cap.get("phases"), 3.0))
            phases = _phases(nodes, n)
            kvar = sum(numbers(cap.get("kvar", "600")))
            kv = number(cap.get("kv"), 12.47)
            delta = str(cap.get("conn", "wye")).lower().startswith("d")
            v_unit = kv * 1000 / math.sqrt(3) if n == 3 and not delta else kv * 1000
            if cap.get("bus2"):
                self.note("series capacitor(s) (bus2) converted as shunt")
            self.feeder.capacitor(name, bus, {x: kvar / len(phases) for x in phases}, v_unit, delta,
                ("capacitor", name) not in self.s.opened)

    def loads(self): # pylint: disable=too-many-locals,too-many-branches,too-many-statements
        """Loads, generators, PV systems, and storage"""
        for cls in ("load", "generator", "pvsystem", "storage"):
            for name, load in self.s.elements(cls):
                bus, nodes = bus_spec(load.get("bus1", ""))
                n = int(number(load.get("phases"), 3.0))
                delta = str(load.get("conn", "wye")).lower().startswith("d") or str(load.get("conn", "")).lower() == "ll"
                if cls == "load":
                    kw = number(load.get("kw"), math.nan)
                    if math.isnan(kw):
                        kw = number(load.get("kva"), 10.0) * abs(number(load.get("pf"), 0.88))
                    sign = 1.0
                elif cls == "generator":
                    kw, sign = number(load.get("kw"), 1000.0), -1.0
                elif cls == "pvsystem":
                    kw = min(number(load.get("pmpp"), 500.0) * number(load.get("irradiance"), 1.0), number(load.get("kva"), 500.0))
                    sign = -1.0
                else:
                    state = str(load.get("state", "idling")).lower()
                    rated = number(load.get("kwrated"), 25.0)
                    if "kw" in load:
                        kw, sign = number(load["kw"]), -1.0
                    elif state.startswith("char"):
                        kw, sign = rated * number(load.get("%charge"), 100.0) / 100, 1.0
                    elif state.startswith("dis"):
                        kw, sign = rated * number(load.get("%discharge"), 100.0) / 100, -1.0
                    else:
                        kw, sign = 0.0, 1.0
                if "kvar" in load:
                    kvar = number(load["kvar"])
                else:
                    pf = number(load.get("pf"), 0.88 if cls == "load" else 1.0)
                    kvar = math.copysign(kw * math.tan(math.acos(min(abs(pf), 1.0))), pf)
                if cls != "load":
                    self.note("generator, PV system, and storage element(s) converted as constant power loads of opposite sign")
                s = complex(kw, kvar) * 1000 * sign
                model = int(number(load.get("model"), 1.0)) if cls == "load" else 1
                kinds = self._kinds(model, load)
                active = [x for x in nodes if x != 0] or list(range(1, n + 1))
                if delta:
                    if n == 1:
                        pair = "".join(LETTERS[x] for x in active[:2]) if len(active) >= 2 else LETTERS[active[0]] + LETTERS.get(active[0] % 3 + 1, "A")
                        pairs = [{"BA": "AB", "CB": "BC", "AC": "CA"}.get(pair, pair)]
                    else:
                        pairs = ["AB", "BC", "CA"][:n] if n == 3 else ["".join(LETTERS[x] for x in active[:2])]
                    keys = pairs
                else:
                    keys = [LETTERS[x] for x in active[:n] if x in LETTERS]
                if not keys:
                    raise DssError(f"{cls} '{name}' has no phases")
                each = s / len(keys)
                parts = {k: {kind: complex(each.real * fp, each.imag * fq) for kind, (fp, fq) in kinds.items()} for k in keys}
                self.feeder.load(name if cls == "load" else f"{cls}_{name}", bus, parts, delta)

    def _kinds(self, model:int, load:dict) -> dict[str,tuple[float,float]]:
        """Shares of the load's real and reactive power of each ZIP part"""
        if model == 2:
            return {"admittance": (1.0, 1.0)}
        if model == 5:
            return {"current": (1.0, 1.0)}
        if model == 8 and load.get("zipv"):
            z = numbers(load["zipv"])
            if len(z) >= 6:
                return {"admittance": (z[0], z[3]), "current": (z[1], z[4]), "power": (z[2], z[5])}
        if model != 1:
            self.note(f"load model(s) {model} converted as constant power")
        return {"power": (1.0, 1.0)}

    def convert(self) -> Feeder:
        """The feeder"""
        self.source()
        self.lines()
        self.transformers()
        self.capacitors()
        self.loads()
        if self.s.batch:
            self.note("BatchEdit command(s) not run", self.s.batch)
        for verb, count in sorted(self.s.skipped.items()):
            self.note(f"'{verb}' command(s) not run", count)
        return self.feeder

def script_to_feeder(script:Script) -> Feeder:
    """The feeder of an OpenDSS script

    Exceptions
    ----------
    - `DssError`: an element is not valid or refers to an undefined one
    """
    try:
        return _Convert(script).convert()
    except FeederError as err:
        raise DssError(str(err)) from err
