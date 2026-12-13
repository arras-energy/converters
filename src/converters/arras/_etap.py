# pylint: disable=line-too-long
"""@private ETAP load flow report reader

`load_report(rows)` reads the input data pages of an ETAP load flow
report, as ETAP exports it to Excel or as text, from rows of cells
`(position, text)`: the position is the column of an Excel cell or the
character column of a text line. `report_to_ppc(report)` converts the
network to PYPOWER tables on a 100 MVA base.

The pages and columns read (ETAP 5 to 2024 layouts):

  - **Bus Input Data**: `ID`, `Type` (later versions), `kV` or `Nom. kV`,
    `Base kV` (later versions), `Sub-sys`, initial voltage `% Mag.` and
    `Ang.`, and the load `MW`, `Mvar` of the four groups `Constant kVA`,
    `Constant Z`, `Constant I`, and `Generic`, in that order;
  - **Generation Bus** (on the bus input page): `ID`, `kV`, `Type`
    (`Swing`, `Voltage Control`, `Mvar Control`), `Sub-sys`, voltage
    `% Mag.`, `Angle`, generation `MW`, `Mvar`, `% PF`, and Mvar limits
    `Max`, `Min`;
  - **2-Winding Transformer Input Data**: `ID`, `MVA`, `Prim. kV`,
    `Sec. kV`, `%Z`, `X/R`, ..., `% Tap Setting` `Prim.`, `Sec.`,
    `Adjusted %Z`, phase shift `Type` and `Angle`;
  - **Branch Connections**: `ID`, `Type` (`2W XFMR`, `Cable`, `Line`,
    `Reactor`, `Impedance`, `Tie Breakr`, ...), `From Bus`, `To Bus`, and
    `% Impedance, Pos. Seq., 100 MVA Base` `R`, `X`, `Z`, `Y`;
  - **LOAD FLOW REPORT** (when the report has it): bus `ID`, `kV`, and
    voltage `% Mag.`, `Ang.`, which become the initial voltages.

Page headers (project, page, date, study case, ...) and other pages are
skipped. Long names that ETAP cuts short in a table are matched to the
bus whose name starts with them.
"""

import math
import re

class EtapError(ValueError):
    """Raised for an unreadable ETAP report"""

BASE_MVA = 100.0

SECTIONS = {
    "bus input data": "bus",
    "generation bus": "generation",
    "2-winding transformer input data": "xfmr2",
    "branch connections": "branch",
    "load flow report": "results",
    "line/cable input data": None,
    "line/cable/busway input data": None,
    "3-winding transformer input data": None,
    "power grid input data": None,
    "synchronous generator input data": None,
    "induction machine input data": None,
    "synchronous machine input data": None,
    "lumped load input data": None,
    "machine input data": None,
    "reactor input data": None,
    "impedance input data": None,
    "bus loading summary report": None,
    "branch loading summary report": None,
    "branch losses summary report": None,
    "alert summary report": None,
    "short-circuit report": None,
}
"""Page titles: the section read, or `None` for pages that are skipped"""

_NUMBER = re.compile(r"^[-+]?(\d+\.?\d*|\.\d+)([eE][-+]?\d+)?$")
_PAGE = ("project:", "location:", "contract:", "engineer:", "filename:", "page:", "date:", "sn:", "revision:",
    "config.:", "study case:", "etap")

def is_number(text:str) -> bool:
    """Whether a cell holds a number"""
    return bool(_NUMBER.match(text.replace(",", "")))

def number(text:str) -> float:
    """The number of a cell (thousands separators allowed)"""
    return float(text.replace(",", ""))

