# pylint: disable=line-too-long
# (the field table in the docstring is kept one row per line)
"""@private GE PSLF EPC case reader

`parse_epc(text)` converts a GE PSLF power flow case (`.epc`, the "Electric
Power Case" text format) into a PYPOWER `ppc` dict of plain lists, plus
notes about the data that was not converted.
`converters.arras.pslf.read()` calls it; EPC is an input format only.

File layout
-----------

An EPC file has a `title` section and a `comments` section, each ended by a
line holding only `!`, a `solution parameters` section (`sbase` gives the
system MVA base), then data sections, each starting with a header line
`NAME data [COUNT]` followed by field names, and the line `end`. A record
is one line, or several lines joined where a line ends with `/`. Fields
are separated by blanks, a double-quoted field (a name or circuit
identifier) may hold blanks, and a `:` separates the fields that identify
a record (bus numbers, names, base voltages, identifiers) from its data
fields. Lines starting with `#` or `@` inside a data section are comments.

The data fields are taken by position after the `:`, numbered from 0:

| Section | Fields read |
| ------- | ----------- |
| `bus` | 0 `ty`, 1 `vsched`, 2 `volt`, 3 `angle`, 4 `ar`, 5 `zone`, 6 `vmax`, 7 `vmin` |
| `branch` | 0 `st`, 1 `resist`, 2 `react`, 3 `charge`, 4-6 `rate1`-`rate3` |
| `transformer` | 0 `st`, 6 internal bus, 9 tertiary bus, 14 `tbase`, 15-20 `ps_r`, `ps_x`, `pt_r`, `pt_x`, `ts_r`, `ts_x`, 21-23 `vnomp`, `vnoms`, `vnomt`, 24 `anstar`, 25-26 `gmag`, `bmag`, 27-29 `rate1`-`rate3`, 37 `tapp`, 38-40 `tapfp`, `tapfs`, `tapft` |
| `generator` | 0 `st`, 1 regulated bus, 8 `pgen`, 9 `pmax`, 10 `pmin`, 11 `qgen`, 12 `qmax`, 13 `qmin`, 14 `mbase` |
| `load` | 0 `st`, 1 `mw`, 2 `mvar`, 3 `mw_i`, 4 `mvar_i`, 5 `mw_z`, 6 `mvar_z` |
| `shunt` | 0 `st`, 3 `pu_mw`, 4 `pu_mvar` |
| `svd` | 0 `st`, 7 `g`, 8 `b` |

The identifying fields read are the bus number (field 0) of every record,
the to bus (field 3) and circuit (field 6) of branches and transformers,
the section number (field 7) of branches, and the base voltage (field 2)
of buses.

Conversion
----------

  - Bus `ty` 0 is the reference bus, 2 and -2 (a generator bus held at a
    reactive power limit) are PV buses, 1 is a PQ bus, and other negative
    types are isolated buses; `volt` and `angle` are the case voltage.
    Missing or invalid voltage limits become 0.9 and 1.1 pu.
  - Loads, fixed shunts (bus and line shunts, at the bus of the record)
    and static var devices (at their present `g` and `b`) in service
    (`st` 1) are added to their bus. Shunt and SVD values are in per unit
    on the system base. Current and impedance parts of loads become
    constant power at the bus voltage of the case (as in `psse2mpc`).
  - A generator's `Vg` is the `vsched` of its bus (its `volt` when
    `vsched` is 0); a generator that regulates another bus, which PYPOWER
    cannot do, gets the voltage of its own bus in the case instead.
  - Branch impedances are in per unit on the system base. The sections of
    a multi-section line (same buses and circuit, section numbers 1, 2,
    ...) are joined in series, section 1 at the from bus, through added
    buses.
  - Transformer impedances are in per unit on `tbase` and the winding
    nominal voltages (`vnomp`, ...; 0 means the bus base voltage), and are
    converted to the system base and the bus base voltages. The ratio is
    `tapp*tapfp*vnomp/kvp` over `tapfs*vnoms/kvs`, where `kvp` and `kvs`
    are the bus base voltages, and `anstar` is the phase shift in degrees.
  - A 3-winding transformer (tertiary bus not 0) becomes three branches to
    a star bus: its internal bus when it names a bus of the case,
    otherwise an added bus with the base voltage of the primary bus.

What the PYPOWER format cannot hold is reported in the notes and dropped:
names, owners, dates, transformer magnetizing admittance, regulation
settings and tap limits, static var device control blocks, DC buses,
lines, and converters, and the data of the other sections.
PSLF has no cost data, so the case has no `gencost` rows.

Assumptions
-----------

The field positions were checked on 2026-12-05 against two EPC files
written by PSLF and PowerWorld Simulator, the IEEE 14- and 39-bus cases of
`ITI/models` (https://github.com/ITI/models, `electric-grid/physical/
reference`): the converted 14-bus case has the bus, branch, transformer
and shunt values of MATPOWER `case14`, and PYPOWER power flow of either
converted case gives the voltages of the case within 2e-6 pu and 1e-4
degrees (the 39-bus case includes a solved tap of 0.857 on a load tap
changer). Fields those files leave at their defaults (winding nominal voltages different from the bus base voltages,
`tbase` other than the system base, `anstar`, fixed taps, 3-winding
transformers, multi-section lines, static var devices, current and
impedance loads) are read as described above, which follows the PSLF field
names, and has not been checked against PSLF power flow results.
"""

