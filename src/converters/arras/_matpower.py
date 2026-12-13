# pylint: disable=line-too-long
"""@private MATPOWER case file reader and writer

`parse_m(text)` extracts the case data of a MATPOWER case file (`.m`)
without running it and returns a PYPOWER `ppc` dict of plain lists plus
notes on the data that was not converted; `dump_m(data, name)` writes a
PYPOWER `ppc` dict as a MATPOWER version 2 case file.
`converters.arras.matpower` calls both.

MATPOWER case files are MATLAB functions. Only literal assignments are
read:

  - fields of the returned struct (`mpc.baseMVA = 100;`,
    `mpc.bus = [ ... ];`, `mpc.bus_name = { ... };`), in version 2 files;
  - variables named after the returned values
    (`function [baseMVA, bus, gen, branch, areas, gencost] = case9`), in
    version 1 files.

Matrices hold numbers, `Inf`, `NaN`, and arithmetic of them (`-1/3`,
`2*pi`); rows end with `;` or a line break, values are separated by
spaces, tabs, or commas, and `...` continues a line. Other statements
(indexed assignments such as `mpc.gen(:, 9) = 100;`, function calls,
loops) are not evaluated; a note counts them.

Version 1 tables are converted as MATPOWER's `loadcase()` does: the
generator table gets the 11 columns after `Pmin` (`Pc1` ... `apf`) as
zeros, and the branch table gets `angmin = -360` and `angmax = 360`.
"""

import ast
import math
import operator
import re
from typing import Any

class CaseError(ValueError):
    """Raised for an unreadable MATPOWER case file"""

TABLES = ("bus", "gen", "branch", "gencost", "dcline")
"""Tables converted to `module pypower` objects"""

KNOWN = {"version", "baseMVA", "areas", "dclinecost"}
"""Other fields `converters.arras._pypower.from_ppc()` takes (and notes)"""

V1_OUTPUTS = ("baseMVA", "bus", "gen", "branch", "areas", "gencost")
"""Return values of a version 1 case function, in MATPOWER order"""

COLUMNS = {"bus": 13, "gen": 21, "branch": 13, "dcline": 17}
"""Columns of version 2 tables (gencost rows vary in length)"""

V1_COLUMNS = {"gen": 10, "branch": 11}
"""Columns of version 1 tables that differ from version 2"""

_NAMES = {"Inf": math.inf, "inf": math.inf, "NaN": math.nan, "nan": math.nan, "pi": math.pi}

_OPERATORS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
    ast.Div: operator.truediv, ast.Pow: operator.pow}

#
# MATLAB text -> statements
#
def _strip(text:str) -> str:
    """Text without comments, with `...` continuations joined, and with
    `%{ ... %}` block comments removed"""
    lines = []
    block = False
    pending = ""
    for line in text.splitlines():
        stripped = line.strip()
        if stripped == "%{":
            block = True
            continue
        if block:
            block = stripped != "%}"
            continue
        out = []
        quoted = False
        for n, char in enumerate(line):
            if char == "'":
                # a quote after a name, number, or closing bracket is a transpose
                prev = line[n-1] if n else " "
                if quoted or not (prev.isalnum() or prev in "_)]}.'"):
                    quoted = not quoted
            elif char == "%" and not quoted:
                break
            out.append(char)
        line = "".join(out).rstrip()
        if line.endswith("..."):
            pending += line[:-3] + " "
            continue
        lines.append(pending + line)
        pending = ""
    if pending:
        lines.append(pending)
    return "\n".join(lines)

_ASSIGN = re.compile(r"\s*(?:([A-Za-z]\w*)\.)?([A-Za-z]\w*)\s*=\s*")

def _close(text:str, pos:int) -> int:
    """Position after the bracket that closes the one at `pos`"""
    pairs = {"[": "]", "{": "}"}
    depth = []
    quoted = False
    for n in range(pos, len(text)):
        char = text[n]
        if char == "'":
            quoted = not quoted
        elif quoted:
            continue
        elif char in pairs:
            depth.append(pairs[char])
        elif depth and char == depth[-1]:
            depth.pop()
            if not depth:
                return n + 1
    raise CaseError(f"'{text[pos]}' at character {pos} is not closed")

