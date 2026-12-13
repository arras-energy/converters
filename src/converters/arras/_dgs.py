# pylint: disable=too-many-lines,line-too-long,unsubscriptable-object
# (unsubscriptable-object: pylint infers the ends of an element as None)
"""@private DIgSILENT PowerFactory DGS reader

`load_dgs(text)` reads a PowerFactory DGS file (ASCII, DGS 5 to 7) into
tables of rows by class (`ElmTerm`, `ElmLne`, ...), with each value typed
by its column header (`(a:40)` text, `(p)` object reference, `(i)`
integer, `(r)` real, also with a decimal comma). `dgs_to_iidm(tables)`
converts the network into the JSON layout of an IIDM network, which
`converters.arras._iidm.iidm_to_ppc()` then converts to PYPOWER tables,
so a DGS network follows the IIDM grid model as PowSyBl imports DGS
(https://powsybl.readthedocs.io, MPL-2.0; checked against the DGS test
files of powsybl-core and PowerFactory's own solved voltages):

  - each terminal (`ElmTerm`) is a bus at `uknom` (kV, line to line),
    with the voltage `m:u`, `m:phiu` of a PowerFactory solution when the
    file has it; closed couplers (`ElmCoup`) join terminals; an element
    is connected through its cubicle (`StaCubic`: terminal `fold_id`,
    element `obj_id`, side `obj_bus`) unless the cubicle's switch
    (`StaSwitch`) is open;
  - lines (`ElmLne`, `TypLne`): `rline`, `xline` (Ohm/km), `bline`
    (uS/km) or `cline` (uF/km), `gline` (uS/km) or `tline` (loss factor)
    times `dline` (km), for `nlnum` parallel lines;
  - two-winding transformers (`ElmTr2`, `TypTr2`): high voltage side 1,
    `uktr`, `pcutr`, `curmg`, `pfe` on `strn` at `utrn_l`, the ratio tap
    changer (`dutap` % per step on `tap_side`) and phase tap changer
    (`phitr` degrees per step) at `nntap` from `nntap0`, a phase shift of
    `nt2ag` times 30 degrees, and `ntnum` units in parallel;
  - common impedances (`ElmZpu`): `r_pu`, `x_pu` on `Sn` at the nominal
    voltage of the second terminal;
  - loads (`ElmLod`): `plini`, `qlini` times `scale0`; synchronous
    machines (`ElmSym`, `TypSym`), static generators (`ElmGenstat`), and
    external grids (`ElmXnet`): `pgini`, `qgini`, the voltage set point
    `usetp` (pu) when they control voltage (`av_mode` `constv`,
    `iv_mode` 1, or bus type `SL`/`PV`), reactive limits `q_min`, `q_max`
    (pu of the type's rating) or the type's `Q_min`, `Q_max` (Mvar), and
    `ngnum` units in parallel; the slack is the terminal of a machine
    with `ip_ctrl` 1 or bus type `SL`;
  - shunts (`ElmShnt`): capacitive (`qcapn` Mvar per step at `ushnm`) and
    inductive (`qrean` Mvar per step, or the reactance `xrea` Ohm) at
    `ncapa` steps.

Other classes (three-winding transformers, HVDC, motors, SVCs, ...) are
counted in the notes.
"""

import math
import re
from typing import Any

class DgsError(ValueError):
    """Raised for an unreadable DGS file"""

CONVERTED = {"ElmTerm", "StaCubic", "StaSwitch", "ElmCoup", "ElmLne", "TypLne", "ElmTr2", "TypTr2", "ElmZpu",
    "ElmLod", "ElmLodmv", "ElmLodlv", "TypLod", "TypLodmv", "TypLodlv", "ElmTr3", "TypTr3", "ElmSym", "TypSym", "ElmGenstat", "ElmXnet", "ElmShnt", "ElmNet", "ElmZone", "ElmArea",
    "General", "ChaRef", "ChaVec", "IntGrf", "IntGrfnet", "IntGrfcon", "ElmSite", "ElmSubstat", "ElmTrfstat",
    "IntFolder", "ElmBoundary", "IntCase"}
"""Classes that are converted or carry no network data"""

#
# file -> tables
#
_HEADER = re.compile(r"^\s*([^(\s]+)\s*(?:\(([a-z])(?::\d+)?\))?\s*$")

