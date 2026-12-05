# pylint: disable=too-many-lines,line-too-long
"""@private pandapower network reader

`parse_net(text)` converts a pandapower network saved as JSON
(`pandapower.to_json()`; tested with files of pandapower 2.14 and 3.5)
into a PYPOWER `ppc` dict of plain lists, plus notes about the data that
was not converted.
`converters.arras.pandapower.read()` calls it; pandapower is an input
format only. The file is read with `json` and nothing in it is run, so
pandapower need not be installed.

The conversion follows pandapower's own conversion to PYPOWER
(`pandapower.pd2ppc._pd2ppc()`, called by
`pandapower.converter.to_ppc()`; pandapower 3.5, BSD-3-Clause licensed,
https://www.pandapower.org): `build_bus.py`, `build_gen.py`,
`build_branch.py`, and `opf/make_objective.py`, with the `runpp()`
defaults `calculate_voltage_angles=True`, `switch_rx_ratio=2`,
`trafo3w_losses="hv"`, and `voltage_depend_loads=False`, and with these
differences:

  - transformers use the pandapower `"pi"` model, because a PYPOWER branch
    has one shunt susceptance split equally between its ends; the iron
    loss conductance (`pfe_kw`) and line shunt conductance (`g_us_per_km`)
    are dropped, as `to_ppc()` drops `BR_G`;
  - bus numbers are the pandapower bus index plus 1 (PYPOWER bus numbers
    start at 1), and the buses added for 3-winding transformer star points,
    extended ward internal buses, and open branch ends are numbered after
    the largest; buses joined by closed bus-bus switches without
    impedance become the bus with the smallest index;
  - `sgen`, `storage`, and `load` elements are always bus loads, also
    when `controllable` (pandapower makes them OPF generators);
  - branch `rateA` is the thermal rating (`max_i_ka`, `sn_mva`, times
    `df` and `parallel`); `max_loading_percent` is not applied;
  - bus voltage limits are `max_vm_pu` and `min_vm_pu` when given, else
    2.0 and 0.0 pu (pandapower's defaults); generator limits are
    `min/max_p_mw` and `min/max_q_mvar` when given, else -/+1e9;
  - the magnetizing susceptance of a transformer with a negative
    `i0_percent` is capacitive in files written by pandapower 2 and
    inductive in files written by pandapower 3, as each version computes
    it (a note counts them in the latter case);
  - two-terminal DC lines become `dcline` rows (pandapower adds a pair of
    generators for each instead);
  - bus voltages are the power flow results in the file (`res_bus`) of the
    buses that have them, else 1 pu and 0 degrees, with generator and
    external grid set points at their buses (`to_ppc(init="results")`
    needs results for every bus); an added bus starts at the voltage of
    the bus it replaces or is joined to.

What the PYPOWER format cannot hold is reported in the notes and dropped:
names, element types and zones that are not integers, voltage dependent
load fractions (loads are constant power), transformer tap
characteristics (`tap_dependency_table`; the tap step is used), tap
changers at a 3-winding transformer star point (treated as at the
winding), asymmetric impedances (the from-to values are used), DC buses,
lines, and converters, FACTS devices (`svc`, `ssc`, `tcsc`, `vsc`),
measurements, controllers, groups, reactive power costs, and costs of
elements other than external grids and generators.
"""

import json
import math
from typing import Any

class NetError(ValueError):
    """Raised for an unreadable pandapower network"""

_NAN = float("nan")

P_LIMIT = 1e9
"""Generator active and reactive power limit when none is given (MW,
MVAr; pandapower's `p_lim_default` and `q_lim_default`)"""

VMAX, VMIN = 2.0, 0.0
"""Bus voltage limits when none are given (pu; pandapower's defaults)"""

SWITCH_RX_RATIO = 2.0
"""R/X ratio of closed bus-bus switches with impedance (pandapower's
`switch_rx_ratio` default)"""

UNSUPPORTED = ["bus_dc", "line_dc", "source_dc", "load_dc", "svc", "ssc", "tcsc",
    "vsc", "vsc_stacked", "vsc_bipolar", "measurement", "group"]
"""Tables that are not converted"""

