# pylint: disable=line-too-long
# (the BLOCKS table and the scripts are kept one entry per line)
"""@private OPAL-RT HYPERSIM device extracts and HyWorksApi scripts

`extract_to_ppc(extract)` converts the devices of a HYPERSIM design, as the
extract script (`EXTRACT_SCRIPT`) writes them with HYPERSIM's Python API
(`HyWorksApiGRPC`), to a PYPOWER `ppc` dict of plain lists, plus notes on
what was not converted. `IMPORT_SCRIPT` is the script that builds a
HYPERSIM design from a PSS/E RAW file with the same API.
`converters.arras.hypersim` calls them.

HYPERSIM design files (`.ecf`) are binary and their layout is not
published, so nothing here reads them: the scripts run in HYPERSIM's own
Python (`PythonHS`) on a computer where HYPERSIM is installed, and use only
documented `HyWorksApiGRPC` functions (`startAndConnectHypersim`,
`newDesign`, `importPSSE`, `saveDesignAs`, `openDesign`, `analyze`,
`getAllDevicesNames`, `getAllComponentParameters`, `getComponentParameter`,
`getDevicePins`, `closeDesign`, `closeHyperWorks`).

Extract layout (version 1)
--------------------------

    {
      "format": "converters.arras.hypersim",
      "version": 1,
      "design": "C:/.../case.ecf",            # optional
      "hypersim": "2025.2.1",                 # optional
      "frequency": 60,                        # optional (Hz)
      "devices": [
        {"name": "PI1",
         "type": "PI Section, 3-ph",          # optional
         "parameters": {"length": {"value": "100", "unit": "km", "label": "Line Length"},
                        "Rseq": ["0.3,0.03", "Ohm/km"],
                        "fBase": "60"},
         "pins": {"net_1": "BUS1", "net_2": "BUS2"}},
        ...
      ]
    }

A parameter is a dict (`value`, `unit`, `label`, all optional but
`value`), a `[value, unit]` list (what `getComponentParameter()` returns),
or a value. Values are text as HYPERSIM holds them: numbers, comma
separated numbers for phases and matrices, or keywords. Pins map a pin name
(`net_1`, `Net_2`, `net_1(a,b,c)`) to the name of the signal connected to
it; the signals of network pins are the buses. Other keys are kept by the
extract script for inspection (`raw`, `netlist`) and are not read.

Devices are classified by their `type` when the extract has one, else by
their pins and parameters (`classify()`), and their quantities are found
by attribute name, else by label (`BLOCKS`). Attribute names are those of
HYPERSIM's library documentation where it gives them (`length`, `pBase`,
`vBase`, `fBase`, `R`, `L`, `C`, `Rseq`, `Lseq`, `Cseq`, `P0`, `Q0`,
`ConnexPrim`); the labels are those of the documentation's mask tables.
The others are assumptions, and `BLOCKS` can be changed by the caller.
"""

import json
import math
import re

EXTRACT_FORMAT = "converters.arras.hypersim"
"""Value of the `format` key of an extract"""

EXTRACT_VERSION = 1
"""Layout version of the extracts this module reads"""

SMALL_IMPEDANCE = 1e-4
"""Reactance (pu) of a closed breaker or switch"""

