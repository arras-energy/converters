# pylint: disable=too-many-lines,line-too-long
"""@private CIM RDF reader and CGMES network converter

`load_rdf(texts)` merges CIM RDF/XML documents (CGMES profiles such as
EQ, SSH, TP, SV, or a single distribution CIM file) into one store of
objects: `{id: {"_class": name, attribute: value, ...}}`, where an
attribute named `Class.attribute` in the file is stored under its last
part (`r`, `Terminal`, ...), references are object ids, and the documents
that describe the same object (`rdf:ID` in one, `rdf:about` in another)
are merged. `cgmes_to_iidm(store)` converts a CGMES (IEC 61970-600, CIM
16 or CIM 100) bus-branch or node-breaker network into the JSON layout
of an IIDM network, which `converters.arras._iidm.iidm_to_ppc()` then
converts to PYPOWER tables, so CGMES and IIDM networks follow the same
grid model (as PowSyBl imports CGMES into IIDM).

The CGMES conversion (checked against CGMES files written by pypowsybl
1.17 and solved by OpenLoadFlow):

  - buses are the topological nodes (TP profile) when there are any, else
    the connectivity nodes joined by closed switches; switches between
    topological nodes join them when closed; each bus is in the voltage
    level of its container (a voltage level of its own when the container
    is not one), at the nominal voltage of its base voltage, with the
    solved voltage of the SV profile when there is one;
  - terminals are connected unless `Terminal.connected` is false;
  - `ACLineSegment` (`r`, `x`, `bch`, `gch` split equally between the
    ends, or all at the network end of a line to a boundary node, a node
    outside voltage levels, as PowSyBl converts such a line to a dangling
    line), `EquivalentBranch` and `SeriesCompensator` (`r`, `x`) are
    lines;
  - `PowerTransformer`s with two ends: tap changers at the terminals,
    `r`, `x`, `g`, `b` of both ends referred to end 2
    (`(z1 (U2/U1)^2 + z2) t2^2`, `(y1 (U1/U2)^2 + y2) / t2^2`, with the
    rated voltages `U` of the ends and the ratio `t2` of the tap changer
    of end 2), the ratio of rated voltages, and the current step of ratio
    and phase tap changers (SSH `step`, else SV
    `SvTapStep`, else `normalStep`): ratio `1 + (step - neutralStep)
    stepVoltageIncrement / 100` on its end, linear phase shift `(step -
    neutralStep) stepPhaseShiftIncrement`, symmetrical
    `2 atan(n du / 200)`, asymmetrical from `windingConnectionAngle`, or
    the ratio, angle, and impedance corrections of the table point;
    three ends give a star bus at the rated voltage of end 1;
  - `EnergyConsumer` (and its `ConformLoad`, `NonConformLoad`,
    `StationSupply` subclasses), `AsynchronousMachine`, and
    `EnergySource` are loads at their SSH `p`, `q` (`activePower`,
    `reactivePower`; load sign);
  - `SynchronousMachine`, `ExternalNetworkInjection`, and
    `EquivalentInjection` are generators at minus their SSH `p`, `q`,
    with active limits of the generating unit or their own, reactive
    limits `minQ`, `maxQ` (or of a capability curve), and the voltage
    target of an enabled voltage `RegulatingControl` (or
    `regulationTarget`); a remote target in kV is taken in per unit of
    the remote bus, at the generator's bus;
  - `LinearShuntCompensator` and `NonlinearShuntCompensator` at their SSH
    `sections` (else `SvShuntCompensatorSections`, else `normalSections`);
  - `StaticVarCompensator`: `bMax = 1/capacitiveRating`,
    `bMin = -1/inductiveRating`, regulating voltage (`voltageSetPoint`)
    or reactive power (SSH `q`);
  - `VsConverter` and `CsConverter` are injections at their SSH `p`, `q`;
    DC lines and nodes are not converted;
  - the reference bus is the `AngleRefTopologicalNode` of a topological
    island (SV), else the bus of the synchronous machine with the
    smallest positive `referencePriority` (SSH).
"""

import math
import re
import xml.etree.ElementTree as ET
from typing import Any

class CimError(ValueError):
    """Raised for unreadable CIM documents"""

RDF = "{http://www.w3.org/1999/02/22-rdf-syntax-ns#}"

SWITCHES = {"Switch", "Breaker", "Disconnector", "LoadBreakSwitch", "Fuse", "Jumper", "Recloser",
    "Sectionaliser", "ProtectedSwitch", "DisconnectingCircuitBreaker", "GroundDisconnector", "Cut"}
