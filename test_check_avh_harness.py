# -*- coding: utf-8 -*-
"""
Tests Check AVH: the library against this extension's real folders, and
the real pushbutton script against a mocked pyRevit and Revit.

What matters most is that a broken button cannot come out as OK: a
button pyRevit did not load, a script that does not compile, and an API
name this Revit lacks must each change the result. Every one of those is
checked by breaking it on purpose.

Run outside Revit:

    python test_check_avh_harness.py
"""

import io
import os
import runpy
import shutil
import sys
import tempfile
import types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "lib"))

SCRIPT = os.path.join(HERE, "AVH.tab", "Update.panel",
                      "Check AVH.pushbutton", "script.py")

import avh_selfcheck as check  # noqa: E402

results = []


def check_(name, condition, detail=""):
    results.append((name, bool(condition), detail))


# --------------------------------------------------------------------------
# 1. Discovery against the real extension
# --------------------------------------------------------------------------

buttons = check.find_buttons(HERE)
on_disk = []
for root, dirs, _files in os.walk(os.path.join(HERE, "AVH.tab")):
    for d in dirs:
        if d.endswith(".pushbutton"):
            on_disk.append(d[:-len(".pushbutton")])
labels = [b.label for b in buttons]

check_("every pushbutton under AVH.tab is found",
       sorted(labels) == sorted(on_disk),
       "found {0}, on disk {1}".format(len(labels), len(on_disk)))
check_("Check AVH finds itself", "Check AVH" in labels)
check_("nothing under .claude (old worktrees) counts as a button",
       not any(os.sep + ".claude" + os.sep in b.path for b in buttons))
check_("every real button has its script.py",
       all(b.script for b in buttons))

by_label = dict((b.label, b) for b in buttons)
hide = by_label.get("Hide Across Views")
check_("a button in a pulldown in a stack names both",
       hide is not None and hide.panel == "Views"
       and hide.group == "Visibility / Hide",
       hide and hide.place)
check_("a button straight on a panel has no group",
       by_label["Clash Detector"].place == "Check")

lib_files = check.find_lib_files(os.path.join(HERE, "lib"))
names = [n for n, _p in lib_files]
check_("lib packages are named by their dotted path",
       "avh_selfcheck" in names and "avh_schedules.compat" in names)
check_("only avh_ packages are imported, not Samples",
       "avh_schedules" in check.importable(lib_files)
       and not any(n.startswith("Samples")
                   for n in check.importable(lib_files)))


# --------------------------------------------------------------------------
# 2. Reading API names
# --------------------------------------------------------------------------

source = u'''# -*- coding: utf-8 -*-
from pyrevit import revit, DB
from Autodesk.Revit.DB import (Wall,
    Floor as F, Level)
from Autodesk.Revit.DB.Structure import StructuralType
from Autodesk.Revit.UI import TaskDialog
x = DB.FilteredElementCollector(doc)
# DB.InAComment must be ignored
y = "DB.InAString too"
z = thing.DB.NotOurs
w = UI.Selection
'''
found = check.api_names(source)
check_("DB.Name attribute use is found",
       ("DB", "FilteredElementCollector") in found)
check_("a parenthesised multi-line import is read in full",
       set([("DB", "Wall"), ("DB", "Floor"), ("DB", "Level")]) <= found,
       sorted(found))
check_("'as' aliases are not taken for API names", ("DB", "F") not in found)
check_("imports from a submodule are not checked against DB",
       ("DB", "StructuralType") not in found
       and ("DB", "Structure") not in found)
check_("UI names are read from import and attribute use",
       ("UI", "TaskDialog") in found and ("UI", "Selection") in found)
check_("comments and strings are ignored",
       ("DB", "InAComment") not in found
       and ("DB", "InAString") not in found)
check_("x.DB.Name is not ours", ("DB", "NotOurs") not in found)
check_("bytes with Icelandic text decode",
       ("DB", "Wall") in check.api_names(
           u"# hæð\nDB.Wall\n".encode("utf-8")))
check_("unparseable source gives no names rather than raising",
       check.api_names(u"x = (\n") == set())


class FakeDB(object):
    FilteredElementCollector = Wall = Floor = Level = object


api = {"DB": FakeDB, "UI": None}
check_("names the API has are not listed as missing",
       check.missing_api(found, api) == [], check.missing_api(found, api))
check_("an absent name is reported as Module.Name",
       check.missing_api(set([("DB", "Gone")]), api) == ["DB.Gone"])
check_("a module that would not import makes its names unknown, not "
       "missing", check.missing_api(set([("UI", "TaskDialog")]), api) == [])


# --------------------------------------------------------------------------
# 3. Results: every failure must change the status
# --------------------------------------------------------------------------

