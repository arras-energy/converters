# pylint: disable=too-many-lines,line-too-long
"""@private PowSyBl IIDM network reader

`load_iidm(text)` reads a PowSyBl IIDM network written as XML (`.xiidm`,
`.iidm`) or JSON (`.jiidm`) into the JSON layout (lists of element dicts
under plural keys, child objects under their tag); `iidm_to_ppc(network)`
converts it into a PYPOWER `ppc` dict of plain lists plus notes on what
was not converted. `converters.arras.powsybl` and
`converters.arras.dynawo` call them.

The conversion follows the IIDM grid model of powsybl-core
(https://powsybl.readthedocs.io/projects/powsybl-core, MPL-2.0; checked
against IIDM 1.18 files written by pypowsybl 1.17) on a 100 MVA base:

  - buses are the configured buses of bus-breaker voltage levels and the
    groups of nodes of node-breaker voltage levels, joined by closed
    switches (and internal connections); a node group is a bus when it
    holds a busbar section or two or more terminals; buses are numbered
    from 1 in file order, and their base voltage is the nominal voltage of
    their voltage level;
  - an element is connected when its terminal names a bus (`bus`,
    `bus1`, ...; `connectableBus` alone means disconnected) or its node is
    in a bus; disconnected injections are dropped and disconnected
    branches are out of service;
  - lines: `r`, `x` in per unit of the side 2 nominal voltage, with a tap
    ratio of nominal voltages when the sides differ; equal shunt
    susceptances at both ends of a line between equal nominal voltages
    are the branch charging, other line shunts become bus shunts;
  - two-winding transformers: the ideal transformer is on side 1 and the
    magnetizing admittance and series impedance on side 2 (IIDM); the
    PYPOWER ratio is `Vn2 / (rho Vn1)` with `rho = ratedU2/ratedU1` times
    the current steps' `rho`, the shift is minus the phase tap changer's
    `alpha`, the steps' `r`, `x`, `g`, `b` corrections (percent) are
    applied, and the magnetizing admittance becomes the equivalent bus
    shunt at side 1 (its per unit value over the ratio squared);
  - three-winding transformers: a star bus at `ratedU0` and one branch
    from each winding to it, as a two-winding transformer;
  - generators: `targetP`, the voltage target (`localTargetV`, the
    regulation `targetValue`, or the older `targetV`) over the nominal
    voltage of the regulated bus, and reactive limits (the extremes of a
    capability curve); voltage regulating generators make their bus PV;
  - loads are constant power bus loads, and batteries too unless they
    regulate voltage (then they are generators); linear and
    non-linear shunt compensators at their current section count (the
    accumulated values of the last section in service, for non-linear
    ones), static
    var compensators in voltage mode as generators with `bMin`, `bMax`
    times the nominal voltage squared as limits, and in reactive power
    mode as loads;
  - boundary (dangling) lines: a branch to a boundary bus, with `g`, `b`
    as a bus shunt at the network side; the bus of an unpaired line holds
    its `p0`, `q0` load and generation; paired lines (tie lines) share
    one boundary bus;
  - HVDC lines with VSC or LCC converter stations become `dcline` rows
    from the rectifier to the inverter, with `Pt` from the converter loss
    factors and the line resistance, VSC voltage or reactive power
    targets, and LCC reactive power from the power factor;
  - the slack bus is the bus of the `slackTerminal` extension, else the
    bus of the largest voltage regulating generator of each island;
    islands without a voltage regulating generator are not solved (bus
    type 4).

What the PYPOWER format cannot hold is reported in the notes and dropped:
names, voltage dependent loads, regulating tap changers and shunts (fixed at their current step), remote
voltage regulation (made local, at the remote target in per unit),
detailed DC networks, and operational limits other than the permanent
limit.
"""

import json
import math
import xml.etree.ElementTree as ET
from typing import Any

class IidmError(ValueError):
    """Raised for an unreadable IIDM network"""

BASE_MVA = 100.0
"""System MVA base"""

VMAX, VMIN = 1.1, 0.9
"""Bus voltage limits when the voltage level gives none (pu)"""

SINGLE = {"busBreakerTopology", "nodeBreakerTopology", "minMaxReactiveLimits",
    "reactiveCapabilityCurve", "voltageRegulation", "terminalRef", "regulatingTerminal",
    "ratioTapChanger", "phaseTapChanger", "ratioTapChanger1", "ratioTapChanger2",
    "ratioTapChanger3", "phaseTapChanger1", "phaseTapChanger2", "phaseTapChanger3",
    "shuntLinearModel", "shuntNonLinearModel", "zipModel", "exponentialModel", "generation",
    "currentLimits", "currentLimits1", "currentLimits2", "currentLimits3",
    "apparentPowerLimits", "apparentPowerLimits1", "apparentPowerLimits2",
    "activePowerLimits", "activePowerLimits1", "activePowerLimits2",
    "slackTerminal", "pccTerminal", "voltageLevelRef"}
"""XML child tags that the JSON layout holds as one object"""

PLURAL = {"bus": "buses", "switch": "switches", "battery": "batteries"}