"""CIM switch classes"""

LOADS = {"EnergyConsumer", "ConformLoad", "NonConformLoad", "StationSupply", "AsynchronousMachine"}

#
# RDF
#
def _key(text:str|None) -> str|None:
    """Object id of an `rdf:ID`, `rdf:about`, or `rdf:resource` value"""
    if text is None:
        return None
    text = text.split("#", 1)[-1]
    if text.startswith("urn:uuid:"):
        text = text[9:]
    return text[1:] if text.startswith("_") else text

def _local(tag:str) -> str:
    return tag.rsplit("}", 1)[-1]

def load_rdf(texts:list[str]) -> dict[str,dict]:
    """Merge CIM RDF/XML documents into one object store

    Exceptions
    ----------
    - `CimError`: a document is not RDF/XML
    """
    store:dict[str,dict] = {}
    for text in texts:
        try:
            root = ET.fromstring(text)
        except ET.ParseError as err:
            raise CimError(f"not XML ({err})") from err
        if _local(root.tag) != "RDF":
            raise CimError(f"root element is '{_local(root.tag)}', not 'RDF'")
        for elem in root:
            ident = _key(elem.get(RDF + "ID") or elem.get(RDF + "about"))
            if ident is None:
                continue
            cls = _local(elem.tag)
            if cls == "FullModel":
                continue
            obj = store.setdefault(ident, {"_id": ident})
            if "_class" not in obj or elem.get(RDF + "ID") is not None:
                obj["_class"] = cls
            for prop in elem:
                name = _local(prop.tag).split(".", 1)[-1]
                ref = prop.get(RDF + "resource")
                if ref is not None:
                    value = ref.rsplit("#", 1)[-1] if "#" in ref and not ref.startswith("#") else _key(ref)
                    if "." in value and not ref.startswith("#"):
                        value = value.rsplit(".", 1)[-1]   # enumeration
                    obj[name] = value
                else:
                    obj[name] = (prop.text or "").strip()
    return store

def by_class(store:dict, *classes:str) -> list[dict]:
    """Objects of some classes, in file order"""
    wanted = set(classes)
    return [x for x in store.values() if x.get("_class") in wanted]

def num(obj:dict|None, key:str, default:float=math.nan) -> float:
    """A numeric attribute"""
    if obj is None or obj.get(key) in (None, ""):
        return default
    try:
        return float(obj[key])
    except ValueError as err:
        raise CimError(f"{obj.get('_class')} '{obj.get('_id')}': {key} '{obj[key]}' is not a number") from err

def flag(obj:dict|None, key:str, default:bool) -> bool:
    """A boolean attribute"""
    if obj is None or key not in obj:
        return default
    return str(obj[key]).lower() == "true"

def terminals(store:dict) -> dict[str,list[dict]]:
    """The terminals of each equipment, by sequence number"""
    out:dict[str,list[dict]] = {}
    for term in by_class(store, "Terminal"):
        eq = term.get("ConductingEquipment")
        if eq is not None:
            out.setdefault(eq, []).append(term)
    for terms in out.values():
        terms.sort(key=lambda x: num(x, "sequenceNumber", 0))
    return out

def _ok(value:float) -> bool:
    return not math.isnan(value)