#
# Quantities of each kind of device: (attribute names, label pattern, unit)
#
BLOCKS = {
    "line": {
        "length": (("length", "len"), r"^(line\s*)?length", "km"),
        "vBase": (("vBase",), r"^base\s*voltage", "kV"),
        "fBase": (("fBase",), r"^base\s*frequency", "Hz"),
        "Rseq": (("Rseq",), None, "ohm/km"),
        "Lseq": (("Lseq",), None, "H/km"),
        "Cseq": (("Cseq",), None, "F/km"),
        "R": (("R",), r"^resistance|^r$", "ohm/km"),
        "L": (("L",), r"^inductance|^l$", "H/km"),
        "C": (("C",), r"^capacitance|^c$", "F/km"),
    },
    "transformer": {
        "V1": (("V1", "Vnom1", "Vprim", "Uprim"), r"^(?!base).*(primary|winding\s*1).*voltage", "kV"),
        "V2": (("V2", "Vnom2", "Vsec", "Usec"), r"^(?!base).*(secondary|winding\s*2).*voltage", "kV"),
        "R1": (("R1",), r"^(?!.*neutral).*(primary.*\bR1\b|leakage resistance.*(primary|1))", "ohm"),
        "R2": (("R2",), r"^(?!.*neutral).*(secondary.*\bR2\b|leakage resistance.*(secondary|2))", "ohm"),
        "L1": (("L1",), r"^(?!.*neutral).*(primary.*\bL1\b|leakage inductance.*(primary|1))", "H"),
        "L2": (("L2",), r"^(?!.*neutral).*(secondary.*\bL2\b|leakage inductance.*(secondary|2))", "H"),
        "Sbase": (("Sbase", "pBase", "Pbase", "Snom"), r"^base\s*power", "MVA"),
        "fBase": (("fBase",), r"^base\s*frequency", "Hz"),
        "conn1": (("ConnexPrim", "Conn1"), r"^primary.*connection", ""),
        "conn2": (("ConnexSec", "Conn2"), r"^secondary.*connection", ""),
        "Rm": (("Rm",), r"^rm$", "ohm"),
        "Lm": (("Lm",), r"^lm$", "H"),
    },
    "load": {
        "P": (("P0", "P"), r"^p\s*0$|^nominal active power|^active power|^p$", "MW"),
        "Q": (("Q0", "Q"), r"^q\s*0$|^nominal reactive power|^reactive power|^q$", "Mvar"),
        "status": (("status", "loadStatus"), r"load status$|^status$", ""),
        "vBase": (("vBase", "Vbase"), r"^base\s*voltage", "kV"),
        "np": (("np", "Np"), r"^n\s*p$", ""),
        "nq": (("nq", "Nq"), r"^n\s*q$", ""),
    },
    "source": {
        "lftype": (("LFtype", "lfType", "busType", "LF_type"), r"^type$|load.?flow.*type|^bus type", ""),
        "V": (("LFvoltage", "Vlf", "LF_V", "Vpu"), r"^voltage$|load.?flow.*voltage", "pu"),
        "angle": (("LFangle", "Alf", "LF_angle"), r"^angle$|load.?flow.*angle", "deg"),
        "P": (("LFP", "Plf", "LF_P", "P"), r"^p$|load.?flow.*active", "MW"),
        "Q": (("LFQ", "Qlf", "LF_Q", "Q"), r"^q$|load.?flow.*reactive", "Mvar"),
        "Qmin": (("Qmin", "LFQmin"), r"^q\s*min", "Mvar"),
        "Qmax": (("Qmax", "LFQmax"), r"^q\s*max", "Mvar"),
        "mBase": (("pBase", "Sbase", "Snom", "Pnom"), r"^base\s*power|^nominal power", "MVA"),
        "vBase": (("vBase", "Vbase", "Vnom"), r"^base\s*voltage|^nominal.*voltage", "kV"),
    },
    "shunt": {
        "R": (("R",), r"^r$|^resistance", "ohm"),
        "L": (("L",), r"^l$|^inductance", "H"),
        "C": (("C",), r"^c$|^capacitance", "F"),
    },
    "switch": {},
}
"""Quantities read from each kind of device: attribute names (matched
without regard to case, the first found is used), a label pattern (a
regular expression matched to the parameter label in lower case, used when
no name matches), and the unit the converter works in (values with another
unit of the same kind are converted)"""

TYPES = [
    ("transformer", r"transformer"),
    ("source", r"load\s*flow\s*equivalent|machine|v\s*source|voltage\s*source|generator"),
    ("line", r"pi\s*section|constant\s*param|\bline\b|cable"),
    ("load", r"load"),
    ("switch", r"breaker|switch"),
    ("shunt", r"grounded|shunt"),
]
"""Device type patterns (regular expressions matched to the type in lower
case) and their kinds, in the order they are tried"""

GROUND = {"", "gnd", "ground", "0", "none"}
"""Signal names (lower case) that are not buses"""

class ExtractError(ValueError):
    """Raised for an extract that cannot be converted"""

#
# Units
#
_PREFIX = {"": 1.0, "k": 1e3, "M": 1e6, "G": 1e9, "m": 1e-3, "u": 1e-6, "n": 1e-9, "p": 1e-12}
_BASES = ("ohm", "var", "va", "hz", "deg", "pu", "v", "w", "h", "f", "m", "s", "a")

