"""@private PSS/E RAW case writer

`dump_raw(data, revision)` writes a PYPOWER `ppc` dict of plain lists as a
Siemens PTI PSS/E power flow case (`.raw`) of revision 32, 34, or 35, the
revisions that OPAL-RT HYPERSIM's PSS/E network import reads, and returns
notes on the case data that a RAW file cannot hold. `converters.arras.psse.write()`
and `converters.arras.hypersim.write()` call it.

The records follow the PSS/E POM data formats of each revision, with every
field written up to the last one the reader of this package uses, so
`converters.arras._psse.parse_raw()` reads the file back into the same
tables:

  - the first line is `IC, SBASE, REV, XFRRAT, NXFRAT, BASFRQ` (`IC` 0,
    `XFRRAT` 0, `NXFRAT` 1); revisions 34 and 35 start with an empty
    system-wide data section;
  - revisions 34 and 35 have an `@!` field name line before the records of
    each section, as PSS/E writes them;
  - a bus `Pd`/`Qd` becomes a constant power load `'1'`, a bus `Gs`/`Bs` a
    fixed shunt `'1'` (MW and Mvar at 1 pu, the same units in both
    formats);
  - a generator gets the identifier `'1'`, `'2'`, ... in its order on its
    bus, regulates its own bus (`IREG` 0), and has `ZX` 1 pu on `MBASE`
    (`ZR`, `RT`, `XT` 0, `GTAP` 1);
  - a branch with `ratio` 0 and `angle` 0 is a line; any other is a
    2-winding transformer with `CW` 1 (winding voltage in pu of the bus base
    voltage), `CZ` 1 (impedance in pu on the system base), `CM` 1,
    `WINDV1` the ratio (1 for 0), `ANG1` the angle, `WINDV2` 1, `COD1` 0
    (no automatic adjustment), and its ratings in `RATA1..RATC1`
    (`RATE1-1..RATE1-3`); the line charging `b` of a transformer has no RAW
    field, so it is a note when it is not 0;
  - bus base voltages of 0 kV are written as 1 kV (a note counts them):
    PSS/E and HYPERSIM need a base voltage, and the per unit values do not
    depend on it.

What a RAW file cannot hold is listed in the notes and left out: generator
cost data, DC lines (`dcline`), branch angle limits other than -360 and
360 degrees, and generator columns after `Pmin`.
"""

import math

REVISIONS = (32, 34, 35)
"""PSS/E revisions `dump_raw()` writes (those OPAL-RT HYPERSIM imports)"""

_SECTIONS = {
    32: ["TWO-TERMINAL DC", "VSC DC LINE", "IMPEDANCE CORRECTION", "MULTI-TERMINAL DC",
        "MULTI-SECTION LINE", "ZONE", "INTER-AREA TRANSFER", "OWNER", "FACTS DEVICE",
        "SWITCHED SHUNT", "GNE DEVICE"],
    34: ["TWO-TERMINAL DC", "VSC DC LINE", "IMPEDANCE CORRECTION", "MULTI-TERMINAL DC",
        "MULTI-SECTION LINE", "ZONE", "INTER-AREA TRANSFER", "OWNER", "FACTS CONTROL DEVICE",
        "SWITCHED SHUNT", "GNE DEVICE", "INDUCTION MACHINE"],
    35: ["TWO-TERMINAL DC", "VSC DC LINE", "IMPEDANCE CORRECTION", "MULTI-TERMINAL DC",
        "MULTI-SECTION LINE", "ZONE", "INTER-AREA TRANSFER", "OWNER", "FACTS CONTROL DEVICE",
        "SWITCHED SHUNT", "GNE DEVICE", "INDUCTION MACHINE", "SUBSTATION"],
}
"""Empty sections written after the area data, in file order"""

class RawWriteError(ValueError):
    """Raised for a case that cannot be written as a RAW file"""

