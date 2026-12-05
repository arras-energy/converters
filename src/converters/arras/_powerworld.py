# pylint: disable=line-too-long
# (the markdown table in the docstring is kept one row per line)
"""@private PowerWorld auxiliary (AUX) case reader

`parse_aux(text)` converts the power flow data of a PowerWorld Simulator
auxiliary file (`.aux`) into a PYPOWER `ppc` dict of plain lists, plus
notes about the data that was not converted.
`converters.arras.powerworld.read()` calls it; AUX is an input format
only here. PowerWorld binary cases (`.pwb`) cannot be read: save the case
as an auxiliary file in PowerWorld Simulator first.

File syntax
-----------

An auxiliary file is a sequence of DATA and SCRIPT sections. Both DATA
section headers are read:

    DATA (BUS, [BusNum, BusName, BusNomVolt, ...], AUXDEF, YES)   // legacy
    {
    1 "Bus 1" 138.0 ...
    }
    Bus (Number, Name, NomkV, ...)                                // concise
    {
    1 "Bus 1" 138.0 ...
    }

Object types and field names are not case sensitive, and a field location
`:0` is the same as no location (`LineAMVA:0` is `LineAMVA`). Values are
separated by blanks, text is in double quotes, `//` starts a comment, a
record may continue on the next line until it has a value for every field,
and the value `same` (or an empty value) leaves a field as it was.
`<SUBDATA>` blocks inside records and SCRIPT sections are skipped. A later
DATA section for the same object (same key fields) changes the fields it
lists, as PowerWorld applies it.

Conversion
----------

Fields are read by their legacy or their concise name (the first is used
when a section has both):

| PYPOWER | PowerWorld object: legacy field / concise field |
| ------- | ----------------------------------------------- |
| `baseMVA` | `Sim_Solution_Options`: `SBase` / `MVABase`, or a `Sim_Solution_Options_Value` record whose `Option` is one of them (default 100 MVA) |
| bus `bus_i`, `baseKV`, `Vm`, `Va`, `area`, `zone` | `Bus`: `BusNum` / `Number`, `BusNomVolt` / `NomkV`, `BusPUVolt` / `Vpu`, `BusAngle` / `Vangle`, `AreaNum` / `AreaNumber`, `ZoneNum` / `ZoneNumber` |
| bus `Vmax`, `Vmin` | `Bus`: `BusVoltLimHigh` / `LimitHighA`, `BusVoltLimLow` / `LimitLowA` (default 1.1 and 0.9 pu) |
| bus `Gs`, `Bs` | `Bus`: `BusG` / `NomG` (MW, positive is load), `BusB` / `NomB` (Mvar, positive is generation); `Shunt`: `SSNMW` / `MWNom` (nominal MW injection, subtracted from `Gs`), `SSNMVR` / `MvarNom` (nominal Mvar injection, added to `Bs`) |
| bus `type` | `Bus`: `BusSlack` / `Slack` `YES` is REF; else PV when an in-service generator at the bus has `GenAVRAble` / `AVR` not `NO`; else PQ; `BusStatus` `Disconnected` is NONE |
| bus `Pd`, `Qd` | `Load`: `LoadSMW` / `SMW` + `LoadIMW` / `IMW` x Vm + `LoadZMW` / `ZMW` x Vm^2, and the same for Mvar (`LoadSMVR` / `SMvar`, ...), for loads with `LoadStatus` / `Status` `Closed` |
| gen | `Gen`: `GenMW` / `MW` (or `GenMWSetPoint` / `MWSetPoint`), `GenMVR` / `Mvar`, `GenMVRMax` / `MvarMax`, `GenMVRMin` / `MvarMin`, `GenVoltSet` / `VoltSet`, `GenMVABase` / `MVABase`, `GenStatus` / `Status`, `GenMWMax` / `MWMax`, `GenMWMin` / `MWMin` |
| branch `fbus`, `tbus` | `Branch`: `BusNum` and `BusNum:1` / `BusNumFrom` and `BusNumTo` |
| branch `r`, `x`, `b` | `Branch`: `LineR` / `R`, `LineX` / `X`, `LineC` / `B` (per unit on the system base); without them, transformer-base `Rxfbase`, `Xxfbase`, `Bxfbase` on `XFMVABase` and `XFNomkVbaseTo` are converted to the system base |
| branch `rateA`, `rateB`, `rateC` | `Branch`: `LineAMVA`, `LineAMVA:1`, `LineAMVA:2` / `LimitMVAA`, `LimitMVAB`, `LimitMVAC` |
| branch `ratio`, `angle` | `Branch`: `LineTap` / `Tap` (or transformer-base `Tapxfbase` with `XFNomkVbaseFrom` and `XFNomkVbaseTo`), `LinePhase` / `Phase`; `ratio` is 0 for a branch that is not a transformer (`BranchDeviceType`, else a tap of 1 and no phase shift) |
| branch `status` | `Branch`: `LineStatus` / `Status` `Closed` |

Line conductance `LineG` / `G` is added to the shunts of the two end buses
(half at each). A branch with no impedance (breakers, disconnects and
other zero impedance branches) gets `x` = 0.0001 pu. A generator that
regulates another bus (`GenRegNum` / `RegBusNum`) gets the voltage of its
own bus in the case as `Vg` instead of its set point, as
`converters.arras._psse` does, and a note says how many.

What the PYPOWER format cannot hold, or this reader does not convert, is
reported in the notes and dropped: names and other fields not listed
above, objects of other types (areas, zones, substations, owners, DC
lines, 3-winding transformer records, line shunts, contingencies, ...),
SCRIPT sections, transformer fixed taps, and voltage regulation by
generators whose AVR is off at a PV bus. PowerWorld writes the windings of
a 3-winding transformer as branches to its star bus, so a file that has
those `Branch` and `Bus` records keeps the transformer without its
`3WXFormer` record. PowerWorld cost data is not converted, so the case has
no `gencost` rows.

References
----------

- PowerWorld Simulator Auxiliary File Format (Simulator 19 and later),
  https://www.powerworld.com/WebHelp/Content/Other_Documents/Auxiliary-File-Format.pdf
- Record Specification and File Format for Specifying a Power Flow Case
  (PowerWorld, 2019; concise field names),
  https://www.powerworld.com/WebHelp/Content/Other_Documents/ExportFormatNetworkModel.pdf
"""

