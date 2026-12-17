# -*- coding: utf-8 -*-
"""
Runs the real Remove Paint by Material script against a mocked Revit.

The fake behaves the way Revit is documented to:

- paint belongs to a face of an element: IsPainted, GetPaintedMaterial
  and RemovePaint take the element's id and a Face, and get_Geometry
  hands out new Face objects every call, standing for the same faces;
- a split face has regions, each painted on its own;
- a face of shared family geometry (GeometryInstance) is not the
  element's own, and IsPainted refuses it;
- an annotation element has no geometry and raises when asked;
- a transaction or sub-transaction rolled back, or a commit that comes
  back RolledBack, puts all paint back;
- at commit a configured warning or error is posted. With a failures
  preprocessor attached they go through it; without one each is
  recorded as a dialog Revit would have shown. `doc.dialogs` must stay
  empty.

At the end the script is run again with its safety lines taken out one
at a time (in memory, nothing written), and each such mutation has to
make at least one check fail.

Run outside Revit:

    python test_remove_paint_harness.py    (-v: how many checks each
                                            mutation fails)
"""

import io
import os
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "lib"))

SCRIPT = os.path.join(HERE, "AVH.tab", "Model.panel",
                      "Remove Paint by Material.pushbutton", "script.py")
SOURCE = io.open(SCRIPT, encoding="utf-8").read()

from avh_paint import model             # noqa: E402

results = []


def check(name, condition, detail=""):
    results.append((name, bool(condition), detail))


class Namespace(object):
    def __init__(self, **kwargs):
        for key, value in kwargs.items():
            setattr(self, key, value)


# --------------------------------------------------------------------------
# The fake Revit
# --------------------------------------------------------------------------

class FakeId(object):
    def __init__(self, value):
        self.Value = value

    def __eq__(self, other):
        return isinstance(other, FakeId) and other.Value == self.Value

    def __ne__(self, other):
        return not self.__eq__(other)

    def __hash__(self):
        return hash(self.Value)


INVALID = FakeId(-1)


class FakeOptions(object):
    def __init__(self):
        self.ComputeReferences = False


class FakeFace(object):
    """A new object per get_Geometry call, like Revit's, standing for the
    face `key` of its element."""

    def __init__(self, owner, key, regions=()):
        self.owner = owner
        self.key = key
        self.region_keys = list(regions)

    @property
    def HasRegions(self):
        return bool(self.region_keys)

    def GetRegions(self):
        return [FakeFace(self.owner, key) for key in self.region_keys]


class FakeSolid(object):
    def __init__(self, faces):
        self.Faces = faces


class FakeGeometryInstance(object):
    def __init__(self, faces):
        self.faces = faces

    def GetInstanceGeometry(self):
        return [FakeSolid(self.faces)]


class FakeMaterial(object):
    def __init__(self, doc, name):
        doc.next_id += 1
        self.Id = FakeId(doc.next_id)
        self.Name = name
        self.Category = None
        doc.elements.append(self)


MODEL = "Model"
ANNOTATION = "Annotation"


class FakeElement(object):
    """`faces` is a list of face keys, or (key, [region keys]) for a split
    face. `shared` faces come through a GeometryInstance."""

    def __init__(self, doc, category, name, faces=(), shared=(),
                 kind=MODEL, grouped=False):
        doc.next_id += 1
        self.doc = doc
        self.Id = FakeId(doc.next_id)
        self.Category = Namespace(Name=category, CategoryType=kind)
        self.Name = name
        self.face_specs = list(faces)
        self.shared = list(shared)
        self.GroupId = FakeId(900) if grouped else INVALID
        doc.elements.append(self)

    def get_Geometry(self, options):
        if self.Category.CategoryType != MODEL:
            raise Exception("no geometry")
        items = []
        if self.face_specs:
            faces = []
            for spec in self.face_specs:
                if isinstance(spec, tuple):
                    faces.append(FakeFace(self, spec[0], spec[1]))
                else:
                    faces.append(FakeFace(self, spec))
            items.append(FakeSolid(faces))
        if self.shared:
            items.append(FakeGeometryInstance(
                [FakeFace(None, key) for key in self.shared]))
        items.append(Namespace(kind="curve"))
        return items