def _unit_part(text:str) -> tuple[str,float]|None:
    text = text.strip().replace("Ω", "ohm").replace("µ", "u").replace("μ", "u")
    if text.lower() in ("ohm", "ohms"):
        return "ohm", 1.0
    for base in _BASES:
        if text.lower().endswith(base):
            prefix = text[:len(text)-len(base)]
            if base in ("var", "va") and prefix == "m":
                prefix = "M"    # Mvar and MVA are often written in lower case
            if prefix in _PREFIX or prefix.lower() in ("k",):
                return base, _PREFIX.get(prefix, _PREFIX.get(prefix.lower(), 1.0))
            if prefix.lower() == "kilo":
                return base, 1e3
    return None

def unit_factor(given:str, wanted:str) -> float|None:
    """The factor from unit `given` to unit `wanted`, `None` if they are not
    of the same kind (`""` and `"pu"` are taken as no unit)"""
    if not given or not wanted or given.strip().lower() in ("pu", "-") or given == wanted:
        return 1.0
    def parse(text):
        parts = text.replace("rmsLL", "").replace("rmsLN", "").split("/")
        out = []
        for part in parts:
            found = _unit_part(part)
            if found is None:
                return None
            out.append(found)
        return out
    a, b = parse(given), parse(wanted)
    if a is None or b is None or len(a) != len(b) or any(x[0] != y[0] for x, y in zip(a, b)):
        return None
    factor = a[0][1] / b[0][1]
    for x, y in zip(a[1:], b[1:]):
        factor *= y[1] / x[1]
    return factor

#
# Extract access
#
def load_extract(source:str|dict) -> dict:
    """An extract from a dict, JSON text, or JSON file name

    Exceptions
    ----------
    - `ExtractError`: the text is not JSON or not an extract
    - `OSError`: the file cannot be read
    """
    if isinstance(source, dict):
        data = source
    else:
        text = source
        if not source.lstrip().startswith("{"):
            with open(source, "r", encoding="utf-8") as fh:
                text = fh.read()
        try:
            data = json.loads(text)
        except json.JSONDecodeError as err:
            raise ExtractError(f"not JSON ({err})") from err
    if not isinstance(data, dict) or data.get("format") != EXTRACT_FORMAT:
        raise ExtractError(f"not a HYPERSIM extract (no \"format\": \"{EXTRACT_FORMAT}\")")
    if int(data.get("version", 0)) > EXTRACT_VERSION:
        raise ExtractError(f"extract layout version {data.get('version')} is newer than "
            f"{EXTRACT_VERSION}")
    if not isinstance(data.get("devices"), list):
        raise ExtractError("the extract has no list of devices")
    return data

def _parameters(device:dict) -> dict[str,dict]:
    """The parameters of a device as {name: {value, unit, label}}"""
    out = {}
    for name, item in (device.get("parameters") or {}).items():
        if isinstance(item, dict):
            out[name] = {"value": item.get("value"), "unit": item.get("unit") or "",
                "label": item.get("label") or ""}
        elif isinstance(item, (list, tuple)):
            out[name] = {"value": item[0] if item else None,
                "unit": item[1] if len(item) > 1 and item[1] else "", "label": ""}
        else:
            out[name] = {"value": item, "unit": "", "label": ""}
    return out

def _pins(device:dict) -> dict[str,str]:
    """Network pins (lower case, without phase suffix) and their signals"""
    out = {}
    for pin, signal in (device.get("pins") or {}).items():
        key = re.sub(r"\(.*\)$", "", str(pin)).strip().lower()
        if re.fullmatch(r"net_?\d+", key) and signal is not None \
                and str(signal).strip().lower() not in GROUND:
            out[key.replace("net", "net_").replace("__", "_")] = str(signal).strip()
    return out

def find(device:dict, kind:str, quantity:str, blocks:dict|None=None) -> dict|None:
    """The parameter of a device that holds a quantity, `None` if it has none

    The parameter is found by attribute name first (without regard to
    case), else by its label; a parameter whose name contains `lf` comes
    first among several with matching labels.
    """
    names, label, _ = (blocks or BLOCKS)[kind][quantity]
    params = _parameters(device)
    lower = {key.lower(): key for key in params}
    for name in names:
        if name.lower() in lower:
            return params[lower[name.lower()]] | {"name": lower[name.lower()]}
    if label:
        found = [key for key, item in params.items()
            if re.search(label, str(item["label"]).strip().lower())]
        found.sort(key=lambda x: "lf" not in x.lower())
        if found:
            return params[found[0]] | {"name": found[0]}
    return None

