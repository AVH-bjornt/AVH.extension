# -*- coding: utf-8 -*-
"""Move rooms to another phase.

A room's phase is read only, in the Properties palette and in the API:
a room belongs to the phase of the view it was placed in, for good. The
way a person moves one is copy, paste into a view of the other phase and
delete the original. This does the same in one step, for many rooms:

1. a new room is made in the target phase (Document.NewRoom(Phase));
2. it is placed in the enclosed area of the target phase that holds the
   old room's location point (the plan topology of the room's level in
   that phase), and set on that point exactly;
3. every editable value of the old room is written to the new one and
   read back: number, name, limits and offsets, finishes, project and
   shared parameters. An Element ID stamp gets the new room's id;
4. the old room is deleted.

Select rooms first, or run with nothing selected and pick a phase and its
rooms from a list. Then pick the target phase.

Nothing is written until a dry run has been printed: the whole move is
done in a transaction that is rolled back, so the report says, room by
room, what Revit actually accepted, and the area each room would have in
the target phase. Only then does it ask.

Each room is moved in its own sub-transaction. A room that cannot move
(no walls round its spot in the target phase, a room already there, a
value Revit refuses) is left exactly as it was, and the others move.

Left out and listed: rooms already in the target phase, unplaced rooms,
rooms in a group or a design option, rooms checked out by another user.

What does not come across: the room's Element ID (it is a new element)
and its room tags, which Revit deletes with the old room. Tag again in a
view of the target phase.

## Unverified

Tested against a fake Revit only. Not yet run in Revit: NewRoom(Phase),
get_PlanTopology(level, phase), NewRoom(room, circuit) with a room made
by NewRoom(Phase), Room.IsPointInRoom, Element.get_Parameter(Definition)
across two rooms, SubTransaction inside a guarded Transaction, and
RoomTag.Room for counting the tags.
"""

__title__ = "Rooms to\nPhase"
__author__ = "AVH"
__doc__ = "Move selected rooms (or rooms picked from a phase) to another phase. Each is replaced by a new room in the target phase at the same spot, with its number, name and every editable value carried across. Prints a dry run and asks before writing."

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
from avh_roomphase import model                   # noqa: E402
from avh_schedules.compat import element_id_int, to_text  # noqa: E402
from avh_schedules.stamp import is_stamp_name, stamp_value  # noqa: E402

output = script.get_output()
logger = script.get_logger()

TITLE = u"Rooms to Phase"
MAX_LISTED = 200

# Enclosed areas tried per room, nearest first. The right one is almost
# always the first; this is a backstop, not a search.
MAX_CIRCUIT_TRIES = 12

# How far above the room's base its location point is tested, in feet.
PROBE_HEIGHT = 1.0

# Location tolerance in feet, about 0.3 mm.
PLACE_TOLERANCE = 0.001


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

def room_class():
    architecture = getattr(DB, "Architecture", None)
    found = getattr(architecture, "Room", None)
    if found is not None:
        return found
    try:
        from Autodesk.Revit.DB.Architecture import Room
        return Room
    except BaseException:
        return None


def is_room(element):
    cls = room_class()
    if cls is None or element is None:
        return False
    try:
        return isinstance(element, cls)
    except BaseException:
        return False


def phase_id_of(room):
    parameter = safe(lambda: room.get_Parameter(
        DB.BuiltInParameter.ROOM_PHASE))
    return safe(lambda: element_id_int(parameter.AsElementId()))


def room_point(room):
    return safe(lambda: room.Location.Point)


def in_group(element):
    return element_id_int(safe(lambda: element.GroupId)) not in (None, -1)


def owned_by_someone_else(doc, element):
    if not safe(lambda: doc.IsWorkshared, False):
        return False
    status = safe(lambda: DB.WorksharingUtils.GetCheckoutStatus(
        doc, element.Id))
    return status is not None and status == \
        DB.CheckoutStatus.OwnedByOtherUser


