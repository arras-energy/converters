# pylint: disable=line-too-long
"""@private Distribution feeder builder for `module powerflow` objects

`Feeder` collects the elements of an unbalanced distribution feeder (swing
sources, lines given by impedance matrices, switching devices,
transformers, regulators, capacitors, and ZIP loads) as the readers of
other formats find them, and `Feeder.build()` returns the property dicts
of `module powerflow` objects (`arras-powerflow`), with the same names,
units, and conventions as the CYME, SynerGEE, and DEW readers:

  - nodes are `node_NAME`, with the phases of the links and loads that
    reach them (and `N`), and the nominal line to neutral voltage carried
    from the swing nodes through the transformer and regulator ratios;
  - lines are `overhead_line_NAME` (or `underground_line_NAME`) with a
    `line_configuration_N` of `z11`..`z33` (Ohm/mile) and `c11`..`c33`
    (nF/mile), the matrix rows and columns placed by phase;
  - transformers are `transformer_NAME` with a
    `transformer_configuration_N` (`connect_type`, ratings, per unit
    impedance on the transformer rating);
  - regulators are `regulator_NAME` with a `regulator_configuration_NAME`
    at fixed taps (`Control MANUAL`, type A);
  - capacitors, loads, and switching devices are `capacitor_NAME`,
    `load_NAME`, and `switch_NAME` (`fuse_`, `recloser_`,
    `sectionalizer_`).

Names are made of letters, digits, and `_` (other characters become
`_`). `converters.arras.opendss` and `converters.arras.cim` use it.
"""

import cmath
import math
import re

from converters.arras._cyme import finish_loads, ANGLES

MILE = 1609.344
"""m per mile"""

FT = 0.3048
"""m per ft"""

SMALL_IMPEDANCE = (0.0001, 0.001)
"""pu resistance and reactance given to a transformer with zero impedance"""

PHASE_INDEX = {"A": 0, "B": 1, "C": 2}

class FeederError(ValueError):
    """Raised for an invalid feeder element"""

def clean(name:str) -> str:
    """A name made of letters, digits, and `_`"""
    return re.sub(r"[^A-Za-z0-9_]", "_", str(name))

def _fmt(value:float) -> str:
    return f"{value:.10g}"

def _complex(value:complex) -> str:
    return f"{value.real:+.10g}{value.imag:+.10g}j"