def _numbers(text) -> list[float]|None:
    """The numbers of a value (comma, semicolon, or blank separated);
    `None` for an expression or text"""
    if isinstance(text, (int, float)) and not isinstance(text, bool):
        return [float(text)]
    if isinstance(text, (list, tuple)):
        try:
            return [float(x) for x in text]
        except (TypeError, ValueError):
            return None
    text = str(text or "").strip().strip("[]")
    if not text or text.startswith("="):
        return None
    try:
        return [float(x) for x in re.split(r"[,;\s]+", text) if x]
    except ValueError:
        return None

class _Device:
    """A device of an extract with unit-aware access to its quantities"""

    def __init__(self, device:dict, kind:str, blocks:dict, notes:list):
        self.device = device
        self.name = str(device.get("name", "?"))
        self.kind = kind
        self.blocks = blocks
        self.notes = notes
        self.pins = _pins(device)

    def param(self, quantity:str) -> dict|None:
        """The parameter of a quantity"""
        return find(self.device, self.kind, quantity, self.blocks)

    def values(self, quantity:str, default_unit:str|None=None) -> list[float]|None:
        """The numbers of a quantity in the unit of `BLOCKS` (`None` if the
        device has no such parameter or its value is not a number)"""
        item = self.param(quantity)
        if item is None:
            return None
        numbers = _numbers(item["value"])
        if numbers is None:
            if str(item["value"] or "").strip().startswith("="):
                self.notes.append(f"{self.name}: parameter '{item['name']}' is an expression "
                    f"({item['value']}); not evaluated")
            return None
        wanted = self.blocks[self.kind][quantity][2]
        unit = item["unit"] or (default_unit or "")
        factor = unit_factor(unit, wanted)
        if factor is None:
            self.notes.append(f"{self.name}: unit '{unit}' of '{item['name']}' is not "
                f"'{wanted}'; value used as {wanted}")
            factor = 1.0
        return [x * factor for x in numbers]

    def value(self, quantity:str, default:float|None=None, default_unit:str|None=None) -> float|None:
        """The first number of a quantity"""
        values = self.values(quantity, default_unit)
        return values[0] if values else default

    def text(self, quantity:str) -> str:
        """The text of a quantity (lower case, `""` if none)"""
        item = self.param(quantity)
        return str(item["value"]).strip().lower() if item and item["value"] is not None else ""

    def label(self, quantity:str) -> str:
        """The label (and name) of a quantity's parameter, lower case"""
        item = self.param(quantity)
        return f"{item['label']} {item['name']}".lower() if item else ""

def classify(device:dict, blocks:dict|None=None) -> str|None: # pylint: disable=too-many-return-statements
    """The kind of a device (a key of `BLOCKS`), `None` if it is not one
    the converter reads"""
    blocks = blocks or BLOCKS
    kind = str(device.get("type") or "").strip().lower()
    if kind:
        for name, pattern in TYPES:
            if re.search(pattern, kind):
                return name
        return None
    pins = _pins(device)
    def has(what, quantity):
        return find(device, what, quantity, blocks) is not None
    if len(pins) >= 2 and has("line", "length"):
        return "line"
    if len(pins) >= 2 and has("transformer", "V1") and has("transformer", "V2"):
        return "transformer"
    if pins and has("source", "lftype"):
        return "source"
    if pins and has("load", "P") and has("load", "Q"):
        return "load"
    return None

def _natural(text:str) -> list:
    return [int(x) if x.isdigit() else x.lower() for x in re.split(r"(\d+)", text)]

def _sequence(values:list[float]|None, which:int=1) -> float|None:
    """Positive sequence value of a list: [zero, positive] sequence values,
    a per mode list (the aerial mode), or a square matrix by phase (mean
    self value less mean mutual value)"""
    if not values:
        return None
    size = int(round(math.sqrt(len(values))))
    if size >= 2 and size * size == len(values):
        diag = [values[k*size+k] for k in range(size)]
        off = [values[i*size+j] for i in range(size) for j in range(size) if i != j]
        return sum(diag) / size - sum(off) / len(off)
    return values[which] if len(values) > which else values[0]

