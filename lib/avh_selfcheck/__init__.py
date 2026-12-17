# -*- coding: utf-8 -*-
"""
Check AVH: does every AVH button still work in this Revit and pyRevit?

Run after a pyRevit or Revit update, or on a colleague's machine when a
button misbehaves. It answers the three questions the desktop tests
cannot, because they run on CPython 3 against a mocked Revit:

1. **Loaded.** Did pyRevit's startup accept the button and turn it into
   a command? A button pyRevit rejected (a non-ASCII script.py, a broken
   icon) is simply missing from the ribbon, with nothing in any log the
   user would read.
2. **Compiles.** Does every script.py and every lib module still parse
   under the IronPython this pyRevit ships? Nothing is executed.
3. **Revit API.** Does every `DB.Name` / `UI.Name` the code refers to
   exist in this Revit's API? A class Autodesk removed shows up here
   before someone clicks the button that needs it.

Lib packages (`avh_*`) are also imported, which runs their top-level
definitions but nothing else.

## What it does not do

It never clicks a button and never touches the model. A button can pass
every check and still have a logic bug; that is what the desktop test
suites are for. "OK" here means "the environment has not broken it".

## API names are a warning, not a failure

Some code refers to a newer API inside a `try` and falls back on older
Revit versions. Such a name is reported as absent without the button
being broken, so the result is CHECK, not FAIL: worth a look, not proof.

Everything here is plain Python so it can be tested outside Revit. The
Revit and pyRevit specific calls are passed in by the pushbutton.
"""

import io
import os
import tokenize

from avh_schedules.compat import to_text

OK = u"OK"
CHECK = u"CHECK"
FAIL = u"FAIL"

BUTTON_SUFFIX = u".pushbutton"
SKIPPED_DIRS = (u"__pycache__", u"test_output", u"lib", u"assets")
API_MODULES = (u"DB", u"UI")


class Button(object):
    """One pushbutton folder on disk."""

    def __init__(self, path, panel, group, label, script):
        self.path = path
        self.panel = panel
        self.group = group
        self.label = label
        self.script = script

    @property
    def place(self):
        if self.group:
            return u"{0} / {1}".format(self.panel, self.group)
        return self.panel


class Result(object):
    """What the checks found for one button."""

    def __init__(self, button, loaded, compile_error, missing_api):
        self.button = button
        self.loaded = loaded              # True, False, or None (unknown)
        self.compile_error = compile_error
        self.missing_api = sorted(missing_api)

    @property
    def status(self):
        if self.loaded is False or self.compile_error:
            return FAIL
        if self.loaded is None or self.missing_api:
            return CHECK
        return OK


def _strip(name, suffix):
    return name[:-len(suffix)] if name.endswith(suffix) else name


def _hidden(name):
    return name.startswith(u".") or name in SKIPPED_DIRS


def find_buttons(ext_dir):
    """Every .pushbutton folder under the extension, sorted by place.

    Hidden folders are skipped, so old worktrees under `.claude/` and the
    `.git` folder are never mistaken for buttons.
    """
    ext_dir = to_text(ext_dir)
    buttons = []
    for root, dirs, _files in os.walk(ext_dir):
        dirs[:] = sorted(d for d in dirs if not _hidden(to_text(d)))
        name = os.path.basename(root)
        if not name.endswith(BUTTON_SUFFIX):
            continue
        dirs[:] = []
        rel = os.path.relpath(root, ext_dir).split(os.sep)
        panel = u"-"
        group = []
        for part in rel[:-1]:
            base, ext = os.path.splitext(part)
            if ext == u".panel":
                panel = base
                group = []
            elif ext in (u".stack", u".pulldown", u".splitbutton",
                         u".splitpushbutton"):
                group.append(base)
        script = os.path.join(root, u"script.py")
        buttons.append(Button(
            root, panel, u" / ".join(group), _strip(name, BUTTON_SUFFIX),
            script if os.path.isfile(script) else None))
    buttons.sort(key=lambda b: (b.panel.lower(), b.group.lower(),
                                b.label.lower()))
    return buttons


