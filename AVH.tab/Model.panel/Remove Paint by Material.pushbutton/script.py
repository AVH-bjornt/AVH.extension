# -*- coding: utf-8 -*-
"""Remove paint by material, from every face in the model.

Revit's own Remove Paint tool works one face at a time. This reads every
painted face in the model, lists the materials painted on them with how
many faces and elements carry each, and removes the paint of the
materials ticked, from every face. The faces go back to showing the
element's own material.

Painted faces are found by walking each model element's geometry and
asking Document.IsPainted of every face, and of every region of a split
face, since each region carries its own paint. Loaded component families
cannot be painted in a project (Revit help: only in the Family Editor,
except columns), so their shared geometry is asked too but normally has
nothing; a face Revit will not answer for is skipped.

Nothing is written until a dry run has been printed: the whole removal
is done in a transaction that is rolled back, so the report says, element
by element, what Revit actually accepted. Only then does it ask.

Each element is cleaned in its own sub-transaction and read back: its
geometry is walked again and any face still painted with a chosen
material fails that element, which is left exactly as it was. The
others are cleaned.

Left out and listed: elements in a group (painting is per instance and
Revit's group rules are not worth risking; remove it in Edit Group) and
elements checked out by another user.

## Unverified

Tested against a fake Revit only. Not yet run in Revit:
Document.IsPainted, Document.GetPaintedMaterial and Document.RemovePaint
on faces from Element.get_Geometry with ComputeReferences, Face.HasRegions
and Face.GetRegions on a split face, IsPainted on faces from
GeometryInstance.GetInstanceGeometry (expected to be refused or False),
the faces read again after Regenerate for the read back, and
forms.ProgressBar during the scan.
"""

__title__ = "Remove Paint\nby Material"
__author__ = "AVH"
__doc__ = "Remove painted materials from every face in the model. Lists the materials painted on faces, with how many faces and elements carry each; tick one or more and their paint is removed from all faces. Prints a dry run and asks before writing."

import os
import sys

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
from avh_paint import model                       # noqa: E402
from avh_schedules.compat import element_id_int, to_text  # noqa: E402

output = script.get_output()
logger = script.get_logger()

TITLE = u"Remove Paint by Material"
MAX_LISTED = 300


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


def committed(status):
    expected = getattr(DB.TransactionStatus, "Committed", None)
    return True if expected is None else status == expected


# -- reading -------------------------------------------------------------

def geometry_options():
    options = DB.Options()
    try:
        options.ComputeReferences = True
    except BaseException as exc:
        logger.debug(to_text(exc))
    return options


def faces_of(element, options):
    """Every face of the element's geometry, and every region of a split
    face, one level of nested instance geometry included."""
    found = []
    geometry = safe(lambda: element.get_Geometry(options))
    if geometry is None:
        return found
    stack = list(safe(lambda: list(geometry), []))
    while stack:
        item = stack.pop(0)
        if isinstance(item, DB.GeometryInstance):
            stack.extend(safe(lambda: list(item.GetInstanceGeometry()), []))
            continue
        if not isinstance(item, DB.Solid):
            continue
        for face in safe(lambda: list(item.Faces), []):
            found.append(face)
            if safe(lambda: face.HasRegions, False):
                found.extend(safe(lambda: list(face.GetRegions()), []))
    return found


def painted_faces(doc, element, options):
    """[(face, material id)] for every painted face of the element."""
    found = []
    for face in faces_of(element, options):
        if not safe(lambda: doc.IsPainted(element.Id, face), False):
            continue
        ident = element_id_int(safe(
            lambda: doc.GetPaintedMaterial(element.Id, face)))
        if ident is None or ident < 0:
            continue
        found.append((face, ident))
    return found


def in_group(element):
    return element_id_int(safe(lambda: element.GroupId)) not in (None, -1)


def owned_by_someone_else(doc, element):
    if not safe(lambda: doc.IsWorkshared, False):
        return False
    status = safe(lambda: DB.WorksharingUtils.GetCheckoutStatus(
        doc, element.Id))
    return status is not None and status == \
        DB.CheckoutStatus.OwnedByOtherUser


def model_elements(doc):
    collector = DB.FilteredElementCollector(doc).WhereElementIsNotElementType()
    found = []
    for element in collector:
        category = safe(lambda: element.Category)
        if category is None:
            continue
        if safe(lambda: category.CategoryType) != DB.CategoryType.Model:
            continue
        found.append(element)
    return found


class Progress(object):
    """pyRevit's progress bar if it can be had, nothing if not."""

    def __init__(self, total):
        self.total = total
        self.bar = None
        try:
            bar = forms.ProgressBar(title=TITLE + u": reading faces",
                                    cancellable=True)
            bar.__enter__()
            self.bar = bar
        except BaseException as exc:
            logger.debug(to_text(exc))

    def step(self, index):
        if self.bar is not None and index % 50 == 0:
            safe(lambda: self.bar.update_progress(index, self.total))

    @property
    def cancelled(self):
        return bool(self.bar is not None and
                    safe(lambda: self.bar.cancelled, False))

    def close(self):
        if self.bar is not None:
            safe(lambda: self.bar.__exit__(None, None, None))


