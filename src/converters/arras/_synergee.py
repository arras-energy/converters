# pylint: disable=line-too-long,too-many-lines
# (the code tables in the docstring are kept one row per line)
"""@private SynerGEE (Synergi Electric) model database reader

`read_tables(path, warehouse)` reads the tables of a SynerGEE Electric
model database and its equipment warehouse, two Microsoft Access files
(`.mdb`), with the pure-Python `access-parser` package. `build(tables)`
converts them into the property dicts of `module powerflow` objects (the
classes of gridlabd's powerflow module, as `arras-powerflow` registers
them) and notes on the data that was not converted.
`converters.arras.synergee.read()` calls both; SynerGEE is an input format
only. SynerGEE Electric is the former name of DNV's Synergi Electric; the
database layout is the same.

Database layout
---------------

The model database holds the feeders (`InstFeeders`), the nodes (`Node`),
and the sections (`InstSection`), each joining a from node to a to node
on a set of phases with a conductor (`PhaseConductorId`,
`NeutralConductorId`) and a pole configuration (`ConfigurationId`). The
devices of a section are rows of the device tables (`InstSwitches`,
`InstFuses`, `InstBreakers`, `InstReclosers`, `InstRegulators`,
`InstPrimaryTransformers`, `InstCapacitors`, `InstLargeCust`) that name
the section (`SectionId`); a series device is at the section's from node
when its `NearFromNode` is 1, else at its to node. The section loads are
the rows of `Loads`. The warehouse database holds the equipment that the
devices name: `DevConductors`, `DevConfig`, `DevTransformers`,
`DevRegulators`, `DevSwitches`. Columns are read by name. A table may be
in either database; the warehouse's equipment tables are used when it
has them.

Length units are given by `SAI_Control.LengthUnits` (model) and
`SAI_Equ_Control.LengthUnits` (warehouse), and the column suffixes name
the unit kind: `_SUL` small (in or mm), `_MUL` medium (ft or m), `_LUL`
and `_PerLUL` long (mile, kft, or km):

| `LengthUnits` | SUL | MUL | LUL |
| ------------- | --- | --- | --- |
| `English2` | in | ft | mile |
| `English`, `English1` | in | ft | kft |
| `Metric` | mm | m | km |

Impedances are in ohm per LUL, conductor GMRs in MUL, diameters in SUL,
and susceptances in uS per LUL (NREL DiTTo's Synergi reader).

Codes
-----

| Field | Values |
| ----- | ------ |
| `SectionPhases` | four positions, phase 1, 2, 3 and neutral; a blank is a missing phase (`"A CN"` is phases A and C with the neutral) |
| `ConnectedPhases` | the phase letters of `SAI_Control.Phase1`-`Phase3` (`A`, `B`, `C`) |
| transformer connection codes | `YG` grounded wye, `Y` wye, `D` delta: `YG`/`Y`-`YG`/`Y` `WYE_WYE`, `D`-`YG` `DELTA_GWYE`, `D`-`D` `DELTA_DELTA` |
| regulator `RegulatorConfiguration` | `YG`, `Y` `WYE_WYE`; `OD` (open delta) `OPEN_DELTA_ABBC` |
| `Loads.LocationToModelSpotLoads` | `C` the middle of the section, `F`/`S` its from node, `T`/`E` its to node (assumption: `C` is the only code in the sample database) |
| `LoadConnectionPhaseGnd` | 1 phase to ground (wye), 0 phase to phase (delta: phase 1 AB, phase 2 BC, phase 3 CA, an assumption) |
| `PositionCode` | 0: phase 1, 2, 3 on the positions 1, 2, 3 of the configuration (the only code in the sample database) |

Conversion
----------

- The source of a feeder is the node named after it (`FeederId`), a
  `SWING` node at its nominal voltage (`NominalKvll`) times
  `BusVoltageLevel / SAI_Control.VoltageFactor` (with
  `ByPhVoltLevelPh1`-`Ph3` and `ByPhVoltDegPh1`-`Ph3` when
  `UseByPhVoltLevel` is set).
- Nodes become `node` objects named `node_ID`, with the phases of the
  links that reach them (and `N` when one of them has it) and the nominal
  voltage carried from the sources through the transformers.
- A section becomes its line between its series devices, in series from
  its from node to its to node through added nodes `node_SECTION_K`; an
  open end (`IsFromEndOpen`, `IsToEndOpen`) is an open switch
  (`switch_SECTION_from`, `_to`). Every link is turned to start at the end
  nearer a source, so that transformers and regulators are fed from their
  primary side. A section of zero length without devices is not added:
  its ends are one node.
- Lines on bare conductors (`ConductorType` `Bare`) whose impedance is
  not given (`ActualImpedance` 0) become `overhead_line` objects whose
  `line_configuration` names the phase and neutral conductors
  (`overhead_line_conductor`: `CableGMR_MUL`, `CableResistance_PerLUL`
  else `PosSequenceResistance_PerLUL`, `Diameter_SUL`) and a
  `line_spacing` from the positions of the section's configuration
  (`DevConfig`, at `AveHeightAboveGround_MUL`); the line matrices come
  from Carson's equations in `arras-powerflow`. Phase 2 and 3 conductors
  are `PhaseConductor2Id` and `PhaseConductor3Id` when
  `IdenticalPhaseConductors` is 0.
- Other lines (cables, conductors with `ActualImpedance` 1) take the
  matrix form of the conductor's sequence impedances and susceptances
  (self `(2 Z1 + Z0)/3`, mutual `(Z0 - Z1)/3`; Z0 = Z1 when the zero
  sequence impedance is 0), as `underground_line` objects for cables
  (`Conc`, `SepN`) and `overhead_line` objects otherwise.
- Switches and breakers become `switch`, fuses `fuse`, and reclosers
  `recloser` objects, open when the database says so (`SwitchIsOpen`,
  `BreakerIsOpen`, `FuseIsOpen`, `RecloserIsOpen`).
- Primary transformers become `transformer` objects with a
  `transformer_configuration` of their type (`DevTransformers`: rating,
  rated voltages, impedance and resistance, and the connection codes,
  those of the device when it has them); `UseInstanceImpedance` takes the
  device's impedance. The high side is at the section's from node when
  `HighSideNearFromNode` is 1.
- Regulators become `regulator` objects with a `regulator_configuration`
  of their type (`DevRegulators`: `NumberOfTaps`,
  `RaiseAndLowerMaxPercentage`, `PTRatio`, `CTRating`, `IsTypeA`) and
  settings (forward voltage, band width, and R and X dials, in volts on
  the PT secondary): `Control MANUAL` at `TapPositionPhase1`-`3` when
  `ManualTapOperation` is set, else `LINE_DROP_COMP` when an R or X dial
  is set, else `OUTPUT_VOLTAGE` (band center and width times the PT
  ratio), with `dwell_time` `TimeDelaySec` and `time_delay`
  `TapChangeSec`. A bypassed or switched off regulator is a closed
  switch, an open one an open switch.
- Shunt capacitors become `capacitor` objects (`control MANUAL`, the
  fixed kVAR of each phase) under the node at the section's to node.
- Section loads (`Loads`) become `load` objects: spot loads at their
  location, distributed loads as in Kersting's exact lumped load model
  (two thirds a quarter of the way along the section from the source
  end, one third at its far end), with the constant impedance and
  current percentages of their section (`PercentSpotLoadConstImpedance`,
  ...) and the rest constant power, the current and impedance at the
  nominal voltage and angle of the phase. Large customer loads
  (`InstLargeCust`) are spot loads at their `LoadPct` with their own
  percentages.

- Node phases that no closed path on that phase joins to a source, with
  the switch states of the database, are not added, nor are the open
  devices next to them: the power flow fails on an island without a
  swing node. The notes give their count.

What gridlabd's powerflow cannot hold, or this reader does not convert,
is reported in the notes: source impedances, distribution transformers
(`InstDTrans`; the section loads are on the primary), generators (with
their count and kW), switched capacitor modules, transformer taps and tap
changers, regulator impedances, conductors missing from the warehouse
(whose lines become closed switches), node coordinates, and so on.
"""

