# -*- coding: utf-8 -*-
"""Place an AVH marker at every point in a file of survey coordinates.

Pick a .csv or .txt of points in shared coordinates, and the tool puts
one AVH_Coordinate_Marker at each, hosted on the level below the point,
carrying what the file said in its own parameters: the same marker, the
same parameters and the same checks as Place at Coordinate.

## Columns

Semicolon, tab, comma and space separated files are all read, with
either decimal separator. A header that names its columns plainly (N,
Northing, Nordur, E, Easting, Austur, Z, H, Haed, Name, Nafn and the
like) is taken at its word. X and Y are not, nor is a file with no
header: which of those is north is exactly the thing that gets
transposed, so the user picks. The mapping is always shown before
anything is placed, with a way to change it. The parsing lives in
`avh_coords.csvpoints` and is tested without Revit.

## Checked, all or nothing

Every marker is read back after placing and its real shared position put
through Revit's own `GetProjectPosition`. One disagreement over a
millimetre rolls back the whole import: a conversion that is wrong for
one point is wrong for all of them.

## Already marked

A point with a marker already within a millimetre of it is skipped and
listed, so importing a file again, or a file that grew, places only what
is new.

## Unverified

Revit calls not in Place at Coordinate, so never yet run: the
`FamilyInstance` collector and `FamilyInstance.Symbol` used to find the
markers already placed, `Regenerate` once for many new instances rather
than one, and `forms.pick_file` with a `files_filter`. Since 2.62.0 a
marker family already in the model is reloaded from the extension on
every run (`avh_coords.family`), through `LoadFamily` with an
`IFamilyLoadOptions` written in IronPython, also not yet run in Revit.
"""

__title__ = "Import\nCoordinates"
__author__ = "AVH"
__doc__ = "Place an AVH marker at every point in a .csv of survey coordinates, hosted on the level below each, and check afterwards that every one landed where the file says."

import os
import sys

# Walk up until the extension root turns up, rather than counting
# directory levels.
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
from avh_coords import model, csvpoints, family   # noqa: E402
from avh_schedules.compat import to_text          # noqa: E402

output = script.get_output()
logger = script.get_logger()

TITLE = u"Import Coordinates"

FAMILY_NAME = u"AVH_Coordinate_Marker"
ASSET_NAME = "AVH_Coordinate_Marker.rfa"

PARAMS = (
    (u"northing", u"AVH_Northing"),
    (u"easting", u"AVH_Easting"),
    (u"elevation", u"AVH_Elevation"),
    (u"name", u"AVH_Point_Name"),
)

FILES_FILTER = u"Coordinate files (*.csv;*.txt)|*.csv;*.txt|All files (*.*)|*.*"

NO_ELEVATION = u"None: type one elevation for every point"
NO_NAME = u"None: the points have no names"

# Asked in the order Revit's Properties palette shows them, as Place at
# Coordinate does. Presentation order only.
PICK_ORDER = (
    (u"northing", u"Northing (N/S)"),
    (u"easting", u"Easting (E/W)"),
    (u"elevation", u"Elevation (Z)"),
    (u"name", u"Point name"),
)


# --- Revit, as in Place at Coordinate ---------------------------------------
#
# These repeat Place at Coordinate's helpers rather than moving them into
# lib, so that button, which has been run in Revit, is left as it was.

def asset_path():
    return os.path.join(_EXT_DIR, "assets", ASSET_NAME)


def find_symbol(doc):
    try:
        collector = DB.FilteredElementCollector(doc).OfClass(DB.FamilySymbol)
        for symbol in collector:
            try:
                if to_text(symbol.Family.Name) == FAMILY_NAME:
                    return symbol
            except BaseException:
                continue
    except BaseException as exc:
        logger.debug(to_text(exc))
    return None


def load_marker_family(doc):
    path = asset_path()
    if not os.path.isfile(path):
        return False
    try:
        return bool(doc.LoadFamily(path))
    except BaseException as exc:
        logger.debug(to_text(exc))
        return False