def _lftype(text:str) -> int|None:
    """PYPOWER bus type of a load flow type (3 swing, 2 PV, 1 PQ)"""
    if re.search(r"swing|slack|ref", text):
        return 3
    if re.search(r"\bpv\b|^pv", text):
        return 2
    if re.search(r"\bpq\b|^pq", text):
        return 1
    return None

def extract_to_ppc(extract:dict, blocks:dict|None=None, base_mva:float=100.0) -> tuple[dict,list[str]]:
    """Convert the devices of an extract to a PYPOWER case

    Arguments
    ---------
    - `extract`: extract dict (`load_extract()`)
    - `blocks`: quantities of each kind of device (default `BLOCKS`)
    - `base_mva`: system base power (MVA)

    Returns
    -------
    - `dict`: `ppc` dict (`version`, `baseMVA`, `bus`, `gen`, `branch`)
    - `list[str]`: notes on what was not converted

    Exceptions
    ----------
    - `ExtractError`: no device connects to a bus, or a bus has no base
      voltage
    """
    # pylint: disable=too-many-locals,too-many-branches,too-many-statements
    blocks = blocks or BLOCKS
    notes:list[str] = []
    devices, skipped = [], {}
    for item in extract["devices"]:
        kind = classify(item, blocks)
        if kind is None:
            label = str(item.get("type") or "unknown type")
            skipped[label] = skipped.get(label, 0) + 1
            continue
        device = _Device(item, kind, blocks, notes)
        if not device.pins:
            notes.append(f"{device.name}: no network pin is connected to a bus; not converted")
            continue
        devices.append(device)
    if skipped:
        notes.append("devices not converted: " + ", ".join(f"{count} {name}"
            for name, count in sorted(skipped.items())))
    signals = sorted({s for d in devices for s in d.pins.values()}, key=_natural)
    if not signals:
        raise ExtractError("no device of the extract is connected to a bus")
    number = {s: k + 1 for k, s in enumerate(signals)}
    notes.insert(0, f"{len(signals)} bus(es) numbered in the natural order of their signal names "
        f"(1 = {signals[0]}" + (f", {len(signals)} = {signals[-1]})" if len(signals) > 1 else ")"))
    frequency = float(extract.get("frequency") or 0.0)
    if not frequency:
        bases = [d.value("fBase") for d in devices if d.kind in ("line", "transformer")
            and d.param("fBase")]
        frequency = next((x for x in bases if x), 60.0)
    omega = 2 * math.pi * frequency

    # base voltages (kV, line to line): sources, lines, loads, then windings
    basekv:dict[str,float] = {}
    def propose(signal, kv, rank, found):
        if kv and kv > 0 and (signal not in found or found[signal][1] > rank):
            found[signal] = (kv, rank)
    found:dict[str,tuple[float,int]] = {}
    for d in devices:
        pins = list(d.pins.values())
        if d.kind == "source":
            kv = d.value("vBase")
            if kv and re.search(r"\bln\b|rmsln|v\s*source", d.label("vBase") + " "
                    + str(d.device.get("type") or "").lower()):
                kv *= math.sqrt(3)
            propose(pins[0], kv, 0, found)
        elif d.kind == "line":
            kv = d.value("vBase")
            if kv and "ll" not in d.label("vBase").replace("all", ""):
                kv *= math.sqrt(3)     # line base voltages are rms line to neutral
            for signal in pins:
                propose(signal, kv, 1, found)
        elif d.kind == "load":
            propose(pins[0], d.value("vBase"), 2, found)
        elif d.kind == "transformer":
            for signal, quantity in zip((d.pins.get("net_1"), d.pins.get("net_2")), ("V1", "V2")):
                if signal:
                    propose(signal, d.value(quantity), 3, found)
    basekv = {s: kv for s, (kv, _) in found.items()}
    links = [d for d in devices if d.kind in ("line", "switch") and len(d.pins) >= 2]
    changed = True
    while changed:
        changed = False
        for d in links:
            a, b = d.pins.get("net_1"), d.pins.get("net_2")
            if a and b and (a in basekv) != (b in basekv):
                basekv[b if a in basekv else a] = basekv[a if a in basekv else b]
                changed = True
    missing = [s for s in signals if s not in basekv]
    if missing:
        raise ExtractError(f"no base voltage for bus(es) {', '.join(missing[:5])}"
            + (" ..." if len(missing) > 5 else "") + " (no source, line, load, or "
            "transformer connected to them gives one)")

    bus = {s: [number[s], 1, 0.0, 0.0, 0.0, 0.0, 1, 1.0, 0.0, basekv[s], 1, 1.1, 0.9]
        for s in signals}
    gen, branch = [], []
    def zbase(signal):
        return basekv[signal] ** 2 / base_mva
    counts = {"delta": 0, "magnetizing": 0, "nonconstant": 0, "switch": 0, "swing": 0,
        "disabled": 0}
    for d in devices:
        pins = d.pins
        if d.kind == "line":
            a, b = pins.get("net_1"), pins.get("net_2")
            if not (a and b):
                notes.append(f"{d.name}: a line end is not connected; not converted")
                continue
            length = d.value("length", 1.0)
            r1, l1, c1 = (_sequence(d.values(x)) for x in ("Rseq", "Lseq", "Cseq"))
            if r1 is None or l1 is None:
                r1, l1, c1 = (_sequence(d.values(x)) for x in ("R", "L", "C"))
            if r1 is None or l1 is None:
                notes.append(f"{d.name}: no resistance or inductance; not converted")
                continue
            z = zbase(a)
            branch.append([number[a], number[b], r1 * length / z, omega * l1 * length / z,
                omega * (c1 or 0.0) * length * z, 0.0, 0.0, 0.0, 0.0, 0.0, 1, -360.0, 360.0])
        elif d.kind == "transformer":
            a, b = pins.get("net_1"), pins.get("net_2")
            v1, v2 = d.value("V1"), d.value("V2")
            if not (a and b and v1 and v2):
                notes.append(f"{d.name}: a winding is not connected or has no rated voltage; "
                    "not converted")
                continue
            # PYPOWER puts the tap at the from end and the impedance at the to
            # end, so the winding impedances are referred to the secondary
            n2 = (v1 / v2) ** 2
            r = (d.value("R2", 0.0) or 0.0) + (d.value("R1", 0.0) or 0.0) / n2
            x = omega * ((d.value("L2", 0.0) or 0.0) + (d.value("L1", 0.0) or 0.0) / n2)
            z = zbase(b)
            ratio = (v1 / basekv[a]) / (v2 / basekv[b])
            if "delta" in d.text("conn1") + d.text("conn2"):
                counts["delta"] += 1
            if d.value("Rm") or d.value("Lm"):
                counts["magnetizing"] += 1
            branch.append([number[a], number[b], r / z, x / z, 0.0, 0.0, 0.0, 0.0, ratio, 0.0,
                1, -360.0, 360.0])
        elif d.kind == "switch":
            a, b = pins.get("net_1"), pins.get("net_2")
            if a and b:
                counts["switch"] += 1
                branch.append([number[a], number[b], 0.0, SMALL_IMPEDANCE, 0.0, 0.0, 0.0, 0.0,
                    0.0, 0.0, 1, -360.0, 360.0])
        elif d.kind == "load":
            status = d.text("status")
            if status and re.search(r"disable|off|^0$", status):
                counts["disabled"] += 1
                continue
            row = bus[next(iter(pins.values()))]
            row[2] += d.value("P", 0.0) or 0.0
            row[3] += d.value("Q", 0.0) or 0.0
            if d.value("np") or d.value("nq"):
                counts["nonconstant"] += 1
        elif d.kind == "shunt":
            signal = next(iter(pins.values()))
            kv2 = basekv[signal] ** 2
            row = bus[signal]
            r, l, c = d.value("R"), d.value("L"), d.value("C")
            if r:
                row[4] += kv2 / r
            if l:
                row[5] -= kv2 / (omega * l)
            if c:
                row[5] += kv2 * omega * c
        elif d.kind == "source":
            if len(pins) > 1:
                notes.append(f"{d.name}: connected to {len(pins)} buses; taken at "
                    f"{next(iter(pins.values()))}")
            signal = next(iter(pins.values()))
            kind = _lftype(d.text("lftype"))
            if kind is None:
                notes.append(f"{d.name}: load flow type '{d.text('lftype')}' not understood; "
                    "taken as PQ")
                kind = 1
            # a load flow equivalent gives its powers in W and var
            watts = "W" if re.search(r"equivalent", str(d.device.get("type") or "").lower()) else None
            vars_ = "var" if watts else None
            vm = d.value("V", 1.0) or 1.0
            row = bus[signal]
            if kind > row[1]:
                row[1] = kind
            if kind == 3:
                counts["swing"] += 1
                row[7], row[8] = vm, d.value("angle", 0.0) or 0.0
            elif kind == 2 and row[1] == 2:
                row[7] = vm
            gen.append([number[signal], d.value("P", 0.0, watts) or 0.0,
                d.value("Q", 0.0, vars_) or 0.0, d.value("Qmax", 9999.0, vars_),
                d.value("Qmin", -9999.0, vars_), vm if kind > 1 else 1.0,
                d.value("mBase", base_mva) or base_mva, 1, 9999.0, -9999.0] + [0.0] * 11)
    if counts["swing"] > 1:
        notes.append(f"{counts['swing']} swing sources; their buses are all reference buses")
    if not counts["swing"]:
        notes.append("no swing source; the case has no reference bus")
    if counts["delta"]:
        notes.append(f"{counts['delta']} transformer(s) have a delta winding; the phase shift "
            "of their connection is not converted")
    if counts["magnetizing"]:
        notes.append(f"{counts['magnetizing']} transformer(s) have magnetizing impedance "
            "(Rm, Lm), which is not converted")
    if counts["nonconstant"]:
        notes.append(f"{counts['nonconstant']} load(s) vary with voltage (np, nq); converted "
            "as constant power loads")
    if counts["switch"]:
        notes.append(f"{counts['switch']} breaker(s) or switch(es) converted to closed branches "
            f"of reactance {SMALL_IMPEDANCE} pu (their state is not read)")
    if counts["disabled"]:
        notes.append(f"{counts['disabled']} disabled load(s) not converted")
    data = {"version": "2", "baseMVA": base_mva,
        "bus": [bus[s] for s in signals], "gen": gen, "branch": branch}
    return data, notes

