"""ETAP load flow report (`.xlsx`, `.csv`, `.txt`) import for `arras.model.Model`

`read(model, source)` adds the network of an ETAP load flow report, as
ETAP exports it to Excel ("Export Report to MS Excel") or as text, to a
model as `module pypower` objects. The report is an input format only:
there is no `write()`.

Syntax
------

    from arras.model import Model
    import converters.arras.etap as etap
    m = Model()
    notes = etap.read(m, "LF.xlsx")   # or a .csv or .txt export

Description
-----------

Given an ETAP load flow report, `read()` is expected to satisfy:

1. The report is read from an Excel workbook (`.xlsx`, `.xlsm`, with
   `openpyxl`; `.xls` with `xlrd` when it is installed), a CSV file, or
   text (any other file): every sheet, in order, and every row.
2. The input data pages are read by their titles and column names, as the
   documentation of the parser (`converters.arras._etap`) describes: Bus
   Input Data, Generation Bus, 2-Winding Transformer Input Data, Branch
   Connections, and, when the report has it, the LOAD FLOW REPORT, whose
   bus voltages become the initial voltages. Page headers and other pages
   are skipped.
3. The network is converted to PYPOWER tables on a 100 MVA base: one bus
   per bus of the Bus Input Data, in order, at its base kV (its nominal kV
   when the report has no base kV), buses joined by tie breakers merged;
   branches from the `% Impedance, Pos. Seq., 100 MVA Base` of the Branch
   Connections; transformer ratios from their rated kV, tap settings, and
   phase shift; constant kVA loads as loads and constant Z loads as
   shunts; swing, voltage control, and Mvar control generation as
   generators. A PYPOWER power flow of the converted network gives the
   voltages of ETAP's report (within 0.01 % and the 0.1 degree the report
   prints, on the networks it was compared with).
4. The tables become `module pypower` objects as `converters.arras.ppcase`
   describes (`pp_bus_N`, `pp_gen_N`, `pp_branch_N`).
5. The returned notes list what the PYPOWER format cannot hold and was
   changed or dropped.

What is not promised
--------------------

- Only the load flow input data pages are read: equipment data pages
  (cables, lumped loads, machines) are not needed and not read, and
  short-circuit, motor starting, and other reports are not read except
  for their load flow input data.
- Constant current and generic loads become constant power loads, and
  three-winding transformers are not converted.
- The tap and phase shift conventions follow ETAP's documentation (a
  positive tap raises the turns of its winding; the primary leads the
  secondary by the phase shift angle) and were not compared with an ETAP
  solution with off-nominal taps or phase shifts.
- ETAP DataX "open format" spreadsheets have no fixed layout and are not
  read; nor are ETAP project databases (`.oti`, `.mdf`).

Examples
--------

    >>> from arras.model import Model
    >>> import converters.arras.etap as etap
    >>> m = Model()
    >>> notes = etap.read(m, "src/converters/arras/_test/data/etap/etap_lf.xlsx")
    >>> notes[2]
    '1 tie breaker(s) and switches closed (their buses joined)'
    >>> len([x for x in m.objects if x.startswith("pp_bus_")])
    5

References
----------

- ETAP User Guide, Load Flow Analysis: output report (input data pages,
  branch connections, load flow report)
"""

import csv
import os

from arras.model import Model, ModelError

from converters.arras import _pypower
from converters.arras._etap import text_rows, sheet_rows, load_report, report_to_ppc, EtapError

def _rows(source:str) -> list:
    ext = os.path.splitext(source)[1].lower()
    try:
        if ext in (".xlsx", ".xlsm"):
            import openpyxl # pylint: disable=import-outside-toplevel
            book = openpyxl.load_workbook(source, read_only=True, data_only=True)
            sheets = [list(ws.iter_rows(values_only=True))
                for ws in book.worksheets]
            book.close()
            return sheet_rows(sheets)
        if ext == ".xls":
            try:
                import xlrd # pylint: disable=import-outside-toplevel
            except ImportError as err:
                raise ModelError("reading an .xls workbook needs the 'xlrd' package "
                    "(or save it as .xlsx)") from err
            book = xlrd.open_workbook(source)
            return sheet_rows([[ws.row_values(n) for n in range(ws.nrows)]
                for ws in book.sheets()])
        with open(source, "rb") as fh:
            raw = fh.read()
    except ModelError:
        raise
    except Exception as err: # pylint: disable=broad-exception-caught
        raise ModelError(f"unable to read '{source}' ({err})") from err
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp1252", errors="replace")
    if ext == ".csv":
        return sheet_rows([list(csv.reader(text.splitlines()))])
    return text_rows(text)

def read(model:Model, source:str) -> list[str]:
    """Add the network of an ETAP load flow report to a model

    Arguments
    ---------
    - `model`: the model to add to (`arras.model.Model`)
    - `source`: report file name (`.xlsx`, `.xlsm`, `.xls`, `.csv`, or text)

    Returns
    -------
    - `list[str]`: notes on the network data that was not converted or
      was changed

    Exceptions
    ----------
    - `arras.model.ModelError`: the file cannot be read or is not an ETAP
      load flow report, a branch refers to a bus that is not in the bus
      input data, or the report has no swing bus; `module pypower` cannot
      be loaded
    """
    try:
        data, notes = report_to_ppc(load_report(_rows(source)))
    except EtapError as err:
        raise ModelError(f"invalid ETAP report: {err}") from err
    return notes + _pypower.from_ppc(model, data)