import cmath
import math
import os
from typing import Any

from converters.arras._cyme import _name, _float, _int, _fmt, _complex, finish_loads, ANGLES

class SynergeeError(Exception):
    """A SynerGEE database cannot be read or is not valid"""

MODEL_TABLES = [
    "SAI_Control", "InstFeeders", "Node", "InstSection", "Loads",
    "InstSwitches", "InstBreakers", "InstFuses", "InstReclosers", "InstProtectiveDevices",
    "InstRegulators", "InstPrimaryTransformers", "InstCapacitors", "InstLargeCust",
    "InstDTrans", "InstGenerators", "InstDGens", "InstMotors", "InstSubstationTransformers",
    "InstSeriesReactors", "InstSeriesCapacitors", "InstShuntReactors",
]
"""Tables read from the model database"""

WAREHOUSE_TABLES = [
    "SAI_Equ_Control", "DevConductors", "DevConfig", "DevTransformers", "DevRegulators", "DevSwitches",
]
"""Tables read from the warehouse database"""

NOT_CONVERTED = {
    "InstDTrans": "distribution transformers (InstDTrans; the section loads are on the primary)",
    "InstGenerators": "generators (InstGenerators)",
    "InstDGens": "distributed generators (InstDGens)",
    "InstMotors": "motors (InstMotors)",
    "InstSubstationTransformers": "substation transformers (InstSubstationTransformers)",
    "InstSeriesReactors": "series reactors (InstSeriesReactors)",
    "InstSeriesCapacitors": "series capacitors (InstSeriesCapacitors)",
    "InstShuntReactors": "shunt reactors (InstShuntReactors)",
}
"""Device tables that are not converted -> name (for notes)"""

UNITS = {
    "english2": (1.0, 1.0, 1.0),
    "english1": (1.0, 1.0, 1000/5280),
    "english": (1.0, 1.0, 1000/5280),
    "metric": (1/25.4, 1/0.3048, 1/1.609344),
}
"""`LengthUnits` -> (in per SUL, ft per MUL, mile per LUL)"""

CABLES = ("CONC", "SEPN")
"""Conductor types that are cables"""

SWITCHES = {
    "InstSwitches": ("switch", "switch", "SwitchIsOpen"),
    "InstBreakers": ("switch", "breaker", "BreakerIsOpen"),
    "InstFuses": ("fuse", "fuse", "FuseIsOpen"),
    "InstReclosers": ("recloser", "recloser", "RecloserIsOpen"),
    "InstProtectiveDevices": ("switch", "protective_device", None),
}
"""Switching device table -> (class, name prefix, open column)"""

SERIES = list(SWITCHES) + ["InstRegulators", "InstPrimaryTransformers"]
"""Device tables of series devices"""

FREQUENCY = 60.0
"""Hz, for susceptance -> capacitance (`SAI_Control.Frequency` when set)"""

SMALL_RESISTANCE = 0.0001
"""pu resistance given to a transformer without resistance (as `_cyme`)"""

DELTA = {"A": "AB", "B": "BC", "C": "CA"}
"""Phase of a phase to phase load -> phase pair (assumption)"""

#
# Database
#
def _open(path:str) -> Any:
    try:
        from access_parser import AccessParser # pylint: disable=import-outside-toplevel
    except ImportError as err:
        raise SynergeeError("reading SynerGEE databases needs the 'access-parser' package (pip install access-parser)") from err
    try:
        return AccessParser(path)
    except Exception as err: # pylint: disable=broad-exception-caught
        # access-parser raises assorted errors on files that are not Access databases
        raise SynergeeError(f"'{path}' is not a Microsoft Access database ({type(err).__name__}: {err})") from err

def _tables(db:Any, path:str, names:list[str]) -> dict[str,list[dict[str,Any]]]:
    catalog = {name.upper(): name for name in db.catalog}
    tables = {}
    for name in names:
        if name.upper() not in catalog:
            continue
        try:
            columns = db.parse_table(catalog[name.upper()])
        except Exception as err: # pylint: disable=broad-exception-caught
            raise SynergeeError(f"unable to read table {name} of '{path}' ({type(err).__name__}: {err})") from err
        keys = list(columns or {})
        count = max((len(columns[k]) for k in keys), default=0)
        tables[name] = [{k: columns[k][n] if n < len(columns[k]) else None for k in keys} for n in range(count)]
    return tables

def has_tables(path:str, names:tuple[str,...]=("InstSection", "Node")) -> bool:
    """Whether a file is an Access database with the given tables (a
    SynerGEE model database by default)"""
    try:
        db = _open(path)
    except SynergeeError:
        return False
    catalog = {name.upper() for name in db.catalog}
    return all(name.upper() in catalog for name in names)

def find_warehouse(path:str) -> str|None:
    """The warehouse database of a model database: the model database
    itself when it holds `DevConductors`, else a file named
    `Warehouse.mdb` (any case) in its folder, else `None`"""
    if has_tables(path, ("DevConductors",)):
        return path
    folder = os.path.dirname(os.path.abspath(path))
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return None
    for name in names:
        if name.lower() == "warehouse.mdb":
            return os.path.join(folder, name)
    return None

def read_tables(path:str, warehouse:str|None=None) -> dict[str,list[dict[str,Any]]]:
    """Read the tables of a SynerGEE model database and its warehouse, as
    lists of rows

    The model tables (`MODEL_TABLES`) are read from `path`, the equipment
    tables (`WAREHOUSE_TABLES`) from `warehouse`, and from `path` when the
    warehouse does not have them. Tables that are in neither database are
    missing from the result.

    Exceptions
    ----------
    - `SynergeeError`: `access-parser` is not installed, a file is not an
      Access database, the model database has no `InstSection` table, or
      no warehouse is given or found (`find_warehouse()`)
    """
    db = _open(path)
    if "INSTSECTION" not in {name.upper() for name in db.catalog}:
        raise SynergeeError(f"'{path}' is not a SynerGEE model database (it has no InstSection table)")
    tables = _tables(db, path, MODEL_TABLES + WAREHOUSE_TABLES)
    if warehouse is None:
        warehouse = find_warehouse(path)
        if warehouse is None:
            raise SynergeeError(f"'{path}' has no equipment tables and no Warehouse.mdb is next to it: give the warehouse database")
    if os.path.abspath(warehouse) != os.path.abspath(path):
        found = _tables(_open(warehouse), warehouse, WAREHOUSE_TABLES)
        if "DevConductors" not in found:
            raise SynergeeError(f"'{warehouse}' is not a SynerGEE warehouse database (it has no DevConductors table)")
        tables.update(found)
    return tables