class FakeDoc(object):
    def __init__(self, commit_status="Committed", commit_error=None,
                 commit_warning=None, workshared=False):
        self.elements = []
        self.next_id = 100
        self.paint = {}
        self.commit_status = commit_status
        self.commit_error = commit_error
        self.commit_warning = commit_warning
        self.IsWorkshared = workshared
        self.IsFamilyDocument = False
        self.owned = set()
        self.refuse = set()       # element ids RemovePaint raises on
        self.sticky = set()       # element ids RemovePaint quietly ignores
        self.half = set()         # element ids refused after one face,
                                  # once the dry run is over
        self.removed = {}
        self.log = []
        self.dialogs = []

    def material(self, name):
        return FakeMaterial(self, name)

    def element(self, *args, **kwargs):
        return FakeElement(self, *args, **kwargs)

    def put(self, element, key, material):
        self.paint[(element.Id.Value, key)] = material.Id.Value

    def painted(self, element, key):
        return self.paint.get((element.Id.Value, key))

    def _key(self, element_id, face):
        if face.owner is None or face.owner.Id != element_id:
            raise Exception("The face does not belong to the element")
        return (element_id.Value, face.key)

    def IsPainted(self, element_id, face):
        return self._key(element_id, face) in self.paint

    def GetPaintedMaterial(self, element_id, face):
        value = self.paint.get(self._key(element_id, face))
        return INVALID if value is None else FakeId(value)

    def RemovePaint(self, element_id, face):
        key = self._key(element_id, face)
        if element_id.Value in self.refuse:
            raise Exception("Revit segir nei")
        if element_id.Value in self.sticky:
            return
        if element_id.Value in self.half and "rollback" in self.log:
            done = self.removed.get(element_id.Value, 0)
            if done:
                raise Exception("Revit gafst upp")
            self.removed[element_id.Value] = done + 1
        self.paint.pop(key, None)

    def GetElement(self, element_id):
        for element in self.elements:
            if element.Id == element_id:
                return element
        return None

    def Regenerate(self):
        pass

    def snapshot(self):
        return dict(self.paint)

    def restore(self, saved):
        self.paint = dict(saved)

    def failures(self):
        found = []
        if self.commit_warning:
            found.append(("Warning", self.commit_warning))
        if self.commit_error:
            found.append(("Error", self.commit_error))
        return found


class FakeFailure(object):
    def __init__(self, severity, text):
        self.severity = severity
        self.text = text

    def GetSeverity(self):
        return self.severity

    def GetDescriptionText(self):
        return self.text


class FakeAccessor(object):
    def __init__(self, failures):
        self.failures = list(failures)

    def GetFailureMessages(self):
        return list(self.failures)

    def DeleteWarning(self, failure):
        if failure.severity != "Warning":
            raise Exception("only warnings can be deleted")
        self.failures.remove(failure)


class FakeHandling(object):
    def __init__(self):
        self.preprocessor = None

    def SetFailuresPreprocessor(self, preprocessor):
        self.preprocessor = preprocessor
        return self

    def SetClearAfterRollback(self, value):
        return self


class FakeTransaction(object):
    def __init__(self, doc, name):
        self.doc = doc
        self.options = FakeHandling()

    def GetFailureHandlingOptions(self):
        return self.options

    def SetFailureHandlingOptions(self, options):
        self.options = options

    def Start(self):
        self.saved = self.doc.snapshot()
        self.doc.log.append("start")

    def RollBack(self):
        self.doc.restore(self.saved)
        self.doc.log.append("rollback")

    def Commit(self):
        self.doc.log.append("commit")
        failures = [FakeFailure(s, t) for s, t in self.doc.failures()]
        guard = self.options.preprocessor
        if failures and guard is not None:
            accessor = FakeAccessor(failures)
            answer = guard.PreprocessFailures(accessor)
            if answer == "ProceedWithRollBack":
                self.RollBack()
                return "RolledBack"
            failures = accessor.failures
        for failure in failures:
            self.doc.dialogs.append(failure.text)
        if any(f.severity == "Error" for f in failures):
            self.RollBack()
            return "RolledBack"
        if self.doc.commit_status != "Committed":
            self.RollBack()
        return self.doc.commit_status


class FakeSubTransaction(object):
    def __init__(self, doc):
        self.doc = doc

    def Start(self):
        self.saved = self.doc.snapshot()

    def RollBack(self):
        self.doc.restore(self.saved)
        self.doc.log.append("sub rollback")

    def Commit(self):
        return "Committed"


