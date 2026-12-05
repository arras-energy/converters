# pylint: disable=line-too-long,too-many-lines
# (the code tables in the docstring are kept one row per line)
"""@private CYME network database reader

`read_tables(path)` reads the tables of a CYME (CYMDIST) network database,
a Microsoft Access file (`.mdb`), with the pure-Python `access-parser`
package. `build(tables)` converts them into the property dicts of
`module powerflow` objects (the classes of gridlabd's powerflow module, as
`arras-powerflow` registers them) and notes on the data that was not
converted. `converters.arras.cyme.read()` calls both; CYME is an input
format only.

Database layout
---------------

A CYME database holds one or more networks (`CYMNETWORK`). Each network
has head nodes (`CYMHEADNODE`), where its sources are (`CYMSOURCE`), nodes
(`CYMNODE`), and sections (`CYMSECTION`), each joining a from node to a to
node on a set of phases. The devices of a section are listed in
`CYMSECTIONDEVICE` by device number, type, and location, and each device
type has its own table (`CYMOVERHEADBYPHASE`, `CYMTRANSFORMER`, ...) whose
`EquipmentId` names a row of an equipment table (`CYMEQCONDUCTOR`,
`CYMEQTRANSFORMER`, ...). Columns are read by name, so the schema
differences between CYME versions are tolerated where a column is not
needed. Values are in the database's SI units: lengths and conductor
positions in m, conductor diameter and GMR in cm, impedances in ohm/km,
susceptances in uS/km, voltages in kV, powers in kW, kVAR, and kVA.

Codes
-----

| Field | Values |
| ----- | ------ |
| section and device `Phase`, `ClosedPhase` | 0 none, 1 A, 2 B, 3 C, 4 AB, 5 AC, 6 BC, 7 ABC |
| delta load `Phase` | 1 AB, 2 BC, 3 CA |
| `DeviceType` | 1 underground line, 2 overhead line, 3 overhead line by phase, 4 regulator, 5 transformer, 8 breaker, 9 LV circuit breaker, 10 recloser, 12 sectionalizer, 13 switch, 14 fuse, 17 shunt capacitor, 20 spot load, 21 distributed load, 23 unbalanced overhead line (other types are listed in the notes) |
| section device `Location` | 1 at the from node, 0 along the section, 2 at the to node |
| `ConductorPosition` | the phases on the positions 1, 2, 3 of the spacing: 0 A, 1 B, 2 C, 3 AB, 4 AC, 5 BA, 6 BC, 7 CA, 8 CB, 9 ABC, 10 ACB, 11 BAC, 12 BCA, 13 CAB, 14 CBA |
| transformer `TransformerConnection` | 0 and 3, 9, 10 `WYE_WYE`; 1 and 7 `DELTA_GWYE`; 2 and 4 `DELTA_DELTA` |
| regulator `ConnectionConfiguration` | 0, 1 `WYE_WYE`; 2, 4 `CLOSED_DELTA`; 3 `OPEN_DELTA_ABBC` |
| load and capacitor `ConnectionConfiguration` | 0, 1 wye; 2, 3, 4 delta |
| `LoadValueType` | 0 kW and kVAR, 1 kVA and power factor (%), 2 kW and power factor (%), 3 A and power factor (%) |

The device type, phase, and load codes are those of NREL DiTTo's CYME
reader and gridlabd's `mdb-cyme2glm.py`. The conductor position and
transformer connection codes were worked out from the IEEE 13- and
123-node feeders in CYME (`autotest/IEEE-13-cyme.mdb`,
`autotest/IEEE-123-cyme.mdb`), whose configurations, phasings, and
transformer connections are published by the IEEE: DiTTo's reader gives 2
as Y-D, which gridlabd's powerflow cannot represent; the IEEE 123-node
feeder's delta-delta transformer has 2.

Conversion
----------

- Nodes become `node` objects named `node_ID`, with the phases of the
  links that reach them (and `N` when one of them has it) and the nominal
  voltage carried from the source through the transformers (the ratio of
  their rated voltages). Head nodes and source nodes are `SWING` nodes;
  a source's desired voltage (`DesiredVoltage`, else the equipment's
  `DesiredKVLL`) and angle set their voltages.
- A section's series devices are joined from its from node to its to node
  in the order of their location (from node, along, to node), through
  added nodes `node_SECTION_K`. The two nodes of a section without series
  devices are one node, named after the one nearer a head node.
- Overhead lines by phase become `overhead_line` objects whose
  `line_configuration` names the phase and neutral conductors
  (`overhead_line_conductor`, resistance at 50 degC) and a `line_spacing`
  from the conductor positions of the spacing (`CYMEQGEOMETRICALARRANGEMENT`,
  or the GMDs of `CYMEQAVERAGEGEOARRANGEMENT`), with the phase on each
  position from `ConductorPosition`; the line matrices come from
  Carson's equations in `arras-powerflow`.
- Unbalanced overhead lines take the matrix form of their equipment's
  self and mutual impedances and susceptances; balanced overhead lines
  and underground cables (`underground_line`) take it from their
  sequence impedances (self `(2 Z1 + Z0)/3`, mutual `(Z0 - Z1)/3`), with
  `NumberOfCableInParallel` cables in parallel. A line of zero length is
  not added: its ends are one node.
- Two-winding transformers become `transformer` objects with a
  `transformer_configuration` of their equipment (rating, rated
  voltages, positive sequence impedance and X/R ratio); single phase
  equipment (`PhaseType` 1) is `SINGLE_PHASE`. A transformer and a
  regulator are turned to start at their `NormalFeedingNodeId`.
- Regulators become `regulator` objects with a `regulator_configuration`
  that holds their taps (`TapPositionA`-`C`) with `Control MANUAL`, so the
  power flow keeps the taps of the database, and `Type A`, whose ratio
  `1/(1 + tap*regulation/raise_taps)` raises the voltage by 0.625% a tap
  as the published results of the IEEE feeders do (gridlabd's type B,
  `1 - tap*regulation/raise_taps`, gives 1/(1 - 0.00625 tap)); the band center, band width,
  and line drop compensator settings (`CYMLDCSETTINGS`, forward) are
  scaled by the PT ratio, and the regulation range and tap count come
  from the equipment.
- Switches, breakers and LV circuit breakers become `switch`, reclosers
  `recloser`, sectionalizers `sectionalizer`, and fuses `fuse` objects
  (current limit: the equipment's rated current), closed on the phases
  of `ClosedPhase`.
- Shunt capacitors become `capacitor` objects (`control MANUAL`) under
  the node at their location.
- Spot loads become `load` objects under the node at their location; a
  distributed load on a line is placed as in Kersting's exact lumped load
  model, two thirds at a node added a quarter of the way along the line
  and one third at its to node. Each customer load row adds its phase's
  constant power, current, and impedance parts (`constant_power_X`, ...,
  delta loads `_AB`, `_BC`, `_CA`) in the fractions of its consumer
  class (`ConstantPowerP_P`, ...), the current and impedance at the
  nominal voltage and angle of the phase.

What gridlabd's powerflow cannot hold, or this reader does not convert,
is reported in the notes: other device types, source impedances,
switched capacitor banks, exponential load models, transformer taps,
node coordinates, and so on.
"""

