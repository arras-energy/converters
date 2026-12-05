# pylint: disable=line-too-long,too-many-lines
# (the code tables in the docstring are kept one row per line)
"""@private EDD DEW/ISM model reader

`read_components(path)` reads the component records of an EDD DEW
(Distributed Engineering Workstation) model file (`.dew`), the text form
of a DEW Integrated System Model (ISM). `read_database(path)` reads the
DEW equipment database that the model refers to, exported as an Excel
workbook with one sheet per table. `build(components, database)`
converts them into the property dicts of `module powerflow` objects and
notes on the data that was not converted. `converters.arras.dew.read()`
calls all three; DEW is an input format only.

No DEW model or database layout is published by EDD. The record fields
and database columns below are those that NREL DiTTo's DEW reader
(`ditto/readers/dew/read.py`, written for DEW 10.62.0) reads, and its
equipment database (`ditto/readers/dew/DataBase/DataBase.xlsx`); their
units were worked out from the IEEE test feeder equipment in that
database. No model written by DEW was available to check them.

Model file
----------

A component is a `$CMP` record followed by records whose tag starts with
`$CMP` (`$CMPNAM`, `$CMPCHN`, ...), up to `$CMP_NEWDATA1` or the next
`$CMP` record. Fields are separated by commas and may be quoted with `"`;
other lines are ignored. Field numbers count the tag as field 0.

| Record | Field | Content |
| ------ | ----- | ------- |
| `$CMP` | 1 | component id |
| | 5 | component type (`ICMP` of the equipment tables): 22 regulator, 115 load, 8 and 100 fuse, 4, 5, 6, 7, 53, 58, 76, 120, 141, 216, 221, 222, 226, 238, 246 switch, 35-41 overhead line, 43-46 underground line |
| | 6 | equipment row (`IPTROW`) |
| | 7 | phases: 1 A, 2 B, 3 AB, 4 C, 5 AC, 6 BC, 7 ABC |
| | 13, 14 | X and Y coordinates |
| | 18 | component class: 513 node, 1032 substation, 16 transformer (and regulator), 32 and 40 capacitor, 1, 2, 6, 65, 129, 258 line, switch, and fuse |
| | 32 | id of the component that feeds it (field 34 when field 32 is not a component) |
| `$CMPNAM` | 1 | name |
| `$CMPSERIALNUM` | 1 | serial number |
| `$CMPCHN` (lines) | 4 | spacing row (`PTLINESPC`) |
| | 5, 6 | phase and neutral conductor rows (`PTLINECOND` overhead, `PTCABCOND` underground; -1 none) |
| | 9, 10, 11 | phase on spacing positions 1, 2, 3: 0 A, 1 B, 2 C (other values: none) |
| | 13 | length, kft |
| `$CMPCHN` (loads) | 17 | 1 delta, else wye |
| | 21-26 | kW and kVAR of phases A, B, C |
| `$CMPCTR` (regulators) | 7, 8, 9 | tap positions of phases A, B, C |
| | 17, 18 | band center and band width, V on the PT secondary |
| | 19, 20 | line drop compensator R and X, V |
| `$CMPADDPT` | 1 | 49 PT, 48 CT |
| | 2 | instrument transformer row (`PTINST`) of a CT |
| | 7 | ratio |
| `$CMPOPER` | 5 | 1 open (switch) or blown (fuse), 0 closed |

Equipment database
------------------

Sheets are tables, their first row the column names. Rows are found by
their `IPTROW` column where the table has one, else by their position
(the first data row is 0).

| Table | Columns read |
| ----- | ------------ |
| `PTSUB` | `DPHABKV` line to line kV, `DPHAANGDG`, `DPHBANGDG`, `DPHCANGDG` angles |
| `PTXFRM` | `DNOMKVA`, `DPRIKV` and `DSECKV` winding kV (line to neutral for wye, line to line for delta windings), `IXFRMCON` connection, `DISAT0A` impedance % and `DVSAT0PC` its angle (degrees), `SNUMSTEPS` regulator taps each way, `DSTEPSIZEFR` regulator step (fraction) |
| `APIXFRMCONIDX` | `STNAM` connection (`Delta : Y Grd`, `Grd_Ph : Grd_Ph`, ...), `SNUMPH` |
| `PTINST` | `DSECDRATA` CT secondary rating, A |
| `PTCAP` | `DRATKVAR` bank kVAR, `SCON` 0 single phase, 1 and 3 wye, 2 delta, `IVLEV` voltage level |
| `APILEVIDX` | `DVARLEV` line to line kV of a voltage level |
| `PTSWT` | `DCURTRATA` rating, A |
| `PTLINESPC` | `SOVERHEAD` 0 overhead, `TMUTSPC` 0 and 1: conductor positions `DXPH1ORR1`, `DYPH1ORX1`, `DXPH2ORR0`, `DYPH2ORX0`, `DXPH3ORY0`, `DYPH3ORY1`, `DXNEU`, `DYNEU` (ft), 2: the same columns hold R1, X1, R0, X0 (ohm/kft), Y0, Y1 (uS/kft) |
| `PTLINECOND` | `DROHMPRLUL` ohm/kft, `DGMRSUL` GMR in, `DRADCONDSUL` radius in, `DRATAMBTEMP0A` rating A |
| `PTCABCOND` | `TCONCENTNEU` 1 concentric neutral, `DROHMPRLUL`, `DGMRSUL`, `DRADCONDSUL`, `DDIANEUSTRNDSUL` outer diameter in, `DNEUSTRNDGMRSUL` strand GMR in, `DRADSTRNDSUL` strand radius in, `DNEUSTRNDROHM` strand ohm/kft, `SNUMNEUSTRND` strands, `IINSUL` insulation, `DRATA0` rating A |
| `PTINSULIDX` | `DRELATIVEPERMIT` |

Conversion
----------

- Nodes become `node` objects named `node_NAME`. The node that a series
  component (line, switch, fuse, transformer, regulator) feeds is its
  `to` node, and the node it is fed from (through other series
  components, when there are any) its `from` node; a series component
  that feeds no node gets an added node named after it. A node fed by a
  node, or a second node fed by the same component, is the same node.
- A substation becomes the `SWING` node it feeds, at its `PTSUB`
  voltage and angles; nominal voltages are carried from it through the
  transformers (the ratio of their rated line to line voltages).
- Overhead lines become `overhead_line` objects with a
  `line_configuration` of their phase and neutral conductors
  (`overhead_line_conductor`) and a `line_spacing` from the positions of
  the spacing (distances between conductors, and heights above earth).
  Underground lines of concentric neutral cables become
  `underground_line` objects with `underground_line_conductor` cables
  and without phase `N` (the concentric neutrals are the neutral).
  A line whose spacing gives sequence impedances (`TMUTSPC` 2) gets a
  `line_configuration` in matrix form: self `(2 Z1 + Z0)/3`, mutual
  `(Z0 - Z1)/3`, and the same for the susceptances.
- Transformers become `transformer` objects with a
  `transformer_configuration` of the equipment row (rating, rated line
  to line voltages, impedance); single phase connections are
  `SINGLE_PHASE`.
- Regulators become `regulator` objects whose `regulator_configuration`
  holds the tap positions of the model with `Control MANUAL` and `Type A`,
  as `converters.arras.cyme` does; band center and width are scaled by
  the PT ratio, and the CT rating is the `PTINST` secondary rating times
  the CT ratio.
- Switches and fuses become `switch` and `fuse` objects, open (blown)
  when `$CMPOPER` says so.
- Capacitors become `capacitor` objects (`control MANUAL`) under the node
  that feeds them: a three phase bank (`SCON` 1, 2, 3) has its kVAR
  shared among its phases, a single phase unit (`SCON` 0) has its kVAR on
  each phase; wye banks have the line to neutral voltage of their level,
  delta banks the line to line voltage.
- Loads become `load` objects under the node that feeds them, with the
  constant power of each phase; the power of phase A, B, C of a delta
  load is that of the branch AB, BC, CA (`constant_power_AB`, ...).

What the reader does not convert is listed in the notes: other component
types, tape shielded cables given by their conductors, regulator
controls, capacitor controls, coordinates, and so on.
"""

