# -*- coding: utf-8 -*-
"""
Runs the real Renumber Details script against a mocked Revit.

The window (lib/avh_rename/window.py) is WPF and cannot run here; a
stand in records what the script hands it and answers as a person
would. Everything the window shows comes from the `evaluate` callable
the script passes it, and that is exercised here.

The fake lies the way Revit is expected to:

- Setting a Detail Number another viewport on the same sheet has
  raises at the moment of setting, so swaps fail unless done through
  temporary numbers. Two sheets may each have a 1.
- A viewport can refuse a number (Set returns False) or keep something
  else than was asked (read back differs).
- A transaction rolled back, or a commit that comes back RolledBack,
  puts every number back.

Run outside Revit:

    python test_renumber_details_harness.py
"""

import os
import runpy
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "lib"))

SCRIPT = os.path.join(HERE, "AVH.tab", "Views.panel",
                      "Renumber Details.pushbutton", "script.py")

import avh_rename                       # noqa: E402
from avh_rename import model as rename_model   # noqa: E402
from avh_detailnum import model         # noqa: E402

results = []


def check(name, condition, detail=""):
    results.append((name, bool(condition), detail))


class Namespace(object):
    def __init__(self, **kwargs):
        for key, value in kwargs.items():
            setattr(self, key, value)


class FakeId(object):
    def __init__(self, value):
        self.Value = value

    def __eq__(self, other):
        return isinstance(other, FakeId) and other.Value == self.Value

    def __ne__(self, other):
        return not self.__eq__(other)

    def __hash__(self):
        return hash(self.Value)


DETAIL = "VIEWPORT_DETAIL_NUMBER"


class FakeParam(object):
    def __init__(self, viewport, read_only=False, refuse=None,
                 mangle=False, returns_false=None):
        self.viewport = viewport
        self.IsReadOnly = read_only
        self.refuse = refuse
        self.mangle = mangle
        self.returns_false = returns_false

    def AsString(self):
        return self.viewport.number

    def Set(self, value):
        vp = self.viewport
        vp.sets.append(value)
        if value == self.refuse:
            raise Exception("Revit says no to " + value)
        if value == self.returns_false:
            return False
        if any(o is not vp and o.SheetId == vp.SheetId and
               o.number == value for o in vp.doc.viewports):
            raise Exception("Detail number is already in use")
        vp.number = value.lower() if self.mangle and \
            not value.startswith(u"AVH") else value
        return True


class FakeViewport(object):
    def __init__(self, doc, value, sheet, view, number, **param):
        self.doc = doc
        self.Id = FakeId(value)
        self.SheetId = sheet.Id
        self.ViewId = view.Id
        self.number = number
        self.sets = []
        self.param = FakeParam(self, **param)
        doc.viewports.append(self)
        doc.elements[value] = self

    def get_Parameter(self, which):
        return self.param if which == DETAIL else None


class FakeElement(object):
    def __init__(self, doc, value, name, number=None):
        self.Id = FakeId(value)
        self.Name = name
        if number is not None:
            self.SheetNumber = number
        doc.elements[value] = self


class FakeDoc(object):
    def __init__(self, commit_status="Committed"):
        self.viewports = []
        self.elements = {}
        self.commit_status = commit_status
        self.log = []
        self.IsWorkshared = False

    def GetElement(self, element_id):
        return self.elements.get(element_id.Value)

    def numbers(self):
        return [vp.number for vp in self.viewports]


class FakeTransaction(object):
    def __init__(self, doc, name):
        self.doc = doc

    def GetFailureHandlingOptions(self):
        raise Exception("no failure options in the fake")

    def Start(self):
        self.saved = [(v, v.number) for v in self.doc.viewports]
        self.doc.log.append("start")

    def RollBack(self):
        for vp, number in self.saved:
            vp.number = number
        self.doc.log.append("rollback")

    def Commit(self):
        self.doc.log.append("commit")
        if self.doc.commit_status != "Committed":
            self.RollBack()
        return self.doc.commit_status


class FakeCollector(object):
    def __init__(self, doc):
        self.doc = doc

    def OfClass(self, cls):
        return iter(list(self.doc.viewports))