def read_room(doc, room, phase_names):
    phase_id = phase_id_of(room)
    number = safe(lambda: room.Number, u"")
    name = safe(lambda: room.get_Parameter(
        DB.BuiltInParameter.ROOM_NAME).AsString(), u"")
    return model.Room(
        element_id_int(room.Id), number, name,
        safe(lambda: room.Level.Name, u""), phase_id,
        phase_names.get(phase_id, u""),
        placed=room_point(room) is not None,
        area=safe(lambda: room.Area, 0.0) or 0.0,
        grouped=in_group(room),
        in_option=safe(lambda: room.DesignOption, None) is not None,
        owned_by_other=owned_by_someone_else(doc, room))


def all_rooms(doc):
    collector = DB.FilteredElementCollector(doc).OfCategory(
        DB.BuiltInCategory.OST_Rooms).WhereElementIsNotElementType()
    return [element for element in collector if is_room(element)]


def selected_rooms(doc):
    ids = safe(lambda: list(revit.uidoc.Selection.GetElementIds()), [])
    found = []
    for element_id in ids:
        element = safe(lambda: doc.GetElement(element_id))
        if is_room(element):
            found.append(element)
    return found


def tag_counts(doc):
    """{room id: number of room tags on it}."""
    counts = {}
    collector = safe(lambda: DB.FilteredElementCollector(doc).OfCategory(
        DB.BuiltInCategory.OST_RoomTags).WhereElementIsNotElementType(), [])
    for tag in collector:
        ident = element_id_int(safe(lambda: tag.Room.Id))
        if ident is not None:
            counts[ident] = counts.get(ident, 0) + 1
    return counts


# -- choosing ------------------------------------------------------------

def pick_one(labels, title, button):
    answer = forms.SelectFromList.show(labels, multiselect=False,
                                       title=title, button_name=button)
    if not answer:
        return None
    if isinstance(answer, list):
        answer = answer[0]
    return to_text(answer)


def choose_rooms(doc, phases, phase_names):
    """The selected rooms, or rooms ticked from one phase's list."""
    rooms = selected_rooms(doc)
    if rooms:
        return rooms
    by_phase = {}
    for room in all_rooms(doc):
        by_phase.setdefault(phase_id_of(room), []).append(room)
    labels = []
    lookup = {}
    for phase in phases:
        ident = element_id_int(phase.Id)
        count = len(by_phase.get(ident, []))
        if not count:
            continue
        text = u"{0}  ({1} room(s))".format(phase_names[ident], count)
        labels.append(text)
        lookup[text] = ident
    if not labels:
        forms.alert(u"This model has no rooms.", title=TITLE)
        return []
    chosen = pick_one(labels, TITLE + u": move rooms from which phase?",
                      u"Show its rooms")
    if chosen is None:
        return []
    source = by_phase[lookup[chosen]]
    records = dict((element_id_int(room.Id),
                    read_room(doc, room, phase_names)) for room in source)
    rows = []
    for record in model.ordered(records.values()):
        rows.append((model.label(record), record.ident))
    by_label = dict(rows)
    answer = forms.SelectFromList.show(
        [text for text, _ident in rows], multiselect=True,
        title=TITLE + u": which rooms?", button_name=u"Move these")
    if not answer:
        return []
    if not isinstance(answer, list):
        answer = [answer]
    wanted = set(by_label.get(to_text(text)) for text in answer)
    return [room for room in source if element_id_int(room.Id) in wanted]


def choose_target(phases, phase_names, rooms):
    """The phase to move to, or None."""
    current = set(model_room.phase_id for model_room in rooms)
    labels = []
    lookup = {}
    for phase in phases:
        ident = element_id_int(phase.Id)
        text = phase_names[ident]
        if current == set([ident]):
            text += u"  (where they are now)"
        labels.append(text)
        lookup[text] = phase
    chosen = pick_one(labels, TITLE + u": move them to which phase?",
                      u"Move to this phase")
    if chosen is None:
        return None
    return lookup.get(chosen)


