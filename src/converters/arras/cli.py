# pylint: disable=line-too-long
"""Command line interface

Syntax
------

    arras-convert -i|--input INPUT -o|--output OUTPUT [-f|--from FORMAT] [-t|--to FORMAT] [-v|--verbose] [-d|--debug] [-w|--warning]

Arguments
---------
- `-i|--input INPUT`: the file (or URL of a GLM or JSON file) read into a
  new model
- `-o|--output OUTPUT`: the file the model is written to
- `-f|--from FORMAT`: the format of `INPUT`, a key of
  `converters.arras.FORMATS` (default: from the extension of `INPUT`)
- `-t|--to FORMAT`: the format of `OUTPUT`, a key of
  `converters.arras.FORMATS` that can be written (default: from the
  extension of `OUTPUT`)
- `-v|--verbose`: print the notes on data that was not converted to
  stderr
- `-d|--debug`: debug logging, and tracebacks on errors
- `-w|--warning`: show Python warnings

Description
-----------

`arras-convert` reads `INPUT` into a new `arras.model.Model` with
`converters.arras.read()` and writes it to `OUTPUT` with
`converters.arras.write()`. The formats are expected to be chosen as
follows:

1. `-f` and `-t` give the format of the input and output, whatever their
   extensions.
2. Otherwise the input format is the format of `FORMATS` that has the
   extension of `INPUT` and can be read, when there is exactly one; the
   output format is the one that has the extension of `OUTPUT` and can be
   written, when there is exactly one.
3. When more than one format has the extension (input `.json`: `json`,
   `pandapower`, `pgm`; input `.mdb`: `mdb`, `synergee`), `arras-convert` stops
   with an error naming them, and `-f` (input) or `-t` (output) is
   required. Unlike `converters.arras.read()`, `arras-convert` does not look
   into the file to choose.
4. An extension that no format has, a format that is not a key of
   `FORMATS`, and an output format that cannot be written are errors.

On an error `arras-convert` prints one line, `ERROR [arras-convert]: MESSAGE`, to
stderr and returns exit code 1 (2 for usage errors, from `argparse`).

Examples
--------

    arras-convert -i case14.py -o case14.glm
    arras-convert -i network.json -f pandapower -o network.glm
    arras-convert -i feeder.mdb -f synergee -o feeder.json

The second and third commands need `-f`: `.json` and `.mdb` are the
extensions of more than one format.
"""

import os
import sys
import argparse
import logging
import warnings

_logger = logging.getLogger(__file__)

def _extension(file:str) -> str:
    """Extension of a file name or URL, in lower case"""
    import arras.urls # pylint: disable=import-outside-toplevel
    return arras.urls.extension(file) if arras.urls.is_url(file) else os.path.splitext(file)[1].lower()

def choose_format(file:str, fmt:str|None, mode:str) -> str:
    """Choose the format of a file

    Arguments
    ---------
    - `file`: file name or URL
    - `fmt`: the format given (`-f` or `-t`), or `None` to choose it from
      the extension of `file`
    - `mode`: `"read"` (input) or `"write"` (output)

    Returns
    -------
    - `str`: a key of `converters.arras.FORMATS`

    Exceptions
    ----------
    - `arras.model.ModelError`: the format given is not a key of `FORMATS`
      or cannot be used for `mode`, or no format or more than one format
      has the extension of `file`
    """
    from converters.arras import FORMATS, ModelError # pylint: disable=import-outside-toplevel
    assert mode in ("read", "write"), f"mode '{mode}' is not 'read' or 'write'"
    option = "-f|--from" if mode == "read" else "-t|--to"
    if fmt is not None:
        if fmt not in FORMATS:
            raise ModelError(f"format '{fmt}' is not supported (use {', '.join(FORMATS)})")
        if FORMATS[fmt][mode] is None:
            raise ModelError(f"format '{fmt}' cannot be {'read' if mode == 'read' else 'written'}")
        return fmt
    ext = _extension(file)
    found = [name for name, spec in FORMATS.items() if spec["extension"] == ext and spec[mode] is not None]
    if len(found) == 1:
        return found[0]
    if not found:
        raise ModelError(f"no format {'reads' if mode == 'read' else 'writes'} '{ext or file}' files (use {option} FORMAT)")
    raise ModelError(f"'{ext}' is the extension of formats {', '.join(found)} (use {option} FORMAT)")

def main(argv:list[str]|None=None) -> int:
    """Command line entry point

    Arguments
    ---------
    - `argv`: command line arguments (default `sys.argv[1:]`)

    Returns
    -------
    - `int`: exit code (0 on success)
    """
    parser = argparse.ArgumentParser(prog="arras-convert",
        description="Convert a model file from one format to another",
        epilog="See https://arras-energy.github.io/converters/converters/arras.html for the formats.")
    parser.add_argument("-i","--input",required=True,help="input file (or URL of a GLM or JSON file)")
    parser.add_argument("-o","--output",required=True,help="output file")
    parser.add_argument("-f","--from",dest="from_format",metavar="FORMAT",help="input format (required when the input extension is that of more than one format)")
    parser.add_argument("-t","--to",dest="to_format",metavar="FORMAT",help="output format (required when the output extension is that of more than one format)")
    parser.add_argument("-v","--verbose",action="store_true",help="print notes on data that was not converted")
    parser.add_argument("-d","--debug",action="store_true",help="enable debug logging and traceback on exceptions")
    parser.add_argument("-w","--warning",action="store_true",help="enable warning messages from python")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.DEBUG if args.debug else logging.WARNING)
    if not args.warning:
        warnings.simplefilter("ignore")

    try:
        from arras.model import Model # pylint: disable=import-outside-toplevel
        import converters.arras as ca # pylint: disable=import-outside-toplevel
        source = choose_format(args.input, args.from_format, "read")
        target = choose_format(args.output, args.to_format, "write")
        _logger.debug("converting %s (%s) to %s (%s)", args.input, source, args.output, target)
        model = Model()
        notes = ca.read(model, args.input, source)
        if args.verbose:
            for note in notes or []:
                print(f"NOTE [arras-convert]: {note}", file=sys.stderr)
        ca.write(model, args.output, target)
        return 0
    except Exception as err: # pylint: disable=broad-exception-caught
        if args.debug:
            raise
        print(f"ERROR [arras-convert]: {err}", file=sys.stderr)
        return 1

if __name__ == "__main__":
    sys.exit(main())