#
# CGMES -> IIDM layout
#
class _Cgmes: # pylint: disable=too-many-instance-attributes
    """Conversion state"""

    def __init__(self, store:dict):
        self.store = store
        self.notes:list[str] = []
        self.counts:dict[str,int] = {}
        self.terminals = terminals(store)
        self.vls:dict[str,dict] = {}       # voltage level id -> IIDM voltage level
        self.bus_of_node:dict[str,tuple[str,str]] = {}   # TN or CN id -> (vl id, bus id)
        self.network:dict[str,Any] = {"substations": [], "lines": [], "extensions": []}
        self.boundary:set[str] = set()     # voltage levels of nodes outside voltage levels (boundary nodes)

    def note(self, key:str, count:int=1):
        """Count a note"""
        self.counts[key] = self.counts.get(key, 0) + count

    def get(self, ident:str|None) -> dict|None:
        """The object of an id"""
        return self.store.get(ident) if ident is not None else None

    #
    # topology
    #
    def _base_voltage(self, obj:dict|None) -> float:
        bv = self.get(obj.get("BaseVoltage")) if obj is not None else None
        return num(bv, "nominalVoltage")

    def _vl_of(self, container:str|None, vn:float, node:dict) -> str:
        """IIDM voltage level id of a node's container"""
        vl = self.get(container)
        if vl is None or vl.get("_class") != "VoltageLevel":
            key = f"{container or node['_id']}_{vn:g}"
            self.boundary.add(key)
            if key not in self.vls:
                self.vls[key] = {"id": key, "nominalV": vn, "topologyKind": "BUS_BREAKER",
                    "busBreakerTopology": {"buses": [], "switches": []}}
            return key
        if vl["_id"] not in self.vls:
            vn_vl = self._base_voltage(vl)
            entry = {"id": vl["_id"], "nominalV": vn_vl if _ok(vn_vl) else vn,
                "topologyKind": "BUS_BREAKER", "busBreakerTopology": {"buses": [], "switches": []}}
            for key, attr in (("lowVoltageLimit", "lowVoltageLimit"), ("highVoltageLimit", "highVoltageLimit")):
                if _ok(num(vl, attr)):
                    entry[key] = num(vl, attr)
            self.vls[vl["_id"]] = entry
        return vl["_id"]

    def topology(self):
        """Buses from topological nodes, else from connectivity nodes"""
        tns = by_class(self.store, "TopologicalNode")
        sv = {x.get("TopologicalNode"): x for x in by_class(self.store, "SvVoltage")}
        if tns:
            for tn in tns:
                vn = self._base_voltage(tn)
                container = tn.get("ConnectivityNodeContainer")
                if not _ok(vn):
                    vl = self.get(container)
                    vn = self._base_voltage(vl)
                if not _ok(vn):
                    vn = self._equipment_voltage(tn["_id"], "TopologicalNode")
                if not _ok(vn) and num(sv.get(tn["_id"]), "v", 0.0) > 0:
                    vn = num(sv[tn["_id"]], "v")
                    self.note("node(s) without a base voltage given their solved voltage as nominal voltage")
                if not _ok(vn):
                    raise CimError(f"topological node '{tn['_id']}' has no base voltage")
                vl_id = self._vl_of(container, vn, tn)
                bus = {"id": tn["_id"]}
                volt = sv.get(tn["_id"])
                if volt is not None and num(volt, "v", 0.0) > 0:
                    bus["v"], bus["angle"] = num(volt, "v"), num(volt, "angle", 0.0)
                self.vls[vl_id]["busBreakerTopology"]["buses"].append(bus)
                self.bus_of_node[tn["_id"]] = (vl_id, tn["_id"])
            self._switches_between("TopologicalNode")
        else:
            self._connectivity()

    def _equipment_voltage(self, node:str, kind:str) -> float:
        """Base voltage of a node from the equipment connected to it (a
        boundary node whose base voltage is in a boundary set that was not
        read)"""
        terms = [x for x in by_class(self.store, "Terminal") if x.get(kind) == node]
        ids = {x["_id"] for x in terms}
        for end in by_class(self.store, "PowerTransformerEnd"):
            vn = num(end, "ratedU")
            if end.get("Terminal") in ids and _ok(vn):
                return vn
        for term in terms:
            eq = self.get(term.get("ConductingEquipment"))
            vn = self._base_voltage(eq)
            if _ok(vn):
                return vn
            container = self.get((eq or {}).get("EquipmentContainer"))
            vn = self._base_voltage(container)
            if _ok(vn):
                return vn
        return math.nan

    def _switches_between(self, kind:str):
        """Switches between two buses of one voltage level"""
        for switch in by_class(self.store, *SWITCHES):
            terms = self.terminals.get(switch["_id"], [])
            ends = [self.bus_of_node.get(t.get(kind)) for t in terms]
            if len(ends) == 2 and all(ends) and ends[0] != ends[1]:
                is_open = flag(switch, "open", flag(switch, "normalOpen", False))
                if ends[0][0] == ends[1][0]:
                    self.vls[ends[0][0]]["busBreakerTopology"]["switches"].append(
                        {"id": switch["_id"], "bus1": ends[0][1], "bus2": ends[1][1], "open": is_open})
                elif not is_open:
                    self.note("closed switch(es) between voltage levels not converted")

    def _connectivity(self):
        """Buses from connectivity nodes joined by closed switches"""
        cns = by_class(self.store, "ConnectivityNode")
        if not cns:
            raise CimError("no topological or connectivity nodes")
        parent = {x["_id"]: x["_id"] for x in cns}
        def find(key):
            while parent[key] != key:
                parent[key] = parent[parent[key]]
                key = parent[key]
            return key
        for switch in by_class(self.store, *SWITCHES):
            if flag(switch, "open", flag(switch, "normalOpen", False)):
                continue
            ends = [t.get("ConnectivityNode") for t in self.terminals.get(switch["_id"], [])]
            if len(ends) == 2 and all(e in parent for e in ends):
                parent[find(ends[0])] = find(ends[1])
        for cn in cns:
            root = find(cn["_id"])
            container = cn.get("ConnectivityNodeContainer")
            vl = self.get(container)
            if vl is not None and vl.get("_class") == "Bay":
                container = vl.get("VoltageLevel")
                vl = self.get(container)
            vn = self._base_voltage(vl)
            if not _ok(vn):
                vn = self._equipment_voltage(cn["_id"], "ConnectivityNode")
            if not _ok(vn):
                raise CimError(f"connectivity node '{cn['_id']}' has no base voltage")
            vl_id = self._vl_of(container, vn, cn)
            buses = self.vls[vl_id]["busBreakerTopology"]["buses"]
            if not any(b["id"] == root for b in buses):
                buses.append({"id": root})
            self.bus_of_node[cn["_id"]] = (vl_id, root)

    def ends(self, eq:dict) -> list[tuple[str,str]|None]:
        """(voltage level, bus) of each terminal of an equipment, `None`
        when disconnected"""
        out = []
        for term in self.terminals.get(eq["_id"], []):
            node = term.get("TopologicalNode") or term.get("ConnectivityNode")
            where = self.bus_of_node.get(node) if node is not None else None
            if where is not None and not flag(term, "connected", True):
                where = None
            out.append(where)
        return out

    def _vl_of_eq(self, eq:dict, side:int=0) -> str|None:
        """Voltage level of an equipment terminal, also when disconnected"""
        terms = self.terminals.get(eq["_id"], [])
        if side < len(terms):
            node = terms[side].get("TopologicalNode") or terms[side].get("ConnectivityNode")
            if node in self.bus_of_node:
                return self.bus_of_node[node][0]
        return None

    @staticmethod
    def _connect(item:dict, where:tuple[str,str]|None, side:str=""):
        if where is not None:
            item[f"bus{side}"] = where[1]
            item[f"connectableBus{side}"] = where[1]

    #
    # equipment
    #
    def _regulation(self, eq:dict, where:tuple[str,str]) -> dict|None:
        """IIDM voltage regulation of a regulating equipment"""
        control = self.get(eq.get("RegulatingControl"))
        if control is not None:
            mode = str(control.get("mode", "voltage"))
            enabled = flag(control, "enabled", True) and flag(eq, "controlEnabled", True)
            target = num(control, "targetValue")
            if mode.lower() != "voltage" or not _ok(target):
                return None
            remote = self.ends_of_terminal(control.get("Terminal"))
            local_vn = self.vls[where[0]]["nominalV"]
            if remote is not None and remote != where:
                self.note("remote voltage regulation(s) made local (at the remote target in pu)")
                target = target / self.vls[remote[0]]["nominalV"] * local_vn
            return {"mode": "VOLTAGE", "regulating": enabled, "targetValue": target}
        if eq.get("_class") == "EquivalentInjection" and _ok(num(eq, "regulationTarget")):
            return {"mode": "VOLTAGE", "regulating": flag(eq, "regulationStatus", False) and flag(eq, "regulationCapability", True),
                "targetValue": num(eq, "regulationTarget")}
        return None

    def ends_of_terminal(self, ident:str|None) -> tuple[str,str]|None:
        """(voltage level, bus) of a terminal id"""
        term = self.get(ident)
        if term is None:
            return None
        return self.bus_of_node.get(term.get("TopologicalNode") or term.get("ConnectivityNode"))

    def _limits(self, eq:dict) -> dict:
        curve = self.get(eq.get("InitialReactiveCapabilityCurve"))
        if curve is not None:
            points = [x for x in by_class(self.store, "CurveData") if x.get("Curve") == curve["_id"]]
            if points:
                return {"reactiveCapabilityCurve": {"points": [{"p": num(x, "xvalue"), "minQ": num(x, "y1value"),
                    "maxQ": num(x, "y2value")} for x in points]}}
        qmin, qmax = num(eq, "minQ"), num(eq, "maxQ")
        return {"minMaxReactiveLimits": {"minQ": qmin if _ok(qmin) else -9999.0, "maxQ": qmax if _ok(qmax) else 9999.0}}

    def injections(self): # pylint: disable=too-many-branches,too-many-statements,too-many-locals
        """Loads, generators, shunts, SVCs, and converters"""
        for eq in by_class(self.store, *LOADS, "EnergySource"):
            where = (self.ends(eq) or [None])[0]
            if where is None:
                self.note("disconnected injection(s) not added")
                continue
            # EnergySource: load sign convention, like EnergyConsumer
            p = _first(num(eq, "p"), num(eq, "activePower"), 0.0)
            q = _first(num(eq, "q"), num(eq, "reactivePower"), 0.0)
            self.vls[where[0]].setdefault("loads", []).append({"id": eq["_id"], "p0": p, "q0": q, "bus": where[1]})
        for eq in by_class(self.store, "SynchronousMachine", "ExternalNetworkInjection", "EquivalentInjection"):
            where = (self.ends(eq) or [None])[0]
            if where is None:
                self.note("disconnected injection(s) not added")
                continue
            unit = self.get(eq.get("GeneratingUnit"))
            pmax = _first(num(unit, "maxOperatingP"), num(eq, "maxP"), 9999.0)
            pmin = _first(num(unit, "minOperatingP"), num(eq, "minP"), -9999.0)
            gen = {"id": eq["_id"], "targetP": -num(eq, "p", 0.0), "localTargetQ": -num(eq, "q", 0.0),
                "maxP": pmax, "minP": pmin, "bus": where[1], **self._limits(eq)}
            if 0 < num(eq, "ratedS", 0.0) < 1e9:
                gen["ratedS"] = num(eq, "ratedS")
            reg = self._regulation(eq, where)
            if reg is not None:
                gen["voltageRegulation"] = reg
            self.vls[where[0]].setdefault("generators", []).append(gen)
            priority = num(eq, "referencePriority", 0.0)
            if priority > 0:
                self.priorities.append((priority, where))
        sections_sv = {x.get("ShuntCompensator"): num(x, "sections") for x in by_class(self.store, "SvShuntCompensatorSections")}
        for eq in by_class(self.store, "LinearShuntCompensator", "NonlinearShuntCompensator"):
            where = (self.ends(eq) or [None])[0]
            if where is None:
                self.note("disconnected injection(s) not added")
                continue
            count = _first(num(eq, "sections"), sections_sv.get(eq["_id"], math.nan), num(eq, "normalSections"), 0.0)
            item = {"id": eq["_id"], "sectionCount": int(round(count)), "bus": where[1]}
            if eq["_class"] == "LinearShuntCompensator":
                item["shuntLinearModel"] = {"bPerSection": num(eq, "bPerSection", 0.0),
                    "gPerSection": num(eq, "gPerSection", 0.0), "maximumSectionCount": num(eq, "maximumSections", 1.0)}
            else:
                points = sorted((x for x in by_class(self.store, "NonlinearShuntCompensatorPoint")
                    if x.get("NonlinearShuntCompensator") == eq["_id"]), key=lambda x: num(x, "sectionNumber", 0))
                b = g = 0.0
                sections = []
                for point in points:   # CIM points are per section; IIDM sections accumulate
                    b += num(point, "b", 0.0)
                    g += num(point, "g", 0.0)
                    sections.append({"b": b, "g": g})
                item["shuntNonLinearModel"] = {"sections": sections}
            control = self.get(eq.get("RegulatingControl"))
            if control is not None and flag(control, "enabled", False) and flag(eq, "controlEnabled", False):
                item["voltageRegulation"] = {"regulating": True, "mode": "VOLTAGE"}
            self.vls[where[0]].setdefault("shuntCompensators", []).append(item)
        for eq in by_class(self.store, "StaticVarCompensator"):
            where = (self.ends(eq) or [None])[0]
            if where is None:
                self.note("disconnected injection(s) not added")
                continue
            cap, ind = num(eq, "capacitiveRating"), num(eq, "inductiveRating")
            item = {"id": eq["_id"], "bMax": 1 / cap if _ok(cap) and cap else 0.0,
                "bMin": -1 / abs(ind) if _ok(ind) and ind else 0.0, "bus": where[1]}
            control = self.get(eq.get("RegulatingControl"))
            mode = str((control or {}).get("mode", eq.get("sVCControlMode", ""))).lower()
            enabled = control is None or flag(control, "enabled", True)
            if "voltage" in mode and flag(eq, "controlEnabled", True) and enabled:
                target = _first(num(control, "targetValue"), num(eq, "voltageSetPoint"))
                item["voltageRegulation"] = {"mode": "VOLTAGE", "regulating": True, "targetValue": target}
            elif "reactive" in mode and enabled:
                item["voltageRegulation"] = {"mode": "REACTIVE_POWER", "regulating": True}
                item["localTargetQ"] = num(eq, "q", 0.0)
            self.vls[where[0]].setdefault("staticVarCompensators", []).append(item)
        converters = by_class(self.store, "VsConverter", "CsConverter")
        for eq in converters:
            where = (self.ends(eq) or [None])[0]
            if where is None:
                continue
            self.vls[where[0]].setdefault("loads", []).append(
                {"id": eq["_id"], "p0": num(eq, "p", 0.0), "q0": num(eq, "q", 0.0), "bus": where[1]})
        if converters:
            self.note("AC/DC converter(s) converted as AC loads at their SSH p and q (DC lines are not converted)", len(converters))
        electronics = by_class(self.store, "PowerElectronicsConnection")
        for eq in electronics:
            where = (self.ends(eq) or [None])[0]
            if where is not None:
                self.vls[where[0]].setdefault("loads", []).append(
                    {"id": eq["_id"], "p0": num(eq, "p", 0.0), "q0": num(eq, "q", 0.0), "bus": where[1]})
        if electronics:
            self.note("power electronics connection(s) converted as loads at their SSH p and q", len(electronics))

    def _rate(self, eq:dict) -> list:
        """IIDM operational limits of the first terminal: the permanent
        (PATL) current limit"""
        terms = self.terminals.get(eq["_id"], [])
        if not terms:
            return []
        sets = [x for x in by_class(self.store, "OperationalLimitSet")
            if x.get("Terminal") == terms[0]["_id"] or x.get("Equipment") == eq["_id"]]
        for limit_set in sets:
            for limit in by_class(self.store, "CurrentLimit"):
                if limit.get("OperationalLimitSet") != limit_set["_id"]:
                    continue
                kind = self.get(limit.get("OperationalLimitType")) or {}
                if "patl" in str(kind.get("limitType", "")).lower() or kind.get("isInfiniteDuration") == "true" \
                        or str(kind.get("name", "")).upper() == "PATL" or "duration" not in str(kind):
                    value = _first(num(limit, "value"), num(limit, "normalValue"))
                    if _ok(value):
                        return [{"id": "DEFAULT", "currentLimits": {"permanentLimit": value}}]
        return []

    def branches(self): # pylint: disable=too-many-locals,too-many-branches,too-many-statements
        """Lines and transformers"""
        for eq in by_class(self.store, "ACLineSegment", "EquivalentBranch", "SeriesCompensator"):
            ends = self.ends(eq)
            if len(ends) != 2:
                continue
            gch, bch = num(eq, "gch", 0.0), num(eq, "bch", 0.0)
            vls = [self._vl_of_eq(eq, 0), self._vl_of_eq(eq, 1)]
            if vls[0] is None or vls[1] is None:
                self.note("branch(es) whose ends are not on a node not added")
                continue
            shunts = [gch / 2, bch / 2, gch / 2, bch / 2]
            boundary = [x in self.boundary for x in vls]
            if boundary[0] != boundary[1]:
                # a line to a boundary node has its shunt admittance at the
                # network end, as PowSyBl converts it to a dangling line
                shunts = [0.0, 0.0, gch, bch] if boundary[0] else [gch, bch, 0.0, 0.0]
            line = {"id": eq["_id"], "r": num(eq, "r", 0.0), "x": num(eq, "x", 0.0), "g1": shunts[0],
                "b1": shunts[1], "g2": shunts[2], "b2": shunts[3], "voltageLevelId1": vls[0],
                "voltageLevelId2": vls[1], "operationalLimitsGroups1": self._rate(eq)}
            self._connect(line, ends[0], "1")
            self._connect(line, ends[1], "2")
            self.network["lines"].append(line)
        tapchangers:dict[str,list[dict]] = {}
        for tc in by_class(self.store, "RatioTapChanger", "PhaseTapChangerLinear", "PhaseTapChangerSymmetrical",
                "PhaseTapChangerAsymmetrical", "PhaseTapChangerTabular", "PhaseTapChanger"):
            tapchangers.setdefault(tc.get("TransformerEnd"), []).append(tc)
        steps_sv = {x.get("TapChanger"): num(x, "position") for x in by_class(self.store, "SvTapStep")}
        all_ends:dict[str,list[dict]] = {}
        for end in by_class(self.store, "PowerTransformerEnd"):
            all_ends.setdefault(end.get("PowerTransformer"), []).append(end)
        for tr in by_class(self.store, "PowerTransformer"):
            ends = sorted(all_ends.get(tr["_id"], []), key=lambda x: num(x, "endNumber", 0))
            if len(ends) not in (2, 3):
                self.note("transformer(s) without 2 or 3 ends not added")
                continue
            info = []
            for end in ends:
                term = self.get(end.get("Terminal"))
                node = (term or {}).get("TopologicalNode") or (term or {}).get("ConnectivityNode")
                where = self.bus_of_node.get(node)
                if where is None:
                    self.note("transformer(s) with an end not on a node not added")
                    info = []
                    break
                connected = flag(term, "connected", True)
                rho, alpha, corr = self._tap(tapchangers.get(end["_id"], []), steps_sv)
                info.append({"vl": where[0], "bus": where[1] if connected else None, "U": num(end, "ratedU"),
                    "r": num(end, "r", 0.0), "x": num(end, "x", 0.0), "g": num(end, "g", 0.0),
                    "b": num(end, "b", 0.0), "rho": rho, "alpha": alpha, "corr": corr, "term": term})
            if not info:
                continue
            sub = {"id": tr["_id"], "voltageLevels": []}
            if len(info) == 2:
                e1, e2 = info
                # tap changers are at the terminals: the impedance of both
                # ends referred to the inner side of end 2, then through the
                # tap of end 2 to its terminal (IIDM: impedance at side 2)
                k2 = (e2["U"] / e1["U"]) ** 2
                t2 = e2["rho"] ** 2
                item = {"id": tr["_id"], "r": (e1["r"] * k2 + e2["r"]) * t2, "x": (e1["x"] * k2 + e2["x"]) * t2,
                    "g": (e1["g"] / k2 + e2["g"]) / t2, "b": (e1["b"] / k2 + e2["b"]) / t2,
                    "ratedU1": e1["U"], "ratedU2": e2["U"],
                    "voltageLevelId1": e1["vl"], "voltageLevelId2": e2["vl"],
                    "operationalLimitsGroups1": self._rate(tr)}
                # IIDM: rho on side 1, V_int = rho exp(j alpha) V1
                rho = e2["rho"] / e1["rho"]
                alpha = e2["alpha"] - e1["alpha"]
                corr = {k: e1["corr"].get(k, 0.0) + e2["corr"].get(k, 0.0) for k in ("r", "x", "g", "b")}
                item["ratioTapChanger"] = {"tapPosition": 0, "steps": [{"rho": rho, **corr}]}
                item["phaseTapChanger"] = {"tapPosition": 0, "steps": [{"rho": 1.0, "alpha": alpha}]}
                self._connect(item, None if e1["bus"] is None else (e1["vl"], e1["bus"]), "1")
                self._connect(item, None if e2["bus"] is None else (e2["vl"], e2["bus"]), "2")
                sub["twoWindingsTransformers"] = [item]
            else:
                u0 = info[0]["U"]
                item = {"id": tr["_id"], "ratedU0": u0}
                for n, end in enumerate(info, 1):
                    k = (u0 / end["U"]) ** 2
                    item.update({f"r{n}": end["r"] * k, f"x{n}": end["x"] * k, f"g{n}": end["g"] / k,
                        f"b{n}": end["b"] / k, f"ratedU{n}": end["U"], f"voltageLevelId{n}": end["vl"],
                        f"ratioTapChanger{n}": {"tapPosition": 0, "steps": [{"rho": 1 / end["rho"], **end["corr"]}]},
                        f"phaseTapChanger{n}": {"tapPosition": 0, "steps": [{"rho": 1.0, "alpha": -end["alpha"]}]}})
                    self._connect(item, None if end["bus"] is None else (end["vl"], end["bus"]), str(n))
                sub["threeWindingsTransformers"] = [item]
            self.network["substations"].append(sub)

    def _tap(self, tcs:list[dict], steps_sv:dict) -> tuple[float,float,dict]:
        """Ratio factor, phase shift (degrees), and impedance corrections
        (percent) of the tap changers of a transformer end"""
        # pylint: disable=too-many-locals
        rho, alpha, corr = 1.0, 0.0, {}
        for tc in tcs:
            step = _first(num(tc, "step"), steps_sv.get(tc["_id"], math.nan), num(tc, "normalStep"),
                num(tc, "neutralStep"), 0.0)
            n = step - num(tc, "neutralStep", 0.0)
            cls = tc["_class"]
            if flag(tc, "controlEnabled", False):
                self.note("regulating tap changer(s) fixed at their current step")
            table = self.get(tc.get("RatioTapChangerTable") or tc.get("PhaseTapChangerTable"))
            if table is not None:
                points = [x for x in by_class(self.store, "RatioTapChangerTablePoint", "PhaseTapChangerTablePoint")
                    if (x.get("RatioTapChangerTable") or x.get("PhaseTapChangerTable")) == table["_id"]
                    and num(x, "step") == step]
                if points:
                    point = points[0]
                    rho *= num(point, "ratio", 1.0)
                    alpha += num(point, "angle", 0.0)
                    for key in ("r", "x", "g", "b"):
                        corr[key] = corr.get(key, 0.0) + num(point, key, 0.0)
                    continue
            if cls == "RatioTapChanger":
                rho *= 1 + n * num(tc, "stepVoltageIncrement", 0.0) / 100
            elif cls == "PhaseTapChangerLinear":
                alpha += n * num(tc, "stepPhaseShiftIncrement", 0.0)
            elif cls == "PhaseTapChangerSymmetrical":
                alpha += math.degrees(2 * math.atan(n * num(tc, "voltageStepIncrement", 0.0) / 200))
            elif cls == "PhaseTapChangerAsymmetrical":
                du = n * num(tc, "voltageStepIncrement", 0.0) / 100
                theta = math.radians(num(tc, "windingConnectionAngle", 90.0))
                dx, dy = 1 + du * math.cos(theta), du * math.sin(theta)
                alpha += math.degrees(math.atan2(dy, dx))
                rho *= math.hypot(dx, dy)
        return rho, alpha, corr

    def slack(self):
        """Slack terminal extensions"""
        refs = [x.get("AngleRefTopologicalNode") for x in by_class(self.store, "TopologicalIsland")]
        found = [self.bus_of_node[x] for x in refs if x in self.bus_of_node]
        if not found and self.priorities:
            found = [min(self.priorities)[1]]
        for vl_id, bus in found:
            self.network["extensions"].append({"id": vl_id, "slackTerminal": {"id": bus}})

    def unconverted(self):
        """Notes on classes that are not converted"""
        for cls in ("DCLineSegment", "DCNode", "DCSwitch", "DCBreaker", "DCGround", "DCConverterUnit",
                "Ground", "PetersenCoil", "GroundingImpedance"):
            items = by_class(self.store, cls)
            if items:
                self.note(f"'{cls}' element(s) not converted", len(items))

    def convert(self) -> tuple[dict,list[str]]:
        """The IIDM layout and notes"""
        self.priorities:list[tuple[float,tuple[str,str]]] = [] # pylint: disable=attribute-defined-outside-init
        self.topology()
        self.injections()
        self.branches()
        self.slack()
        self.unconverted()
        self.network["substations"].insert(0, {"id": "", "voltageLevels": list(self.vls.values())})
        for key, count in self.counts.items():
            self.notes.append(f"{count} {key}")
        return self.network, self.notes

