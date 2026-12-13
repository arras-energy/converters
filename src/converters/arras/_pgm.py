# pylint: disable=line-too-long
"""@private power-grid-model input data reader

`parse_pgm(text)` converts the input data of a power-grid-model network,
serialized as JSON (`power_grid_model.utils.json_serialize()`, in the row
or compact layout), into a PYPOWER `ppc` dict of plain lists plus notes
on what was not converted. `converters.arras.pgm.read()` calls it; the
file is read with `json`, so power-grid-model need not be installed.

The conversion follows power-grid-model's symmetric (positive sequence)
component models (https://power-grid-model.readthedocs.io, MPL-2.0;
checked against power-grid-model 1.13 Newton-Raphson power flows) on a
100 MVA base, all values in SI units:

  - each node is a bus at `u_rated`; closed `link`s join their nodes into
    the bus of the first node; buses are numbered from 1 in node order;
  - `line`: `r1`, `x1` (Ohm), `c1` (F) and `tan1` (the shunt conductance
    is `tan1` times the susceptance, and becomes bus shunts at both ends);
    the rating is `sqrt(3) u_rated i_n`;
  - `generic_branch`: `r1`, `x1` (Ohm), `g1`, `b1` (S) at the to side's
    rated voltage in a pi model, with the off-nominal ratio `k` and the
    shift `theta` (rad);
  - `transformer`: `uk`, `pk`, `i0`, `p0` on `sn` at the to side's rated
    voltage `u2`, tap changer `tap_size` (V per step) on `tap_side`, and
    a phase shift of 30 degrees per `clock`; the magnetizing admittance is
    at the from side;
  - `three_winding_transformer`: a star bus at `u1` and one branch from
    each winding: the pairs' `uk_*` and `pk_*` referred to `sn_1` and
    turned into star impedances, the tap changer of `tap_side`, windings 2
    and 3 lagging by 30 degrees per `clock_12`, `clock_13`, and the
    magnetizing admittance split between winding 1 and the star bus;
  - `source`: a reference bus behind the source impedance
    (`u_rated^2 / sk`, `rx_ratio`) at `u_ref` and `u_ref_angle`; other
    sources are PV generators;
  - `sym_load`, `sym_gen`, `asym_load`, `asym_gen` (the sum of the
    phases): constant power loads (generators with the opposite sign);
    constant impedance ones become bus shunts;
  - `shunt`: `g1`, `b1` (S) as bus shunts.

What the PYPOWER format cannot hold is reported in the notes: constant
current loads (converted as constant power), regulators
(`transformer_tap_regulator`, `voltage_regulator`; taps are fixed), zero
sequence and grounding data, open branch ends, sensors and faults.
"""

import json
import math
from typing import Any

class PgmError(ValueError):
    """Raised for unreadable power-grid-model data"""

BASE_MVA = 100.0
"""System MVA base"""

FREQUENCY = 50.0
"""power-grid-model's system frequency (Hz)"""

VMAX, VMIN = 1.1, 0.9

SOURCE_SK, SOURCE_RX = 1e10, 0.1
"""power-grid-model's defaults of `sk` (VA) and `rx_ratio`"""

NOT_CONVERTED = ("sym_voltage_sensor", "asym_voltage_sensor", "sym_power_sensor", "asym_power_sensor",
    "sym_current_sensor", "asym_current_sensor", "fault")
REGULATORS = ("transformer_tap_regulator", "voltage_regulator")

def load_pgm(text:str) -> dict[str,list[dict]]:
    """The components of power-grid-model input data, as lists of rows

    Exceptions
    ----------
    - `PgmError`: the text is not power-grid-model input data
    """
    try:
        data = json.loads(text)
    except ValueError as err:
        raise PgmError(f"not JSON ({err})") from err
    if not isinstance(data, dict) or "data" not in data or data.get("type", "input") != "input":
        raise PgmError("not power-grid-model input data")
    if data.get("is_batch"):
        raise PgmError("batch data cannot be read")
    attrs = data.get("attributes") or {}
    out = {}
    for name, rows in data["data"].items():
        if not isinstance(rows, list):
            raise PgmError(f"component '{name}' is not a list")
        table = []
        for row in rows:
            if isinstance(row, list):
                if name not in attrs:
                    raise PgmError(f"component '{name}' has rows but no attributes")
                row = dict(zip(attrs[name], row))
            table.append(row)
        out[name] = table
    return out

