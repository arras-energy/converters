# pylint: disable=line-too-long
"""@private Distribution CIM (CIM100, CIMHub/GridAPPS-D) network converter

`cimdist_to_feeder(store)` converts the objects of a distribution CIM
network (IEC 61968/61970 CIM100 as CIMHub and GridAPPS-D write it, read by
`converters.arras._cgmes.load_rdf()`) into a
`converters.arras._feeder.Feeder`, whose `build()` gives
`module powerflow` objects:

  - nodes are the connectivity nodes, named by their names;
  - `EnergySource`: a swing node at `voltageMagnitude` (V, line to line)
    and `voltageAngle` (rad), with the nominal voltage `nominalVoltage`,
    behind its source impedance (`r`, `x`, `r0`, `x0`) when it has one;
  - `ACLineSegment`: the phases of its `ACLineSegmentPhase`s (by
    `sequenceNumber`, else A, B, C), its `length` (m), and the matrix of a
    `PerLengthPhaseImpedance` (`PhaseImpedanceData` `r`, `x`, `b` per m,
    by row and column), else of a `PerLengthSequenceImpedance` (`r`, `x`,
    `r0`, `x0`, `bch`, `b0ch` per m), else of its own sequence values
    (totals);
  - switches (`Switch`, `LoadBreakSwitch`, `Breaker`, `Recloser`, `Fuse`,
    `Sectionaliser`, `Disconnector`, `Jumper`): closed unless `open`
    (else `normalOpen`), per phase by `SwitchPhase`; without switch phases
    a device has the phases that the other links give both its nodes;
  - `PowerTransformer` with two `PowerTransformerEnd`s: a three-phase
    transformer (`connectionKind` D or Y/Yn), per unit resistance from the
    ends' `r` (or the mesh impedance's) and reactance from the
    `TransformerMeshImpedance` `x` (Ohm, on the from end's rating);
  - `TransformerTank`s of a `PowerTransformer`: single-phase
    transformers from their `TransformerTankInfo` (`TransformerEndInfo`
    `ratedS`, `ratedU`, `r`, and the `ShortCircuitTest`
    `leakageImpedance` as reactance), or, when a tank end has a
    `RatioTapChanger`, one regulator for the tanks between the same nodes,
    at the tap changers' `step`;
  - `LinearShuntCompensator`: capacitors at `sections` times `bPerSection`
    (by phase with `LinearShuntCompensatorPhase`), at `nomU`;
  - `EnergyConsumer`: ZIP loads from `p`, `q` (by phase with
    `EnergyConsumerPhase`) and the percentages of their
    `LoadResponseCharacteristic`; delta loads on phase pairs (a
    single-phase delta load on phase X is on X and the next phase);
  - `PowerElectronicsConnection` (photovoltaic and battery units): loads at
    minus `p`, `q` (generator sign, as CIMHub writes them).

Split-phase (`s1`, `s2`) secondaries, the equipment on them, and
transformers with three windings are not converted; the notes count them.
"""

import math

from converters.arras._cgmes import by_class, num, flag, terminals, CimError
from converters.arras._feeder import Feeder, FeederError

SWITCH_CLASSES = {"Switch": "switch", "LoadBreakSwitch": "switch", "Breaker": "switch", "Disconnector": "switch",
    "Jumper": "switch", "Recloser": "recloser", "Fuse": "fuse", "Sectionaliser": "sectionalizer"}

def _phase_letters(text:str) -> str:
    return "".join(x for x in "ABC" if x in str(text))