import math
import re
import cmath
from typing import Any

class CymeError(Exception):
    """A CYME database cannot be read or is not valid"""

TABLES = [
    "CYMNETWORK", "CYMHEADNODE", "CYMSOURCE", "CYMEQSOURCE", "CYMNODE",
    "CYMSECTION", "CYMSECTIONDEVICE",
    "CYMOVERHEADBYPHASE", "CYMOVERHEADLINE", "CYMOVERHEADLINEUNBALANCED", "CYMUNDERGROUNDLINE",
    "CYMEQCONDUCTOR", "CYMEQOVERHEADLINE", "CYMEQOVERHEADLINEUNBALANCED", "CYMEQCABLE",
    "CYMEQGEOMETRICALARRANGEMENT", "CYMEQAVERAGEGEOARRANGEMENT", "CYMEQOVERHEADSPACINGOFCOND",
    "CYMTRANSFORMER", "CYMEQTRANSFORMER", "CYMREGULATOR", "CYMEQREGULATOR", "CYMLDCSETTINGS",
    "CYMSWITCH", "CYMBREAKER", "CYMLVCB", "CYMRECLOSER", "CYMSECTIONALIZER", "CYMFUSE", "CYMEQFUSE",
    "CYMSHUNTCAPACITOR", "CYMLOAD", "CYMCUSTOMERLOAD", "CYMCONSUMERCLASS", "CYMLOADMODEL",
]
"""Tables read from the database"""

PHASES = {0: "", 1: "A", 2: "B", 3: "C", 4: "AB", 5: "AC", 6: "BC", 7: "ABC"}
"""CYME phase code -> phases"""

DELTA = {1: ["AB"], 2: ["BC"], 3: ["CA"], 4: ["AB"], 5: ["CA"], 6: ["BC"], 7: ["AB", "BC", "CA"]}
"""CYME phase code of a delta load -> phase pairs"""

POSITIONS = ["A", "B", "C", "AB", "AC", "BA", "BC", "CA", "CB", "ABC", "ACB", "BAC", "BCA", "CAB", "CBA"]
"""CYME `ConductorPosition` -> phase on each position of the spacing"""

DEVICES = {
    1: "underground line", 2: "overhead line", 3: "overhead line by phase", 4: "regulator",
    5: "transformer", 8: "breaker", 9: "LV circuit breaker", 10: "recloser", 12: "sectionalizer",
    13: "switch", 14: "fuse", 15: "series capacitor", 16: "series reactor", 17: "shunt capacitor",
    18: "shunt reactor", 20: "spot load", 21: "distributed load", 22: "miscellaneous",
    23: "unbalanced overhead line", 24: "arc furnace", 25: "C-type filter",
    26: "double tuned filter", 27: "high pass filter", 28: "ideal converter",
    29: "non ideal converter", 30: "shunt frequency source", 32: "single tuned filter",
    33: "induction motor", 34: "synchronous motor", 35: "induction generator",
    36: "synchronous generator", 37: "electronic converter generator",
    38: "transformer by phase", 39: "three winding transformer", 40: "network equivalent",
    41: "wind energy converter", 42: "grounding transformer", 43: "micro turbine",
    44: "fuel cell", 45: "photovoltaic", 46: "series frequency source",
    47: "auto transformer", 48: "three winding auto transformer", 80: "battery",
}
"""CYME device type -> name (for notes)"""

LINES = {1: "CYMUNDERGROUNDLINE", 2: "CYMOVERHEADLINE", 3: "CYMOVERHEADBYPHASE", 23: "CYMOVERHEADLINEUNBALANCED"}
SWITCHES = {8: ("CYMBREAKER", "switch", "breaker"), 9: ("CYMLVCB", "switch", "lvcb"),
    10: ("CYMRECLOSER", "recloser", "recloser"), 12: ("CYMSECTIONALIZER", "sectionalizer", "sectionalizer"),
    13: ("CYMSWITCH", "switch", "switch"), 14: ("CYMFUSE", "fuse", "fuse")}
SERIES = set(LINES) | set(SWITCHES) | {4, 5, 15, 16, 22, 28, 29, 38, 39, 46, 47, 48}
"""Device types that are in series with their section"""

TRANSFORMER_CONNECTIONS = {0: "WYE_WYE", 1: "DELTA_GWYE", 2: "DELTA_DELTA", 3: "WYE_WYE",
    4: "DELTA_DELTA", 7: "DELTA_GWYE", 9: "WYE_WYE", 10: "WYE_WYE"}
REGULATOR_CONNECTIONS = {0: "WYE_WYE", 1: "WYE_WYE", 2: "CLOSED_DELTA", 3: "OPEN_DELTA_ABBC", 4: "CLOSED_DELTA"}
ORDER = {1: 0, 0: 1, 2: 2}
"""Section device `Location` -> order from the from node"""

FT = 0.3048
"""m per ft"""
MILE = 1.609344
"""km per mile"""
FREQUENCY = 60.0
"""Hz, for susceptance -> capacitance"""
SMALL_IMPEDANCE = (0.0001, 0.001)
"""pu resistance and reactance given to a transformer with zero impedance"""

ANGLES = {"A": 0.0, "B": -120.0, "C": 120.0, "AB": 30.0, "BC": -90.0, "CA": 150.0}
"""Nominal angle of each phase and phase pair, degrees"""

#
# Database
#
def read_tables(path:str) -> dict[str,list[dict[str,Any]]]:
    """Read the tables of a CYME database (`TABLES`), as lists of rows

    Tables that are not in the database are empty lists.

    Exceptions
    ----------
    - `CymeError`: `access-parser` is not installed, or the file is not an
      Access database or has no `CYMSECTION` table
    """
    try:
        from access_parser import AccessParser # pylint: disable=import-outside-toplevel
    except ImportError as err:
        raise CymeError("reading CYME databases needs the 'access-parser' package (pip install access-parser)") from err
    try:
        db = AccessParser(path)
    except Exception as err: # pylint: disable=broad-exception-caught
        # access-parser raises assorted errors on files that are not Access databases
        raise CymeError(f"'{path}' is not a Microsoft Access database ({type(err).__name__}: {err})") from err
    catalog = {name.upper(): name for name in db.catalog}
    if "CYMSECTION" not in catalog:
        raise CymeError(f"'{path}' is not a CYME network database (it has no CYMSECTION table)")
    tables = {}
    for name in TABLES:
        if name not in catalog:
            tables[name] = []
            continue
        try:
            columns = db.parse_table(catalog[name])
        except Exception as err: # pylint: disable=broad-exception-caught
            raise CymeError(f"unable to read table {name} of '{path}' ({type(err).__name__}: {err})") from err
        keys = list(columns)
        count = max((len(columns[k]) for k in keys), default=0)
        tables[name] = [{k: columns[k][n] if n < len(columns[k]) else None for k in keys} for n in range(count)]
    return tables