import csv
import math
import cmath
from typing import Any

# the same object names, number formats, and constants as the CYME reader
from converters.arras._cyme import _name, _float, _int, _fmt, _complex, _count, FREQUENCY, SMALL_IMPEDANCE

class DewError(Exception):
    """A DEW model or database cannot be read or is not valid"""

NODE = 513
SUBSTATION = 1032
TRANSFORMER = 16
CAPACITORS = {32, 40}
LINE_CLASSES = {1, 2, 6, 65, 129, 258}
REGULATOR = 22
LOAD = 115
FUSES = {8, 100}
SWITCHES = {4, 5, 6, 7, 53, 58, 76, 120, 141, 216, 221, 222, 226, 238, 246}
OVERHEAD = set(range(35, 42))
UNDERGROUND = set(range(43, 47))

PHASES = {1: "A", 2: "B", 3: "AB", 4: "C", 5: "AC", 6: "BC", 7: "ABC"}
"""`$CMP` field 7 -> phases"""

DELTA = {"A": "AB", "B": "BC", "C": "CA"}
"""Phase of a delta load -> its branch"""

KFT_PER_MILE = 5.28

TABLES = ["PTSUB", "PTXFRM", "APIXFRMCONIDX", "PTINST", "PTCAP", "APILEVIDX",
    "PTSWT", "PTLINESPC", "PTLINECOND", "PTCABCOND", "PTINSULIDX"]
"""Tables of the equipment database that are read"""

#
# Model file
#
def read_components(path:str) -> list[dict[str,Any]]:
    """Read the components of a DEW model file

    Returns
    -------
    - `list[dict]`: one dict per `$CMP` record: `fields` (the `$CMP`
      fields, the tag first), and the fields of its other records by tag
      (a list of field lists each)

    Exceptions
    ----------
    - `DewError`: the file cannot be read, or has no `$CMP` record
    """
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            lines = fh.readlines()
    except OSError as err:
        raise DewError(f"unable to read '{path}' ({err})") from err
    components: list[dict[str,Any]] = []
    current = None
    for number, line in enumerate(lines, 1):
        text = line.strip()
        if not text.startswith("$CMP"):
            continue
        fields = [x.strip() for x in next(csv.reader([text], skipinitialspace=True))]
        tag = fields[0]
        if tag == "$CMP":
            if len(fields) < 33:
                raise DewError(f"{path}:{number}: $CMP record has {len(fields)} fields, fewer than 33")
            current = {"fields": fields, "line": number}
            components.append(current)
        elif tag == "$CMP_NEWDATA1":
            current = None
        elif current is not None:
            current.setdefault(tag, []).append(fields)
    if not components:
        raise DewError(f"'{path}' is not a DEW model (it has no $CMP record)")
    return components

