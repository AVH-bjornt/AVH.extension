# -*- coding: utf-8 -*-
"""
Runs the real Rooms to Phase script against a mocked Revit.

The fake behaves the way Revit is documented to:

- a room's phase is fixed when it is made; NewRoom(Phase) makes an
  unplaced room in a phase, and NewRoom(room, circuit) refuses a room
  that is placed or in another phase than the circuit;
- the plan topology of a level in a phase has one circuit per enclosed
  region that exists in that phase, and a circuit is "room located" when
  a placed room of that phase stands in it;
- a room's area is the area of the region its point is in, in its own
  phase, and 0 when it stands in none;
- a transaction or sub-transaction rolled back, or a commit that comes
  back RolledBack, puts every element and value back;
- at commit, two rooms of one phase with the same number post a warning,
  and a configured error posts an error. With a failures preprocessor
  attached they go through it; without one each is recorded as a dialog
  Revit would have shown. `doc.dialogs` must stay empty.

At the end the script is run again with its safety lines taken out one
at a time (in memory, nothing written), and each such mutation has to
make at least one check fail.

Run outside Revit:

    python test_rooms_to_phase_harness.py    (-v: how many checks each
                                              mutation fails)
"""

import io
import os
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "lib"))

SCRIPT = os.path.join(HERE, "AVH.tab", "Model.panel",
                      "Rooms to Phase.pushbutton", "script.py")
SOURCE = io.open(SCRIPT, encoding="utf-8").read()

from avh_roomphase import model         # noqa: E402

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


class XYZ(object):
    def __init__(self, x, y, z):
        self.X, self.Y, self.Z = x, y, z

    def GetLength(self):
        return (self.X ** 2 + self.Y ** 2 + self.Z ** 2) ** 0.5


class UV(object):
    def __init__(self, u, v):
        self.U, self.V = u, v


class FakeDefinition(object):
    def __init__(self, name):
        self.Name = name


DEFINITIONS = {}


def definition(name):
    if name not in DEFINITIONS:
        DEFINITIONS[name] = FakeDefinition(name)
    return DEFINITIONS[name]


class FakeParameter(object):
    def __init__(self, name, value=None, storage="String", read_only=False,
                 refuse=False, mangle=False, bip=None):
        self.Definition = definition(name)
        self.value = value
        self.StorageType = storage
        self.IsReadOnly = read_only
        self.refuse = refuse
        self.mangle = mangle
        self.bip = bip

    @property
    def HasValue(self):
        return self.value is not None and self.value != u""

    def AsString(self):
        return self.value

    def AsInteger(self):
        return self.value or 0

    def AsDouble(self):
        return self.value or 0.0

    def AsElementId(self):
        return FakeId(self.value if self.value is not None else -1)

    def Set(self, value):
        if self.IsReadOnly:
            raise Exception("The parameter is read-only")
        if self.refuse:
            return False
        if self.StorageType == "ElementId":
            value = value.Value
        elif self.StorageType == "String" and \
                not isinstance(value, type(u"")):
            raise Exception("Text parameter given " + repr(value))
        self.value = value.upper() if self.mangle else value
        return True


class FakeLevel(object):
    def __init__(self, doc, name):
        doc.next_id += 1
        self.Id = FakeId(doc.next_id)
        self.Name = name


class FakePhase(object):
    def __init__(self, doc, name):
        doc.next_id += 1
        self.Id = FakeId(doc.next_id)
        self.Name = name


def room_params(number, name, level, extra=()):
    return [FakeParameter(u"Number", number, bip="ROOM_NUMBER"),
            FakeParameter(u"Name", name, bip="ROOM_NAME"),
            FakeParameter(u"Comments", None),
            FakeParameter(u"Gólfefni", None),
            FakeParameter(u"Upper Limit", level.Id.Value, "ElementId"),
            FakeParameter(u"Limit Offset", 9.0, "Double"),
            FakeParameter(u"Fjöldi", 0, "Integer"),
            FakeParameter(u"Phase", None, "ElementId", read_only=True,
                          bip="ROOM_PHASE"),
            FakeParameter(u"Area", None, "Double", read_only=True),
            # a project parameter bound to Rooms, so every room has it
            FakeParameter(u"Element ID", None)] + list(extra)