class Recorder(object):
    """`answer(prefix, suffix, fields, evaluate)` plays the person at the
    window; returning None is pressing Cancel."""

    def __init__(self, answer=None, ticks=(), selected=()):
        self.answer = answer
        self.ticks = list(ticks)
        self.selected = list(selected)
        self.alerts = []
        self.printed = []
        self.pickers = []
        self.window = None

    def show(self, items, multiselect=False, **kwargs):
        self.pickers.append(list(items))
        picked = [i for i in items if any(t in i for t in self.ticks)]
        return picked or None

    def ask(self, labels, olds, prefix, suffix, fields, evaluate,
            **options):
        self.window = Namespace(labels=labels, olds=olds, prefix=prefix,
                                suffix=suffix, fields=list(fields),
                                evaluate=evaluate, options=options)
        if self.answer is None:
            return None
        return self.answer(prefix, suffix, list(fields), evaluate)

    def alert(self, message, **kwargs):
        self.alerts.append(message)

    def print_md(self, text):
        self.printed.append(text)

    def text(self):
        return u"\n".join(self.alerts + self.printed)


def run_script(doc, recorder):
    db = Namespace(
        FilteredElementCollector=FakeCollector,
        Viewport=FakeViewport,
        BuiltInParameter=Namespace(VIEWPORT_DETAIL_NUMBER=DETAIL),
        Transaction=FakeTransaction,
        TransactionStatus=Namespace(Committed="Committed"),
        IFailuresPreprocessor=object,
        FailureSeverity=Namespace(Warning="Warning"),
        FailureProcessingResult=Namespace(Continue="Continue",
                                          ProceedWithRollBack="RollBack"),
        WorksharingUtils=Namespace(GetCheckoutStatus=lambda d, i: (
            "Other" if i.Value in getattr(d, "owned", ()) else "Free")),
        CheckoutStatus=Namespace(OwnedByOtherUser="Other"),
    )
    pyrevit = types.ModuleType("pyrevit")
    pyrevit.revit = Namespace(doc=doc, uidoc=Namespace(Selection=Namespace(
        GetElementIds=lambda: [FakeId(v) for v in recorder.selected])))
    pyrevit.DB = db
    pyrevit.forms = Namespace(alert=recorder.alert,
                              SelectFromList=Namespace(show=recorder.show))
    pyrevit.script = Namespace(
        get_output=lambda: Namespace(
            print_md=recorder.print_md,
            linkify=lambda element_id, **k: u"[{0}]".format(element_id.Value)),
        get_logger=lambda: Namespace(debug=lambda *a: None,
                                     error=lambda *a: None))
    window = types.ModuleType("avh_rename.window")
    window.ask = recorder.ask
    sys.modules["pyrevit"] = pyrevit
    sys.modules["avh_rename.window"] = window
    avh_rename.window = window
    try:
        runpy.run_path(SCRIPT, run_name="__main__")
    except Exception as exc:
        recorder.alerts.append(u"<script raised {0!r}>".format(exc))
    finally:
        sys.modules.pop("pyrevit", None)
        sys.modules.pop("avh_rename.window", None)
        del avh_rename.window
    return recorder


def keep_fields(new_prefix=None, new_suffix=None):
    def answer(prefix, suffix, fields, evaluate):
        return (prefix if new_prefix is None else new_prefix,
                suffix if new_suffix is None else new_suffix, fields)
    return answer


def with_fields(values, new_prefix=None, new_suffix=None):
    def answer(prefix, suffix, fields, evaluate):
        return (prefix if new_prefix is None else new_prefix,
                suffix if new_suffix is None else new_suffix, list(values))
    return answer


def two_sheets(**options):
    """Sheet A-101 holds details 1, 2, 3; A-102 holds 1 and 2."""
    doc = FakeDoc(**options)
    s1 = FakeElement(doc, 100, u"Grunnmyndir", u"A-101")
    s2 = FakeElement(doc, 200, u"Sni\u00f0", u"A-102")
    views = [FakeElement(doc, 10 + i, u"View {0}".format(i))
             for i in range(5)]
    vps = [FakeViewport(doc, 1, s1, views[0], u"1"),
           FakeViewport(doc, 2, s1, views[1], u"2"),
           FakeViewport(doc, 3, s1, views[2], u"3"),
           FakeViewport(doc, 4, s2, views[3], u"1"),
           FakeViewport(doc, 5, s2, views[4], u"2")]
    return doc, vps


# --------------------------------------------------------------------------
# The rules, no Revit
# --------------------------------------------------------------------------

check("numbers_in_groups: each group counts from the start",
      rename_model.numbers_in_groups([u"a", u"a", u"b", u"a", u"b"], u"1")
      == [u"1", u"2", u"1", u"3", u"2"])
