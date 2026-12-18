# -*- coding: utf-8 -*-
"""Change the Detail Number of many placed views at once.

Choose the views first, any mix of:

    viewports selected on a sheet
    views selected in the Project Browser (each one's viewport)
    sheets selected in the Project Browser (every viewport on them)

or run with nothing selected and tick placed views in a list, by sheet
(with a sheet collection dropdown when the model has collections).

A window like Rename Views' then shows every chosen view with its
current Detail Number split into prefix + field + suffix. Type a new
field per row, change the prefix or suffix for all at once, or number
the fields from 1 (01, 101, A) with "Start again on each sheet" ticked
so each sheet counts from the start. The new number of each row shows
as you type, in red with the reason if Revit would refuse it: empty, or
a number another view on the same sheet has or would get.

## Writing

One transaction, two passes: every changing viewport first gets a
temporary number, then its new one, so numbers can trade places on a
sheet (1 and 2 become 2 and 1). Every Set result is checked and every
number read back; if Revit refuses one, one reads back different, or
the commit comes back rolled back, nothing is changed and the dialog
says which view. Numbers that already match are not written.

Left out, and listed: viewports whose Detail Number is read only, and
viewports checked out by another user.

## Unverified

Tested against a fake Revit only. Not yet seen in Revit: the window's
new restart tick box, VIEWPORT_DETAIL_NUMBER Set and AsString on a
viewport, what Revit does when a duplicate number is set mid-transaction
(raise, or return False: both are caught), and the failure
preprocessor on this transaction.
"""

__title__ = "Renumber\nDetails"
__author__ = "AVH"
__doc__ = "Change the Detail Number of many placed views at once: choose viewports, views or sheets, then edit them in a Rename Views style window. Each sheet can be numbered from 1 on its own, and numbers can trade places."

import os
import sys
import uuid

_EXT_DIR = os.path.dirname(os.path.abspath(__file__))
while not os.path.isdir(os.path.join(_EXT_DIR, "lib")):
    _PARENT = os.path.dirname(_EXT_DIR)
    if _PARENT == _EXT_DIR:
        break
    _EXT_DIR = _PARENT
_LIB_DIR = os.path.join(_EXT_DIR, "lib")
if _LIB_DIR not in sys.path:
    sys.path.insert(0, _LIB_DIR)

from pyrevit import revit, DB, forms, script      # noqa: E402
from avh_detailnum import model                   # noqa: E402
from avh_rename.model import affixes, field_of    # noqa: E402
from avh_viewports import picker                  # noqa: E402
from avh_schedules.compat import element_id_int, to_text  # noqa: E402

output = script.get_output()
logger = script.get_logger()

TITLE = u"Renumber Details"
MAX_LISTED = 100


def safe(call, default=None):
    try:
        return call()
    except BaseException as exc:
        logger.debug(to_text(exc))
        return default


class WriteGuard(DB.IFailuresPreprocessor):
    """Warnings are recorded and dismissed, errors roll the run back.

    Inherited alone: mixing IFailuresPreprocessor with another base class
    breaks the method resolution order and the method never runs.
    """

    def __init__(self):
        self.warnings = []
        self.errors = []

    def PreprocessFailures(self, accessor):
        try:
            for failure in list(accessor.GetFailureMessages()):
                text = to_text(safe(lambda: failure.GetDescriptionText(),
                                    u"?"))
                if failure.GetSeverity() == DB.FailureSeverity.Warning:
                    self.warnings.append(text)
                    accessor.DeleteWarning(failure)
                else:
                    self.errors.append(text)
            if self.errors:
                return DB.FailureProcessingResult.ProceedWithRollBack
        except BaseException as exc:
            self.errors.append(to_text(exc))
            return DB.FailureProcessingResult.ProceedWithRollBack
        return DB.FailureProcessingResult.Continue


def guard_transaction(transaction, guard):
    try:
        options = transaction.GetFailureHandlingOptions()
        options = options.SetFailuresPreprocessor(guard)
        options = options.SetClearAfterRollback(True)
        transaction.SetFailureHandlingOptions(options)
        return True
    except BaseException as exc:
        logger.debug(to_text(exc))
        return False


def commit_checked(transaction):
    status = transaction.Commit()
    committed = getattr(DB.TransactionStatus, "Committed", None)
    return (True if committed is None else status == committed), status


# -- reading -------------------------------------------------------------