class FakeCollector(object):
    def __init__(self, doc):
        self.doc = doc

    def WhereElementIsNotElementType(self):
        return self

    def __iter__(self):
        return iter(list(self.doc.elements))


class Recorder(object):
    """Plays the person: `materials` are the names ticked in the list,
    `confirm` answers the dialog."""

    def __init__(self, materials=(u"Steinn",), confirm=True):
        self.materials = list(materials)
        self.confirm = confirm
        self.on_confirm = None
        self.alerts = []
        self.printed = []
        self.lists = []
        self.asked = None

    def select(self, labels, multiselect=False, title=u"", **kwargs):
        labels = list(labels)
        self.lists.append((title, labels))
        if not self.materials:
            return None
        return [label for label in labels
                if any(label.startswith(name + u"  (")
                       for name in self.materials)]

    def alert(self, message, options=None, **kwargs):
        if options:
            self.asked = message
            if self.on_confirm is not None:
                self.on_confirm()
            return options[0] if self.confirm else None
        self.alerts.append(message)

    def print_md(self, text):
        self.printed.append(text)

    def text(self):
        return u"\n".join(self.alerts + self.printed)


def run_script(doc, recorder, source=SOURCE):
    db = Namespace(
        ElementId=FakeId,
        Options=FakeOptions,
        Solid=FakeSolid,
        GeometryInstance=FakeGeometryInstance,
        CategoryType=Namespace(Model=MODEL, Annotation=ANNOTATION),
        FilteredElementCollector=FakeCollector,
        IFailuresPreprocessor=object,
        FailureSeverity=Namespace(Warning="Warning", Error="Error"),
        FailureProcessingResult=Namespace(
            Continue="Continue", ProceedWithRollBack="ProceedWithRollBack"),
        Transaction=FakeTransaction,
        SubTransaction=FakeSubTransaction,
        TransactionStatus=Namespace(Committed="Committed"),
        WorksharingUtils=Namespace(
            GetCheckoutStatus=lambda d, i: ("OwnedByOtherUser"
                                            if i.Value in d.owned
                                            else "Owned")),
        CheckoutStatus=Namespace(OwnedByOtherUser="OwnedByOtherUser"),
    )
    pyrevit = types.ModuleType("pyrevit")
    pyrevit.revit = Namespace(doc=doc)
    pyrevit.DB = db
    pyrevit.forms = Namespace(
        alert=recorder.alert,
        SelectFromList=Namespace(show=recorder.select))
    pyrevit.script = Namespace(
        get_output=lambda: Namespace(
            print_md=recorder.print_md,
            linkify=lambda element_id, **k: u"[{0}]".format(
                element_id.Value)),
        get_logger=lambda: Namespace(debug=lambda *a: None,
                                     error=lambda *a: None))
    stand_ins = {"pyrevit": pyrevit}
    sys.modules.update(stand_ins)
    try:
        code = compile(source, SCRIPT, "exec")
        exec(code, {"__name__": "__main__", "__file__": SCRIPT})
    except Exception as exc:
        recorder.alerts.append(u"<script raised {0!r}>".format(exc))
    finally:
        for name in stand_ins:
            sys.modules.pop(name, None)
    return recorder


def building(**kwargs):
    """A wall painted Steinn on two faces and Timbur on a third; a floor
    with a split face whose two regions are Steinn and Timbur; a column
    painted Steinn; a wall in a group and a roof checked out by someone
    else, both Steinn; an unpainted wall; a loaded door whose shared
    geometry Revit will not answer for; a tag with no geometry."""
    doc = FakeDoc(**kwargs)
    r = Namespace()
    r.steinn = doc.material(u"Steinn")
    r.timbur = doc.material(u"Timbur")
    r.gler = doc.material(u"Gler")             # in the model, not painted
    r.wall = doc.element(u"Veggir", u"Útveggur 300", faces=[1, 2, 3, 4])
    doc.put(r.wall, 1, r.steinn)
    doc.put(r.wall, 2, r.steinn)
    doc.put(r.wall, 3, r.timbur)
    r.floor = doc.element(u"Gólf", u"Plata 250",
                          faces=[1, (2, [21, 22])])
    doc.put(r.floor, 21, r.steinn)
    doc.put(r.floor, 22, r.timbur)
    r.column = doc.element(u"Súlur", u"Súla 300x300", faces=[1, 2])
    doc.put(r.column, 2, r.steinn)
    r.grouped = doc.element(u"Veggir", u"Innveggur 100", faces=[1],
                            grouped=True)
    doc.put(r.grouped, 1, r.steinn)
    r.roof = doc.element(u"Þök", u"Þak", faces=[1])
    doc.put(r.roof, 1, r.steinn)
    r.plain = doc.element(u"Veggir", u"Ómálaður", faces=[1, 2])
    r.door = doc.element(u"Hurðir", u"Hurð 900", shared=[1, 2])
    r.tag = doc.element(u"Merki", u"Tag", kind=ANNOTATION)
    return doc, r