#
# Scripts run with HYPERSIM's Python
#
_API_SETUP = '''import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
HYPERSIM_DIR = sys.argv[1] if len(sys.argv) > 1 else os.environ.get("HYPERSIM_DIR")
if HYPERSIM_DIR:
    sys.path.insert(1, os.path.join(HYPERSIM_DIR, "Windows", "HyApi", "python"))
import HyWorksApiGRPC as HyWorksApi
'''

IMPORT_SCRIPT = '''"""Build the HYPERSIM design {design} from the PSS/E case {raw}

Written by converters.arras.hypersim (https://github.com/arras-energy/converters).
Run it with HYPERSIM's Python, beside the RAW file:

    C:\\\\OPAL-RT\\\\HYPERSIM\\\\<version>\\\\Windows\\\\PythonHS\\\\python.exe {script} [HYPERSIM_DIR]

HYPERSIM_DIR (or the environment variable of that name) is the HYPERSIM
installation folder, e.g. C:\\\\OPAL-RT\\\\HYPERSIM\\\\hypersim_2025.2.1; it is not
needed when HyWorksApiGRPC is already on the Python path.
"""

''' + _API_SETUP + '''
RAW = os.path.join(HERE, {raw!r})
DESIGN = os.path.join(HERE, {design!r})

HyWorksApi.startAndConnectHypersim()
HyWorksApi.newDesign(DESIGN)
print(HyWorksApi.importPSSE(RAW, replaceMachines={replace_machines!r},
    groupMachinesWithControls={group_machines!r}))
HyWorksApi.saveDesignAs(DESIGN)
HyWorksApi.closeDesign(DESIGN)
HyWorksApi.closeHyperWorks()
print("wrote " + DESIGN)
'''
"""HyWorksApi script that imports a RAW file into a new design (`str.format()`
fields `design`, `raw`, `script`, `replace_machines`, `group_machines`)"""