class FakeRoom(object):
    def __init__(self, doc, phase, level, number=u"", name=u"Room",
                 at=None, grouped=False, option=False, extra=()):
        doc.next_id += 1
        self.doc = doc
        self.Id = FakeId(doc.next_id)
        self.phase = phase
        self.Level = level
        self.Parameters = room_params(number, name, level, extra)
        self.param(u"Phase").value = phase.Id.Value
        self.point = XYZ(at[0], at[1], 0.0) if at else None
        self.GroupId = FakeId(900) if grouped else INVALID
        self.DesignOption = Namespace(Name=u"Valkostur") if option else None
        doc.elements.append(self)

    def param(self, name):
        for parameter in self.Parameters:
            if parameter.Definition.Name == name:
                return parameter
        return None

    @property
    def Number(self):
        return self.param(u"Number").value

    @property
    def Name(self):
        return self.param(u"Name").value

    @property
    def Location(self):
        if self.point is None:
            return None
        return Namespace(Point=self.point)

    def get_Parameter(self, key):
        for parameter in self.Parameters:
            if parameter.Definition is key or parameter.bip == key:
                return parameter
        return None

    def region(self):
        if self.point is None:
            return None
        for region in self.doc.regions.get(
                (self.Level.Id.Value, self.phase.Id.Value), []):
            if region.holds(self.point.X, self.point.Y):
                return region
        return None

    @property
    def Area(self):
        region = self.region()
        return region.area() if region else 0.0

    def IsPointInRoom(self, point):
        region = self.region()
        return bool(region and region.holds(point.X, point.Y))

    def Unplace(self):
        self.point = None


class FakeTag(object):
    def __init__(self, doc, room):
        doc.next_id += 1
        self.Id = FakeId(doc.next_id)
        self.room_id = room.Id
        self.doc = doc
        doc.elements.append(self)

    @property
    def Room(self):
        return self.doc.GetElement(self.room_id)


class Region(object):
    def __init__(self, x0, y0, x1, y1):
        self.box = (x0, y0, x1, y1)

    def holds(self, x, y):
        x0, y0, x1, y1 = self.box
        return x0 < x < x1 and y0 < y < y1

    def area(self):
        x0, y0, x1, y1 = self.box
        return (x1 - x0) * (y1 - y0)


class FakeCircuit(object):
    def __init__(self, doc, region, level, phase):
        self.region = region
        self.level = level
        self.phase = phase
        self.doc = doc

    def GetPointInside(self):
        x0, y0, x1, y1 = self.region.box
        return UV((x0 + x1) / 2.0, (y0 + y1) / 2.0)

    @property
    def IsRoomLocated(self):
        for room in self.doc.rooms():
            if room.phase is self.phase and room.Level is self.level and \
                    room.region() is self.region:
                return True
        return False


class FakeCreate(object):
    def __init__(self, doc):
        self.doc = doc

    def NewRoom(self, first, circuit=None):
        if circuit is None:
            return FakeRoom(self.doc, first, self.doc.levels[0],
                            number=self.doc.auto_number(first))
        room = first
        if room.point is not None:
            raise Exception("The room is already placed")
        if room.phase is not circuit.phase:
            raise Exception("The room and the circuit are in different "
                            "phases")
        if self.doc.refuse_place:
            raise Exception("Revit segir nei")
        room.Level = circuit.level
        room.param(u"Upper Limit").value = circuit.level.Id.Value
        inside = circuit.GetPointInside()
        room.point = XYZ(inside.U, inside.V, 0.0)
        return room