def project_frame(doc):
    try:
        location = doc.ActiveProjectLocation
    except BaseException as exc:
        logger.debug(to_text(exc))
        return None
    if location is None:
        return None

    def position(x, y, z):
        result = location.GetProjectPosition(DB.XYZ(x, y, z))
        return (result.EastWest, result.NorthSouth, result.Elevation)

    try:
        return model.frame_from_positions(
            position(0.0, 0.0, 0.0),
            position(1.0, 0.0, 0.0),
            position(0.0, 1.0, 0.0))
    except BaseException as exc:
        logger.debug(to_text(exc))
        return None


def shared_of(doc, point):
    try:
        result = doc.ActiveProjectLocation.GetProjectPosition(point)
        return (result.EastWest, result.NorthSouth, result.Elevation)
    except BaseException as exc:
        logger.debug(to_text(exc))
        return None


def model_levels(doc):
    found = []
    try:
        for level in DB.FilteredElementCollector(doc).OfClass(DB.Level):
            try:
                found.append((level, level.Elevation))
            except BaseException:
                continue
    except BaseException as exc:
        logger.debug(to_text(exc))
    return found


def existing_markers(doc):
    """Shared (E, N, Z) metres of every marker already in the model."""
    found = []
    try:
        collector = DB.FilteredElementCollector(doc).OfClass(
            DB.FamilyInstance)
        for instance in collector:
            try:
                if to_text(instance.Symbol.Family.Name) != FAMILY_NAME:
                    continue
                shared = shared_of(doc, instance.Location.Point)
            except BaseException:
                continue
            if shared is not None:
                found.append(tuple(model.feet_to_metres(value)
                                   for value in shared))
    except BaseException as exc:
        logger.debug(to_text(exc))
    return found


def set_text(instance, name, value):
    """Write a text parameter. Returns a note when it could not be."""
    try:
        parameter = instance.LookupParameter(name)
    except BaseException as exc:
        logger.debug(to_text(exc))
        parameter = None
    if parameter is None:
        return u"{0} is not a parameter of this family".format(name)
    try:
        if parameter.IsReadOnly:
            return u"{0} is read only".format(name)
        if not parameter.Set(value):
            return u"{0} would not take the value".format(name)
    except BaseException as exc:
        logger.debug(to_text(exc))
        return u"{0} refused: {1}".format(name, to_text(exc))
    return u""


def location_of(instance):
    try:
        return instance.Location.Point
    except BaseException as exc:
        logger.debug(to_text(exc))
        return None


def table_cell(text):
    text = to_text(text).replace(u"|", u"/")
    text = text.replace(u"\r", u" ").replace(u"\n", u" ").strip()
    return text or u"-"


# --- the file ---------------------------------------------------------------

def pick_path():
    try:
        return forms.pick_file(files_filter=FILES_FILTER,
                               title=u"Pick a file of survey coordinates")
    except BaseException as exc:
        logger.debug(to_text(exc))
        return None


def pick_one(options, title):
    """One choice from a list, or None when cancelled."""
    answer = forms.SelectFromList.show(
        options, multiselect=False, title=title, button_name=u"Use this")
    if isinstance(answer, list):
        answer = answer[0] if answer else None
    return to_text(answer) if answer else None


def ask_columns(header, rows):
    """{role: index} picked by the user, or None when cancelled."""
    width = csvpoints.column_count(header, rows)
    labels = [csvpoints.column_label(index, header, rows)
              for index in range(width)]
    columns = {}
    for role, prompt in PICK_ORDER:
        options = list(labels)
        if role == u"elevation":
            options.append(NO_ELEVATION)
        elif role == u"name":
            options.append(NO_NAME)
        answer = pick_one(options, u"{0}: which column is {1}?".format(
            TITLE, prompt))
        if answer is None:
            return None
        if answer in labels:
            columns[role] = labels.index(answer)
    return columns


def ask_elevation():
    """(metres, text) for every point, or None when cancelled. Raises
    ParseError on something that is not a number."""
    answer = forms.ask_for_string(
        default=u"",
        prompt=u"The file has no elevation column. Elevation (Z) for "
               u"every point, in metres",
        title=TITLE)
    if answer is None:
        return None
    return (model.parse_number(answer, u"Elevation"),
            to_text(answer).strip())


# --- placing ----------------------------------------------------------------

class Plan(object):
    """A point with where it goes in the model."""

    def __init__(self, point, internal, level, offset_feet, below_all):
        self.point = point
        self.internal = internal
        self.level = level
        self.offset_feet = offset_feet
        self.below_all = below_all
        self.instance = None
        self.actual = None