#
# Database
#
def read_database(path:str) -> dict[str,list[dict[str,Any]]]:
    """Read the tables of a DEW equipment database workbook (`TABLES`)

    Tables that are not in the workbook are empty lists.

    Exceptions
    ----------
    - `DewError`: `openpyxl` is not installed, or the file is not a
      workbook or has none of the tables
    """
    try:
        import openpyxl # pylint: disable=import-outside-toplevel
    except ImportError as err:
        raise DewError("reading DEW databases needs the 'openpyxl' package (pip install openpyxl)") from err
    try:
        book = openpyxl.load_workbook(path, read_only=True, data_only=True)
    except Exception as err: # pylint: disable=broad-exception-caught
        # openpyxl raises assorted errors on files that are not workbooks
        raise DewError(f"'{path}' is not an Excel workbook ({type(err).__name__}: {err})") from err
    try:
        sheets = {name.upper(): name for name in book.sheetnames}
        if not any(name in sheets for name in TABLES):
            raise DewError(f"'{path}' is not a DEW equipment database (it has none of the sheets {', '.join(TABLES)})")
        tables = {}
        for name in TABLES:
            rows = list(book[sheets[name]].iter_rows(values_only=True)) if name in sheets else []
            if not rows:
                tables[name] = []
                continue
            keys = [str(x).strip() if x is not None else "" for x in rows[0]]
            tables[name] = [dict(zip(keys, row)) for row in rows[1:] if any(x is not None for x in row)]
    finally:
        book.close()
    return tables

#
# Helpers
#
def _field(fields:list[str], k:int) -> str:
    return fields[k] if k < len(fields) else ""

class _Component:
    """One `$CMP` record and its other records"""
    # pylint: disable=too-few-public-methods,too-many-instance-attributes

    def __init__(self, record:dict[str,Any]):
        self.f = record["fields"]
        self.records = record
        self.ident = self.f[1]
        self.ctype = _int(_field(self.f, 5), -1)
        self.row = _int(_field(self.f, 6), -1)
        self.cclass = _int(_field(self.f, 18), -1)
        code = _int(_field(self.f, 7))
        self.phases = PHASES.get(code, "")
        self.label = next((r[1] for tag in ("$CMPNAM", "$CMPSERIALNUM") for r in record.get(tag, [])
            if len(r) > 1 and r[1]), self.ident)
        self.line = record["line"]

    def record(self, tag:str, first:str|None=None) -> list[str]:
        """The first record with a tag (and field 1 equal to `first`), or `[]`"""
        for fields in self.records.get(tag, []):
            if first is None or _field(fields, 1) == first:
                return fields
        return []

    @property
    def kind(self) -> str: # pylint: disable=too-many-return-statements
        """Kind of component (`node`, `overhead_line`, ..., `other`)"""
        if self.cclass == NODE:
            return "node"
        if self.cclass == SUBSTATION:
            return "substation"
        if self.ctype == LOAD:
            return "load"
        if self.cclass == TRANSFORMER:
            return "regulator" if self.ctype == REGULATOR else "transformer"
        if self.cclass in CAPACITORS:
            return "capacitor"
        if self.cclass in LINE_CLASSES:
            if self.ctype in FUSES:
                return "fuse"
            if self.ctype in SWITCHES:
                return "switch"
            if self.ctype in OVERHEAD:
                return "overhead_line"
            if self.ctype in UNDERGROUND:
                return "underground_line"
        return "other"

SERIES = {"transformer", "regulator", "fuse", "switch", "overhead_line", "underground_line"}