import math
import re

_HEADER = re.compile(r"^\s*([a-z][a-z0-9 _]*?)\s+data\s*\[\s*(-?\d+)\s*\]",re.I)
_VMAX,_VMIN = 1.1,0.9
_CONVERTED = ("bus","branch","transformer","generator","load","shunt","svd")

class EpcError(ValueError):
    """Raised for an unreadable PSLF EPC file"""

def _tokens(line):
    """Split an EPC record into fields: blank separated, double-quoted text
    kept as one field (without the quotes), `:` a field of its own"""
    out = []
    i,n = 0,len(line)
    while i < n:
        c = line[i]
        if c in " \t\r":
            i += 1
        elif c == '"':
            j = line.find('"',i+1)
            if j < 0:
                j = n
            out.append(line[i+1:j])
            i = j + 1
        elif c == ":":
            out.append(":")
            i += 1
        else:
            j = i
            while j < n and line[j] not in ' \t\r":':
                j += 1
            out.append(line[i:j])
            i = j
    return out

class _Rec:
    """One EPC record: identifying fields (before `:`) and data fields
    (after it), addressed from 0"""

    def __init__(self,section,lineno,text):
        tokens = _tokens(text)
        if ":" not in tokens:
            raise EpcError(f"{section} data record at line {lineno} has no ':'")
        k = tokens.index(":")
        self.ident,self.data = tokens[:k],tokens[k+1:]
        self.section,self.lineno = section,lineno

    def _get(self,fields,k,default,where):
        if k >= len(fields) or fields[k].strip() == "":
            return default
        text = fields[k].strip().replace("D","E").replace("d","e")
        try:
            return float(text)
        except ValueError as err:
            raise EpcError(f"'{fields[k]}' is not a number ({where} field {k} "
                f"of the {self.section} data record at line {self.lineno})") from err

    def num(self,k,default=0.0):
        """Data field `k` as a float (`default` if missing or empty)"""
        return self._get(self.data,k,default,"data")

    def int(self,k,default=0):
        """Data field `k` as an int"""
        return int(round(self.num(k,default)))

    def id_num(self,k,default=0.0):
        """Identifying field `k` as a float"""
        return self._get(self.ident,k,default,"identifying")

    def id_int(self,k,default=0):
        """Identifying field `k` as an int"""
        return int(round(self.id_num(k,default)))

    def id_text(self,k):
        """Identifying field `k` as text, without surrounding blanks"""
        return self.ident[k].strip() if k < len(self.ident) else ""