#
# JSON file -> tables
#
def _table(value:Any) -> list[dict]|None:
    """Rows of a serialized pandas DataFrame (`None` if `value` is not one)"""
    if not isinstance(value, dict) or not str(value.get("_class", "")).endswith("DataFrame"):
        return None
    obj = value.get("_object")
    if isinstance(obj, str):
        try:
            obj = json.loads(obj)
        except ValueError as err:
            raise NetError(f"table is not valid JSON ({err})") from err
    orient = value.get("orient", "split")
    if orient == "split" and isinstance(obj, dict) and "columns" in obj:
        columns = obj["columns"]
        index = obj.get("index") or list(range(len(obj.get("data", []))))
        return [{"_index": idx, **dict(zip(columns, row))} for idx, row in zip(index, obj.get("data", []))]
    if orient == "columns" and isinstance(obj, dict):
        index = list(dict.fromkeys(key for col in obj.values() for key in col))
        return [{"_index": _int(idx, idx), **{col: values.get(idx) for col, values in obj.items()}}
            for idx in index]
    raise NetError(f"table orientation '{orient}' is not supported")

def load_net(text:str) -> dict:
    """The tables (lists of row dicts with the DataFrame index as `_index`)
    and values of a pandapower JSON network

    Exceptions
    ----------
    - `NetError`: the text is not JSON or not a pandapower network
    """
    try:
        data = json.loads(text)
    except ValueError as err:
        raise NetError(f"not JSON ({err})") from err
    if not isinstance(data, dict) or data.get("_class") != "pandapowerNet":
        raise NetError("not a pandapower network (no pandapowerNet object)")
    obj = data.get("_object")
    if isinstance(obj, str):
        obj = json.loads(obj)
    if not isinstance(obj, dict) or "bus" not in obj:
        raise NetError("the network has no bus table")
    net = {}
    for key, value in obj.items():
        rows = _table(value)
        net[key] = rows if rows is not None else value
    return net

#
# values
#
def _isnan(value:Any) -> bool:
    return value is None or (isinstance(value, float) and math.isnan(value))

def _num(row:dict, key:str, default:float=_NAN) -> float:
    """A row value as a float (`default` when missing, null, or NaN)"""
    value = row.get(key)
    if _isnan(value) or isinstance(value, (str, dict, list)):
        return default
    return float(value)

def _int(value:Any, default:Any=0) -> Any:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default

def _on(row:dict, key:str="in_service") -> bool:
    value = row.get(key, True)
    return True if _isnan(value) else bool(value)

def _sign(value:float) -> float:
    return math.copysign(1.0, value) if value != 0 else 0.0

class _Find:
    """Union-find of bus indexes (the smallest index represents a group)"""
    def __init__(self):
        self.parent:dict[int,int] = {}
    def find(self, item:int) -> int:
        """Representative of `item`"""
        root = item
        while self.parent.get(root, root) != root:
            root = self.parent[root]
        while item != root:
            self.parent[item], item = root, self.parent.get(item, item)
        return root
    def union(self, a:int, b:int):
        """Join the groups of `a` and `b`"""
        a, b = self.find(a), self.find(b)
        if a != b:
            self.parent[max(a, b)] = min(a, b)