import re

_VMAX,_VMIN = 1.1,0.9
_XMIN = 0.0001
_LEGACY = re.compile(r"\s*DATA\s*\(\s*([A-Za-z_0-9]+)\s*,\s*\[(.*?)\](.*?)\)\s*\{",re.S|re.I)
_CONCISE = re.compile(r"\s*([A-Za-z_0-9]+)(?:\s+[A-Za-z_][A-Za-z_0-9]*)?\s*\((.*?)\)\s*\{",re.S)
_SCRIPT = re.compile(r"\s*SCRIPT\b[^{]*\{",re.I)

class AuxError(ValueError):
    """Raised for an unreadable PowerWorld auxiliary file"""

def _strip_comments(text):
    """Remove `//` comments outside double-quoted text"""
    out = []
    for line in re.split(r"\r\n|\n|\r",text):
        quoted = False
        for i,c in enumerate(line):
            if c == '"':
                quoted = not quoted
            elif c == "/" and not quoted and line[i+1:i+2] == "/":
                line = line[:i]
                break
        out.append(line)
    return "\n".join(out)

def _values(line):
    """Values of one line, with `""` kept as an empty value"""
    out = []
    for quoted,bare in re.findall(r'"([^"]*)"|([^\s"]+)',line):
        out.append(quoted if bare == "" else bare)
    return out

def _field(name):
    """Normal form of a field name: lower case, no blanks, no `:0` location"""
    name = re.sub(r"\s","",name).lower()
    return name[:-2] if name.endswith(":0") else name

def _block(text,start,line):
    """End of the `{ ... }` block whose `{` is just before `start` (index of
    the character after the closing `}`), skipping quoted text"""
    depth,quoted = 1,False
    for i in range(start,len(text)):
        c = text[i]
        if c == '"':
            quoted = not quoted
        elif not quoted:
            if c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
                if depth == 0:
                    return i + 1
    raise AuxError(f"the section that starts on line {line} has no closing '}}'")