def _v(row:dict, key:str, default:float=math.nan) -> float:
    value = row.get(key)
    if value is None or value == "" or isinstance(value, str) and value.lower() == "nan":
        return default
    try:
        return float(value)
    except (TypeError, ValueError) as err:
        raise PgmError(f"{row.get('id')}: {key} '{value}' is not a number") from err

def _on(row:dict, *keys:str) -> list[bool]:
    return [bool(int(_v(row, k, 1))) for k in keys]

class _Pgm: # pylint: disable=too-many-instance-attributes
    """Conversion state"""

    def __init__(self, comps:dict[str,list[dict]]):
        self.comps = comps
        self.notes:list[str] = []
        self.counts:dict[str,int] = {}
        self.bus:dict[Any,int] = {}
        self.buses:list[list] = []
        self.names:list[str] = []
        self.gens:list[list] = []
        self.branches:list[list] = []

    def note(self, key:str, count:int=1):
        """Count a note"""
        self.counts[key] = self.counts.get(key, 0) + count

    def _new_bus(self, vn_kv:float, name:str) -> int:
        number = len(self.buses) + 1
        self.buses.append([number, 1, 0.0, 0.0, 0.0, 0.0, 1, 1.0, 0.0, vn_kv, 1, VMAX, VMIN])
        self.names.append(name)
        return number

    def nodes(self):
        """Buses, with closed links joining nodes"""
        nodes = self.comps.get("node", [])
        if not nodes:
            raise PgmError("the network has no nodes")
        parent = {x["id"]: x["id"] for x in nodes}
        def find(key):
            while parent[key] != key:
                parent[key] = parent[parent[key]]
                key = parent[key]
            return key
        for link in self.comps.get("link", []):
            if link.get("from_node") not in parent or link.get("to_node") not in parent:
                raise PgmError(f"link {link.get('id')} refers to an undefined node")
            if all(_on(link, "from_status", "to_status")):
                a, b = find(link["from_node"]), find(link["to_node"])
                if a != b:
                    parent[b] = a
        numbers = {}
        for node in nodes:
            root = find(node["id"])
            if root not in numbers:
                u = _v(node, "u_rated")
                if not u > 0:
                    raise PgmError(f"node {node['id']} has no rated voltage")
                numbers[root] = self._new_bus(u / 1000, str(node["id"]))
            self.bus[node["id"]] = numbers[root]

    def at(self, row:dict, key:str) -> int:
        """Bus of a node reference"""
        if row.get(key) not in self.bus:
            raise PgmError(f"{row.get('id')}: {key} {row.get(key)} is not a node")
        return self.bus[row[key]]

    def vn(self, number:int) -> float:
        """Nominal voltage of a bus, V"""
        return self.buses[number-1][9] * 1000

    def shunt(self, number:int, g:float, b:float):
        """Add a shunt (S at the nominal voltage)"""
        vn2 = self.vn(number) ** 2 / 1e6
        self.buses[number-1][4] += g * vn2
        self.buses[number-1][5] += b * vn2

    def branch(self, f:int, t:int, r:float, x:float, b:float, rate:float, ratio:float, shift:float, status:bool):
        """Add a branch"""
        # pylint: disable=too-many-arguments,too-many-positional-arguments
        self.branches.append([f, t, r, x, b, rate, rate, rate, ratio, shift, 1 if status else 0, -360.0, 360.0])

    def lines(self):
        """Lines and generic branches"""
        for line in self.comps.get("line", []):
            f, t = self.at(line, "from_node"), self.at(line, "to_node")
            on = _on(line, "from_status", "to_status")
            vn = self.vn(t)
            zb = vn ** 2 / (BASE_MVA * 1e6)
            bsh = 2 * math.pi * FREQUENCY * _v(line, "c1", 0.0)
            gsh = bsh * _v(line, "tan1", 0.0)
            if not all(on):
                self.note("line(s) open at one or both ends out of service")
            elif gsh:
                self.shunt(f, gsh / 2, 0.0)
                self.shunt(t, gsh / 2, 0.0)
            i_n = _v(line, "i_n", 0.0)
            rate = math.sqrt(3) * vn * i_n / 1e6 if i_n and i_n < 1e30 else 0.0
            ratio = self.vn(t) / self.vn(f) if self.vn(f) != self.vn(t) else 0.0
            self.branch(f, t, _v(line, "r1", 0.0) / zb, _v(line, "x1", 0.0) / zb, bsh * zb, rate, ratio, 0.0, all(on))
        for row in self.comps.get("generic_branch", []):
            f, t = self.at(row, "from_node"), self.at(row, "to_node")
            on = _on(row, "from_status", "to_status")
            zb = self.vn(t) ** 2 / (BASE_MVA * 1e6)
            k = _v(row, "k", 1.0)
            if all(on) and _v(row, "g1", 0.0):
                # pi model: half the shunt conductance at each end
                g = _v(row, "g1", 0.0) * zb * BASE_MVA / 2
                self.buses[f-1][4] += g / k ** 2
                self.buses[t-1][4] += g
            self.branch(f, t, _v(row, "r1", 0.0) / zb, _v(row, "x1", 0.0) / zb, _v(row, "b1", 0.0) * zb,
                _v(row, "sn", 0.0) / 1e6, k, math.degrees(_v(row, "theta", 0.0)), all(on))

    def _tap(self, row:dict, side:int, u:float) -> float:
        """Rated voltage of a winding at the current tap"""
        if int(_v(row, "tap_side", 0)) != side:
            return u
        steps = _v(row, "tap_pos", 0.0) - _v(row, "tap_nom", 0.0)
        return u + steps * _v(row, "tap_size", 0.0)

    def transformers(self): # pylint: disable=too-many-locals
        """Two-winding transformers"""
        for row in self.comps.get("transformer", []):
            f, t = self.at(row, "from_node"), self.at(row, "to_node")
            on = _on(row, "from_status", "to_status")
            u1, u2, sn = _v(row, "u1"), _v(row, "u2"), _v(row, "sn")
            if not (u1 > 0 and u2 > 0 and sn > 0):
                raise PgmError(f"transformer {row.get('id')} has no rated voltages or power")
            u1t, u2t = self._tap(row, 0, u1), self._tap(row, 1, u2)
            z, r = _v(row, "uk", 0.0) * u2t ** 2 / sn, _v(row, "pk", 0.0) * u2t ** 2 / sn ** 2
            x = math.sqrt(max(z * z - r * r, 0.0))
            ym, g = _v(row, "i0", 0.0) * sn / u2t ** 2, _v(row, "p0", 0.0) / u2t ** 2
            b = -math.sqrt(max(ym * ym - g * g, 0.0))
            zb = self.vn(t) ** 2 / (BASE_MVA * 1e6)
            ratio = (u1t / u2t) / (self.vn(f) / self.vn(t))
            if all(on) and g:
                # power-grid-model's pi model: half the magnetizing
                # admittance at each end; the susceptance is the branch's
                self.buses[f-1][4] += g / 2 * (u2t / u1t) ** 2 * self.vn(f) ** 2 / 1e6
                self.buses[t-1][4] += g / 2 * self.vn(t) ** 2 / 1e6
            if not all(on):
                self.note("transformer(s) open at one or both ends out of service")
            self.branch(f, t, r / zb, x / zb, b * zb, sn / 1e6, ratio, 30.0 * _v(row, "clock", 0.0), all(on))
            self._regulated(row)

    def _regulated(self, row:dict):
        for reg in self.comps.get("transformer_tap_regulator", []):
            if reg.get("regulated_object") == row.get("id") and int(_v(reg, "status", 1)):
                self.note("transformer tap regulator(s) not converted (taps fixed at tap_pos)")

    def three_winding(self): # pylint: disable=too-many-locals
        """Three-winding transformers"""
        for row in self.comps.get("three_winding_transformer", []):
            ends = [self.at(row, f"node_{n}") for n in (1, 2, 3)]
            on = _on(row, "status_1", "status_2", "status_3")
            u = [self._tap(row, n, _v(row, f"u{n+1}")) for n in range(3)]
            sn = [_v(row, f"sn_{n}") for n in (1, 2, 3)]
            if not all(x > 0 for x in u + sn):
                raise PgmError(f"three-winding transformer {row.get('id')} has no rated voltages or powers")
            # short circuit voltages and losses of the pairs, referred to
            # sn_1, then to the windings (star), on the base u1, sn_1
            uk, ur = {}, {}
            for (i, j) in ((0, 1), (0, 2), (1, 2)):
                s = min(sn[i], sn[j])
                uk[(i, j)] = _v(row, f"uk_{i+1}{j+1}", 0.0) * sn[0] / s
                ur[(i, j)] = _v(row, f"pk_{i+1}{j+1}", 0.0) / s * sn[0] / s
            def leg(a, b, c):
                return (a + b - c) / 2
            zbase = u[0] ** 2 / sn[0]
            star = []
            for p, q, o in (((0, 1), (0, 2), (1, 2)), ((0, 1), (1, 2), (0, 2)), ((0, 2), (1, 2), (0, 1))):
                zk, rk = leg(uk[p], uk[q], uk[o]), leg(ur[p], ur[q], ur[o])
                xk = math.copysign(math.sqrt(abs(zk * zk - rk * rk)), zk)
                star.append(complex(rk, xk) * zbase)
            center = self._new_bus(u[0] / 1000, f"{row.get('id')}_star")
            zb = (u[0]) ** 2 / (BASE_MVA * 1e6)
            # the star bus is at winding 1: windings 2 and 3 lag it by 30
            # degrees per clock
            shifts = [0.0, -30.0 * _v(row, "clock_12", 0.0), -30.0 * _v(row, "clock_13", 0.0)]
            for n in range(3):
                ratio = (u[n] / u[0]) / (self.vn(ends[n]) / self.vn(center))
                self.branch(ends[n], center, star[n].real / zb, star[n].imag / zb, 0.0, sn[n] / 1e6, ratio, shifts[n], on[n])
            ym, g = _v(row, "i0", 0.0) * sn[0] / u[0] ** 2, _v(row, "p0", 0.0) / u[0] ** 2
            b = -math.sqrt(max(ym * ym - g * g, 0.0))
            if on[0]:
                # a pi model of winding 1: half at its terminal, half at
                # the star point
                self.shunt(ends[0], g / 2, b / 2)
                self.shunt(center, g / 2, b / 2)
            self._regulated(row)

    def injections(self): # pylint: disable=too-many-branches,too-many-locals
        """Sources, loads, generators, and shunts"""
        sources = [x for x in self.comps.get("source", []) if int(_v(x, "status", 1))]
        if not sources:
            raise PgmError("the network has no source in service")
        refs = set()
        for n, src in enumerate(sources):
            number = self.at(src, "node")
            vn = self.vn(number)
            sk = _v(src, "sk", SOURCE_SK)
            rx = _v(src, "rx_ratio", SOURCE_RX)
            zs = vn ** 2 / sk
            xs = zs / math.sqrt(1 + rx * rx)
            inner = self._new_bus(vn / 1000, f"{src.get('id')}_source")
            zb = vn ** 2 / (BASE_MVA * 1e6)
            self.branch(inner, number, rx * xs / zb, xs / zb, 0.0, 0.0, 0.0, 0.0, True)
            u_ref = _v(src, "u_ref", 1.0)
            self.buses[inner-1][7] = u_ref
            self.buses[inner-1][8] = math.degrees(_v(src, "u_ref_angle", 0.0))
            self.buses[inner-1][1] = 2
            self.gens.append([inner, 0.0, 0.0, 9999.0, -9999.0, u_ref, BASE_MVA, 1, 9999.0, -9999.0] + [0.0] * 11)
            if n == 0:
                refs.add(inner)
        if len(sources) > 1:
            self.note("source(s) other than the first converted as voltage regulating generators (no fixed angle)", len(sources) - 1)
        for number in refs:
            self.buses[number-1][1] = 3
        for kind, sign in (("sym_load", 1.0), ("sym_gen", -1.0), ("asym_load", 1.0), ("asym_gen", -1.0)):
            for row in self.comps.get(kind, []):
                if not int(_v(row, "status", 1)):
                    continue
                number = self.at(row, "node")
                p, q = row.get("p_specified", 0.0), row.get("q_specified", 0.0)
                if isinstance(p, list):
                    p, q = sum(float(x) for x in p), sum(float(x) for x in q)
                    self.note("asymmetric load(s) and generator(s) converted as symmetric (the sum of their phases)")
                p, q = float(p) * sign / 1e6, float(q) * sign / 1e6
                load_type = int(_v(row, "type", 0))
                if load_type == 1:
                    # constant impedance: a shunt of that power at 1 pu
                    self.buses[number-1][4] += p
                    self.buses[number-1][5] -= q
                    continue
                if load_type == 2:
                    self.note("constant current load(s) and generator(s) converted as constant power")
                self.buses[number-1][2] += p
                self.buses[number-1][3] += q
        for row in self.comps.get("shunt", []):
            if int(_v(row, "status", 1)):
                self.shunt(self.at(row, "node"), _v(row, "g1", 0.0), _v(row, "b1", 0.0))

    def convert(self) -> tuple[dict,list[str]]:
        """The PYPOWER case and notes"""
        self.nodes()
        self.injections()
        self.lines()
        self.transformers()
        self.three_winding()
        if self.comps.get("asym_line"):
            self.note("asymmetric line(s) not converted", len(self.comps["asym_line"]))
        for kind in REGULATORS:
            if self.comps.get(kind) and kind != "transformer_tap_regulator":
                self.note(f"'{kind}' component(s) not converted", len(self.comps[kind]))
        for kind in NOT_CONVERTED:
            if self.comps.get(kind):
                self.note(f"'{kind}' component(s) not converted", len(self.comps[kind]))
        known = {"node", "link", "line", "generic_branch", "transformer", "three_winding_transformer", "source",
            "sym_load", "sym_gen", "asym_load", "asym_gen", "shunt", "asym_line", *REGULATORS, *NOT_CONVERTED}
        for kind in self.comps:
            if kind not in known:
                self.note(f"'{kind}' component(s) not converted", len(self.comps[kind]))
        self._angles()
        for key, count in self.counts.items():
            self.notes.append(f"{count} {key}")
        return {"version": "2", "baseMVA": BASE_MVA, "bus": self.buses, "gen": self.gens,
            "branch": self.branches, "bus_name": self.names}, self.notes

    def _angles(self):
        """Initial bus angles: the reference angle shifted by the
        transformer clocks on the way (a flat start does not converge
        across a 150 degree shift)"""
        graph:dict[int,list[tuple[int,float]]] = {}
        for row in self.branches:
            if row[10]:
                graph.setdefault(row[0], []).append((row[1], -row[9]))
                graph.setdefault(row[1], []).append((row[0], row[9]))
        start = [row[0] for row in self.buses if row[1] == 3]
        seen = set(start)
        queue = list(start)
        while queue:
            nxt = []
            for bus in queue:
                for other, shift in graph.get(bus, []):
                    if other not in seen:
                        seen.add(other)
                        self.buses[other-1][8] = (self.buses[bus-1][8] + shift + 180) % 360 - 180
                        nxt.append(other)
            queue = nxt

def parse_pgm(text:str) -> tuple[dict,list[str]]:
    """The PYPOWER case dict of power-grid-model input data, and notes

    Exceptions
    ----------
    - `PgmError`: the text is not valid power-grid-model input data
    """
    return _Pgm(load_pgm(text)).convert()
