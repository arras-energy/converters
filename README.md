[![Documentation](https://github.com/arras-energy/converters/actions/workflows/deploy-pages.yaml/badge.svg)](https://github.com/arras-energy/converters/actions/workflows/deploy-pages.yaml)

# Arras Energy Converters

## Arras model converters

The `converters.arras` package reads files into, and writes files from, an
Arras Energy model (`arras.model.Model`, from
[`arras-energy/arras`](https://github.com/arras-energy/arras)). Every
converter takes the model as its first argument.

Documentation: https://arras-energy.github.io/converters/converters/arras.html

| Format | Extension | Module | Read | Write |
| ------ | --------- | ------ | :--: | :---: |
| Arras Energy GLM | `.glm` | `converters.arras.glm` | ✔ | ✔ |
| gridlabd JSON | `.json` | `converters.arras.gldjson` | ✔ | ✔ |
| PSS/E RAW (read: revisions 23–35; write: 32, 34, 35) | `.raw` | `converters.arras.psse` | ✔ | ✔ |
| GE PSLF EPC | `.epc` | `converters.arras.pslf` | ✔ | |
| PowerWorld auxiliary file | `.aux` | `converters.arras.powerworld` | ✔ | |
| PYPOWER case | `.py` | `converters.arras.ppcase` | ✔ | ✔ |
| MATPOWER case (versions 1 and 2) | `.m` | `converters.arras.matpower` | ✔ | ✔ |
| pandapower network | `.json` | `converters.arras.pandapower` | ✔ | |
| power-grid-model input data | `.json` | `converters.arras.pgm` | ✔ | |
| PowSyBl IIDM network (XML or JSON) | `.xiidm` `.iidm` `.jiidm` | `converters.arras.powsybl` | ✔ | |
| Dynawo job (its IIDM network) | `.jobs` | `converters.arras.dynawo` | ✔ | |
| CIM network: CGMES profiles, or distribution CIM (CIMHub, GridAPPS-D) | `.xml` `.zip` | `converters.arras.cim` | ✔ | |
| CYME (CYMDIST) network database | `.mdb` | `converters.arras.cyme` | ✔ | |
| SynerGEE (Synergi Electric) model database and warehouse | `.mdb` | `converters.arras.synergee` | ✔ | |
| EDD DEW/ISM model, with its equipment database (`.xlsx`) | `.dew` | `converters.arras.dew` | ✔ | |
| OpenDSS script | `.dss` | `converters.arras.opendss` | ✔ | |
| DIgSILENT PowerFactory DGS export | `.dgs` | `converters.arras.powerfactory` | ✔ | |
| ETAP load flow report (Excel, CSV, or text export) | `.xlsx` | `converters.arras.etap` | ✔ | |
| OpenSTEF load forecast (as a load player) | `.csv` | `converters.arras.openstef` | ✔ | |
| OPAL-RT HYPERSIM design, through scripts run with HYPERSIM's Python API (read: its device extract; write: a PSS/E case and its import script) | `.ecf` | `converters.arras.hypersim` | ✔ | ✔ |

    from arras.model import Model
    import converters.arras as ca
    m = Model()
    ca.read(m, "case14.py")        # the extension gives the format
    ca.write(m, "case14.glm")

From the shell, the `arras-convert` command does the same:

    arras-convert -i case14.py -o case14.glm
    arras-convert -i network.json -f pandapower -o network.glm

Each format comes from the extension of the file when only one format
reads (for `-i|--input`) or writes (for `-o|--output`) files with that
extension. Otherwise `-f|--from` or `-t|--to` gives it: input `.json`
(`json`, `pandapower`, `pgm`) and `.mdb` (`mdb`, `synergee`) files need
`-f`. `arras-convert --help` lists the options.

RAW, EPC, AUX, PY, MATPOWER, pandapower, power-grid-model, IIDM, Dynawo, and CGMES files become `module pypower` objects, which need the
[`arras-pypower`](https://github.com/arras-energy/arras-pypower)
distribution. CYME and SynerGEE databases (and distribution CIM files) become `module powerflow`
objects, which need the
[`arras-powerflow`](https://github.com/arras-energy/arras-powerflow)
distribution; they are read with the pure-Python `access-parser` package
(a requirement of this distribution), so neither CYME, SynerGEE, nor
`mdbtools` is needed. `ca.read()` tells a SynerGEE model database from a
CYME database by its tables, and finds its equipment warehouse when it
is named `Warehouse.mdb` and is in the same folder
(`converters.arras.synergee.read(m, MODEL, warehouse=WAREHOUSE)` takes
any name). DEW models also become `module powerflow` objects; their
equipment database, exported as a workbook, is read with `openpyxl`. EDD
does not publish the DEW layouts: the DEW reader follows NREL DiTTo's DEW
reader and has been tested only on a model written for its tests.
`arras` installs a module's distribution the first time a model
loads it. Install with the `arras` extra:

    pip install "converters[arras] @ git+https://github.com/arras-energy/converters"

Tests: `pytest src/converters/arras/_test` (see
`src/converters/arras/_test/README.md`). A local checkout cannot be
installed with the `arras` extra, because `arras` requires `converters`
from git: install it as `.github/workflows/validate-arras.yaml` does.

## GridLAB-D converters

The following converters are available for Arras Energy when using `gridlabd`.

| From format | To format | Input type | Output Type | Description   
| ----------- | --------- | ---------- | ----------- | -----------
| `csv`       | `glm`     | `ami`      | `ceus`      | AMI data table &rarr; GridLAB-D GLM commercial building data-driven model
|             |           | `ami`      | `rbsa`      | AMI data table &rarr; GridLAB-D GLM residential building data-driven model
|             |           | `ceus`     | `ceus`      | [CEUS data table](https://www.energy.ca.gov/data-reports/surveys/california-commercial-end-use-survey) to GridLAB-D commerical data-driven model
|             |           | `config`   | `config`    | Configuration settings table &rarr; GridLAB-D configuration file
|             |           | `modify`   | `modify`    | Model modifications table &rarr; GridLAB-D modification file
|             |           | `noaa-weather` | `glm-weather` | [NOAA LCD weather file](https://www.ncdc.noaa.gov/cdo-web/datatools/lcd) &rarr; GridLAB-D weather model
|             |           | `onpoint-weather` | glm-weather` | [OnPoint weather file](https://weathersource.com/products/onpoint-weather/) &rarr; GridLAB-D weather model
|             |           | `scada`    | `ceus`      | SCADA data table &rarr; GridLAB-D GLM commercial building data-driven model
|             |           | `scada`    | `rbsa`      | SCADA data table &rarr; GridLAB-D GLM residential building data-driven model
|             |           | `visualcrossing-weather` | `glm-weather` | [VisualCrossing weather file](https://www.visualcrossing.com/weather/weather-data-services#/login) &rarr; GridLAB-D weather model
| |
| `json`      | `csv`     |            | `profile` | JSON data &rarr; voltage profile data
|             | `glm`     |            |           | JSON data &rarr; GLM model
|             | `png`     |            | `oneline` | JSON data &rarr; one-line network diagram
|             |           |            | `profile` | JSON data &rarr; voltage profile plot
| |
| `mdb`       | `glm`     | `cyme`     |           | CYME MDB file to GridLAB-D model
|             | `omd`     | `cyme`     |           | CYME MDB file to NRECA OMF model
| |
| `txt`       | `glm`     | `cyme`     |           | CYME TXT file to GridLAB-D model
| |
| `zip`       | `glm`     |            |           | ZIP archive to GridLAB-D model

## Installation

To install the converters, run the `apm` command, e.g.,

    gridlabd apm install converters

## Validation

To validate the converters run the command

    gridlabd --validate
    
in the converters repository root folder