def find_lib_files(lib_dir):
    """(dotted module name, path) for every .py under lib, sorted."""
    lib_dir = to_text(lib_dir)
    found = []
    for root, dirs, files in os.walk(lib_dir):
        dirs[:] = sorted(d for d in dirs if not _hidden(to_text(d)))
        for name in sorted(files):
            if not name.endswith(u".py"):
                continue
            path = os.path.join(root, name)
            rel = os.path.relpath(path, lib_dir)[:-3].split(os.sep)
            if rel[-1] == u"__init__":
                rel = rel[:-1]
            found.append((u".".join(rel), path))
    return found


def importable(modules):
    """The AVH packages worth importing. Samples and Snippets are
    templates for other environments (Dynamo, for one) and are only
    compiled."""
    return [name for name, _path in modules
            if name.split(u".")[0].startswith(u"avh_")]


def read_source(path):
    with io.open(path, "rb") as handle:
        return handle.read()


def compile_error(path, compile_fn=compile):
    """None if the file parses, else a one-line reason.

    Compiled from bytes so the `# -*- coding -*-` line decides the
    encoding, as it does when pyRevit runs the file.
    """
    try:
        source = read_source(path)
    except Exception as exc:
        return u"cannot read: {0}".format(to_text(exc))
    try:
        compile_fn(source, path, "exec")
    except SyntaxError as exc:
        line = getattr(exc, "lineno", None)
        return u"SyntaxError line {0}: {1}".format(
            line if line is not None else u"?", to_text(exc.msg))
    except Exception as exc:
        return u"{0}: {1}".format(type(exc).__name__, to_text(exc))
    return None


def api_names(source):
    """Revit API names the code refers to, as (module, name) pairs.

    Two forms are recognised: attribute use, `DB.FilteredElementCollector`,
    and imports, `from Autodesk.Revit.DB import Wall, Floor`. Only
    `Autodesk.Revit.DB` and `Autodesk.Revit.UI` themselves count, not
    their submodules. Comments and strings are never read, because the
    tokenizer hands them over as single tokens.
    """
    if isinstance(source, bytes):
        source = source.decode("utf-8", "replace")
    lines = io.StringIO(to_text(source)).readline
    found = set()
    try:
        tokens = [(t[0], t[1]) for t in tokenize.generate_tokens(lines)]
    except (tokenize.TokenError, SyntaxError, IndentationError):
        return found
    names = [(kind, text) for kind, text in tokens
             if kind not in (tokenize.COMMENT, tokenize.NL)]
    count = len(names)
    i = 0
    while i < count:
        kind, text = names[i]
        # DB.Name, but not something.DB.Name (an alias we do not know)
        if (kind == tokenize.NAME and text in API_MODULES
                and i + 2 < count and names[i + 1][1] == u"."
                and names[i + 2][0] == tokenize.NAME
                and not (i > 0 and names[i - 1][1] == u".")):
            found.add((text, names[i + 2][1]))
            i += 3
            continue
        # from Autodesk.Revit.DB import A, B as C, (D, E)
        if text == u"from" and i + 6 < count and \
                [n[1] for n in names[i + 1:i + 7]] in (
                    [u"Autodesk", u".", u"Revit", u".", m, u"import"]
                    for m in API_MODULES):
            module = names[i + 5][1]
            j = i + 7
            expect_name = True
            while j < count and names[j][0] not in (tokenize.NEWLINE,
                                                    tokenize.ENDMARKER):
                kind_j, text_j = names[j]
                if text_j == u"as":
                    expect_name = False
                elif text_j == u",":
                    expect_name = True
                elif kind_j == tokenize.NAME and expect_name and \
                        text_j != u"*":
                    found.add((module, text_j))
                    expect_name = False
                j += 1
            i = j
            continue
        i += 1
    return found


def missing_api(names, api):
    """The names in `names` that `api` ({"DB": module, ...}) lacks.

    A module that could not be imported at all makes every name in it
    unknown rather than missing, so it is left out here and reported by
    the caller.
    """
    missing = []
    for module, name in sorted(names):
        target = api.get(module)
        if target is None:
            continue
        if not hasattr(target, name):
            missing.append(u"{0}.{1}".format(module, name))
    return missing


