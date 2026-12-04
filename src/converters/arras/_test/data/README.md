# Test data of `converters.arras`

| File | Source | Content |
| ---- | ------ | ------- |
| `case14.py` | PYPOWER 5.1.16 (https://github.com/rwl/PYPOWER), as copied unchanged into `arras-energy/arras-pypower` `src/pypower/editor/cases/case14.py` (commit `d84c330`, 2026-12-04) | IEEE 14-bus case: 14 buses, 5 generators, 20 branches, 5 polynomial `gencost` rows. License: BSD 3-clause, `LICENSE-PYPOWER` |
| `LICENSE-PYPOWER` | `arras-energy/arras-pypower` `src/pypower/editor/cases/LICENSE` (commit `d84c330`) | PYPOWER license for `case14.py` |
| `IEEE_14_bus.raw` | `arras-energy/arras-pypower` `src/pypower/editor/_test/data/IEEE_14_bus.raw` (commit `d84c330`); downloaded there from https://www.3phaseee.com/raw_files | IEEE 14-bus system as a PSS/E revision 33 case with solved voltages (written 2013-10-01); 14 buses, 5 generators, 20 branches |
| `psse_v35.raw` | `arras-energy/arras-pypower` `src/pypower/editor/_test/data/psse_v35.raw` (commit `d84c330`), hand-written there 2026-11-15 | 3-bus PSS/E revision 35 case: `@!` field header lines, system-wide data, generator `NREG`, branch name and 12 ratings, one closed and one open system switching device, a switched shunt with `ID` |