def _read(text): # pylint: disable=too-many-branches
    """Return the title lines, the solution parameters, and the sections
    (`{name: (count, [(line number, record text), ...])}`) of EPC text"""
    title,params,sections = [],{},{}
    mode,name,record,start = None,None,[],0
    def close():
        if record:
            sections[name][1].append((start," ".join(record)))
            record.clear()
    for lineno,line in enumerate(re.split(r"\r\n|\n|\r",text),1):
        stripped = line.strip()
        lower = stripped.lower()
        header = _HEADER.match(line)
        if header:
            close()
            mode,name = "data",header.group(1).strip().lower()
            if name in sections:
                raise EpcError(f"{name} data appears more than once (line {lineno})")
            sections[name] = (int(header.group(2)),[])
        elif lower == "end" and mode != "title":
            close()
            break
        elif mode == "data":
            if not stripped or stripped[0] in "#@":
                continue
            if not record:
                start = lineno
            if stripped.endswith("/"):
                record.append(stripped[:-1])
            else:
                record.append(stripped)
                close()
        elif lower in ("title","comments","solution parameters"):
            mode = lower
        elif stripped == "!":
            mode = None
        elif mode == "title" and stripped:
            title.append(stripped)
        elif mode == "solution parameters" and stripped:
            words = stripped.split()
            if len(words) > 1:
                params[words[0].lower()] = words[1]
    close()
    return title,params,sections