#
# Helpers
#
def _name(prefix:str, ident:Any) -> str:
    """Object name: prefix and CYME id, with blanks, `;`, braces and quotes as `_`"""
    return f"{prefix}_{re.sub(r'[\s;{}\"]', '_', str(ident))}"

def _float(value:Any, default:float=0.0) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError):
        return default
    return default if math.isnan(result) else result

def _int(value:Any, default:int=0) -> int:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return default

def _fmt(value:float) -> str:
    return f"{value:.10g}"

def _complex(value:complex) -> str:
    return f"{value.real:+.10g}{value.imag:+.10g}j"

def _index(rows:list[dict], key:str="DeviceNumber") -> dict[str,dict]:
    result = {}
    for row in rows:
        result.setdefault(row.get(key), row)
    return result

def _count(counts:dict[str,int]) -> str:
    return ", ".join(f"{n} {name}" for name, n in sorted(counts.items()))

def _is_series(device:dict, lengths:dict[tuple,float]) -> bool:
    """Whether a section device is in series (lines of zero length are not)"""
    dtype = _int(device.get("DeviceType"))
    if dtype in LINES:
        return lengths.get((dtype, device.get("DeviceNumber")), 1.0) > 0
    return dtype in SERIES

class _Builder:
    """Conversion state of one database (one method per CYME device kind)"""
    # pylint: disable=too-many-instance-attributes,too-many-public-methods,missing-function-docstring
    # pylint: disable=too-many-arguments,too-many-positional-arguments,too-many-locals,too-many-branches

    def __init__(self, tables:dict[str,list[dict]], voltage:float|None):
        tables = {name: tables.get(name) or [] for name in TABLES}
        self.t = tables
        self.voltage = voltage
        self.objects: dict[str,dict] = {}
        self.notes: list[str] = []
        self.skipped: dict[str,int] = {}
        self.links: list[dict] = []     # link objects, before node phases are known
        self.children: list[dict] = []  # loads and capacitors
        self.eq = {name: _index(tables[name], "EquipmentId") for name in tables if name.startswith("CYMEQ")}
        self.dev = {name: _index(tables[name]) for name in tables if not name.startswith("CYMEQ")}
        self.config_numbers: dict[tuple,str] = {}
        self.node: dict[str,str] = {}
        self.lengths = {(dtype, row.get("DeviceNumber")): _float(row.get("Length"))
            for dtype, table in LINES.items() for row in tables[table]}

    def note(self, text:str) -> None:
        if text not in self.notes:
            self.notes.append(text)

    def skip(self, what:str) -> None:
        self.skipped[what] = self.skipped.get(what, 0) + 1

    def add(self, oclass:str, name:str, values:dict) -> str:
        if name in self.objects:
            raise CymeError(f"two objects are named '{name}'")
        self.objects[name] = {"class": f"powerflow.{oclass}", "name": name, **values}
        return name

    #
    # Topology
    #
    def build(self) -> tuple[list[dict],list[str]]:
        # pylint: disable=too-many-locals,too-many-branches,too-many-statements
        sections = self.t["CYMSECTION"]
        if not sections:
            raise CymeError("the database has no sections")
        devices: dict[str,list[dict]] = {}
        for row in self.t["CYMSECTIONDEVICE"]:
            devices.setdefault(row.get("SectionId"), []).append(row)
        heads = [row["NodeId"] for row in self.t["CYMHEADNODE"] if row.get("NodeId") is not None]
        sources = {row["NodeId"]: row for row in self.t["CYMSOURCE"] if row.get("NodeId") is not None}
        if not heads and not sources:
            raise CymeError("the database has no head node and no source")
        swing = list(dict.fromkeys(heads + list(sources)))

        # nodes joined by sections without series devices are one node,
        # named after the one nearer a head node
        adjacent: dict[str,list[str]] = {}
        for row in sections:
            adjacent.setdefault(row["FromNodeId"], []).append(row["ToNodeId"])
            adjacent.setdefault(row["ToNodeId"], []).append(row["FromNodeId"])
        order = {}
        queue = [x for x in swing if x in adjacent]
        for node in queue:
            order.setdefault(node, len(order))
        while queue:
            nxt = []
            for node in queue:
                for other in adjacent.get(node, []):
                    if other not in order:
                        order[other] = len(order)
                        nxt.append(other)
            queue = nxt
        for node in adjacent:
            order.setdefault(node, len(order))
        parent = {node: node for node in adjacent}
        def find(node):
            while parent[node] != node:
                parent[node] = parent[parent[node]]
                node = parent[node]
            return node
        for row in sections:
            if not any(_is_series(d, self.lengths) for d in devices.get(row["SectionId"], [])):
                a, b = find(row["FromNodeId"]), find(row["ToNodeId"])
                if a != b:
                    if order[b] < order[a]:
                        a, b = b, a
                    parent[b] = a
        self.node = {node: _name("node", find(node)) for node in adjacent}
        unconnected = len([row for row in self.t["CYMNODE"] if row.get("NodeId") not in adjacent])
        if unconnected:
            self.note(f"{unconnected} node(s) without sections not added")

        # series devices, then shunt devices
        for row in sections:
            self.section(row, devices.get(row["SectionId"], []))
        if self.skipped:
            self.note(f"CYME devices not converted: {_count(self.skipped)}")

        # nominal voltages, from the sources through the transformers
        voltage = self.source_voltage(sources)
        nominal = {}
        graph: dict[str,list[tuple[str,float]]] = {}
        for link in self.links:
            ratio = link.pop("_ratio", 1.0)
            graph.setdefault(link["from"], []).append((link["to"], ratio))
            graph.setdefault(link["to"], []).append((link["from"], 1/ratio))
        queue = [self.node[x] for x in swing if x in self.node]
        for node in queue:
            nominal[node] = voltage
        while queue:
            nxt = []
            for node in queue:
                for other, ratio in graph.get(node, []):
                    if other not in nominal:
                        nominal[other] = nominal[node] * ratio
                        nxt.append(other)
            queue = nxt
        names = sorted({*graph, *(c["parent"] for c in self.children)}, key=lambda x: (x not in nominal, x))
        isolated = [x for x in names if x not in nominal]
        if isolated:
            self.note(f"{len(isolated)} node(s) not connected to a source get the nominal voltage of the source")

        # node phases: those of the links and children that reach them
        # (a switching device has only the phases that the other links and
        # loads give both its nodes, when they give them any, so that a
        # three-phase switch does not add phases to a single-phase lateral)
        switching = ("powerflow.switch", "powerflow.recloser", "powerflow.sectionalizer", "powerflow.fuse")
        phases: dict[str,str] = {}
        for link in self.links:
            if link["class"] not in switching:
                for end in ("from", "to"):
                    phases[link[end]] = phases.get(link[end], "") + link["phases"]
        for child in self.children:
            phases[child["parent"]] = phases.get(child["parent"], "") + child["phases"]
        reduced = 0
        for link in self.links:
            if link["class"] in switching:
                keep = "".join(x for x in link["phases"] if x == "N" or all(x in phases.get(link[e], "ABC") for e in ("from", "to")))
                if keep.strip("N") and keep != link["phases"]:
                    reduced += 1
                    for x in "ABC":
                        if x not in keep:
                            link.pop(f"phase_{x}_state", None)
                            link.pop(f"phase_{x}_status", None)
                    link["phases"] = keep
        if reduced:
            self.note(f"{reduced} switching device(s) have only the phases of the links at both their nodes")
        for link in self.links:
            if link["class"] in switching:
                for end in ("from", "to"):
                    phases[link[end]] = phases.get(link[end], "") + link["phases"]
        swing_names = {self.node[x] for x in swing if x in self.node}
        source_voltage = self.source_set_voltage(sources)
        for name in names:
            have = phases.get(name, "")
            values = {"phases": "".join(x for x in "ABCN" if x in have) or "ABCN",
                "nominal_voltage": f"{_fmt(nominal.get(name, voltage))} V"}
            if name in swing_names:
                values["bustype"] = "SWING"
                if source_voltage:
                    vset, angle = source_voltage
                    for x in "ABC":
                        if x in values["phases"]:
                            values[f"voltage_{x}"] = f"{_complex(cmath.rect(vset, math.radians(ANGLES[x] + angle)))} V"
            self.objects[name] = {"class": "powerflow.node", "name": name, **values}
        for link in self.links:
            self.objects[link["name"]] = link
        for child in self.children:
            child.setdefault("nominal_voltage", f"{_fmt(nominal.get(child['parent'], voltage))} V")
            self.objects[child["name"]] = child
        # nodes first, then configurations, links, and children
        rank = {"powerflow.node": 0, "powerflow.load": 3, "powerflow.capacitor": 3}
        objects = sorted(self.objects.values(), key=lambda x: rank.get(x["class"],
            2 if x.get("from") else 1))
        return objects, self.notes

    def source_voltage(self, sources:dict) -> float:
        """Nominal line to neutral voltage of the sources, V"""
        if self.voltage:
            return self.voltage * 1000 / math.sqrt(3)
        for row in sources.values():
            eq = self.eq["CYMEQSOURCE"].get(row.get("EquipmentId"), {})
            kv = _float(eq.get("NominalKVLL")) or _float(row.get("DesiredVoltage")) or _float(eq.get("DesiredKVLL"))
            if kv > 0:
                if any(_float(eq.get(k)) for k in ("PositiveSequenceResistance", "PositiveSequenceReactance", "FirstLevelR1", "FirstLevelX1")):
                    self.note("source impedances not converted: the swing nodes hold the source voltage")
                return kv * 1000 / math.sqrt(3)
        # no source: the voltage rating of the equipment nearest the head node
        for row in self.t["CYMREGULATOR"]:
            kv = _float(self.eq["CYMEQREGULATOR"].get(row.get("EquipmentId"), {}).get("RatedKVLN"))
            if kv > 0:
                self.note(f"the database has no source: nominal voltage {_fmt(kv)} kV line to neutral from the rating of regulator {row.get('DeviceNumber')}")
                return kv * 1000
        for row in self.t["CYMSHUNTCAPACITOR"]:
            kv = _float(row.get("KVLN"))
            if kv > 0:
                self.note(f"the database has no source: nominal voltage {_fmt(kv)} kV line to neutral from the rating of capacitor {row.get('DeviceNumber')}")
                return kv * 1000
        raise CymeError("the database has no source and no regulator or capacitor rating to take the nominal voltage from: give the voltage")

    def source_set_voltage(self, sources:dict) -> tuple[float,float]|None:
        """Line to neutral voltage (V) and angle (deg) of the first source, when it differs from the nominal voltage"""
        for row in sources.values():
            eq = self.eq["CYMEQSOURCE"].get(row.get("EquipmentId"), {})
            nominal = _float(eq.get("NominalKVLL"))
            kv = _float(row.get("DesiredVoltage")) or _float(eq.get("DesiredKVLL")) or nominal
            angle = _float(eq.get("VoltagePhaseAngle"))
            if kv > 0 and (self.voltage is not None or abs(kv - nominal) > 1e-9 or angle):
                return kv * 1000 / math.sqrt(3), angle
        return None

    #
    # Sections
    #
    def section(self, row:dict, devices:list[dict]) -> None:
        # pylint: disable=too-many-locals,too-many-branches
        sid = row["SectionId"]
        phases = PHASES.get(_int(row.get("Phase")), "ABC") or "ABC"
        a, b = self.node[row["FromNodeId"]], self.node[row["ToNodeId"]]
        series = sorted([d for d in devices if _is_series(d, self.lengths)],
            key=lambda d: ORDER.get(_int(d.get("Location")), 1))
        if len(series) < len([d for d in devices if _int(d.get("DeviceType")) in SERIES]):
            self.note("lines of zero length are not added: their ends are one node")
        shunt = [d for d in devices if _int(d.get("DeviceType")) not in SERIES]
        distributed = [d for d in shunt if _int(d.get("DeviceType")) == 21]
        lines = [d for d in series if _int(d.get("DeviceType")) in LINES]
        mid = None
        if distributed and len(lines) == 1:
            # Kersting's exact lumped load model: 2/3 of the load at a
            # quarter of the line, 1/3 at its end
            k = series.index(lines[0])
            series[k:k+1] = [dict(lines[0], _part=0.25), dict(lines[0], _part=0.75)]
        nodes = [a] + [_name("node", f"{sid}_{k}") for k in range(1, len(series))] + [b]
        for k, device in enumerate(series):
            self.series(device, nodes[k], nodes[k+1], phases, row)
            if device.get("_part") == 0.25:
                mid = nodes[k+1]
        for device in shunt:
            dtype = _int(device.get("DeviceType"))
            node = a if _int(device.get("Location")) == 1 else nodes[-1]
            if dtype == 20:
                self.load(device, node, phases)
            elif dtype == 21:
                if mid is not None:
                    self.load(device, mid, phases, 2/3, "")
                    self.load(device, b, phases, 1/3, "_to")
                else:
                    self.note("distributed loads on sections without exactly one line are placed at the section's to node")
                    self.load(device, b, phases)
            elif dtype == 17:
                self.capacitor(device, node)
            else:
                self.skip(DEVICES.get(dtype, f"type {dtype}"))

    def link(self, oclass:str, name:str, a:str, b:str, phases:str, values:dict, ratio:float=1.0) -> None:
        self.links.append({"class": f"powerflow.{oclass}", "name": name, "from": a, "to": b,
            "phases": phases, **values, "_ratio": ratio})
        if name in self.objects or any(x["name"] == name for x in self.links[:-1]):
            raise CymeError(f"two objects are named '{name}'")

    def series(self, device:dict, a:str, b:str, phases:str, section:dict) -> None:
        dtype = _int(device.get("DeviceType"))
        number = device.get("DeviceNumber")
        if dtype in LINES:
            self.line(dtype, number, a, b, phases, device.get("_part"))
        elif dtype in SWITCHES:
            self.switch(dtype, number, a, b, phases)
        elif dtype == 4:
            self.regulator(number, a, b, phases, section)
        elif dtype == 5:
            self.transformer(number, a, b, phases, section)
        else:
            self.skip(DEVICES.get(dtype, f"type {dtype}"))
            self.note("series devices that are not converted are replaced by closed switches")
            self.link("switch", _name("switch", number), a, b, phases + "N", {"status": "CLOSED"})

    #
    # Lines
    #
    def line(self, dtype:int, number:str, a:str, b:str, phases:str, part:float|None) -> None:
        # pylint: disable=too-many-arguments,too-many-positional-arguments
        table = LINES[dtype]
        row = self.dev[table].get(number)
        name = _name("overhead_line" if dtype != 1 else "underground_line", number)
        if part == 0.75:
            name += "_2"
        if row is None:
            raise CymeError(f"{DEVICES[dtype]} '{number}' is not in {table}")
        length = _float(row.get("Length")) / FT * (part or 1.0)
        if dtype == 3:
            config, phases = self.byphase_configuration(row, phases)
        elif dtype == 23:
            config = self.matrix_configuration("CYMEQOVERHEADLINEUNBALANCED", row.get("LineId"), "OHU")
        elif dtype == 2:
            config = self.matrix_configuration("CYMEQOVERHEADLINE", row.get("LineId"), "OH")
        else:
            config = self.matrix_configuration("CYMEQCABLE", row.get("CableId"), "UG",
                max(1, _int(row.get("NumberOfCableInParallel"), 1)))
        self.link("overhead_line" if dtype != 1 else "underground_line", name, a, b, phases + "N",
            {"length": f"{_fmt(length)} ft", "configuration": config})

    def conductor(self, ident:str) -> str:
        name = _name("overhead_line_conductor", ident)
        if name not in self.objects:
            eq = self.eq["CYMEQCONDUCTOR"].get(ident)
            if eq is None:
                raise CymeError(f"conductor '{ident}' is not in CYMEQCONDUCTOR")
            values = {"geometric_mean_radius": f"{_fmt(_float(eq.get('GMR')) / 100 / FT)} ft",
                "resistance": f"{_fmt((_float(eq.get('R50')) or _float(eq.get('R25'))) * MILE)} Ohm/mile",
                "diameter": f"{_fmt(_float(eq.get('Diameter')) / 2.54)} in"}
            if _float(eq.get("NominalRating")) > 0:
                values["rating.summer.continuous"] = f"{_fmt(_float(eq.get('NominalRating')))} A"
            self.add("overhead_line_conductor", name, values)
        return name

    def byphase_configuration(self, row:dict, phases:str) -> tuple[str,str]:
        """Configuration of an overhead line by phase, and its phases"""
        conductors = {x: row.get(f"PhaseConductorId{x}") for x in "ABC"}
        have = "".join(x for x in "ABC" if x in phases and conductors[x] not in (None, "", "NONE"))
        if not have:
            raise CymeError(f"overhead line '{row.get('DeviceNumber')}' has no phase conductor on its phases {phases}")
        neutral = row.get("NeutralConductorId")
        neutral = None if neutral in (None, "", "NONE") else neutral
        code = _int(row.get("ConductorPosition"), -1)
        position = POSITIONS[code] if 0 <= code < len(POSITIONS) else ""
        if sorted(position) != sorted(have):
            self.note("overhead lines whose ConductorPosition does not give their phases have their phases on the positions in the order A, B, C")
            position = have
        spacing = self.spacing(row.get("ConductorSpacingId"), position, neutral is not None)
        key = (tuple(conductors[x] if x in have else None for x in "ABC"), neutral, spacing)
        if key not in self.config_numbers:
            name = f"line_configuration_{len(self.config_numbers) + 1}"
            self.config_numbers[key] = name
            values = {f"conductor_{x}": self.conductor(conductors[x]) for x in have}
            if neutral is not None:
                values["conductor_N"] = self.conductor(neutral)
            values["spacing"] = spacing
            self.add("line_configuration", name, values)
        return self.config_numbers[key], have

    def spacing(self, ident:str, position:str, neutral:bool) -> str:
        """`line_spacing` of a CYME spacing with the phases on its positions"""
        name = _name("line_spacing", f"{ident}_{position}{'N' if neutral else ''}")
        if name in self.objects:
            return name
        spec = self.eq["CYMEQOVERHEADSPACINGOFCOND"].get(ident, {})
        geo = self.eq["CYMEQGEOMETRICALARRANGEMENT"].get(ident)
        avg = self.eq["CYMEQAVERAGEGEOARRANGEMENT"].get(ident)
        values = {}
        if geo is not None and (_int(spec.get("HasGeometricalArrangement"), 1) or avg is None):
            where = {}
            for k, x in enumerate(position):
                slot = "ABC"[k]
                where[x] = (_float(geo.get(f"Conductor{slot}_Horizontal")), _float(geo.get(f"Conductor{slot}_Vertical")))
            if neutral:
                where["N"] = (_float(geo.get("NeutralConductor_Horizontal")), _float(geo.get("NeutralConductor_Vertical")))
            for x, y in ("AB", "BC", "AC", "AN", "BN", "CN"):
                if x in where and y in where:
                    values[f"distance_{x}{y}"] = f"{_fmt(math.dist(where[x], where[y]) / FT)} ft"
            for x in where:
                values[f"distance_{x}E"] = f"{_fmt(where[x][1] / FT)} ft"
        elif avg is not None:
            self.note("spacings given by their GMDs use the phase to phase GMD between every pair of phases")
            pp, pn = _float(avg.get("GMDPhaseToPhase")) / FT, _float(avg.get("GMDPhaseToNeutral")) / FT
            for x, y in ("AB", "BC", "AC"):
                if x in position and y in position:
                    values[f"distance_{x}{y}"] = f"{_fmt(pp)} ft"
            for x in position:
                if neutral:
                    values[f"distance_{x}N"] = f"{_fmt(pn)} ft"
                values[f"distance_{x}E"] = f"{_fmt(_float(avg.get('AveragePhaseConductorHeight')) / FT)} ft"
            if neutral:
                values["distance_NE"] = f"{_fmt(_float(avg.get('AverageNeutralConductorHeight')) / FT)} ft"
        else:
            raise CymeError(f"spacing '{ident}' is not in CYMEQGEOMETRICALARRANGEMENT or CYMEQAVERAGEGEOARRANGEMENT")
        self.add("line_spacing", name, values)
        return name

    def matrix_configuration(self, table:str, ident:str, kind:str, parallel:int=1) -> str:
        """`line_configuration` in matrix form from line or cable equipment"""
        name = _name("line_configuration", f"{kind}_{ident}" + (f"_x{parallel}" if parallel > 1 else ""))
        if name in self.objects:
            return name
        eq = self.eq[table].get(ident)
        if eq is None:
            raise CymeError(f"equipment '{ident}' is not in {table}")
        z, c = {}, {}
        to_c = MILE / (2 * math.pi * FREQUENCY) * 1e3   # uS/km -> nF/mile
        if kind == "OHU":
            for k, x in enumerate("ABC"):
                z[(k, k)] = complex(_float(eq.get(f"SelfResistance{x}")), _float(eq.get(f"SelfReactance{x}")))
                c[(k, k)] = _float(eq.get(f"ShuntSusceptance{x}"))
            for (i, j), pair in (((0, 1), "AB"), ((1, 2), "BC"), ((0, 2), "CA")):
                z[(i, j)] = complex(_float(eq.get(f"MutualResistance{pair}")), _float(eq.get(f"MutualReactance{pair}")))
                c[(i, j)] = _float(eq.get(f"MutualShuntSusceptance{pair}"))
            if not _int(eq.get("LockImpedance"), 1):
                self.note("unbalanced overhead lines take the impedances stored with their equipment, also when CYME computes them from the conductors (LockImpedance 0)")
        else:
            z1 = complex(_float(eq.get("PositiveSequenceResistance")), _float(eq.get("PositiveSequenceReactance")))
            z0 = complex(_float(eq.get("ZeroSequenceResistance")), _float(eq.get("ZeroSequenceReactance")))
            b1, b0 = _float(eq.get("PosSeqShuntSusceptance")), _float(eq.get("ZeroSequenceShuntSusceptance"))
            for i in range(3):
                for j in range(i, 3):
                    z[(i, j)] = (2*z1 + z0)/3 if i == j else (z0 - z1)/3
                    c[(i, j)] = (2*b1 + b0)/3 if i == j else (b0 - b1)/3
        values = {}
        for (i, j), value in z.items():
            for p, q in {(i, j), (j, i)}:
                values[f"z{p+1}{q+1}"] = f"{_complex(value * MILE / parallel)} Ohm/mile"
                values[f"c{p+1}{q+1}"] = f"{_fmt(c[(i, j)] * to_c * parallel)} nF/mile"
        rating = _float(eq.get("NominalRating")) or _float(eq.get("NominalRatingA"))
        if rating > 0:
            values["rating.summer.continuous"] = f"{_fmt(rating * parallel)} A"
        self.add("line_configuration", name, values)
        return name

    #
    # Switching devices
    #
    def switch(self, dtype:int, number:str, a:str, b:str, phases:str) -> None:
        # pylint: disable=too-many-arguments,too-many-positional-arguments
        table, oclass, prefix = SWITCHES[dtype]
        row = self.dev[table].get(number)
        if row is None:
            raise CymeError(f"{DEVICES[dtype]} '{number}' is not in {table}")
        closed = PHASES.get(_int(row.get("ClosedPhase"), 7), "ABC")
        values = {}
        if oclass == "fuse":
            for x in phases:
                values[f"phase_{x}_status"] = "GOOD" if x in closed else "BLOWN"
            rating = _float(self.eq["CYMEQFUSE"].get(row.get("EquipmentId"), {}).get("RatedCurrent"))
            if rating > 0:
                values["current_limit"] = f"{_fmt(rating)} A"
        else:
            for x in phases:
                values[f"phase_{x}_state"] = "CLOSED" if x in closed else "OPEN"
            values["operating_mode"] = "BANKED" if all(x in closed for x in phases) or not any(x in closed for x in phases) else "INDIVIDUAL"
        values["status"] = "CLOSED" if any(x in closed for x in phases) else "OPEN"
        self.link(oclass, _name(prefix, number), a, b, phases + "N", values)

    #
    # Regulators and transformers
    #
    def feeding(self, row:dict, a:str, b:str, section:dict) -> tuple[str,str]:
        """The ends of a device, from its `NormalFeedingNodeId`"""
        if row.get("NormalFeedingNodeId") is not None and row.get("NormalFeedingNodeId") == section.get("ToNodeId") \
                and section.get("FromNodeId") != section.get("ToNodeId"):
            return b, a
        return a, b

    def regulator(self, number:str, a:str, b:str, phases:str, section:dict) -> None:
        # pylint: disable=too-many-arguments,too-many-positional-arguments,too-many-locals
        row = self.dev["CYMREGULATOR"].get(number)
        if row is None:
            raise CymeError(f"regulator '{number}' is not in CYMREGULATOR")
        eq = self.eq["CYMEQREGULATOR"].get(row.get("EquipmentId"), {})
        ldc = [x for x in self.t["CYMLDCSETTINGS"] if x.get("DeviceNumber") == number]
        ldc = next((x for x in ldc if _int(x.get("Forward"), 1) == 1), ldc[0] if ldc else {})
        pt = _float(row.get("PTRatio")) or _float(eq.get("PTRatio")) or 1.0
        setting = next((_float(ldc.get(f"SetVoltage{x}")) for x in phases if _float(ldc.get(f"SetVoltage{x}")) > 0), 120.0)
        width = next((_float(ldc.get(f"Bandwidth{x}")) for x in phases if _float(ldc.get(f"Bandwidth{x}")) > 0), 0.0) \
            or _float(row.get("BandWidth")) or _float(eq.get("BandWidth")) or _float(eq.get("ForwardBandwidth")) or 2.0
        taps = _int(eq.get("NumberOfTaps"), 32) // 2
        connection = _int(row.get("ConnectionConfiguration"))
        if connection not in REGULATOR_CONNECTIONS:
            self.note(f"regulators with connection {connection} are converted as WYE_WYE")
        values = {"connect_type": REGULATOR_CONNECTIONS.get(connection, "WYE_WYE"),
            "band_center": f"{_fmt(setting * pt)} V", "band_width": f"{_fmt(width * pt)} V",
            "raise_taps": str(taps), "lower_taps": str(taps),
            # gridlabd's regulation is the fraction of the voltage, though
            # published in %
            "regulation": _fmt((_float(eq.get("MaximumBoost")) or _float(row.get("BoostPercent")) or 10.0) / 100),
            "power_transducer_ratio": _fmt(pt), "Control": "MANUAL", "Type": "A",
            "control_level": "BANK" if _int(eq.get("PhaseType"), 1) == 2 else "INDIVIDUAL"}
        # a bank monitors one phase
        values["CT_phase"] = values["PT_phase"] = phases[0] if values["control_level"] == "BANK" else phases
        ct = _float(row.get("CTPrimaryRating")) or _float(eq.get("CTPrimaryRating"))
        if ct > 0:
            values["current_transducer_ratio"] = _fmt(ct)
        for x in phases:
            values[f"tap_pos_{x}"] = str(_int(row.get(f"TapPosition{x}")))
            for k in ("r", "x"):
                value = _float(ldc.get(f"{k.upper()}set{x}"))
                if value:
                    values[f"compensator_{k}_setting_{x}"] = f"{_fmt(value)} V"
        config = self.add("regulator_configuration", _name("regulator_configuration", number), values)
        self.note("regulators keep the tap positions of the database (Control MANUAL)")
        a, b = self.feeding(row, a, b, section)
        self.link("regulator", _name("regulator", number), a, b, phases + "N", {"configuration": config})

    def transformer(self, number:str, a:str, b:str, phases:str, section:dict) -> None:
        # pylint: disable=too-many-arguments,too-many-positional-arguments,too-many-locals
        row = self.dev["CYMTRANSFORMER"].get(number)
        if row is None:
            raise CymeError(f"transformer '{number}' is not in CYMTRANSFORMER")
        ident = row.get("EquipmentId")
        eq = self.eq["CYMEQTRANSFORMER"].get(ident)
        if eq is None:
            raise CymeError(f"transformer equipment '{ident}' is not in CYMEQTRANSFORMER")
        primary, secondary = _float(eq.get("PrimaryVoltageKVLL")), _float(eq.get("SecondaryVoltageKVLL"))
        if primary <= 0 or secondary <= 0:
            raise CymeError(f"transformer equipment '{ident}' has no rated voltages")
        code = _int(row.get("TransformerConnection"), _int(eq.get("TransformerConnection")))
        if _int(eq.get("PhaseType"), 2) == 1:
            connect = "SINGLE_PHASE"
        else:
            connect = TRANSFORMER_CONNECTIONS.get(code)
            if connect is None:
                self.note(f"transformers with connection {code} are converted as WYE_WYE")
                connect = "WYE_WYE"
        config = _name("transformer_configuration", f"{ident}_{connect}")
        if config not in self.objects:
            zpu = _float(eq.get("PosSeqImpedancePercent")) / 100
            xr = _float(eq.get("XRRatio"))
            r = zpu / math.sqrt(1 + xr*xr)
            x = r * xr
            if zpu <= 0:
                self.note(f"transformers with zero impedance get {SMALL_IMPEDANCE[0]}+{SMALL_IMPEDANCE[1]}j pu")
                r, x = SMALL_IMPEDANCE
            self.add("transformer_configuration", config, {"connect_type": connect,
                "power_rating": f"{_fmt(_float(eq.get('NominalRatingKVA')))} kVA",
                "primary_voltage": f"{_fmt(primary * 1000)} V", "secondary_voltage": f"{_fmt(secondary * 1000)} V",
                "resistance": f"{_fmt(r)} pu.Ohm", "reactance": f"{_fmt(x)} pu.Ohm"})
        if any(abs(_float(row.get(k), 100) - 100) > 1e-9 for k in ("PrimaryTapSettingPercent", "SecondaryTapSettingPercent")):
            self.note("transformer tap settings other than 100% are not converted")
        a, b = self.feeding(row, a, b, section)
        self.link("transformer", _name("transformer", number), a, b,
            phases if connect == "DELTA_DELTA" else phases + "N", {"configuration": config}, secondary / primary)

    #
    # Shunt devices
    #
    def capacitor(self, device:dict, node:str) -> None:
        number = device.get("DeviceNumber")
        row = self.dev["CYMSHUNTCAPACITOR"].get(number)
        if row is None:
            raise CymeError(f"shunt capacitor '{number}' is not in CYMSHUNTCAPACITOR")
        kvar = {x: _float(row.get(f"KVAR{x}")) for x in "ABC"}
        if not any(kvar.values()) and _float(row.get("KVARABC")):
            kvar = {x: _float(row.get("KVARABC")) / 3 for x in "ABC"}
        if any(_float(row.get(f"SwitchedKVAR{x}")) for x in "ABC"):
            self.note("switched capacitor banks (SwitchedKVARA-C) are not converted")
        letters = "".join(x for x in "ABC" if kvar[x] > 0)
        if not letters:
            self.note("shunt capacitors without kVAR not added")
            return
        delta = _int(row.get("ConnectionConfiguration")) in (2, 3, 4)
        state = "CLOSED" if _int(row.get("Status")) == 0 else "OPEN"
        if state == "OPEN":
            self.note("shunt capacitors with a Status other than 0 are open")
        values = {"phases": letters + ("" if delta else "N"), "phases_connected": letters + ("D" if delta else "N"),
            "cap_nominal_voltage": f"{_fmt(_float(row.get('KVLN')) * 1000)} V", "control": "MANUAL"}
        for x in letters:
            values[f"capacitor_{x}"] = f"{_fmt(kvar[x] * 1000)} VAr"
            values[f"switch{x}"] = state
        self.children.append({"class": "powerflow.capacitor", "name": _name("capacitor", number), "parent": node, **values})

    def load_model(self) -> Any:
        """The load model whose customer load rows are converted"""
        ids = sorted({row.get("LoadModelId") for row in self.t["CYMCUSTOMERLOAD"]}, key=lambda x: (x is None, str(x)))
        if len(ids) <= 1:
            return ids[0] if ids else None
        names = {row.get("LoadModelId"): row.get("LoadModelName") for row in self.t["CYMLOADMODEL"]}
        chosen = next((x for x in ids if str(names.get(x, "")).upper() == "DEFAULT"), ids[0])
        self.note(f"customer loads of load model {chosen} ({names.get(chosen, '')}) converted; {len(ids) - 1} other load model(s) not converted")
        return chosen

    def load(self, device:dict, node:str, phases:str, share:float=1.0, suffix:str="") -> None:
        # pylint: disable=too-many-arguments,too-many-positional-arguments,too-many-locals,too-many-branches
        number = device.get("DeviceNumber")
        if not hasattr(self, "_model"):
            self._model = self.load_model() # pylint: disable=attribute-defined-outside-init
            self._classes = _index(self.t["CYMCONSUMERCLASS"], "ConsumerClassId") # pylint: disable=attribute-defined-outside-init
            self._rows = {} # pylint: disable=attribute-defined-outside-init
            for row in self.t["CYMCUSTOMERLOAD"]:
                if row.get("LoadModelId") == self._model:
                    self._rows.setdefault(row.get("DeviceNumber"), []).append(row)
        delta = _int(self.dev["CYMLOAD"].get(number, {}).get("ConnectionConfiguration")) in (2, 3, 4)
        parts: dict[str,dict[str,complex]] = {}
        for row in self._rows.get(number, []):
            if not _float(row.get("LoadValue1")) and not _float(row.get("LoadValue2")):
                continue
            if _int(row.get("Status")) != 0:
                self.note("customer loads with a Status other than 0 are not converted")
                continue
            code = _int(row.get("Phase"), 7)
            names = DELTA.get(code, []) if delta else list(PHASES.get(code, ""))
            names = [x for x in names if all(y in phases for y in x)]
            if not names:
                self.note("customer loads on phases their section does not have are not converted")
                continue
            s, per_volt = self.load_value(row)
            fractions = self.zip_fractions(row.get("ConsumerClassId"))
            for x in names:
                kinds = parts.setdefault(x, {})
                for kind, (fp, fq) in fractions.items():
                    va, pv = kinds.get(kind, (0j, 0j))
                    scale = share / len(names)
                    kinds[kind] = (va + complex(s.real * fp, s.imag * fq) * scale,
                        pv + complex(per_volt.real * fp, per_volt.imag * fq) * scale)
        if not parts:
            return
        letters = "".join(x for x in "ABC" if any(x in y for y in parts))
        self.children.append({"class": "powerflow.load", "name": _name("load", number) + suffix, "parent": node,
            "phases": letters + ("" if delta else "N"), "_load": parts, "_delta": delta})

    def load_value(self, row:dict) -> tuple[complex,complex]:
        """Power of a customer load row, VA, and the power per volt of phase voltage of a load given in amps, VA/V"""
        kind = _int(row.get("LoadValueType"))
        v1, v2 = _float(row.get("LoadValue1")), _float(row.get("LoadValue2"))
        if kind == 0:
            return complex(v1, v2) * 1000, 0j
        pf = v2 / 100 if abs(v2) > 1 else v2
        sign = -1 if pf < 0 else 1
        pf = min(abs(pf), 1.0)
        if kind == 1:
            return complex(v1 * pf, sign * v1 * math.sqrt(1 - pf*pf)) * 1000, 0j
        if kind == 2:
            return complex(v1, sign * v1 / pf * math.sqrt(1 - pf*pf) if pf > 0 else 0.0) * 1000, 0j
        if kind == 3:
            return 0j, complex(v1 * pf, sign * v1 * math.sqrt(1 - pf*pf))
        raise CymeError(f"load '{row.get('DeviceNumber')}' has LoadValueType {kind}, which is not known")

    def zip_fractions(self, ident:Any) -> dict[str,tuple[float,float]]:
        """Constant power, current, and impedance fractions of real and reactive power"""
        row = self._classes.get(ident)
        if row is None or "ConstantPowerP_P" not in row:
            self.note("customer loads without a consumer class with ZIP fractions are constant power")
            return {"power": (1.0, 1.0)}
        if _int(row.get("IsExponentialModel")):
            self.note("exponential load models are converted as constant power")
            return {"power": (1.0, 1.0)}
        result = {}
        for part, (kp, kq) in (("power", ("ConstantPowerP_P", "ConstantPowerP_Q")),
                ("current", ("ConstantCurrentI_P", "ConstantCurrentI_Q")),
                ("admittance", ("ConstantImpedanceZ_P", "ConstantImpedanceZ_Q"))):
            result[part] = [_float(row.get(kp)) / 100, _float(row.get(kq)) / 100]
        for k in (0, 1):
            total = sum(v[k] for v in result.values())
            if total <= 0:
                result["power"][k] = 1.0
            else:
                for v in result.values():
                    v[k] /= total
        return {k: tuple(v) for k, v in result.items()}