def _first(*values:float) -> float:
    for value in values:
        if not math.isnan(value):
            return value
    return math.nan

DISTRIBUTION = {"TransformerTank", "ACLineSegmentPhase", "PerLengthPhaseImpedance", "PerLengthSequenceImpedance",
    "EnergyConsumerPhase", "LinearShuntCompensatorPhase", "SwitchPhase", "PowerElectronicsConnectionPhase"}
"""Classes of distribution CIM networks (not used by CGMES)"""

def is_cgmes(store:dict) -> bool:
    """Check whether an object store is a CGMES network: it has no
    distribution CIM classes, and no energy source with a voltage"""
    return not any(x.get("_class") in DISTRIBUTION or x.get("_class") == "EnergySource" and "voltageMagnitude" in x
        for x in store.values())

def cgmes_to_iidm(store:dict) -> tuple[dict,list[str]]:
    """The IIDM layout of a CGMES network and notes

    Exceptions
    ----------
    - `CimError`: the network has no nodes, or a value is not valid
    """
    return _Cgmes(store).convert()

_PROFILE = re.compile(r"_(EQ|SSH|TP|SV|DL|GL|EQ_BD|TP_BD|DY)(_\w+)?$", re.I)
"""CGMES profile file name suffix"""

def profile_stem(name:str) -> str|None:
    """The model name of a CGMES profile file name (`case_EQ.xml` ->
    `case`), `None` when the name has no profile suffix"""
    base = name.rsplit(".", 1)[0]
    match = _PROFILE.search(base)
    return base[:match.start()] if match else None