class _Builder:
    """Conversion state of one model (one method per DEW component kind)"""
    # pylint: disable=too-many-instance-attributes,missing-function-docstring,too-many-locals,too-many-branches
    # pylint: disable=too-many-public-methods,too-many-arguments,too-many-positional-arguments

    def __init__(self, components:list[dict], database:dict[str,list[dict]]):
        self.db = {name: database.get(name) or [] for name in TABLES}
        self.comps = [_Component(x) for x in components]
        self.by_id: dict[str,_Component] = {}
        for comp in self.comps:
            if comp.ident in self.by_id:
                raise DewError(f"line {comp.line}: component id {comp.ident} is also on line {self.by_id[comp.ident].line}")
            self.by_id[comp.ident] = comp
        self.objects: dict[str,dict] = {}
        self.links: list[dict] = []
        self.children: list[dict] = []
        self.notes: list[str] = []
        self.skipped: dict[str,int] = {}
        self.parent_point: dict[str,str] = {}

    def note(self, text:str) -> None:
        if text not in self.notes:
            self.notes.append(text)

    def add(self, oclass:str, name:str, values:dict) -> str:
        if name in self.objects:
            raise DewError(f"two objects are named '{name}'")
        self.objects[name] = {"class": f"powerflow.{oclass}", "name": name, **values}
        return name

    def equipment(self, table:str, row:int, comp:_Component|None=None) -> dict[str,Any]:
        """A row of a database table, by `IPTROW` or position"""
        rows = self.db[table]
        if rows and "IPTROW" in rows[0]:
            for item in rows:
                if _int(item.get("IPTROW"), -1) == row:
                    return item
        elif 0 <= row < len(rows):
            return rows[row]
        where = f"component {comp.ident} (line {comp.line}) refers to " if comp else ""
        raise DewError(f"{where}row {row} of {table}, which is not in the database")

    #
    # Topology
    #
    def feeder(self, comp:_Component) -> _Component|None:
        """The component that feeds a component"""
        for k in (32, 34):
            ident = _field(comp.f, k)
            if ident and ident != comp.ident and ident in self.by_id:
                return self.by_id[ident]
        return None

    def build(self) -> tuple[list[dict],list[str]]:
        # pylint: disable=too-many-statements
        kinds = {comp.ident: comp.kind for comp in self.comps}
        feeds = {comp.ident: self.feeder(comp) for comp in self.comps}
        fed: dict[str,list[_Component]] = {}
        for comp in self.comps:
            if feeds[comp.ident] is not None:
                fed.setdefault(feeds[comp.ident].ident, []).append(comp)

        # electrical points: the node of each node, and the node that each
        # series component and substation feeds
        parent: dict[str,str] = {}
        def find(x:str) -> str:
            while parent.setdefault(x, x) != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x
        def union(keep:str, other:str) -> None:
            a, b = find(keep), find(other)
            if a != b:
                parent[b] = a
        down: dict[str,str] = {}
        merged = 0
        for comp in self.comps:
            kind = kinds[comp.ident]
            if kind == "node":
                down[comp.ident] = find(_name("node", comp.label))
            elif kind in SERIES or kind == "substation":
                nodes = [x for x in fed.get(comp.ident, []) if kinds[x.ident] == "node"]
                down[comp.ident] = find(_name("node", nodes[0].label) if nodes else _name("node", comp.label))
        for comp in self.comps:
            kind = kinds[comp.ident]
            source = feeds[comp.ident]
            if kind == "node" and source is not None:
                skind = kinds[source.ident]
                if skind == "node":
                    union(down[source.ident], down[comp.ident])
                    merged += 1
                elif comp.ident in down and source.ident in down and find(down[source.ident]) != find(down[comp.ident]):
                    union(down[source.ident], down[comp.ident])
                    merged += 1
        if merged:
            self.note(f"{merged} node(s) fed by a node, or by a component that feeds another node, are one node with it")

        def point(comp:_Component|None) -> str|None:
            """The point a component feeds, for the components it feeds"""
            while comp is not None and comp.ident not in down:
                comp = feeds[comp.ident]
            return None if comp is None else find(down[comp.ident])

        # substations
        swing: dict[str,_Component] = {}
        for comp in self.comps:
            if kinds[comp.ident] == "substation":
                swing[find(down[comp.ident])] = comp
        if not swing:
            raise DewError("the model has no substation (component class 1032)")

        # components
        for comp in self.comps:
            kind = kinds[comp.ident]
            if kind in ("node", "substation"):
                continue
            if kind in SERIES:
                a = point(feeds[comp.ident])
                if a is None:
                    raise DewError(f"{kind.replace('_', ' ')} {comp.label} (line {comp.line}) is not fed by a node or a substation")
                getattr(self, kind)(comp, a, find(down[comp.ident]))
            elif kind in ("load", "capacitor"):
                node = point(feeds[comp.ident])
                if node is None:
                    raise DewError(f"{kind} {comp.label} (line {comp.line}) is not fed by a node")
                getattr(self, kind)(comp, node)
            else:
                self.skipped[f"class {comp.cclass} type {comp.ctype}"] = self.skipped.get(f"class {comp.cclass} type {comp.ctype}", 0) + 1
                if any(kinds[x.ident] != "other" for x in fed.get(comp.ident, [])):
                    raise DewError(f"component {comp.label} (line {comp.line}, class {comp.cclass}, type {comp.ctype}) is not converted and feeds other components")
        if self.skipped:
            self.note(f"DEW components not converted: {_count(self.skipped)}")
        if any(_field(c.f, 13) not in ("", "0") or _field(c.f, 14) not in ("", "0") for c in self.comps):
            self.note("coordinates are not converted")
        for link in self.links:
            for end in ("from", "to"):
                link[end] = find(link[end])
        for child in self.children:
            child["parent"] = find(child["parent"])

        # nominal voltages, from the substations through the transformers
        nominal: dict[str,float] = {}
        graph: dict[str,list[tuple[str,float]]] = {}
        for link in self.links:
            ratio = link.pop("_ratio", 1.0)
            graph.setdefault(link["from"], []).append((link["to"], ratio))
            graph.setdefault(link["to"], []).append((link["from"], 1/ratio))
        settings = {}
        for name, comp in swing.items():
            row = self.equipment("PTSUB", comp.row, comp)
            kv = _float(row.get("DPHABKV"))
            if kv <= 0:
                raise DewError(f"substation {comp.label} (line {comp.line}): PTSUB row {comp.row} has no voltage")
            nominal[name] = kv * 1000 / math.sqrt(3)
            settings[name] = [_float(row.get(f"DPH{x}ANGDG"), default) for x, default in (("A", 0.0), ("B", -120.0), ("C", 120.0))]
        queue = list(swing)
        while queue:
            nxt = []
            for node in queue:
                for other, ratio in graph.get(node, []):
                    if other not in nominal:
                        nominal[other] = nominal[node] * ratio
                        nxt.append(other)
            queue = nxt
        names = sorted({*graph, *swing, *(c["parent"] for c in self.children)}, key=lambda x: (x not in nominal, x))
        isolated = [x for x in names if x not in nominal]
        if isolated:
            raise DewError(f"{len(isolated)} node(s) are not connected to a substation: {', '.join(isolated[:5])}")

        # node phases: those of the links and children that reach them
        phases: dict[str,str] = {}
        for link in self.links:
            for end in ("from", "to"):
                phases[link[end]] = phases.get(link[end], "") + link["phases"]
        for child in self.children:
            phases[child["parent"]] = phases.get(child["parent"], "") + child["phases"]
        for name in names:
            have = phases.get(name, "")
            values = {"phases": "".join(x for x in "ABCN" if x in have) or "ABCN",
                "nominal_voltage": f"{_fmt(nominal[name])} V"}
            if name in swing:
                values["bustype"] = "SWING"
                angles = settings[name]
                if any(abs(a - d) > 1e-9 for a, d in zip(angles, (0.0, -120.0, 120.0))):
                    for x, angle in zip("ABC", angles):
                        if x in values["phases"]:
                            values[f"voltage_{x}"] = f"{_complex(cmath.rect(nominal[name], math.radians(angle)))} V"
            self.objects[name] = {"class": "powerflow.node", "name": name, **values}
        for link in self.links:
            if link["name"] in self.objects:
                raise DewError(f"two objects are named '{link['name']}'")
            self.objects[link["name"]] = link
        for child in self.children:
            if child["name"] in self.objects:
                raise DewError(f"two objects are named '{child['name']}'")
            child.setdefault("nominal_voltage", f"{_fmt(nominal[child['parent']])} V")
            if child["class"] == "powerflow.capacitor":
                child.setdefault("cap_nominal_voltage", child["nominal_voltage"])
            self.objects[child["name"]] = child
        # nodes first, then configurations, links, and children
        rank = {"powerflow.node": 0, "powerflow.load": 3, "powerflow.capacitor": 3}
        objects = sorted(self.objects.values(), key=lambda x: rank.get(x["class"], 2 if x.get("from") else 1))
        return objects, self.notes

    def link(self, oclass:str, name:str, a:str, b:str, phases:str, values:dict, ratio:float=1.0) -> None:
        if a == b:
            raise DewError(f"{oclass.replace('_', ' ')} '{name}' joins node '{a}' to itself")
        self.links.append({"class": f"powerflow.{oclass}", "name": name, "from": a, "to": b,
            "phases": phases, **values, "_ratio": ratio})

    def need_phases(self, comp:_Component) -> str:
        if not comp.phases:
            raise DewError(f"component {comp.label} (line {comp.line}) has phase code {_field(comp.f, 7)}, which is not 1 to 7")
        return comp.phases

    #
    # Lines
    #
    def overhead_line(self, comp:_Component, a:str, b:str) -> None:
        self.line(comp, a, b, "overhead_line")

    def underground_line(self, comp:_Component, a:str, b:str) -> None:
        self.line(comp, a, b, "underground_line")

    def line(self, comp:_Component, a:str, b:str, oclass:str) -> None:
        chn = comp.record("$CMPCHN")
        if not chn:
            raise DewError(f"line {comp.label} (line {comp.line}) has no $CMPCHN record")
        length = _float(_field(chn, 13)) * 1000
        spacing_row = _int(_field(chn, 4), -1)
        spc = self.equipment("PTLINESPC", spacing_row, comp)
        positions = "".join({0: "A", 1: "B", 2: "C"}.get(_int(_field(chn, k), -1), "") for k in (9, 10, 11))
        phases = self.need_phases(comp)
        if not positions:
            positions = phases
        elif sorted(positions) != sorted(phases):
            self.note("lines whose spacing positions do not give their phases have their phases on the positions in the order A, B, C")
            positions = phases
        name = _name(oclass, comp.label)
        neutral = "N"
        if _int(spc.get("TMUTSPC")) == 2:
            config = self.sequence_configuration(spacing_row, spc, phases)
        else:
            phase_row, neutral_row = _int(_field(chn, 5), -1), _int(_field(chn, 6), -1)
            if oclass == "overhead_line":
                config = self.overhead_configuration(comp, spacing_row, spc, positions, phase_row, neutral_row)
            else:
                cable = self.equipment("PTCABCOND", phase_row, comp)
                if _int(cable.get("TCONCENTNEU")) != 1:
                    self.note("underground lines of cables without concentric neutrals (TCONCENTNEU not 1) given by their conductors are replaced by closed switches")
                    self.link("switch", _name("switch", comp.label), a, b, phases + "N", {"status": "CLOSED"})
                    return
                config = self.underground_configuration(comp, spacing_row, spc, positions, phase_row)
                if neutral_row >= 0:
                    self.note("separate neutrals of underground lines of concentric neutral cables are not converted")
                # the concentric neutrals are the neutral: the line has no phase N
                neutral = ""
        if length <= 0:
            raise DewError(f"line {comp.label} (line {comp.line}) has length {_field(chn, 13)} kft")
        self.link(oclass, name, a, b, phases + neutral, {"length": f"{_fmt(length)} ft", "configuration": config})

    def positions(self, spc:dict, positions:str, neutral:bool) -> dict[str,tuple[float,float]]:
        """Conductor coordinates (ft) by phase"""
        cols = [("DXPH1ORR1", "DYPH1ORX1"), ("DXPH2ORR0", "DYPH2ORX0"), ("DXPH3ORY0", "DYPH3ORY1")]
        where = {x: (_float(spc.get(cols[k][0])), _float(spc.get(cols[k][1]))) for k, x in enumerate(positions)}
        if neutral:
            where["N"] = (_float(spc.get("DXNEU")), _float(spc.get("DYNEU")))
        return where

    def spacing(self, row:int, spc:dict, positions:str, neutral:bool, heights:bool) -> str:
        name = _name("line_spacing", f"{row}_{positions}{'N' if neutral else ''}")
        if name not in self.objects:
            where = self.positions(spc, positions, neutral)
            values = {}
            for x, y in ("AB", "BC", "AC", "AN", "BN", "CN"):
                if x in where and y in where:
                    distance = math.dist(where[x], where[y])
                    if distance <= 0:
                        raise DewError(f"PTLINESPC row {row} puts conductors {x} and {y} at the same position")
                    values[f"distance_{x}{y}"] = f"{_fmt(distance)} ft"
            if heights:
                for x, (_, y) in where.items():
                    if y > 0:
                        values[f"distance_{x}E"] = f"{_fmt(y)} ft"
            self.add("line_spacing", name, values)
        return name

    def overhead_conductor(self, comp:_Component, row:int) -> str:
        name = _name("overhead_line_conductor", row)
        if name not in self.objects:
            eq = self.equipment("PTLINECOND", row, comp)
            values = {"geometric_mean_radius": f"{_fmt(_float(eq.get('DGMRSUL')) / 12)} ft",
                "resistance": f"{_fmt(_float(eq.get('DROHMPRLUL')) * KFT_PER_MILE)} Ohm/mile",
                "diameter": f"{_fmt(2 * _float(eq.get('DRADCONDSUL')))} in"}
            if _float(eq.get("DRATAMBTEMP0A")) > 0:
                values["rating.summer.continuous"] = f"{_fmt(_float(eq.get('DRATAMBTEMP0A')))} A"
            self.add("overhead_line_conductor", name, values)
        return name

    def overhead_configuration(self, comp:_Component, spacing_row:int, spc:dict, positions:str, phase_row:int, neutral_row:int) -> str:
        neutral = neutral_row >= 0
        name = _name("line_configuration", f"OH_{spacing_row}_{positions}_{phase_row}" + (f"_{neutral_row}" if neutral else ""))
        if name not in self.objects:
            spacing = self.spacing(spacing_row, spc, positions, neutral, _int(spc.get("SOVERHEAD")) == 0)
            values = {f"conductor_{x}": self.overhead_conductor(comp, phase_row) for x in sorted(positions)}
            if neutral:
                values["conductor_N"] = self.overhead_conductor(comp, neutral_row)
            values["spacing"] = spacing
            self.add("line_configuration", name, values)
        return name

    def underground_conductor(self, comp:_Component, row:int) -> str:
        name = _name("underground_line_conductor", row)
        if name not in self.objects:
            eq = self.equipment("PTCABCOND", row, comp)
            values = {"outer_diameter": f"{_fmt(_float(eq.get('DDIANEUSTRNDSUL')))} in",
                "conductor_gmr": f"{_fmt(_float(eq.get('DGMRSUL')) / 12)} ft",
                "conductor_diameter": f"{_fmt(2 * _float(eq.get('DRADCONDSUL')))} in",
                "conductor_resistance": f"{_fmt(_float(eq.get('DROHMPRLUL')) * KFT_PER_MILE)} Ohm/mile",
                "neutral_gmr": f"{_fmt(_float(eq.get('DNEUSTRNDGMRSUL')) / 12)} ft",
                "neutral_diameter": f"{_fmt(2 * _float(eq.get('DRADSTRNDSUL')))} in",
                "neutral_resistance": f"{_fmt(_float(eq.get('DNEUSTRNDROHM')) * KFT_PER_MILE)} Ohm/mile",
                "neutral_strands": str(_int(eq.get("SNUMNEUSTRND")))}
            insulation = _int(eq.get("IINSUL"), -1)
            if insulation >= 0:
                permittivity = _float(self.equipment("PTINSULIDX", insulation, comp).get("DRELATIVEPERMIT"))
                if permittivity > 0:
                    values["insulation_relative_permitivitty"] = f"{_fmt(permittivity)} unit"
            if _float(eq.get("DRATA0")) > 0:
                values["rating.summer.continuous"] = f"{_fmt(_float(eq.get('DRATA0')))} A"
            self.add("underground_line_conductor", name, values)
        return name

    def underground_configuration(self, comp:_Component, spacing_row:int, spc:dict, positions:str, phase_row:int) -> str:
        name = _name("line_configuration", f"UG_{spacing_row}_{positions}_{phase_row}")
        if name not in self.objects:
            values = {f"conductor_{x}": self.underground_conductor(comp, phase_row) for x in sorted(positions)}
            if len(positions) > 1:
                values["spacing"] = self.spacing(spacing_row, spc, positions, False, False)
            self.add("line_configuration", name, values)
        return name

    def sequence_configuration(self, row:int, spc:dict, phases:str) -> str:
        """`line_configuration` in matrix form from the sequence values of a spacing"""
        name = _name("line_configuration", f"SEQ_{row}_{phases}")
        if name not in self.objects:
            z1 = complex(_float(spc.get("DXPH1ORR1")), _float(spc.get("DYPH1ORX1")))
            z0 = complex(_float(spc.get("DXPH2ORR0")), _float(spc.get("DYPH2ORX0")))
            b0, b1 = _float(spc.get("DXPH3ORY0")), _float(spc.get("DYPH3ORY1"))
            to_c = KFT_PER_MILE / (2 * math.pi * FREQUENCY) * 1e3   # uS/kft -> nF/mile
            values = {}
            for i in phases:
                for j in phases:
                    k, m = "ABC".index(i) + 1, "ABC".index(j) + 1
                    z = (2*z1 + z0)/3 if i == j else (z0 - z1)/3
                    b = (2*b1 + b0)/3 if i == j else (b0 - b1)/3
                    values[f"z{k}{m}"] = f"{_complex(z * KFT_PER_MILE)} Ohm/mile"
                    values[f"c{k}{m}"] = f"{_fmt(b * to_c)} nF/mile"
            self.add("line_configuration", name, values)
        return name

    #
    # Switching devices
    #
    def is_open(self, comp:_Component) -> bool:
        oper = comp.record("$CMPOPER")
        return bool(oper) and _int(_field(oper, 5)) == 1

    def switch(self, comp:_Component, a:str, b:str) -> None:
        phases = self.need_phases(comp)
        state = "OPEN" if self.is_open(comp) else "CLOSED"
        values = {f"phase_{x}_state": state for x in phases}
        values["status"] = state
        self.link("switch", _name("switch", comp.label), a, b, phases + "N", values)

    def fuse(self, comp:_Component, a:str, b:str) -> None:
        phases = self.need_phases(comp)
        values = {f"phase_{x}_status": "BLOWN" if self.is_open(comp) else "GOOD" for x in phases}
        rating = _float(self.equipment("PTSWT", comp.row, comp).get("DCURTRATA"))
        if rating > 0:
            values["current_limit"] = f"{_fmt(rating)} A"
        values["status"] = "OPEN" if self.is_open(comp) else "CLOSED"
        self.link("fuse", _name("fuse", comp.label), a, b, phases + "N", values)

    #
    # Transformers and regulators
    #
    def connection(self, comp:_Component, eq:dict) -> tuple[str,str,int]:
        """The two sides (`Y`, `D`, or other) of a transformer and its number of phases"""
        code = _int(eq.get("IXFRMCON"), -1)
        rows = [x for x in self.db["APIXFRMCONIDX"] if _int(x.get("IXFRMCON"), -1) == code]
        if not rows:
            raise DewError(f"component {comp.label} (line {comp.line}) has transformer connection {code}, which is not in APIXFRMCONIDX")
        text = str(rows[0].get("STNAM") or "")
        sides = [x.strip() for x in text.split(":") if x.strip()]
        if len(sides) != 2:
            raise DewError(f"transformer connection {code} ('{text}') of APIXFRMCONIDX is not 'PRIMARY : SECONDARY'")
        def side(x:str) -> str:
            if "3-wire" in x:
                return "3W"
            if x.startswith(("Open", "T")):
                return "?"
            if x.startswith(("Delta", "Del")):
                return "D"
            if x.startswith(("Y", "Grd_Ph", "SinglePh")):
                return "Y"
            if x.startswith("UnGrd_Ph-Ph"):
                return "PP"
            return "?"
        return side(sides[0]), side(sides[1]), _int(rows[0].get("SNUMPH"), 3)

    def transformer(self, comp:_Component, a:str, b:str) -> None:
        phases = self.need_phases(comp)
        eq = self.equipment("PTXFRM", comp.row, comp)
        primary, secondary, count = self.connection(comp, eq)
        vp, vs = _float(eq.get("DPRIKV")), _float(eq.get("DSECKV"))
        if vp <= 0 or vs <= 0:
            raise DewError(f"PTXFRM row {comp.row} has no rated voltages")
        if count == 1 or len(phases) == 1:
            connect = "SINGLE_PHASE"
            if "3W" in (primary, secondary):
                self.note("single phase transformers with 3-wire secondaries are converted as SINGLE_PHASE")
            if len(phases) != 1:
                raise DewError(f"single phase transformer {comp.label} (line {comp.line}) has phases {phases}")
            pll, sll = vp, vs
        else:
            connect = {("Y", "Y"): "WYE_WYE", ("D", "D"): "DELTA_DELTA", ("D", "Y"): "DELTA_GWYE"}.get((primary, secondary))
            if connect is None:
                self.note(f"transformer connections other than Y:Y, D:D, and D:Y are converted as WYE_WYE ({comp.label}: {primary}:{secondary})")
                connect = "WYE_WYE"
            pll = vp * (math.sqrt(3) if primary != "D" else 1.0)
            sll = vs * (math.sqrt(3) if secondary != "D" else 1.0)
        config = _name("transformer_configuration", f"{comp.row}_{connect}")
        if config not in self.objects:
            zpu = _float(eq.get("DISAT0A")) / 100
            angle = math.radians(_float(eq.get("DVSAT0PC")))
            r, x = zpu * math.cos(angle), zpu * math.sin(angle)
            if zpu <= 0:
                self.note(f"transformers with zero impedance get {SMALL_IMPEDANCE[0]}+{SMALL_IMPEDANCE[1]}j pu")
                r, x = SMALL_IMPEDANCE
            values = {"connect_type": connect, "power_rating": f"{_fmt(_float(eq.get('DNOMKVA')))} kVA",
                "primary_voltage": f"{_fmt(pll * 1000)} V", "secondary_voltage": f"{_fmt(sll * 1000)} V",
                "resistance": f"{_fmt(r)} pu.Ohm", "reactance": f"{_fmt(x)} pu.Ohm"}
            if connect == "SINGLE_PHASE":
                values[f"power{phases}_rating"] = values["power_rating"]
            self.add("transformer_configuration", config, values)
        self.link("transformer", _name("transformer", comp.label), a, b,
            phases if connect == "DELTA_DELTA" else phases + "N", {"configuration": config}, sll / pll)

    def regulator(self, comp:_Component, a:str, b:str) -> None:
        phases = self.need_phases(comp)
        eq = self.equipment("PTXFRM", comp.row, comp)
        primary, secondary, _ = self.connection(comp, eq)
        connect = {("Y", "Y"): "WYE_WYE", ("D", "D"): "CLOSED_DELTA"}.get((primary, secondary))
        if connect is None:
            self.note(f"regulator connections other than Y:Y and D:D are converted as WYE_WYE ({comp.label}: {primary}:{secondary})")
            connect = "WYE_WYE"
        ctr = comp.record("$CMPCTR")
        pt = _float(_field(comp.record("$CMPADDPT", "49"), 7)) or 1.0
        ct_rec = comp.record("$CMPADDPT", "48")
        taps = _int(eq.get("SNUMSTEPS"), 16) or 16
        step = _float(eq.get("DSTEPSIZEFR"), 0.00625) or 0.00625
        values = {"connect_type": connect,
            "band_center": f"{_fmt((_float(_field(ctr, 17)) or 120.0) * pt)} V",
            "band_width": f"{_fmt((_float(_field(ctr, 18)) or 2.0) * pt)} V",
            "raise_taps": str(taps), "lower_taps": str(taps),
            # gridlabd's regulation is the fraction of the voltage, though
            # published in %
            "regulation": _fmt(taps * step),
            "power_transducer_ratio": _fmt(pt), "Control": "MANUAL", "Type": "A",
            "control_level": "INDIVIDUAL", "CT_phase": phases, "PT_phase": phases}
        if ct_rec:
            rating = _float(self.equipment("PTINST", _int(_field(ct_rec, 2), -1), comp).get("DSECDRATA"))
            ratio = _float(_field(ct_rec, 7))
            if rating * ratio > 0:
                values["current_transducer_ratio"] = _fmt(rating * ratio)
        for k, x in enumerate("ABC"):
            if x in phases:
                values[f"tap_pos_{x}"] = str(_int(_field(ctr, 7 + k)))
                for key, field in (("r", 19), ("x", 20)):
                    value = _float(_field(ctr, field))
                    if value:
                        values[f"compensator_{key}_setting_{x}"] = f"{_fmt(value)} V"
        config = self.add("regulator_configuration", _name("regulator_configuration", comp.label), values)
        self.note("regulators keep the tap positions of the model (Control MANUAL)")
        self.link("regulator", _name("regulator", comp.label), a, b, phases + "N", {"configuration": config})

    #
    # Shunt components
    #
    def capacitor(self, comp:_Component, node:str) -> None:
        phases = self.need_phases(comp)
        eq = self.equipment("PTCAP", comp.row, comp)
        kvar, scon = _float(eq.get("DRATKVAR")), _int(eq.get("SCON"))
        level = _float(self.equipment("APILEVIDX", _int(eq.get("IVLEV"), -1), comp).get("DVARLEV"))
        if kvar <= 0 or level <= 0:
            raise DewError(f"PTCAP row {comp.row} has no kVAR or no voltage level")
        each = kvar / len(phases) if scon in (1, 2, 3) else kvar
        delta = scon == 2
        state = "OPEN" if self.is_open(comp) else "CLOSED"
        if comp.record("$CMPCTR") and _int(_field(comp.record("$CMPCTR"), 3)) == 1:
            self.note("capacitor controls are not converted: switched capacitors keep their state (control MANUAL)")
        values = {"phases": phases + ("" if delta else "N"), "phases_connected": phases + ("D" if delta else "N"),
            "cap_nominal_voltage": f"{_fmt(level * 1000 / (1.0 if delta else math.sqrt(3)))} V", "control": "MANUAL"}
        for x in phases:
            values[f"capacitor_{x}"] = f"{_fmt(each * 1000)} VAr"
            values[f"switch{x}"] = state
        self.children.append({"class": "powerflow.capacitor", "name": _name("capacitor", comp.label), "parent": node, **values})

    def load(self, comp:_Component, node:str) -> None:
        phases = self.need_phases(comp)
        chn = comp.record("$CMPCHN")
        if not chn:
            raise DewError(f"load {comp.label} (line {comp.line}) has no $CMPCHN record")
        delta = abs(_float(_field(chn, 17)) - 1.0) < 1e-9
        values: dict[str,Any] = {}
        for k, x in enumerate("ABC"):
            s = complex(_float(_field(chn, 21 + 2*k)), _float(_field(chn, 22 + 2*k))) * 1000
            if s == 0:
                continue
            if x not in phases or (delta and not all(y in phases for y in DELTA[x])):
                raise DewError(f"load {comp.label} (line {comp.line}) has power on {DELTA[x] if delta else x}, which its phases {phases} do not have")
            values[f"constant_power_{DELTA[x] if delta else x}"] = f"{_complex(s)} VA"
        if not values:
            self.note("loads without power are not added")
            return
        self.note("loads are constant power")
        self.children.append({"class": "powerflow.load", "name": _name("load", comp.label), "parent": node,
            "phases": phases + ("" if delta else "N"), **values})

def build(components:list[dict], database:dict[str,list[dict]]) -> tuple[list[dict],list[str]]:
    """Convert the components of a DEW model into `module powerflow` objects

    Arguments
    ---------
    - `components`: the components (`read_components()`)
    - `database`: the equipment tables (`read_database()`)

    Returns
    -------
    - `list[dict]`: property dicts with `class` and `name`, nodes first
    - `list[str]`: notes on the data that was not converted

    Exceptions
    ----------
    - `DewError`: a component or equipment row is missing, or a value is
      not valid
    """
    return _Builder(components, database).build()
