"""Write the OpenDSS reference voltages of `converters.arras.opendss`

    python make_opendss.py FOLDER

Needs opendssdirect.py (tested with 0.9.4, DSS C-API 0.14.5). Solves the
IEEE 13- and 123-node feeders of `opendss/` with OpenDSS, as the tests
convert them: regulator taps fixed at those of the script (controls off)
and loads held at their model down to 0.5 pu (OpenDSS turns loads below
`Vminpu`, 0.95 pu by default, into constant impedance loads). Writes
`opendss_voltages.json`: for each feeder, each bus, and each phase, the
voltage magnitude (pu of the bus's base voltage) and angle (degrees).
"""

import cmath
import json
import math
import os
import sys

import opendssdirect as dss

FEEDERS = {"ieee13": "opendss/13Bus/IEEE13Nodeckt.dss", "ieee123": "opendss/123Bus/IEEE123Master.dss"}

def solve(path:str) -> dict:
    """Bus voltages of a feeder"""
    here = os.getcwd()
    dss.Text.Command("Clear")
    dss.Text.Command(f'Redirect "{os.path.abspath(path)}"')
    os.chdir(here)
    commands = ["Set controlmode=off", "Batchedit Load..* vminpu=0.5 vmaxpu=1.5"]
    if dss.RegControls.First():
        while True:
            winding = dss.RegControls.TapWinding()
            transformer = dss.RegControls.Transformer()
            # the scripts give their regulators no taps (1), which their
            # own Solve commands then move
            commands.append(f"Transformer.{transformer}.wdg={winding}")
            commands.append(f"Transformer.{transformer}.tap=1")
            if not dss.RegControls.Next() > 0:
                break
    for command in commands:
        dss.Text.Command(command)
    dss.Text.Command("Solve")
    out:dict = {}
    volts = dss.Circuit.AllBusVolts()
    for name, pu, real, imag in zip(dss.Circuit.AllNodeNames(), dss.Circuit.AllBusMagPu(), volts[0::2], volts[1::2]):
        bus, node = name.split(".")
        if node in "123":
            out.setdefault(bus, {})["ABC"[int(node) - 1]] = [round(pu, 7), round(math.degrees(cmath.phase(complex(real, imag))), 5)]
    return out

def main(folder:str):
    """Write the voltages"""
    os.chdir(folder)
    result = {}
    for name, path in FEEDERS.items():
        result[name] = solve(path)
    with open("opendss_voltages.json", "w", encoding="utf-8") as fh:
        json.dump(result, fh, indent=1, sort_keys=True)

if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else ".")