# -- moving one room -----------------------------------------------------

def circuit_distance(circuit, x, y):
    point = safe(lambda: circuit.GetPointInside())
    if point is None:
        return float("inf")
    px = safe(lambda: point.U)
    py = safe(lambda: point.V)
    if px is None or py is None:
        return float("inf")
    return ((px - x) ** 2 + (py - y) ** 2) ** 0.5


def free_circuits(doc, level, phase, x, y):
    """Enclosed areas of the level in the phase with no room, nearest
    first."""
    try:
        topology = doc.get_PlanTopology(level, phase)
    except BaseException as exc:
        raise RuntimeError(u"could not read the enclosed areas of its "
                           u"level in that phase: " + to_text(exc))
    found = []
    for circuit in safe(lambda: list(topology.Circuits), []):
        if safe(lambda: circuit.IsRoomLocated, True):
            continue
        found.append(circuit)
    found.sort(key=lambda circuit: circuit_distance(circuit, x, y))
    return found


def holds_point(room, x, y):
    base = room_point(room)
    if base is None:
        return False
    probe = DB.XYZ(x, y, base.Z + PROBE_HEIGHT)
    return bool(safe(lambda: room.IsPointInRoom(probe), False))


def place(doc, new_room, level, phase, x, y):
    """Place the unplaced new room in the enclosed area round (x, y) and
    set it on that point. Raises with the reason."""
    circuits = free_circuits(doc, level, phase, x, y)
    for circuit in circuits[:MAX_CIRCUIT_TRIES]:
        try:
            placed = doc.Create.NewRoom(new_room, circuit)
        except BaseException as exc:
            logger.debug(to_text(exc))
            continue
        if placed is None:
            continue
        doc.Regenerate()
        if holds_point(placed, x, y):
            point = room_point(placed)
            delta = DB.XYZ(x - point.X, y - point.Y, 0.0)
            if delta.GetLength() > PLACE_TOLERANCE:
                DB.ElementTransformUtils.MoveElement(doc, placed.Id, delta)
                doc.Regenerate()
            return placed
        placed.Unplace()
    raise RuntimeError(
        u"no free enclosed area at its spot in that phase: either the "
        u"walls round it do not exist there, or a room is already there")


def storage_name(parameter):
    storage = safe(lambda: parameter.StorageType)
    for name in (u"String", u"Integer", u"Double", u"ElementId"):
        if storage == getattr(DB.StorageType, name, None):
            return name
    return None


def read_value(parameter, storage):
    if storage == u"String":
        return to_text(parameter.AsString())
    if storage == u"Integer":
        return parameter.AsInteger()
    if storage == u"Double":
        return parameter.AsDouble()
    return element_id_int(parameter.AsElementId())


def write_value(parameter, storage, value):
    if storage == u"ElementId":
        return parameter.Set(DB.ElementId(value))
    return parameter.Set(value)


def carry_values(old, new):
    """Write every editable value of the old room to the new one and read
    it back. Raises naming the first parameter that did not take."""
    new_id = element_id_int(new.Id)
    for parameter in safe(lambda: list(old.Parameters), []):
        if safe(lambda: parameter.IsReadOnly, True):
            continue
        storage = storage_name(parameter)
        if storage is None:
            continue
        # An empty text value is carried as empty, so a new room does not
        # keep a default such as the Name "Room". Other kinds with no
        # value are left at the new room's default.
        has_value = safe(lambda: parameter.HasValue, False)
        if not has_value and storage != u"String":
            continue
        definition = parameter.Definition
        name = to_text(safe(lambda: definition.Name, u"?"))
        value = read_value(parameter, storage) if has_value else u""
        if is_stamp_name(name):
            value = stamp_value(new_id, storage)
            if value is None:
                continue
        target = safe(lambda: new.get_Parameter(definition))
        if target is None or safe(lambda: target.IsReadOnly, True):
            raise RuntimeError(u"the new room has no editable {0}".format(
                name))
        if storage == u"String" and value == to_text(
                safe(lambda: target.AsString(), None)):
            continue
        if write_value(target, storage, value) is False:
            raise RuntimeError(u"Revit refused {0} = {1}".format(
                name, to_text(value)))
        got = read_value(target, storage)
        if not model.values_match(storage, value, got):
            raise RuntimeError(u"{0} read back as {1} instead of {2}".format(
                name, to_text(got), to_text(value)))