def _sections(text): # pylint: disable=too-many-locals,too-many-branches
    """DATA sections as (object type in lower case, field names, records,
    legacy header, line, object type as written), and the number of SCRIPT
    sections"""
    text = _strip_comments(text)
    sections,scripts = [],0
    pos = 0
    while True:
        while pos < len(text) and text[pos].isspace():
            pos += 1
        if pos >= len(text):
            break
        line = text.count("\n",0,pos) + 1
        match = _SCRIPT.match(text,pos)
        if match:
            pos = _block(text,match.end(),line)
            scripts += 1
            continue
        match = _LEGACY.match(text,pos)
        legacy = bool(match)
        if not match:
            match = _CONCISE.match(text,pos)
        if not match:
            snippet = text[pos:pos+40].split("\n",maxsplit=1)[0]
            raise AuxError(f"line {line}: '{snippet}' is not a DATA or SCRIPT section header; "
                "is this a PowerWorld auxiliary file?")
        otype = match.group(1).lower()
        fields = [_field(x) for x in match.group(2).split(",") if x.strip()]
        if not fields:
            raise AuxError(f"line {line}: the {match.group(1)} section has no fields")
        end = _block(text,match.end(),line)
        body = re.sub(r"<SUBDATA\b.*?</SUBDATA>","",text[match.end():end-1],flags=re.S|re.I)
        records,pending,first = [],[],line
        for k,row in enumerate(body.split("\n")):
            values = _values(row)
            if not values:
                continue
            if not pending:
                first = text.count("\n",0,match.end()) + 1 + k
            pending += values
            if len(pending) >= len(fields):
                if len(pending) > len(fields):
                    raise AuxError(f"line {first}: {len(pending)} values for the "
                        f"{len(fields)} fields of the {match.group(1)} section")
                records.append(dict(zip(fields,pending)))
                pending = []
        if pending:
            raise AuxError(f"line {first}: {len(pending)} values for the "
                f"{len(fields)} fields of the {match.group(1)} section")
        sections.append((otype,fields,records,legacy,line,match.group(1)))
        pos = end
    return sections,scripts

def _missing(value):
    return value is None or value.strip() == "" or value.strip().lower() == "same"

class _Rec(dict):
    """One object: fields addressed by their legacy or concise names"""

    def get_any(self,*names):
        """Value of the first of `names` that the object has, else `None`"""
        for name in names:
            value = self.get(name)
            if not _missing(value):
                return value.strip()
        return None

    def num(self,*names,default=0.0):
        """Value of the first of `names` as a float (`default` if missing)"""
        value = self.get_any(*names)
        if value is None:
            return default
        try:
            return float(value)
        except ValueError as err:
            raise AuxError(f"{self.what}: '{value}' is not a number "
                f"(field {[x for x in names if x in self][0]})") from err

    def int(self,*names,default=None):
        """Value of the first of `names` as an int (`default` if missing)"""
        value = self.num(*names,default=None)
        return default if value is None else int(round(value))

    def flag(self,*names,default=True):
        """Value of the first of `names` as a status or YES/NO flag"""
        value = self.get_any(*names)
        if value is None:
            return default
        value = value.lower()
        if value in ("closed","yes","y","1","connected","true"):
            return True
        if value in ("open","no","n","0","disconnected","false"):
            return False
        raise AuxError(f"{self.what}: '{value}' is not a status or YES/NO value")

    @property
    def what(self):
        """Description of the object for error messages"""
        return self.get("__what__","an object")

_KEYS = {
    "bus": (("busnum","number"),),
    "load": (("busnum",),("loadid","id")),
    "gen": (("busnum",),("genid","id")),
    "shunt": (("busnum",),("shuntid","id")),
    "branch": (("busnum","busnumfrom"),("busnum:1","busnumto"),("linecircuit","circuit")),
}
"""Key fields of the objects that are converted (legacy name, concise name)"""

def _objects(sections): # pylint: disable=too-many-locals
    """Objects of each converted type by key, merged across sections"""
    objects = {x:{} for x in _KEYS}
    for otype,fields,records,_,line,_ in sections:
        if otype not in _KEYS:
            continue
        keys = []
        for names in _KEYS[otype]:
            found = [x for x in names if x in fields]
            if not found:
                hint = "; files keyed by bus name are not read" \
                    if "busname_nomvolt" in fields else ""
                raise AuxError(f"line {line}: the {otype} section has no "
                    f"{' or '.join(names)} field{hint}")
            keys.append(found[0])
        nbus = 2 if otype == "branch" else 1
        for record in records:
            values = [record[x].strip() for x in keys]
            if any(_missing(x) for x in values[:nbus]):
                raise AuxError(f"line {line}: a {otype} record has no bus number")
            try:
                key = tuple(str(int(float(x))) for x in values[:nbus]) \
                    + tuple("" if _missing(x) else x for x in values[nbus:])
            except ValueError as err:
                raise AuxError(f"line {line}: '{' '.join(values[:nbus])}' is not a bus number "
                    f"of a {otype} record") from err
            obj = objects[otype].setdefault(key,_Rec(__what__=f"{otype} {' '.join(key)}"))
            obj.update({k:v for k,v in record.items() if not _missing(v)})
    return objects

