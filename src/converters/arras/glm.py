# pylint: disable=too-many-lines,line-too-long
"""GLM import and export for `arras.model.Model`

`read(model, source)` reads GLM into a model, as `gridlabd` loads it in
`source/load.cpp`; `write(model, file)` writes a model as GLM that `read()`
reads back into the same objects, ids, and values.

Syntax
------

    from arras.model import Model
    import converters.arras.glm as glm
    m = Model()
    glm.read(m, "IEEE-13.glm")     # GLM file, URL of a GLM file, or GLM text
    text = glm.write(m, "out.glm") # returns the GLM text; file is optional

Description
-----------

The code was copied from `arras.model.Model` (`read_glm()`, `write_glm()`
and their helpers, `arras-energy/arras` 26.0.0) with the methods turned into
functions of a model. `read()` is expected to satisfy the same contract as
`Model.read_glm()`:

1. Macros (`#include`, `#define`, `#set`, `#if`, `#ifdef`, `#for`, ...) are
   run and comments removed before the directives are read.
2. `clock`, `module`, `class`, `object`, `global`, `modify`, `schedule`, and
   `filter` directives change the model; any other directive raises
   `arras.model.ModelError` naming the file and line.
3. Every object reference (`parent`, `object` properties) names an object
   of the model when `read()` returns.
4. GLM that the `gridlabd` loader accepts and `arras` objects cannot hold
   is read as follows (arras-energy/converters#14):
   - `object CLASS: {...}`, a colon with no id, is an object with the
     next free id, as `GldLoader::object_name_id()` reads it as anonymous.
   - An object name with whitespace, such as `name TLC 1/0 AA triplex;`,
     which `arras` object names cannot contain, is read with each run of
     whitespace replaced by `_` (`TLC_1/0_AA_triplex`), in `name`, in the
     values of `object` properties (`parent`, `from`, `conductor_1`, ...);
     the names changed are logged as a warning.
     Two names that become the same raise `arras.model.ModelError`.
   - A reference `CLASS:ID` names the object read with id `ID`, even when
     that object has a name, as `GldLoader::resolve_object()` looks the id
     up in the load index before the object names; the class is not
     checked, as in gridlabd.
   - An object whose `CLASS:ID` id is already used gets the next free id,
     with a warning, and takes the id in the load index, so references by
     `CLASS:ID` name the later object, as `GldLoader::load_set_index()`
     does.
   - An integer property given a decimal with no fraction, such as
     `neutral_strands 16.0;`, is read as the integer (`16`), as
     `convert_to_int16()` reads it with `sscanf("%hd")`. A decimal with a
     fraction still raises `arras.model.ModelError` (gridlabd drops the
     fraction).

`write()` writes the clock, the `PUBLIC` globals that differ from their
defaults (except `arras.model.NOSAVE_GLOBALS`), modules and their globals,
runtime classes and the extended properties of module classes, schedules,
filters, and objects with their ids, in that order.

What is not promised
--------------------

- The reader builds objects with the `Model` builder API (`new_object()`,
  `validate()`, `check_references()`, `insert_object()`, `object_ids()`,
  `use_class()`, `get_object()`, `get_value()`, `property_type()`, and
  the `processes` list; arras decision 6.21, arras-energy/arras#136), so
  it needs an `arras` that has it.
- Macros that run commands (`#exec`, `#system`, `#start`, `#include
  (COMMAND)`) run them, as gridlabd does: read only trusted GLM.

Examples
--------

    >>> from arras.oclass import Class
    >>> from arras.model import Model
    >>> import converters.arras.glm as glm
    >>> Class.reset()
    >>> m = Model()
    >>> glm.read(m, '''
    ... class meter {
    ...     double power[kW];
    ... }
    ... object meter {
    ...     name "m1";
    ...     power 1.5 MW;
    ... }
    ... ''')
    >>> m.get_property("m1", "power")
    '1500.0 kW'
    >>> glm.write(m).splitlines()[-4:]
    ['object meter:0 {', '\\tname "m1";', '\\tpower "1500.0 kW";', '}']

References
----------

- `arras-energy/arras` `src/arras/model.py` (`Model.read_glm()`, `Model.write_glm()`)
- `arras-energy/gridlabd` `source/load.cpp`, `source/object.cpp` (`saveglm()`)
"""

import os
import re
import bisect
import time
import logging
import datetime
import subprocess
import urllib.parse

import arras.folders
import arras.urls
from arras.globals import Globals, GlobalsError, TS_NEVER
from arras.oclass import Class, ClassError, PROPERTY_TYPES
from arras.model import Model, ModelError, READONLY, NOSAVE_GLOBALS, MAXINCLUDE

_logger = logging.getLogger(__file__)

_NAME = re.compile(r"[A-Za-z_][\w.:]*")

_default_globals: dict[str,str|None]|None = None # pylint: disable=invalid-name

def read(model:Model, source:str) -> None:
    """Read GLM into a model

    Arguments
    ---------
    - `model`: the model to read into (`arras.model.Model`)
    - `source`: GLM file name, URL of a GLM file (`arras.urls.is_url()`),
      or GLM text (any other string that contains a newline or `{` is
      read as text)

    Exceptions
    ----------
    - `arras.model.ModelError`: the file cannot be read, or the GLM is not
      valid or not supported (the message names the file and line)
    """
    _Reader(model).read(source)

