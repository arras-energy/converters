"""Write the IIDM test networks of `converters.arras.powsybl`

    python make_iidm.py FOLDER

Needs pypowsybl (tested with 1.17.1). Every network is solved with
OpenLoadFlow before it is written, so the files hold the bus voltages
that the tests compare with a PYPOWER power flow of the converted case.
The load flow has no slack distribution, reactive limits, tap changer,
shunt, or phase shifter regulation, voltage regulation is local
(`voltageRemoteControl` false), and the slack bus is the bus of the
largest generator, written to the file as a `slackTerminal` extension.
"""

import os
import sys

import pandas as pd
import pypowsybl.network as pn
import pypowsybl.loadflow as lf

PARAMETERS = lf.Parameters(distributed_slack=False, use_reactive_limits=False,
    transformer_voltage_control_on=False, shunt_compensator_voltage_control_on=False,
    phase_shifter_regulation_on=False, twt_split_shunt_admittance=False,
    voltage_init_mode=lf.VoltageInitMode.UNIFORM_VALUES, write_slack_bus=True,
    provider_parameters={"slackBusSelectionMode": "LARGEST_GENERATOR", "voltageRemoteControl": "false"})

def solve(net:pn.Network) -> pn.Network:
    """Solve a network in place"""
    result = lf.run_ac(net, PARAMETERS)
    assert result[0].status.name == "CONVERGED", result
    return net

def elements() -> pn.Network:
    """The eurostag tutorial network with one element of each kind the
    converter reads"""
    net = pn.create_eurostag_tutorial_example1_network()
    net.create_buses(id=["NLOAD2", "NHV3"], voltage_level_id=["VLLOAD", "VLHV2"])
    net.create_switches(pd.DataFrame.from_records(index="id", data=[
        {"id": "SW_OPEN", "voltage_level_id": "VLLOAD", "bus1_id": "NLOAD", "bus2_id": "NLOAD2", "open": True},
        {"id": "SW_CLOSED", "voltage_level_id": "VLHV2", "bus1_id": "NHV2", "bus2_id": "NHV3", "open": False}]))
    net.create_loads(id=["LOAD_ZIP", "LOAD_OFF"], voltage_level_id=["VLLOAD", "VLLOAD"],
        bus_id=["NLOAD", "NLOAD"], p0=[10.0, 50.0], q0=[5.0, 20.0])
    net.update_loads(id="LOAD_OFF", connected=False)
    net.create_batteries(pd.DataFrame.from_records(index="id", data=[
        {"id": "BAT", "voltage_level_id": "VLLOAD", "bus_id": "NLOAD", "min_p": -50.0, "max_p": 50.0,
         "target_p": 20.0, "target_q": 3.0}]))
    net.create_shunt_compensators(
        pd.DataFrame.from_records(index="id", data=[{"id": "SHUNT_NL", "voltage_level_id": "VLHV2",
            "bus_id": "NHV3", "model_type": "NON_LINEAR", "section_count": 2}]),
        non_linear_model_df=pd.DataFrame.from_records(index="id", data=[
            {"id": "SHUNT_NL", "g": 0.0, "b": 1e-4}, {"id": "SHUNT_NL", "g": 1e-6, "b": 2e-4},
            {"id": "SHUNT_NL", "g": 0.0, "b": 4e-4}]))
    net.create_static_var_compensators(pd.DataFrame.from_records(index="id", data=[
        {"id": "SVC_Q", "voltage_level_id": "VLLOAD", "bus_id": "NLOAD", "b_min": -0.01, "b_max": 0.01,
         "regulation_mode": "REACTIVE_POWER", "target_q": -15.0, "regulating": True}]))
    net.create_dangling_lines(pd.DataFrame.from_records(index="id", data=[
        {"id": "DL", "voltage_level_id": "VLHV1", "bus_id": "NHV1", "r": 1.0, "x": 20.0, "g": 1e-6,
         "b": 1e-5, "p0": 30.0, "q0": 10.0}]))
    net.create_voltage_levels(id="VLTER", substation_id="P2", topology_kind="BUS_BREAKER",
        nominal_v=20.0, low_voltage_limit=18.0, high_voltage_limit=22.0)
    net.create_buses(id="NTER", voltage_level_id="VLTER")
    net.create_loads(id="LOAD_TER", voltage_level_id="VLTER", bus_id="NTER", p0=15.0, q0=5.0)
    net.create_3_windings_transformers(pd.DataFrame.from_records(index="id", data=[
        {"id": "T3W", "rated_u0": 400.0, "voltage_level1_id": "VLHV2", "bus1_id": "NHV2", "rated_u1": 400.0,
         "r1": 0.5, "x1": 20.0, "g1": 1e-7, "b1": -2e-6, "voltage_level2_id": "VLLOAD", "bus2_id": "NLOAD2",
         "rated_u2": 150.0, "r2": 0.5, "x2": 20.0, "voltage_level3_id": "VLTER", "bus3_id": "NTER",
         "rated_u3": 21.0, "r3": 0.5, "x3": 30.0}]))
    return net

def main(folder:str):
    """Write the networks to a folder"""
    solve(pn.create_ieee14()).save(os.path.join(folder, "ieee14.xiidm"), format="XIIDM")
    solve(pn.create_four_substations_node_breaker_network()).save(
        os.path.join(folder, "four_substations.jiidm"), format="JIIDM")
    solve(pn.create_eurostag_tutorial_example1_with_tie_lines_and_areas()).save(
        os.path.join(folder, "eurostag_tie_lines.xiidm"), format="XIIDM")
    solve(pn.create_micro_grid_be_network()).save(os.path.join(folder, "micro_grid_be.xiidm"), format="XIIDM")
    solve(elements()).save(os.path.join(folder, "iidm_elements.xiidm"), format="XIIDM")
    solve(pn.create_eurostag_tutorial_example1_network()).save(os.path.join(folder, "eurostag_v1_0.xiidm"),
        format="XIIDM", parameters={"iidm.export.xml.version": "1.0"})

if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else ".")