def evaluate(buttons, is_loaded, api, compile_fn=compile):
    """Run the three checks on every button. `is_loaded(path)` returns
    True, False, or raises when it cannot tell."""
    results = []
    for button in buttons:
        try:
            loaded = bool(is_loaded(button.path))
        except Exception:
            loaded = None
        if button.script is None:
            error = u"no script.py"
            names = set()
        else:
            error = compile_error(button.script, compile_fn)
            try:
                names = api_names(read_source(button.script))
            except Exception:
                names = set()
        results.append(Result(button, loaded, error,
                              missing_api(names, api)))
    return results


def lib_problems(lib_files, api, compile_fn=compile, import_fn=None):
    """(module, problem) for every lib file that does not compile, refers
    to an absent API name, or (for AVH packages) fails to import."""
    problems = []
    for name, path in lib_files:
        error = compile_error(path, compile_fn)
        if error:
            problems.append((name, error))
            continue
        try:
            absent = missing_api(api_names(read_source(path)), api)
        except Exception:
            absent = []
        if absent:
            problems.append((name, u"absent: " + u", ".join(absent)))
    if import_fn is not None:
        broken = set(n for n, _p in problems)
        for name in importable(lib_files):
            if name in broken:
                continue
            try:
                import_fn(name)
            except BaseException as exc:
                problems.append((name, u"import {0}: {1}".format(
                    type(exc).__name__, to_text(exc))))
    return problems


# --- reporting ---------------------------------------------------------

def table_cell(text):
    """Text that cannot break a markdown table, never empty."""
    text = to_text(text).replace(u"|", u"/")
    text = text.replace(u"\r", u" ").replace(u"\n", u" ").strip()
    return text or u"-"


def _loaded_word(loaded):
    return {True: u"yes", False: u"NO", None: u"unknown"}[loaded]


def _detail(result):
    parts = []
    if result.loaded is False:
        parts.append(u"not on the ribbon: pyRevit rejected it at startup")
    if result.loaded is None:
        parts.append(u"could not ask pyRevit")
    if result.compile_error:
        parts.append(result.compile_error)
    if result.missing_api:
        parts.append(u"absent in this Revit: " +
                     u", ".join(result.missing_api))
    return u"; ".join(parts)


def counts(results):
    tally = {OK: 0, CHECK: 0, FAIL: 0}
    for result in results:
        tally[result.status] += 1
    return tally


def summary(results, problems):
    tally = counts(results)
    text = u"{0} buttons: {1} OK, {2} CHECK, {3} FAIL.".format(
        len(results), tally[OK], tally[CHECK], tally[FAIL])
    if problems:
        text += u" {0} lib module(s) with problems.".format(len(problems))
    else:
        text += u" Every lib module compiles and imports."
    return text


def button_table(results):
    """The whole table as one string, for a single print_md call."""
    lines = [u"| Result | Panel | Button | Loaded | Detail |",
             u"| :--- | :--- | :--- | :--- | :--- |"]
    order = {FAIL: 0, CHECK: 1, OK: 2}
    for result in sorted(results, key=lambda r: order[r.status]):
        lines.append(u"| {0} | {1} | {2} | {3} | {4} |".format(
            table_cell(result.status), table_cell(result.button.place),
            table_cell(result.button.label),
            table_cell(_loaded_word(result.loaded)),
            table_cell(_detail(result))))
    return u"\n".join(lines)


def lib_table(problems):
    lines = [u"| Module | Problem |", u"| :--- | :--- |"]
    for name, problem in problems:
        lines.append(u"| {0} | {1} |".format(table_cell(name),
                                            table_cell(problem)))
    return u"\n".join(lines)


def environment_lines(env):
    """env: list of (label, value) pairs, in order."""
    return [u"{0}: {1}".format(to_text(k), to_text(v)) for k, v in env]


def report_text(env, results, problems):
    """Plain text version, for the file a colleague can send back."""
    out = [u"Check AVH", u""]
    out.extend(environment_lines(env))
    out.extend([u"", summary(results, problems), u""])
    for result in results:
        out.append(u"{0:<6} {1} > {2}".format(
            result.status, result.button.place, result.button.label))
        detail = _detail(result)
        if detail:
            out.append(u"       " + detail)
    if problems:
        out.extend([u"", u"Lib modules:"])
        for name, problem in problems:
            out.append(u"  {0}: {1}".format(name, problem))
    return u"\n".join(out) + u"\n"