def read_element(doc, element, painted):
    faces = {}
    for _face, ident in painted:
        faces[ident] = faces.get(ident, 0) + 1
    return model.PaintedElement(
        element_id_int(element.Id),
        safe(lambda: element.Category.Name, u""),
        safe(lambda: element.Name, u""),
        faces,
        grouped=in_group(element),
        owned_by_other=owned_by_someone_else(doc, element))


def scan(doc):
    """Every element with a painted face, as model records. None when the
    person cancelled the scan."""
    options = geometry_options()
    elements = model_elements(doc)
    progress = Progress(len(elements))
    records = []
    try:
        for index, element in enumerate(elements):
            progress.step(index)
            if progress.cancelled:
                return None
            painted = painted_faces(doc, element, options)
            if painted:
                records.append(read_element(doc, element, painted))
    finally:
        progress.close()
    return records


def material_names(doc, records):
    names = {}
    for record in records:
        for ident in record.faces:
            if ident not in names:
                names[ident] = to_text(safe(
                    lambda: doc.GetElement(DB.ElementId(ident)).Name, u""))
    return names


# -- choosing ------------------------------------------------------------

def choose_materials(rows):
    """The material ids ticked, as a set. Empty when cancelled."""
    by_label = dict((model.material_label(row), row.ident) for row in rows)
    labels = [model.material_label(row) for row in rows]
    answer = forms.SelectFromList.show(
        labels, multiselect=True,
        title=TITLE + u": remove the paint of which materials?",
        button_name=u"Remove this paint")
    if not answer:
        return set()
    if not isinstance(answer, list):
        answer = [answer]
    return set(by_label[to_text(text)] for text in answer
               if to_text(text) in by_label)


# -- removing ------------------------------------------------------------

def clean(doc, element, wanted, options):
    """Remove the wanted paint from the element and read it back.
    Returns the number of faces cleaned; raises with the reason."""
    targets = [face for face, ident in painted_faces(doc, element, options)
               if ident in wanted]
    if not targets:
        raise RuntimeError(u"no face painted with the chosen material(s) "
                           u"was found on it")
    for face in targets:
        doc.RemovePaint(element.Id, face)
    doc.Regenerate()
    left = [face for face, ident in painted_faces(doc, element, options)
            if ident in wanted]
    if left:
        raise RuntimeError(u"Revit kept the paint on {0} of its {1} "
                           u"face(s)".format(len(left), len(targets)))
    return len(targets)


class Outcome(object):
    def __init__(self, record):
        self.record = record
        self.faces = None
        self.why = u""


def run_removal(doc, records, wanted, keep):
    """Clean every element. With keep False everything is rolled back at
    the end: that is the dry run. Returns (outcomes, problem, warnings)."""
    options = geometry_options()
    guard = WriteGuard()
    transaction = DB.Transaction(doc, TITLE)
    guard_transaction(transaction, guard)
    transaction.Start()
    outcomes = []
    try:
        for record in records:
            outcome = Outcome(record)
            outcomes.append(outcome)
            element = doc.GetElement(DB.ElementId(record.ident))
            if element is None:
                outcome.why = u"it is no longer in the model"
                continue
            sub = DB.SubTransaction(doc)
            sub.Start()
            try:
                outcome.faces = clean(doc, element, wanted, options)
            except BaseException as exc:
                sub.RollBack()
                outcome.faces = None
                outcome.why = to_text(exc) or u"Revit refused"
                continue
            if not committed(sub.Commit()):
                outcome.faces = None
                outcome.why = u"Revit rolled this element back"
    except BaseException as exc:
        transaction.RollBack()
        logger.error(to_text(exc))
        return outcomes, u"Nothing was changed: " + to_text(exc), []
    if not keep:
        transaction.RollBack()
        return outcomes, u"", guard.warnings
    if not any(outcome.faces for outcome in outcomes):
        transaction.RollBack()
        return outcomes, u"", []
    status = transaction.Commit()
    if not committed(status):
        said = u""
        if guard.errors:
            said = u" Revit said: " + u" / ".join(guard.errors)
        return outcomes, (u"Revit rejected the change, so no paint was "
                          u"removed ({0}).{1}".format(to_text(status),
                                                      said)), []
    return outcomes, u"", guard.warnings


# -- report --------------------------------------------------------------

def link(ident):
    try:
        return output.linkify(DB.ElementId(ident))
    except BaseException:
        return to_text(ident)


def table_cell(text):
    text = to_text(text).replace(u"|", u"/")
    text = text.replace(u"\r", u" ").replace(u"\n", u" ").strip()
    return text or u"-"