class _Dist: # pylint: disable=too-many-instance-attributes
    """Conversion state"""

    def __init__(self, store:dict):
        self.store = store
        self.feeder = Feeder()
        self.terminals = terminals(store)
        self.children:dict[str,list[dict]] = {}
        for obj in store.values():
            for key in ("ACLineSegment", "ShuntCompensator", "EnergyConsumer", "Switch", "PowerElectronicsConnection",
                    "PhaseImpedance", "TransformerTankInfo", "PowerTransformer", "TransformerTank", "TransformerEnd"):
                if key in obj and obj.get("_class") not in ("Terminal",):
                    self.children.setdefault(f"{key}:{obj[key]}", []).append(obj)
        self.node_phases:dict[str,set] = {}

    def get(self, ident:str|None) -> dict|None:
        """The object of an id"""
        return self.store.get(ident) if ident is not None else None

    def kids(self, key:str, ident:str, cls:str|None=None) -> list[dict]:
        """Objects that refer to `ident` by attribute `key`"""
        out = self.children.get(f"{key}:{ident}", [])
        return [x for x in out if cls is None or x.get("_class") == cls]

    def nodes(self, eq:dict) -> list[str|None]:
        """Node names of the terminals of an equipment"""
        out = []
        for term in self.terminals.get(eq["_id"], []):
            node = self.get(term.get("ConnectivityNode") or term.get("TopologicalNode"))
            out.append(node.get("name") or node["_id"] if node is not None else None)
        return out

    def name(self, obj:dict) -> str:
        """Name of an object"""
        return obj.get("name") or obj["_id"]

    def touch(self, node:str, phases:str):
        """Record the phases a link gives a node"""
        self.node_phases.setdefault(node, set()).update(phases)

    #
    # elements
    #
    def sources(self):
        """Swing nodes"""
        for src in by_class(self.store, "EnergySource"):
            nodes = self.nodes(src)
            if not nodes or nodes[0] is None:
                continue
            nominal = num(src, "nominalVoltage")
            vset = num(src, "voltageMagnitude", nominal)
            if math.isnan(vset):
                raise CimError(f"energy source '{self.name(src)}' has no voltage")
            z1 = complex(num(src, "r", 0.0), num(src, "x", 0.0))
            z0 = complex(num(src, "r0", z1.real), num(src, "x0", z1.imag))
            self.feeder.source(nodes[0], vset, math.degrees(num(src, "voltageAngle", 0.0)),
                nominal if not math.isnan(nominal) else vset, z1, z0)

    def lines(self): # pylint: disable=too-many-locals,too-many-branches
        """Lines"""
        for line in by_class(self.store, "ACLineSegment"):
            nodes = self.nodes(line)
            if len(nodes) != 2 or None in nodes:
                self.feeder.note("line(s) without two connected terminals not added")
                continue
            phase_rows = sorted(self.kids("ACLineSegment", line["_id"], "ACLineSegmentPhase"),
                key=lambda x: num(x, "sequenceNumber", 0))
            phases = "".join(str(x.get("phase", "")) for x in phase_rows) if phase_rows else "ABC"
            if any(p not in "ABC" for p in phases.replace("N", "")):
                self.feeder.note("split-phase (s1, s2) line(s) not converted")
                continue
            phases = phases.replace("N", "")
            length = num(line, "length", 0.0)
            if length <= 0:
                self.feeder.note("line(s) of zero length replaced by closed switches")
                self.feeder.switch("switch", self.name(line), nodes[0], nodes[1], phases, phases)
                continue
            n = len(phases)
            z = [[0j] * n for _ in range(n)]
            y = [[0.0] * n for _ in range(n)]
            imp = self.get(line.get("PerLengthImpedance"))
            if imp is not None and imp.get("_class") == "PerLengthPhaseImpedance":
                for row in self.kids("PhaseImpedance", imp["_id"], "PhaseImpedanceData"):
                    i, j = int(num(row, "row")) - 1, int(num(row, "column")) - 1
                    if i >= n or j >= n:
                        raise CimError(f"line '{self.name(line)}': impedance row {i+1}, column {j+1} for {n} phases")
                    z[i][j] = z[j][i] = complex(num(row, "r", 0.0), num(row, "x", 0.0))
                    y[i][j] = y[j][i] = num(row, "b", 0.0)
            else:
                if imp is not None:
                    seq, scale = imp, 1.0
                elif "r" in line or "x" in line:
                    seq, scale = line, 1 / length
                else:
                    self.feeder.note("line(s) given by wire and spacing assets (not converted) replaced by closed switches")
                    self.feeder.switch("switch", self.name(line), nodes[0], nodes[1], phases, phases)
                    continue
                z1 = complex(num(seq, "r", 0.0), num(seq, "x", 0.0)) * scale
                z0 = complex(num(seq, "r0", z1.real / scale), num(seq, "x0", z1.imag / scale)) * scale
                b1, b0 = num(seq, "bch", 0.0) * scale, num(seq, "b0ch", num(seq, "bch", 0.0)) * scale
                for i in range(n):
                    for j in range(n):
                        z[i][j] = (2 * z1 + z0) / 3 if i == j else (z0 - z1) / 3
                        y[i][j] = (2 * b1 + b0) / 3 if i == j else (b0 - b1) / 3
            for node in nodes:
                self.touch(node, phases)
            self.feeder.line(self.name(line), nodes[0], nodes[1], phases, length, z, y)

    def switches(self):
        """Switching devices (after the other links, which give their phases)"""
        for cls, kind in SWITCH_CLASSES.items():
            for sw in by_class(self.store, cls):
                nodes = self.nodes(sw)
                if len(nodes) != 2 or None in nodes:
                    continue
                is_open = flag(sw, "open", flag(sw, "normalOpen", False))
                rows = self.kids("Switch", sw["_id"], "SwitchPhase")
                if rows:
                    phases = "".join(sorted(_phase_letters("".join(str(x.get("phaseSide1", "")) for x in rows))))
                    closed = "".join(_phase_letters(x.get("phaseSide1", "")) for x in rows
                        if flag(x, "closed", not flag(x, "normalOpen", is_open)))
                else:
                    known = [self.node_phases.get(x) for x in nodes]
                    common = set("ABC")
                    for have in known:
                        if have:
                            common &= have
                    phases = "".join(x for x in "ABC" if x in common) or "ABC"
                    closed = "" if is_open else phases
                for node in nodes:
                    self.touch(node, phases)
                self.feeder.switch(kind, self.name(sw), nodes[0], nodes[1], phases, closed, num(sw, "ratedCurrent", 0.0))

    def transformers(self): # pylint: disable=too-many-locals,too-many-branches,too-many-statements
        """Transformers and regulators"""
        for tr in by_class(self.store, "PowerTransformer"):
            ends = sorted(self.kids("PowerTransformer", tr["_id"], "PowerTransformerEnd"), key=lambda x: num(x, "endNumber", 0))
            tanks = self.kids("PowerTransformer", tr["_id"], "TransformerTank")
            if ends:
                if len(ends) != 2:
                    self.feeder.note("transformer(s) with three windings not converted")
                    continue
                nodes = [self._end_node(x) for x in ends]
                if None in nodes:
                    continue
                e1, e2 = ends
                s, u1, u2 = num(e1, "ratedS"), num(e1, "ratedU"), num(e2, "ratedU")
                zb1, zb2 = u1 ** 2 / s, u2 ** 2 / s
                mesh = [x for x in self.kids("TransformerEnd", e1["_id"]) if x.get("_class") == "TransformerMeshImpedance"] \
                    or [x for x in by_class(self.store, "TransformerMeshImpedance") if x.get("FromTransformerEnd") == e1["_id"]]
                r = num(e1, "r", 0.0) / zb1 + num(e2, "r", 0.0) / zb2
                x = 0.0
                if mesh:
                    r = r or num(mesh[0], "r", 0.0) / zb1
                    x = num(mesh[0], "x", 0.0) / zb1
                kinds = [str(e.get("connectionKind", "Y")).upper() for e in (e1, e2)]
                connect = {("D", "Y"): "DELTA_GWYE", ("D", "YN"): "DELTA_GWYE", ("D", "D"): "DELTA_DELTA"}.get(
                    (kinds[0], kinds[1]), "WYE_WYE" if kinds[0].startswith("Y") and kinds[1].startswith("Y") else None)
                if connect is None:
                    self.feeder.note(f"transformer(s) connected {kinds[0]}-{kinds[1]} converted as WYE_WYE")
                    connect = "WYE_WYE"
                for node in nodes:
                    self.touch(node, "ABC")
                self.feeder.transformer(self.name(tr), nodes[0], nodes[1], "ABC", connect, s / 1000, u1 / 1000, u2 / 1000, r, x)
            elif tanks:
                self._tanks(tr, tanks)

    def _end_node(self, end:dict) -> str|None:
        term = self.get(end.get("Terminal"))
        node = self.get((term or {}).get("ConnectivityNode") or (term or {}).get("TopologicalNode"))
        return node.get("name") or node["_id"] if node is not None else None

    def _tanks(self, tr:dict, tanks:list[dict]): # pylint: disable=too-many-locals
        regulated = []
        for tank in tanks:
            ends = sorted(self.kids("TransformerTank", tank["_id"], "TransformerTankEnd"), key=lambda x: num(x, "endNumber", 0))
            if len(ends) != 2:
                self.feeder.note("transformer tank(s) with three windings (center-tapped) not converted")
                continue
            phases = [_phase_letters(e.get("orderedPhases", "")) for e in ends]
            if any(p in str(e.get("orderedPhases", "")) for e in ends for p in ("s1", "s2")):
                self.feeder.note("split-phase (s1, s2) transformer tank(s) not converted")
                continue
            nodes = [self._end_node(x) for x in ends]
            if None in nodes:
                continue
            info = self.get(tank.get("TransformerTankInfo"))
            infos = sorted(self.kids("TransformerTankInfo", info["_id"], "TransformerEndInfo"), key=lambda x: num(x, "endNumber", 0)) if info else []
            if len(infos) < 2:
                raise CimError(f"transformer tank '{self.name(tank)}' has no end information")
            changers = [x for e in ends for x in self.kids("TransformerEnd", e["_id"], "RatioTapChanger")]
            s, u1, u2 = num(infos[0], "ratedS"), num(infos[0], "ratedU"), num(infos[1], "ratedU")
            r = num(infos[0], "r", 0.0) / (u1 ** 2 / s) + num(infos[1], "r", 0.0) / (u2 ** 2 / s)
            tests = [x for x in by_class(self.store, "ShortCircuitTest") if x.get("EnergisedEnd") == infos[0]["_id"]]
            x = num(tests[0], "leakageImpedance", 0.0) / (u1 ** 2 / s) if tests else 0.0
            if changers:
                regulated.append((tank, nodes, phases[0], changers[0], s, u1, u2))
                continue
            for node in nodes:
                self.touch(node, phases[0])
            self.feeder.transformer(self.name(tank), nodes[0], nodes[1], phases[0], "SINGLE_PHASE", s / 1000, u1 / 1000, u2 / 1000, r, x)
        groups:dict[tuple,list] = {}
        for item in regulated:
            groups.setdefault(tuple(item[1]), []).append(item)
        for (a, b), items in groups.items():
            phases = "".join(sorted("".join(x[2] for x in items)))
            first = items[0][3]
            neutral = num(first, "neutralStep", 0.0)
            taps = {}
            for _, _, phase, changer, *_ in items:
                for p in phase:
                    taps[p] = int(round(num(changer, "step", neutral) - neutral))
            control = self.get(first.get("TapChangerControl")) or {}
            raise_taps = int(num(first, "highStep", 16) - neutral)
            ldc = (num(control, "lineDropR", 0.0), num(control, "lineDropX", 0.0)) if flag(control, "lineDropCompensation", False) else (0.0, 0.0)
            for node in (a, b):
                self.touch(node, phases)
            name = self.name(tr) if len(groups) == 1 else f"{self.name(tr)}_{len(self.feeder.links)}"
            self.feeder.regulator(name, a, b, phases, taps, num(first, "stepVoltageIncrement", 0.625), raise_taps,
                num(control, "targetValue", 120.0), num(control, "targetDeadband", 2.0), num(first, "ptRatio", 1.0),
                num(first, "ctRating", 0.0), ldc, ratio=items[0][6] / items[0][5])
            self.feeder.note("regulators keep the tap positions of the model (Control MANUAL)")

    def capacitors(self):
        """Shunt capacitors"""
        for cap in by_class(self.store, "LinearShuntCompensator"):
            nodes = self.nodes(cap)
            if not nodes or nodes[0] is None:
                continue
            rows = self.kids("ShuntCompensator", cap["_id"], "LinearShuntCompensatorPhase")
            delta = str(cap.get("phaseConnection", "Y")).upper().startswith("D")
            nom = num(cap, "nomU", 0.0)
            if rows:
                # per phase susceptances, at nomU (line to neutral for one phase)
                v_unit = nom if len(rows) == 1 or delta else nom / math.sqrt(3)
                kvar = {_phase_letters(x.get("phase", "")): num(x, "bPerSection", 0.0) * num(x, "sections", 1.0)
                    * v_unit ** 2 / 1000 for x in rows}
            else:
                # three-phase: the total susceptance at nomU line to line
                total = num(cap, "bPerSection", 0.0) * num(cap, "sections", num(cap, "normalSections", 1.0)) * nom ** 2 / 1000
                kvar = {x: total / 3 for x in "ABC"}
                v_unit = nom if delta else nom / math.sqrt(3)
            self.touch(nodes[0], "".join(kvar))
            self.feeder.capacitor(self.name(cap), nodes[0], kvar, v_unit, delta)

    def loads(self): # pylint: disable=too-many-locals
        """Loads and power electronics"""
        for load in by_class(self.store, "EnergyConsumer", "PowerElectronicsConnection"):
            nodes = self.nodes(load)
            if not nodes or nodes[0] is None:
                continue
            is_pec = load["_class"] == "PowerElectronicsConnection"
            sign = -1.0 if is_pec else 1.0
            key = "PowerElectronicsConnection" if is_pec else "EnergyConsumer"
            rows = self.kids(key, load["_id"], f"{key}Phase")
            if any(str(x.get("phase", "")) in ("s1", "s2") for x in rows):
                self.feeder.note("load(s) and generator(s) on split-phase (s1, s2) secondaries not converted")
                continue
            delta = str(load.get("phaseConnection", "Y")).upper().startswith("D")
            if rows:
                powers = {_phase_letters(x.get("phase", "")): complex(num(x, "p", 0.0), num(x, "q", 0.0)) for x in rows}
            else:
                total = complex(num(load, "p", 0.0), num(load, "q", 0.0))
                powers = {x: total / 3 for x in "ABC"}
            if delta:
                pairs = {"A": "AB", "B": "BC", "C": "CA"}
                powers = {pairs[x]: v for x, v in powers.items()}
            zip_ = self._zip(load)
            parts = {x: {kind: complex(s.real * fp, s.imag * fq) * sign for kind, (fp, fq) in zip_.items()} for x, s in powers.items()}
            self.touch(nodes[0], "".join(powers))
            if is_pec:
                self.feeder.note("photovoltaic and battery connection(s) converted as negative constant power loads")
            name = self.name(load)
            if is_pec:
                unit = self.get(load.get("PowerElectronicsUnit")) or {}
                name = f"{name}_{unit.get('_class', 'PowerElectronicsConnection')}"
            self.feeder.load(name, nodes[0], parts, delta)

    def _zip(self, load:dict) -> dict[str,tuple[float,float]]:
        response = self.get(load.get("LoadResponse"))
        if response is None:
            return {"power": (1.0, 1.0)}
        if flag(response, "exponentModel", False):
            self.feeder.note("exponential load model(s) converted as constant power")
            return {"power": (1.0, 1.0)}
        out = {}
        for kind, (p, q) in (("power", ("pConstantPower", "qConstantPower")), ("current", ("pConstantCurrent", "qConstantCurrent")),
                ("admittance", ("pConstantImpedance", "qConstantImpedance"))):
            out[kind] = (num(response, p, 0.0) / 100, num(response, q, 0.0) / 100)
        if sum(v[0] for v in out.values()) <= 0 and sum(v[1] for v in out.values()) <= 0:
            return {"power": (1.0, 1.0)}
        return out

    def convert(self) -> Feeder:
        """The feeder"""
        self.sources()
        self.lines()
        self.transformers()
        self.capacitors()
        self.loads()
        self.switches()
        return self.feeder

def cimdist_to_feeder(store:dict) -> Feeder:
    """The feeder of a distribution CIM network

    Exceptions
    ----------
    - `CimError`: a value is not valid or an object is missing
    """
    try:
        return _Dist(store).convert()
    except FeederError as err:
        raise CimError(str(err)) from err