#
# file -> JSON layout
#
def _plural(tag:str) -> str:
    if tag in PLURAL:
        return PLURAL[tag]
    if tag[-1].isdigit():
        return _plural(tag[:-1]) + tag[-1]
    return tag + "s"

def _local(tag:str) -> str:
    return tag.rsplit("}", 1)[-1].split(":")[-1]

def _element(elem:ET.Element) -> dict:
    out:dict[str,Any] = dict(elem.attrib)
    if "nodes" in out and isinstance(out["nodes"], str):
        out["nodes"] = [int(x) for x in out["nodes"].replace(",", " ").split()]
    text = (elem.text or "").strip()
    if text and not list(elem):
        out["_text"] = text
    for child in elem:
        tag = _local(child.tag)
        value = _element(child)
        if tag in SINGLE:
            out[tag] = value
        else:
            out.setdefault(_plural(tag), []).append(value)
    return out

def load_iidm(text:str) -> dict:
    """The network of an IIDM file (XML or JSON) in the JSON layout

    Exceptions
    ----------
    - `IidmError`: the text is neither an IIDM XML nor an IIDM JSON network
    """
    start = text.lstrip()[:1]
    if start == "{":
        try:
            data = json.loads(text)
        except ValueError as err:
            raise IidmError(f"not JSON ({err})") from err
        if not isinstance(data, dict) or "substations" not in data and "lines" not in data \
                and "networks" not in data and "version" not in data:
            raise IidmError("not an IIDM network")
        return data
    try:
        root = ET.fromstring(text)
    except ET.ParseError as err:
        raise IidmError(f"not XML ({err})") from err
    if _local(root.tag) != "network":
        raise IidmError(f"root element is '{_local(root.tag)}', not 'network'")
    data = _element(root)
    namespace = root.tag[1:].split("}")[0] if root.tag.startswith("{") else ""
    data["version"] = namespace.rsplit("/", 1)[-1].replace("_", ".") if "/iidm/" in namespace else ""
    return data

#
# values
#
def _num(elem:dict|None, key:str, default:float=math.nan) -> float:
    if elem is None:
        return default
    value = elem.get(key)
    if value is None or value == "":
        return default
    try:
        return float(value)
    except (TypeError, ValueError) as err:
        raise IidmError(f"{elem.get('id', '?')}: {key} '{value}' is not a number") from err

def _bool(elem:dict|None, key:str, default:bool=False) -> bool:
    if elem is None or key not in elem:
        return default
    value = elem[key]
    return value if isinstance(value, bool) else str(value).lower() == "true"

def zb1(vn:float) -> float:
    """Base impedance at a nominal voltage (ohm)"""
    return vn ** 2 / BASE_MVA

def _ok(value:float) -> bool:
    return not math.isnan(value)

def _or(*values:float) -> float:
    for value in values:
        if _ok(value):
            return value
    return math.nan

class _Union:
    """Union-find of hashable keys"""
    def __init__(self):
        self.parent:dict[Any,Any] = {}
    def find(self, key):
        """Representative of the set of `key`"""
        self.parent.setdefault(key, key)
        while self.parent[key] != key:
            self.parent[key] = self.parent[self.parent[key]]
            key = self.parent[key]
        return key
    def join(self, a, b):
        """Join the sets of `a` and `b`"""
        self.parent[self.find(a)] = self.find(b)

#
# network -> PYPOWER
#
INJECTIONS = ("generators", "loads", "batteries", "shuntCompensators", "staticVarCompensators",
    "vscConverterStations", "lccConverterStations", "boundaryLines", "danglingLines")
"""Voltage level element lists with one terminal"""

NOT_CONVERTED = ("dcNodes", "dcLines", "dcSwitches", "dcGrounds", "voltageSourceConverters",
    "lineCommutatedConverters", "groundings", "overloadManagementSystems")
"""Element lists that are not converted"""