def _value(text:str, kind:str) -> Any:
    text = text.strip()
    if kind == "a":
        return text
    if text == "":
        return None
    if kind in ("r", "i", "p"):
        try:
            if kind == "r":
                return float(text.replace(",", "."))
            if kind == "i":
                return int(float(text.replace(",", ".")))
            return text
        except ValueError as err:
            raise DgsError(f"'{text}' is not a number") from err
    return text

def load_dgs(text:str) -> dict[str,list[dict]]:
    """The tables of a DGS file: rows of typed values by class

    Exceptions
    ----------
    - `DgsError`: the text is not a DGS file
    """
    text = text.lstrip("﻿")
    tables:dict[str,list[dict]] = {}
    columns:list[tuple[str,str]] = []
    table = None
    for raw in text.splitlines():
        line = raw.rstrip()
        if not line.strip() or line.lstrip().startswith("*"):
            continue
        if line.startswith("$$"):
            parts = line[2:].split(";")
            table = parts[0].strip()
            columns = []
            for part in parts[1:]:
                if not part.strip():
                    columns.append(("", "a"))
                    continue
                match = _HEADER.match(part)
                if match is None:
                    raise DgsError(f"column header '{part}' of '{table}' is not valid")
                columns.append((match.group(1), match.group(2) or "a"))
            tables.setdefault(table, [])
            continue
        if table is None:
            raise DgsError("data before the first table header ($$)")
        values = line.split(";")
        row = {name: _value(values[n], kind) if n < len(values) else None for n, (name, kind) in enumerate(columns)}
        tables[table].append(row)
    if not tables:
        raise DgsError("no tables")
    if "General" in tables:
        version = next((r.get("Val") for r in tables["General"] if str(r.get("Descr", "")).lower() == "version"), None)
        if version is not None and str(version).split(".", maxsplit=1)[0] not in ("5", "6", "7"):
            raise DgsError(f"DGS version {version} is not supported (use 5 to 7)")
    return tables

def _f(row:dict|None, key:str, default:float=math.nan) -> float:
    if row is None:
        return default
    value = row.get(key)
    if value is None or value == "":
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default

def _ok(value:float) -> bool:
    return not math.isnan(value)

def _pq(mode:str, p:float, q:float, s:float, cos:float, recap:float) -> tuple[float,float]|None: # pylint: disable=too-many-arguments,too-many-positional-arguments,too-many-return-statements
    """Active and reactive power from the input mode (`PQ`, `SP`, `SQ`,
    `PC`, `QC`, `SC`) or, when the mode is not given or its values are
    missing, from the values that are given; `recap` 1 for a leading power
    factor"""
    sign = -1.0 if recap == 1 else 1.0
    def qof(pp, ss):
        return sign * math.sqrt(max(ss * ss - pp * pp, 0.0))
    have = {"P": _ok(p), "Q": _ok(q), "S": _ok(s), "C": _ok(cos) and cos > 0}
    modes = {"PQ": ("P", "Q"), "SP": ("P", "S"), "SQ": ("Q", "S"), "PC": ("P", "C"), "QC": ("Q", "C"), "SC": ("S", "C")}
    order = ([mode.upper()] if mode and mode.upper() in modes else []) + list(modes)
    for key in order:
        if not all(have[x] for x in modes[key]):
            continue
        if key == "PQ":
            return p, q
        if key == "SP":
            return p, qof(p, s)
        if key == "SQ":
            return math.copysign(math.sqrt(max(s * s - q * q, 0.0)), 1.0), q
        if key == "PC":
            return p, qof(p, p / cos)
        if key == "QC":
            return abs(q) / math.tan(math.acos(min(cos, 1.0))) if cos < 1 else 0.0, q
        return s * cos, qof(s * cos, s)
    if have["P"]:
        return p, 0.0
    if have["Q"]:
        return 0.0, q
    return None

def _matrix(row:dict, name:str) -> list[list[float]]|None:
    """A matrix attribute (`name:SIZEROW`, `name:SIZECOL`, `name:i:j`)"""
    rows, cols = int(_f(row, f"{name}:SIZEROW", 0.0)), int(_f(row, f"{name}:SIZECOL", 0.0))
    if rows <= 0 or cols <= 0:
        return None
    return [[_f(row, f"{name}:{i}:{j}") for j in range(cols)] for i in range(rows)]

