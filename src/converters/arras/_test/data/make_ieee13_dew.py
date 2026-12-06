"""Write the IEEE 13-node test feeder as a DEW model file

    python make_ieee13_dew.py ieee13.dew

The equipment rows are those of NREL DiTTo's DEW database
(`ieee13.xlsx`); the record fields are those `converters.arras._dew`
documents. Written 2026-12-05 for the tests of `converters.arras.dew`.
"""
# pylint: disable=missing-function-docstring,too-many-arguments,too-many-positional-arguments,invalid-name
import sys

N = 36

def cmp(ident, cclass, ctype, row, phases, feeder, x=0, y=0):
    f = ["0"] * N
    f[1], f[5], f[6], f[7], f[18], f[32] = str(ident), str(ctype), str(row), str(phases), str(cclass), str(feeder)
    f[13], f[14] = f"{x:g}", f"{y:g}"
    f[29], f[30], f[34] = "-1", "-1", "-1"
    return "$CMP, " + ", ".join(f[1:]) + ","

def rec(tag, values, n=12):
    f = ["0"] * max(n, max(values) + 2)
    for k, v in values.items():
        f[k] = str(v)
    return f"{tag}, " + ", ".join(f[1:]) + ","

out = ["$DEW, IEEE 13-node test feeder, written for converters.arras.dew tests, 2026-12-05",
       "$DATABASE, DataBase.xlsx (NREL DiTTo)"]
def comp(ident, name, cclass, ctype, row, phases, feeder, extra=(), x=0, y=0):
    out.append(cmp(ident, cclass, ctype, row, phases, feeder, x, y))
    out.append(f'$CMPNAM, "{name}",')
    for line in extra:
        out.append(line)
    out.append("$CMP_NEWDATA1,")

def node(ident, name, feeder, x, y):
    comp(ident, name, 513, 0, 0, 7, feeder, x=x, y=y)

def line(ident, name, ctype, phases, feeder, spacing, positions, cond, neutral, kft):
    p = {9: -1, 10: -1, 11: -1}
    for k, v in enumerate(positions):
        p[9 + k] = v
    comp(ident, name, 1, ctype, 0, phases, feeder,
        [rec("$CMPCHN", {4: spacing, 5: cond, 6: neutral, **p, 13: f"{kft:.6f}"}, 30)])

def load(ident, name, phases, feeder, delta, pq):
    v = {17: "1.000000" if delta else "0.000000"}
    for k, (p, q) in enumerate(pq):
        v[21 + 2*k], v[22 + 2*k] = f"{p:.6f}", f"{q:.6f}"
    comp(ident, name, 0, 115, 0, phases, feeder, [rec("$CMPCHN", v, 40)])

A, B, C = 0, 1, 2
comp(1, "SUB650", 1032, 1, 16, 7, -1)
node(2, "650", 1, 0, 0)
comp(3, "REG1", 16, 22, 123, 7, 2, [
    '$CMPSERIALNUM, "VR-650-RG60",',
    rec("$CMPCTR", {3: 0, 7: 10, 8: 8, 9: 11, 17: "122.000000", 18: "2.000000", 19: "3.000000", 20: "9.000000", 37: 0, 50: "30.000000"}, 52),
    rec("$CMPADDPT", {1: 49, 2: 5, 7: "20.000000"}),
    rec("$CMPADDPT", {1: 48, 2: 0, 7: "140.000000"})])
node(4, "RG60", 3, 0, 50)
line(5, "650632", 36, 7, 4, 50, (B, A, C), 64, 130, 2.0)
node(6, "632", 5, 0, 2050)
line(7, "632633", 36, 7, 6, 50, (C, A, B), 130, 130, 0.5)
node(8, "633", 7, 500, 2050)
comp(9, "XFM1", 16, 59, 327, 7, 8)
node(10, "634", 9, 1000, 2050)
load(11, "634", 7, 10, False, [(160, 110), (120, 90), (120, 90)])
line(12, "632645", 37, 6, 6, 51, (C, B), 50, 50, 0.5)
node(13, "645", 12, -500, 2050)
load(14, "645", 2, 13, False, [(0, 0), (170, 125), (0, 0)])
line(15, "645646", 37, 6, 13, 51, (C, B), 50, 50, 0.3)
node(16, "646", 15, -800, 2050)
load(17, "646", 6, 16, True, [(0, 0), (230, 132), (0, 0)])
# the distributed load of 632-671 as Kersting's exact lumped load: 2/3 at
# a quarter of the line (node 670), 1/3 at its end
line(18, "632670", 36, 7, 6, 50, (B, A, C), 64, 130, 0.5)
node(19, "670", 18, 0, 2550)
load(20, "670", 7, 19, False, [(17*2/3, 10*2/3), (66*2/3, 38*2/3), (117*2/3, 68*2/3)])
line(21, "670671", 36, 7, 19, 50, (B, A, C), 64, 130, 1.5)
node(22, "671", 21, 0, 4050)
load(23, "671", 7, 22, True, [(385, 220), (385, 220), (385, 220)])
load(24, "671_DIST", 7, 22, False, [(17/3, 10/3), (66/3, 38/3), (117/3, 68/3)])
line(25, "671680", 36, 7, 22, 50, (B, A, C), 64, 130, 1.0)
node(26, "680", 25, 0, 5050)
line(27, "671684", 37, 5, 22, 51, (A, C), 50, 50, 0.3)
node(28, "684", 27, -300, 4050)
line(29, "684611", 38, 4, 28, 52, (C,), 50, 50, 0.3)
node(30, "611", 29, -600, 4050)
load(31, "611", 4, 30, False, [(0, 0), (0, 0), (170, 80)])
comp(32, "CAP611", 32, 23, 36, 4, 30, [rec("$CMPCTR", {3: 0, 44: 1}, 52)])
line(33, "684652", 46, 1, 28, 56, (A,), -1, -1, 0.8)
node(34, "652", 33, -300, 4850)
load(35, "652", 1, 34, False, [(128, 86), (0, 0), (0, 0)])
comp(36, "671692", 1, 4, 25, 7, 22, [rec("$CMPOPER", {5: 0})])
node(37, "692", 36, 250, 4050)
load(38, "692", 5, 37, True, [(0, 0), (0, 0), (170, 151)])
line(39, "692675", 44, 7, 37, 54, (A, B, C), 14, -1, 0.5)
node(40, "675", 39, 750, 4050)
load(41, "675", 7, 40, False, [(485, 190), (68, 60), (290, 212)])
comp(42, "CAP675", 32, 23, 39, 7, 40, [rec("$CMPCTR", {3: 0, 44: 1}, 52)])

with open(sys.argv[1], "w", encoding="utf-8") as fh:
    fh.write("\n".join(out) + "\n")