tmp = tempfile.mkdtemp(prefix="avh_check_")
try:
    def make_button(name, body):
        folder = os.path.join(tmp, "T.extension", "T.tab", "P.panel",
                              name + ".pushbutton")
        os.makedirs(folder)
        with io.open(os.path.join(folder, "script.py"), "w",
                     encoding="utf-8") as handle:
            handle.write(body)
        return folder

    good = make_button("Good", u"# -*- coding: utf-8 -*-\nx = DB.Wall\n")
    broken = make_button("Broken", u"# -*- coding: utf-8 -*-\ndef (:\n")
    absent = make_button("Absent", u"x = DB.RemovedIn2027\n")
    rejected = make_button("Rejected", u"x = 1\n")
    noscript = os.path.join(tmp, "T.extension", "T.tab", "P.panel",
                            "Empty.pushbutton")
    os.makedirs(noscript)

    class Revit2025DB(object):
        Wall = object

    def is_loaded(path):
        if path.endswith("Rejected.pushbutton"):
            return False
        if path.endswith("Absent.pushbutton"):
            raise RuntimeError("cannot tell")
        return True

    found_buttons = check.find_buttons(os.path.join(tmp, "T.extension"))
    out = dict((r.button.label, r) for r in
               check.evaluate(found_buttons, is_loaded,
                              {"DB": Revit2025DB, "UI": None}))
    check_("a sound button is OK", out["Good"].status == check.OK,
           out["Good"].status)
    check_("a script that does not compile FAILS, naming the line",
           out["Broken"].status == check.FAIL
           and "line 2" in out["Broken"].compile_error,
           out["Broken"].compile_error)
    check_("a button pyRevit did not load FAILS",
           out["Rejected"].status == check.FAIL)
    check_("an absent API name is CHECK and names it",
           out["Absent"].status == check.CHECK
           and out["Absent"].missing_api == ["DB.RemovedIn2027"])
    check_("a loaded test that raises gives unknown, not yes",
           out["Absent"].loaded is None)
    check_("a button with no script.py FAILS",
           out["Empty"].status == check.FAIL
           and out["Empty"].compile_error == "no script.py")

    table = check.button_table(list(out.values()))
    rows = table.split("\n")
    check_("the table has a header, rule and one row per button",
           len(rows) == 2 + len(out))
    check_("every column left aligned",
           rows[1] == "| :--- | :--- | :--- | :--- | :--- |")
    check_("every row has the header's column count",
           all(r.count("|") == rows[0].count("|") for r in rows))
    check_("failures come first", rows[2].startswith("| FAIL"))
    check_("no empty cell", "|  |" not in table)
    check_("a pipe in a name cannot add a column",
           check.table_cell(u"a|b\nc") == u"a/b c"
           and check.table_cell(u"") == u"-")

    summary = check.summary(list(out.values()), [])
    check_("the summary counts each result",
           "5 buttons: 1 OK, 1 CHECK, 3 FAIL" in summary, summary)

    # lib problems
    lib = os.path.join(tmp, "lib")
    os.makedirs(os.path.join(lib, "avh_ok"))
    os.makedirs(os.path.join(lib, "avh_bad"))
    os.makedirs(os.path.join(lib, "Samples"))
    for rel, body in (("avh_ok/__init__.py", u"x = DB.Wall\n"),
                      ("avh_bad/__init__.py", u"x = DB.Gone\n"),
                      ("Samples/__init__.py", u"import NotHere\n")):
        with io.open(os.path.join(lib, rel), "w", encoding="utf-8") as h:
            h.write(body)
    imported = []

    def fake_import(name):
        imported.append(name)
        if name == "avh_ok":
            raise ImportError("no module named clr")

    problems = check.lib_problems(check.find_lib_files(lib),
                                  {"DB": Revit2025DB}, import_fn=fake_import)
    check_("an absent API name in lib is reported",
           ("avh_bad", "absent: DB.Gone") in problems, problems)
    check_("a failed import is reported with its error",
           any(n == "avh_ok" and "ImportError" in p for n, p in problems))
    check_("Samples are compiled but never imported",
           "Samples" not in imported)
    lib_rows = check.lib_table([(u"avh|x", u"import Error: a|b\nc")])
    check_("a pipe or line break in a lib problem cannot break its table",
           lib_rows.split("\n")[2] == u"| avh/x | import Error: a/b c |",
           lib_rows)
finally:
    shutil.rmtree(tmp, ignore_errors=True)


# --------------------------------------------------------------------------
# 4. The real script against a mocked pyRevit and Revit
# --------------------------------------------------------------------------

class OutputSpy(object):
    def __init__(self):
        self.calls = []

    def print_md(self, text):
        self.calls.append(text)