#
# Helpers
#
def _str(value:Any) -> str:
    return "" if value is None else str(value).strip()

def _index(rows:list[dict], key:str) -> dict[str,dict]:
    result = {}
    for row in rows:
        result.setdefault(_str(row.get(key)), row)
    return result

def _units(control:list[dict]) -> tuple[float,float,float]:
    kind = _str((control or [{}])[0].get("LengthUnits")).lower() or "english2"
    if kind not in UNITS:
        raise SynergeeError(f"length units '{kind}' are not known (use {', '.join(UNITS)})")
    return UNITS[kind]

class _Builder:
    """Conversion state of one database (one method per SynerGEE device kind)"""
    # pylint: disable=too-many-instance-attributes,too-many-public-methods,missing-function-docstring
    # pylint: disable=too-many-arguments,too-many-positional-arguments,too-many-locals,too-many-branches

    def __init__(self, tables:dict[str,list[dict]], voltage:float|None):
        self.t = {name: tables.get(name) or [] for name in MODEL_TABLES + WAREHOUSE_TABLES}
        self.voltage = voltage
        self.objects: dict[str,dict] = {}
        self.notes: list[str] = []
        self.links: list[dict] = []     # link objects, before node phases are known
        self.children: list[dict] = []  # loads and capacitors
        self.config_numbers: dict[tuple,str] = {}
        self.node: dict[str,str] = {}
        control = self.t["SAI_Control"][0] if self.t["SAI_Control"] else {}
        self.model_units = _units(self.t["SAI_Control"])
        self.equipment_units = _units(self.t["SAI_Equ_Control"] or self.t["SAI_Control"])
        self.frequency = _float(control.get("Frequency")) or FREQUENCY
        self.voltage_factor = _float(control.get("VoltageFactor")) or 120.0
        labels = [_str(control.get(f"Phase{k}")).upper() or "ABC"[k-1] for k in (1, 2, 3)]
        self.labels = {label: "ABC"[k] for k, label in enumerate(labels)}
        self.conductors = self.equipment("DevConductors", "ConductorName")
        self.configs = self.equipment("DevConfig", "ConfigName")
        self.transformer_types = self.equipment("DevTransformers", "TransformerName")
        self.regulator_types = self.equipment("DevRegulators", "RegulatorName")
        self.switch_types = self.equipment("DevSwitches", "SwitchName")
        self.sections = _index(self.t["InstSection"], "SectionId")
        self.rank: dict[str,int] = {}
        self.generation = [0, 0.0]   # large customer generators not converted, and their kW

    def equipment(self, table:str, key:str) -> dict[str,dict]:
        """Equipment rows by name (the first of rows with the same name)"""
        result: dict[str,dict] = {}
        differ = 0
        for row in self.t[table]:
            name = _str(row.get(key))
            if name in result:
                differ += result[name] != row
            else:
                result[name] = row
        if differ:
            self.note(f"{table} has {differ} row(s) whose name an earlier row has, with other values: the first is used")
        return result

    def note(self, text:str) -> None:
        if text not in self.notes:
            self.notes.append(text)

    def add(self, oclass:str, name:str, values:dict) -> str:
        if name in self.objects:
            raise SynergeeError(f"two objects are named '{name}'")
        self.objects[name] = {"class": f"powerflow.{oclass}", "name": name, **values}
        return name

    def phases(self, text:Any) -> str:
        """Phases of a `ConnectedPhases` value"""
        return "".join(x for x in "ABC" if x in {self.labels.get(c) for c in _str(text).upper()})

    #
    # Topology
    #
    def build(self) -> tuple[list[dict],list[str]]:
        # pylint: disable=too-many-statements
        sections = self.t["InstSection"]
        if not sections:
            raise SynergeeError("the database has no sections")
        devices: dict[str,list[tuple[str,dict]]] = {}
        for table in SERIES + ["InstCapacitors", "InstLargeCust"]:
            for row in self.t[table]:
                devices.setdefault(_str(row.get("SectionId")), []).append((table, row))
        loads: dict[str,list[dict]] = {}
        for row in self.t["Loads"]:
            loads.setdefault(_str(row.get("SectionId")), []).append(row)
        for table, text in NOT_CONVERTED.items():
            if self.t[table]:
                self.note(f"{text} not converted: {len(self.t[table])}")

        # sources: the node named after each feeder
        adjacent: dict[str,list[str]] = {}
        for row in sections:
            a, b = _str(row.get("FromNodeId")), _str(row.get("ToNodeId"))
            adjacent.setdefault(a, []).append(b)
            adjacent.setdefault(b, []).append(a)
        feeders = {_str(row.get("FeederId")): row for row in self.t["InstFeeders"] if _str(row.get("FeederId"))}
        if not feeders:
            raise SynergeeError("the database has no feeders (InstFeeders)")
        swing = [x for x in feeders if x in adjacent]
        for name in feeders:
            if name not in adjacent:
                self.note(f"feeder '{name}' has no node named after it: it has no source")
        if not swing:
            raise SynergeeError("no feeder has a node named after it (the source of the feeder)")

        # distance from the sources, which turns every link
        queue = list(swing)
        for node in queue:
            self.rank.setdefault(node, len(self.rank))
        while queue:
            nxt = []
            for node in queue:
                for other in adjacent.get(node, []):
                    if other not in self.rank:
                        self.rank[other] = len(self.rank)
                        nxt.append(other)
            queue = nxt
        for node in adjacent:
            self.rank.setdefault(node, len(self.rank))

        # sections of zero length without devices or loads: their ends are one node
        parent = {node: node for node in adjacent}
        def find(node):
            while parent[node] != node:
                parent[node] = parent[parent[node]]
                node = parent[node]
            return node
        merged = 0
        for row in sections:
            sid = _str(row.get("SectionId"))
            if _float(row.get("SectionLength_MUL")) <= 0 and sid not in devices and sid not in loads \
                    and not _int(row.get("IsFromEndOpen")) and not _int(row.get("IsToEndOpen")):
                a, b = find(_str(row.get("FromNodeId"))), find(_str(row.get("ToNodeId")))
                if a != b:
                    if self.rank[b] < self.rank[a]:
                        a, b = b, a
                    parent[b] = a
                merged += 1
        if merged:
            self.note(f"{merged} section(s) of zero length not added: their ends are one node")
        self.node = {node: _name("node", find(node)) for node in adjacent}
        unconnected = len([row for row in self.t["Node"] if _str(row.get("NodeId")) not in adjacent])
        if unconnected:
            self.note(f"{unconnected} node(s) without sections not added")
        if self.t["Node"]:
            self.note("node coordinates not converted")

        for row in sections:
            sid = _str(row.get("SectionId"))
            if _float(row.get("SectionLength_MUL")) <= 0 and sid not in devices and sid not in loads \
                    and not _int(row.get("IsFromEndOpen")) and not _int(row.get("IsToEndOpen")):
                continue
            self.section(row, devices.get(sid, []), loads.get(sid, []))
        sections_of = {_str(row.get("SectionId")) for row in sections}
        orphans = sum(len(rows) for sid, rows in devices.items() if sid not in sections_of) \
            + sum(len(rows) for sid, rows in loads.items() if sid not in sections_of)
        if orphans:
            self.note(f"{orphans} device(s) and load(s) on sections that are not in InstSection not converted")

        # phases that no closed path on that phase joins to a source are
        # not added (the power flow fails on an island without a swing node)
        self.prune([self.node[x] for x in swing])

        # nominal voltages, from the sources through the transformers
        nominal = {}
        graph: dict[str,list[tuple[str,float]]] = {}
        for link in self.links:
            ratio = link.pop("_ratio", 1.0)
            graph.setdefault(link["from"], []).append((link["to"], ratio))
            graph.setdefault(link["to"], []).append((link["from"], 1/ratio))
        queue = []
        set_voltages = {}
        for name in swing:
            node = self.node[name]
            nominal[node], set_voltages[node] = self.source(feeders[name])
            queue.append(node)
        default = nominal[queue[0]]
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
            self.note(f"{len(isolated)} node(s) not connected to a source get the nominal voltage of the first source")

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
                "nominal_voltage": f"{_fmt(nominal.get(name, default))} V"}
            if name in set_voltages:
                values["bustype"] = "SWING"
                for x, value in (set_voltages[name] or {}).items():
                    if x in values["phases"]:
                        values[f"voltage_{x}"] = f"{_complex(value)} V"
            self.objects[name] = {"class": "powerflow.node", "name": name, **values}
        for link in self.links:
            self.objects[link["name"]] = link
        for child in self.children:
            child.setdefault("nominal_voltage", f"{_fmt(nominal.get(child['parent'], default))} V")
            self.objects[child["name"]] = child
        # nodes first, then configurations, links, and children
        rank = {"powerflow.node": 0, "powerflow.load": 3, "powerflow.capacitor": 3}
        objects = sorted(self.objects.values(), key=lambda x: rank.get(x["class"],
            2 if x.get("from") else 1))
        return objects, self.notes

    def reach(self, sources:Any, closed_only:bool=False) -> set[tuple[str,str]]:
        """Node phases joined to the sources by links on that phase (closed
        links only, or all)"""
        graph: dict[tuple[str,str],list[tuple[str,str]]] = {}
        for link in self.links:
            if closed_only and link.get("status") == "OPEN":
                continue
            for x in "ABC":
                if x in link["phases"]:
                    graph.setdefault((link["from"], x), []).append((link["to"], x))
                    graph.setdefault((link["to"], x), []).append((link["from"], x))
        found = {(node, x) for node in sources for x in "ABC"}
        queue = list(found)
        while queue:
            nxt = []
            for key in queue:
                for other in graph.get(key, []):
                    if other not in found:
                        found.add(other)
                        nxt.append(other)
            queue = nxt
        return found

    def prune(self, sources:list[str]) -> None:
        """Remove the link and load phases that no closed path joins to a
        source (a link keeps a phase when both its ends are supplied on it)"""
        found = self.reach(sources, closed_only=True)
        removed = set()
        links = []
        for link in self.links:
            keep = "".join(x for x in link["phases"] if x == "N" or ((link["from"], x) in found and (link["to"], x) in found))
            for x in "ABC":
                if x in link["phases"] and x not in keep:
                    removed.update(key for key in ((link["from"], x), (link["to"], x)) if key not in found)
                    for key in (f"phase_{x}_state", f"phase_{x}_status", f"tap_pos_{x}"):
                        link.pop(key, None)
            if keep.strip("N"):
                link["phases"] = keep
                links.append(link)
        children = []
        for child in self.children:
            node = child["parent"]
            if "_load" in child:
                parts = {pair: kinds for pair, kinds in child["_load"].items() if all((node, x) in found for x in pair)}
                removed.update((node, x) for pair in child["_load"] for x in pair if pair not in parts)
                if not parts:
                    continue
                child["_load"] = parts
                child["phases"] = "".join(x for x in "ABC" if any(x in pair for pair in parts)) + ("" if child["_delta"] else "N")
            else:
                letters = "".join(x for x in child["phases"] if x in "ABC" and (node, x) in found)
                removed.update((node, x) for x in child["phases"] if x in "ABC" and x not in letters)
                if not letters:
                    continue
                for x in "ABC":
                    if x not in letters:
                        child.pop(f"capacitor_{x}", None)
                        child.pop(f"switch{x}", None)
                child["phases"] = letters + ("" if child.get("_cap_delta") else "N")
                child["phases_connected"] = letters + ("D" if child.get("_cap_delta") else "N")
            children.append(child)
        if removed:
            self.note(f"{len(removed)} node phase(s) are not supplied with the switch states of the database (open devices, or sections without the phase between them and a source): they are not added, with the open devices next to them, since the power flow cannot solve them")
        self.links, self.children = links, children

    def source(self, feeder:dict) -> tuple[float,dict|None]:
        """Nominal line to neutral voltage of a feeder (V), and the voltages
        of its source when they are not the nominal voltages"""
        kv = self.voltage or _float(feeder.get("NominalKvll"))
        if kv <= 0:
            raise SynergeeError(f"feeder '{_str(feeder.get('FeederId'))}' has no nominal voltage (NominalKvll): give the voltage")
        vnom = kv * 1000 / math.sqrt(3)
        if any(_float(feeder.get(k)) for k in ("PosSequenceResistance", "PosSequenceReactance", "ZeroSequenceResistance", "ZeroSequenceReactance")):
            self.note("source impedances not converted: the swing nodes hold the source voltage")
        if _int(feeder.get("UseByPhVoltLevel")):
            levels = {x: (_float(feeder.get(f"ByPhVoltLevelPh{k}")) or self.voltage_factor, _float(feeder.get(f"ByPhVoltDegPh{k}"), ANGLES[x]))
                for k, x in enumerate("ABC", 1)}
        else:
            level = _float(feeder.get("BusVoltageLevel")) or self.voltage_factor
            levels = {x: (level, ANGLES[x]) for x in "ABC"}
        if all(abs(v - self.voltage_factor) < 1e-9 and abs(a - ANGLES[x]) < 1e-3 for x, (v, a) in levels.items()):
            return vnom, None
        return vnom, {x: cmath.rect(vnom * v / self.voltage_factor, math.radians(a)) for x, (v, a) in levels.items()}

    #
    # Sections
    #
    def section(self, row:dict, devices:list[tuple[str,dict]], loads:list[dict]) -> None:
        # pylint: disable=too-many-locals,too-many-branches,too-many-statements
        sid = _str(row.get("SectionId"))
        raw = row.get("SectionPhases") or "ABCN"
        text = str(raw).ljust(4)
        phases = "".join("ABC"[k] for k in range(3) if text[k].strip())
        neutral = bool(text[3].strip())
        if not phases:
            raise SynergeeError(f"section '{sid}' has no phases ({raw!r})")
        a_id, b_id = _str(row.get("FromNodeId")), _str(row.get("ToNodeId"))
        forward = self.rank[a_id] <= self.rank[b_id]

        # series items along the section, from its from node
        near = [(t, d) for t, d in devices if t in SERIES and _int(d.get("NearFromNode"))]
        far = [(t, d) for t, d in devices if t in SERIES and not _int(d.get("NearFromNode"))]
        items: list[tuple[str,Any]] = []
        if _int(row.get("IsFromEndOpen")):
            items.append(("open", "from"))
        items += near
        # the line, in parts at the points where loads are
        points = set()
        spot, distributed = [], []
        def has_load(row, key):
            return any(_float(row.get(key.format(k=k, q=q))) for k in (1, 2, 3) for q in ("Kw", "Kvar"))
        for load in loads:
            if not has_load(load, "Phase{k}{q}"):
                continue
            if _int(load.get("IsSpotLoad"), 1):
                where = _str(load.get("LocationToModelSpotLoads")).upper() or "C"
                if where not in ("C", "F", "S", "T", "E"):
                    self.note(f"spot loads with LocationToModelSpotLoads '{where}' are placed at their section's to node")
                    where = "T"
                spot.append((load, where))
                if where == "C":
                    points.add(0.5)
            else:
                distributed.append(load)
                points.add(0.25 if forward else 0.75)
        for _, device in [(t, d) for t, d in devices if t == "InstLargeCust"]:
            if has_load(device, "LoadPhase{k}{q}") and _int(device.get("CustomerIsOn"), 1):
                spot.append((device, "C"))
                points.add(0.5)
            else:
                self.large_customer(device, "", phases, row)
        cuts = [0.0] + sorted(points) + [1.0]
        line_items = [("line", (cuts[k], cuts[k+1], f"_{k+1}" if k else "")) for k in range(len(cuts) - 1)]
        items += line_items
        items += far
        if _int(row.get("IsToEndOpen")):
            items.append(("open", "to"))

        nodes = [self.node[a_id]] + [_name("node", f"{sid}_{k}") for k in range(1, len(items))] + [self.node[b_id]]
        # node at each point along the line, from the section's from node
        at = {}
        first = items.index(line_items[0])
        for k, (_, (start, _, _)) in enumerate(line_items):
            at[start] = nodes[first + k]
        at[1.0] = nodes[first + len(line_items)]
        if not forward:
            items = items[::-1]
            nodes = nodes[::-1]
        for k, (kind, value) in enumerate(items):
            a, b = nodes[k], nodes[k+1]
            if kind == "line":
                start, stop, suffix = value
                self.line(row, a, b, phases, neutral, stop - start, suffix)
            elif kind == "open":
                self.link("switch", _name("switch", f"{sid}_{value}"), a, b, phases + "N",
                    {**{f"phase_{x}_state": "OPEN" for x in phases}, "status": "OPEN"})
            elif kind in SWITCHES:
                self.switch(kind, value, a, b, phases)
            elif kind == "InstRegulators":
                self.regulator(value, a, b, phases)
            elif kind == "InstPrimaryTransformers":
                # the high side is at the section's from node when HighSideNearFromNode is set
                high_first = bool(_int(value.get("HighSideNearFromNode"), 1)) == forward
                self.transformer(value, a, b, phases, high_first)

        # shunt devices and loads
        ends = {"F": self.node[a_id], "S": self.node[a_id], "T": self.node[b_id], "E": self.node[b_id], "C": at.get(0.5)}
        for load, where in spot:
            if "LoadPhase1Kw" in load:
                self.large_customer(load, ends[where], phases, row)
            else:
                if _int(row.get("SpotLoadIsOff")):
                    self.note("spot loads of sections whose spot loads are off (SpotLoadIsOff) not converted")
                    continue
                self.load(load, ends[where], phases, row, True)
        for load in distributed:
            quarter = at[0.25] if forward else at[0.75]
            far_end = self.node[b_id] if forward else self.node[a_id]
            self.load(load, quarter, phases, row, False, 2/3, "")
            self.load(load, far_end, phases, row, False, 1/3, "_end")
        for table, device in devices:
            if table == "InstCapacitors":
                self.capacitor(device, self.node[b_id], phases)

    def link(self, oclass:str, name:str, a:str, b:str, phases:str, values:dict, ratio:float=1.0) -> None:
        if name in self.objects or any(x["name"] == name for x in self.links):
            raise SynergeeError(f"two objects are named '{name}'")
        self.links.append({"class": f"powerflow.{oclass}", "name": name, "from": a, "to": b,
            "phases": phases, **values, "_ratio": ratio})

    #
    # Lines
    #
    def line(self, row:dict, a:str, b:str, phases:str, neutral:bool, share:float, suffix:str) -> None:
        sid = _str(row.get("SectionId"))
        length = _float(row.get("SectionLength_MUL")) * self.model_units[1] * share
        conductor = self.conductors.get(_str(row.get("PhaseConductorId")))
        if conductor is None:
            missing = self.missing.setdefault(_str(row.get("PhaseConductorId")), [set(), 0.0])
            missing[0].add(sid)
            missing[1] += length
            self.link("switch", _name("switch", sid) + suffix, a, b, phases + "N", {"status": "CLOSED"})
            return
        cable = _str(conductor.get("ConductorType")).upper() in CABLES
        oclass = "underground_line" if cable else "overhead_line"
        if not cable and not _int(conductor.get("ActualImpedance")) and _str(conductor.get("ConductorType")).upper() == "BARE":
            config = self.geometric_configuration(row, phases, neutral)
        else:
            config = None
        if config is None:
            config = self.matrix_configuration(_str(row.get("PhaseConductorId")), conductor)
        self.link(oclass, _name(oclass, sid) + suffix, a, b, phases + "N",
            {"length": f"{_fmt(length)} ft", "configuration": config})

    @property
    def missing(self) -> dict[str,list]:
        if not hasattr(self, "_missing"):
            self._missing: dict[str,list] = {} # pylint: disable=attribute-defined-outside-init
        return self._missing

    def conductor(self, ident:str) -> str|None:
        """`overhead_line_conductor` of a bare conductor (`None` when it is not in the warehouse)"""
        name = _name("overhead_line_conductor", ident)
        if name not in self.objects:
            eq = self.conductors.get(ident)
            if eq is None:
                return None
            sul, mul, lul = self.equipment_units
            gmr = _float(eq.get("CableGMR_MUL")) * mul
            if gmr <= 0:
                gmr = _float(eq.get("Diameter_SUL")) * sul / 12 / 2 * math.exp(-0.25)
                self.note("conductors without a GMR (CableGMR_MUL) take that of a solid conductor of their diameter")
            if gmr <= 0:
                raise SynergeeError(f"conductor '{ident}' has no GMR and no diameter")
            resistance = (_float(eq.get("CableResistance_PerLUL")) or _float(eq.get("PosSequenceResistance_PerLUL"))) / lul
            values = {"geometric_mean_radius": f"{_fmt(gmr)} ft",
                "resistance": f"{_fmt(resistance)} Ohm/mile",
                "diameter": f"{_fmt(_float(eq.get('Diameter_SUL')) * sul)} in"}
            if _float(eq.get("ContinuousCurrentRating")) > 0:
                values["rating.summer.continuous"] = f"{_fmt(_float(eq.get('ContinuousCurrentRating')))} A"
            if _float(eq.get("InterruptCurrentRating")) > 0:
                values["rating.summer.emergency"] = f"{_fmt(_float(eq.get('InterruptCurrentRating')))} A"
            self.add("overhead_line_conductor", name, values)
        return name

    def geometric_configuration(self, row:dict, phases:str, neutral:bool) -> str|None:
        """`line_configuration` of an overhead line from its conductors and
        configuration (`None` when its configuration is not in the
        warehouse)"""
        config_id = _str(row.get("ConfigurationId"))
        config = self.configs.get(config_id)
        if config is None:
            self.note("overhead lines whose configuration is not in the warehouse (DevConfig) take the matrix form of their conductor's sequence impedances")
            return None
        if _int(row.get("UseEquivSpacing")):
            self.note("overhead lines on bare conductors take the positions of their configuration (DevConfig); equivalent spacings (UseEquivSpacing) are not used")
        if _int(row.get("PositionCode")):
            self.note("sections with a PositionCode other than 0 have their phases on the positions 1, 2, 3 in the order A, B, C")
        identical = _int(row.get("IdenticalPhaseConductors"), 1)
        ids = {x: _str(row.get("PhaseConductorId" if identical or x == "A" else f"PhaseConductor{'ABC'.index(x) + 1}Id")) for x in phases}
        neutral_id = _str(row.get("NeutralConductorId")) if neutral else ""
        conductors = {x: self.conductor(ident) for x, ident in ids.items()}
        if not all(conductors.values()):
            self.note("overhead lines whose phase 2 or 3 conductor is not in the warehouse take the phase 1 conductor")
            conductors = {x: value or self.conductor(ids["A"] if "A" in ids else _str(row.get("PhaseConductorId"))) for x, value in conductors.items()}
        neutral_name = self.conductor(neutral_id) if neutral_id else None
        if neutral_id and neutral_name is None:
            self.note("overhead lines whose neutral conductor is not in the warehouse have no neutral conductor")
        height = _float(row.get("AveHeightAboveGround_MUL")) * self.model_units[1]
        spacing = self.spacing(config_id, config, phases, neutral_name is not None, height)
        key = (tuple(conductors.get(x) for x in "ABC"), neutral_name, spacing)
        if key not in self.config_numbers:
            name = f"line_configuration_{len(self.config_numbers) + 1}"
            self.config_numbers[key] = name
            values = {f"conductor_{x}": conductors[x] for x in phases}
            if neutral_name:
                values["conductor_N"] = neutral_name
            values["spacing"] = spacing
            self.add("line_configuration", name, values)
        return self.config_numbers[key]

    def spacing(self, ident:str, config:dict, phases:str, neutral:bool, height:float) -> str:
        """`line_spacing` of a configuration with the phases on its positions"""
        name = _name("line_spacing", f"{ident}_{phases}{'N' if neutral else ''}_{_fmt(height)}")
        if name in self.objects:
            return name
        mul = self.equipment_units[1]
        where = {x: (_float(config.get(f"Position{k}_X_MUL")) * mul, _float(config.get(f"Position{k}_Y_MUL")) * mul)
            for k, x in enumerate("ABC", 1) if x in phases}
        if neutral:
            where["N"] = (_float(config.get("Neutral_X_MUL")) * mul, _float(config.get("Neutral_Y_MUL")) * mul)
        values = {}
        for x, y in ("AB", "BC", "AC", "AN", "BN", "CN"):
            if x in where and y in where:
                distance = math.dist(where[x], where[y])
                if distance <= 0:
                    raise SynergeeError(f"configuration '{ident}' has two conductors at the same position")
                values[f"distance_{x}{y}"] = f"{_fmt(distance)} ft"
        for x, (_, y) in where.items():
            values[f"distance_{x}E"] = f"{_fmt(height + y)} ft"
        self.add("line_spacing", name, values)
        return name

    def matrix_configuration(self, ident:str, eq:dict) -> str:
        """`line_configuration` in matrix form from a conductor's sequence impedances"""
        name = _name("line_configuration", ident)
        if name in self.objects:
            return name
        lul = self.equipment_units[2]
        z1 = complex(_float(eq.get("PosSequenceResistance_PerLUL")), _float(eq.get("PosSequenceReactance_PerLUL"))) / lul
        z0 = complex(_float(eq.get("ZeroSequenceResistance_PerLUL")), _float(eq.get("ZeroSequenceReactance_PerLUL"))) / lul
        if z0.real <= 0 < z1.real:
            self.note("conductors without a zero sequence resistance take their positive sequence impedance as their zero sequence impedance")
            z0 = z1
        if abs(z1) <= 0:
            raise SynergeeError(f"conductor '{ident}' has no positive sequence impedance")
        b1, b0 = _float(eq.get("PosSequenceAdmittance_PerLUL")) / lul, _float(eq.get("ZeroSequenceAdmittance_PerLUL")) / lul
        if b0 <= 0:
            b0 = b1
        to_c = 1e3 / (2 * math.pi * self.frequency)   # uS -> nF
        values = {}
        for i in range(3):
            for j in range(3):
                z = (2*z1 + z0)/3 if i == j else (z0 - z1)/3
                c = (2*b1 + b0)/3 if i == j else (b0 - b1)/3
                values[f"z{i+1}{j+1}"] = f"{_complex(z)} Ohm/mile"
                values[f"c{i+1}{j+1}"] = f"{_fmt(c * to_c)} nF/mile"
        if _float(eq.get("ContinuousCurrentRating")) > 0:
            values["rating.summer.continuous"] = f"{_fmt(_float(eq.get('ContinuousCurrentRating')))} A"
        self.add("line_configuration", name, values)
        return name

    #
    # Switching devices
    #
    def switch(self, table:str, row:dict, a:str, b:str, phases:str) -> None:
        oclass, prefix, column = SWITCHES[table]
        opened = bool(_int(row.get(column))) if column else False
        if column is None:
            self.note("protective devices (InstProtectiveDevices) are closed switches")
        values = {}
        if oclass == "fuse":
            for x in phases:
                values[f"phase_{x}_status"] = "BLOWN" if opened else "GOOD"
        else:
            for x in phases:
                values[f"phase_{x}_state"] = "OPEN" if opened else "CLOSED"
        values["status"] = "OPEN" if opened else "CLOSED"
        self.link(oclass, _name(prefix, _str(row.get("UniqueDeviceId"))), a, b, phases + "N", values)

    #
    # Regulators and transformers
    #
    def regulator(self, row:dict, a:str, b:str, phases:str) -> None:
        # pylint: disable=too-many-locals,too-many-statements
        ident = _str(row.get("UniqueDeviceId"))
        have = self.phases(row.get("ConnectedPhases")) or phases
        have = "".join(x for x in have if x in phases) or phases
        if _int(row.get("IsOpen")):
            self.note("open regulators are open switches")
            self.link("switch", _name("regulator", ident), a, b, phases + "N",
                {**{f"phase_{x}_state": "OPEN" for x in phases}, "status": "OPEN"})
            return
        if _int(row.get("IsBypassed")) or not _int(row.get("RegulatorIsOn"), 1):
            self.note("bypassed and switched off regulators are closed switches")
            self.link("switch", _name("regulator", ident), a, b, phases + "N", {"status": "CLOSED"})
            return
        kind = _str(row.get("RegulatorType"))
        eq = self.regulator_types.get(kind)
        if eq is None:
            raise SynergeeError(f"regulator type '{kind}' of regulator '{ident}' is not in DevRegulators")
        connection = _str(row.get("RegulatorConfiguration")).upper() or _str(eq.get("ConnectionCode")).upper()
        if connection in ("YG", "Y", ""):
            connect = "WYE_WYE"
        elif connection == "OD":
            connect = "OPEN_DELTA_ABBC"
        else:
            self.note(f"regulators with connection '{connection}' are converted as WYE_WYE")
            connect = "WYE_WYE"
        pt = _float(eq.get("PTRatio")) or _float(row.get("PTRatioOverrideValue")) or 1.0
        ct = _float(row.get("CTRatingOverrideValue")) if _int(row.get("OverrideCTRating")) else _float(eq.get("CTRating"))
        index = {x: k for k, x in enumerate("ABC", 1)}
        first = have[0] if not _str(row.get("GangOperatingPhase")) else (self.phases(row.get("GangOperatingPhase")) or have[0])
        k = index[first]
        setting = _float(row.get(f"ForwardVoltageSettingPhase{k}")) or self.voltage_factor
        width = _float(row.get(f"ForwardBWDialPhase{k}")) or 2.0
        dials = {(x, d): _float(row.get(f"Forward{d.upper()}DialPhase{index[x]}")) for x in have for d in ("r", "x")}
        manual = bool(_int(row.get("ManualTapOperation")))
        if manual:
            control = "MANUAL"
        elif any(dials.values()):
            control = "LINE_DROP_COMP"
        else:
            control = "OUTPUT_VOLTAGE"
        scale = 1.0 if control == "LINE_DROP_COMP" else pt
        taps = max(1, _int(eq.get("NumberOfTaps"), 32) // 2)
        bank = len(have) > 1 and bool(_int(row.get("TapsAreGangOperated")))
        values = {"connect_type": connect,
            "band_center": f"{_fmt(setting * scale)} V", "band_width": f"{_fmt(width * scale)} V",
            "time_delay": f"{_fmt(_float(row.get('TapChangeSec')) or 2.0)} s",
            "dwell_time": f"{_fmt(_float(row.get('TimeDelaySec')))} s",
            "raise_taps": str(taps), "lower_taps": str(taps),
            # gridlabd's regulation is the fraction of the voltage, though
            # published in %
            "regulation": _fmt((_float(eq.get("RaiseAndLowerMaxPercentage")) or 10.0) / 100),
            "power_transducer_ratio": _fmt(pt), "Control": control,
            "Type": "A" if _int(eq.get("IsTypeA")) else "B",
            "control_level": "BANK" if bank else "INDIVIDUAL"}
        values["CT_phase"] = values["PT_phase"] = first if bank else have
        if ct > 0:
            values["current_transducer_ratio"] = _fmt(ct)
        for x in have:
            values[f"tap_pos_{x}"] = str(_int(row.get(f"TapPositionPhase{index[x]}")))
            for d in ("r", "x"):
                if dials[(x, d)]:
                    values[f"compensator_{d}_setting_{x}"] = f"{_fmt(dials[(x, d)])} V"
        if _str(row.get("ReverseSensingMode")).upper() not in ("", "NR"):
            self.note("regulator reverse sensing modes are not converted")
        if _float(eq.get("PercentZOnRegulatorBase")):
            self.note("regulator impedances (PercentZOnRegulatorBase) not converted")
        if manual:
            self.note("regulators with ManualTapOperation keep their tap positions (Control MANUAL)")
        config = self.add("regulator_configuration", _name("regulator_configuration", ident), values)
        self.link("regulator", _name("regulator", ident), a, b, have + "N", {"configuration": config})

    def transformer(self, row:dict, a:str, b:str, phases:str, high_first:bool) -> None:
        # pylint: disable=too-many-locals
        ident = _str(row.get("UniqueDeviceId"))
        kind = _str(row.get("TransformerType"))
        eq = self.transformer_types.get(kind)
        if eq is None:
            raise SynergeeError(f"transformer type '{kind}' of transformer '{ident}' is not in DevTransformers")
        high, low = _float(eq.get("HighSideRatedKv")), _float(eq.get("LowSideRatedKv"))
        if high <= 0 or low <= 0:
            raise SynergeeError(f"transformer type '{kind}' has no rated voltages")
        codes = (_str(row.get("HighSideConnectionCode")).upper() or _str(eq.get("HighVoltageConnectionCode")).upper(),
            _str(row.get("LowSideConnectionCode")).upper() or _str(eq.get("LowVoltageConnectionCode")).upper())
        wye = ("YG", "Y")
        if not _int(eq.get("IsThreePhaseUnit"), 1) or len(phases) == 1:
            connect = "SINGLE_PHASE"
        elif codes[0] in wye and codes[1] in wye:
            connect = "WYE_WYE"
        elif codes[0] == "D" and codes[1] in wye:
            connect = "DELTA_GWYE"
        elif codes == ("D", "D"):
            connect = "DELTA_DELTA"
        else:
            self.note(f"transformers with connection {'-'.join(codes)} are converted as WYE_WYE")
            connect = "WYE_WYE"
        if _int(row.get("UseInstanceImpedance")):
            zpu, rpu = _float(row.get("PercentImpedance")) / 100, _float(row.get("PercentResistance")) / 100
        else:
            zpu, rpu = _float(eq.get("PercentImpedance")) / 100, _float(eq.get("PercentResistance")) / 100
        if zpu <= 0:
            raise SynergeeError(f"transformer '{ident}' has no impedance")
        xpu = math.sqrt(max(zpu*zpu - rpu*rpu, 0.0))
        if rpu <= 0:
            # gridlabd's powerflow needs a resistance
            self.note(f"transformers without resistance get {_fmt(SMALL_RESISTANCE)} pu")
            rpu = SMALL_RESISTANCE
        primary, secondary = (high, low) if high_first else (low, high)
        if not high_first:
            self.note("transformers fed from their low voltage side step the voltage up")
        config = _name("transformer_configuration", f"{kind}_{connect}_{'HL' if high_first else 'LH'}" + (f"_{ident}" if _int(row.get("UseInstanceImpedance")) else ""))
        if config not in self.objects:
            self.add("transformer_configuration", config, {"connect_type": connect,
                "power_rating": f"{_fmt(_float(eq.get('TransformerRatedKva')))} kVA",
                "primary_voltage": f"{_fmt(primary * 1000)} V", "secondary_voltage": f"{_fmt(secondary * 1000)} V",
                "resistance": f"{_fmt(rpu)} pu.Ohm", "reactance": f"{_fmt(xpu)} pu.Ohm"})
        if abs(_float(row.get("TapSetting"), 1.0) - 1.0) > 1e-9:
            self.note("transformer tap settings (TapSetting) are not converted")
        if _int(eq.get("EnableLoadTapChanger")):
            self.note("transformer load tap changers are not converted")
        if _int(eq.get("EnableTertiary")):
            self.note("transformer tertiary windings are not converted")
        self.link("transformer", _name("transformer", ident), a, b,
            phases if connect == "DELTA_DELTA" else phases + "N", {"configuration": config}, secondary / primary)

    #
    # Shunt devices
    #
    def capacitor(self, row:dict, node:str, phases:str) -> None:
        ident = _str(row.get("UniqueDeviceId"))
        kvar = {x: _float(row.get(f"FixedKvarPhase{k}")) for k, x in enumerate("ABC", 1)}
        if any(_float(row.get(f"Module{k}KvarPerPhase")) for k in (1, 2, 3)):
            self.note("switched capacitor modules (Module1KvarPerPhase ...) are not converted")
        connected = self.phases(row.get("ConnectedPhases")) or phases
        letters = "".join(x for x in "ABC" if kvar[x] > 0 and x in connected and x in phases)
        if not letters:
            self.note("shunt capacitors without fixed kVAR on their phases not added")
            return
        delta = _str(row.get("ConnectionType")).upper().startswith("D")
        self.note("shunt capacitors are rated at the nominal voltage of their node")
        values = {"phases": letters + ("" if delta else "N"), "phases_connected": letters + ("D" if delta else "N"),
            "control": "MANUAL", "_cap_delta": delta}
        for x in letters:
            values[f"capacitor_{x}"] = f"{_fmt(kvar[x] * 1000)} VAr"
            values[f"switch{x}"] = "CLOSED"
        self.children.append({"class": "powerflow.capacitor", "name": _name("capacitor", ident), "parent": node, **values})

    def zip_parts(self, z:float, i:float) -> dict[str,tuple[float,float]]:
        z, i = max(z, 0.0) / 100, max(i, 0.0) / 100
        if z + i > 1:
            z, i = z / (z + i), i / (z + i)
        result = {"power": (1 - z - i,) * 2, "current": (i, i), "admittance": (z, z)}
        return {k: v for k, v in result.items() if v[0] > 0}

    def add_load(self, name:str, node:str, values:dict[str,complex], delta:bool, fractions:dict[str,tuple[float,float]], phases:str, share:float) -> None:
        parts: dict[str,dict[str,tuple[complex,complex]]] = {}
        for x, s in values.items():
            if not s:
                continue
            pair = DELTA[x] if delta else x
            if not all(y in phases for y in pair):
                self.note("loads on phases their section does not have are not converted")
                continue
            kinds = parts.setdefault(pair, {})
            for kind, (fp, fq) in fractions.items():
                va, pv = kinds.get(kind, (0j, 0j))
                kinds[kind] = (va + complex(s.real * fp, s.imag * fq) * share, pv)
        if not parts:
            return
        letters = "".join(x for x in "ABC" if any(x in y for y in parts))
        self.children.append({"class": "powerflow.load", "name": name, "parent": node,
            "phases": letters + ("" if delta else "N"), "_load": parts, "_delta": delta})

    def load(self, row:dict, node:str, phases:str, section:dict, spot:bool, share:float=1.0, suffix:str="") -> None:
        sid = _str(row.get("SectionId"))
        kind = "Spot" if spot else "Dist"
        fractions = self.zip_parts(_float(section.get(f"Percent{kind}LoadConstImpedance")), _float(section.get(f"Percent{kind}LoadConstCurrent")))
        if _int(section.get(f"UseCustClass{kind}LoadIzpq")):
            self.note("section loads take the ZIP percentages of their section, also when they should take those of their customer class")
        values = {x: complex(_float(row.get(f"Phase{k}Kw")), _float(row.get(f"Phase{k}Kvar"))) * 1000 for k, x in enumerate("ABC", 1)}
        delta = not _int(section.get("LoadConnectionPhaseGnd"), 1)
        self.add_load(_name("load", sid) + suffix, node, values, delta, fractions, phases, share)

    def large_customer(self, row:dict, node:str, phases:str, section:dict) -> None:
        ident = _str(row.get("UniqueDeviceId"))
        kw = sum(_float(row.get(f"GenPhase{k}Kw")) for k in (1, 2, 3)) or _float(row.get("GenTotalKw"))
        if kw and _int(row.get("GenerationIsOn"), 1):
            self.generation[0] += 1
            self.generation[1] += kw * _float(row.get("GenPct"), 100.0) / 100
        if not _int(row.get("CustomerIsOn"), 1):
            return
        scale = _float(row.get("LoadPct"), 100.0) / 100
        values = {x: complex(_float(row.get(f"LoadPhase{k}Kw")), _float(row.get(f"LoadPhase{k}Kvar"))) * 1000 * scale for k, x in enumerate("ABC", 1)}
        fractions = self.zip_parts(_float(row.get("LoadPctConstZ")), _float(row.get("LoadPctConstI")))
        delta = not _int(row.get("LoadConnectionPhaseGnd"), _int(section.get("LoadConnectionPhaseGnd"), 1))
        self.add_load(_name("load", ident), node, values, delta, fractions, phases, 1.0)

def _finish_capacitors(objects:list[dict]) -> None:
    for obj in objects:
        delta = obj.pop("_cap_delta", None)
        if delta is not None:
            vnom = float(obj["nominal_voltage"].split()[0])
            obj["cap_nominal_voltage"] = f"{_fmt(vnom * (math.sqrt(3) if delta else 1.0))} V"

def build(tables:dict[str,list[dict]], voltage:float|None=None) -> tuple[list[dict],list[str]]:
    """Convert the tables of a SynerGEE database into `module powerflow` objects

    Arguments
    ---------
    - `tables`: the tables (`read_tables()`)
    - `voltage`: nominal line to line voltage of the sources, kV (default:
      `NominalKvll` of each feeder)

    Returns
    -------
    - `list[dict]`: property dicts with `class` and `name`, nodes first
    - `list[str]`: notes on the data that was not converted

    Exceptions
    ----------
    - `SynergeeError`: there are no sections or feeders, an equipment row is
      missing, or a value is not valid
    """
    builder = _Builder(tables, voltage)
    objects, notes = builder.build()
    if builder.generation[0]:
        notes.append(f"large customer generation (InstLargeCust) not converted: {builder.generation[0]} generator(s), {_fmt(round(builder.generation[1], 1))} kW")
    if builder.missing:
        count = sum(len(n) for n, _ in builder.missing.values())
        feet = sum(x for _, x in builder.missing.values())
        notes.append(f"conductors not in the warehouse (DevConductors): {', '.join(sorted(builder.missing))}; their {count} section(s), {_fmt(round(feet))} ft, are closed switches")
    finish_loads(objects)
    _finish_capacitors(objects)
    return objects, notes