def _impedance(uk:float, pcu:float, s:float, u:float) -> complex:
    """Ohm at `u` kV from the short-circuit voltage (%) and copper losses
    (kW) on `s` MVA"""
    zpu, rpu = uk / 100, pcu / 1000 / s
    xpu = math.copysign(math.sqrt(max(zpu * zpu - rpu * rpu, 0.0)), uk)
    return complex(rpu, xpu) * u ** 2 / s

def _admittance(i0:float, pfe:float, s:float, u:float) -> complex:
    """Siemens at `u` kV from the no-load current (%) and iron losses (kW)
    on `s` MVA"""
    if i0 == 0:
        return 0j
    ypu, gpu = i0 / 100, pfe / 1000 / s
    return complex(gpu, -math.sqrt(max(ypu * ypu - gpu * gpu, 0.0))) * s / u ** 2

#
# tables -> IIDM layout
#
class _Dgs: # pylint: disable=too-many-instance-attributes
    """Conversion state"""

    def __init__(self, tables:dict[str,list[dict]]):
        self.t = tables
        self.by_id:dict[str,dict] = {}
        for cls, rows in tables.items():
            for row in rows:
                if row.get("ID") is not None:
                    row["_class"] = cls
                    self.by_id[str(row["ID"])] = row
        self.notes:list[str] = []
        self.counts:dict[str,int] = {}
        nets = tables.get("ElmNet", [])
        self.frequency = _f(nets[0], "frnom", 50.0) if nets else 50.0
        self.vl:dict[str,str] = {}          # terminal id -> voltage level id
        self.bus:dict[str,str] = {}         # terminal id -> bus id
        self.vls:dict[str,dict] = {}
        self.cubicles:dict[str,list[dict]] = {}
        self.network:dict[str,Any] = {"substations": [], "lines": [], "extensions": []}
        self.slack:list[str] = []

    def note(self, key:str, count:int=1):
        """Count a note"""
        self.counts[key] = self.counts.get(key, 0) + count

    def get(self, ident:Any) -> dict|None:
        """A row by id"""
        return self.by_id.get(str(ident)) if ident is not None else None

    def terminals(self): # pylint: disable=too-many-locals
        """Buses and voltage levels"""
        terms = [x for x in self.t.get("ElmTerm", []) if not int(_f(x, "outserv", 0))]
        if not terms:
            raise DgsError("the network has no terminals in service")
        parent = {str(x["ID"]): str(x["ID"]) for x in terms}
        def find(key):
            while parent[key] != key:
                parent[key] = parent[parent[key]]
                key = parent[key]
            return key
        cubic = {str(x["ID"]): x for x in self.t.get("StaCubic", [])}
        for coup in self.t.get("ElmCoup", []):
            if not int(_f(coup, "on_off", 1)) or int(_f(coup, "outserv", 0)):
                continue
            ends = [str(c["fold_id"]) for c in cubic.values() if str(c.get("obj_id")) == str(coup["ID"])]
            if len(ends) == 2 and all(x in parent for x in ends):
                parent[find(ends[0])] = find(ends[1])
        groups:dict[str,list[dict]] = {}
        for term in terms:
            groups.setdefault(find(str(term["ID"])), []).append(term)
        for root, members in groups.items():
            first = members[0]
            vn = _f(first, "uknom")
            if not vn > 0:
                raise DgsError(f"terminal '{first.get('loc_name')}' has no nominal voltage")
            vl_id = f"VL{root}"
            bus = {"id": str(first.get("loc_name") or first["ID"])}
            if _ok(_f(first, "m:u")):
                bus["v"], bus["angle"] = _f(first, "m:u") * vn, _f(first, "m:phiu", 0.0)
            self.vls[vl_id] = {"id": vl_id, "nominalV": vn, "topologyKind": "BUS_BREAKER",
                "busBreakerTopology": {"buses": [bus]}}
            for term in members:
                self.vl[str(term["ID"])] = vl_id
                self.bus[str(term["ID"])] = bus["id"]
        switches = {str(x.get("fold_id")): x for x in self.t.get("StaSwitch", [])}
        for cub in cubic.values():
            sw = switches.get(str(cub["ID"]))
            cub["_closed"] = sw is None or bool(int(_f(sw, "on_off", 1)))
            self.cubicles.setdefault(str(cub.get("obj_id")), []).append(cub)
        for cubs in self.cubicles.values():
            cubs.sort(key=lambda x: int(_f(x, "obj_bus", 0)))

    def ends(self, elem:dict, count:int) -> list[tuple[str,str|None]|None]:
        """(voltage level, bus or None when switched off) of each side of
        an element, by `obj_bus`"""
        out:list[tuple[str,str|None]|None] = [None] * count
        for cub in self.cubicles.get(str(elem["ID"]), []):
            side = int(_f(cub, "obj_bus", 0))
            term = str(cub.get("fold_id"))
            if side < count and term in self.vl:
                out[side] = (self.vl[term], self.bus[term] if cub["_closed"] else None)
        return out

    @staticmethod
    def _connect(item:dict, end:tuple[str,str|None]|None, side:str=""):
        if end is not None and end[1] is not None:
            item[f"bus{side}"] = end[1]
            item[f"connectableBus{side}"] = end[1]

    def _out(self, elem:dict) -> bool:
        return bool(int(_f(elem, "outserv", 0)))

    def lines(self): # pylint: disable=too-many-locals
        """Lines and common impedances"""
        omega = 2 * math.pi * self.frequency
        for line in self.t.get("ElmLne", []):
            ends = self.ends(line, 2)
            typ = self.get(line.get("typ_id"))
            if self._out(line) or None in ends:
                self.note("line(s) out of service or not connected at both ends not added")
                continue
            if typ is None or typ.get("_class") != "TypLne":
                self.note("line(s) without a line type (TypLne; towers and geometries are not converted) not added")
                continue
            km, n = _f(line, "dline", 1.0), max(1.0, _f(line, "nlnum", 1.0))
            b = _f(typ, "bline", math.nan)
            if not _ok(b) or (not b and _f(typ, "cline", 0.0)):
                b = omega * _f(typ, "cline", 0.0)   # uF/km -> uS/km
            g = _f(typ, "gline", math.nan)
            if not _ok(g):
                g = b * _f(typ, "tline", 0.0)
            b, g = b * 1e-6 * km * n, g * 1e-6 * km * n
            item = {"id": str(line.get("loc_name") or line["ID"]), "r": _f(typ, "rline", 0.0) * km / n,
                "x": _f(typ, "xline", 0.0) * km / n, "g1": g / 2, "g2": g / 2, "b1": b / 2, "b2": b / 2,
                "voltageLevelId1": ends[0][0], "voltageLevelId2": ends[1][0]}
            inom = _f(typ, "sline", 0.0) * n
            if inom > 0:
                item["operationalLimitsGroups1"] = [{"id": "DEFAULT", "currentLimits": {"permanentLimit": inom * 1000}}]
            self._connect(item, ends[0], "1")
            self._connect(item, ends[1], "2")
            self.network["lines"].append(item)
        for zpu in self.t.get("ElmZpu", []):
            ends = self.ends(zpu, 2)
            if self._out(zpu) or None in ends:
                self.note("common impedance(s) out of service or not connected at both ends not added")
                continue
            vn1, vn2 = self.vls[ends[0][0]]["nominalV"], self.vls[ends[1][0]]["nominalV"]
            sn = _f(zpu, "Sn", 100.0)
            if _f(zpu, "r_pu_ji", _f(zpu, "r_pu", 0.0)) != _f(zpu, "r_pu", 0.0) or \
                    _f(zpu, "x_pu_ji", _f(zpu, "x_pu", 0.0)) != _f(zpu, "x_pu", 0.0):
                self.note("asymmetric common impedance(s) converted with their i-j impedance")
            # per unit of each end's nominal voltage: a transformer of the
            # nominal voltages, its impedance at end 2
            name = str(zpu.get("loc_name") or zpu["ID"])
            yb = sn / vn2 ** 2
            item = {"id": name, "r": _f(zpu, "r_pu", 0.0) / yb, "x": _f(zpu, "x_pu", 0.0) / yb,
                "g": _f(zpu, "gi_pu", 0.0) * yb, "b": _f(zpu, "bi_pu", 0.0) * yb, "ratedU1": vn1, "ratedU2": vn2,
                "voltageLevelId1": ends[0][0], "voltageLevelId2": ends[1][0]}
            self._connect(item, ends[0], "1")
            self._connect(item, ends[1], "2")
            if (_f(zpu, "gj_pu", 0.0) or _f(zpu, "bj_pu", 0.0)) and ends[1][1] is not None:
                self.vls[ends[1][0]].setdefault("shuntCompensators", []).append({"id": f"{name}_end2",
                    "sectionCount": 1, "bus": ends[1][1], "shuntLinearModel": {"bPerSection": _f(zpu, "bj_pu", 0.0) * yb,
                    "gPerSection": _f(zpu, "gj_pu", 0.0) * yb, "maximumSectionCount": 1}})
            self.network["substations"].append({"id": name, "voltageLevels": [], "twoWindingsTransformers": [item]})

    def transformers(self): # pylint: disable=too-many-locals,too-many-statements
        """Two-winding transformers"""
        for tr in self.t.get("ElmTr2", []):
            ends = self.ends(tr, 2)
            typ = self.get(tr.get("typ_id"))
            if self._out(tr) or None in ends:
                self.note("transformer(s) out of service or not connected at both ends not added")
                continue
            if typ is None:
                raise DgsError(f"transformer '{tr.get('loc_name')}' has no type")
            s, uh, ul = _f(typ, "strn"), _f(typ, "utrn_h"), _f(typ, "utrn_l")
            if not (s > 0 and uh > 0 and ul > 0):
                raise DgsError(f"transformer type '{typ.get('loc_name')}' has no ratings")
            n = max(1.0, _f(tr, "ntnum", 1.0))
            z, ym = _impedance(_f(typ, "uktr", 0.0), _f(typ, "pcutr", 0.0), s, ul), \
                _admittance(_f(typ, "curmg", 0.0), _f(typ, "pfe", 0.0), s, ul)
            # the T model: the leakage impedance split by `itrdr`, `itrdl`
            # (0.5 by default) on each side of the magnetizing admittance
            zh = complex(z.real * _f(typ, "itrdr", 0.5), z.imag * _f(typ, "itrdl", 0.5))
            zl = z - zh
            zs = zh + zl + zh * zl * ym
            y1, y2 = (zl * ym / zs, zh * ym / zs) if zs != 0 else (ym, 0j)
            steps = _f(tr, "nntap", _f(typ, "nntap0", 0.0)) - _f(typ, "nntap0", 0.0)
            table = _matrix(tr, "mTaps")
            if table is not None and len(table[0]) == 5:
                # measured taps: voltage, angle, uk, copper losses, ratio
                index = int(_f(tr, "nntap", 0.0) - _f(typ, "ntpmn", 0.0))
                if not 0 <= index < len(table):
                    self.note("transformer tap(s) outside the tap range set to the nearest tap")
                    index = min(max(index, 0), len(table) - 1)
                row = table[index]
                z = _impedance(row[2], row[3], s, ul)
                zh = complex(z.real * _f(typ, "itrdr", 0.5), z.imag * _f(typ, "itrdl", 0.5))
                zl = z - zh
                zs = zh + zl + zh * zl * ym
                y1, y2 = (zl * ym / zs, zh * ym / zs) if zs != 0 else (ym, 0j)
                tap = row[4] * complex(math.cos(math.radians(row[1])), math.sin(math.radians(row[1])))
            else:
                tap = (1 + steps * _f(typ, "dutap", 0.0) / 100) * complex(math.cos(math.radians(steps * _f(typ, "phitr", 0.0))),
                    math.sin(math.radians(steps * _f(typ, "phitr", 0.0))))
            if int(_f(typ, "tap_side", 0.0)) == 0:
                # high voltage winding: uh * tap
                rho, alpha = 1 / abs(tap), -math.degrees(math.atan2(tap.imag, tap.real))
            else:
                # low voltage winding: ul * tap, the impedances referred
                # to the low voltage terminal
                rho, alpha = abs(tap), math.degrees(math.atan2(tap.imag, tap.real))
                zs, y1, y2 = zs * abs(tap) ** 2, y1 / abs(tap) ** 2, y2 / abs(tap) ** 2
            name = str(tr.get("loc_name") or tr["ID"])
            item = {"id": name, "r": zs.real / n, "x": zs.imag / n, "g": y1.real * n, "b": y1.imag * n,
                "ratedU1": uh, "ratedU2": ul, "ratedS": s * n,
                "voltageLevelId1": ends[0][0], "voltageLevelId2": ends[1][0],
                "ratioTapChanger": {"tapPosition": 0, "steps": [{"rho": rho}]},
                "phaseTapChanger": {"tapPosition": 0, "steps": [{"rho": 1.0, "alpha": alpha - 30 * _f(typ, "nt2ag", 0.0)}]}}
            if int(_f(tr, "i_auto", 0)):
                self.note("automatic tap changer(s) fixed at their current step")
            self._connect(item, ends[0], "1")
            self._connect(item, ends[1], "2")
            if y2 != 0 and ends[1][1] is not None:
                self.vls[ends[1][0]].setdefault("shuntCompensators", []).append({"id": f"{name}_magnetizing",
                    "sectionCount": 1, "bus": ends[1][1],
                    "shuntLinearModel": {"bPerSection": y2.imag * n, "gPerSection": y2.real * n, "maximumSectionCount": 1}})
            self.network["substations"].append({"id": name, "voltageLevels": [], "twoWindingsTransformers": [item]})
        self.three_windings()

    def three_windings(self): # pylint: disable=too-many-locals
        """Three-winding transformers: a star of three windings (high,
        medium, low voltage at `obj_bus` 0, 1, 2)"""
        for tr in self.t.get("ElmTr3", []):
            ends = self.ends(tr, 3)
            typ = self.get(tr.get("typ_id"))
            if self._out(tr) or None in ends:
                self.note("transformer(s) out of service or not connected at all ends not added")
                continue
            if typ is None:
                raise DgsError(f"transformer '{tr.get('loc_name')}' has no type")
            n = max(1.0, _f(tr, "nt3nm", 1.0))
            names = ("h", "m", "l")
            s = [_f(typ, f"strn3_{w}") for w in names]
            u = [_f(typ, f"utrn3_{w}") for w in names]
            if not all(x > 0 for x in s + u):
                raise DgsError(f"transformer type '{typ.get('loc_name')}' has no ratings")
            # pair impedances on the smaller rating of the pair, at 1 kV
            uk = [_f(typ, f"uktr3_{w}", 0.0) for w in names]
            pcu = [_f(typ, f"pcut3_{w}", 0.0) for w in names]
            table, measured = _matrix(tr, "mTaps"), int(_f(tr, "iMeasTap", 0.0))
            tap_row = None
            if table is not None and len(table[0]) == 8:
                # measured taps of one winding: voltage, angle, uk, copper losses
                w = names[measured]
                index = int(_f(tr, f"n3tap_{w}", 0.0) - _f(typ, f"n3tmn_{w}", 0.0))
                if not 0 <= index < len(table):
                    self.note("transformer tap(s) outside the tap range set to the nearest tap")
                    index = min(max(index, 0), len(table) - 1)
                tap_row = table[index]
                uk, pcu = tap_row[2:5], tap_row[5:8]
            zhm = _impedance(uk[0], pcu[0], min(s[0], s[1]), 1.0)
            zml = _impedance(uk[1], pcu[1], min(s[1], s[2]), 1.0)
            zlh = _impedance(uk[2], pcu[2], min(s[2], s[0]), 1.0)
            star = [(zhm + zlh - zml) / 2, (zhm + zml - zlh) / 2, (zml + zlh - zhm) / 2]
            ym = _admittance(_f(typ, "curm3", 0.0), _f(typ, "pfe", 0.0), s[0], 1.0)
            loc = int(_f(typ, "i3loc", 0.0))
            name = str(tr.get("loc_name") or tr["ID"])
            item = {"id": name, "ratedU0": 1.0}
            for k, w in enumerate(names):
                steps = _f(tr, f"n3tap_{w}", _f(typ, f"n3tp0_{w}", 0.0)) - _f(typ, f"n3tp0_{w}", 0.0)
                du, angle = steps * _f(typ, f"du3tp_{w}", 0.0) / 100, steps * _f(typ, f"ph3tr_{w}", 0.0)
                if tap_row is not None and k == measured:
                    du, angle = tap_row[0] / u[k] - 1, tap_row[1]
                y = ym if k == loc else 0j
                item[f"leg{k + 1}"] = {"r": star[k].real / n, "x": star[k].imag / n, "g": y.real * n, "b": y.imag * n,
                    "ratedU": u[k], "ratedS": s[k] * n,
                    "ratioTapChanger": {"tapPosition": 0, "steps": [{"rho": 1 / (1 + du)}]},
                    "phaseTapChanger": {"tapPosition": 0, "steps": [{"rho": 1.0, "alpha": -angle + 30 * _f(typ, f"nt3ag_{w}", 0.0)}]}}
                item[f"voltageLevelId{k + 1}"] = ends[k][0]
                self._connect(item, ends[k], str(k + 1))
            if int(_f(tr, "i_auto_hl", 0)) or int(_f(tr, "i_auto", 0)):
                self.note("automatic tap changer(s) fixed at their current step")
            self.network["substations"].append({"id": name, "voltageLevels": [], "threeWindingsTransformers": [item]})

    def _gen(self, elem:dict, end:tuple[str,str|None], cls:str): # pylint: disable=too-many-locals,too-many-branches
        typ = self.get(elem.get("typ_id"))
        n = max(1.0, _f(elem, "ngnum", 1.0))
        vn = self.vls[end[0]]["nominalV"]
        p, q = _f(elem, "pgini", 0.0) * n, _f(elem, "qgini", 0.0) * n
        bustp = str(elem.get("bustp") or "").upper()
        mode = str(elem.get("av_mode") or "").lower()
        regulating = mode == "constv" or int(_f(elem, "iv_mode", 0)) == 1 or bustp in ("SL", "PV") or cls == "ElmXnet" and bustp != "PQ"
        if cls == "ElmXnet" and not bustp:
            regulating = True
        gen = {"id": str(elem.get("loc_name") or elem["ID"]), "targetP": p, "localTargetQ": q,
            "minP": _f(elem, "Pmin_uc", -9999.0) * (n if cls == "ElmSym" else 1.0),
            "maxP": _f(elem, "Pmax_uc", 9999.0) * (n if cls == "ElmSym" else 1.0), "bus": end[1]}
        rating = _f(typ, "sgn", _f(elem, "sgn", math.nan))
        if cls == "ElmSym" and _ok(rating):
            gen["ratedS"] = rating * n
        if int(_f(elem, "iqtype", 0)) == 1 and typ is not None and _ok(_f(typ, "Q_min")):
            qmin, qmax = _f(typ, "Q_min") * n, _f(typ, "Q_max") * n
        elif _ok(_f(elem, "q_min")) and _ok(rating):
            qmin, qmax = _f(elem, "q_min") * rating * n, _f(elem, "q_max") * rating * n
        elif typ is not None and _ok(_f(typ, "q_min")) and _ok(rating):
            qmin, qmax = _f(typ, "q_min") * rating * n, _f(typ, "q_max") * rating * n
        else:
            qmin, qmax = -9999.0, 9999.0
        gen["minMaxReactiveLimits"] = {"minQ": qmin, "maxQ": qmax}
        if regulating:
            gen["voltageRegulation"] = {"mode": "VOLTAGE", "regulating": True, "targetValue": _f(elem, "usetp", 1.0) * vn}
        if int(_f(elem, "ip_ctrl", 0)) == 1 or bustp == "SL":
            self.slack.append(end[0])
        self.vls[end[0]].setdefault("generators", []).append(gen)

    def injections(self): # pylint: disable=too-many-branches,too-many-locals
        """Loads, generators, and shunts"""
        for cls in ("ElmLod", "ElmLodmv", "ElmLodlv"):
            for load in self.t.get(cls, []):
                end = self.ends(load, 1)[0]
                if self._out(load) or end is None or end[1] is None:
                    self.note("load(s) out of service or disconnected not added")
                    continue
                pq = _pq(str(load.get("mode_inp") or ""), _f(load, "plini"), _f(load, "qlini"), _f(load, "slini"),
                    _f(load, "coslini"), _f(load, "pf_recap", 0.0))
                if pq is None:
                    self.note("load(s) without power values not added")
                    continue
                scale = _f(load, "scale0", 1.0)
                p, q = pq[0] * scale, pq[1] * scale
                if cls == "ElmLodmv":
                    # medium voltage loads also have a generation part
                    gen = _pq("", _f(load, "pgini"), _f(load, "qgini"), _f(load, "sgini"), _f(load, "cosgini"),
                        _f(load, "pfg_recap", 0.0))
                    if gen is not None:
                        p, q = p - gen[0], q - gen[1]
                self.vls[end[0]].setdefault("loads", []).append({"id": str(load.get("loc_name") or load["ID"]),
                    "p0": p, "q0": q, "bus": end[1]})
        for cls in ("ElmSym", "ElmGenstat", "ElmXnet"):
            for elem in self.t.get(cls, []):
                end = self.ends(elem, 1)[0]
                if self._out(elem) or end is None or end[1] is None:
                    self.note("generator(s) out of service or disconnected not added")
                    continue
                if int(_f(elem, "i_mot", 0)) and cls == "ElmSym":
                    self.note("synchronous motor(s) converted as generators of negative power")
                self._gen(elem, end, cls)
        for shunt in self.t.get("ElmShnt", []):
            end = self.ends(shunt, 1)[0]
            if self._out(shunt) or end is None or end[1] is None:
                self.note("shunt(s) out of service or disconnected not added")
                continue
            kind = int(_f(shunt, "shtype", 2.0))
            u = _f(shunt, "ushnm", self.vls[end[0]]["nominalV"])
            steps = int(_f(shunt, "ncapa", 1.0))
            g = 0.0
            if kind == 2 and _ok(_f(shunt, "bcap")):
                # capacitor: susceptance and parallel conductance (uS)
                b, g = _f(shunt, "bcap") * 1e-6, _f(shunt, "gparac", 0.0) * 1e-6
            elif kind == 2:
                b = _f(shunt, "qcapn", 0.0) / u ** 2
            elif kind == 1 and (_f(shunt, "rrea", 0.0) or _f(shunt, "xrea", 0.0)):
                # reactor: resistance and reactance (Ohm)
                y = 1 / complex(_f(shunt, "rrea", 0.0), _f(shunt, "xrea", 0.0))
                b, g = y.imag, y.real
            elif kind == 1:
                b = -_f(shunt, "qrean", _f(shunt, "qcapn", 0.0)) / u ** 2
            else:
                self.note("R-L-C shunt(s) not added")
                continue
            self.vls[end[0]].setdefault("shuntCompensators", []).append({"id": str(shunt.get("loc_name") or shunt["ID"]),
                "sectionCount": steps, "bus": end[1],
                "shuntLinearModel": {"bPerSection": b, "gPerSection": g, "maximumSectionCount": max(steps, int(_f(shunt, "ncapx", 1.0)))}})

    def convert(self) -> tuple[dict,list[str]]:
        """The IIDM layout and notes"""
        self.terminals()
        self.lines()
        self.transformers()
        self.injections()
        if not self.slack:
            # no reference machine: the regulating machine of largest
            # active power (PowerFactory's own choice is not in the file)
            regulating = [(g["targetP"], vl["id"]) for vl in self.vls.values() for g in vl.get("generators", [])
                if g.get("voltageRegulation")]
            if regulating:
                self.slack.append(max(regulating)[1])
                self.note("network(s) without a reference machine: the bus of the regulating machine of largest active power is the reference")
        for vl in dict.fromkeys(self.slack):
            bus = self.vls[vl]["busBreakerTopology"]["buses"][0]["id"]
            self.network["extensions"].append({"id": vl, "slackTerminal": {"id": bus}})
        self.network["substations"].insert(0, {"id": "", "voltageLevels": list(self.vls.values())})
        for cls, rows in self.t.items():
            if cls not in CONVERTED and rows:
                self.note(f"'{cls}' object(s) not converted", len(rows))
        if self.t.get("ChaRef"):
            self.note("characteristic(s) (ChaRef) not applied", len(self.t["ChaRef"]))
        for key, count in self.counts.items():
            self.notes.append(f"{count} {key}")
        return self.network, self.notes

def dgs_to_iidm(tables:dict[str,list[dict]]) -> tuple[dict,list[str]]:
    """The IIDM layout of a DGS network and notes

    Exceptions
    ----------
    - `DgsError`: the network has no terminals, or an element is not valid
    """
    return _Dgs(tables).convert()