def run_script(loaded_fn, db_cls):
    spy = OutputSpy()
    saved = dict(sys.modules)
    home = tempfile.mkdtemp(prefix="avh_home_")
    os.makedirs(os.path.join(home, "Documents"))
    old_env = dict(os.environ)
    os.environ["USERPROFILE"] = home
    os.environ["HOME"] = home
    os.environ["TEMP"] = home

    pyrevit = types.ModuleType("pyrevit")
    script_mod = types.ModuleType("pyrevit.script")
    script_mod.get_output = lambda: spy
    pyrevit.script = script_mod

    ext = types.ModuleType("pyrevit.extensions")
    gen = types.ModuleType("pyrevit.extensions.genericcomps")

    class GenericUIComponent(object):
        @classmethod
        def make_unique_name(cls, path):
            return path

    gen.GenericUIComponent = GenericUIComponent
    loader = types.ModuleType("pyrevit.loader")
    sessionmgr = types.ModuleType("pyrevit.loader.sessionmgr")
    sessionmgr.find_pyrevitcmd = lambda uid: object() if loaded_fn(uid) \
        else None
    loader.sessionmgr = sessionmgr
    vm = types.ModuleType("pyrevit.versionmgr")

    class V(object):
        def get_formatted(self):
            return "7.1.0.26319"

    vm.get_pyrevit_version = lambda: V()

    autodesk = types.ModuleType("Autodesk")
    revit = types.ModuleType("Autodesk.Revit")
    db = types.ModuleType("Autodesk.Revit.DB")
    for attr in dir(db_cls):
        if not attr.startswith("__"):
            setattr(db, attr, getattr(db_cls, attr))
    revit.DB = db
    autodesk.Revit = revit

    sys.modules.update({
        "pyrevit": pyrevit, "pyrevit.script": script_mod,
        "pyrevit.extensions": ext,
        "pyrevit.extensions.genericcomps": gen,
        "pyrevit.loader": loader, "pyrevit.loader.sessionmgr": sessionmgr,
        "pyrevit.versionmgr": vm, "Autodesk": autodesk,
        "Autodesk.Revit": revit, "Autodesk.Revit.DB": db,
    })

    class App(object):
        VersionName = "Autodesk Revit 2025"
        VersionBuild = "25.4.10.28"

    class UIApp(object):
        Application = App()

    try:
        runpy.run_path(SCRIPT, init_globals={"__revit__": UIApp()},
                       run_name="__main__")
        written = [os.path.join(home, "Documents", f)
                   for f in os.listdir(os.path.join(home, "Documents"))]
        text = u""
        if written:
            with io.open(written[0], encoding="utf-8") as handle:
                text = handle.read()
        return spy.calls, written, text
    finally:
        sys.modules.clear()
        sys.modules.update(saved)
        os.environ.clear()
        os.environ.update(old_env)
        shutil.rmtree(home, ignore_errors=True)


# Every name the real code uses, so the mocked DB can carry them all
all_names = set()
for b in buttons:
    all_names |= check.api_names(check.read_source(b.script))
for _n, p in lib_files:
    all_names |= check.api_names(check.read_source(p))
FullDB = type("FullDB", (object,), dict(
    (n, object) for m, n in all_names if m == "DB"))

calls, written, text = run_script(lambda uid: True, FullDB)
table_calls = [c for c in calls if c.startswith("| Result")]
check_("the script prints the button table in exactly one call",
       len(table_calls) == 1, len(table_calls))
if table_calls:
    rows = table_calls[0].split("\n")
    check_("the script's table has one row per real button",
           len(rows) == 2 + len(buttons), len(rows))
check_("with everything loaded and present, no button FAILS",
       "FAIL" not in (table_calls[0] if table_calls else "FAIL"))
check_("the environment names the Revit and pyRevit versions",
       any("Autodesk Revit 2025" in c and "7.1.0.26319" in c
           for c in calls))
check_("a report file is written to Documents", len(written) == 1, written)
check_("the report file carries the summary",
       "buttons:" in text and "Check AVH" in text)
check_("the script says where the report is",
       any("Report saved" in c for c in calls))

calls, written, text = run_script(
    lambda uid: not uid.endswith("Clash Detector.pushbutton"), FullDB)
table = [c for c in calls if c.startswith("| Result")]
check_("a button pyRevit did not load is reported as FAIL by the script",
       table and "| FAIL | Check | Clash Detector | NO |" in table[0],
       table and table[0].split("\n")[2])

LessDB = type("LessDB", (object,), dict(
    (n, object) for m, n in all_names
    if m == "DB" and n != "FilteredElementCollector"))
calls, written, text = run_script(lambda uid: True, LessDB)
table = [c for c in calls if c.startswith("| Result")]
check_("a Revit without FilteredElementCollector flags the buttons "
       "that use it", table and "DB.FilteredElementCollector" in table[0]
       and "| CHECK |" in table[0])
check_("absent API names reach the report file",
       "DB.FilteredElementCollector" in text)


# --------------------------------------------------------------------------
# Sanity: a check can fail
# --------------------------------------------------------------------------

before = len(results)
check_("(deliberately false)", False)
check_("check stores a real boolean", isinstance(results[-1][1], bool))
false_ok = results[before][1] is False
del results[before:before + 1]


failed = [r for r in results if not r[1]]
for name, ok, detail in results:
    print(u"  [{0}] {1}{2}".format(
        "  ok" if ok else "FAIL", name,
        u"" if ok or detail == "" else u"\n         {0}".format(detail)))
print("=" * 66)
print("{0} passed, {1} failed".format(len(results) - len(failed), len(failed)))
if not false_ok:
    print("SANITY: a false check was recorded as passing")
    sys.exit(1)
sys.exit(1 if failed else 0)