def text_rows(text:str) -> list[list[tuple[float,str]]]:
    """Rows of cells of a text report: cells are separated by two or more
    spaces (runs of numbers separated by one space are split), and the
    position of a cell is the character column of its center"""
    rows = []
    for line in text.splitlines():
        cells = []
        for match in re.finditer(r"\S+(?: \S+)*", line):
            # a run of numbers is split, and so is a number followed by a
            # word (`22.900 Swing`); a word followed by a number is a name
            words = match.group().split(" ")
            groups:list[list[str]] = [[words[0]]]
            for word in words[1:]:
                if is_number(word) and all(is_number(w) for w in groups[-1]) or is_number(groups[-1][-1]):
                    groups.append([word])
                else:
                    groups[-1].append(word)
            start = match.start()
            for group in groups:
                cell = " ".join(group)
                cells.append((start + len(cell) / 2, cell))
                start += len(cell) + 1
        rows.append(cells)
    return rows

def sheet_rows(sheets:list[list[list]]) -> list[list[tuple[float,str]]]:
    """Rows of cells of a spreadsheet (sheets of rows of values): the
    position of a cell is its column; numbers are written as text"""
    rows = []
    for sheet in sheets:
        for values in sheet:
            row = []
            for col, value in enumerate(values):
                if value is None:
                    continue
                if isinstance(value, bool):
                    value = str(value)
                elif isinstance(value, (int, float)):
                    value = repr(float(value)) if isinstance(value, float) else str(value)
                text = str(value).strip()
                if text:
                    row.append((float(col), text))
            rows.append(row)
    return rows

def _title(row:list[tuple[float,str]]) -> str|None:
    joined = " ".join(x[1] for x in row).strip().lower()
    joined = re.sub(r"\s+@.*$", "", joined)
    if joined in SECTIONS:
        return joined
    if row and row[0][1].strip().lower() in SECTIONS:
        return row[0][1].strip().lower()
    return None

def _page_header(row:list[tuple[float,str]]) -> bool:
    first = row[0][1].strip().lower()
    return any(first.startswith(x) for x in _PAGE) or first.startswith("total ") or first.startswith("*") \
        and "indicates" in " ".join(x[1] for x in row).lower()

_GROUPS = ("ckt/branch", "transformer", "line/cable", "power grid", "lumped load", "induction machine", "machine",
    "rating", "load", "initial voltage", "voltage", "constant kva")

class _Table: # pylint: disable=too-few-public-methods
    """A table: header cells by name, and data rows"""

    def __init__(self):
        self.header:list[tuple[float,str]] = []
        self.rows:list[list[tuple[float,str]]] = []

def load_report(rows:list[list[tuple[float,str]]]) -> dict[str,_Table]: # pylint: disable=too-many-branches
    """The tables of an ETAP load flow report: header and data rows by
    section (`bus`, `generation`, `xfmr2`, `branch`, `results`)

    Exceptions
    ----------
    - `EtapError`: the rows hold no bus input data or branch connections
    """
    tables:dict[str,_Table] = {}
    section = None
    for row in rows:
        row = [(p, t.strip()) for p, t in row if t is not None and str(t).strip()]
        if not row:
            continue
        title = _title(row)
        if title is not None:
            section = SECTIONS[title]
            if section is not None and section not in tables:
                tables[section] = _Table()
            continue
        if section is None or _page_header(row):
            continue
        table = tables[section]
        first = row[0][1]
        words = {t.lower() for _, t in row}
        if first.lower() in _GROUPS:
            continue   # group headers above the column names
        if first.lower() in ("id", "bus") or "id" in words and len(row) > 2 and not any(is_number(t) for _, t in row):
            # the header row of column names (the last one wins: the
            # report repeats it on each page)
            if "id" in words:
                table.header = row
            continue
        if not any(is_number(t) for _, t in row[1:]) and section != "branch":
            continue   # group headers, units
        if is_number(first):
            continue   # totals without a label
        table.rows.append(row)
    if "bus" not in tables or "branch" not in tables:
        raise EtapError("the report has no Bus Input Data or Branch Connections pages")
    return tables

_NAMES = ("prim. kv", "sec. kv", "% mag.", "%mag.", "ang.", "nom. kv", "base kv", "kv", "sub-sys", "mw", "mvar",
    "% pf", "angle", "type", "id", "%z", "x/r")