def parse_epc(text:str) -> tuple[dict,list[str]]:
    """Convert PSLF EPC text to a PYPOWER case

    Arguments
    ---------

      - `text`: EPC file contents

    Returns
    -------

      - `dict`: `ppc` dict (`version`, `baseMVA`, `bus`, `gen`, `branch`;
        lists of rows in PYPOWER column order) and `pslf_title`, the first
        line of the case title (`""` if it has none)

      - `list[str]`: notes on what was not converted

    Exceptions
    ----------

      - `EpcError`: the text is not a readable EPC case
    """
    # pylint: disable=too-many-locals,too-many-branches,too-many-statements
    title,params,sections = _read(text)
    notes = []
    if "bus" not in sections:
        raise EpcError("the file has no bus data section; is this a PSLF EPC file?")
    try:
        sbase = float(params["sbase"]) if "sbase" in params else 100.0
    except ValueError as err:
        raise EpcError(f"system MVA base sbase '{params['sbase']}' is not a number") from err
    if sbase <= 0:
        raise EpcError(f"system MVA base sbase {sbase:g} is not positive")
    if "sbase" not in params:
        notes.append("the solution parameters give no system MVA base (sbase); using 100 MVA")
    for name,(count,records) in sections.items():
        if count != len(records):
            notes.append(f"{name} data has {len(records)} record(s), not {count} as its header says")
    skipped = [f"{len(r)} {x}" for x,(_,r) in sections.items() if x not in _CONVERTED and r]
    if skipped:
        notes.append("PSLF data not converted (records): " + ", ".join(skipped))
    def recs(name):
        return [_Rec(name,n,x) for n,x in sections.get(name,(0,[]))[1]]

    # ----- buses -----
    bus = []
    vsched = {}
    nolimits,unknown = 0,0
    for r in recs("bus"):
        number,ty = r.id_int(0),r.int(0,1)
        if ty == 0:
            code = 3
        elif ty in (2,-2):
            code = 2
        elif ty == 1:
            code = 1
        elif ty < 0:
            code = 4
        else:
            code = 1
            unknown += 1
        vm = r.num(2,1.0) or 1.0
        vmax,vmin = r.num(6),r.num(7)
        if not 0 < vmin < vmax <= 2:
            nolimits += 1
            vmax,vmin = _VMAX,_VMIN
        bus.append([number,code,0.0,0.0,0.0,0.0,r.int(4,1),vm,r.num(3),r.id_num(2),
            r.int(5,1),vmax,vmin])
        vsched[number] = r.num(1) or vm
    if not bus:
        raise EpcError("the file has no bus data")
    if unknown:
        notes.append(f"{unknown} bus(es) have a type that is not 0, 1, 2 or negative; "
            "read as PQ buses")
    if nolimits:
        notes.append(f"{nolimits} bus(es) have no valid voltage limits; "
            f"using Vmin = {_VMIN:g} pu, Vmax = {_VMAX:g} pu")
    bus.sort(key=lambda x:x[0])
    index = {}
    for n,row in enumerate(bus):
        if row[0] in index:
            raise EpcError(f"bus {row[0]} is defined more than once")
        index[row[0]] = n
    def at(number,r,what="a"):
        if number not in index:
            raise EpcError(f"{what} {r.section} record (line {r.lineno}) refers to bus "
                f"{number}, which is not defined")
        return bus[index[number]]
    extra = [10**math.ceil(math.log10(max(row[0] for row in bus)+1))]
    def add_bus(like,in_service):
        """Add a bus (star point or line section joint) like bus `like`"""
        extra[0] += 1
        bus.append([extra[0],1 if in_service else 4,0.0,0.0,0.0,0.0,like[6],1.0,0.0,
            like[9],like[10],_VMAX,_VMIN])
        index[extra[0]] = len(bus) - 1
        return extra[0]

    # ----- loads -----
    for r in recs("load"):
        b = at(r.id_int(0),r)
        if r.int(0,1) != 1:
            continue
        vm = b[7]
        b[2] += r.num(1) + r.num(3)*vm + r.num(5)*vm**2
        b[3] += r.num(2) + r.num(4)*vm + r.num(6)*vm**2

    # ----- fixed shunts (bus and line shunts) -----
    lineshunts = 0
    for r in recs("shunt"):
        b = at(r.id_int(0),r)
        if r.int(0,1) != 1:
            continue
        b[4] += r.num(3)*sbase
        b[5] += r.num(4)*sbase
        if r.id_int(4,0):
            lineshunts += 1
    if lineshunts:
        notes.append(f"{lineshunts} line shunt(s) added to the shunt of the bus they are at")

    # ----- static var devices (present g and b) -----
    svds = 0
    for r in recs("svd"):
        b = at(r.id_int(0),r)
        if r.int(0,1) != 1:
            continue
        b[4] += r.num(7)*sbase
        b[5] += r.num(8)*sbase
        svds += 1
    if svds:
        notes.append(f"{svds} static var device(s) held at their present admittance g + jb; "
            "their control data is not converted")

    # ----- generators -----
    gen = []
    remote = 0
    for r in recs("generator"):
        number = r.id_int(0)
        b = at(number,r)
        reg = r.int(1,0)
        if reg in (0,number):
            vg = vsched[number]
        else:
            vg = b[7]
            remote += 1
        gen.append([number,r.num(8),r.num(11),r.num(12,9999.0),r.num(13,-9999.0),vg,
            r.num(14,sbase) or sbase,1 if r.int(0,1) > 0 else 0,r.num(9,9999.0),
            r.num(10,-9999.0)] + [0.0]*11)
    if remote:
        notes.append(f"{remote} generator(s) regulate the voltage of another bus, which "
            "PYPOWER cannot do; their Vg is the voltage of their own bus in the case")

    # ----- branches -----
    branch = []
    circuits = {}
    for r in recs("branch"):
        fbus,tbus = r.id_int(0),r.id_int(3)
        at(fbus,r)
        at(tbus,r)
        key = (fbus,tbus,r.id_text(6))
        circuits.setdefault(key,[]).append((r.id_int(7,1),r))
    sections_joined = 0
    for (fbus,tbus,_),parts in circuits.items():
        parts.sort(key=lambda x:x[0])
        ends = [fbus]
        for k in range(1,len(parts)):
            on = parts[k-1][1].int(0,1) == 1 or parts[k][1].int(0,1) == 1
            ends.append(add_bus(bus[index[fbus]],on))
        ends.append(tbus)
        if len(parts) > 1:
            sections_joined += 1
        for k,(_,r) in enumerate(parts):
            branch.append([ends[k],ends[k+1],r.num(1),r.num(2),r.num(3),r.num(4),r.num(5),
                r.num(6),0.0,0.0,1 if r.int(0,1) == 1 else 0,-360.0,360.0])
    if sections_joined:
        notes.append(f"{sections_joined} multi-section line(s) joined in series through "
            "added buses")

    # ----- transformers -----
    _transformers(recs("transformer"),bus,index,branch,sbase,add_bus,notes)

    data = {"version":"2","baseMVA":sbase,"bus":bus,"gen":gen,"branch":branch,
        "pslf_title":title[0] if title else ""}
    return data,notes