class FakeDoc(object):
    def __init__(self, commit_status="Committed", commit_error=None,
                 workshared=False, phases=(u"Núverandi", u"Nýbygging")):
        self.elements = []
        self.next_id = 100
        self.commit_status = commit_status
        self.commit_error = commit_error
        self.IsWorkshared = workshared
        self.owned = set()
        self.selection = []
        self.log = []
        self.dialogs = []
        self.regions = {}
        self.refuse_place = False
        self.Phases = [FakePhase(self, name) for name in phases]
        self.levels = [FakeLevel(self, u"1. hæð")]
        self.Create = FakeCreate(self)

    def rooms(self):
        return [e for e in self.elements if isinstance(e, FakeRoom)]

    def tags(self):
        return [e for e in self.elements if isinstance(e, FakeTag)]

    def auto_number(self, phase):
        return u"{0}".format(len(self.rooms()) + 1)

    def add_region(self, phase, box, level=None):
        level = level or self.levels[0]
        self.regions.setdefault((level.Id.Value, phase.Id.Value),
                                []).append(Region(*box))

    def GetElement(self, element_id):
        for element in self.elements:
            if element.Id == element_id:
                return element
        return None

    def get_PlanTopology(self, level, phase):
        return Namespace(Circuits=[
            FakeCircuit(self, region, level, phase)
            for region in self.regions.get((level.Id.Value,
                                            phase.Id.Value), [])])

    def Delete(self, element_id):
        doomed = self.GetElement(element_id)
        self.elements = [e for e in self.elements
                         if e is not doomed and not (
                             isinstance(e, FakeTag) and
                             e.room_id == element_id)]

    def Regenerate(self):
        pass

    def snapshot(self):
        state = []
        for element in self.elements:
            if isinstance(element, FakeRoom):
                state.append((element, element.point, element.Level,
                              [(p, p.value) for p in element.Parameters]))
        return list(self.elements), state

    def restore(self, saved):
        elements, state = saved
        self.elements = list(elements)
        for room, point, level, values in state:
            room.point = point
            room.Level = level
            for parameter, value in values:
                parameter.value = value

    def failures(self):
        found = []
        numbers = {}
        for room in self.rooms():
            if room.point is not None:
                key = (room.phase.Name, room.Number)
                numbers[key] = numbers.get(key, 0) + 1
        if any(count > 1 for count in numbers.values()):
            found.append(("Warning", u"Room Number is used by more than "
                                     u"one room."))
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


class FakeOptions(object):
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
        self.options = FakeOptions()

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
        self.found = []

    def OfCategory(self, category):
        self.found = (self.doc.rooms() if category == "OST_Rooms"
                      else self.doc.tags())
        return self

    def WhereElementIsNotElementType(self):
        return self

    def __iter__(self):
        return iter(list(self.found))


def move_element(doc, element_id, delta):
    room = doc.GetElement(element_id)
    room.point = XYZ(room.point.X + delta.X, room.point.Y + delta.Y,
                     room.point.Z)