def plan_points(points, frame, levels):
    plans = []
    for point in points:
        shared_feet = tuple(model.metres_to_feet(value)
                            for value in point.shared())
        internal = model.to_internal(shared_feet, frame)
        if internal is None:
            return None
        chosen = model.choose_level(internal[2], levels)
        if chosen is None:
            return None
        level, offset_feet, below_all = chosen
        plans.append(Plan(point, internal, level, offset_feet, below_all))
    return plans


def points_table(plans, read_back=False):
    """One markdown table, whole, for one print_md call."""
    lines = [u"| Line | Name | Northing | Easting | Elevation | Level |",
             u"| :--- | :--- | :--- | :--- | :--- | :--- |"]
    for plan in plans:
        values = plan.actual if read_back else plan.point.shared()
        lines.append(u"| {0} | {1} | {2} | {3} | {4} | {5} |".format(
            table_cell(plan.point.line), table_cell(plan.point.name),
            table_cell(model.format_metres(values[1])),
            table_cell(model.format_metres(values[0])),
            table_cell(model.format_metres(values[2])),
            table_cell(to_text(plan.level.Name))))
    return u"\n".join(lines)


def print_skipped(problems, already):
    if problems:
        output.print_md(u"#### Rows not read")
        output.print_md(u"\n".join(
            [u"| Line | Problem |", u"| :--- | :--- |"] +
            [u"| {0} | {1} |".format(table_cell(line), table_cell(problem))
             for line, problem in problems]))
    if already:
        output.print_md(u"#### Already marked, skipped")
        output.print_md(u"\n".join(
            [u"| Line | Name | Northing | Easting | Elevation |",
             u"| :--- | :--- | :--- | :--- | :--- |"] +
            [u"| {0} | {1} | {2} | {3} | {4} |".format(
                table_cell(point.line), table_cell(point.name),
                table_cell(model.format_metres(point.northing)),
                table_cell(model.format_metres(point.easting)),
                table_cell(model.format_metres(point.elevation)))
             for point in already]))


def diagnose(frame, plan, placed, actual_shared_feet):
    output.print_md(u"#### What the conversion did")
    output.print_md(u"_Line {0} of the file. All in feet unless said "
                    u"otherwise._".format(plan.point.line))
    output.print_md(u"```")
    output.print_md(u"frame origin  E {0}  N {1}  Z {2}".format(
        *[repr(value) for value in frame.origin]))
    output.print_md(u"frame x_axis  {0}".format(repr(frame.x_axis)))
    output.print_md(u"frame y_axis  {0}".format(repr(frame.y_axis)))
    output.print_md(u"determinant   {0}".format(repr(frame.determinant())))
    output.print_md(u"asked, shared {0}".format(repr(tuple(
        model.metres_to_feet(value) for value in plan.point.shared()))))
    output.print_md(u"computed, int {0}".format(repr(tuple(plan.internal))))
    if placed is not None:
        output.print_md(u"placed at,int ({0}, {1}, {2})".format(
            repr(placed.X), repr(placed.Y), repr(placed.Z)))
    output.print_md(u"read back,shr {0}".format(
        repr(tuple(actual_shared_feet))))
    output.print_md(u"```")