class Placed(object):
    """One viewport, read once."""

    def __init__(self, doc, viewport):
        self.viewport = viewport
        self.ident = element_id_int(viewport.Id)
        self.sheet = doc.GetElement(viewport.SheetId)
        self.view = doc.GetElement(viewport.ViewId)
        self.sheet_key = element_id_int(viewport.SheetId)
        self.view_key = element_id_int(viewport.ViewId)
        self.sheet_number = to_text(safe(lambda: self.sheet.SheetNumber,
                                         u"?"))
        self.view_name = to_text(safe(lambda: self.view.Name, u"?"))
        self.parameter = safe(lambda: viewport.get_Parameter(
            DB.BuiltInParameter.VIEWPORT_DETAIL_NUMBER))
        self.number = read_number(self.parameter)
        self.label = model.label(
            self.sheet_number, safe(lambda: self.sheet.Name, u""),
            self.view_name)
        self.kind = u"{0}  {1}".format(self.sheet_number, self.view_name)
        self.collection = picker.collection_name(doc, self.sheet)
        self.order = (model.natural_key(self.sheet_number),
                      model.natural_key(self.number), self.ident)


def read_number(parameter):
    if parameter is None:
        return u""
    return to_text(safe(lambda: parameter.AsString(), u"") or u"")


def placed_views(doc):
    found = []
    for viewport in DB.FilteredElementCollector(doc).OfClass(DB.Viewport):
        try:
            found.append(Placed(doc, viewport))
        except BaseException as exc:
            logger.debug(to_text(exc))
    found.sort(key=lambda p: p.order)
    labels = {}
    for item in found:
        labels.setdefault(item.label, []).append(item)
    for same in labels.values():
        if len(same) > 1:
            for item in same:
                item.label = u"{0}  [{1}]".format(item.label, item.ident)
    return found


def selected(doc, found):
    """The placed views behind the selection: viewports themselves, views
    by their viewport, sheets by every viewport on them."""
    ids = safe(lambda: list(revit.uidoc.Selection.GetElementIds()), [])
    keys = set(element_id_int(i) for i in ids)
    chosen = [p for p in found
              if p.ident in keys or p.view_key in keys or
              p.sheet_key in keys]
    chosen.sort(key=lambda p: p.order)
    return chosen


def pick(found):
    return picker.pick(forms, found, True,
                       TITLE + u": tick the placed views to renumber",
                       u"Renumber ticked")


def owned_by_someone_else(doc, element):
    if not safe(lambda: doc.IsWorkshared, False):
        return False
    status = safe(lambda: DB.WorksharingUtils.GetCheckoutStatus(
        doc, element.Id))
    return status is not None and status == \
        DB.CheckoutStatus.OwnedByOtherUser


def usable(doc, chosen):
    """(kept, skipped): skipped holds (placed, reason)."""
    kept, skipped = [], []
    for item in chosen:
        if item.parameter is None:
            skipped.append((item, u"has no Detail Number"))
        elif safe(lambda: item.parameter.IsReadOnly, True):
            skipped.append((item, u"its Detail Number is read only"))
        elif owned_by_someone_else(doc, item.viewport):
            skipped.append((item, u"checked out by another user"))
        else:
            kept.append(item)
    return kept, skipped


def ask(chosen, prefix, suffix, fields, evaluate):
    """The window, kept behind one function so the harness can stand in
    for it."""
    from avh_rename import window
    return window.ask(
        [item.kind for item in chosen], [item.number for item in chosen],
        prefix, suffix, fields, evaluate,
        title=TITLE,
        headings=(u"Sheet  View", u"Current number", u"Field",
                  u"New number"),
        action=u"Renumber", word=u"number",
        groups=[item.sheet_key for item in chosen])


# -- writing -------------------------------------------------------------

def set_checked(item, value):
    """Set and read back. u"" when it held, otherwise why not."""
    if item.parameter.Set(value) is False:
        return u"Revit refused {0} for {1}".format(value, item.label)
    got = read_number(item.parameter)
    if got != value:
        return u"{0} read back as {1} instead of {2}".format(
            item.label, got or u"(empty)", value)
    return u""