def _split(header:list[tuple[float,str]]) -> list[tuple[float,str]]:
    """Header cells that hold several column names, split (text reports
    join names separated by one space, such as `Prim. kV Sec. kV`)"""
    out = []
    for pos, name in header:
        text, parts = name.lower(), []
        while text:
            match = next((n for n in _NAMES if text.startswith(n) and (len(text) == len(n) or text[len(n)] == " ")), None)
            if match is None:
                break
            parts.append(name[len(name) - len(text):len(name) - len(text) + len(match)])
            text = text[len(match):].lstrip()
        if len(parts) > 1 and not text:
            width = len(name)
            start = pos - width / 2
            offset = 0
            for part in parts:
                at = name.index(part, offset)
                out.append((start + at + len(part) / 2, part))
                offset = at + len(part)
        else:
            out.append((pos, name))
    return out

def _columns(header:list[tuple[float,str]]) -> list[tuple[float,str]]:
    """Header column names, with repeated names numbered (`MW`, `MW2`, ...)"""
    seen:dict[str,int] = {}
    out = []
    for pos, name in _split(header):
        key = re.sub(r"\s+", " ", name.lower().replace(".", "").strip())
        seen[key] = seen.get(key, 0) + 1
        out.append((pos, key if seen[key] == 1 else f"{key}{seen[key]}"))
    return out

def _assign(row:list[tuple[float,str]], header:list[tuple[float,str]], first_number:str) -> dict[str,str]:
    """Values of a data row by column name: the row's text cells in order,
    then each number at the nearest numeric column, the row shifted so
    that its first number is at column `first_number`"""
    cols = _columns(header)
    numeric = [c for c in cols if c[1] not in ("id", "type", "from bus", "to bus", "library")]
    out:dict[str,str] = {}
    texts = []
    nums = []
    for pos, value in row:
        if is_number(value) and texts:
            nums.append((pos, value))
        else:
            texts.append(value)
    out["id"] = texts[0] if texts else ""
    out["_texts"] = texts   # type: ignore[assignment]
    anchor = next((p for p, n in numeric if n == first_number), None)
    if nums and anchor is not None:
        shift = anchor - nums[0][0]
        used:set[str] = set()
        for pos, value in nums:
            pos += shift
            free = [c for c in numeric if c[1] not in used and c[0] >= anchor - 0.5]
            if not free:
                break
            best = min(free, key=lambda c, p=pos: abs(c[0] - p))
            used.add(best[1])
            out[best[1]] = value
    return out

def _f(values:dict, key:str, default:float=0.0) -> float:
    value = values.get(key)
    return number(value) if isinstance(value, str) and is_number(value) else default