check("numbers_in_groups: width kept",
      rename_model.numbers_in_groups([1, 2, 2], u"01") ==
      [u"01", u"01", u"02"])
check("numbers_in_groups: nonsense start",
      rename_model.numbers_in_groups([1], u"x1") is None)
check("numbers_in_groups: letters run out in one group only",
      rename_model.numbers_in_groups([1, 1, 2], u"Y") == [u"Y", u"Z", u"Y"])
check("numbers_in_groups: letters run out",
      rename_model.numbers_in_groups([1, 1, 1], u"Y") is None)

rows = model.plan([(u"1", 1), (u"2", 1), (u"1", 2)], u"", u"",
                  [u"5", u"5", u"5"])
check("plan: two on one sheet landing on one number clash",
      rows[0].problem and rows[1].problem, [r.problem for r in rows])
check("plan: the same number on another sheet is fine", not rows[2].problem)
rows = model.plan([(u"1", 1)], u"", u"", [u"3"], taken=[(1, u"3")])
check("plan: a number an unchosen view on the sheet has is refused",
      u"already" in rows[0].problem)
rows = model.plan([(u"1", 1)], u"", u"", [u"3"], taken=[(2, u"3")])
check("plan: ...but not one on another sheet", not rows[0].problem)
rows = model.plan([(u"1", 1)], u"", u"", [u"  "])
check("plan: empty refused", u"empty" in rows[0].problem)
rows = model.plan([(u"1", 1)], u"", u"", [u"A:1"])
check("plan: characters a view name forbids are fine here",
      not rows[0].problem)
check("natural order: 2 before 10",
      sorted([u"10", u"2", u"A10", u"A2"], key=model.natural_key) ==
      [u"2", u"10", u"A2", u"A10"])
check("table cell: pipes and empties",
      model.table_cell(u"a|b\n") == u"a/b" and model.table_cell(u"") == u"-")
check("temporary number has no digits-only form",
      not model.temporary_number(0, u"ab").isdigit())


# --------------------------------------------------------------------------
# 1. A selected sheet: every viewport on it, numbered from 1 per sheet
# --------------------------------------------------------------------------

doc, vps = two_sheets()
rec = run_script(doc, Recorder(with_fields([u"3", u"2", u"1"]),
                               selected=[100]))
check("sheet selected: no picker", not rec.pickers)
check("sheet selected: its three viewports, in number order",
      rec.window and rec.window.olds == [u"1", u"2", u"3"],
      rec.window and rec.window.olds)
check("sheet selected: the window gets one group per row, by sheet",
      rec.window and rec.window.options.get("groups") == [100, 100, 100])
check("sheet selected: the window is titled and worded for numbers",
      rec.window and rec.window.options.get("title") == u"Renumber Details"
      and rec.window.options.get("action") == u"Renumber")
check("swap: 1 and 3 traded places through temporary numbers",
      doc.numbers() == [u"3", u"2", u"1", u"1", u"2"],
      (doc.numbers(), rec.text()))
check("swap: committed once", doc.log == ["start", "commit"], doc.log)
check("swap: the unchanged one was not written", vps[1].sets == [],
      vps[1].sets)
check("report: one table, every column :---",
      rec.printed and u"| :--- | :--- | :--- | :--- | :--- |" in
      rec.printed[0] and u"2 detail number(s) changed" in rec.printed[0],
      rec.printed)

# 2. Viewports and views chosen across two sheets, numbered per sheet.
doc, vps = two_sheets()
rec = run_script(doc, Recorder(with_fields([u"10", u"11", u"10", u"11"]),
                               selected=[1, 3, 13, 5]))
check("mixed: viewports and a view (by its viewport) chosen",
      rec.window and len(rec.window.olds) == 4, rec.window and
      rec.window.olds)
check("mixed: each sheet may have its own 10 and 11",
      doc.numbers() == [u"10", u"2", u"11", u"10", u"11"],
      (doc.numbers(), rec.text()))
shown = rec.window.evaluate(u"", u"", [u"2", u"9", u"8", u"7"])
check("mixed: an unchosen viewport's number on the same sheet shows red",
      shown and u"already" in shown[0].problem, [r.problem for r in shown])

# 3. Nothing selected: the picker lists placed views by sheet.
doc, vps = two_sheets()
rec = run_script(doc, Recorder(keep_fields(new_prefix=u"D"),
                               ticks=[u"View 3", u"View 4"]))