#
# pandapower network -> PYPOWER case
#
def parse_net(text:str) -> tuple[dict,list[str]]: # pylint: disable=too-many-locals,too-many-branches,too-many-statements
    """Convert a pandapower JSON network into a PYPOWER case dict

    Returns
    -------
    - `dict`: `version`, `baseMVA`, `bus`, `gen`, `branch`, and `gencost`,
      `dcline`, and `geodata` when the network has such data, plus
      `pandapower_version`
    - `list[str]`: notes on the network data that was not converted

    Exceptions
    ----------
    - `NetError`: the text is not a pandapower network, or an element
      refers to a bus that is not defined
    """
    net = load_net(text)
    notes:list[str] = []
    def table(name):
        value = net.get(name)
        return value if isinstance(value, list) else []
    base = float(net.get("sn_mva") or 1.0)
    major = _int(str(net.get("version") or "3").split(".", 1)[0], 3)
    f_hz = float(net.get("f_hz") or 50.0)
    buses = table("bus")
    if not buses:
        raise NetError("the network has no buses")
    kv = {}
    for row in buses:
        kv[_int(row["_index"])] = _num(row, "vn_kv", 0.0)
    bus_on = {_int(row["_index"]): _on(row) for row in buses}

    def bus_of(value, element):
        number = _int(value, None)
        if number not in kv:
            raise NetError(f"{element} refers to bus {value}, which is not defined")
        return number

    # closed bus-bus switches without impedance join buses
    groups = _Find()
    switches = table("switch")
    zswitch = []
    for row in switches:
        if row.get("et") == "b" and _on(row, "closed"):
            a, b = bus_of(row["bus"], "switch"), bus_of(row["element"], "switch")
            if _num(row, "z_ohm", 0.0) > 0:
                zswitch.append((a, b, _num(row, "z_ohm")))
            else:
                groups.union(a, b)
    merged = sum(1 for idx in kv if groups.find(idx) != idx)
    if merged:
        notes.append(f"{merged} bus(es) joined to another by closed bus-bus switches")

    # PYPOWER bus numbers and rows
    number = {idx: groups.find(idx) + 1 for idx in kv}
    nextbus = [max(kv) + 2]
    def newbus():
        nextbus[0] += 1
        return nextbus[0] - 1
    rows:dict[int,list] = {}
    for row in buses:
        idx = _int(row["_index"])
        if groups.find(idx) != idx:
            continue
        zone = _int(row.get("zone"), None)
        rows[number[idx]] = [number[idx], 1, 0.0, 0.0, 0.0, 0.0, 1, 1.0, 0.0, kv[idx],
            zone if zone is not None else 1, _num(row, "max_vm_pu", VMAX), _num(row, "min_vm_pu", VMIN)]
    if any(not _isnan(row.get("zone")) and _int(row.get("zone"), None) is None for row in buses):
        notes.append("bus zones that are not integers are set to 1")
    for idx, on in bus_on.items():
        if not on and groups.find(idx) == idx:
            rows[number[idx]][1] = 4
    def addbus(like, on=True):
        """Add a bus with the base and initial voltage of bus `like`"""
        bus = newbus()
        rows[bus] = [bus, 1 if on else 4, 0.0, 0.0, 0.0, 0.0, 1, rows[like][7], rows[like][8],
            rows[like][9], 1, VMAX, VMIN]
        return bus

    # voltages from results
    for row in table("res_bus"):
        idx = _int(row["_index"], None)
        if idx in kv and groups.find(idx) == idx and not math.isnan(_num(row, "vm_pu")):
            rows[number[idx]][7] = _num(row, "vm_pu")
            rows[number[idx]][8] = _num(row, "va_degree", 0.0)

    def on_bus(row, key="bus", element=""):
        idx = bus_of(row[key], element)
        return number[idx], bus_on[idx]

    # loads, generation, shunts
    pq_tables = {"load": 1, "sgen": -1, "storage": 1, "asymmetric_load": 1, "asymmetric_sgen": -1}
    vdl = 0
    for name, sign in pq_tables.items():
        for row in table(name):
            bus, on = on_bus(row, element=name)
            if not (on and _on(row)):
                continue
            scaling = _num(row, "scaling", 1.0)
            if name.startswith("asymmetric"):
                p = sum(_num(row, f"p_{x}_mw", 0.0) for x in "abc")
                q = sum(_num(row, f"q_{x}_mvar", 0.0) for x in "abc")
            else:
                p, q = _num(row, "p_mw", 0.0), _num(row, "q_mvar", 0.0)
                if name == "sgen":
                    p = min(max(p, _num(row, "min_p_mw", -math.inf)), _num(row, "max_p_mw", math.inf))
                    q = min(max(q, _num(row, "min_q_mvar", -math.inf)), _num(row, "max_q_mvar", math.inf))
            rows[bus][2] += sign * p * scaling
            rows[bus][3] += sign * q * scaling
            if name == "load" and any(_num(row, key, 0.0) for key in
                    ("const_z_p_percent", "const_i_p_percent", "const_z_q_percent", "const_i_q_percent")):
                vdl += 1
    if vdl:
        notes.append(f"{vdl} voltage dependent load(s) converted as constant power loads")
    if table("asymmetric_load") or table("asymmetric_sgen"):
        notes.append("asymmetric loads and static generators converted as the sum of their phases")
    for row in table("motor"):
        bus, on = on_bus(row, element="motor")
        if on and _on(row):
            p = _num(row, "pn_mech_mw", 0.0) / _num(row, "efficiency_percent", 100.0) * 100 \
                * _num(row, "loading_percent", 100.0) / 100 * _num(row, "scaling", 1.0)
            cosphi = _num(row, "cos_phi", 1.0)
            rows[bus][2] += p
            rows[bus][3] += math.sqrt(max((p / cosphi) ** 2 - p ** 2, 0.0)) if cosphi else 0.0
    for row in table("shunt"):
        bus, on = on_bus(row, element="shunt")
        if on and _on(row):
            idx = bus_of(row["bus"], "shunt")
            ratio = (kv[idx] / _num(row, "vn_kv", kv[idx])) ** 2
            step = _num(row, "step", 1.0)
            rows[bus][4] += _num(row, "p_mw", 0.0) * step * ratio
            rows[bus][5] -= _num(row, "q_mvar", 0.0) * step * ratio
            if row.get("step_dependency_table") is True:
                notes.append("shunt step characteristics (step_dependency_table) not converted; "
                    "the step value is used")
    for name in ("ward", "xward"):
        for row in table(name):
            bus, on = on_bus(row, element=name)
            if on and _on(row):
                rows[bus][2] += _num(row, "ps_mw", 0.0)
                rows[bus][3] += _num(row, "qs_mvar", 0.0)
                rows[bus][4] += _num(row, "pz_mw", 0.0)
                rows[bus][5] -= _num(row, "qz_mvar", 0.0)

    # generators: external grids, generators, extended ward internal sources
    gens:list[list] = []
    gen_of:dict[tuple,int] = {}
    def addgen(row, bus, on, vg, pg, qg, mbase, element): # pylint: disable=too-many-arguments,too-many-positional-arguments
        gen_of[(element, _int(row["_index"]))] = len(gens)
        gens.append([bus, pg, qg, _num(row, "max_q_mvar", P_LIMIT), _num(row, "min_q_mvar", -P_LIMIT),
            vg, mbase, 1 if on else 0, _num(row, "max_p_mw", P_LIMIT), _num(row, "min_p_mw", -P_LIMIT),
            0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0])
    res = {name: {_int(row["_index"]): row for row in table(f"res_{name}")} for name in ("ext_grid", "gen")}
    for row in table("ext_grid"):
        bus, on = on_bus(row, element="ext_grid")
        on = on and _on(row)
        result = res["ext_grid"].get(_int(row["_index"]), {})
        vm = _num(row, "vm_pu", 1.0)
        addgen(row, bus, on, vm, _num(result, "p_mw", 0.0), _num(result, "q_mvar", 0.0), base, "ext_grid")
        if on:
            rows[bus][1] = 3
            rows[bus][7] = vm
            rows[bus][8] = _num(row, "va_degree", 0.0)
    for row in table("gen"):
        bus, on = on_bus(row, element="gen")
        on = on and _on(row)
        result = res["gen"].get(_int(row["_index"]), {})
        vm = _num(row, "vm_pu", 1.0)
        addgen(row, bus, on, vm, _num(row, "p_mw", 0.0) * _num(row, "scaling", 1.0),
            _num(result, "q_mvar", 0.0), _num(row, "sn_mva", base), "gen")
        if on:
            if row.get("slack") is True:
                rows[bus][1] = 3
            elif rows[bus][1] != 3:
                rows[bus][1] = 2
            rows[bus][7] = vm
    branches:list[list] = []
    def addbranch(fbus, tbus, r, x, b, rate, ratio, angle, on): # pylint: disable=too-many-arguments,too-many-positional-arguments
        branches.append([fbus, tbus, r, x, b, rate, rate, rate, ratio, angle, 1 if on else 0, -360.0, 360.0])
        return len(branches) - 1
    for row in table("xward"):
        bus, on = on_bus(row, element="xward")
        on = on and _on(row)
        idx = bus_of(row["bus"], "xward")
        aux = addbus(bus, on)
        zbase = kv[idx] ** 2 / base
        addbranch(bus, aux, _num(row, "r_ohm", 0.0) / zbase, _num(row, "x_ohm", 0.0) / zbase, 0.0,
            0.0, 0.0, 0.0, on)
        vm = _num(row, "vm_pu", 1.0)
        rows[aux][1] = 2 if on else 4
        rows[aux][7] = vm
        gen_of[("xward", _int(row["_index"]))] = len(gens)
        gens.append([aux, 0.0, 0.0, P_LIMIT, -P_LIMIT, vm, base, 1 if on else 0, 0.0, 0.0,
            0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0])

    # branches
    open_ends:dict[tuple,set] = {}
    for row in switches:
        if row.get("et") in ("l", "t", "t3") and not _on(row, "closed"):
            open_ends.setdefault((row["et"], _int(row["element"])), set()).add(bus_of(row["bus"], "switch"))
    def ends(et, element, terminals, on):
        """PYPOWER buses of the branch ends, with a bus added at each open end
        (the branch is out of service when every end is open)"""
        opened = open_ends.get((et, element), set())
        out = []
        for idx in terminals:
            out.append(addbus(number[idx]) if idx in opened and on else number[idx])
        if opened and all(idx in opened for idx in terminals):
            return [number[idx] for idx in terminals], False
        return out, on

    shunt_g = 0
    for row in table("line"):
        fidx, tidx = bus_of(row["from_bus"], "line"), bus_of(row["to_bus"], "line")
        on = _on(row) and bus_on[fidx] and bus_on[tidx]
        (fbus, tbus), on = ends("l", _int(row["_index"]), (fidx, tidx), on)
        length, parallel = _num(row, "length_km", 1.0), _num(row, "parallel", 1.0)
        zbase = kv[fidx] ** 2 / base
        r = _num(row, "r_ohm_per_km", 0.0) * length / zbase / parallel
        x = _num(row, "x_ohm_per_km", 0.0) * length / zbase / parallel
        b = 2 * f_hz * math.pi * _num(row, "c_nf_per_km", 0.0) * 1e-9 * zbase * length * parallel
        if _num(row, "g_us_per_km", 0.0):
            shunt_g += 1
        rate = _num(row, "max_i_ka", 0.0) * _num(row, "df", 1.0) * parallel * kv[fidx] * math.sqrt(3)
        addbranch(fbus, tbus, r, x, b, rate, 0.0, 0.0, on)
    if shunt_g:
        notes.append(f"{shunt_g} line(s) have shunt conductance (g_us_per_km), which is not converted")

    trafo_notes = {"pfe": 0, "table": 0, "star": 0, "i0": 0}
    def transformer(t, hv, lv, on, element=None): # pylint: disable=too-many-locals,too-many-branches
        """Add the branch of a 2-winding transformer (`t`: dict of
        pandapower trafo columns; `hv`, `lv`: pandapower bus indexes, -1
        for a star bus; `element`: index of a `trafo` row, else `t` gives
        the PYPOWER buses `fbus` and `tbus`)"""
        kv_hv = kv[hv] if hv >= 0 else t["star_kv"]
        kv_lv = kv[lv] if lv >= 0 else t["star_kv"]
        vnh, vnl = t["vn_hv_kv"], t["vn_lv_kv"]
        shift = _num(t, "shift_degree", 0.0)
        tap_pos, side = _num(t, "tap_pos"), t.get("tap_side")
        if t.get("tap_dependency_table") is True:
            trafo_notes["table"] += 1
        if not math.isnan(tap_pos) and side in ("hv", "lv"):
            diff = tap_pos - _num(t, "tap_neutral", 0.0)
            percent, degree = _num(t, "tap_step_percent", 0.0), _num(t, "tap_step_degree", 0.0)
            kind = t.get("tap_changer_type")
            if _isnan(kind) or kind == "":
                kind = "Ideal" if t.get("tap_phase_shifter") is True else "Ratio"
            direction = 1 if side == "hv" else -1
            if kind == "Ideal":
                shift += direction * diff * degree if degree else \
                    direction * 2 * math.degrees(math.asin(diff * percent / 200))
            elif kind in ("Ratio", "Symmetrical"):
                vn = vnh if side == "hv" else vnl
                du = vn * diff * percent / 100
                cos, sin = math.cos(math.radians(degree)), math.sin(math.radians(degree))
                adjusted = math.sqrt((vn + du * cos) ** 2 + (du * sin) ** 2)
                shift += math.degrees(math.atan(direction * du * sin / (vn + du * cos)))
                if side == "hv":
                    vnh = adjusted
                else:
                    vnl = adjusted
        ratio = (vnh / vnl) / (kv_hv / kv_lv)
        sn, parallel = t["sn_mva"], _num(t, "parallel", 1.0)
        tap_lv = (vnl / kv_lv) ** 2 * base
        z = _num(t, "vk_percent", 0.0) / 100 / sn * tap_lv
        r = _num(t, "vkr_percent", 0.0) / 100 / sn * tap_lv
        x = _sign(z) * math.sqrt(max(z ** 2 - r ** 2, 0.0))
        pfe = _num(t, "pfe_kw", 0.0) * 1e-3
        ym = _num(t, "i0_percent", 0.0) / 100 * sn
        if pfe:
            trafo_notes["pfe"] += 1
        zbase = kv_lv ** 2 / base
        b = -math.sqrt(max(ym ** 2 - pfe ** 2, 0.0)) / t["vn_lv_kv"] ** 2 * zbase * parallel \
            / (vnl / t["vn_lv_kv"]) ** 2
        if ym < 0:
            # pandapower 2 makes the magnetizing susceptance of a negative
            # i0_percent capacitive, pandapower 3 inductive
            if major < 3:
                b = -b
            else:
                trafo_notes["i0"] += 1
        if element is None:
            fbus, tbus = t["fbus"], t["tbus"]
        else:
            (fbus, tbus), on = ends("t", element, (hv, lv), on)
        addbranch(fbus, tbus, r / parallel, x / parallel, b, sn * _num(t, "df", 1.0) * parallel,
            ratio, shift, on)

    for row in table("trafo"):
        hv, lv = bus_of(row["hv_bus"], "trafo"), bus_of(row["lv_bus"], "trafo")
        t = dict(row)
        t["vn_hv_kv"], t["vn_lv_kv"], t["sn_mva"] = _num(row, "vn_hv_kv"), _num(row, "vn_lv_kv"), _num(row, "sn_mva")
        transformer(t, hv, lv, _on(row) and bus_on[hv] and bus_on[lv], _int(row["_index"]))
    stars = []
    for row in table("trafo3w"):
        transformer3w(row, bus_of, kv, number, bus_on, addbus, ends, transformer, trafo_notes, stars)
    if stars:
        notes.append(f"added bus(es) {', '.join(map(str, stars))} as star points of 3-winding transformers")
    if trafo_notes["pfe"]:
        notes.append(f"{trafo_notes['pfe']} transformer winding(s) have iron losses (pfe_kw), "
            "which are not converted")
    if trafo_notes["table"]:
        notes.append(f"{trafo_notes['table']} transformer(s) have tap characteristics "
            "(tap_dependency_table), which are not converted; the tap step is used")
    if trafo_notes["i0"]:
        notes.append(f"{trafo_notes['i0']} transformer winding(s) have a negative i0_percent; "
            "their magnetizing susceptance is inductive, as pandapower 3 computes it "
            "(pandapower 2 made it capacitive)")
    if trafo_notes["star"]:
        notes.append(f"{trafo_notes['star']} 3-winding transformer(s) have the tap changer at the "
            "star point, converted as at the winding")

    asym = shunt_b = 0
    for row in table("impedance"):
        fidx, tidx = bus_of(row["from_bus"], "impedance"), bus_of(row["to_bus"], "impedance")
        on = _on(row) and bus_on[fidx] and bus_on[tidx]
        factor = base / _num(row, "sn_mva", base)
        rft, xft = _num(row, "rft_pu", 0.0), _num(row, "xft_pu", 0.0)
        if (_num(row, "rtf_pu", rft), _num(row, "xtf_pu", xft)) != (rft, xft):
            asym += 1
        gf, bf, gt, bt = (_num(row, key, 0.0) for key in ("gf_pu", "bf_pu", "gt_pu", "bt_pu"))
        b = 0.0
        if gf or gt or bf != bt:
            shunt_b += 1
        else:
            b = 2 * bf / factor
        addbranch(number[fidx], number[tidx], rft * factor, xft * factor, b, _num(row, "sn_mva", 0.0),
            0.0, 0.0, on)
    if asym:
        notes.append(f"{asym} asymmetric impedance(s) converted with their from-to impedance")
    if shunt_b:
        notes.append(f"{shunt_b} impedance(s) have shunt conductance or unequal shunt susceptance, "
            "which is not converted")
    for a, b, z in zswitch:
        zbase = kv[a] ** 2 / base
        rz, xz = SWITCH_RX_RATIO / math.sqrt(1 + SWITCH_RX_RATIO ** 2), 1 / math.sqrt(1 + SWITCH_RX_RATIO ** 2)
        addbranch(number[a], number[b], z / zbase * rz, z / zbase * xz, 0.0, 0.0, 0.0, 0.0,
            bus_on[a] and bus_on[b])
    if zswitch:
        notes.append(f"{len(zswitch)} closed bus-bus switch(es) with impedance converted to branches")

    dclines = []
    for row in table("dcline"):
        fidx, tidx = bus_of(row["from_bus"], "dcline"), bus_of(row["to_bus"], "dcline")
        on = _on(row) and bus_on[fidx] and bus_on[tidx]
        p, loss = _num(row, "p_mw", 0.0), _num(row, "loss_percent", 0.0) / 100
        loss0 = _num(row, "loss_mw", 0.0)
        dclines.append([number[fidx], number[tidx], 1 if on else 0, p, p * (1 - loss) - loss0, 0.0, 0.0,
            _num(row, "vm_from_pu", 1.0), _num(row, "vm_to_pu", 1.0), 0.0, _num(row, "max_p_mw", 0.0),
            _num(row, "min_q_from_mvar", 0.0), _num(row, "max_q_from_mvar", 0.0),
            _num(row, "min_q_to_mvar", 0.0), _num(row, "max_q_to_mvar", 0.0), loss0, loss])

    # buses that no reference bus supplies are out of service
    unsupplied = _isolate(rows, branches, gens)
    if unsupplied:
        notes.append(f"{unsupplied} bus(es) not connected to a reference bus set out of service (type NONE)")

    data:dict[str,Any] = {"version": "2", "baseMVA": base,
        "bus": [rows[key] for key in sorted(rows)], "gen": gens, "branch": branches,
        "pandapower_version": str(net.get("version") or "unknown")}
    if dclines:
        data["dcline"] = dclines
    gencost = _costs(table, gen_of, len(gens), notes)
    if gencost:
        data["gencost"] = gencost
    geodata = _geodata(buses, table("bus_geodata"), groups, number, notes)
    if geodata:
        data["geodata"] = geodata
    skipped = [f"{name} ({len(table(name))})" for name in UNSUPPORTED if table(name)]
    controllers = table("controller")
    if controllers:
        skipped.append(f"controller ({len(controllers)})")
    if skipped:
        notes.append("pandapower data not converted (rows): " + ", ".join(skipped))
    return data, notes