def tables(rec):
    return [text for text in rec.printed if text.startswith(u"| Element")]


# --------------------------------------------------------------------------
# The checks
# --------------------------------------------------------------------------

def run_all(source=SOURCE):

    # -- 1. the list of painted materials --------------------------------

    doc, r = building()
    rec = run_script(doc, Recorder(materials=()), source)
    labels = rec.lists[0][1] if rec.lists else []
    check("list: painted materials listed in order, with face and "
          "element counts",
          labels == [u"Steinn  (6 faces on 5 elements)",
                     u"Timbur  (2 faces on 2 elements)"], labels)
    check("list: cancelled, nothing written", doc.log == [], doc.log)

    # -- 2. remove one material ------------------------------------------

    doc, r = building()
    before = dict(doc.paint)
    rec = Recorder()
    seen = {}
    rec.on_confirm = lambda: seen.update(
        paint=dict(doc.paint), printed=list(rec.printed))
    run_script(doc, rec, source)
    check("remove: dry run printed and nothing changed when asked",
          seen.get("paint") == before and
          any(u"Dry run" in text for text in seen.get("printed", [])),
          seen)
    check("remove: Steinn gone from the wall, floor region and column",
          doc.painted(r.wall, 1) is None and doc.painted(r.wall, 2) is None
          and doc.painted(r.floor, 21) is None and
          doc.painted(r.column, 2) is None, doc.paint)
    check("remove: Timbur kept, on the same wall and the other region",
          doc.painted(r.wall, 3) == r.timbur.Id.Value and
          doc.painted(r.floor, 22) == r.timbur.Id.Value, doc.paint)
    check("remove: rolled back once, committed once",
          doc.log == ["start", "rollback", "start", "commit"], doc.log)
    check("remove: no Revit dialog", doc.dialogs == [], doc.dialogs)
    check("remove: asked with the material and the face count",
          rec.asked and u"Steinn" in rec.asked and
          u"5 face(s) on 4 element(s)" in rec.asked, rec.asked)
    check("remove: the report counts the faces cleaned",
          any(u"5 face(s) on 4 of 4 element(s) cleaned" in text
              for text in rec.printed), rec.printed)

    # -- 3. the output table ---------------------------------------------

    found = tables(rec)
    final = found[-1] if found else u""
    rows = final.split(u"\n")
    check("table: printed whole, one print_md each",
          len(found) == 2 and len(rows) == 2 + 4, found)
    check("table: every column left aligned",
          len(rows) > 1 and rows[1] == u"| :--- | :--- | :--- | :--- | "
                                       u":--- |", rows[:2])
    check("table: every row as many columns as the header",
          rows and all(row.count(u"|") == rows[0].count(u"|")
                       for row in rows), rows)
    check("table: the floor's row names its category and Steinn only",
          any(u"Plata 250 | Gólf | Steinn | 1 | paint removed" in row
              for row in rows), rows)

    # -- 4. left out -----------------------------------------------------

    doc, r = building(workshared=True)
    doc.owned.add(r.roof.Id.Value)
    rec = run_script(doc, Recorder(), source)
    check("left out: the grouped wall and the checked out roof keep "
          "their paint",
          doc.painted(r.grouped, 1) == r.steinn.Id.Value and
          doc.painted(r.roof, 1) == r.steinn.Id.Value, doc.paint)
    check("left out: both listed with the reason",
          u"in a group" in rec.text() and
          u"checked out by another user" in rec.text(), rec.printed)
    check("left out: the rest cleaned",
          doc.painted(r.wall, 1) is None and doc.painted(r.column, 2) is None,
          doc.paint)

    # -- 5. several materials --------------------------------------------

    doc, r = building()
    rec = run_script(doc, Recorder(materials=(u"Steinn", u"Timbur")),
                     source)
    left = sorted(doc.paint)
    check("both: every face cleaned of both but the grouped wall's",
          left == [(r.grouped.Id.Value, 1)], left)

    # -- 6. one element refused ------------------------------------------

    doc, r = building()
    doc.refuse.add(r.column.Id.Value)
    rec = run_script(doc, Recorder(), source)
    check("refused: the column keeps its paint, the others are cleaned",
          doc.painted(r.column, 2) == r.steinn.Id.Value and
          doc.painted(r.wall, 1) is None, doc.paint)
    check("refused: reported with Revit's reason",
          u"Revit segir nei" in rec.text(), rec.printed)

    doc, r = building()
    doc.half.add(r.wall.Id.Value)
    rec = run_script(doc, Recorder(), source)
    check("half refused: the face cleaned before the refusal is put back",
          doc.painted(r.wall, 1) == r.steinn.Id.Value and
          doc.painted(r.wall, 2) == r.steinn.Id.Value and
          doc.painted(r.column, 2) is None, doc.paint)
    check("half refused: news after a passed dry run, said so",
          any(u"passed the dry run kept their paint" in a
              for a in rec.alerts) and u"Revit gafst upp" in rec.text(),
          rec.alerts)

    # -- 7. paint that Revit quietly keeps -------------------------------

    doc, r = building()
    doc.sticky.add(r.wall.Id.Value)
    rec = run_script(doc, Recorder(), source)
    check("read back: an element whose paint stayed is reported, not "
          "counted",
          u"Revit kept the paint on 2 of its 2 face(s)" in rec.text() and
          not any(u"Útveggur 300 | Veggir | Steinn | 2 | paint removed"
                  in text for text in rec.printed), rec.printed)

    # -- 8. commit refused -----------------------------------------------

    doc, r = building(commit_status="RolledBack")
    before = dict(doc.paint)
    rec = run_script(doc, Recorder(), source)
    check("rolled back: said so, paint unchanged",
          doc.paint == before and
          any(u"Revit rejected" in a for a in rec.alerts), rec.alerts)

    doc, r = building(commit_error=u"Villa í líkani")
    before = dict(doc.paint)
    rec = run_script(doc, Recorder(), source)
    check("error: rolled back through the guard, Revit's words shown, no "
          "dialog",
          doc.paint == before and doc.dialogs == [] and
          any(u"Villa í líkani" in a for a in rec.alerts),
          (rec.alerts, doc.dialogs))

    doc, r = building(commit_warning=u"Aðvörun")
    rec = run_script(doc, Recorder(), source)
    check("warning: dismissed, committed and listed",
          doc.dialogs == [] and doc.painted(r.wall, 1) is None and
          u"Aðvörun" in rec.text(), (doc.dialogs, rec.printed))

    # -- 9. not asked, or said no ----------------------------------------

    doc, r = building()
    before = dict(doc.paint)
    rec = run_script(doc, Recorder(confirm=False), source)
    check("declined: paint unchanged, nothing committed",
          doc.paint == before and "commit" not in doc.log, doc.log)

    # -- 10. nothing painted, and odd elements ---------------------------

    doc = FakeDoc()
    doc.material(u"Steinn")
    doc.element(u"Veggir", u"Veggur", faces=[1])
    doc.element(u"Merki", u"Tag", kind=ANNOTATION)
    rec = run_script(doc, Recorder(), source)
    check("none painted: said so, no list, nothing written",
          rec.lists == [] and doc.log == [] and
          any(u"No painted faces" in a for a in rec.alerts), rec.alerts)

    doc, r = building()
    rec = run_script(doc, Recorder(materials=()), source)
    check("odd elements: shared family faces and a tag did not stop the "
          "scan",
          not any(u"<script raised" in a for a in rec.alerts) and
          rec.lists, rec.alerts)

    doc, r = building()
    doc.IsFamilyDocument = True
    rec = run_script(doc, Recorder(), source)
    check("family document: refused with a pointer, nothing written",
          doc.log == [] and any(u"Family Editor" in a for a in rec.alerts),
          rec.alerts)

    # -- 11. only grouped elements ---------------------------------------

    doc = FakeDoc()
    steinn = doc.material(u"Steinn")
    grouped = doc.element(u"Veggir", u"Í hópi", faces=[1], grouped=True)
    doc.put(grouped, 1, steinn)
    rec = run_script(doc, Recorder(), source)
    check("all left out: not asked, nothing written",
          rec.asked is None and doc.log == [] and
          doc.painted(grouped, 1) == steinn.Id.Value, rec.alerts)