def write(model:Model, file:str|None=None) -> str:
    """Write a model as GLM

    Arguments
    ---------
    - `model`: the model to write (`arras.model.Model`)
    - `file`: file name (default: only return the text)

    Returns
    -------
    - `str`: the GLM text
    """
    out = ["// generated by converters.arras.glm\n"]
    out.append(_glm_clock_text(model))
    out.append(_glm_globals_text(model))
    for name, info in model.modules.items():
        items = [f"\t{key[len(name)+2:]} {_quote(model.globals.get(key))};\n"
            for key in model.globals if key.startswith(f"{name}::") and model.globals.get(key) is not None]
        head = f"module {name}" + (f" @ {_quote(info['url'])}" if info.get("url") else "")
        out.append(f"{head} {{\n{''.join(items)}}}\n" if items else f"{head};\n")
    for oclass in sorted(model.classes.values(), key=lambda oclass: oclass.id):
        out.append(_class_glm(oclass))
    for name, text in model.schedules.items():
        body = "".join(f"\t{line}\n" for line in text.split("\n"))
        out.append(f"schedule {name} {{\n{body}}}\n")
    for name, spec in model.filters.items():
        out.append(f"filter {spec if isinstance(spec, str) else _filter_text(name, spec)};\n")
    for name, obj in model.objects.items():
        out.append(_object_glm(name, obj))
    text = "".join(out)
    if file is not None:
        with open(file, "w", encoding="utf-8") as fh:
            fh.write(text)
    return text