class Feeder: # pylint: disable=too-many-instance-attributes
    """A distribution feeder being converted"""

    def __init__(self, frequency:float=60.0):
        self.frequency = frequency
        self.links:list[dict] = []
        self.children:list[dict] = []
        self.configs:dict[str,dict] = {}
        self.config_keys:dict[tuple,str] = {}
        self.swing:dict[str,tuple[float,float]] = {}
        self.base:dict[str,float] = {}       # node -> line to neutral voltage given by the reader
        self.counts:dict[str,int] = {}
        self.notes:list[str] = []
        self.names:set[str] = set()

    def note(self, text:str, count:int=1):
        """Count a note"""
        self.counts[text] = self.counts.get(text, 0) + count

    def _unique(self, name:str) -> str:
        if name in self.names:
            raise FeederError(f"two objects are named '{name}'")
        self.names.add(name)
        return name

    @staticmethod
    def node(name:str) -> str:
        """The object name of a node"""
        return "node_" + clean(name)

    #
    # elements
    #
    def source(self, node:str, v_ll:float, angle:float=0.0, nominal_ll:float|None=None,
            z1:complex|None=None, z0:complex|None=None):
        """A swing node at a line to line voltage (V) and angle (deg), with
        a nominal line to line voltage (default: `v_ll`)

        With a source impedance (`z1`, `z0`: positive and zero sequence,
        Ohm), the swing node is `NODE_source` behind a line of that
        impedance (`overhead_line_NODE_source`, 1 m long) to `node`.
        """
        # pylint: disable=too-many-arguments,too-many-positional-arguments
        swing = node
        if z1 is not None and (z1 or z0):
            swing = f"{node}_source"
            z0 = z1 if z0 is None else z0
            z = [[(2 * z1 + z0) / 3 if i == j else (z0 - z1) / 3 for j in range(3)] for i in range(3)]
            self.line(f"{node}_source", swing, node, "ABC", 1.0, z)
        self.swing[self.node(swing)] = (v_ll / math.sqrt(3), angle)
        self.base[self.node(swing)] = (nominal_ll or v_ll) / math.sqrt(3)

    def nominal(self, node:str, v_ln:float):
        """Give a node its nominal line to neutral voltage (V), when the
        reader knows it"""
        self.base.setdefault(self.node(node), v_ln)

    def _config(self, oclass:str, key:tuple, values:dict) -> str:
        if key in self.config_keys:
            return self.config_keys[key]
        name = f"{oclass}_{len([x for x in self.configs if x.startswith(oclass + '_')]) + 1}"
        self.configs[name] = {"class": f"powerflow.{oclass}", "name": name, **values}
        self.config_keys[key] = name
        return name

    def line(self, name:str, a:str, b:str, phases:str, length:float, z:list[list[complex]],
            y:list[list[float]]|None=None, rating:float=0.0, underground:bool=False, neutral:bool=True):
        """A line between nodes `a` and `b`

        Arguments
        ---------
        - `phases`: the phases of the matrix rows and columns, in order
        - `length`: m
        - `z`: series impedance matrix, Ohm/m
        - `y`: shunt susceptance matrix, S/m
        - `rating`: A
        """
        # pylint: disable=too-many-arguments,too-many-positional-arguments,too-many-locals
        if len(z) != len(phases):
            raise FeederError(f"line '{name}': {len(z)}x{len(z)} matrix for phases {phases}")
        values = {}
        to_c = MILE / (2 * math.pi * self.frequency) * 1e9   # S/m -> nF/mile
        for i, p in enumerate(phases):
            for j, q in enumerate(phases):
                k, m = PHASE_INDEX[p] + 1, PHASE_INDEX[q] + 1
                values[f"z{k}{m}"] = f"{_complex(z[i][j] * MILE)} Ohm/mile"
                if y is not None and y[i][j]:
                    values[f"c{k}{m}"] = f"{_fmt(y[i][j] * to_c)} nF/mile"
        if rating > 0:
            values["rating.summer.continuous"] = f"{_fmt(rating)} A"
        key = ("line",) + tuple(sorted(values.items()))
        config = self._config("line_configuration", key, values)
        oclass = "underground_line" if underground else "overhead_line"
        self.links.append({"class": f"powerflow.{oclass}", "name": self._unique(f"{oclass}_{clean(name)}"),
            "from": self.node(a), "to": self.node(b), "phases": "".join(sorted(phases)) + ("N" if neutral else ""),
            "length": f"{_fmt(length / FT)} ft", "configuration": config, "_ratio": 1.0})

    def switch(self, kind:str, name:str, a:str, b:str, phases:str, closed:str, rating:float=0.0):
        """A switching device (`switch`, `fuse`, `recloser`, `sectionalizer`)"""
        # pylint: disable=too-many-arguments,too-many-positional-arguments
        values = {}
        if kind == "fuse":
            for x in phases:
                values[f"phase_{x}_status"] = "GOOD" if x in closed else "BLOWN"
            if rating > 0:
                values["current_limit"] = f"{_fmt(rating)} A"
        else:
            for x in phases:
                values[f"phase_{x}_state"] = "CLOSED" if x in closed else "OPEN"
            values["operating_mode"] = "BANKED" if all(x in closed for x in phases) or not any(x in closed for x in phases) else "INDIVIDUAL"
        values["status"] = "CLOSED" if any(x in closed for x in phases) else "OPEN"
        self.links.append({"class": f"powerflow.{kind}", "name": self._unique(f"{kind}_{clean(name)}"),
            "from": self.node(a), "to": self.node(b), "phases": "".join(sorted(phases)) + "N", **values, "_ratio": 1.0})

    def transformer(self, name:str, a:str, b:str, phases:str, connect:str, kva:float, kv1:float, kv2:float,
            r:float, x:float):
        """A transformer from `a` (primary) to `b` (secondary)

        Arguments
        ---------
        - `connect`: `WYE_WYE`, `DELTA_DELTA`, `DELTA_GWYE`, or `SINGLE_PHASE`
        - `kva`: rating (all phases)
        - `kv1`, `kv2`: rated voltages, line to line (winding voltages for
          `SINGLE_PHASE`)
        - `r`, `x`: per unit impedance on the rating
        """
        # pylint: disable=too-many-arguments,too-many-positional-arguments
        if kv1 <= 0 or kv2 <= 0:
            raise FeederError(f"transformer '{name}' has no rated voltages")
        if r <= 0 and x <= 0:
            self.note(f"transformer(s) with zero impedance get {SMALL_IMPEDANCE[0]}+{SMALL_IMPEDANCE[1]}j pu")
            r, x = SMALL_IMPEDANCE
        elif r <= 0:
            r = SMALL_IMPEDANCE[0]
            self.note(f"transformer(s) with zero resistance get {SMALL_IMPEDANCE[0]} pu")
        values = {"connect_type": connect, "install_type": "PADMOUNT", "power_rating": f"{_fmt(kva)} kVA",
            "primary_voltage": f"{_fmt(kv1 * 1000)} V", "secondary_voltage": f"{_fmt(kv2 * 1000)} V",
            "resistance": f"{_fmt(r)} pu.Ohm", "reactance": f"{_fmt(x)} pu.Ohm"}
        if connect == "SINGLE_PHASE":
            values[f"power{phases[0]}_rating"] = f"{_fmt(kva)} kVA"
        config = self._config("transformer_configuration", ("xfmr",) + tuple(sorted(values.items())), values)
        self.links.append({"class": "powerflow.transformer", "name": self._unique(f"transformer_{clean(name)}"),
            "from": self.node(a), "to": self.node(b), "phases": "".join(sorted(phases)) + ("" if connect == "DELTA_DELTA" else "N"),
            "configuration": config, "_ratio": kv2 / kv1})

    def regulator(self, name:str, a:str, b:str, phases:str, taps:dict[str,int], step:float=0.625,
            raise_taps:int=16, band_center:float=0.0, band_width:float=2.0, pt:float=1.0, ct:float=0.0,
            ldc:tuple[float,float]=(0.0, 0.0), connect:str="WYE_WYE", ratio:float=1.0):
        """A regulator at fixed taps from `a` to `b`

        Arguments
        ---------
        - `taps`: tap position of each phase
        - `step`: % per tap
        - `band_center`, `band_width`: V on the PT secondary (times `pt`
          in the configuration)
        - `ldc`: line drop compensator R and X, V
        - `ratio`: ratio of the rated voltages of the regulator's windings
        """
        # pylint: disable=too-many-arguments,too-many-positional-arguments,too-many-locals
        values = {"connect_type": connect, "band_center": f"{_fmt(band_center * pt)} V",
            "band_width": f"{_fmt(band_width * pt)} V", "raise_taps": str(raise_taps), "lower_taps": str(raise_taps),
            # gridlabd's regulation is the fraction of the voltage, though
            # published in %
            "regulation": _fmt(step * raise_taps / 100), "power_transducer_ratio": _fmt(pt),
            "Control": "MANUAL", "Type": "A", "control_level": "INDIVIDUAL", "CT_phase": phases, "PT_phase": phases}
        if ct > 0:
            values["current_transducer_ratio"] = _fmt(ct)
        for x in phases:
            values[f"tap_pos_{x}"] = str(int(taps.get(x, 0)))
            for k, value in zip(("r", "x"), ldc):
                if value:
                    values[f"compensator_{k}_setting_{x}"] = f"{_fmt(value)} V"
        config = f"regulator_configuration_{clean(name)}"
        self.configs[config] = {"class": "powerflow.regulator_configuration", "name": self._unique(config), **values}
        self.links.append({"class": "powerflow.regulator", "name": self._unique(f"regulator_{clean(name)}"),
            "from": self.node(a), "to": self.node(b), "phases": "".join(sorted(phases)) + "N",
            "configuration": config, "_ratio": ratio})

    def capacitor(self, name:str, node:str, kvar:dict[str,float], v_rated:float, delta:bool=False, closed:bool=True):
        """A shunt capacitor bank

        Arguments
        ---------
        - `kvar`: rating of each phase, kVAR
        - `v_rated`: rated voltage of each unit, V (line to neutral, or line
          to line when `delta`)
        """
        # pylint: disable=too-many-arguments,too-many-positional-arguments
        letters = "".join(x for x in "ABC" if kvar.get(x, 0) > 0)
        if not letters:
            self.note("capacitor(s) without kVAR not added")
            return
        values = {"phases": letters + ("" if delta else "N"), "phases_connected": letters + ("D" if delta else "N"),
            "cap_nominal_voltage": f"{_fmt(v_rated)} V", "control": "MANUAL"}
        for x in letters:
            values[f"capacitor_{x}"] = f"{_fmt(kvar[x] * 1000)} VAr"
            values[f"switch{x}"] = "CLOSED" if closed else "OPEN"
        self.children.append({"class": "powerflow.capacitor", "name": self._unique(f"capacitor_{clean(name)}"),
            "parent": self.node(node), **values})

    def load(self, name:str, node:str, parts:dict[str,dict[str,complex]], delta:bool=False):
        """A ZIP load

        Arguments
        ---------
        - `parts`: for each phase (`A`) or phase pair (`AB`, delta), the
          power at nominal voltage, VA, of each part: `power`, `current`,
          `admittance`
        """
        parts = {k: {kind: (va, 0j) for kind, va in v.items() if va} for k, v in parts.items()}
        parts = {k: v for k, v in parts.items() if v}
        if not parts:
            return
        letters = "".join(x for x in "ABC" if any(x in y for y in parts))
        self.children.append({"class": "powerflow.load", "name": self._unique(f"load_{clean(name)}"),
            "parent": self.node(node), "phases": letters + ("" if delta else "N"), "_load": parts, "_delta": delta})

    #
    # build
    #
    def build(self) -> tuple[list[dict],list[str]]:
        """The property dicts of the objects, nodes first, and the notes

        Exceptions
        ----------
        - `FeederError`: there is no swing node
        """
        # pylint: disable=too-many-locals,too-many-branches
        if not self.swing:
            raise FeederError("the feeder has no source")
        graph:dict[str,list[tuple[str,float]]] = {}
        for link in self.links:
            ratio = link["_ratio"]
            graph.setdefault(link["from"], []).append((link["to"], ratio))
            graph.setdefault(link["to"], []).append((link["from"], 1 / ratio))
        nominal = {node: self.base[node] for node in self.swing}
        queue = list(nominal)
        while queue:
            nxt = []
            for node in queue:
                for other, ratio in graph.get(node, []):
                    if other not in nominal:
                        nominal[other] = nominal[node] * ratio
                        nxt.append(other)
            queue = nxt
        reached = set(nominal)
        dropped = [c for c in self.children if c["parent"] not in reached]
        if dropped:
            self.note("load(s) and capacitor(s) at nodes without a path to a source not converted", len(dropped))
            self.children = [c for c in self.children if c["parent"] in reached]
        for node, v in self.base.items():
            nominal.setdefault(node, v)
        names = sorted({*graph, *(c["parent"] for c in self.children), *self.swing}, key=lambda x: (x not in nominal, x))
        isolated = [x for x in names if x not in nominal]
        if isolated:
            self.note("node(s) not connected to a source get the nominal voltage of the first source", len(isolated))
        first = self.base[next(iter(self.swing))]
        phases:dict[str,str] = {}
        for link in self.links:
            for end in ("from", "to"):
                phases[link[end]] = phases.get(link[end], "") + link["phases"]
        for child in self.children:
            phases[child["parent"]] = phases.get(child["parent"], "") + child["phases"]
        objects = []
        for name in names:
            have = phases.get(name, "")
            values = {"phases": "".join(x for x in "ABC" if x in have) + "N" or "ABCN",
                "nominal_voltage": f"{_fmt(nominal.get(name, first))} V"}
            if name in self.swing:
                vset, angle = self.swing[name]
                values["bustype"] = "SWING"
                for x in "ABC":
                    if x in values["phases"]:
                        values[f"voltage_{x}"] = f"{_complex(cmath.rect(vset, math.radians(ANGLES[x] + angle)))} V"
            objects.append({"class": "powerflow.node", "name": name, **values})
        objects += list(self.configs.values())
        for link in self.links:
            link.pop("_ratio")
            objects.append(link)
        for child in self.children:
            child.setdefault("nominal_voltage", f"{_fmt(nominal.get(child['parent'], first))} V")
            objects.append(child)
        finish_loads(objects)
        for text, count in self.counts.items():
            self.notes.append(f"{count} {text}")
        return objects, self.notes
