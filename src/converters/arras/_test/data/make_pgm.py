"""Write the power-grid-model test network of `converters.arras.pgm`

    python make_pgm.py FOLDER

Needs power-grid-model (tested with 1.13.259). Writes the input data of a
hand-made 9-node network (`pgm_network.json`, rows; `pgm_compact.json`,
the compact layout with `attributes`) and the node voltages of its
symmetric Newton-Raphson power flow (`pgm_results.json`, by node id: per
unit magnitude and angle in degrees).
"""

import json
import math
import os
import sys

from power_grid_model import initialize_array as ia, ComponentType as C, DatasetType as D, PowerGridModel, CalculationMethod
from power_grid_model.utils import json_serialize

def arr(ct, rows:list[dict]):
    """An input array of a component from rows"""
    a = ia(D.input, ct, len(rows))
    for k in rows[0]:
        a[k] = [r[k] for r in rows]
    return a

def network(kind:str) -> dict:
    """A 9-node network: a source behind its impedance, lines, a link, two
    tap-changing transformers with phase shifts and magnetizing
    admittance, a three-winding transformer, constant power and impedance
    loads, a generator, a shunt, an asymmetric load ("small": 6 nodes)"""
    nodes = [{"id": 1, "u_rated": 110e3}, {"id": 2, "u_rated": 110e3}, {"id": 3, "u_rated": 10.5e3},
             {"id": 4, "u_rated": 10.5e3}, {"id": 5, "u_rated": 10.5e3}, {"id": 6, "u_rated": 0.4e3},
             {"id": 7, "u_rated": 20e3}, {"id": 8, "u_rated": 10.5e3}]
    data = {C.node: arr(C.node, nodes),
        C.source: arr(C.source, [{"id": 10, "node": 1, "status": 1, "u_ref": 1.02, "u_ref_angle": 0.1, "sk": 3e9, "rx_ratio": 0.1}]),
        C.line: arr(C.line, [
            {"id": 11, "from_node": 1, "to_node": 2, "from_status": 1, "to_status": 1, "r1": 2.0, "x1": 8.0, "c1": 2e-7, "tan1": 0.0, "i_n": 500},
            {"id": 12, "from_node": 3, "to_node": 4, "from_status": 1, "to_status": 1, "r1": 0.3, "x1": 0.25, "c1": 1e-6, "tan1": 0.002, "i_n": 300},
            {"id": 13, "from_node": 4, "to_node": 5, "from_status": 1, "to_status": 1, "r1": 0.2, "x1": 0.2, "c1": 0.0, "tan1": 0.0, "i_n": 300}]),
        C.transformer: arr(C.transformer, [
            {"id": 14, "from_node": 2, "to_node": 3, "from_status": 1, "to_status": 1, "u1": 110e3, "u2": 10.75e3, "sn": 40e6,
             "uk": 0.12, "pk": 150e3, "i0": 0.004, "p0": 30e3, "winding_from": 1, "winding_to": 2, "clock": 5, "tap_side": 0,
             "tap_pos": 2, "tap_min": -10, "tap_max": 10, "tap_nom": 0, "tap_size": 1375.0},
            {"id": 15, "from_node": 5, "to_node": 6, "from_status": 1, "to_status": 1, "u1": 10.5e3, "u2": 0.42e3, "sn": 1e6,
             "uk": 0.06, "pk": 10e3, "i0": 0.01, "p0": 2e3, "winding_from": 2, "winding_to": 1, "clock": 11, "tap_side": 1,
             "tap_pos": -1, "tap_min": -2, "tap_max": 2, "tap_nom": 0, "tap_size": 10.0}]),
        C.sym_load: arr(C.sym_load, [
            {"id": 16, "node": 4, "status": 1, "type": 0, "p_specified": 3e6, "q_specified": 1e6},
            {"id": 17, "node": 6, "status": 1, "type": 1, "p_specified": 0.5e6, "q_specified": 0.2e6},
            {"id": 18, "node": 5, "status": 1, "type": 0, "p_specified": 1e6, "q_specified": -0.3e6}]),
        C.sym_gen: arr(C.sym_gen, [{"id": 19, "node": 5, "status": 1, "type": 0, "p_specified": 0.8e6, "q_specified": 0.1e6}]),
        C.shunt: arr(C.shunt, [{"id": 20, "node": 3, "status": 1, "g1": 1e-4, "b1": 5e-3, "g0": 0, "b0": 0}]),
        C.link: arr(C.link, [{"id": 21, "from_node": 5, "to_node": 8, "from_status": 1, "to_status": 1}]),
        C.three_winding_transformer: arr(C.three_winding_transformer, [
            {"id": 22, "node_1": 2, "node_2": 7, "node_3": 8, "status_1": 1, "status_2": 1, "status_3": 1,
             "u1": 110e3, "u2": 20.5e3, "u3": 10.6e3, "sn_1": 30e6, "sn_2": 20e6, "sn_3": 15e6,
             "uk_12": 0.1, "uk_13": 0.15, "uk_23": 0.08, "pk_12": 100e3, "pk_13": 80e3, "pk_23": 60e3,
             "i0": 0.005, "p0": 20e3, "winding_1": 1, "winding_2": 2, "winding_3": 2, "clock_12": 5, "clock_13": 5,
             "tap_side": 0, "tap_pos": 1, "tap_min": -5, "tap_max": 5, "tap_nom": 0, "tap_size": 1100.0}]),
        C.asym_load: arr(C.asym_load, [{"id": 23, "node": 7, "status": 1, "type": 0, "p_specified": [1e6, 1e6, 1e6], "q_specified": [0.2e6, 0.2e6, 0.2e6]}]),
    }
    if kind == "small":
        data = {k: v for k, v in data.items() if k not in (C.three_winding_transformer, C.asym_load)}
        data[C.node] = data[C.node][:6]; data.pop(C.link)
    return data

def main(folder:str):
    """Write the network and its power flow"""
    data = network("full")
    with open(os.path.join(folder, "pgm_network.json"), "w", encoding="utf-8") as fh:
        fh.write(json_serialize(data, use_compact_list=False))
    with open(os.path.join(folder, "pgm_compact.json"), "w", encoding="utf-8") as fh:
        fh.write(json_serialize(data, use_compact_list=True))
    out = PowerGridModel(data).calculate_power_flow(symmetric=True, error_tolerance=1e-12,
        calculation_method=CalculationMethod.newton_raphson)
    results = {str(int(row["id"])): [round(float(row["u_pu"]), 12), round(math.degrees(row["u_angle"]), 10)]
        for row in out[C.node]}
    with open(os.path.join(folder, "pgm_results.json"), "w", encoding="utf-8") as fh:
        json.dump(results, fh, indent=1)

if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else ".")