class _Network: # pylint: disable=too-many-instance-attributes
    """Conversion state"""

    def __init__(self, tables:dict[str,_Table]):
        self.t = tables
        self.notes:list[str] = []
        self.counts:dict[str,int] = {}
        self.names:list[str] = []
        self.index:dict[str,int] = {}
        self.bus:list[list[float]] = []
        self.gen:list[list[float]] = []
        self.branch:list[list[float]] = []
        self.parent:dict[int,int] = {}

    def note(self, key:str, count:int=1):
        """Count a note"""
        self.counts[key] = self.counts.get(key, 0) + count

    def find(self, name:str) -> int:
        """The bus number of a bus name, or of the one bus whose name starts
        with a name that the report cut short"""
        name = name.strip()
        if name in self.index:
            return self.index[name]
        matches = [n for n in self.names if n.startswith(name)]
        if len(matches) == 1:
            return self.index[matches[0]]
        raise EtapError(f"bus '{name}' is not in the Bus Input Data" if not matches else f"bus '{name}' is ambiguous")

    def buses(self): # pylint: disable=too-many-locals
        """Buses and loads"""
        table = self.t["bus"]
        header = table.header
        if not header:
            raise EtapError("the Bus Input Data have no column names")
        cols = [c for _, c in _columns(header)]
        first = "kv" if "kv" in cols else "nom kv"
        for row in table.rows:
            values = _assign(row, header, first)
            name = values["id"]
            if name in self.index:
                continue
            kv = _f(values, first, math.nan)
            if not kv > 0:
                raise EtapError(f"bus '{name}' has no nominal kV")
            base = _f(values, "base kv", kv)
            mag, ang = _f(values, "% mag", _f(values, "%mag", 100.0)), _f(values, "ang", 0.0)
            # loads at nominal voltage: constant kVA, Z, I, generic
            groups = [(_f(values, "mw" if n == 1 else f"mw{n}"), _f(values, "mvar" if n == 1 else f"mvar{n}"))
                for n in (1, 2, 3, 4)]
            scale = (kv / base) ** 2
            pd = groups[0][0] + groups[2][0] + groups[3][0]
            qd = groups[0][1] + groups[2][1] + groups[3][1]
            if any(groups[2]) or any(groups[3]):
                self.note("bus(es) with constant current or generic loads converted as constant power")
            number_ = len(self.bus) + 1
            self.index[name] = number_
            self.names.append(name)
            self.bus.append([number_, 1, pd, qd, groups[1][0] * scale, -groups[1][1] * scale, 1,
                mag / 100, ang, base, 1, 1.1, 0.9])

    def results(self):
        """Initial voltages from a load flow report"""
        table = self.t.get("results")
        if table is None or not table.header:
            return
        found = 0
        ids = [p for p, c in _columns(table.header) if c.startswith("id")]
        limit = (ids[0] + ids[1]) / 2 if len(ids) > 1 else math.inf
        for row in table.rows:
            texts = [t for _, t in row]
            if not texts or is_number(texts[0]) or row[0][0] > limit:
                continue   # the flows to other buses
            name = texts[0].lstrip("*# ").strip()
            words = name.split(" ")
            if len(words) > 1 and is_number(words[-1]) and name not in self.index:
                # a name cut short runs into the kV column in text reports
                name, texts = " ".join(words[:-1]), [name, words[-1]] + texts[1:]
            nums = [number(t) for t in texts[1:4] if is_number(t)]
            if len(nums) < 3:
                continue
            try:
                bus = self.bus[self.find(name) - 1]
            except EtapError:
                continue
            bus[7], bus[8] = nums[1] / 100, nums[2]
            found += 1
        if found:
            self.note("bus voltage(s) of the load flow report used as initial voltages", found)

    def generation(self):
        """Swing, voltage control, and Mvar control generation"""
        table = self.t.get("generation")
        if table is None:
            raise EtapError("the report has no Generation Bus table (no swing bus)")
        header = table.header
        for row in table.rows:
            values = _assign(row, header, "kv")
            texts = values["_texts"]
            kind = " ".join(texts[1:]).lower() if len(texts) > 1 else ""
            number_ = self.find(values["id"])
            bus = self.bus[number_ - 1]
            vg = _f(values, "% mag", _f(values, "%mag", 100.0)) / 100
            pg, qg = _f(values, "mw"), _f(values, "mvar")
            qmax, qmin = _f(values, "max", 9999.0), _f(values, "min", -9999.0)
            if "swing" in kind:
                bus[1], bus[7], bus[8] = 3, vg, _f(values, "angle", 0.0)
            elif "voltage" in kind:
                bus[1] = max(bus[1], 2)
                bus[7] = vg
            else:
                qmax = qmin = qg
            self.gen.append([number_, pg, qg, qmax, qmin, vg, BASE_MVA, 1, 9999.0, -9999.0] + [0.0] * 11)

    def transformers(self) -> dict[str,dict]:
        """2-winding transformer data by id"""
        out = {}
        table = self.t.get("xfmr2")
        if table is None:
            return out
        header = table.header
        for row in table.rows:
            values = _assign(row, header, "mva")
            texts = values["_texts"]
            values["phase"] = " ".join(t for t in texts[1:] if not is_number(t))
            out[values["id"]] = values
        return out

    def _ratio(self, xfmr:dict|None, f:int, t:int) -> tuple[float,float]:
        """Off-nominal ratio and phase shift of a transformer from bus `f`
        to bus `t`"""
        if xfmr is None:
            self.note("transformer(s) without 2-winding transformer input data at nominal ratio")
            return 0.0, 0.0
        prim, sec = _f(xfmr, "prim kv", math.nan), _f(xfmr, "sec kv", math.nan)
        tap_p, tap_s = _f(xfmr, "prim"), _f(xfmr, "sec")
        bf, bt = self.bus[f - 1][9], self.bus[t - 1][9]
        if not (prim > 0 and sec > 0):
            return 0.0, 0.0
        # the primary is at the bus whose base is closer to the primary kV
        forward = abs(math.log(prim / bf)) + abs(math.log(sec / bt)) <= abs(math.log(prim / bt)) + abs(math.log(sec / bf))
        np_, ns = prim * (1 + tap_p / 100), sec * (1 + tap_s / 100)
        angle = _f(xfmr, "angle")
        if forward:
            return (np_ / bf) / (ns / bt), angle
        return (ns / bf) / (np_ / bt), -angle

    def branches(self): # pylint: disable=too-many-locals
        """Branches; tie breakers join buses"""
        table = self.t["branch"]
        xfmrs = self.transformers()
        for row in table.rows:
            texts = [t for _, t in row if not is_number(t)]
            nums = [number(t) for _, t in row if is_number(t)]
            if len(texts) < 4:
                continue
            name, kind, fbus, tbus = texts[0], texts[1].lower(), texts[2], texts[3]
            f, t = self.find(fbus), self.find(tbus)
            if kind.startswith("tie") or not nums:
                self.parent[t] = f
                self.note("tie breaker(s) and switches closed (their buses joined)")
                continue
            if kind.startswith("3w"):
                self.note("3-winding transformer branch(es) not converted")
                continue
            r, x = nums[0] / 100, nums[1] / 100
            b = nums[3] / 100 if len(nums) > 3 else 0.0
            ratio, shift = self._ratio(xfmrs.get(name), f, t) if "xfmr" in kind else (0.0, 0.0)
            self.branch.append([f, t, r, x, b, 0.0, 0.0, 0.0, ratio, shift, 1, -360.0, 360.0])

    def join(self):
        """Merge buses joined by tie breakers"""
        def root(n):
            while n in self.parent and self.parent[n] != n:
                n = self.parent[n]
            return n
        if not self.parent:
            return
        keep = {}
        for bus in self.bus:
            r = root(int(bus[0]))
            if r != bus[0]:
                target = self.bus[r - 1]
                for k in (2, 3, 4, 5):
                    target[k] += bus[k]
                target[1] = max(target[1], bus[1]) if 3 not in (target[1], bus[1]) else 3
        numbers = {}
        buses = []
        names = []
        for bus, name in zip(self.bus, self.names):
            if root(int(bus[0])) == bus[0]:
                numbers[int(bus[0])] = len(buses) + 1
                bus[0] = len(buses) + 1
                buses.append(bus)
                names.append(name)
        for n in range(1, len(self.bus) + 1):
            keep[n] = numbers[root(n)]
        self.bus, self.names = buses, names
        for gen in self.gen:
            gen[0] = keep[int(gen[0])]
        for br in self.branch:
            br[0], br[1] = keep[int(br[0])], keep[int(br[1])]

    def convert(self) -> tuple[dict,list[str]]:
        """PYPOWER tables and notes"""
        self.buses()
        self.results()
        self.generation()
        self.branches()
        self.join()
        if not any(b[1] == 3 for b in self.bus):
            raise EtapError("the report has no swing bus")
        for key, count in self.counts.items():
            self.notes.append(f"{count} {key}")
        return {"version": "2", "baseMVA": BASE_MVA, "bus": self.bus, "gen": self.gen, "branch": self.branch,
            "bus_name": self.names}, self.notes

def report_to_ppc(tables:dict[str,_Table]) -> tuple[dict,list[str]]:
    """PYPOWER tables of the network of an ETAP load flow report and notes

    Exceptions
    ----------
    - `EtapError`: a bus is undefined, or the report has no swing bus
    """
    return _Network(tables).convert()