class Recorder(object):
    """Plays the person: `source` and `rooms` answer the lists shown when
    nothing is selected, `target` the phase list, `confirm` the dialog."""

    def __init__(self, target=u"Nýbygging", confirm=True, source=None,
                 rooms=None):
        self.target = target
        self.confirm = confirm
        self.on_confirm = None
        self.source = source
        self.rooms = rooms
        self.alerts = []
        self.printed = []
        self.lists = []
        self.asked = None

    def select(self, labels, multiselect=False, title=u"", **kwargs):
        labels = list(labels)
        self.lists.append((title, labels))
        if u"which rooms" in title:
            if self.rooms is None:
                return None
            return [label for label in labels
                    if any(label.startswith(r) for r in self.rooms)]
        wanted = self.source if u"from which" in title else self.target
        for label in labels:
            if wanted and label.startswith(wanted):
                return label
        return None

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
    room_type = FakeRoom
    db = Namespace(
        Architecture=Namespace(Room=room_type),
        ElementId=FakeId,
        XYZ=XYZ,
        BuiltInParameter=Namespace(ROOM_PHASE="ROOM_PHASE",
                                   ROOM_NAME="ROOM_NAME"),
        BuiltInCategory=Namespace(OST_Rooms="OST_Rooms",
                                  OST_RoomTags="OST_RoomTags"),
        FilteredElementCollector=FakeCollector,
        ElementTransformUtils=Namespace(MoveElement=move_element),
        StorageType=Namespace(String="String", Integer="Integer",
                              Double="Double", ElementId="ElementId"),
        IFailuresPreprocessor=object,
        FailureSeverity=Namespace(Warning="Warning", Error="Error"),
        FailureProcessingResult=Namespace(
            Continue="Continue", ProceedWithRollBack="ProceedWithRollBack"),
        Transaction=FakeTransaction,
        SubTransaction=FakeSubTransaction,
        TransactionStatus=Namespace(Committed="Committed"),
        WorksharingUtils=Namespace(
            GetCheckoutStatus=lambda d, i: ("OwnedByOtherUser"
                                            if i in d.owned else "Owned")),
        CheckoutStatus=Namespace(OwnedByOtherUser="OwnedByOtherUser"),
    )
    pyrevit = types.ModuleType("pyrevit")
    pyrevit.revit = Namespace(
        doc=doc, uidoc=Namespace(Selection=Namespace(
            GetElementIds=lambda: [e.Id for e in doc.selection])))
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
    """Existing phase: four rooms in a row and one off on its own. The new
    construction phase has walls round the first two only, and room 4's
    spot is taken by a room already there."""
    doc = FakeDoc(**kwargs)
    old, new = doc.Phases
    level = doc.levels[0]
    for x in (0, 10, 20, 30):
        doc.add_region(old, (x, 0, x + 10, 10))
    doc.add_region(new, (0, 0, 10, 10))
    doc.add_region(new, (10, 0, 22, 10))       # bigger in the new phase
    doc.add_region(new, (30, 0, 40, 10))
    doc.add_region(new, (50, 0, 60, 10))       # free, but nobody's spot
    one = FakeRoom(doc, old, level, u"0101", u"Stofa", at=(2, 3))
    one.param(u"Comments").value = u"Parket"
    one.param(u"Gólfefni").value = u"Eik"
    one.param(u"Fjöldi").value = 4
    one.param(u"Element ID").value = u"{0}".format(one.Id.Value)
    two = FakeRoom(doc, old, level, u"0102", u"", at=(15, 5))
    three = FakeRoom(doc, old, level, u"0103", u"Bað", at=(25, 5))
    four = FakeRoom(doc, old, level, u"0104", u"Geymsla", at=(35, 5))
    there = FakeRoom(doc, new, level, u"N1", u"Geymsla", at=(35, 5))
    # already in the new phase with room 2's number, outside any walls
    FakeRoom(doc, new, level, u"0102", u"Eldra", at=(70, 5))
    grouped = FakeRoom(doc, old, level, u"0105", u"Hópur", at=(5, 5),
                       grouped=True)
    unplaced = FakeRoom(doc, old, level, u"0106", u"Óstaðsett")
    FakeTag(doc, one)
    FakeTag(doc, one)
    FakeTag(doc, two)
    doc.selection = [one, two, three, four, grouped, unplaced, there]
    return doc, Namespace(one=one, two=two, three=three, four=four,
                          there=there, grouped=grouped, unplaced=unplaced,
                          old=old, new=new)


def in_phase(doc, phase):
    return [r for r in doc.rooms() if r.phase is phase]


def by_number(doc, phase, number):
    """The newest room of the phase with that number."""
    for room in reversed(in_phase(doc, phase)):
        if room.Number == number and room.Name != u"Eldra":
            return room
    return None


def table_ok(text, header):
    rows = text.split(u"\n")
    columns = header.count(u"|")
    return (text.startswith(header) and len(rows) >= 3 and
            [c.strip() for c in rows[1].split(u"|")[1:-1]] ==
            [u":---"] * (columns - 1) and
            all(r.count(u"|") == columns for r in rows) and
            all(c.strip() for r in rows for c in r.split(u"|")[1:-1]))