# --------------------------------------------------------------------------
# The model on its own
# --------------------------------------------------------------------------

def model_checks():
    a = model.PaintedElement(1, u"Veggir", u"A", {10: 2, 11: 1})
    b = model.PaintedElement(2, u"Gólf", u"B", {10: 1}, grouped=True)
    c = model.PaintedElement(3, u"Veggir", u"C", {11: 0})
    rows = model.tally([a, b, c], {10: u"Steinn 10", 11: u"Steinn 2"})
    check("model: natural order, zero counts ignored",
          [(row.name, row.faces, row.elements) for row in rows] ==
          [(u"Steinn 2", 1, 1), (u"Steinn 10", 3, 2)],
          [(row.name, row.faces, row.elements) for row in rows])
    check("model: singular in a label",
          model.material_label(rows[0]) == u"Steinn 2  (1 face on 1 "
                                           u"element)",
          model.material_label(rows[0]))
    check("model: a material with no name is still named",
          model.material_name({}, 7) == u"<material 7>")
    removable, left_out = model.split([a, b, c], set([10]))
    check("model: split by material, the grouped one left out",
          [e.ident for e in removable] == [1] and
          [e.ident for e, _ in left_out] == [2], (removable, left_out))


run_all()
model_checks()
for name, ok, detail in list(results):
    if not ok and "-v" in sys.argv:
        print(u"  {0}: {1}".format(name, detail))