EXTRACT_SCRIPT = '''"""Write the devices of the HYPERSIM design {design} as {output}

Written by converters.arras.hypersim (https://github.com/arras-energy/converters).
Run it with HYPERSIM's Python, beside the design:

    C:\\\\OPAL-RT\\\\HYPERSIM\\\\<version>\\\\Windows\\\\PythonHS\\\\python.exe {script} [HYPERSIM_DIR]

then read the output with converters.arras.hypersim.read(model, {output!r}).
HYPERSIM_DIR (or the environment variable of that name) is the HYPERSIM
installation folder; it is not needed when HyWorksApiGRPC is already on the
Python path.

The return values of getAllComponentParameters() and getDevicePins() are
not documented in detail: the script keeps them as they come in "raw", and
takes parameter and pin names, labels, and signals from the keys listed
below. Change the lists if your HYPERSIM version uses other keys.
"""

''' + _API_SETUP + '''
DESIGN = os.path.join(HERE, {design!r})
OUTPUT = os.path.join(HERE, {output!r})
NAME_KEYS = ("name", "attribute", "attributeName", "attrName", "paramName", "id", "key")
LABEL_KEYS = ("label", "displayName", "description", "text")
UNIT_KEYS = ("unit", "units")
TYPE_KEYS = ("type", "blocName", "blockName", "componentType", "typeName", "model")
PIN_KEYS = ("name", "pin", "pinName")
SIGNAL_KEYS = ("signal", "signalName", "signalname", "net", "netName", "bus", "connection")

def plain(value, depth=0):
    """A JSON value for an API return value"""
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if depth > 8:
        return str(value)
    if isinstance(value, dict):
        return {{str(k): plain(v, depth+1) for k, v in value.items()}}
    if isinstance(value, (list, tuple, set)):
        return [plain(v, depth+1) for v in value]
    try:
        from google.protobuf.json_format import MessageToDict
        return MessageToDict(value)
    except Exception:  # pylint: disable=broad-except
        pass
    if hasattr(value, "__dict__"):
        return {{k: plain(v, depth+1) for k, v in vars(value).items() if not k.startswith("_")}}
    return str(value)

def first(item, keys):
    """The first of keys that a dict has"""
    if isinstance(item, dict):
        for key in keys:
            if item.get(key) not in (None, ""):
                return item[key]
    return None

def call(function, *args):
    try:
        return function(*args), None
    except Exception as err:  # pylint: disable=broad-except
        return None, str(err)

HyWorksApi.startAndConnectHypersim()
HyWorksApi.openDesign(DESIGN)
HyWorksApi.analyze()
extract = {{"format": "converters.arras.hypersim", "version": 1, "design": DESIGN,
    "devices": [], "errors": []}}
version, error = call(HyWorksApi.getVersion)
extract["hypersim"] = version
names, error = call(HyWorksApi.getAllDevicesNames)
if error:
    extract["errors"].append("getAllDevicesNames: " + error)
for name in names or []:
    device = {{"name": name, "parameters": {{}}, "pins": {{}}, "raw": {{}}}}
    descriptions, error = call(HyWorksApi.getAllComponentParameters, name)
    descriptions = plain(descriptions)
    device["raw"]["parameters"] = descriptions
    for item in descriptions or []:
        attr = item if isinstance(item, str) else first(item, NAME_KEYS)
        if attr is None:
            continue
        value, error = call(HyWorksApi.getComponentParameter, name, attr)
        entry = {{"label": first(item, LABEL_KEYS) or "", "unit": first(item, UNIT_KEYS) or ""}}
        if isinstance(value, (list, tuple)) and value:
            entry["value"] = plain(value[0])
            entry["unit"] = plain(value[1]) if len(value) > 1 and value[1] else entry["unit"]
        else:
            entry["value"] = plain(value)
        device["parameters"][str(attr)] = entry
        kind = first(item, TYPE_KEYS) if isinstance(item, dict) else None
        if kind and "type" not in device:
            device["type"] = kind
    pins, error = call(HyWorksApi.getDevicePins, name)
    pins = plain(pins)
    device["raw"]["pins"] = pins
    for pin in pins or []:
        pin_name = pin if isinstance(pin, str) else first(pin, PIN_KEYS)
        signal = first(pin, SIGNAL_KEYS)
        if pin_name is not None:
            device["pins"][str(pin_name)] = signal
    extract["devices"].append(device)
netlist = os.path.join(os.path.splitext(DESIGN)[0] + "_hyp", "netlist.txt")
if os.path.exists(netlist):
    with open(netlist, "r", errors="replace") as fh:
        extract["netlist"] = fh.read()
with open(OUTPUT, "w") as fh:
    json.dump(extract, fh, indent=1)
HyWorksApi.closeDesign(DESIGN)
HyWorksApi.closeHyperWorks()
print("wrote " + OUTPUT)
'''
"""HyWorksApi script that writes the devices of a design as an extract
(`str.format()` fields `design`, `output`, `script`)"""