def transformer3w(row, bus_of, kv, number, bus_on, addbus, ends, transformer, trafo_notes, stars): # pylint: disable=too-many-arguments,too-many-positional-arguments,too-many-locals
    """Add the three branches and the star bus of a 3-winding transformer
    (`pandapower.build_branch._trafo_df_from_trafo3w()`)"""
    sides = ("hv", "mv", "lv")
    terminal = {side: bus_of(row[f"{side}_bus"], "trafo3w") for side in sides}
    on = _on(row) and all(bus_on[x] for x in terminal.values())
    sn = [_num(row, f"sn_{side}_mva") for side in sides]
    def delta(prefix):
        vk = [_num(row, f"{prefix}_{side}_percent", 0.0) for side in sides]
        return [sn[0] * vk[0] / min(sn[0], sn[1]), sn[0] * vk[1] / min(sn[1], sn[2]),
            sn[0] * vk[2] / min(sn[0], sn[2])]
    def wye(z):
        return [0.5 * sn[0] / sn[0] * (z[0] + z[2] - z[1]), 0.5 * sn[1] / sn[0] * (z[1] + z[0] - z[2]),
            0.5 * sn[2] / sn[0] * (z[2] + z[1] - z[0])]
    vk_d, vkr_d = delta("vk"), delta("vkr")
    vkr = wye(vkr_d)
    vki = wye([math.sqrt(max(a ** 2 - b ** 2, 0.0)) for a, b in zip(vk_d, vkr_d)])
    vk = [_sign(i) * math.sqrt(i ** 2 + r ** 2) for i, r in zip(vki, vkr)]
    star_kv = kv[terminal["hv"]]
    star = addbus(number[terminal["hv"]], on)
    stars.append(star)
    loss_side = row.get("loss_side") if not _isnan(row.get("loss_side")) else "hv"
    tap_side = row.get("tap_side")
    if row.get("tap_at_star_point") is True and tap_side in sides:
        trafo_notes["star"] += 1
    element = _int(row["_index"])
    for n, side in enumerate(sides):
        t = {"vn_hv_kv": _num(row, "vn_hv_kv"), "vn_lv_kv": _num(row, f"vn_{side}_kv"), "sn_mva": sn[n],
            "vk_percent": vk[n], "vkr_percent": vkr[n], "star_kv": star_kv,
            "shift_degree": 0.0 if side == "hv" else _num(row, f"shift_{side}_degree", 0.0),
            "pfe_kw": _num(row, "pfe_kw", 0.0) if loss_side == side else 0.0,
            "i0_percent": _num(row, "i0_percent", 0.0) if loss_side == side else 0.0,
            "tap_dependency_table": row.get("tap_dependency_table"), "parallel": 1.0, "df": 1.0}
        if tap_side == side:
            t.update({key: row.get(key) for key in ("tap_pos", "tap_neutral", "tap_step_percent",
                "tap_step_degree", "tap_changer_type", "tap_phase_shifter")})
            t["tap_side"] = "hv" if side == "hv" else "lv"
        (outer,), branch_on = ends("t3", element, (terminal[side],), on)
        if side == "hv":
            t["fbus"], t["tbus"] = outer, star
            transformer(t, terminal["hv"], -1, branch_on)
        else:
            t["fbus"], t["tbus"] = star, outer
            transformer(t, -1, terminal[side], branch_on)