MUTATIONS = [
    ("commit status ignored",
     u"    if not committed(status):", u"    if False:"),
    ("dry run kept",
     u"run_removal(doc, removable, wanted, False)",
     u"run_removal(doc, removable, wanted, True)"),
    ("no sub roll back",
     u"            except BaseException as exc:\n                sub.RollBack()\n",
     u"            except BaseException as exc:\n"),
    ("read back skipped",
     u"    if left:\n", u"    if False:\n"),
    ("material filter dropped",
     u"    targets = [face for face, ident in painted_faces(doc, element, options)\n               if ident in wanted]",
     u"    targets = [face for face, ident in painted_faces(doc, element, options)]"),
    ("split regions skipped",
     u"            if safe(lambda: face.HasRegions, False):",
     u"            if False:"),
    ("guard not attached",
     u"    guard_transaction(transaction, guard)\n", u""),
    ("warnings not deleted",
     u"                    accessor.DeleteWarning(failure)\n", u""),
    ("owner check removed",
     u"        owned_by_other=owned_by_someone_else(doc, element))",
     u"        owned_by_other=False)"),
    ("group check removed",
     u"        grouped=in_group(element),", u"        grouped=False,"),
    ("not asked",
     u"    if not confirm(message, u\"Remove the paint\"):",
     u"    if False:"),
    ("unsafe face question",
     u"        if not safe(lambda: doc.IsPainted(element.Id, face), False):",
     u"        if not doc.IsPainted(element.Id, face):"),
]

for label, old, new in MUTATIONS:
    if old not in SOURCE:
        check("mutation '{0}': its line is in the script".format(label),
              False, old)
        continue
    saved = list(results)
    del results[:]
    run_all(SOURCE.replace(old, new, 1))
    caught = [name for name, ok, _ in results if not ok]
    results[:] = saved
    if "-v" in sys.argv:
        print(u"mutation '{0}': {1} check(s) fail".format(label,
                                                          len(caught)))
    check("mutation '{0}' is caught".format(label), caught,
          u"every check still passed")

check("harness: a false check is recorded as failed",
      (check("probe", 1 == 2) or results.pop()[1]) is False)
check("harness: check stores a real boolean", results[-1][1] is True)

failed = [entry for entry in results if not entry[1]]
for name, ok, detail in results:
    if not ok:
        print(u"FAIL  {0}{1}".format(
            name, u"  [{0}]".format(detail) if detail else u""))
print(u"{0} checks, {1} passed, {2} failed".format(
    len(results), len(results) - len(failed), len(failed)))
sys.exit(1 if failed else 0)
