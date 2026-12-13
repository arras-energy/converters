"""Write the CGMES test networks of `converters.arras.cim`

    python make_cgmes.py FOLDER

Needs pypowsybl (tested with 1.17.1). Each network is solved with
OpenLoadFlow (the settings of `make_iidm.py`) and written as CGMES 2.4.15
(EQ, SSH, TP, SV profiles), so the SV profile holds the voltages that the
tests compare with a PYPOWER power flow of the converted case. Networks
that PowSyBl writes with data its CGMES import reads differently (lines
between voltage levels with unequal end susceptances) are read back with
pypowsybl and solved again first.
"""

import glob
import os
import sys
import tempfile
import zipfile

import pypowsybl.network as pn

from make_iidm import solve

def write(net:pn.Network, folder:str, name:str):
    """Solve a network, write it as CGMES, read it back, solve and write it again"""
    solve(net)
    with tempfile.TemporaryDirectory() as tmp:
        net.save(os.path.join(tmp, name), format="CGMES")
        archive = os.path.join(tmp, name + ".zip")
        with zipfile.ZipFile(archive, "w") as out:
            for path in glob.glob(os.path.join(tmp, "*.xml")):
                out.write(path, os.path.basename(path))
        again = solve(pn.load(archive))
    again.save(os.path.join(folder, name), format="CGMES")

def main(folder:str):
    """Write the networks"""
    write(pn.create_ieee14(), folder, "ieee14")
    write(pn.create_eurostag_tutorial_example1_with_tie_lines_and_areas(), folder, "eurostag_tie_lines")
    write(pn.create_four_substations_node_breaker_network(), folder, "four_substations")

if __name__ == "__main__":
    sys.path.insert(0, os.path.dirname(__file__))
    main(sys.argv[1] if len(sys.argv) > 1 else ".")