def _sbase(sections,notes):
    """System MVA base"""
    for otype,_,records,_,_,_ in sections:
        for record in records:
            rec = _Rec(record,__what__=otype)
            if otype == "sim_solution_options":
                value = rec.num("sbase","mvabase",default=None)
            elif otype == "sim_solution_options_value" and \
                    (rec.get_any("option") or "").lower() in ("sbase","mvabase"):
                value = rec.num("value",default=None)
            else:
                continue
            if value is not None:
                if value <= 0:
                    raise AuxError(f"the system MVA base {value:g} is not positive")
                return value
    notes.append("no system MVA base (Sim_Solution_Options SBase or MVABase); using 100 MVA")
    return 100.0

def parse_aux(text:str) -> tuple[dict,list[str]]:
    """Convert PowerWorld auxiliary file text to a PYPOWER case

    Arguments
    ---------

      - `text`: AUX file contents

    Returns
    -------

      - `dict`: `ppc` dict (`version`, `baseMVA`, `bus`, `gen`, `branch`;
        lists of rows in PYPOWER column order) and `aux_format`, the
        header format(s) of the DATA sections (`legacy`, `concise`, or
        `legacy and concise`)

      - `list[str]`: notes on what was not converted

    Exceptions
    ----------

      - `AuxError`: the text is not a readable auxiliary file with buses
    """
    # pylint: disable=too-many-locals,too-many-branches,too-many-statements
    sections,scripts = _sections(text)
    notes = []
    styles = sorted({"legacy" if x[3] else "concise" for x in sections})
    used = set(_KEYS) | {"sim_solution_options","sim_solution_options_value"}
    skipped = {}
    for otype,_,records,_,_,name in sections:
        if otype not in used:
            skipped.setdefault(otype,[name,0])[1] += len(records)
    if skipped:
        notes.append("PowerWorld data not converted (records): "
            + ", ".join(f"{n} {x}" for x,n in skipped.values()))
    if scripts:
        notes.append(f"{scripts} SCRIPT section(s) not run")
    sbase = _sbase(sections,notes)
    objects = _objects(sections)

    # ----- buses -----
    bus,index,disconnected,nolimits = [],{},set(),0
    for key,r in sorted(objects["bus"].items(),key=lambda x:int(x[0][0])):
        number = int(key[0])
        vmax = r.num("busvoltlimhigh","limithigha",default=None)
        vmin = r.num("busvoltlimlow","limitlowa",default=None)
        if vmax is None or vmin is None or vmax <= 0 or vmin <= 0:
            nolimits += 1
            vmax = _VMAX if vmax is None or vmax <= 0 else vmax
            vmin = _VMIN if vmin is None or vmin <= 0 else vmin
        btype = 3 if r.flag("busslack","slack",default=False) else 1
        if not r.flag("busstatus",default=True):
            btype = 4
            disconnected.add(number)
        index[number] = len(bus)
        bus.append([number,btype,0.0,0.0,r.num("busg","nomg"),r.num("busb","nomb"),
            r.int("areanum","areanumber",default=1),r.num("buspuvolt","vpu",default=1.0),
            r.num("busangle","vangle"),r.num("busnomvolt","nomkv"),
            r.int("zonenum","zonenumber",default=1),vmax,vmin])
    if not bus:
        raise AuxError("the file has no bus data")
    if nolimits:
        notes.append(f"{nolimits} bus(es) have no voltage limits; "
            f"using Vmin = {_VMIN:g} pu, Vmax = {_VMAX:g} pu")
    def at(number,what):
        if number not in index:
            raise AuxError(f"{what} refers to bus {number}, which is not defined")
        return bus[index[number]]

    # ----- loads -----
    for key,r in objects["load"].items():
        b = at(int(key[0]),r.what)
        if not r.flag("loadstatus","status"):
            continue
        vm = b[7]
        b[2] += r.num("loadsmw","smw") + r.num("loadimw","imw")*vm + r.num("loadzmw","zmw")*vm**2
        b[3] += r.num("loadsmvr","smvar") + r.num("loadimvr","imvar")*vm \
            + r.num("loadzmvr","zmvar")*vm**2

    # ----- shunts -----
    for key,r in objects["shunt"].items():
        b = at(int(key[0]),r.what)
        if r.flag("ssstatus","status"):
            b[4] -= r.num("ssnmw","mwnom")
            b[5] += r.num("ssnmvr","mvarnom")

    # ----- generators -----
    gen,remote,noavr = [],0,0
    for key,r in sorted(objects["gen"].items(),key=lambda x:(int(x[0][0]),x[0][1])):
        number = int(key[0])
        b = at(number,r.what)
        on = r.flag("genstatus","status")
        pg = r.num("genmw","mw",default=None)
        if pg is None or (not on and pg == 0):
            pg = r.num("genmwsetpoint","mwsetpoint",default=0.0 if pg is None else pg)
        vg = r.num("genvoltset","voltset",default=1.0)
        reg = r.int("genregnum","regbusnum",default=0)
        if reg not in (0,number):
            vg = b[7]
            remote += 1
        avr = r.flag("genavrable","avr")
        if on and avr and b[1] == 1:
            b[1] = 2
        if on and not avr:
            noavr += 1
        gen.append([number,pg,r.num("genmvr","mvar","mvarsetpoint"),
            r.num("genmvrmax","mvarmax",default=9999.0),r.num("genmvrmin","mvarmin",default=-9999.0),
            vg,r.num("genmvabase","mvabase",default=sbase) or sbase,1 if on else 0,
            r.num("genmwmax","mwmax",default=9999.0),r.num("genmwmin","mwmin",default=-9999.0)]
            + [0.0]*11)
    if remote:
        notes.append(f"{remote} generator(s) regulate the voltage of another bus, "
            "which PYPOWER cannot do; their Vg is the voltage of their own bus in the case")
    if noavr:
        notes.append(f"{noavr} in-service generator(s) have AVR off; their bus is PV only "
            "if another generator there has AVR on, else their Mvar output is fixed")

    # ----- branches -----
    branch,zero,fixedtap = [],0,0
    for key,r in objects["branch"].items():
        fbus,tbus = int(key[0]),int(key[1])
        at(fbus,r.what)
        at(tbus,r.what)
        on = r.flag("linestatus","status")
        device = (r.get_any("branchdevicetype") or "").lower()
        xfmr = r.flag("linexfmr",default=None)
        xfmr = device == "transformer" if device else xfmr
        rr,xx = r.num("liner","r",default=None),r.num("linex","x",default=None)
        bb,gg = r.num("linec","b",default=None),r.num("lineg","g",default=None)
        tap = r.num("linetap","tap",default=None)
        kvf = bus[index[fbus]][9]
        kvt = bus[index[tbus]][9]
        xfkvf = r.num("xfnomkvbasefrom",default=kvf) or kvf
        xfkvt = r.num("xfnomkvbaseto",default=kvt) or kvt
        if None in (rr,xx,bb,gg) and any(x in r for x in ("rxfbase","xxfbase","bxfbase","gxfbase")):
            # transformer base to system base: impedance on the 'to' side
            zscale = (sbase / (r.num("xfmvabase",default=sbase) or sbase)) \
                * ((xfkvt / kvt) ** 2 if kvt else 1.0)
            rr = r.num("rxfbase") * zscale if rr is None else rr
            xx = r.num("xxfbase") * zscale if xx is None else xx
            bb = r.num("bxfbase") / zscale if bb is None else bb
            gg = r.num("gxfbase") / zscale if gg is None else gg
        if tap is None and "tapxfbase" in r:
            scale = ((xfkvf / kvf) if kvf else 1.0) / ((xfkvt / kvt) if kvt else 1.0)
            tap = r.num("tapxfbase",default=1.0) * scale
        rr,xx,bb,gg = (0.0 if x is None else x for x in (rr,xx,bb,gg))
        tap = 1.0 if tap is None else tap
        phase = r.num("linephase","phase")
        if any(abs(r.num(x,default=1.0) - 1.0) > 1e-9 for x in ("xffixedtap","xffixedtap:1",
                "tapfixedfrom","tapfixedto")):
            fixedtap += 1
        if xfmr is None:
            xfmr = abs(tap - 1.0) > 1e-9 or abs(phase) > 1e-9
        if rr == 0.0 and xx == 0.0:
            xx = _XMIN
            zero += 1
        branch.append([fbus,tbus,rr,xx,bb,
            r.num("lineamva","limitmvaa"),r.num("lineamva:1","limitmvab"),
            r.num("lineamva:2","limitmvac"),tap if xfmr else 0.0,phase,1 if on else 0,
            -360.0,360.0])
        if on and gg:
            bus[index[fbus]][4] += gg / 2 * sbase
            bus[index[tbus]][4] += gg / 2 * sbase
    if zero:
        notes.append(f"{zero} branch(es) have no impedance (breakers, disconnects, ...); "
            f"using x = {_XMIN:g} pu")
    if fixedtap:
        notes.append(f"{fixedtap} transformer(s) have fixed taps, which were not converted")
    if disconnected:
        notes.append(f"{len(disconnected)} disconnected bus(es) have type NONE")

    data = {"version":"2","baseMVA":sbase,"bus":bus,"gen":gen,"branch":branch,
        "aux_format":" and ".join(styles) or "none"}
    return data,notes
