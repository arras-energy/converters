"""Write the pandapower test networks of `converters.arras.pandapower`

Run with pandapower installed:

    python make_pandapower.py FOLDER

With pandapower 3 (the files in this folder: 3.5.6) it writes
`example_simple.json`, `case14_pandapower.json`, and
`pandapower_elements.json`; with pandapower 2 (2.14.10, with pandas 1.5
and numpy 1.26) it writes `pandapower2_shifters.json`.

Each network is solved with `pandapower.runpp(net, trafo_model="pi")`, so
the files hold the power flow results (`res_bus`, ...), and is saved
without the standard type library (`std_types`), which the converter does
not read.
"""
import sys
import pandapower as pp
import pandapower.networks as pn

def save(net, name):
    """Solve and save a network"""
    pp.runpp(net, trafo_model="pi")
    net.std_types = {key: {} for key in net.std_types}
    pp.to_json(net, f"{sys.argv[1]}/{name}")

def pandapower2():
    """Phase shifters, a 3-winding transformer tap, a negative i0_percent,
    and bus_geodata, written by pandapower 2"""
    net = pp.create_empty_network()
    b = [pp.create_bus(net, kv, geodata=(8.0 + n / 10, 49.0 + n / 10))
         for n, kv in enumerate([110, 20, 10, 20, 20])]
    pp.create_ext_grid(net, b[0])
    pp.create_transformer3w(net, b[0], b[1], b[2], "63/25/38 MVA 110/20/10 kV", tap_pos=2)
    pp.create_transformer_from_parameters(net, b[1], b[3], 25, 20, 20, 0.1, 5, 0, -0.5,
        tap_side="hv", tap_neutral=0, tap_step_degree=10, tap_pos=1, tap_phase_shifter=True)
    pp.create_transformer_from_parameters(net, b[1], b[4], 25, 20, 20, 0.1, 5, 0, 0,
        tap_side="lv", tap_neutral=0, tap_step_percent=2, tap_step_degree=30, tap_pos=-2)
    for bus, p in ((b[2], 5), (b[3], 3), (b[4], 2)):
        pp.create_load(net, bus, p, 1)
    net.trafo3w.pfe_kw = 0
    save(net, "pandapower2_shifters.json")

if int(pp.__version__.split(".", maxsplit=1)[0]) < 3:
    pandapower2()
    sys.exit(0)

save(pn.example_simple(), "example_simple.json")
save(pn.case14(), "case14_pandapower.json")

# every converted element type
net = pp.create_empty_network(sn_mva=100, f_hz=60, name="pandapower converter test")
b = [pp.create_bus(net, vn_kv=kv, name=f"bus {i}", geodata=(-122.0 - i/100, 37.0 + i/100))
     for i, kv in enumerate([230, 230, 115, 115, 13.8, 230, 115, 115, 230, 230])]
pp.create_ext_grid(net, b[0], vm_pu=1.02, va_degree=0, max_q_mvar=500, min_q_mvar=-500)
pp.create_gen(net, b[5], p_mw=80, vm_pu=1.01, sn_mva=120, max_q_mvar=60, min_q_mvar=-40,
    max_p_mw=150, min_p_mw=0)
pp.create_line_from_parameters(net, b[0], b[1], 40, 0.05, 0.4, 9.0, 1.0, name="L01", g_us_per_km=0.1)
pp.create_line_from_parameters(net, b[1], b[5], 30, 0.05, 0.4, 9.0, 1.0, parallel=2)
pp.create_line_from_parameters(net, b[0], b[5], 60, 0.05, 0.4, 9.0, 1.0)
pp.create_transformer_from_parameters(net, b[1], b[2], 150, 230, 115, 0.5, 12, 30, 0.05,
    shift_degree=0, tap_side="hv", tap_neutral=0, tap_min=-9, tap_max=9, tap_step_percent=1.25,
    tap_pos=2, tap_changer_type="Ratio")
pp.create_transformer3w_from_parameters(net, b[5], b[3], b[4], vn_hv_kv=230, vn_mv_kv=115,
    vn_lv_kv=13.8, sn_hv_mva=100, sn_mv_mva=80, sn_lv_mva=30, vk_hv_percent=10, vk_mv_percent=8,
    vk_lv_percent=9, vkr_hv_percent=0.4, vkr_mv_percent=0.3, vkr_lv_percent=0.35, pfe_kw=20,
    i0_percent=0.06, shift_mv_degree=0, shift_lv_degree=30, tap_side="mv", tap_neutral=0,
    tap_min=-5, tap_max=5, tap_step_percent=1.5, tap_pos=-1, tap_changer_type="Ratio")
pp.create_line_from_parameters(net, b[2], b[3], 20, 0.1, 0.35, 10.0, 0.6)
pp.create_bus(net, vn_kv=115, name="out of service", in_service=False)
pp.create_load(net, b[2], p_mw=60, q_mvar=20, const_z_p_percent=20)
pp.create_load(net, b[3], p_mw=40, q_mvar=10, scaling=0.9)
pp.create_load(net, b[4], p_mw=15, q_mvar=5, in_service=False)
pp.create_sgen(net, b[4], p_mw=10, q_mvar=1)
pp.create_storage(net, b[3], p_mw=5, max_e_mwh=20, q_mvar=0)
pp.create_motor(net, b[4], pn_mech_mw=2, cos_phi=0.85, efficiency_percent=95, loading_percent=80,
    cos_phi_n=0.85, efficiency_n_percent=95)
pp.create_asymmetric_load(net, b[2], p_a_mw=1, p_b_mw=2, p_c_mw=3, q_a_mvar=0.1)
pp.create_shunt(net, b[2], q_mvar=-15, p_mw=0.1, vn_kv=110, step=2, max_step=3)
pp.create_ward(net, b[1], ps_mw=10, qs_mvar=3, pz_mw=1, qz_mvar=-2)
pp.create_xward(net, b[0], ps_mw=5, qs_mvar=1, pz_mw=0.5, qz_mvar=0.2, r_ohm=5, x_ohm=40, vm_pu=1.02)
pp.create_impedance(net, b[3], b[6], rft_pu=0.01, xft_pu=0.05, sn_mva=100)
pp.create_load(net, b[6], p_mw=8, q_mvar=2)
# b[7]: bus-bus switch without impedance joins b[7] to b[6]
pp.create_switch(net, b[6], b[7], et="b", closed=True)
pp.create_load(net, b[7], p_mw=3, q_mvar=1)
# b[8]: bus-bus switch with impedance
pp.create_switch(net, b[1], b[8], et="b", closed=True, z_ohm=0.5)
pp.create_load(net, b[8], p_mw=2, q_mvar=0.5)
# line b[0]-b[9] open at b[9]: b[9] is unsupplied
l = pp.create_line_from_parameters(net, b[0], b[9], 10, 0.05, 0.4, 9.0, 1.0)
pp.create_switch(net, b[9], l, et="l", closed=False)
pp.create_dcline(net, b[0], b[5], p_mw=20, loss_percent=1.0, loss_mw=0.5, vm_from_pu=1.02,
    vm_to_pu=1.01, max_p_mw=50, min_q_from_mvar=-10, max_q_from_mvar=10, min_q_to_mvar=-10,
    max_q_to_mvar=10)
pp.create_poly_cost(net, 0, "ext_grid", cp1_eur_per_mw=20, cp2_eur_per_mw2=0.01)
pp.create_poly_cost(net, 0, "gen", cp1_eur_per_mw=30, cp0_eur=100)
pp.create_poly_cost(net, 0, "sgen", cp1_eur_per_mw=1)
save(net, "pandapower_elements.json")