def run_all(source=SOURCE):
    # -- the model ------------------------------------------------------

    rooms = [model.Room(1, u"0110", u"B", u"2. hæð", 5),
             model.Room(2, u"0102", u"A", u"1. hæð", 5),
             model.Room(3, u"0101", u"", u"1. hæð", 5)]
    check("model: ordered by level, then number naturally",
          [r.ident for r in model.ordered(rooms)] == [3, 2, 1])
    check("model: area in m2 with a decimal comma",
          model.area_text(100.0) == u"9,29 m²" and
          not model.area_changed(100.0, 100.01) and
          model.area_changed(100.0, 101.0))
    check("model: label has number, name, level and phase",
          model.label(model.Room(1, u"0101", u"Stofa", u"1. hæð", 5,
                                 u"Núverandi")) ==
          u"0101 Stofa  (1. hæð, Núverandi)")
    movable, left = model.split(
        [model.Room(1, phase_id=7), model.Room(2, phase_id=5),
         model.Room(3, phase_id=5, placed=False),
         model.Room(4, phase_id=5, grouped=True),
         model.Room(5, phase_id=5, in_option=True),
         model.Room(6, phase_id=5, owned_by_other=True)], 7, u"Ný")
    check("model: split leaves out target, unplaced, group, option, owned",
          [r.ident for r in movable] == [2] and
          [r.ident for r, _why in left] == [1, 3, 4, 5, 6] and
          u"already in Ný" in left[0][1])

    # -- 1. the move ----------------------------------------------------

    doc, r = building()
    rec = run_script(doc, Recorder(), source)
    moved_one = by_number(doc, r.new, u"0101")
    moved_two = by_number(doc, r.new, u"0102")
    check("move: no run raised",
          not any(u"<script raised" in a for a in rec.alerts), rec.alerts)
    check("move: dry run rolled back before asking, then one commit",
          [step for step in doc.log if step != "sub rollback"] ==
          ["start", "rollback", "start", "commit"], doc.log)
    check("move: asked before writing", rec.asked is not None)
    check("move: the two rooms with walls in the new phase moved",
          moved_one is not None and moved_two is not None and
          r.one not in doc.elements and r.two not in doc.elements,
          [(x.Number, x.phase.Name) for x in doc.rooms()])
    check("move: each lands on its own point, enclosed",
          moved_one is not None and (moved_one.point.X,
                                     moved_one.point.Y) == (2, 3) and
          moved_one.Area == 100 and moved_two.Area == 120)
    check("move: values carried across",
          moved_one is not None and
          moved_one.param(u"Name").value == u"Stofa" and
          moved_one.param(u"Comments").value == u"Parket" and
          moved_one.param(u"Gólfefni").value == u"Eik" and
          moved_one.param(u"Fjöldi").value == 4 and
          moved_one.param(u"Limit Offset").value == 9.0,
          moved_one and [(p.Definition.Name, p.value)
                         for p in moved_one.Parameters])
    check("move: an empty name stays empty, not Revit's 'Room'",
          moved_two is not None and not moved_two.param(u"Name").value,
          moved_two and moved_two.param(u"Name").value)
    check("move: the Element ID stamp holds the new id",
          moved_one is not None and
          moved_one.param(u"Element ID").value ==
          u"{0}".format(moved_one.Id.Value))
    check("move: a room with no walls round it in the new phase stays",
          r.three in doc.elements and r.three.phase is r.old and
          r.three.point is not None)
    check("move: a spot taken by a room already there stays",
          r.four in doc.elements and r.four.phase is r.old and
          len(in_phase(doc, r.new)) == 4)
    check("move: group, unplaced and already-there left alone",
          r.grouped in doc.elements and r.unplaced in doc.elements and
          r.there.phase is r.new)
    report = rec.text()
    check("move: report lists what stayed and why",
          u"no free enclosed area" in report and u"inside a group" in
          report and u"not placed" in report and u"already in" in report,
          report)
    check("move: area change reported",
          u"area changes" in report and u"11,15 m²" in report, report)
    tables = [t for t in rec.printed if t.startswith(u"| Room")]
    check("move: dry run and result tables arrive whole",
          len(tables) == 2 and all(table_ok(
              t, t.split(u"\n")[0]) for t in tables), tables)
    check("move: the question counts the tags that go",
          rec.asked and u"3 room tag(s)" in rec.asked and
          u"2 room(s) cannot move" in rec.asked, rec.asked)
    check("move: no Revit dialog", not doc.dialogs, doc.dialogs)
    check("move: Revit's duplicate number warning listed",
          u"Room Number is used by more than one room" in report, report)
    final = tables[-1] if tables else u""
    check("move: the final table also lists the rooms that stayed",
          u"0101 Stofa" in final and u"| moved" in final and
          final.count(u"stays: no free enclosed area") == 2, final)
    check("move: no alert for stays the dry run already showed",
          not rec.alerts, rec.alerts)

    # -- 2. Cancel at the question --------------------------------------

    doc, r = building()
    rec = run_script(doc, Recorder(confirm=False), source)
    check("cancel: nothing moved, nothing committed",
          "commit" not in doc.log and r.one in doc.elements and
          r.one.point is not None and len(in_phase(doc, r.new)) == 2 and
          len(doc.tags()) == 3, doc.log)

    # -- 3. a value Revit refuses ----------------------------------------

    doc, r = building()
    original = FakeCreate.NewRoom

    def refusing(self, first, circuit=None):
        room = original(self, first, circuit)
        if circuit is None:
            room.param(u"Gólfefni").refuse = True
        return room
    FakeCreate.NewRoom = refusing
    try:
        rec = run_script(doc, Recorder(), source)
    finally:
        FakeCreate.NewRoom = original
    check("refused: that room stays whole, the other moves",
          r.one in doc.elements and r.one.point is not None and
          by_number(doc, r.new, u"0101") is None and
          by_number(doc, r.new, u"0102") is not None and
          len(in_phase(doc, r.new)) == 3,
          [(x.Number, x.phase.Name) for x in doc.rooms()])
    check("refused: the parameter is named",
          u"refused Gólfefni" in rec.text(), rec.text())

    # -- 3b. passes the dry run, refused in the real run ----------------

    doc, r = building()
    rec = Recorder()

    def refuse_from_now():
        FakeCreate.NewRoom = refusing
    rec.on_confirm = refuse_from_now
    try:
        run_script(doc, rec, source)
    finally:
        FakeCreate.NewRoom = original
    check("late refusal: that room whole, no half made room left",
          r.one in doc.elements and r.one.point is not None and
          by_number(doc, r.new, u"0101") is None and
          by_number(doc, r.new, u"0102") is not None and
          len(in_phase(doc, r.new)) == 3,
          [(x.Number, x.phase.Name) for x in doc.rooms()])
    check("late refusal: said so, since the dry run promised it",
          any(u"passed the dry run" in a for a in rec.alerts), rec.alerts)

    # -- 4. a value that reads back different ----------------------------

    doc, r = building()

    def mangling(self, first, circuit=None):
        room = original(self, first, circuit)
        if circuit is None:
            room.param(u"Comments").mangle = True
        return room
    FakeCreate.NewRoom = mangling
    try:
        rec = run_script(doc, Recorder(), source)
    finally:
        FakeCreate.NewRoom = original
    check("read back: a changed value keeps the room where it was",
          r.one in doc.elements and r.one.point is not None and
          u"read back as PARKET" in rec.text(), rec.text())

    # -- 5. the commit rolled back by an error ---------------------------

    doc, r = building(commit_error=u"Herbergi er ekki lokað")
    rec = run_script(doc, Recorder(), source)
    check("commit error: nothing moved and Revit's words shown",
          r.one in doc.elements and len(in_phase(doc, r.new)) == 2 and
          any(u"Herbergi er ekki lokað" in a for a in rec.alerts) and
          not doc.dialogs, (rec.alerts, doc.dialogs))

    doc, r = building(commit_status="RolledBack")
    rec = run_script(doc, Recorder(), source)
    check("commit rolled back: said so",
          any(u"nothing was moved" in a for a in rec.alerts) and
          r.one in doc.elements, rec.alerts)

    # -- 6. nothing selected: pick from a phase --------------------------

    doc, r = building()
    doc.selection = []
    rec = run_script(doc, Recorder(source=u"Núverandi",
                                   rooms=[u"0101", u"0103"]), source)
    room_list = [labels for title, labels in rec.lists
                 if u"which rooms" in title]
    check("pick: the phase's rooms listed in order, the other phase not",
          room_list and room_list[0][0].startswith(u"0101 Stofa") and
          not any(label.startswith(u"N1") for label in room_list[0]),
          room_list)
    check("pick: the ticked room with walls moved, the unticked did not",
          by_number(doc, r.new, u"0101") is not None and
          by_number(doc, r.new, u"0102") is None and
          r.three in doc.elements)

    doc, r = building()
    doc.selection = []
    rec = run_script(doc, Recorder(source=None), source)
    check("pick: cancelled at the phase list, nothing written",
          doc.log == [], doc.log)

    # -- 7. owned by someone else, one phase only ------------------------

    doc, r = building(workshared=True)
    doc.owned.add(r.one.Id)
    rec = run_script(doc, Recorder(), source)
    check("owned: left out and listed, the rest moved",
          r.one in doc.elements and by_number(doc, r.new, u"0102") and
          u"checked out by another user" in rec.text())

    doc = FakeDoc(phases=(u"Ný",))
    rec = run_script(doc, Recorder(), source)
    check("one phase: said so, nothing written",
          doc.log == [] and any(u"only one phase" in a
                                for a in rec.alerts), rec.alerts)

    # -- 8. nothing movable ----------------------------------------------

    doc, r = building()
    doc.selection = [r.three]
    rec = run_script(doc, Recorder(), source)
    check("none can move: not asked, nothing committed",
          rec.asked is None and "commit" not in doc.log and
          any(u"None of the rooms" in a for a in rec.alerts), rec.alerts)