def _transformers(records,bus,index,branch,sbase,add_bus,notes):
    """Convert 2- and 3-winding transformers, appending branch rows and
    star buses"""
    # pylint: disable=too-many-locals,too-many-arguments,too-many-positional-arguments
    def basekv(number):
        return bus[index[number]][9]
    def scale(nomv,number):
        """Winding nominal voltage over bus base voltage"""
        kv = basekv(number)
        return (nomv or kv)/kv if kv else 1.0
    def zsys(r,x,tbase,nomv,number): # pylint: disable=too-many-arguments,too-many-positional-arguments
        """Impedance in pu on the system base and the bus base voltage"""
        f = sbase/tbase*scale(nomv,number)**2
        return r*f,x*f
    mag,stars,undefined = 0,0,0
    for r in records:
        ends = [r.id_int(0),r.id_int(3),r.int(9,0)]
        if not ends[2]:
            ends.pop()
        if any(x not in index for x in ends):
            undefined += 1
            continue
        on = 1 if r.int(0,1) == 1 else 0
        tbase = r.num(14,sbase) or sbase
        nomv = [r.num(21),r.num(22),r.num(23)]
        taps = [(r.num(37,1.0) or 1.0)*(r.num(38,1.0) or 1.0),r.num(39,1.0) or 1.0,
            r.num(40,1.0) or 1.0]
        ratio = [t*scale(v,b) for t,v,b in zip(taps,nomv,ends)]
        angle = r.num(24)
        rates = [r.num(27),r.num(28),r.num(29)]
        if r.num(25) or r.num(26):
            mag += 1
        if len(ends) == 2:
            zr,zx = zsys(r.num(15),r.num(16),tbase,nomv[0],ends[0])
            branch.append([ends[0],ends[1],zr,zx,0.0,*rates,ratio[0]/ratio[1],angle,on,
                -360.0,360.0])
            continue
        zps = zsys(r.num(15),r.num(16),tbase,nomv[0],ends[0])
        zpt = zsys(r.num(17),r.num(18),tbase,nomv[0],ends[0])
        zts = zsys(r.num(19),r.num(20),tbase,nomv[1],ends[1])
        z = [[(a+b-c)/2 for a,b,c in zip(zps,zpt,zts)],
             [(a+c-b)/2 for a,b,c in zip(zps,zpt,zts)],
             [(b+c-a)/2 for a,b,c in zip(zps,zpt,zts)]]
        star = r.int(6,0)
        if star not in index or star in ends:
            star = add_bus(bus[index[ends[0]]],on)
            stars += 1
        for k,end in enumerate(ends):
            branch.append([end,star,z[k][0],z[k][1],0.0,*(rates if k == 0 else (0.0,)*3),
                ratio[k],angle if k == 0 else 0.0,on,-360.0,360.0])
    if stars:
        notes.append(f"added {stars} bus(es) as star points of 3-winding transformers")
    if undefined:
        notes.append(f"{undefined} transformer(s) refer to an undefined bus; not converted")
    if mag:
        notes.append(f"{mag} transformer(s) have magnetizing admittance, which is not converted")