listed = rec.pickers[0] if rec.pickers else []
check("picker: shown when nothing is selected", rec.pickers)
check("picker: sheet number, sheet name and view in each line",
      listed and listed[0] == u"A-101  Grunnmyndir  /  View 0", listed)
check("picker: ticked ones get the prefix",
      doc.numbers()[3:] == [u"D1", u"D2"] and doc.numbers()[:3] ==
      [u"1", u"2", u"3"], doc.numbers())

# 4. A clash with an unchosen viewport: refused before Revit is asked.
doc, vps = two_sheets()
rec = run_script(doc, Recorder(with_fields([u"3"]), selected=[1]))
check("clash: nothing written, no transaction, said why",
      doc.log == [] and vps[0].sets == [] and u"already" in rec.text(),
      rec.text())

# 5. Revit raising on one number: all put back, the view named.
doc, vps = two_sheets()
vps[1].param.refuse = u"X2"
rec = run_script(doc, Recorder(keep_fields(new_prefix=u"X"),
                               selected=[100]))
check("refused: all put back and rolled back",
      doc.numbers()[:3] == [u"1", u"2", u"3"] and
      doc.log == ["start", "rollback"], (doc.numbers(), doc.log))
check("refused: the view is named",
      u"View 1" in rec.text() and u"nothing was changed" in rec.text(),
      rec.text())

# 6. Set returning False, and a number reading back different.
doc, vps = two_sheets()
vps[0].param.returns_false = u"X1"
rec = run_script(doc, Recorder(keep_fields(new_prefix=u"X"),
                               selected=[100]))
check("set false: rolled back and said so",
      doc.log == ["start", "rollback"] and u"refused" in rec.text(),
      (doc.log, rec.text()))
doc, vps = two_sheets()
vps[2].param.mangle = True
rec = run_script(doc, Recorder(keep_fields(new_prefix=u"X"),
                               selected=[100]))
check("read back: a different number rolls back",
      doc.numbers()[:3] == [u"1", u"2", u"3"] and
      u"read back" in rec.text(), (doc.numbers(), rec.text()))

# 7. The commit coming back rolled back.
doc, vps = two_sheets(commit_status="RolledBack")
rec = run_script(doc, Recorder(keep_fields(new_prefix=u"X"),
                               selected=[100]))
check("rejected: reported, not claimed as done",
      u"rejected" in rec.text() and not rec.printed and
      doc.numbers()[0] == u"1", rec.text())

# 8. Cancel, and nothing changing.
doc, vps = two_sheets()
rec = run_script(doc, Recorder(None, selected=[100]))
check("cancel: no transaction, no alert",
      doc.log == [] and not rec.alerts, rec.alerts)
rec = run_script(doc, Recorder(keep_fields(), selected=[100]))
check("no change: said so, no transaction",
      doc.log == [] and u"No detail number would change" in rec.text())

# 9. Read only and checked out viewports are left out and listed.
doc, vps = two_sheets()
vps[0].param.IsReadOnly = True
doc.IsWorkshared = True
doc.owned = (2,)
rec = run_script(doc, Recorder(keep_fields(new_prefix=u"X"),
                               selected=[100]))
check("skipped: only the usable one goes to the window",
      rec.window and rec.window.olds == [u"3"], rec.window and
      rec.window.olds)
check("skipped: the others untouched, the usable one changed",
      doc.numbers()[:3] == [u"1", u"2", u"X3"], doc.numbers())
check("skipped: both listed with their reason",
      u"read only" in rec.text() and u"another user" in rec.text(),
      rec.text())

# 10. No placed views at all.
rec = run_script(FakeDoc(), Recorder(keep_fields()))
check("empty model: said so", u"No views are placed" in rec.text(),
      rec.text())

# --------------------------------------------------------------------------

def _raises(call):
    try:
        call()
    except Exception:
        return True
    return False


check("harness: the fake refuses a duplicate on one sheet",
      _raises(lambda: two_sheets()[1][0].param.Set(u"2")))
check("harness: ...and allows one on another sheet",
      not _raises(lambda: two_sheets()[1][0].param.Set(u"5")))

failed = [entry for entry in results if not entry[1]]
for name, ok, detail in results:
    if not ok:
        print(u"FAIL  {0}{1}".format(
            name, u"  [{0}]".format(detail) if detail else u""))
print(u"{0} checks, {1} passed, {2} failed".format(
    len(results), len(results) - len(failed), len(failed)))
sys.exit(1 if failed else 0)