def _num(value:float) -> str:
    """A number as PSS/E reads it, without losing precision"""
    value = float(value)
    if value == int(value) and abs(value) < 1e15:
        return str(int(value))
    return repr(value)

def _name(text:str, width:int=12) -> str:
    """A quoted name of at most `width` characters"""
    text = str(text).replace("'", "")[:width]
    return f"'{text:<{width}}'"

def _end(label:str, following:str|None) -> str:
    return f"0 / END OF {label} DATA" + (f", BEGIN {following} DATA" if following else "")

def dump_raw(data:dict, revision:int=35, title:str="", subtitle:str="") -> tuple[str,list[str]]:
    """Write a PYPOWER case as PSS/E RAW text

    Arguments
    ---------
    - `data`: PYPOWER case dict (`baseMVA`, `bus`, `gen`, `branch`, and
      optionally `gencost`, `dcline`); lists of rows in PYPOWER column order
    - `revision`: PSS/E revision (`REVISIONS`)
    - `title`, `subtitle`: the two title lines (at most 60 characters each)

    Returns
    -------
    - `str`: RAW text
    - `list[str]`: notes on the case data that was not written

    Exceptions
    ----------
    - `RawWriteError`: the revision is not one of `REVISIONS`, the case has
      no buses, or a generator or branch refers to a bus that is not defined
    """
    # pylint: disable=too-many-locals,too-many-branches,too-many-statements
    if revision not in REVISIONS:
        raise RawWriteError(f"PSS/E revision {revision} cannot be written "
            f"(use {', '.join(map(str, REVISIONS))})")
    buses = [list(map(float, row)) for row in data.get("bus", [])]
    if not buses:
        raise RawWriteError("the case has no buses")
    numbers = {int(row[0]) for row in buses}
    sbase = float(data.get("baseMVA", 100.0))
    notes = []
    named = revision >= 34
    out = []
    frequency = float(data.get("frequency", 60.0))
    out.append(f"0, {_num(sbase)}, {revision}, 0, 1, {_num(frequency)}"
        f"     / PSS(R)E-{revision}  written by converters.arras")
    out.append(str(title or "PSS/E case written by converters.arras")[:60])
    out.append(str(subtitle or f"{len(buses)} buses")[:60])
    if named:
        out.append(_end("SYSTEM-WIDE", "BUS"))

    # buses
    zero_kv = 0
    if named:
        out.append("@!   I,'NAME        ', BASKV, IDE,AREA,ZONE,OWNER, VM, VA, NVHI, NVLO,"
            " EVHI, EVLO")
    for row in sorted(buses, key=lambda x: x[0]):
        number, kind, area, vm, va, basekv, zone, vmax, vmin = (int(row[0]), int(row[1]),
            int(row[6]), row[7], row[8], row[9], int(row[10]), row[11], row[12])
        if basekv <= 0:
            basekv = 1.0
            zero_kv += 1
        out.append(f"{number},{_name(f'BUS {number}')},{_num(basekv)},{kind},{area},{zone},1,"
            f"{_num(vm)},{_num(va)},{_num(vmax)},{_num(vmin)},{_num(vmax)},{_num(vmin)}")
    if zero_kv:
        notes.append(f"{zero_kv} bus(es) have no base voltage; written with BASKV = 1 kV")
    out.append(_end("BUS", "LOAD"))

    # loads (constant power)
    if named:
        out.append("@!   I,'ID',STAT,AREA,ZONE, PL, QL, IP, IQ, YP, YQ, OWNER,SCALE,INTRPT")
    for row in sorted(buses, key=lambda x: x[0]):
        if row[2] or row[3]:
            out.append(f"{int(row[0])},'1 ',1,{int(row[6])},{int(row[10])},{_num(row[2])},"
                f"{_num(row[3])},0,0,0,0,1,1" + (",0" if named else ""))
    out.append(_end("LOAD", "FIXED SHUNT"))

    # fixed shunts
    if named:
        out.append("@!   I,'ID',STATUS, GL, BL")
    for row in sorted(buses, key=lambda x: x[0]):
        if row[4] or row[5]:
            out.append(f"{int(row[0])},'1 ',1,{_num(row[4])},{_num(row[5])}")
    out.append(_end("FIXED SHUNT", "GENERATOR"))

    # generators
    if revision == 35:
        out.append("@!   I,'ID', PG, QG, QT, QB, VS, IREG, NREG, MBASE, ZR, ZX, RT, XT, GTAP,"
            "STAT, RMPCT, PT, PB, BASLOD,O1, F1")
    elif named:
        out.append("@!   I,'ID', PG, QG, QT, QB, VS, IREG, MBASE, ZR, ZX, RT, XT, GTAP,"
            "STAT, RMPCT, PT, PB, O1, F1")
    count:dict[int,int] = {}
    extra = 0
    for row in data.get("gen", []):
        row = list(map(float, row))
        number = int(row[0])
        if number not in numbers:
            raise RawWriteError(f"a generator refers to bus {number}, which is not defined")
        count[number] = count.get(number, 0) + 1
        ident = f"'{count[number]:<2}'"
        pg, qg, qmax, qmin, vg, mbase, status, pmax, pmin = row[1:10]
        mbase = mbase or sbase
        if any(row[10:]):
            extra += 1
        common = f"{number},{ident},{_num(pg)},{_num(qg)},{_num(qmax)},{_num(qmin)},{_num(vg)},0,"
        tail = f"0,1,0,0,1,{1 if status > 0 else 0},100,{_num(pmax)},{_num(pmin)}"
        if revision == 35:
            out.append(common + f"0,{_num(mbase)}," + tail + ",0,1,1")
        else:
            out.append(common + f"{_num(mbase)}," + tail + ",1,1")
    if extra:
        notes.append(f"{extra} generator(s) have values after Pmin (capability curve, ramp "
            "rates, participation factor), which a RAW file cannot hold")
    out.append(_end("GENERATOR", "BRANCH"))

    # lines
    if named:
        out.append("@!   I, J,'CKT', R, X, B,'N A M E', RATE1, RATE2, RATE3, RATE4, RATE5,"
            " RATE6, RATE7, RATE8, RATE9, RATE10, RATE11, RATE12, GI, BI, GJ, BJ,STAT,MET,"
            " LEN, O1, F1")
    circuits:dict[tuple[int,int],int] = {}
    def circuit(fbus, tbus):
        key = (min(fbus, tbus), max(fbus, tbus))
        circuits[key] = circuits.get(key, 0) + 1
        return f"'{circuits[key]:<2}'"
    transformers = []
    angles = charging = 0
    for row in data.get("branch", []):
        row = list(map(float, row)) + [-360.0, 360.0][max(0, len(row)-11):]
        fbus, tbus = int(row[0]), int(row[1])
        for number in (fbus, tbus):
            if number not in numbers:
                raise RawWriteError(f"a branch refers to bus {number}, which is not defined")
        r, x, b, rate_a, rate_b, rate_c, ratio, angle, status = row[2:11]
        if row[11] > -360 or row[12] < 360:
            angles += 1
        if ratio or angle:
            if b:
                charging += 1
            transformers.append((fbus, tbus, r, x, rate_a, rate_b, rate_c, ratio or 1.0,
                angle, status))
            continue
        ckt = circuit(fbus, tbus)
        on = 1 if status > 0 else 0
        if named:
            rates = ",".join([_num(rate_a), _num(rate_b), _num(rate_c)] + ["0"] * 9)
            out.append(f"{fbus},{tbus},{ckt},{_num(r)},{_num(x)},{_num(b)},{_name('', 40)},"
                f"{rates},0,0,0,0,{on},1,0,1,1")
        else:
            out.append(f"{fbus},{tbus},{ckt},{_num(r)},{_num(x)},{_num(b)},{_num(rate_a)},"
                f"{_num(rate_b)},{_num(rate_c)},0,0,0,0,{on},1,0,1,1")
    if angles:
        notes.append(f"{angles} branch(es) have angle limits, which a RAW file cannot hold")
    if charging:
        notes.append(f"{charging} transformer(s) have line charging b, which a RAW "
            "transformer record cannot hold")
    out.append(_end("BRANCH", "SYSTEM SWITCHING DEVICE" if named else "TRANSFORMER"))
    if named:
        out.append("@!   I, J,'CKT', X, RATE1, RATE2, RATE3, RATE4, RATE5, RATE6, RATE7,"
            " RATE8, RATE9, RATE10, RATE11, RATE12, STAT,NSTAT, MET,STYPE,'NAME'")
        out.append(_end("SYSTEM SWITCHING DEVICE", "TRANSFORMER"))

    # 2-winding transformers
    if named:
        vecgrp = ",'            '" + (",1" if revision == 35 else "")
        out.append("@!   I, J, K,'CKT',CW,CZ,CM, MAG1, MAG2,NMETR,'N A M E',STAT,O1,F1,"
            "O2,F2,O3,F3,O4,F4,'VECGRP'" + (",ZCOD" if revision == 35 else ""))
        out.append("@!   R1-2, X1-2, SBASE1-2")
        out.append("@!   WINDV1, NOMV1, ANG1, RATE1-1, RATE1-2, RATE1-3, RATE1-4, RATE1-5,"
            " RATE1-6, RATE1-7, RATE1-8, RATE1-9, RATE1-10, RATE1-11, RATE1-12,COD1,CONT1,"
            "NODE1, RMA1, RMI1, VMA1, VMI1, NTP1,TAB1, CR1, CX1, CNXA1")
        out.append("@!   WINDV2, NOMV2")
    for fbus, tbus, r, x, rate_a, rate_b, rate_c, ratio, angle, status in transformers:
        ckt = circuit(fbus, tbus)
        on = 1 if status > 0 else 0
        if named:
            out.append(f"{fbus},{tbus},0,{ckt},1,1,1,0,0,2,{_name('', 12)},{on},1,1,0,1,0,1,"
                f"0,1{vecgrp}")
            rates = ",".join([_num(rate_a), _num(rate_b), _num(rate_c)] + ["0"] * 9)
            control = "0,0,0,1.1,0.9,1.1,0.9,33,0,0,0,0"
        else:
            rates = ",".join([_num(rate_a), _num(rate_b), _num(rate_c)])
            control = "0,0,1.1,0.9,1.1,0.9,33,0,0,0,0"
            out.append(f"{fbus},{tbus},0,{ckt},1,1,1,0,0,2,{_name('', 12)},{on},1,1,0,1,0,1,"
                "0,1")
        out.append(f"{_num(r)},{_num(x)},{_num(sbase)}")
        out.append(f"{_num(ratio)},0,{_num(angle)},{rates},{control}")
        out.append("1,0")
    out.append(_end("TRANSFORMER", "AREA"))

    # areas, then the sections this writer leaves empty
    if named:
        out.append("@!   I, ISW, PDES, PTOL, 'ARNAME'")
    out.append(_end("AREA", _SECTIONS[revision][0]))
    sections = _SECTIONS[revision]
    for k, label in enumerate(sections):
        out.append(_end(label, sections[k+1] if k + 1 < len(sections) else None))
    out.append("Q")
    if data.get("gencost"):
        notes.append(f"{len(data['gencost'])} gencost row(s) not written: a RAW file has no "
            "cost data")
    if data.get("dcline"):
        notes.append(f"{len(data['dcline'])} DC line(s) not written: PYPOWER DC lines have no "
            "converter data for a RAW two-terminal DC record")
    if any(math.isnan(float(x)) for row in buses for x in row):
        raise RawWriteError("a bus value is not a number")
    return "\n".join(out) + "\n", notes