def _global_text(model:Model, name:str) -> str|None:
    """GLM text of a global; timestamps are written in UTC so that any
    `timezone_locale` reads them back to the same time"""
    var = model.globals.find(name)
    if var is not None and var.ptype == "timestamp" and 0 < var.value < TS_NEVER:
        return datetime.datetime.fromtimestamp(var.value, datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    return model.globals.get(name)

def _glm_clock_text(model:Model) -> str:
    lines = [f"\t{key} {_quote(_global_text(model, name))};\n"
        for key, name in (("timezone","timezone_locale"), ("starttime","starttime"), ("stoptime","stoptime"))]
    return "clock {\n" + "".join(lines) + "}\n"

def _glm_globals_text(model:Model) -> str:
    global _default_globals # pylint: disable=global-statement
    if _default_globals is None:
        fresh = Globals()
        _default_globals = {name: fresh.get(name) for name in fresh}
    defaults = _default_globals
    lines = []
    for name in model.globals:
        if "::" in name or name in ("timezone_locale", "starttime", "stoptime", "clock"):
            continue
        var = model.globals.find(name)
        if var is None or var.name != name or var.access != "PUBLIC" or name in NOSAVE_GLOBALS:
            continue
        value = _global_text(model, name)
        if name not in defaults:
            lines.append(f"#define {name}={value}\n")
        elif value != defaults[name]:
            lines.append(f"#set {name}={value}\n")
    return "".join(lines)

def _object_glm(name:str, obj) -> str:
    oclass = obj.oclass
    cname = f"{oclass.module}.{oclass.name}" if oclass.module else oclass.name
    lines = [f"object {cname}:{obj['id']} {{\n"]
    if name != f"{oclass.name}:{obj['id']}":
        lines.append(f"\tname {_quote(name)};\n")
    for key, value in obj.items():
        if key not in ("id", "class"):
            lines.append(f"\t{key} {_quote(value)};\n")
    lines.append("}\n")
    return "".join(lines)

class _Scanner:
    """Character scanner for preprocessed GLM text"""

    def __init__(self, text:str, lines:list[tuple[str,int]]):
        self.text = text
        self.pos = 0
        self.lines = lines
        self.starts = [0]
        for match in re.finditer("\n", text):
            self.starts.append(match.end())

    def where(self, pos:int|None=None) -> str:
        """`file(line)` of a position"""
        index = bisect.bisect_right(self.starts, self.pos if pos is None else pos) - 1
        if 0 <= index < len(self.lines):
            name, line = self.lines[index]
            return f"{name}({line})"
        return "(end)" # pragma: no cover

    def error(self, message:str, pos:int|None=None) -> ModelError:
        """A `ModelError` naming the file and line"""
        return ModelError(f"{self.where(pos)}: {message}")

    def skip(self) -> bool:
        """Skip whitespace; returns `False` at the end of the text"""
        while self.pos < len(self.text) and self.text[self.pos].isspace():
            self.pos += 1
        return self.pos < len(self.text)

    def peek(self, text:str) -> bool:
        """Check whether the next non-blank text starts with `text`"""
        self.skip()
        return self.text.startswith(text, self.pos)

    def literal(self, text:str) -> bool:
        """Consume `text` if it comes next"""
        if self.peek(text):
            self.pos += len(text)
            return True
        return False

    def expect(self, text:str, what:str) -> None:
        """Consume `text` or raise `ModelError`"""
        if not self.literal(text):
            raise self.error(f"expected '{text}' {what}")

    def word(self, pattern:re.Pattern=_NAME) -> str|None:
        """Consume a word matching `pattern`"""
        self.skip()
        match = pattern.match(self.text, self.pos)
        if match is None:
            return None
        self.pos = match.end()
        return match.group(0)

    def token(self) -> str:
        """Consume text up to whitespace, `{`, `}`, or `;`"""
        self.skip()
        start = self.pos
        while self.pos < len(self.text) and not self.text[self.pos].isspace() and self.text[self.pos] not in "{};":
            self.pos += 1
        return self.text[start:self.pos]

    def quoted(self) -> str:
        """Consume a `"..."` string (a backslash keeps the next character);
        returns the text inside"""
        self.expect('"', "to open string")
        chars = []
        while self.pos < len(self.text):
            char = self.text[self.pos]
            self.pos += 1
            if char == "\\" and self.pos < len(self.text):
                chars.append(self.text[self.pos])
                self.pos += 1
            elif char == '"':
                return "".join(chars)
            elif char == "\n":
                break
            else:
                chars.append(char)
        raise self.error("missing '\"' to close string")

    def block(self) -> str:
        """Consume a `{...}` block with nested braces; returns the text inside"""
        self.expect("{", "to open block")
        start, depth = self.pos, 1
        while self.pos < len(self.text):
            char = self.text[self.pos]
            if char == "{":
                depth += 1
            elif char == "}":
                depth -= 1
                if depth == 0:
                    self.pos += 1
                    return self.text[start:self.pos-1]
            self.pos += 1
        raise self.error("missing '}' to close block", start)

    def statement(self) -> str:
        """Consume raw text up to `;` (quotes and braces respected) and the `;`"""
        self.skip()
        start, depth, quote = self.pos, 0, False
        while self.pos < len(self.text):
            char = self.text[self.pos]
            if char == "\\" and quote:
                self.pos += 1
            elif char == '"':
                quote = not quote
            elif not quote and char == "{":
                depth += 1
            elif not quote and char == "}":
                depth -= 1
            elif not quote and depth == 0 and char == ";":
                self.pos += 1
                return self.text[start:self.pos-1].strip()
            self.pos += 1
        raise self.error("missing ';'", start)

    def value(self) -> str:
        """Consume a property value and its `;` (gridlabd `value()`)

        A value is a `\"\"\"...\"\"\"` multi-line string, a `{...}` structured
        value, or text up to `;` in which double quotes are removed and a
        backslash keeps the next character.
        """
        self.skip()
        start = self.pos
        if self.text.startswith('"""', self.pos):
            end = self.text.find('"""', self.pos+3)
            if end < 0:
                raise self.error("unterminated multi-line value ('\"\"\"' not found)")
            raw = self.text[self.pos+3:end]
            self.pos = end + 3
            result = re.sub(r"\\(.)", lambda m: {"n":"\n","t":"\t","r":"\r"}.get(m.group(1), m.group(1)), raw)
        elif self.text.startswith("{", self.pos):
            result = "{" + self.block() + "}"
        else:
            chars, quote = [], False
            while self.pos < len(self.text):
                char = self.text[self.pos]
                if char == "\\" and self.pos + 1 < len(self.text):
                    self.pos += 1
                    chars.append(self.text[self.pos])
                elif char == '"':
                    quote = not quote
                elif char == ";" and not quote:
                    break
                elif char == "\n":
                    raise self.error("missing ';' at end of value", start)
                else:
                    chars.append(char)
                self.pos += 1
            result = "".join(chars).strip()
        if not self.literal(";"):
            raise self.error("missing ';' at end of value", start)
        return result

class _ObjectSpec: # pylint: disable=too-few-public-methods
    """Parsed GLM `object` block"""

    def __init__(self, oclass:Class, first:int|None, count:int, explicit:bool, where:str):
        self.oclass = oclass
        self.first = first
        self.count = count
        self.explicit = explicit
        self.where = where
        self.props: list[tuple[str,str,str]] = []
        self.children: list["_ObjectSpec"] = []


class _Reader: # pylint: disable=too-few-public-methods
    """GLM reader of one model (the GLM methods of `arras.model.Model`)"""

    def __init__(self, model:Model):
        self.model = model
        self.renamed: dict[str,str] = {}
        """Object names changed by `_name()`: {arras name: GLM name}"""
        self.reassigned: list[str] = []
        """Where an object with a used id got the next free id"""
        self.index: dict[int,str] = {}
        """The load index: {GLM id: object name} of the objects read with
        an id (gridlabd `GldLoader::load_set_index()`)"""

    def _name(self, name:str, where:str) -> str:
        """An object name or reference with each run of whitespace replaced
        by `_` (contract item 4)"""
        if not re.search(r"\s", name):
            return name
        result = re.sub(r"\s+", "_", name.strip())
        if self.renamed.setdefault(result, name) != name:
            raise ModelError(f"{where}: object names '{self.renamed[result]}' and '{name}' both read as '{result}'")
        return result

    def read(self, source:str) -> None:
        """Read GLM text, a GLM file, or the URL of a GLM file"""
        if arras.urls.is_url(source):
            filename = source.strip()
            text = _fetch(filename, filename)
        elif "\n" in source or "{" in source:
            text, filename = source, "(text)"
        else:
            filename = source
            text = self._read_file(source)
        lines = self._preprocess(text, filename, 0, [])
        scanner = _Scanner("\n".join(x for x, _, _ in lines), [(f, n) for _, f, n in lines])
        while scanner.skip():
            self._directive(scanner)
        self._resolve()
        if self.renamed:
            _logger.warning("%s: %d object names with whitespace read with '_' in its place: %s", filename,
                len(self.renamed), ", ".join(f"'{old}' as '{new}'" for new, old in sorted(self.renamed.items())))
        if self.reassigned:
            _logger.warning("%s: %d objects with an id already used got the next free id: %s", filename,
                len(self.reassigned), ", ".join(self.reassigned))

    @staticmethod
    def _read_file(filename:str) -> str:
        try:
            with open(filename, "r", encoding="utf-8") as fh:
                return fh.read()
        except OSError as err:
            raise ModelError(f"unable to read '{filename}' ({err})") from err

    def _preprocess(self, text:str, filename:str, depth:int, stack:list, first:int=1) -> list[tuple[str,str,int]]:
        """Remove comments, run macros, and expand `${...}`; returns
        `(line, file, number)` for each output line; `first` is the number
        of the first line of `text`"""
        # pylint: disable=too-many-branches,too-many-statements,too-many-locals,too-many-arguments,too-many-positional-arguments
        result = []
        multiline = False
        start = len(stack)
        loop: tuple[str,str,int,list[str]]|None = None
        for number, line in enumerate(text.split("\n"), first):
            line = line.rstrip("\r")
            where = f"{filename}({number})"
            if loop is not None:
                if not line.strip().startswith("#done"):
                    if re.match(r"\s*#for\b", line):
                        raise ModelError(f"{where}: nested #for macros are not supported")
                    loop[3].append(line)
                    continue
                result.extend(self._for(loop, filename, depth, stack))
                result.append(("", filename, number))
                loop = None
                continue
            active = all(stack)
            if multiline:
                multiline = line.count('"""') % 2 == 0
                result.append((line if active else "", filename, number))
                continue
            line = _uncomment(line)
            stripped = line.strip()
            if stripped.startswith("#"):
                match = re.match(r"#(\w+)\s*(.*)$", stripped)
                macro, arg = (match.group(1), match.group(2).strip()) if match else ("", "")
                if macro in ("ifdef", "ifndef"):
                    stack.append(self._isdefined(arg) == (macro == "ifdef"))
                elif macro in ("if", "ifexist", "ifmissing"):
                    stack.append(active and self._condition(macro, self._expand(arg, where), filename, where))
                elif macro == "else":
                    if len(stack) <= start:
                        raise ModelError(f"{where}: #else without #if, #ifdef, #ifndef, #ifexist, or #ifmissing")
                    if arg:
                        raise ModelError(f"{where}: #else macro should not contain any terms")
                    stack[-1] = not stack[-1]
                elif macro == "endif":
                    if len(stack) <= start:
                        raise ModelError(f"{where}: #endif without #if, #ifdef, #ifndef, #ifexist, or #ifmissing")
                    stack.pop()
                elif active:
                    arg = self._expand(arg, where)
                    if macro == "for":
                        match = re.match(r"(\S+)\s+in[\s\"]+([^\n\"]*)", arg.strip('"'))
                        if not match:
                            raise ModelError(f"{where}: #for macro is not formatted as '#for VAR in LIST'")
                        loop = (match.group(1), match.group(2), number, [])
                    elif macro == "insert":
                        match = re.match(r"([^(]+)\(([^)]*)\)", arg)
                        if not match:
                            raise ModelError(f"{where}: #insert macro is not formatted as '#insert NAME(VAR=VALUE,...)'")
                        result.extend(self._include(f'using({match.group(2)}) "{match.group(1).strip()}.glm"', filename, depth, where, stack))
                        continue
                    elif macro == "include":
                        result.extend(self._include(arg, filename, depth, where, stack))
                        continue
                    else:
                        self._macro(macro, arg, where)
                result.append(("", filename, number))
                continue
            if active:
                if line.count('"""') % 2 == 1:
                    multiline = True
                result.append((self._expand(line, where), filename, number))
            else:
                result.append(("", filename, number))
        if loop is not None:
            raise ModelError(f"{filename}({loop[2]}): #for without #done")
        if len(stack) > start:
            raise ModelError(f"{filename}: missing #endif")
        return result

    def _for(self, loop:tuple[str,str,int,list[str]], filename:str, depth:int, stack:list) -> list:
        """Replay the body of a `#for` loop once for each value in its list"""
        var, values, number, body = loop
        result = []
        for value in values.split():
            try:
                if self.model.globals.isdefined(var):
                    self.model.globals.set(var, value)
                else:
                    self.model.globals.create(var, value, ptype="char1024")
            except GlobalsError as err:
                raise ModelError(f"{filename}({number}): {err}") from err
            result.extend(self._preprocess("\n".join(body), filename, depth, stack, number+1))
        return result

    def _isdefined(self, name:str) -> bool:
        """Test a name for `#ifdef` and `#ifndef`: a global variable or an
        environment variable"""
        return self.model.globals.isdefined(name) or (bool(name) and name in os.environ)

    def _condition(self, macro:str, arg:str, filename:str, where:str) -> bool:
        """Evaluate the condition of `#if`, `#ifexist`, or `#ifmissing`"""
        if macro in ("ifexist", "ifmissing"):
            if not arg:
                raise ModelError(f"{where}: #{macro} macro missing term")
            name = re.match(r'"([^"\n]*)', arg).group(1) if arg.startswith('"') else arg
            return (self._find_file(name, filename) is not None) == (macro == "ifexist")
        match = re.match(r'(?:"([^"]+)"|([^!<>=\s]+))\s*([!<>=inot_]{1,7})\s*(?:"([^"]+)"|(\S+))', arg)
        if not match:
            raise ModelError(f"{where}: #if macro statement syntax error")
        left = match.group(1) if match.group(1) is not None else match.group(2)
        op = match.group(3)
        right = match.group(4) if match.group(4) is not None else match.group(5)
        value = left if self.model.globals.getvalue("literal_if") else self.model.globals.get(left)
        if value is None:
            if not self.model.globals.getvalue("relax_undefined_if"):
                raise ModelError(f"{where}: {left} is not defined")
            value = ""
        tests = {
            "<": lambda a, b: a < b,
            ">": lambda a, b: a > b,
            ">=": lambda a, b: a >= b,
            "<=": lambda a, b: a <= b,
            "==": lambda a, b: a == b,
            "!=": lambda a, b: a != b,
            "in": lambda a, b: b in a,
            "not_in": lambda a, b: b not in a,
        }
        if op not in tests:
            raise ModelError(f"{where}: operator {op} is not recognized")
        return tests[op](value, right)

    def _expand(self, text:str, where:str) -> str:
        if "${" not in text:
            return text
        try:
            return self.model.globals.expand(text)
        except GlobalsError as err:
            raise ModelError(f"{where}: {err}") from err

    @staticmethod
    def _find_file(name:str, filename:str) -> str|None:
        """Find a file in the folder of `filename` and the include folders"""
        if os.path.isabs(name):
            return name if os.path.exists(name) else None
        search = ["" if filename.startswith("(") or "://" in filename else os.path.dirname(filename)]
        path = arras.folders.search_path()
        search += path[:1] + [arras.folders.userdir("include")] + path[1:]
        for folder in search:
            path = os.path.join(folder, name)
            if os.path.exists(path):
                return path
        return None

    def _include(self, arg:str, filename:str, depth:int, where:str, stack:list) -> list:
        # pylint: disable=too-many-arguments,too-many-positional-arguments,too-many-locals,too-many-branches
        term = arg.strip()
        match = re.match(r"using\(([^)]*)\)\s*(.*)$", term)
        if match:
            for token in match.group(1).split(","):
                assign = re.match(r"([^=]+)=(.+)$", token)
                if not assign:
                    raise ModelError(f"{where}: unable to set global {token}")
                try:
                    self.model.globals.push(assign.group(1), assign.group(2))
                except GlobalsError as err:
                    raise ModelError(f"{where}: {err}") from err
            term = match.group(2).strip()
        if depth >= MAXINCLUDE:
            raise ModelError(f"{where}: #include nesting is too deep")
        if len(term) >= 2 and term[0] + term[-1] == "[]":
            return self._preprocess(_fetch(term[1:-1], where), term[1:-1], depth+1, stack)
        if len(term) >= 2 and term[0] + term[-1] == "()":
            command = term[1:-1]
            done = subprocess.run(command, shell=True, capture_output=True, text=True, check=False)
            if done.stderr:
                _logger.error("%s: %s", where, done.stderr.strip())
            return self._preprocess(done.stdout, f"({command})", depth+1, stack)
        name = term
        system = len(name) >= 2 and name[0] + name[-1] == "<>"
        if len(name) >= 2 and name[0] + name[-1] in ('""', "<>"):
            name = name[1:-1]
        if arras.urls.is_url(name):
            return self._preprocess(_fetch(name, where), name.strip(), depth+1, stack)
        failed = None
        if arras.urls.is_url(filename) and not system and not os.path.isabs(name):
            # the folder of the including file comes first, as for files
            url = urllib.parse.urljoin(filename, name)
            try:
                return self._preprocess(_fetch(url, where), url, depth+1, stack)
            except ModelError as err:
                failed = err
        path = self._find_file(name, filename)
        if path is None or not os.path.isfile(path):
            if failed is not None:
                raise ModelError(f"{where}: #include file '{name}' is not found ({failed})")
            raise ModelError(f"{where}: #include file '{name}' is not found")
        return self._preprocess(self._read_file(path), path, depth+1, stack)

    def _macro(self, macro:str, arg:str, where:str) -> None:
        # pylint: disable=too-many-branches,too-many-statements
        try:
            if macro in ("set", "define"):
                match = re.match(r"([^\s=]+)\s*=\s*(.*)$", arg)
                if not match:
                    raise ModelError(f"{where}: #{macro} {arg} is not formatted as NAME=VALUE")
                name, value = match.group(1), match.group(2).strip()
                if len(value) >= 2 and value[0] == value[-1] == '"':
                    value = value[1:-1]
                if not self.model.globals.isdefined(name) and (macro == "define" or "::" in name):
                    self.model.globals.create(name, value, ptype="char1024")
                else:
                    self.model.globals.set(name, value)
            elif macro in ("print", "warning", "debug", "verbose"):
                getattr(_logger, {"print":"info","verbose":"info"}.get(macro, macro))("%s: %s", where, arg)
            elif macro == "error":
                raise ModelError(f"{where}: #error {arg}")
            elif macro == "setenv":
                name, equals, value = arg.partition("=")
                if not name or not equals:
                    raise ModelError(f"{where}: #setenv {arg} is not formatted as NAME=VALUE")
                os.environ[name] = value
            elif macro in ("exec", "system"):
                if not arg:
                    raise ModelError(f"{where}: #{macro} missing system call")
                code = subprocess.run(arg, shell=True, check=False).returncode
                if code == 127 or (macro == "exec" and code != 0):
                    raise ModelError(f"{where}: #{macro} {arg} -- system('{arg}') failed with status {code}")
            elif macro == "start":
                if not arg:
                    raise ModelError(f"{where}: #start missing system call")
                self.model.processes.append(subprocess.Popen(arg, shell=True)) # pylint: disable=consider-using-with
            elif macro == "wait":
                while self.model.processes:
                    self.model.processes.pop(0).wait()
            elif macro == "sleep":
                match = re.match(r"[-+]?\d+", arg)
                msec = int(match.group(0)) if match else 0
                if msec > 0:
                    time.sleep(msec / 1000)
            elif macro == "version":
                if not self._version_check(arg):
                    raise ModelError(f"{where}: version '{self.model.globals.get('version')}' does not satisfy the version requirement '{arg}'")
            elif macro in ("wget", "curl"):
                match = re.match(r"(\S+)(?:\s+(.+))?$", arg)
                if not match:
                    raise ModelError(f"{where}: #{macro} missing url")
                url, file = match.group(1), match.group(2)
                if file is None:
                    file = url.rstrip().rsplit("/", 1)[-1] if "/" in url else ""
                    if not file:
                        raise ModelError(f"{where}: unable to extract basename of URL '{url}'")
                try:
                    arras.urls.download(url, file, overwrite=True)
                except arras.urls.UrlError as err:
                    raise ModelError(f"{where}: unable to save URL '{url}' as '{file}' ({err})") from err
            elif macro == "output":
                match = re.match(r'"([^"]+)"\s*(.*)$', arg)
                if not match:
                    raise ModelError(f"{where}: #output missing filename")
                if match.group(2):
                    raise ModelError(f"{where}: #output options '{match.group(2)}' are not supported")
                self.model.outputs.append(match.group(1))
            elif macro == "on_exit":
                match = re.match(r"([-+]?\d+)\s+(\S.*)$", arg)
                if not match:
                    raise ModelError(f"{where}: #on_exit syntax error")
                self.model.on_exit.append((int(match.group(1)), match.group(2)))
            elif macro == "meta":
                pass
            elif macro in ("binpath", "libpath", "incpath"):
                instead = {"binpath": "PATH", "libpath": "LDFLAGS", "incpath": "CXXFLAGS"}[macro]
                raise ModelError(f"{where}: #{macro} is no longer supported, use {instead} environment variable instead")
            elif macro == "done":
                raise ModelError(f"{where}: #done without #for")
            else:
                raise ModelError(f"{where}: macro '#{macro}' is not supported")
        except GlobalsError as err:
            raise ModelError(f"{where}: {err}") from err

    def _version_check(self, expression:str) -> bool:
        """Test the version against a `#version` expression (gridlabd
        `version_check()` in `source/version.cpp`)"""
        criteria, invert, ok, done = 0, False, False, False
        version = [int(self.model.globals.getvalue(f"version.{x}")) for x in ("major", "minor", "patch", "build")]
        options = {"-lt": (-1, False), "-le": (1, True), "-eq": (0, False),
            "-ge": (-1, True), "-gt": (1, False), "-ne": (0, True)}
        for item in expression.split():
            if item.startswith("-"):
                if item not in options:
                    raise ModelError(f"version_check(expression='{expression}'): expression '{item}' is invalid")
                criteria, invert = options[item]
                continue
            match = re.match(r"(\d+)\.(\d+)(?:\.(\d+))?", item)
            if match:
                patch = int(match.group(3)) if match.group(3) is not None else version[2]
                value1 = "%06u.%06u.%06u" % tuple(version[:3]) # pylint: disable=consider-using-f-string
                value2 = f"{int(match.group(1)):06d}.{int(match.group(2)):06d}.{patch:06d}"
            elif re.match(r"\d+", item):
                build = int(re.match(r"\d+", item).group(0))
                value1, value2 = f"{version[3]:06d}", f"{build:06d}"
            else:
                value1, value2 = str(self.model.globals.getvalue("version.branch")), item
            result = (value1 > value2) - (value1 < value2)
            ok |= (result == criteria) ^ invert
            done = True
        if not done:
            raise ModelError(f"version_check(expression='{expression}'): expression is invalid")
        return ok

    def _directive(self, scanner:_Scanner) -> None:
        if scanner.literal(";"):
            return
        start = scanner.pos
        word = scanner.word(re.compile(r"[A-Za-z_]\w*"))
        handlers = {
            "clock": self._glm_clock,
            "module": self._glm_module,
            "class": self._glm_class,
            "object": lambda s: self._instantiate(self._glm_object(s), None),
            "global": self._glm_global,
            "modify": self._glm_modify,
            "schedule": self._glm_schedule,
            "filter": self._glm_filter,
        }
        if word not in handlers:
            raise scanner.error(f"'{word or scanner.token()}' is not a supported GLM directive", start)
        handlers[word](scanner)

    def _glm_clock(self, scanner:_Scanner) -> None:
        scanner.expect("{", "after clock")
        while not scanner.literal("}"):
            pos = scanner.pos
            key = scanner.word()
            if key is None:
                raise scanner.error("expected clock property")
            value = scanner.value().strip("'\"")
            key = {"timezone": "timezone_locale", "tz": "timezone_locale"}.get(key, key)
            try:
                self.model.globals.set(key, value)
            except GlobalsError as err:
                raise scanner.error(f"clock {key}: {err}", pos) from err

    def _glm_module(self, scanner:_Scanner) -> None: # pylint: disable=too-many-branches
        name = scanner.word(re.compile(r"[A-Za-z_][\w]*(?:::[A-Za-z_]\w*)?"))
        if name is None:
            raise scanner.error("expected module name")
        url = None
        if scanner.literal("@"):
            pos = scanner.pos
            url = _unquote(scanner.token()) if not scanner.peek('"') else scanner.quoted()
            if not arras.urls.is_url(url[4:] if url.startswith("git+") else url):
                raise scanner.error(f"module {name}: expected a URL in double quotes after '@'", pos)
        try:
            self.model.load_module(name, url=url)
        except ModelError as err:
            raise scanner.error(str(err)) from err
        if scanner.literal(";"):
            return
        scanner.expect("{", f"to open module {name} block")
        while not scanner.literal("}"):
            pos = scanner.pos
            key = scanner.word()
            if key is None:
                raise scanner.error(f"expected module {name} property")
            value = scanner.value()
            try:
                if key in ("major", "minor"):
                    self.model.modules[name][key] = int(value)
                elif key == "class":
                    oclass = Class.find(value, module=name) or Class(value, module=name)
                    self.model.use_class(oclass)
                else:
                    gname = f"{name}::{key}"
                    if not self.model.globals.isdefined(gname):
                        self.model.globals.create(gname, value, ptype="char1024")
                    else:
                        self.model.globals.set(gname, value)
            except (ValueError, GlobalsError, ClassError) as err:
                raise scanner.error(f"module {name} {key}: {err}", pos) from err

    def _glm_class(self, scanner:_Scanner) -> None:
        pos = scanner.pos
        name = scanner.word()
        if name is None:
            raise scanner.error("expected class name")
        parent = inherit = None
        if scanner.literal(":"):
            inherit = scanner.word() or ""
            parent = scanner.word()
        try:
            oclass = Class.declare(name, parent, inherit or "public") if parent else Class.declare(name)
        except ClassError as err:
            raise scanner.error(str(err), pos) from err
        scanner.expect("{", f"to open class {name} block")
        while not scanner.literal("}"):
            pos = scanner.pos
            item = scanner.statement()
            try:
                self._class_item(oclass, item)
            except ClassError as err:
                raise scanner.error(f"class {name}: {err}", pos) from err
            except ModelError as err:
                raise scanner.error(str(err), pos) from err
        self.model.use_class(oclass)

    @staticmethod
    def _class_item(oclass:Class, item:str) -> None:
        match = re.fullmatch(r"parent\s+(\S+)", item)
        if match:
            oclass.set_parent(match.group(1))
            return
        match = re.fullmatch(r"(on_\w+)\s+(.*)", item, re.DOTALL)
        if match:
            oclass.set_event(match.group(1), _unquote(match.group(2).strip()))
            return
        match = re.fullmatch(r"(\w+)\s*(?:\{([^}]*)\})?\s*([A-Za-z_][\w.]*)(?:\[([^\]]+)\])?", item)
        if not match or match.group(1) not in PROPERTY_TYPES:
            raise ModelError(f"class {oclass.name}: '{item}' is not a supported class member")
        ptype, spec, pname, unit = match.groups()
        keywords = None
        if spec is not None:
            keywords = {}
            for part in (x.strip() for x in spec.split(",") if x.strip()):
                kmatch = re.fullmatch(r"(\w+)\s*=\s*([-+]?(?:0[xX][0-9a-fA-F]+|\d+))", part)
                if not kmatch:
                    raise ModelError(f"class {oclass.name}: keyword '{part}' is not formatted as NAME=VALUE")
                keywords[kmatch.group(1)] = int(kmatch.group(2), 0)
        oclass.add_property(pname, ptype, unit=unit, keywords=keywords)

    def _glm_object(self, scanner:_Scanner) -> _ObjectSpec:
        pos = scanner.pos
        spec = scanner.token()
        match = re.fullmatch(r"([A-Za-z_][\w.]*)(?::(?:(\d+)\.\.(\d+)|\.\.(\d+)|(\d+))?)?", spec)
        if not match:
            raise scanner.error(f"'{spec}' is not a valid object class and id", pos)
        try:
            oclass = self.model.find_class(match.group(1))
        except ModelError as err:
            raise scanner.error(str(err), pos) from err
        first, last, count, single = match.group(2, 3, 4, 5)
        if first is not None:
            result = _ObjectSpec(oclass, int(first), int(last) - int(first) + 1, True, scanner.where(pos))
        elif count is not None:
            result = _ObjectSpec(oclass, None, int(count), False, scanner.where(pos))
        else:
            result = _ObjectSpec(oclass, None if single is None else int(single), 1, single is not None, scanner.where(pos))
        scanner.expect("{", "to open object block")
        while not scanner.literal("}"):
            ppos = scanner.pos
            key = scanner.word(re.compile(r"[A-Za-z_][\w.:]*"))
            if key is None:
                raise scanner.error("expected property name or nested object")
            if key == "object":
                result.children.append(self._glm_object(scanner))
                scanner.literal(";")
                continue
            result.props.append((key, scanner.value(), scanner.where(ppos)))
        return result

    def _instantiate(self, spec:_ObjectSpec, parent:str|None) -> None: # pylint: disable=too-many-branches
        for index in range(spec.count):
            oid = None if spec.first is None else spec.first + index
            name = None
            for key, value, where in spec.props:
                if key == "name":
                    name = self._name(value, where)
            used = self.model.object_ids()
            glm_id = oid
            if oid in used and spec.count == 1:
                oid = None
            try:
                name, obj = self.model.new_object(spec.oclass, name, oid, {}, used, {})
            except ModelError as err:
                raise ModelError(f"{spec.where}: {err}") from err
            if glm_id is not None:
                if oid is None:
                    self.reassigned.append(f"{spec.oclass.name}:{glm_id} as '{name}' ({spec.where})")
                self.index[glm_id] = name
            if parent is not None:
                obj["parent"] = parent
            for key, value, where in spec.props:
                if key == "name":
                    continue
                if key == "root":
                    obj.pop("parent", None)
                    continue
                ptype = self.model.property_type(obj.oclass, key)
                if ptype == "object":
                    value = self._name(value, where)
                elif ptype in ("int16", "int32", "int64") and re.fullmatch(r"\s*[-+]?\d+\.0*\s*", value):
                    value = value.strip().split(".")[0]
                try:
                    if value == "inherit" and key != "parent":
                        value = self.model.get_value(self.model.get_object(obj.get("parent")), key) if obj.get("parent") else None
                        if value is None:
                            raise ModelError(f"cannot inherit {key}, the parent is not set or has no value")
                    elif value.startswith("@") and re.fullmatch(r"@[A-Za-z_][\w.:]*", value) and self.model.property_type(obj.oclass, key) != "object":
                        value = self.model.get_value(self.model.get_object(value[1:]), key)
                    key, text = self.model.validate(obj, key, value)
                    if key in obj and self.model.property_type(obj.oclass, key) == "method":
                        text = f"{obj[key]},{text}"
                    obj[key] = text
                except ModelError as err:
                    raise ModelError(f"{where}: {err}") from err
            self.model.insert_object(name, obj)
            for child in spec.children:
                self._instantiate(child, name)

    def _glm_global(self, scanner:_Scanner) -> None:
        pos = scanner.pos
        item = scanner.statement()
        match = re.fullmatch(r"(\w+)\s+([\w.:]+)(?:\[([^\]]+)\])?\s+(.*)", item, re.DOTALL)
        if not match or match.group(1) not in PROPERTY_TYPES:
            raise scanner.error(f"global '{item}' is not formatted as TYPE NAME[UNIT] VALUE", pos)
        ptype, name, unit, value = match.groups()
        value = _unquote(value.strip())
        try:
            if self.model.globals.isdefined(name):
                self.model.globals.set(name, value)
            else:
                self.model.globals.create(name, value, ptype=ptype, unit=unit)
        except GlobalsError as err:
            raise scanner.error(f"global {name}: {err}", pos) from err

    def _glm_modify(self, scanner:_Scanner) -> None:
        pos = scanner.pos
        target = scanner.token()
        value = scanner.value()
        for index in [i for i, c in enumerate(target) if c == "."][::-1]:
            name, key = target[:index], target[index+1:]
            if name in self.model.objects:
                break
        else:
            raise scanner.error(f"modify target '{target}' does not name an object property", pos)
        try:
            obj = self.model.objects[name]
            key, text = self.model.validate(obj, key, value)
            if key in READONLY: # pragma: no cover
                raise ModelError(f"{name}.{key} cannot be modified")
            obj[key] = text
        except ModelError as err:
            raise scanner.error(str(err), pos) from err

    def _glm_schedule(self, scanner:_Scanner) -> None:
        name = scanner.word()
        if name is None:
            raise scanner.error("expected schedule name")
        self.model.schedules[name] = _dedent(scanner.block())

    def _glm_filter(self, scanner:_Scanner) -> None:
        pos = scanner.pos
        text = scanner.statement()
        match = re.match(r"([A-Za-z_]\w*)\s*\(", text)
        if not match:
            raise scanner.error(f"filter '{text}' is not formatted as NAME(...) = ...", pos)
        self.model.filters[match.group(1)] = text

    def _resolve(self) -> None:
        if self.index:
            for obj in self.model.objects.values():
                for key, value in list(obj.items()):
                    match = re.fullmatch(r"[A-Za-z_][\w.]*:(\d+)", value) if isinstance(value, str) else None
                    if match and int(match.group(1)) in self.index and self.model.property_type(obj.oclass, key) == "object":
                        obj[key] = self.index[int(match.group(1))]
        known = set(self.model.objects)
        for name, obj in self.model.objects.items():
            self.model.check_references(name, obj, known, {})

def _fetch(url:str, where:str) -> str:
    """Download the text at `url` (GLM read from a URL, `#include [URL]`,
    `#include "URL"`)"""
    try:
        return arras.urls.fetch_text(url)
    except arras.urls.UrlError as err:
        raise ModelError(f"{where}: unable to download '{url}' ({err})") from err

def _uncomment(line:str) -> str:
    """Remove a `//` comment that is not inside double quotes; in a macro
    line (starting with `#`), only a `//` after whitespace starts a comment,
    as in gridlabd's `buffer_read_alt()`, so that URLs are kept"""
    if "//" not in line:
        return line
    macro = line.lstrip().startswith("#")
    quote = False
    for index, char in enumerate(line):
        if char == '"' and (index == 0 or line[index-1] != "\\"):
            quote = not quote
        elif not quote and line.startswith("//", index) and (not macro or line[index-1].isspace()):
            return line[:index]
    return line

def _unquote(text:str) -> str:
    if len(text) >= 2 and text[0] == text[-1] == '"':
        return re.sub(r"\\(.)", r"\1", text[1:-1])
    return text

def _quote(value:str|None) -> str:
    """GLM text of a value"""
    value = "" if value is None else value
    if "\n" in value:
        return '"""' + value.replace("\\", "\\\\").replace('"', '\\"') + '"""'
    if value.startswith("{") and value.endswith("}"):
        return value
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'

def _dedent(text:str) -> str:
    lines = [line.rstrip() for line in text.strip("\n").split("\n")]
    indent = min((len(x) - len(x.lstrip()) for x in lines if x.strip()), default=0)
    return "\n".join(line[indent:] for line in lines).strip("\n")

def _class_glm(oclass:Class) -> str:
    """GLM `class` block of a runtime class, or of the extended properties of
    a module class (empty when a module class has none)"""
    props = [prop for prop in oclass.properties() if oclass.module is None or prop.is_extended]
    if oclass.module is not None and not props:
        return ""
    head = f"class {oclass.name}"
    if oclass.module is None and oclass.parent is not None:
        head += f" : {oclass.inherit or 'public'} {oclass.parent.name}"
    lines = [head + " {\n"]
    for prop in props:
        if prop.keywords:
            keys = ", ".join(f"{key}={value}" for key, value in prop.keywords.items())
            lines.append(f"\t{prop.ptype} {{{keys}}} {prop.name};\n")
        elif prop.unit is not None:
            lines.append(f"\t{prop.ptype} {prop.name}[{prop.unit}];\n")
        else:
            lines.append(f"\t{prop.ptype} {prop.name};\n")
    for event, script in oclass.events.items():
        lines.append(f"\ton_{event} {_quote(script)};\n")
    lines.append("}\n")
    return "".join(lines)

def _filter_text(name:str, spec:dict) -> str:
    """GLM text of a filter from gridlabd JSON (as `converters/json2glm.py` writes it)"""
    domain = spec["domain"]
    options = "".join(f",{key}={spec[key]}" for key in ("minimum", "maximum", "resolution") if key in spec)
    def poly(coefs):
        terms = []
        for n, coef in enumerate(coefs):
            if n == 0:
                terms.append(f"{coef:g}")
            elif n == 1:
                terms.append(f"{coef:+g}{domain}")
            else:
                terms.append(f"{coef:+g}{domain}^{n}")
        return "".join(terms)
    return f"{name}({domain},{spec['timestep']},{spec['timeskew']}{options}) = ({poly(spec['numerator'])}) / ({poly(spec['denominator'])})"