def place_all(doc, frame, plans):
    """Place, correct, write and check every marker inside an open
    transaction. Returns (error message or u"", notes). On an error the
    caller rolls back."""
    notes = []
    symbol = find_symbol(doc)
    if symbol is not None:
        # Already in the model: bring it up to the extension's copy, so a
        # changed marker family reaches models placed before it.
        note = family.reload_family(doc, DB, asset_path())
        if note:
            notes.append(note)
        symbol = find_symbol(doc)
    if symbol is None:
        if not load_marker_family(doc):
            return (u"The marker family is missing.\n\nIt has to be made "
                    u"once in Revit and saved as\n{0}\n\nGeneric Model, not "
                    u"hosted, not workplane based, with text parameters "
                    u"AVH_Easting, AVH_Northing, AVH_Elevation and "
                    u"AVH_Point_Name.".format(asset_path())), notes
        symbol = find_symbol(doc)
    if symbol is None:
        return u"The marker family loaded but no type was found in it.", \
            notes
    try:
        if not symbol.IsActive:
            symbol.Activate()
    except BaseException as exc:
        logger.debug(to_text(exc))

    for plan in plans:
        point = DB.XYZ(plan.internal[0], plan.internal[1], plan.internal[2])
        plan.instance = doc.Create.NewFamilyInstance(
            point, symbol, plan.level,
            DB.Structure.StructuralType.NonStructural)

    # New elements report (0, 0, 0) until the document regenerates; see
    # Place at Coordinate, where believing that cost two live runs.
    # Once for all of them, not once per point.
    doc.Regenerate()

    moved = 0
    for plan in plans:
        placed = location_of(plan.instance)
        if placed is None:
            return (u"Line {0}: the marker was placed but its position could "
                    u"not be read back.".format(plan.point.line)), notes
        delta = (plan.internal[0] - placed.X, plan.internal[1] - placed.Y,
                 plan.internal[2] - placed.Z)
        if all(abs(value) < 1e-9 for value in delta):
            continue
        try:
            DB.ElementTransformUtils.MoveElement(
                doc, plan.instance.Id, DB.XYZ(*delta))
            moved += 1
        except BaseException as exc:
            logger.debug(to_text(exc))
    if moved:
        doc.Regenerate()
        notes.append(u"Revit placed {0} marker(s) off their points and they "
                     u"were moved back.".format(moved))

    refused = {}
    for plan in plans:
        for role, parameter_name in PARAMS:
            value = plan.point.texts.get(role, u"")
            if role == u"name" and not value:
                continue
            note = set_text(plan.instance, parameter_name, to_text(value))
            if note:
                refused[note] = refused.get(note, 0) + 1

        placed = location_of(plan.instance)
        actual_feet = shared_of(doc, placed) if placed is not None else None
        if actual_feet is None:
            return (u"Line {0}: the marker's shared coordinates could not "
                    u"be read back.".format(plan.point.line)), notes
        plan.actual = tuple(model.feet_to_metres(value)
                            for value in actual_feet)
        ok, deltas = model.agree(plan.point.shared(), plan.actual)
        if not ok:
            diagnose(frame, plan, placed, actual_feet)
            logger.error(u"coordinate mismatch: {0}".format(
                model.describe_deltas(deltas)))
            return (u"Line {0} ({1}) did not land where the file says: "
                    u"{2}.\n\nThe numbers behind it are in the output "
                    u"window. Send them on rather than reading them.".format(
                        plan.point.line, plan.point.name or u"no name",
                        model.describe_deltas(deltas))), notes

    for note, count in sorted(refused.items()):
        notes.append(u"{0} ({1} marker(s))".format(note, count))
    return u"", notes


# --- the run ----------------------------------------------------------------

def confirm(plans, columns, header, delimiter, problems, already, frame,
            path):
    """u"place", u"columns" or None."""
    first = plans[0].point
    origin = tuple(model.feet_to_metres(value) for value in frame.origin)
    lines = [u"{0} marker(s) to place from {1}.".format(
        len(plans), os.path.basename(path)), u"",
        u"Separated by {0}. Columns:".format(
            csvpoints.describe_delimiter(delimiter))]
    lines.extend(u"  " + text for text in
                 csvpoints.describe_columns(columns, header))
    lines.extend([
        u"", u"First point, line {0}{1}:".format(
            first.line, u" ({0})".format(first.name) if first.name else u""),
        u"  N {0}".format(model.format_metres(first.northing)),
        u"  E {0}".format(model.format_metres(first.easting)),
        u"  Z {0}".format(model.format_metres(first.elevation)),
        u"  on level {0}".format(to_text(plans[0].level.Name))])
    if problems:
        lines.extend([u"", u"{0} row(s) could not be read and are "
                      u"skipped.".format(len(problems))])
    if already:
        lines.extend([u"", u"{0} point(s) already have a marker and are "
                      u"skipped.".format(len(already))])
    lines.extend([
        u"", u"Every point is listed in the output window. Check the "
        u"first one reads the way the file means it.", u"",
        u"This model's internal origin sits at N {0}, E {1}. If those two "
        u"look the wrong way round, the survey point is transposed and "
        u"every marker will land in the wrong place.".format(
            model.format_metres(origin[1]), model.format_metres(origin[0]))])
    place_label = u"Place {0} marker(s)".format(len(plans))
    answer = forms.alert(u"\n".join(lines), title=TITLE,
                         options=[place_label, u"Choose columns",
                                  u"Cancel"])
    if answer == place_label:
        return u"place"
    if answer == u"Choose columns":
        return u"columns"
    return None