def write(doc, changes):
    """Write every (placed, row). Returns (why, warnings): why is u""
    when it committed."""
    token = uuid.uuid4().hex[:8]
    guard = WriteGuard()
    transaction = DB.Transaction(doc, TITLE)
    guard_transaction(transaction, guard)
    transaction.Start()
    current = None
    try:
        for index, (item, row) in enumerate(changes):
            current = item
            why = set_checked(item, model.temporary_number(index, token))
            if why:
                transaction.RollBack()
                return why + u", so nothing was changed.", []
        for item, row in changes:
            current = item
            why = set_checked(item, row.new)
            if why:
                transaction.RollBack()
                return why + u", so nothing was changed.", []
        current = None
    except BaseException as exc:
        transaction.RollBack()
        where = u" at {0}".format(current.label) if current else u""
        logger.error(to_text(exc))
        return (u"Revit refused a number{0}, so nothing was changed: "
                u"{1}".format(where, to_text(exc))), []
    ok, status = commit_checked(transaction)
    if not ok:
        said = u""
        if guard.errors:
            said = u" Revit said: " + u" / ".join(guard.errors)
        return (u"Revit rejected the change, so nothing was changed "
                u"({0}).{1}".format(to_text(status), said)), []
    return u"", guard.warnings


# -- report --------------------------------------------------------------

def link(item):
    try:
        return output.linkify(item.viewport.Id)
    except BaseException:
        return to_text(item.ident)


def report(changes, skipped, warnings):
    cell = model.table_cell
    lines = [u"### {0}".format(TITLE),
             u"{0} detail number(s) changed.".format(len(changes)), u"",
             u"| Viewport | Sheet | View | Was | Now |",
             u"| :--- | :--- | :--- | :--- | :--- |"]
    for item, row in changes[:MAX_LISTED]:
        lines.append(u"| {0} | {1} | {2} | {3} | {4} |".format(
            link(item), cell(item.sheet_number), cell(item.view_name),
            cell(row.old), cell(row.new)))
    if len(changes) > MAX_LISTED:
        lines.append(u"| ... | {0} more | | | |".format(
            len(changes) - MAX_LISTED))
    output.print_md(u"\n".join(lines))
    print_skipped(skipped)
    if warnings:
        output.print_md(u"\n".join(
            [u"Revit warned during the change:", u"",
             u"| Warning |", u"| :--- |"] +
            [u"| {0} |".format(cell(w)) for w in warnings]))


def print_skipped(skipped):
    if not skipped:
        return
    cell = model.table_cell
    lines = [u"Left out:", u"", u"| Viewport | Placed view | Why |",
             u"| :--- | :--- | :--- |"]
    for item, reason in skipped:
        lines.append(u"| {0} | {1} | {2} |".format(
            link(item), cell(item.label), cell(reason)))
    output.print_md(u"\n".join(lines))


# -- run -----------------------------------------------------------------

def run():
    doc = revit.doc
    if doc is None:
        forms.alert(u"No active Revit document.", title=TITLE)
        return
    found = placed_views(doc)
    if not found:
        forms.alert(u"No views are placed on sheets in this model.",
                    title=TITLE)
        return

    chosen = selected(doc, found) or pick(found)
    if not chosen:
        return
    chosen.sort(key=lambda p: p.order)
    chosen, skipped = usable(doc, chosen)
    if not chosen:
        forms.alert(u"None of the chosen views can be renumbered:\n" +
                    u"\n".join(u"{0}: {1}".format(i.label, r)
                               for i, r in skipped[:20]), title=TITLE)
        return

    chosen_ids = set(item.ident for item in chosen)
    sheets = set(item.sheet_key for item in chosen)
    taken = [(p.sheet_key, p.number) for p in found
             if p.sheet_key in sheets and p.ident not in chosen_ids]
    pairs = [(item.number, item.sheet_key) for item in chosen]

    def evaluate(prefix, suffix, fields):
        return model.plan(pairs, prefix, suffix, fields, taken)

    prefix, suffix = affixes([item.number for item in chosen])
    fields = [field_of(item.number, prefix, suffix) for item in chosen]
    answer = ask(chosen, prefix, suffix, fields, evaluate)
    if answer is None:
        return

    rows = evaluate(*answer)
    stopped = model.blocking(rows)
    if stopped:
        forms.alert(u"Nothing was changed: \"{0}\" cannot be used, "
                    u"{1}.".format(stopped[0].new, stopped[0].problem),
                    title=TITLE)
        return
    changes = [(item, row) for item, row in zip(chosen, rows) if row.changes]
    if not changes:
        forms.alert(u"No detail number would change.", title=TITLE)
        print_skipped(skipped)
        return

    why, warnings = write(doc, changes)
    if why:
        forms.alert(why, title=TITLE)
        return
    report(changes, skipped, warnings)


if __name__ == "__main__":
    run()