run_all()
for name, ok, detail in list(results):
    if not ok and "-v" in sys.argv:
        print(u"  {0}: {1}".format(name, detail))

MUTATIONS = [
    ("commit status ignored",
     u"    if not committed(status):", u"    if False:"),
    ("dry run kept",
     u"run_moves(doc, movable, phase, False)",
     u"run_moves(doc, movable, phase, True)"),
    ("no sub roll back",
     u"            except BaseException as exc:\n                sub.RollBack()\n",
     u"            except BaseException as exc:\n"),
    ("point test skipped",
     u"        if holds_point(placed, x, y):", u"        if True:"),
    ("values not carried",
     u"    carry_values(old, placed)\n", u""),
    ("read back skipped",
     u"        if not model.values_match(storage, value, got):",
     u"        if False:"),
    ("Set refusal ignored",
     u"        if write_value(target, storage, value) is False:",
     u"        if False:"),
    ("empty text not carried",
     u"        if not has_value and storage != u\"String\":",
     u"        if not has_value:"),
    ("stamp copied, not renewed",
     u"        if is_stamp_name(name):", u"        if False:"),
    ("old room kept",
     u"    doc.Delete(old.Id)\n", u""),
    ("not set on its own point",
     u"            if delta.GetLength() > PLACE_TOLERANCE:",
     u"            if False:"),
    ("guard not attached",
     u"    guard_transaction(transaction, guard)\n", u""),
    ("warnings not deleted",
     u"                    accessor.DeleteWarning(failure)\n", u""),
    ("owner check removed",
     u"        owned_by_other=owned_by_someone_else(doc, room))",
     u"        owned_by_other=False)"),
    ("group check removed",
     u"        grouped=in_group(room),", u"        grouped=False,"),
    ("not asked",
     u"    if not confirm(message, u\"Move the rooms\"):",
     u"    if False:"),
    ("selection ignored",
     u"    rooms = selected_rooms(doc)\n    if rooms:",
     u"    rooms = []\n    if rooms:"),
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