def move_room(doc, old, phase):
    """Replace the old room by one in the phase. Returns the new room."""
    point = room_point(old)
    level = safe(lambda: old.Level)
    if point is None or level is None:
        raise RuntimeError(u"it has no location or no level")
    new_room = doc.Create.NewRoom(phase)
    if new_room is None:
        raise RuntimeError(u"Revit made no room in that phase")
    placed = place(doc, new_room, level, phase, point.X, point.Y)
    carry_values(old, placed)
    doc.Delete(old.Id)
    doc.Regenerate()
    if not safe(lambda: placed.Area, 0.0) > 0:
        raise RuntimeError(u"the new room is not enclosed")
    return placed


class Outcome(object):
    def __init__(self, record):
        self.record = record
        self.new_id = None
        self.area = None
        self.why = u""


def run_moves(doc, records, phase, keep):
    """Move every room. With keep False everything is rolled back at the
    end: that is the dry run. Returns (outcomes, problem, warnings)."""
    guard = WriteGuard()
    transaction = DB.Transaction(doc, TITLE)
    guard_transaction(transaction, guard)
    transaction.Start()
    outcomes = []
    try:
        for record in records:
            outcome = Outcome(record)
            outcomes.append(outcome)
            old = doc.GetElement(DB.ElementId(record.ident))
            sub = DB.SubTransaction(doc)
            sub.Start()
            try:
                new_room = move_room(doc, old, phase)
                outcome.area = safe(lambda: new_room.Area, 0.0)
                outcome.new_id = element_id_int(new_room.Id)
            except BaseException as exc:
                sub.RollBack()
                outcome.why = to_text(exc) or u"Revit refused"
                continue
            if not committed(sub.Commit()):
                outcome.why = u"Revit rolled this room back"
                outcome.new_id = None
    except BaseException as exc:
        transaction.RollBack()
        logger.error(to_text(exc))
        return outcomes, u"Nothing was moved: " + to_text(exc), []
    if not keep:
        transaction.RollBack()
        return outcomes, u"", guard.warnings
    if not any(outcome.new_id for outcome in outcomes):
        transaction.RollBack()
        return outcomes, u"", []
    status = transaction.Commit()
    if not committed(status):
        said = u""
        if guard.errors:
            said = u" Revit said: " + u" / ".join(guard.errors)
        return outcomes, (u"Revit rejected the change, so nothing was "
                          u"moved ({0}).{1}".format(to_text(status),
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


def report(heading, outcomes, left_out, phase_name, done, warnings=()):
    moved = [o for o in outcomes if o.new_id]
    lines = [u"### {0}: {1}".format(heading, table_cell(phase_name)),
             u"{0} of {1} room(s) {2}.".format(
                 len(moved), len(outcomes),
                 u"moved" if done else u"can move")]
    output.print_md(u"\n".join(lines))
    if outcomes:
        table = [u"| Room | Level | Area now | Area in {0} | Result |".format(
                     table_cell(phase_name)),
                 u"| :--- | :--- | :--- | :--- | :--- |"]
        for outcome in outcomes[:MAX_LISTED]:
            record = outcome.record
            ident = outcome.new_id if (done and outcome.new_id) \
                else record.ident
            if outcome.new_id:
                result = u"moved" if done else u"will move"
                if model.area_changed(record.area, outcome.area):
                    result += u", area changes"
                after = model.area_text(outcome.area)
            else:
                result = u"stays: " + outcome.why
                after = u"-"
            table.append(u"| {0} {1} | {2} | {3} | {4} | {5} |".format(
                link(ident), table_cell(u" ".join(
                    p for p in (record.number, record.name) if p)),
                table_cell(record.level),
                table_cell(model.area_text(record.area)),
                table_cell(after), table_cell(result)))
        output.print_md(u"\n".join(table))
        if len(outcomes) > MAX_LISTED:
            output.print_md(u"_and {0} more_".format(
                len(outcomes) - MAX_LISTED))
    if left_out:
        output.print_md(u"**Left out ({0}):**\n\n".format(len(left_out)) +
                        u"\n".join(u"- {0} {1}: {2}".format(
                            link(room.ident), model.label(room), reason)
                            for room, reason in left_out))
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
    phases = list(safe(lambda: doc.Phases, []) or [])
    phase_names = dict((element_id_int(phase.Id), to_text(phase.Name))
                       for phase in phases)
    if len(phases) < 2:
        forms.alert(u"This model has only one phase, so there is nowhere "
                    u"to move rooms to.", title=TITLE)
        return

    rooms = choose_rooms(doc, phases, phase_names)
    if not rooms:
        return
    records = [read_room(doc, room, phase_names) for room in rooms]
    phase = choose_target(phases, phase_names, records)
    if phase is None:
        return
    target_id = element_id_int(phase.Id)
    target_name = phase_names[target_id]

    movable, left_out = model.split(records, target_id, target_name)
    if not movable:
        report(u"Nothing to move to", [], left_out, target_name, False)
        forms.alert(u"None of the {0} room(s) can be moved to {1}; the "
                    u"output window says why.".format(len(records),
                                                      target_name),
                    title=TITLE)
        return

    dry, problem, _warnings = run_moves(doc, movable, phase, False)
    if problem:
        forms.alert(problem, title=TITLE)
        return
    report(u"Dry run, nothing written yet. Move to", dry, left_out,
           target_name, False)
    outcomes = dry
    ready = [o.record for o in outcomes if o.new_id]
    if not ready:
        forms.alert(u"None of the rooms can be moved to {0}; the output "
                    u"window says why for each.".format(target_name),
                    title=TITLE)
        return

    tags = tag_counts(doc)
    tag_total = sum(tags.get(record.ident, 0) for record in ready)
    message = (u"Move {0} room(s) to {1}?\n\nEach is replaced by a new "
               u"room in {1} at the same spot, with its number, name and "
               u"every editable value. The rooms get new Element IDs."
               .format(len(ready), target_name))
    if tag_total:
        message += (u"\n\n{0} room tag(s) on them are deleted with the "
                    u"old rooms. Tag again in a view of {1}.".format(
                        tag_total, target_name))
    stays = len(outcomes) - len(ready)
    if stays:
        message += (u"\n\n{0} room(s) cannot move and stay where they "
                    u"are (listed in the output window).".format(stays))
    if not confirm(message, u"Move the rooms"):
        return

    outcomes, problem, warnings = run_moves(doc, ready, phase, True)
    if problem:
        forms.alert(problem, title=TITLE)
        return
    # Rooms the dry run already showed cannot move stay in the final
    # table, so it is a complete record on its own.
    final = outcomes + [o for o in dry if not o.new_id]
    final.sort(key=lambda o: model.sort_key(o.record))
    report(u"Moved to", final, left_out, target_name, True, warnings)
    # Only a room that passed the dry run and then failed is news.
    stayed = [o for o in outcomes if not o.new_id]
    if stayed:
        forms.alert(u"{0} room(s) moved, but {1} that passed the dry run "
                    u"could not and were left as they were; the output "
                    u"window says why.".format(
                        len(outcomes) - len(stayed), len(stayed)),
                    title=TITLE)


if __name__ == "__main__":
    run()