def _statements(text:str) -> tuple[str|None,list[str],list[tuple[str|None,str,str]],int]:
    """The function's struct output name, its output names, the literal
    assignments `(struct, name, value text)` in file order, and the number
    of other statements"""
    text = _strip(text)
    header = re.search(r"^\s*function\s+(?:\[([^\]]*)\]|(\w+))\s*=\s*\w+", text, re.M)
    if header and header.group(1):
        outputs = re.split(r"[\s,]+", header.group(1).strip())
        struct = None
    else:
        outputs = []
        struct = header.group(2) if header else None
    pos = header.end() if header else 0
    assigns = []
    others = 0
    while pos < len(text):
        # skip separators
        while pos < len(text) and text[pos] in " \t\r\n;,":
            pos += 1
        if pos >= len(text):
            break
        match = _ASSIGN.match(text, pos)
        if match and text[match.end():match.end()+1] != "=":
            start = match.end()
            if start < len(text) and text[start] in "[{":
                end = _close(text, start)
                value = text[start:end]
            else:
                end = start
                while end < len(text) and text[end] not in ";\n":
                    end += 1
                value = text[start:end].strip()
            assigns.append((match.group(1), match.group(2), value))
            pos = end
            continue
        end = text.find("\n", pos)
        end = len(text) if end < 0 else end
        statement = text[pos:end].strip().rstrip(";")
        if statement not in ("end", "return") and statement:
            others += 1
        pos = end
    return struct, outputs, assigns, others

#
# values
#
def _eval(node:ast.AST) -> float:
    if isinstance(node, ast.Expression):
        return _eval(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) \
            and not isinstance(node.value, bool):
        return float(node.value)
    if isinstance(node, ast.Name) and node.id in _NAMES:
        return _NAMES[node.id]
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        value = _eval(node.operand)
        return -value if isinstance(node.op, ast.USub) else value
    if isinstance(node, ast.BinOp) and type(node.op) in _OPERATORS:
        return _OPERATORS[type(node.op)](_eval(node.left), _eval(node.right))
    raise CaseError("not a number")

def _number(token:str) -> float:
    """A MATLAB numeric literal or arithmetic of literals"""
    try:
        return float(token)
    except ValueError:
        pass
    try:
        return _eval(ast.parse(token.replace("^", "**"), mode="eval"))
    except (SyntaxError, CaseError, ZeroDivisionError, OverflowError) as err:
        raise CaseError(f"'{token}' is not a number") from err

def _matrix(text:str) -> list[list[float]]:
    """Rows of a numeric matrix literal `[ ... ]`"""
    body = text[1:-1]
    rows = []
    for line in re.split(r"[;\n]", body):
        # spaces around binary operators join their operands, as MATLAB
        # reads `1 - 2` as one value and `1 -2` as two
        line = re.sub(r"\s+([*/^])\s*|(?<=[\d.])\s+([+-])\s+", lambda m: (m.group(1) or m.group(2)), line)
        tokens = [x for x in re.split(r"[\s,]+", line.strip()) if x]
        if tokens:
            rows.append([_number(x) for x in tokens])
    return rows

def _cells(text:str) -> list[str]:
    """Strings of a cell array literal `{ ... }`"""
    return [x.replace("''", "'") for x in re.findall(r"'((?:[^']|'')*)'", text)]

def _scalar(text:str) -> Any:
    text = text.strip()
    if text.startswith("'") and text.endswith("'"):
        return text[1:-1].replace("''", "'")
    if text.startswith("\"") and text.endswith("\""):
        return text[1:-1]
    return _number(text)