def run():
    doc = revit.doc
    if doc is None:
        forms.alert(u"No active Revit document.", title=TITLE)
        return

    frame = project_frame(doc)
    if frame is None or not frame.usable():
        forms.alert(
            u"This model's shared coordinates could not be read, so survey "
            u"coordinates cannot be converted. Check that the project "
            u"location and survey point are set up.", title=TITLE)
        return

    levels = model_levels(doc)
    if not levels:
        forms.alert(u"This model has no levels to host a marker on.",
                    title=TITLE)
        return

    path = pick_path()
    if not path:
        return
    try:
        text = csvpoints.read_file(path)
    except BaseException as exc:
        forms.alert(u"The file could not be read: {0}".format(to_text(exc)),
                    title=TITLE)
        return

    header, rows, delimiter = csvpoints.read_table(text)
    if not rows:
        forms.alert(u"There are no rows of points in that file.",
                    title=TITLE)
        return

    columns = csvpoints.guess_columns(header)
    if not csvpoints.usable_guess(columns):
        columns = None

    existing = existing_markers(doc)

    while True:
        if columns is None:
            columns = ask_columns(header, rows)
            if columns is None:
                return
            clashes = csvpoints.clashing_columns(columns)
            if clashes:
                forms.alert(u"One column was picked for both {0} and {1}. "
                            u"Nothing was placed.".format(*clashes[0]),
                            title=TITLE)
                return

        fixed = None
        if columns.get(u"elevation") is None:
            try:
                fixed = ask_elevation()
            except model.ParseError as exc:
                forms.alert(to_text(exc), title=TITLE)
                return
            if fixed is None:
                return

        points, problems = csvpoints.parse_points(rows, columns, fixed)
        fresh, already = csvpoints.split_existing(points, existing)

        output.print_md(u"### {0}: {1}".format(
            TITLE, table_cell(os.path.basename(path))))
        print_skipped(problems, already)
        if not fresh:
            forms.alert(
                u"Nothing to place: {0} point(s) read, {1} already marked, "
                u"{2} row(s) not read. The rows are listed in the output "
                u"window.".format(len(points), len(already), len(problems)),
                title=TITLE)
            return

        plans = plan_points(fresh, frame, levels)
        if plans is None:
            forms.alert(u"The points could not be converted to this "
                        u"model's coordinates.", title=TITLE)
            return
        output.print_md(u"#### To place")
        output.print_md(points_table(plans))

        answer = confirm(plans, columns, header, delimiter, problems,
                         already, frame, path)
        if answer == u"place":
            break
        if answer == u"columns":
            columns = None
            continue
        return

    transaction = DB.Transaction(doc, TITLE)
    transaction.Start()
    try:
        error, notes = place_all(doc, frame, plans)
    except BaseException as exc:
        transaction.RollBack()
        forms.alert(u"Nothing was placed. The run stopped with: {0}".format(
            to_text(exc)), title=TITLE)
        logger.error(to_text(exc))
        return
    if error:
        transaction.RollBack()
        forms.alert(error + u"\n\nNothing was placed.", title=TITLE)
        return

    status = transaction.Commit()
    if status != DB.TransactionStatus.Committed:
        forms.alert(u"Revit rejected the change, so nothing was placed "
                    u"({0}).".format(to_text(status)), title=TITLE)
        return

    output.print_md(u"#### Placed, as read back from Revit")
    output.print_md(points_table(plans, read_back=True))
    output.print_md(u"{0} marker(s) placed, every one within {1} mm of the "
                    u"file.".format(len(plans),
                                    model.format_metres(model.TOLERANCE_MM,
                                                        0)))
    below = [plan for plan in plans if plan.below_all]
    if below:
        output.print_md(u"_{0} point(s) are below every level, so they hang "
                        u"under the lowest one._".format(len(below)))
    for note in notes:
        output.print_md(u"- {0}".format(table_cell(note)))


if __name__ == "__main__":
    run()