def report(heading, outcomes, left_out, wanted, names, done, warnings=()):
    cleaned = [o for o in outcomes if o.faces]
    faces = sum(o.faces for o in cleaned)
    chosen = sorted((model.material_name(names, ident) for ident in wanted),
                    key=model.natural)
    lines = [u"### {0}: {1}".format(heading, table_cell(u", ".join(chosen))),
             u"{0} face(s) on {1} of {2} element(s) {3}.".format(
                 faces, len(cleaned), len(outcomes),
                 u"cleaned" if done else u"can be cleaned")]
    output.print_md(u"\n".join(lines))
    if outcomes:
        table = [u"| Element | Category | Material | Faces | Result |",
                 u"| :--- | :--- | :--- | :--- | :--- |"]
        for outcome in outcomes[:MAX_LISTED]:
            record = outcome.record
            if outcome.faces:
                result = u"paint removed" if done else u"paint will go"
                count = outcome.faces
            else:
                result = u"stays: " + outcome.why
                count = model.wanted_faces(record, wanted)
            table.append(u"| {0} {1} | {2} | {3} | {4} | {5} |".format(
                link(record.ident), table_cell(record.name),
                table_cell(record.category),
                table_cell(model.materials_text(record, wanted, names)),
                count, table_cell(result)))
        output.print_md(u"\n".join(table))
        if len(outcomes) > MAX_LISTED:
            output.print_md(u"_and {0} more_".format(
                len(outcomes) - MAX_LISTED))
    if left_out:
        output.print_md(u"**Left out ({0}):**\n\n".format(len(left_out)) +
                        u"\n".join(u"- {0} {1}: {2}".format(
                            link(record.ident),
                            table_cell(model.element_label(record)), reason)
                            for record, reason in left_out))
    if warnings:
        output.print_md(u"**Revit warned:**\n\n" + u"\n".join(
            u"- {0}".format(text) for text in sorted(set(warnings))))


def confirm(message, yes_label):
    """True only on an explicit yes. A broken dialog stops the run."""
    try:
        answer = forms.alert(message, title=TITLE,
                             options=[yes_label, u"Cancel"])
    except BaseException as exc:
        logger.error(to_text(exc))
        return False
    return answer == yes_label


# -- run -----------------------------------------------------------------

def run():
    doc = revit.doc
    if doc is None:
        forms.alert(u"No active Revit document.", title=TITLE)
        return
    if safe(lambda: doc.IsFamilyDocument, False):
        forms.alert(u"This works on a project. In the Family Editor, use "
                    u"Modify > Remove Paint.", title=TITLE)
        return

    records = scan(doc)
    if records is None:
        return
    if not records:
        forms.alert(u"No painted faces were found in this model.",
                    title=TITLE)
        return
    names = material_names(doc, records)
    wanted = choose_materials(model.tally(records, names))
    if not wanted:
        return

    removable, left_out = model.split(records, wanted)
    if not removable:
        report(u"Nothing can be cleaned of", [], left_out, wanted, names,
               False)
        forms.alert(u"Every element painted with that material is left "
                    u"out; the output window says why.", title=TITLE)
        return

    dry, problem, _warnings = run_removal(doc, removable, wanted, False)
    if problem:
        forms.alert(problem, title=TITLE)
        return
    report(u"Dry run, nothing written yet. Remove the paint of", dry,
           left_out, wanted, names, False)
    ready = [o.record for o in dry if o.faces]
    if not ready:
        forms.alert(u"Revit would not remove the paint from any of the "
                    u"elements; the output window says why for each.",
                    title=TITLE)
        return

    faces = sum(o.faces for o in dry if o.faces)
    chosen = sorted((model.material_name(names, ident) for ident in wanted),
                    key=model.natural)
    message = (u"Remove the paint of {0} from {1} face(s) on {2} "
               u"element(s)?\n\nThe faces go back to showing each "
               u"element's own material.".format(
                   u", ".join(chosen), faces, len(ready)))
    stays = len(dry) - len(ready)
    if stays or left_out:
        message += (u"\n\n{0} element(s) keep their paint (listed in the "
                    u"output window).".format(stays + len(left_out)))
    if not confirm(message, u"Remove the paint"):
        return

    outcomes, problem, warnings = run_removal(doc, ready, wanted, True)
    if problem:
        forms.alert(problem, title=TITLE)
        return
    # Elements the dry run already showed cannot be cleaned stay in the
    # final table, so it is a complete record on its own.
    final = outcomes + [o for o in dry if not o.faces]
    final.sort(key=lambda o: model.sort_key(o.record))
    report(u"Paint removed", final, left_out, wanted, names, True, warnings)
    # Only an element that passed the dry run and then failed is news.
    stayed = [o for o in outcomes if not o.faces]
    if stayed:
        forms.alert(u"{0} element(s) cleaned, but {1} that passed the dry "
                    u"run kept their paint; the output window says why."
                    .format(len(outcomes) - len(stayed), len(stayed)),
                    title=TITLE)


if __name__ == "__main__":
    run()