class _Converter: # pylint: disable=too-many-instance-attributes
    """Conversion state"""

    def __init__(self, network:dict):
        self.network = network
        self.notes:list[str] = []
        self.counts:dict[str,int] = {}
        self.vls:dict[str,dict] = {}           # voltage level id -> voltage level
        self.subs:list[dict] = []
        self.lines:list[dict] = []
        self.ties:list[dict] = []
        self.hvdcs:list[dict] = []
        self.extensions:list[dict] = []
        self.unconverted:dict[str,int] = {}
        self._collect(network)
        self.terminal:dict[tuple,int] = {}     # (vl id, bus id or node) -> bus number
        self.buses:list[list] = []             # PYPOWER bus rows
        self.bus_names:list[str] = []          # IIDM bus id (or voltage level and node) of each bus
        self.gens:list[list] = []
        self.gen_ids:list[str] = []
        self.branches:list[list] = []
        self.dclines:list[list] = []
        self.element_bus:dict[str,int] = {}    # element id -> bus number (first terminal)
        self.regulating:set[int] = set()

    def note(self, key:str, count:int=1):
        """Count a note"""
        self.counts[key] = self.counts.get(key, 0) + count

    def _collect(self, net:dict):
        for sub in net.get("substations", []):
            self.subs.append(sub)
            for vl in sub.get("voltageLevels", []):
                self.vls[vl["id"]] = vl
        for vl in net.get("voltageLevels", []):   # voltage levels without a substation
            self.vls[vl["id"]] = vl
            self.subs.append({"id": "", "voltageLevels": [vl]})
        self.lines += net.get("lines", [])
        self.ties += net.get("tieLines", [])
        self.hvdcs += net.get("hvdcLines", [])
        self.extensions += net.get("extensions", [])
        for key in NOT_CONVERTED:
            if net.get(key):
                self.unconverted[key] = self.unconverted.get(key, 0) + len(net[key])
        for sub in net.get("networks", []):
            self._collect(sub)

    #
    # buses
    #
    def _new_bus(self, vl:dict, v:float=math.nan, angle:float=math.nan, name:str="") -> int:
        vn = _num(vl, "nominalV")
        if not _ok(vn) or vn <= 0:
            raise IidmError(f"voltage level '{vl.get('id')}' has no nominal voltage")
        vmax = _num(vl, "highVoltageLimit") / vn
        vmin = _num(vl, "lowVoltageLimit") / vn
        number = len(self.buses) + 1
        self.bus_names.append(name or vl.get("id", ""))
        self.buses.append([number, 1, 0.0, 0.0, 0.0, 0.0, 1,
            v / vn if _ok(v) and v > 0 else 1.0, angle if _ok(angle) else 0.0, vn, 1,
            vmax if _ok(vmax) else VMAX, vmin if _ok(vmin) else VMIN])
        return number

    def _bus_breaker(self, vl:dict, topo:dict):
        union = _Union()
        buses = topo.get("buses", [])
        for bus in buses:
            union.find(bus["id"])
        for switch in topo.get("switches", []):
            if not _bool(switch, "open"):
                union.join(switch["bus1"], switch["bus2"])
        numbers:dict[str,int] = {}
        for bus in buses:
            root = union.find(bus["id"])
            if root not in numbers:
                numbers[root] = self._new_bus(vl, _num(bus, "v"), _num(bus, "angle"), bus["id"])
            self.terminal[(vl["id"], bus["id"])] = numbers[root]

    def _node_breaker(self, vl:dict, topo:dict): # pylint: disable=too-many-locals
        union = _Union()
        for switch in topo.get("switches", []):
            union.find(int(switch["node1"]))
            union.find(int(switch["node2"]))
            if not _bool(switch, "open"):
                union.join(int(switch["node1"]), int(switch["node2"]))
        for conn in topo.get("internalConnections", []):
            union.join(int(conn["node1"]), int(conn["node2"]))
        busbars = {int(x["node"]) for x in topo.get("busbarSections", [])}
        # terminals of the voltage level, from its own elements and the
        # branches of the network that end in it
        terminals = [int(x["node"]) for key in INJECTIONS for x in vl.get(key, []) if "node" in x]
        for branch in self._branches_at(vl["id"]):
            for side in ("1", "2", "3"):
                if branch.get(f"voltageLevelId{side}") == vl["id"] and f"node{side}" in branch:
                    terminals.append(int(branch[f"node{side}"]))
        count:dict[int,int] = {}
        for node in terminals:
            root = union.find(node)
            count[root] = count.get(root, 0) + 1
        roots = {union.find(x) for x in busbars} | {x for x, n in count.items() if n >= 2}
        voltage = {}
        for bus in topo.get("buses", []):
            for node in bus.get("nodes", []):
                voltage[union.find(int(node))] = (_num(bus, "v"), _num(bus, "angle"))
        numbers:dict[Any,int] = {}
        for node in sorted(union.parent):
            root = union.find(node)
            if root in roots:
                if root not in numbers:
                    numbers[root] = self._new_bus(vl, *voltage.get(root, (math.nan, math.nan)), f"{vl['id']}_{root}")
                self.terminal[(vl["id"], node)] = numbers[root]

    def _branches_at(self, vl_id:str) -> list[dict]:
        out = []
        for sub in self.subs:
            out += [x for x in sub.get("twoWindingsTransformers", []) + sub.get("threeWindingsTransformers", [])
                if vl_id in (x.get("voltageLevelId1"), x.get("voltageLevelId2"), x.get("voltageLevelId3"))]
        out += [x for x in self.lines if vl_id in (x.get("voltageLevelId1"), x.get("voltageLevelId2"))]
        return out

    def bus_of(self, vl_id:str, elem:dict, side:str="") -> int|None:
        """Bus number of a terminal, `None` when disconnected"""
        if f"node{side}" in elem:
            return self.terminal.get((vl_id, int(elem[f"node{side}"])))
        bus = elem.get(f"bus{side}")
        if bus is None:
            return None
        return self.terminal.get((vl_id, bus))

    def vn(self, number:int) -> float:
        """Nominal voltage of a bus (kV)"""
        return self.buses[number-1][9]

    #
    # elements
    #
    def convert(self) -> tuple[dict,list[str]]:
        """The PYPOWER case and notes"""
        # pylint: disable=too-many-branches
        for sub in self.subs:
            for vl in sub.get("voltageLevels", []):
                if "busBreakerTopology" in vl:
                    self._bus_breaker(vl, vl["busBreakerTopology"])
                elif "nodeBreakerTopology" in vl:
                    self._node_breaker(vl, vl["nodeBreakerTopology"])
                else:
                    raise IidmError(f"voltage level '{vl.get('id')}' has no topology")
        boundary:dict[str,int] = {}
        paired = set()
        for tie in self.ties:
            for key in ("boundaryLineId1", "boundaryLineId2", "danglingLineId1", "danglingLineId2"):
                if key in tie:
                    paired.add(tie[key])
            if "boundaryLineId1" not in tie and "danglingLineId1" not in tie:
                self.note("tie lines in the IIDM 1.0-1.9 layout (half lines)")
        for sub in self.subs:
            for vl in sub.get("voltageLevels", []):
                self._injections(vl, boundary, paired)
            for tr in sub.get("twoWindingsTransformers", []):
                self._transformer(tr)
            for tr in sub.get("threeWindingsTransformers", []):
                self._three_winding(tr)
        for line in self.lines:
            self._line(line)
        self._hvdc()
        self._slack()
        for key, count in sorted(self.unconverted.items()):
            self.notes.append(f"{count} '{key}' element(s) not converted (detailed DC networks are not supported)")
        for key, count in self.counts.items():
            self.notes.append(f"{count} {key}" if count > 1 or not key[0].isdigit() else key)
        data = {"version": "2", "baseMVA": BASE_MVA, "bus": self.buses, "gen": self.gens,
            "branch": self.branches, "bus_name": self.bus_names}
        if self.dclines:
            data["dcline"] = self.dclines
        if not self.buses:
            raise IidmError("the network has no AC buses")
        return data, self.notes

    def _add_load(self, number:int, p:float, q:float):
        self.buses[number-1][2] += p if _ok(p) else 0.0
        self.buses[number-1][3] += q if _ok(q) else 0.0

    def _add_shunt(self, number:int, g:float, b:float):
        """Add a shunt in S at the nominal voltage of a bus"""
        vn2 = self.vn(number) ** 2
        self.buses[number-1][4] += g * vn2 if _ok(g) else 0.0
        self.buses[number-1][5] += b * vn2 if _ok(b) else 0.0

    def _regulation(self, elem:dict, vl:dict) -> tuple[bool,float,int|None]:
        """Whether an element regulates voltage, its target (pu of the
        regulated bus), and the regulated bus (None when local)"""
        reg = elem.get("voltageRegulation")
        if reg is not None:
            on = _bool(reg, "regulating") and reg.get("mode", "VOLTAGE") == "VOLTAGE"
            target = _or(_num(reg, "targetValue"), _num(elem, "localTargetV"), _num(elem, "targetV"))
            ref = reg.get("terminalRef")
        else:
            on = _bool(elem, "voltageRegulatorOn") or elem.get("regulationMode") == "VOLTAGE"
            target = _or(_num(elem, "targetV"), _num(elem, "voltageSetpoint"), _num(elem, "voltageSetPoint"),
                _num(elem, "localTargetV"))
            ref = elem.get("regulatingTerminal")
        remote = None
        vn = _num(vl, "nominalV")
        if ref is not None and ref.get("id") not in (None, elem.get("id")):
            remote = self._terminal_bus(ref)
            if remote is not None:
                vn = self.vn(remote)
        return on and _ok(target), target / vn if _ok(target) else 1.0, remote

    def _terminal_bus(self, ref:dict) -> int|None:
        """Bus of a terminal reference (`id`, `side`)"""
        if ref.get("id") in self.element_bus and not ref.get("side"):
            return self.element_bus[ref["id"]]
        for sub in self.subs:
            for vl in sub.get("voltageLevels", []):
                for key in INJECTIONS + ("busbarSections",):
                    for elem in vl.get(key, []):
                        if elem.get("id") == ref.get("id"):
                            return self.bus_of(vl["id"], elem)
                for elem in vl.get("nodeBreakerTopology", {}).get("busbarSections", []):
                    if elem.get("id") == ref.get("id"):
                        return self.terminal.get((vl["id"], int(elem["node"])))
            for elem in sub.get("twoWindingsTransformers", []) + sub.get("threeWindingsTransformers", []):
                if elem.get("id") == ref.get("id"):
                    side = {"ONE": "1", "TWO": "2", "THREE": "3"}.get(ref.get("side"), "1")
                    return self.bus_of(elem.get(f"voltageLevelId{side}"), elem, side)
        for elem in self.lines:
            if elem.get("id") == ref.get("id"):
                side = {"ONE": "1", "TWO": "2"}.get(ref.get("side"), "1")
                return self.bus_of(elem.get(f"voltageLevelId{side}"), elem, side)
        return None

    def _limits(self, elem:dict) -> tuple[float,float]:
        """Reactive power limits of a generator-like element"""
        mm = elem.get("minMaxReactiveLimits")
        if mm is not None:
            return _num(mm, "minQ", -9999.0), _num(mm, "maxQ", 9999.0)
        curve = elem.get("reactiveCapabilityCurve")
        if curve is not None and curve.get("points"):
            self.note("reactive capability curve(s) replaced by their extreme limits")
            return (min(_num(x, "minQ") for x in curve["points"]),
                max(_num(x, "maxQ") for x in curve["points"]))
        return -9999.0, 9999.0

    def _add_gen(self, elem_id:str, number:int, pg:float, qg:float, limits:tuple[float,float], # pylint: disable=too-many-arguments,too-many-positional-arguments
            regulating:bool, vg:float, pmax:float, pmin:float, mbase:float=math.nan):
        if regulating:
            self.regulating.add(number)
            if self.buses[number-1][1] == 1:
                self.buses[number-1][1] = 2
        # Java's Double.MAX_VALUE (or Float.MAX_VALUE in CGMES files) is
        # PowSyBl's "no limit"
        qmin, qmax = (math.copysign(math.inf, x) if abs(x) >= 1e30 else x for x in limits)
        self.gens.append([number, pg if _ok(pg) else 0.0, qg if _ok(qg) else 0.0, qmax, qmin,
            vg, mbase if _ok(mbase) and mbase > 0 else BASE_MVA, 1,
            pmax if _ok(pmax) else 9999.0, pmin if _ok(pmin) else -9999.0] + [0.0] * 11)
        self.gen_ids.append(elem_id)

    def _injections(self, vl:dict, boundary:dict, paired:set): # pylint: disable=too-many-branches,too-many-statements,too-many-locals
        vl_id = vl["id"]
        for gen in vl.get("generators", []):
            number = self.bus_of(vl_id, gen)
            if number is None:
                self.note("disconnected injection(s) not added")
                continue
            self.element_bus[gen["id"]] = number
            on, vg, remote = self._regulation(gen, vl)
            if on and remote is not None and remote != number:
                self.note("remote voltage regulation(s) made local (at the remote target in pu)")
            self._add_gen(gen["id"], number, _num(gen, "targetP"),
                _or(_num(gen, "localTargetQ"), _num(gen, "targetQ")), self._limits(gen), on, vg,
                _num(gen, "maxP"), _num(gen, "minP"), _num(gen, "ratedS"))
        for load in vl.get("loads", []):
            number = self.bus_of(vl_id, load)
            if number is None:
                self.note("disconnected injection(s) not added")
                continue
            self.element_bus[load["id"]] = number
            self._add_load(number, _num(load, "p0"), _num(load, "q0"))
            if "zipModel" in load or "exponentialModel" in load:
                self.note("voltage dependent load model(s) converted as constant power")
        for battery in vl.get("batteries", []):
            number = self.bus_of(vl_id, battery)
            if number is None:
                self.note("disconnected injection(s) not added")
                continue
            self.element_bus[battery["id"]] = number
            pg = _or(_num(battery, "targetP"), _num(battery, "p0"), 0.0)
            qg = _or(_num(battery, "localTargetQ"), _num(battery, "targetQ"), _num(battery, "q0"), 0.0)
            on, vg, _ = self._regulation(battery, vl)
            if on:
                self._add_gen(battery["id"], number, pg, qg, self._limits(battery), True, vg,
                    _num(battery, "maxP"), _num(battery, "minP"))
            else:
                self._add_load(number, -pg, -qg)
        for shunt in vl.get("shuntCompensators", []):
            number = self.bus_of(vl_id, shunt)
            if number is None:
                self.note("disconnected injection(s) not added")
                continue
            self.element_bus[shunt["id"]] = number
            count = int(_or(_num(shunt, "sectionCount"), _num(shunt, "currentSectionCount"), 0.0))
            if "shuntLinearModel" in shunt:
                model = shunt["shuntLinearModel"]
                g, b = _num(model, "gPerSection", 0.0) * count, _num(model, "bPerSection", 0.0) * count
            elif "shuntNonLinearModel" in shunt:
                # section values are accumulated: those of the last section in service
                sections = shunt["shuntNonLinearModel"].get("sections", [])
                g = _num(sections[count-1], "g", 0.0) if 0 < count <= len(sections) else 0.0
                b = _num(sections[count-1], "b", 0.0) if 0 < count <= len(sections) else 0.0
            else:
                g, b = 0.0, _num(shunt, "bPerSection", 0.0) * count
            self._add_shunt(number, g, b)
            if _bool(shunt.get("voltageRegulation"), "regulating") or _bool(shunt, "voltageRegulatorOn"):
                self.note("voltage regulating shunt compensator(s) fixed at their section count")
        for svc in vl.get("staticVarCompensators", []):
            number = self.bus_of(vl_id, svc)
            if number is None:
                self.note("disconnected injection(s) not added")
                continue
            self.element_bus[svc["id"]] = number
            on, vg, _ = self._regulation(svc, vl)
            vn2 = _num(vl, "nominalV") ** 2
            reg = svc.get("voltageRegulation")
            mode = (reg or {}).get("mode") if reg is not None else svc.get("regulationMode")
            if on:
                self._add_gen(svc["id"], number, 0.0, 0.0, (_num(svc, "bMin") * vn2, _num(svc, "bMax") * vn2),
                    True, vg, 0.0, 0.0)
            elif mode == "REACTIVE_POWER" and (reg is None or _bool(reg, "regulating")):
                self._add_load(number, 0.0, _or(_num(svc, "localTargetQ"), _num(svc, "reactivePowerSetpoint"),
                    _num(svc, "reactivePowerSetPoint"), 0.0))
        for key in ("boundaryLines", "danglingLines"):
            for line in vl.get(key, []):
                self._boundary_line(vl, line, boundary, paired)

    def _boundary_line(self, vl:dict, line:dict, boundary:dict, paired:set):
        number = self.bus_of(vl["id"], line)
        key = line.get("pairingKey") or line.get("ucteXnodeCode") or line["id"]
        is_paired = line["id"] in paired
        if is_paired and key in boundary:
            end = boundary[key]
        else:
            end = self._new_bus(vl, name=key)
            boundary[key] = end
        if not is_paired:
            self._add_load(end, _num(line, "p0", 0.0), _num(line, "q0", 0.0))
            gen = line.get("generation")
            if gen is not None:
                on, vg, _ = self._regulation(gen, vl)
                self._add_gen(line["id"], end, _num(gen, "targetP"), _num(gen, "targetQ"),
                    self._limits(gen), on, vg, _num(gen, "maxP"), _num(gen, "minP"))
        zb = self.vn(end) ** 2 / BASE_MVA
        if number is not None:
            self.element_bus[line["id"]] = number
            self._add_shunt(number, _num(line, "g", 0.0), _num(line, "b", 0.0))
        self.branches.append(self._branch(number if number is not None else end, end,
            _num(line, "r", 0.0) / zb, _num(line, "x", 0.0) / zb, 0.0, self._rate(line, "", self.vn(end)),
            0.0, 0.0, number is not None))

    @staticmethod
    def _branch(fbus:int, tbus:int, r:float, x:float, b:float, rate:float, ratio:float, angle:float, # pylint: disable=too-many-arguments,too-many-positional-arguments
            status:bool) -> list:
        return [fbus, tbus, r, x, b, rate, rate, rate, ratio, angle, 1 if status else 0, -360.0, 360.0]

    def _rate(self, elem:dict, side:str, vn:float) -> float:
        """Permanent limit of a side, in MVA (0 when none)"""
        group = None
        groups = elem.get(f"operationalLimitsGroups{side}") or elem.get("operationalLimitsGroups") \
            or elem.get(f"operationalLimitsGroup{side}s") or []
        if isinstance(groups, dict):
            groups = [groups]
        selected = elem.get(f"selectedOperationalLimitsGroupId{side}") or elem.get(f"selectedOperationalLimitsGroupIds{side}")
        if isinstance(selected, list):
            selected = selected[0] if selected else None
        for item in groups:
            if group is None or item.get("id") == selected:
                group = item
        if group is None:
            group = {"currentLimits": elem.get(f"currentLimits{side}"),
                "apparentPowerLimits": elem.get(f"apparentPowerLimits{side}"),
                "activePowerLimits": elem.get(f"activePowerLimits{side}")}
        current = _num(group.get("currentLimits"), "permanentLimit")
        if _ok(current) and vn > 0:
            return math.sqrt(3) * vn * current / 1000.0
        apparent = _num(group.get("apparentPowerLimits"), "permanentLimit")
        if _ok(apparent):
            return apparent
        active = _num(group.get("activePowerLimits"), "permanentLimit")
        return active if _ok(active) else 0.0

    def _ends(self, elem:dict, sides:str="12") -> list[int|None]:
        return [self.bus_of(elem.get(f"voltageLevelId{s}"), elem, s) for s in sides]

    def _line(self, line:dict):
        bus1, bus2 = self._ends(line)
        if bus1 is None and bus2 is None:
            self.note("disconnected branch(es) not added")
            return
        if bus1 is None or bus2 is None:
            # open at one end: the line charging of the closed end only
            number, side = (bus2, "2") if bus1 is None else (bus1, "1")
            self._add_shunt(number, _num(line, f"g{side}", 0.0), _num(line, f"b{side}", 0.0))
            self.note("line(s) open at one end added as a shunt at the other end (series impedance ignored)")
            return
        vn1, vn2 = self.vn(bus1), self.vn(bus2)
        zb = vn2 ** 2 / BASE_MVA
        g1, b1 = _num(line, "g1", 0.0), _num(line, "b1", 0.0)
        g2, b2 = _num(line, "g2", 0.0), _num(line, "b2", 0.0)
        if vn1 == vn2 and b1 == b2 and g1 == 0 and g2 == 0:
            bpu = (b1 + b2) * zb
        else:
            bpu = 0.0
            self._add_shunt(bus1, g1, b1)
            self._add_shunt(bus2, g2, b2)
        self.branches.append(self._branch(bus1, bus2, _num(line, "r", 0.0) / zb, _num(line, "x", 0.0) / zb,
            bpu, self._rate(line, "1", vn1) or self._rate(line, "2", vn2),
            vn2 / vn1 if vn1 != vn2 else 0.0, 0.0, True))

    def _steps(self, elem:dict, key:str) -> tuple[float,float,dict]:
        """`rho`, `alpha`, and the current step of a tap changer"""
        tc = elem.get(key)
        if tc is None:
            return 1.0, 0.0, {}
        steps = tc.get("steps", [])
        position = int(_or(_num(tc, "solvedTapPosition"), _num(tc, "tapPosition"), 0.0))
        low = int(_num(tc, "lowTapPosition", 0.0))
        if not 0 <= position - low < len(steps):
            raise IidmError(f"{elem.get('id')}: tap position {position} is outside the steps")
        step = steps[position - low]
        reg = tc.get("voltageRegulation")
        if _bool(tc, "regulating") or _bool(reg, "regulating"):
            self.note("regulating tap changer(s) fixed at their current step")
        return _num(step, "rho", 1.0), _num(step, "alpha", 0.0), step

    def _winding(self, elem:dict, bus1:int|None, bus2:int|None, vn2:float, rated1:float, rated2:float, # pylint: disable=too-many-arguments,too-many-positional-arguments,too-many-locals
            r:float, x:float, g:float, b:float, ratio_key:str, phase_key:str, rate:float):
        """Add a branch for a transformer winding from side 1 (ideal
        transformer) to side 2 (impedance), `vn2` the base of side 2"""
        rho1, _, step1 = self._steps(elem, ratio_key)
        rho2, alpha, step2 = self._steps(elem, phase_key)
        def corrected(value, key):
            return value * (1 + _num(step1, key, 0.0) / 100 + _num(step2, key, 0.0) / 100)
        r, x, g, b = corrected(r, "r"), corrected(x, "x"), corrected(g, "g"), corrected(b, "b")
        rho = rated2 / rated1 * rho1 * rho2
        zb = vn2 ** 2 / BASE_MVA
        if bus1 is None or bus2 is None:
            self.note("transformer(s) open at one end not added")
            return
        vn1 = self.vn(bus1)
        ratio = vn2 / (rho * vn1)
        # the magnetizing admittance is at the ideal transformer's side 2:
        # the same as `g`, `b` / ratio^2 (per unit) at bus 1
        self._add_shunt(bus1, g * zb / ratio ** 2 / zb1(vn1), b * zb / ratio ** 2 / zb1(vn1))
        self.branches.append(self._branch(bus1, bus2, r / zb, x / zb, 0.0, rate, ratio, -alpha, True))

    def _transformer(self, tr:dict):
        bus1, bus2 = self._ends(tr)
        if bus1 is None and bus2 is None:
            self.note("disconnected branch(es) not added")
            return
        vn2 = self.vn(bus2) if bus2 is not None else _num(self.vls[tr["voltageLevelId2"]], "nominalV")
        vn1 = self.vn(bus1) if bus1 is not None else _num(self.vls[tr["voltageLevelId1"]], "nominalV")
        self._winding(tr, bus1, bus2, vn2, _num(tr, "ratedU1"), _num(tr, "ratedU2"),
            _num(tr, "r", 0.0), _num(tr, "x", 0.0), _num(tr, "g", 0.0), _num(tr, "b", 0.0),
            "ratioTapChanger", "phaseTapChanger", self._rate(tr, "1", vn1) or self._rate(tr, "2", vn2))

    def _three_winding(self, tr:dict):
        ends = self._ends(tr, "123")
        if all(x is None for x in ends):
            self.note("disconnected branch(es) not added")
            return
        rated0 = _or(_num(tr, "ratedU0"), _num(tr, "ratedU1"))
        # the star bus starts at the angle of the first connected winding's
        # bus, which matters for networks of large angles
        start = next((self.buses[b - 1][8] for b in ends if b is not None), 0.0)
        star = self._new_bus({"id": tr["id"], "nominalV": rated0}, angle=start)
        for n, bus in enumerate(ends, 1):
            leg = tr.get(f"leg{n}", tr)
            suffix = "" if f"leg{n}" in tr else str(n)
            vn = self.vn(bus) if bus is not None else _num(self.vls[tr[f"voltageLevelId{n}"]], "nominalV")
            self._winding(leg, bus, star, rated0, _num(leg, f"ratedU{suffix}"), rated0,
                _num(leg, f"r{suffix}", 0.0), _num(leg, f"x{suffix}", 0.0), _num(leg, f"g{suffix}", 0.0),
                _num(leg, f"b{suffix}", 0.0),
                f"ratioTapChanger{suffix}" if suffix else "ratioTapChanger",
                f"phaseTapChanger{suffix}" if suffix else "phaseTapChanger",
                self._rate(tr, str(n), vn))

    def _hvdc(self): # pylint: disable=too-many-locals,too-many-branches
        stations = {}
        for sub in self.subs:
            for vl in sub.get("voltageLevels", []):
                for kind in ("vscConverterStations", "lccConverterStations"):
                    for station in vl.get(kind, []):
                        stations[station["id"]] = (kind, vl, station, self.bus_of(vl["id"], station))
        used = set()
        for line in self.hvdcs:
            one, two = stations.get(line.get("converterStation1")), stations.get(line.get("converterStation2"))
            if one is None or two is None:
                raise IidmError(f"HVDC line '{line.get('id')}' refers to an undefined converter station")
            used |= {one[2]["id"], two[2]["id"]}
            if line.get("convertersMode") == "SIDE_1_INVERTER_SIDE_2_RECTIFIER":
                one, two = two, one
            if one[3] is None or two[3] is None:
                self.note("HVDC line(s) with a disconnected converter station not added")
                continue
            pf = _num(line, "activePowerSetpoint", 0.0)
            lf1, lf2 = _num(one[2], "lossFactor", 0.0), _num(two[2], "lossFactor", 0.0)
            vdc = _num(line, "nominalV")
            pdc = pf * (1 - lf1 / 100)
            pdc2 = pdc - _num(line, "r", 0.0) * (pdc / vdc) ** 2 if _ok(vdc) and vdc > 0 else pdc
            pt = pdc2 * (1 - lf2 / 100)
            ends = []
            for kind, vl, station, number in (one, two):
                self.element_bus[station["id"]] = number
                if kind == "vscConverterStations":
                    on, vg, _ = self._regulation(station, vl)
                    qmin, qmax = self._limits(station)
                    if not on:
                        q = _or(_num(station, "localTargetQ"), _num(station, "reactivePowerSetpoint"), 0.0)
                        qmin = qmax = q
                        vg = 1.0
                else:
                    pf_ = _num(station, "powerFactor", 1.0)
                    p = pf if station is one[2] else pt
                    q = -abs(p) * math.tan(math.acos(max(min(pf_, 1.0), 1e-6)))
                    qmin = qmax = q
                    vg = 1.0
                ends.append((number, vg, qmin, qmax))
            (f, vf, qminf, qmaxf), (t, vt, qmint, qmaxt) = ends[0], ends[1]
            self.dclines.append([f, t, 1, pf, pt, (qminf + qmaxf) / 2 if qminf == qmaxf else 0.0,
                (qmint + qmaxt) / 2 if qmint == qmaxt else 0.0, vf, vt, 0.0, _num(line, "maxP", 9999.0),
                qminf, qmaxf, qmint, qmaxt, pf - pt, 0.0])
        unused = [x for x in stations if x not in used]
        if unused:
            self.note(f"converter station(s) without an HVDC line not added ({len(unused)})")

    def _slack(self): # pylint: disable=too-many-branches
        """Set reference buses and unsolved islands"""
        refs = set()
        for ext in self.extensions:
            slack = ext.get("slackTerminal")
            if slack is None:
                continue
            number = self._terminal_bus(slack) or self._vl_bus(ext.get("id"), slack)
            if number is not None:
                refs.add(number)
        # islands of in-service branches
        union = _Union()
        for row in self.buses:
            union.find(row[0])
        for row in self.branches:
            if row[10]:
                union.join(row[0], row[1])
        islands:dict[int,list[int]] = {}
        for row in self.buses:
            islands.setdefault(union.find(row[0]), []).append(row[0])
        unsolved = 0
        chosen = 0
        ignored = [x for x in refs if x not in self.regulating]
        if ignored:
            # a PYPOWER reference bus holds the voltage of its generators
            self.note("slack terminal(s) at a bus without a voltage regulating generator not used")
        refs -= set(ignored)
        for members in islands.values():
            ref = [x for x in members if x in refs]
            if ref:
                self.buses[ref[0]-1][1] = 3
                continue
            candidates = [(gen[8], -gen[0], gen[0]) for gen in self.gens if gen[0] in members and gen[0] in self.regulating]
            if candidates:
                self.buses[max(candidates)[2]-1][1] = 3
                chosen += 1
            else:
                unsolved += len(members)
                for number in members:
                    self.buses[number-1][1] = 4
                for gen in self.gens:
                    if gen[0] in members:
                        gen[7] = 0
        if chosen and refs:
            self.note(f"{chosen} island(s) without a slack terminal given the bus of their largest regulating generator as reference")
        elif chosen:
            self.notes.append("no slack terminal: the bus of the largest regulating generator of each island is the reference")
        if unsolved:
            self.notes.append(f"{unsolved} bus(es) in islands without a voltage regulating generator not solved (type 4)")

    def _vl_bus(self, vl_id:str|None, slack:dict) -> int|None:
        vl = self.vls.get(vl_id or "")
        if vl is None:
            return None
        return self.terminal.get((vl["id"], slack.get("id")))

def iidm_to_ppc(network:dict) -> tuple[dict,list[str]]:
    """The PYPOWER case dict of an IIDM network (JSON layout) and notes

    Exceptions
    ----------
    - `IidmError`: a value is not valid or an element refers to an
      undefined one
    """
    try:
        return _Converter(network).convert()
    except (KeyError, TypeError) as err:
        raise IidmError(f"incomplete element ({err})") from err