def _isolate(rows:dict, branches:list, gens:list) -> int:
    """Set the type of buses that no reference bus reaches through in-service
    branches to NONE, and their branches and generators out of service"""
    links:dict[int,list] = {}
    for br in branches:
        if br[10] and rows[br[0]][1] != 4 and rows[br[1]][1] != 4:
            links.setdefault(br[0], []).append(br[1])
            links.setdefault(br[1], []).append(br[0])
    seen = {bus for bus, row in rows.items() if row[1] == 3}
    todo = list(seen)
    while todo:
        for nxt in links.get(todo.pop(), []):
            if nxt not in seen:
                seen.add(nxt)
                todo.append(nxt)
    count = 0
    for bus, row in rows.items():
        if bus not in seen and row[1] != 4:
            row[1] = 4
            count += 1
    for br in branches:
        if rows[br[0]][1] == 4 or rows[br[1]][1] == 4:
            br[10] = 0
    for gen in gens:
        if rows[gen[0]][1] == 4:
            gen[7] = 0
    return count

def _costs(table, gen_of:dict, ngen:int, notes:list) -> list[list]: # pylint: disable=too-many-locals
    """`gencost` rows of the generators (`poly_cost`, `pwl_cost`)"""
    costs:dict[int,list] = {}
    dropped = qcost = 0
    for row in table("poly_cost"):
        key = (row.get("et"), _int(row.get("element")))
        if key not in gen_of:
            dropped += 1
            continue
        if any(_num(row, x, 0.0) for x in ("cq0_eur", "cq1_eur_per_mvar", "cq2_eur_per_mvar2")):
            qcost += 1
        costs[gen_of[key]] = [2, 0.0, 0.0, 3, _num(row, "cp2_eur_per_mw2", 0.0),
            _num(row, "cp1_eur_per_mw", 0.0), _num(row, "cp0_eur", 0.0)]
    for row in table("pwl_cost"):
        key = (row.get("et"), _int(row.get("element")))
        if row.get("power_type", "p") == "q":
            qcost += 1
            continue
        if key not in gen_of:
            dropped += 1
            continue
        points, last, c0 = [], None, 0.0
        for lower, upper, slope in row.get("points") or []:
            if last is None:
                c0 += lower * slope
                points += [lower, c0]
            last = upper
            c0 += (upper - lower) * slope
            points += [upper, c0]
        costs[gen_of[key]] = [1, 0.0, 0.0, len(points) // 2] + points
    if dropped:
        notes.append(f"{dropped} cost row(s) of elements other than external grids and generators not converted")
    if qcost:
        notes.append(f"{qcost} reactive power cost(s) not converted")
    if not costs:
        return []
    return [costs.get(n, [2, 0.0, 0.0, 3, 0.0, 0.0, 0.0]) for n in range(ngen)]

def _geodata(buses:list, old:list, groups:_Find, number:dict, notes:list) -> list[list]:
    """`[bus, latitude, longitude]` rows of the bus coordinates (GeoJSON
    points `[longitude, latitude]` in the `geo` column, or `x`, `y` of the
    `bus_geodata` table of pandapower 2)"""
    coords = {}
    for row in buses:
        geo = row.get("geo")
        if isinstance(geo, str) and geo:
            try:
                geo = json.loads(geo)
            except ValueError:
                continue
        if isinstance(geo, dict) and geo.get("type") == "Point":
            coords[_int(row["_index"])] = tuple(geo.get("coordinates", [])[:2])
    for row in old:
        if not _isnan(row.get("x")) and not _isnan(row.get("y")):
            coords.setdefault(_int(row["_index"]), (row["x"], row["y"]))
    result, outside = [], 0
    for idx, xy in sorted(coords.items()):
        if idx not in number or len(xy) < 2 or groups.find(idx) != idx:
            continue
        lon, lat = float(xy[0]), float(xy[1])
        if abs(lat) > 90 or abs(lon) > 180:
            outside += 1
            continue
        result.append([number[idx], lat, lon])
    if outside:
        notes.append(f"{outside} bus coordinate(s) are not longitude and latitude; not converted")
    return result