def finish_loads(objects:list[dict]) -> None:
    """Write the load parts at the nominal voltage of each load"""
    for obj in objects:
        parts = obj.pop("_load", None)
        delta = obj.pop("_delta", False)
        if parts is None:
            continue
        vnom = float(obj["nominal_voltage"].split()[0])
        for x, kinds in parts.items():
            v = cmath.rect(vnom * (math.sqrt(3) if delta else 1.0), math.radians(ANGLES[x]))
            total = {kind: va + pv * abs(v) for kind, (va, pv) in kinds.items()}
            if total.get("power"):
                obj[f"constant_power_{x}"] = f"{_complex(total['power'])} VA"
            if total.get("current"):
                obj[f"constant_current_{x}"] = f"{_complex((total['current'] / v).conjugate())} A"
            if total.get("admittance"):
                obj[f"constant_impedance_{x}"] = f"{_complex(abs(v)**2 / total['admittance'].conjugate())} Ohm"

def build(tables:dict[str,list[dict]], voltage:float|None=None) -> tuple[list[dict],list[str]]:
    """Convert the tables of a CYME database into `module powerflow` objects

    Arguments
    ---------
    - `tables`: the tables (`read_tables()`)
    - `voltage`: nominal line to line voltage of the sources, kV (default:
      from the source equipment, else the equipment nearest the head
      node)

    Returns
    -------
    - `list[dict]`: property dicts with `class` and `name`, nodes first
    - `list[str]`: notes on the data that was not converted

    Exceptions
    ----------
    - `CymeError`: a device or equipment row is missing, or a value is
      not valid
    """
    builder = _Builder(tables, voltage)
    objects, notes = builder.build()
    finish_loads(objects)
    return objects, notes