#
# case
#
def parse_m(text:str) -> tuple[dict,list[str]]:
    """The PYPOWER case dict of a MATPOWER case file, and notes on what was
    not converted

    Returns
    -------
    - `dict`: `version` (`"2"`), `baseMVA`, `bus`, `gen`, `branch`, and,
      when present, `gencost`, `dcline`, `dclinecost`, `areas` (lists of
      rows of floats)
    - `list[str]`: notes

    Exceptions
    ----------
    - `CaseError`: a value cannot be read, or the case lacks `baseMVA`,
      `bus`, `gen`, or `branch`
    """
    # pylint: disable=too-many-branches,too-many-locals,too-many-statements
    struct, outputs, assigns, others = _statements(text)
    data:dict[str,Any] = {}
    notes = []
    skipped = []
    if struct is None and not outputs:
        # a script: the first struct assigned to, else plain variables
        struct = next((owner for owner, _, _ in assigns if owner is not None), None)
        if struct is None:
            outputs = list(V1_OUTPUTS)
    for owner, name, value in assigns:
        wanted = owner == struct if struct is not None else owner is None and name in outputs
        if not wanted:
            skipped.append(f"{owner}.{name}" if owner else name)
            continue
        try:
            if value.startswith("["):
                data[name] = _matrix(value)
            elif value.startswith("{"):
                data[name] = _cells(value)
            else:
                data[name] = _scalar(value)
        except CaseError as err:
            raise CaseError(f"{name}: {err}") from err
    if struct is None and outputs:
        # version 1: the outputs in MATPOWER order
        data.setdefault("version", "1")
    version = data.get("version", "2" if struct is not None else "1")
    version = str(int(version)) if isinstance(version, float) and version.is_integer() else str(version)
    for key in ("baseMVA", "bus", "gen", "branch"):
        if key not in data:
            raise CaseError(f"case has no '{key}'")
    if isinstance(data["baseMVA"], list):
        data["baseMVA"] = data["baseMVA"][0][0] if data["baseMVA"] and data["baseMVA"][0] else 100.0
    if version == "1":
        notes.append("version 1 case converted to version 2")
    elif version != "2":
        raise CaseError(f"case version '{version}' is not supported (use 1 or 2)")
    # MATPOWER's loadcase(): generator columns after Pmin default to 0, and
    # branch angle limits to -360 and 360 degrees
    minimum = {"bus": COLUMNS["bus"], "gen": V1_COLUMNS["gen"], "branch": V1_COLUMNS["branch"],
        "dcline": COLUMNS["dcline"]}
    for table, width in COLUMNS.items():
        if table not in data:
            continue
        if not isinstance(data[table], list) or any(not isinstance(row, list) for row in data[table]):
            raise CaseError(f"'{table}' is not a numeric matrix")
        rows = []
        for n, row in enumerate(data[table]):
            if len(row) < minimum[table]:
                raise CaseError(f"{table} row {n+1} has {len(row)} columns (expected {width})")
            if table == "branch" and len(row) < width:
                row = row[:V1_COLUMNS["branch"]] + [-360.0, 360.0]
            rows.append(row[:width] + [0.0] * (width - len(row)))
        data[table] = rows
    extra = sorted(k for k in data if k not in TABLES and k not in KNOWN)
    for key in extra:
        value = data.pop(key)
        size = f"{len(value)} values" if isinstance(value, list) else repr(value)
        notes.append(f"'{key}' ({size}) not added: module pypower has no property for it")
    if skipped:
        notes.append(f"{len(skipped)} assignment(s) to other variables not read ({', '.join(skipped[:5])}{' ...' if len(skipped) > 5 else ''})")
    if others:
        notes.append(f"{others} statement(s) not evaluated (only literal assignments are read)")
    data["version"] = "2"
    data["baseMVA"] = float(data["baseMVA"])
    return data, notes

def _fmt(value:float) -> str:
    if isinstance(value, float):
        if math.isnan(value):
            return "NaN"
        if math.isinf(value):
            return "Inf" if value > 0 else "-Inf"
        if value.is_integer() and abs(value) < 1e15:
            return str(int(value))
    return repr(value) if isinstance(value, float) else str(value)

HEADERS = {
    "bus": "bus_i\ttype\tPd\tQd\tGs\tBs\tarea\tVm\tVa\tbaseKV\tzone\tVmax\tVmin",
    "gen": "bus\tPg\tQg\tQmax\tQmin\tVg\tmBase\tstatus\tPmax\tPmin\tPc1\tPc2\tQc1min\tQc1max\tQc2min\tQc2max\tramp_agc\tramp_10\tramp_30\tramp_q\tapf",
    "branch": "fbus\ttbus\tr\tx\tb\trateA\trateB\trateC\tratio\tangle\tstatus\tangmin\tangmax",
    "gencost": "1\tstartup\tshutdown\tn\tx1\ty1\t...\txn\tyn\n%\t2\tstartup\tshutdown\tn\tc(n-1)\t...\tc0",
    "dcline": "fbus\ttbus\tstatus\tPf\tPt\tQf\tQt\tVf\tVt\tPmin\tPmax\tQminF\tQmaxF\tQminT\tQmaxT\tloss0\tloss1",
}
"""Column comments of the tables, as MATPOWER's `savecase()` writes them"""

TITLES = {"bus": "bus data", "gen": "generator data", "branch": "branch data",
    "gencost": "generator cost data", "dcline": "DC line data"}

def dump_m(data:dict, name:str) -> str:
    """A MATPOWER version 2 case file of a PYPOWER case dict"""
    out = [f"function mpc = {name}",
        f"%{name.upper()}  MATPOWER case (written by converters.arras.matpower)",
        "", "%% MATPOWER Case Format : Version 2", "mpc.version = '2';", "",
        "%%-----  Power Flow Data  -----%%", "%% system MVA base",
        f"mpc.baseMVA = {_fmt(float(data['baseMVA']))};"]
    for table in TABLES:
        if not data.get(table):
            continue
        if table == "gencost":
            out += ["", "%%-----  OPF Data  -----%%"]
        out += ["", f"%% {TITLES[table]}", f"%\t{HEADERS[table]}", f"mpc.{table} = ["]
        out += ["\t" + "\t".join(_fmt(float(v)) for v in row) + ";" for row in data[table]]
        out.append("];")
    return "\n".join(out) + "\n"
