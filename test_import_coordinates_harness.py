# -*- coding: utf-8 -*-
"""
Runs the real Import Coordinates script against a mocked Revit.

As with Place at Coordinate, the thing worth testing is the number: every
scenario checks where each marker actually landed, in shared
coordinates, against what the file says. The fake project location is a
real rotation about an ISN93 sized origin, so an inversion done the wrong
way fails.

The file side is tested on real bytes written to disk: Excel's
Windows-1252 semicolon CSV with Icelandic headers and decimal commas,
comma separated survey output, tabs, spaces, no header at all.

Run outside Revit:

    python test_import_coordinates_harness.py
"""

import io
import math
import os
import runpy
import shutil
import sys
import tempfile
import types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "lib"))

SCRIPT = os.path.join(HERE, "AVH.tab", "Model.panel",
                      "Import Coordinates.pushbutton", "script.py")

from avh_coords import model, csvpoints  # noqa: E402

results = []


def check(name, condition, detail=""):
    results.append((name, bool(condition), detail))


def safely(function, *args):
    try:
        return function(*args)
    except Exception as exc:
        return u"<raised {0}>".format(exc)


def close(a, b, tolerance=1e-3):
    return abs(a - b) < tolerance


def table_problems(printed, header, data_rows=None):
    """Why the table starting with `header` did not go out whole, in one
    print_md call, every column :---, no empty cells."""
    tables = [text for text in printed if text.startswith(header)]
    if not tables:
        return [u"no call starts with the header"]
    problems = []
    for table in tables:
        rows = table.split(u"\n")
        if len(rows) < 3:
            problems.append(u"header without rows in its call")
        if data_rows is not None and len(rows) - 2 != data_rows:
            problems.append(u"{0} data rows, wanted {1}".format(
                len(rows) - 2, data_rows))
        columns = header.count(u"|")
        if [cell.strip() for cell in rows[1].split(u"|")[1:-1]] != \
                [u":---"] * (columns - 1):
            problems.append(u"not every column :---: " + rows[1])
        for row in rows:
            if row.count(u"|") != columns:
                problems.append(u"not the header's column count: " + row)
            if u"" in [cell.strip() for cell in row.split(u"|")[1:-1]]:
                problems.append(u"empty cell: " + row)
    strays = [text for text in printed
              if text.lstrip().startswith(u"|") and not
              (len(text.split(u"\n")) >= 3 and
               set(text.split(u"\n")[1]) <= set(u"|-: "))]
    if strays:
        problems.append(u"table lines in calls of their own")
    return problems


FEET = 1.0 / model.METRES_PER_FOOT
ANGLE = math.radians(30.0)
ORIGIN_E = 1352000.0 * FEET
ORIGIN_N = 1329000.0 * FEET
ORIGIN_Z = 12.0 * FEET


# --------------------------------------------------------------------------
# The fake Revit
# --------------------------------------------------------------------------

class FakeXYZ(object):
    def __init__(self, x, y, z):
        self.X = x
        self.Y = y
        self.Z = z


class FakePosition(object):
    def __init__(self, east, north, elevation):
        self.EastWest = east
        self.NorthSouth = north
        self.Elevation = elevation


class FakeProjectLocation(object):
    def __init__(self, degenerate=False):
        self.degenerate = degenerate

    def GetProjectPosition(self, point):
        if self.degenerate:
            return FakePosition(ORIGIN_E, ORIGIN_N, ORIGIN_Z)
        east = ORIGIN_E + point.X * math.cos(ANGLE) - point.Y * math.sin(ANGLE)
        north = ORIGIN_N + point.X * math.sin(ANGLE) + point.Y * math.cos(ANGLE)
        return FakePosition(east, north, ORIGIN_Z + point.Z)


class FakeParameter(object):
    def __init__(self):
        self.value = None
        self.IsReadOnly = False

    def Set(self, value):
        self.value = value
        return True


class FakeFamily(object):
    def __init__(self, name):
        self.Name = name


class FakeSymbol(object):
    def __init__(self, family_name=u"AVH_Coordinate_Marker"):
        self.Family = FakeFamily(family_name)
        self.IsActive = False
        self.activated = 0

    def Activate(self):
        self.activated += 1
        self.IsActive = True


class FakeLocation(object):
    """(0, 0, 0) until the document regenerates, as Revit does."""

    def __init__(self, point, instance):
        self._point = point
        self._instance = instance

    @property
    def Point(self):
        if not self._instance.regenerated:
            return FakeXYZ(0.0, 0.0, 0.0)
        return self._point


class FakeInstance(object):
    def __init__(self, point, symbol, level, missing_params=(),
                 regenerated=False):
        self.Id = id(self)
        self.regenerated = regenerated
        self.Location = FakeLocation(point, self)
        self.Symbol = symbol
        self.level = level
        self.parameters = {}
        for name in ("AVH_Easting", "AVH_Northing", "AVH_Elevation",
                     "AVH_Point_Name"):
            if name not in missing_params:
                self.parameters[name] = FakeParameter()

    def LookupParameter(self, name):
        return self.parameters.get(name)

    def value(self, name):
        parameter = self.parameters.get(name)
        return parameter.value if parameter else None


class FakeLevel(object):
    def __init__(self, name, elevation_metres):
        self.Name = name
        self.Elevation = elevation_metres * FEET


class FakeCreate(object):
    def __init__(self, doc):
        self.doc = doc

    def NewFamilyInstance(self, point, symbol, level, structural_type):
        actual = point
        if self.doc.place_offset is not None:
            actual = FakeXYZ(point.X + self.doc.place_offset[0],
                             point.Y + self.doc.place_offset[1],
                             point.Z + self.doc.place_offset[2])
        instance = FakeInstance(actual, symbol, level,
                                self.doc.missing_params)
        self.doc.instances.append(instance)
        return instance


class FakeTransformUtils(object):
    doc = None

    @staticmethod
    def MoveElement(document, element_id, delta):
        doc = FakeTransformUtils.doc
        if doc.move_raises:
            raise Exception("this element cannot be moved")
        for instance in doc.instances:
            if instance.Id == element_id:
                point = instance.Location._point
                # A moved element is stale until the next regeneration.
                instance.regenerated = False
                instance.Location = FakeLocation(FakeXYZ(
                    point.X + delta.X, point.Y + delta.Y, point.Z + delta.Z),
                    instance)
                doc.moves.append(element_id)
                return
        raise Exception("no such element")


class FakeReference(object):
    """An IronPython out parameter: the implementation sets .Value."""

    def __init__(self):
        self.Value = None


class FakeLoadOptionsBase(object):
    """Stands in for DB.IFamilyLoadOptions, the interface the script's
    load options derive from."""


class FakeDocument(object):
    def __init__(self, symbols=None, levels=None, degenerate=False,
                 load_succeeds=True, place_offset=None, missing_params=(),
                 commit_status="Committed", move_raises=False,
                 reload_raises=False):
        self.ActiveProjectLocation = FakeProjectLocation(degenerate)
        self.symbols = [FakeSymbol()] if symbols is None else list(symbols)
        self.levels = default_levels() if levels is None else list(levels)
        self.Create = FakeCreate(self)
        self.instances = []
        self.load_succeeds = load_succeeds
        self.load_calls = []
        self.place_offset = place_offset
        self.missing_params = set(missing_params)
        self.commit_status = commit_status
        self.move_raises = move_raises
        self.reload_raises = reload_raises
        self.reload_calls = []
        self.reload_overwrite = None
        self.reload_in_transaction = None
        self.regenerations = 0
        self.moves = []
        FakeTransformUtils.doc = self

    def Regenerate(self):
        self.regenerations += 1
        for instance in self.instances:
            instance.regenerated = True

    def LoadFamily(self, path, options=None):
        """One argument loads a missing family. With load options it is
        a reload over the copy in the model, answered as IronPython
        answers an out parameter, (loaded, family)."""
        if options is not None:
            self.reload_calls.append(path)
            self.reload_in_transaction = "start" in FakeTransaction.log
            if self.reload_raises:
                raise Exception("the family is owned by another user")
            ref = FakeReference()
            options.OnFamilyFound(True, ref)
            self.reload_overwrite = ref.Value
            return (True, None)
        self.load_calls.append(path)
        if not self.load_succeeds:
            return False
        self.symbols.append(FakeSymbol())
        return True

    def snapshot(self):
        return list(self.instances), list(self.symbols)

    def restore(self, state):
        self.instances, self.symbols = list(state[0]), list(state[1])


class FakeCollector(object):
    def __init__(self, doc):
        self.doc = doc
        self.cls = None

    def OfClass(self, cls):
        self.cls = cls
        return self

    def __iter__(self):
        if self.cls is FakeSymbol:
            return iter(list(self.doc.symbols))
        if self.cls is FakeLevel:
            return iter(list(self.doc.levels))
        if self.cls is FakeInstance:
            return iter(list(self.doc.instances))
        return iter([])


class FakeTransaction(object):
    log = []

    def __init__(self, doc, name):
        self.doc = doc
        self.state = None

    def Start(self):
        self.state = self.doc.snapshot()
        FakeTransaction.log.append("start")

    def RollBack(self):
        self.doc.restore(self.state)
        FakeTransaction.log.append("rollback")

    def Commit(self):
        FakeTransaction.log.append("commit")
        if self.doc.commit_status != "Committed":
            self.doc.restore(self.state)
        return self.doc.commit_status


class Namespace(object):
    def __init__(self, **kwargs):
        for key, value in kwargs.items():
            setattr(self, key, value)


class Recorder(object):
    """The user. `picks` are column numbers (1 based) or "none", in the
    order the pickers ask; `confirms` are "place", "columns" or "cancel"
    for each confirmation dialog."""

    def __init__(self, path, picks=(), confirms=("place",), strings=()):
        self.path = path
        self.picks = list(picks)
        self.confirms = list(confirms)
        self.strings = list(strings)
        self.alerts = []
        self.printed = []
        self.picker_titles = []
        self.picker_options = []
        self.prompts = []

    def pick_file(self, **kwargs):
        self.pick_kwargs = kwargs
        return self.path

    def select(self, options, multiselect=False, title=u"", **kwargs):
        self.picker_titles.append(title)
        self.picker_options.append(list(options))
        if not self.picks:
            return None
        pick = self.picks.pop(0)
        if pick == "none":
            return [option for option in options
                    if option.startswith(u"None")][0]
        wanted = u"Column {0}".format(pick)
        for option in options:
            if option == wanted or option.startswith(wanted + u":") or \
                    option.startswith(wanted + u" "):
                return option
        return None

    def ask_for_string(self, default=u"", prompt=u"", title=u"", **kwargs):
        self.prompts.append(prompt)
        return self.strings.pop(0) if self.strings else None

    def alert(self, message, **kwargs):
        self.alerts.append(message)
        options = kwargs.get("options")
        if options:
            answer = self.confirms.pop(0) if self.confirms else "cancel"
            if answer == "place":
                return options[0]
            if answer == "columns":
                return u"Choose columns"
            return u"Cancel"
        return None

    def print_md(self, text):
        self.printed.append(text)

    def text(self):
        return u"\n".join(self.alerts + self.printed)


def run_script(doc, recorder):
    del FakeTransaction.log[:]
    db = Namespace(
        XYZ=FakeXYZ,
        FilteredElementCollector=FakeCollector,
        FamilySymbol=FakeSymbol,
        FamilyInstance=FakeInstance,
        Level=FakeLevel,
        Transaction=FakeTransaction,
        TransactionStatus=Namespace(Committed="Committed"),
        Structure=Namespace(
            StructuralType=Namespace(NonStructural="NonStructural")),
        ElementTransformUtils=FakeTransformUtils,
        IFamilyLoadOptions=FakeLoadOptionsBase,
        FamilySource=Namespace(Family="Family"),
    )
    pyrevit = types.ModuleType("pyrevit")
    pyrevit.revit = Namespace(doc=doc, uidoc=None)
    pyrevit.DB = db
    pyrevit.forms = Namespace(
        alert=recorder.alert, ask_for_string=recorder.ask_for_string,
        pick_file=recorder.pick_file,
        SelectFromList=Namespace(show=recorder.select))
    pyrevit.script = Namespace(
        get_output=lambda: Namespace(print_md=recorder.print_md),
        get_logger=lambda: Namespace(error=lambda *a: None,
                                     debug=lambda *a: None,
                                     info=lambda *a: None))
    sys.modules["pyrevit"] = pyrevit
    try:
        runpy.run_path(SCRIPT, run_name="__main__")
    finally:
        sys.modules.pop("pyrevit", None)
    return recorder


def default_levels():
    return [FakeLevel(u"DA11.E01", 0.0), FakeLevel(u"DA11.E02", 4.0),
            FakeLevel(u"DA11.E03", 8.0)]


def shared_for_internal(x_m, y_m, z_m):
    point = FakeXYZ(x_m * FEET, y_m * FEET, z_m * FEET)
    position = FakeProjectLocation().GetProjectPosition(point)
    return tuple(model.feet_to_metres(value) for value in
                 (position.EastWest, position.NorthSouth, position.Elevation))


def landed(instance):
    position = FakeProjectLocation().GetProjectPosition(
        instance.Location._point)
    return tuple(model.feet_to_metres(value) for value in
                 (position.EastWest, position.NorthSouth, position.Elevation))


def same_place(a, b):
    return all(close(a[i], b[i]) for i in range(3))


def comma(value):
    return (u"{0:.3f}".format(value)).replace(u".", u",")


# Three points, (E, N, Z) metres, at internal positions on two storeys.
P1 = shared_for_internal(10.0, 20.0, 6.0)    # E02 + 2 m
P2 = shared_for_internal(-5.0, 3.0, 9.5)     # E03 + 1.5 m
P3 = shared_for_internal(40.0, -12.0, 0.25)  # E01
POINTS = [(u"SP-01", P1), (u"Þúfa 2", P2), (u"SP-03", P3)]

TMP = tempfile.mkdtemp(prefix="avh_import_coords_")


def write(name, text, encoding="utf-8"):
    path = os.path.join(TMP, name)
    with io.open(path, "wb") as handle:
        handle.write(text.encode(encoding))
    return path


def icelandic_csv(points=POINTS):
    """Excel's "CSV (semicolon delimited)" on an Icelandic Windows:
    Windows-1252, semicolons, decimal commas, name first, north before
    east."""
    lines = [u"Nafn;Norður (m);Austur (m);Hæð"]
    for name, (east, north, elevation) in points:
        lines.append(u"{0};{1};{2};{3}".format(
            name, comma(north), comma(east), comma(elevation)))
    return u"\r\n".join(lines) + u"\r\n"


# --------------------------------------------------------------------------
# The file, no Revit at all
# --------------------------------------------------------------------------

check("decode: Windows-1252 Icelandic",
      csvpoints.decode_bytes(u"Hæð;Þúfa".encode("cp1252")) == u"Hæð;Þúfa")
check("decode: UTF-8 with a byte order mark loses the mark",
      csvpoints.decode_bytes(b"\xef\xbb\xbf" + u"Nafn;Hæð".encode("utf-8"))
      == u"Nafn;Hæð")
check("decode: UTF-16 with a byte order mark",
      csvpoints.decode_bytes(u"N;E;Z".encode("utf-16")) == u"N;E;Z")
check("decode: plain UTF-8",
      csvpoints.decode_bytes(u"Norður".encode("utf-8")) == u"Norður")
check("decode: an even length ASCII file is not read as UTF-16",
      csvpoints.decode_bytes(b"N;E;Z\r\n") == u"N;E;Z\r\n")

check("delimiter: semicolons with decimal commas",
      csvpoints.detect_delimiter([u"1;412345,678;512345,678;12,3",
                                  u"2;412346,0;512346,0;12,4"]) == u";")
check("delimiter: commas with decimal points",
      csvpoints.detect_delimiter([u"1,412345.678,512345.678,12.3",
                                  u"2,412346.0,512346.0,12.4"]) == u",")
check("delimiter: tabs",
      csvpoints.detect_delimiter([u"1\t412345,678\t512345,678\t12,3"]) == u"\t")
check("delimiter: spaces with decimal commas are not cut at the commas",
      csvpoints.detect_delimiter([u"1 412345,678 512345,678 12,3",
                                  u"2 412346,1 512346,1 12,4"]) is None)
check("delimiter: spaces with decimal points",
      csvpoints.detect_delimiter([u"1 412345.678 512345.678 12.3"]) is None)

check("split: a quoted name keeps its comma",
      csvpoints.split_line(u'"Brú, austur",1.5,2.5', u",")
      == [u"Brú, austur", u"1.5", u"2.5"])
check("split: a doubled quote is one quote",
      csvpoints.split_line(u'"a ""b""";1', u";") == [u'a "b"', u"1"])
check("split: whitespace runs",
      csvpoints.split_line(u"  P1   1.0\t2.0 ", None) == [u"P1", u"1.0",
                                                          u"2.0"])

header, rows, delimiter = csvpoints.read_table(icelandic_csv())
check("table: the header is found", header is not None and
      header[1:2] == [u"Norður (m)"], repr(header))
check("table: three data rows, numbered as in an editor",
      [line for line, _cells in rows] == [2, 3, 4], repr(rows))
header, rows, _d = csvpoints.read_table(u"\n1;2,5;3,5;4\n\n2;5;6;7\n")
check("table: no header when the first row is numbers", header is None)
check("table: blank lines skipped, line numbers kept",
      [line for line, _cells in rows] == [2, 4], repr(rows))

check("header: Icelandic with units and accents",
      csvpoints.guess_columns([u"Nafn", u"Norður (m)", u"Austur [m]",
                               u"Hæð"]) ==
      {u"name": 0, u"northing": 1, u"easting": 2, u"elevation": 3})
check("header: English, any case",
      csvpoints.guess_columns([u"Point", u"EASTING", u"Northing", u"Z"]) ==
      {u"name": 0, u"easting": 1, u"northing": 2, u"elevation": 3})
check("header: X and Y are never taken for north or east",
      not csvpoints.usable_guess(
          csvpoints.guess_columns([u"ID", u"X", u"Y", u"Z"])))
check("header: X and Y are not given any role at all",
      csvpoints.guess_columns([u"ID", u"X", u"Y", u"Z"]) ==
      {u"name": 0, u"elevation": 3})
check("header: a header with one number in it is still a header",
      csvpoints.looks_like_header([u"2026", u"Norður", u"Austur"]))
check("header: a row with two numbers is data",
      not csvpoints.looks_like_header([u"P1", u"1,5", u"2"]))
check("header: a role two columns claim is not guessed",
      u"northing" not in csvpoints.guess_columns([u"N", u"North", u"E"]))
check("header: an unknown column is left alone",
      csvpoints.guess_columns([u"Kóði", u"N", u"E"]) ==
      {u"northing": 1, u"easting": 2})

check("clash: one column for north and east is caught",
      csvpoints.clashing_columns({u"northing": 1, u"easting": 1})
      == [(u"northing", u"easting")])

points, problems = csvpoints.parse_points(
    [(2, [u"A", u"100,5", u"200,25", u"3"]),
     (3, [u"B", u"", u"200", u"3"]),
     (4, [u"C", u"abc", u"200", u"3"]),
     (5, [u"D", u"1"])],
    {u"name": 0, u"northing": 1, u"easting": 2, u"elevation": 3})
check("points: a good row is read, in (E, N, Z)",
      len(points) == 1 and points[0].shared() == (200.25, 100.5, 3.0),
      repr([p.shared() for p in points]))
check("points: the file's own text is kept for the parameters",
      points and points[0].texts[u"northing"] == u"100,5")
check("points: bad rows named by line",
      [line for line, _p in problems] == [3, 4, 5], repr(problems))
check("points: an empty value says which",
      u"Northing is empty" in problems[0][1], repr(problems))
check("points: a short row is a problem, not a crash",
      len(problems) == 3 and problems[2][1].endswith(u"is empty"),
      repr(problems))

points, problems = csvpoints.parse_points(
    [(1, [u"1", u"2"])], {u"northing": 0, u"easting": 1},
    (5.5, u"5,5"))
check("points: a fixed elevation fills a missing column",
      points and points[0].elevation == 5.5 and
      points[0].texts[u"elevation"] == u"5,5")

a = csvpoints.Point(1, u"a", 100.0, 200.0, 3.0, {})
b = csvpoints.Point(2, u"b", 100.9995, 200.0, 3.0, {})
fresh, already = csvpoints.split_existing(
    [a, b], [(100.0004, 199.9996, 3.0), (101.0, 200.0, 3.0)])
check("existing: within a millimetre is already marked, across a "
      "metre boundary too", [p.name for p in already] == [u"a", u"b"],
      repr([p.name for p in already]))
fresh, already = csvpoints.split_existing([a], [(100.0, 200.0, 3.01)])
check("existing: a centimetre off in Z is a new point",
      [p.name for p in fresh] == [u"a"])


# --------------------------------------------------------------------------
# 1. The ordinary run: Excel's Icelandic CSV
# --------------------------------------------------------------------------

path = write("survey.csv", icelandic_csv(), "cp1252")
doc = FakeDocument()
recorder = run_script(doc, Recorder(path))

check("place: three markers", len(doc.instances) == 3,
      str(len(doc.instances)) + recorder.text())
for index, (name, target) in enumerate(POINTS):
    if index < len(doc.instances):
        got = landed(doc.instances[index])
        check(u"place: {0} landed where the file says".format(name),
              same_place(got, target), u"{0} vs {1}".format(got, target))
        check(u"place: {0} carries its name".format(name),
              doc.instances[index].value("AVH_Point_Name") == name)
check("place: hosted on the level below each point",
      [i.level.Name for i in doc.instances] ==
      [u"DA11.E02", u"DA11.E03", u"DA11.E01"],
      repr([i.level.Name for i in doc.instances]))
check("place: the file's text goes into the parameters, decimal comma "
      "and all",
      doc.instances and doc.instances[0].value("AVH_Northing")
      == comma(P1[1]) and doc.instances[0].value("AVH_Easting")
      == comma(P1[0]), repr(doc.instances[0].value("AVH_Northing")
                            if doc.instances else None))
check("place: no column picker, the header settled it",
      not recorder.picker_titles, repr(recorder.picker_titles))
check("place: the confirmation shows the mapping",
      u"Norður (m)" in recorder.alerts[0] and u"Austur (m)" in
      recorder.alerts[0], recorder.alerts[0] if recorder.alerts else u"")
check("place: and the internal origin, northing first",
      u"N {0}, E {1}".format(
          model.format_metres(model.feet_to_metres(ORIGIN_N)),
          model.format_metres(model.feet_to_metres(ORIGIN_E)))
      in recorder.text())
check("place: committed, once",
      FakeTransaction.log == ["start", "commit"], str(FakeTransaction.log))
check("place: one regeneration for all of them, nothing moved",
      doc.regenerations == 1 and not doc.moves,
      u"{0} {1}".format(doc.regenerations, doc.moves))
check("place: the symbol was activated once",
      doc.symbols[0].activated == 1)
problems = table_problems(
    recorder.printed,
    u"| Line | Name | Northing | Easting | Elevation | Level |", 3)
check("place: tables go out whole, :--- columns", not problems, problems)
check("place: the read back table is printed",
      u"Placed, as read back from Revit" in recorder.text())
check("place: the file filter offers csv and txt",
      u"*.csv" in recorder.pick_kwargs.get("files_filter", u""))


# --------------------------------------------------------------------------
# 2. Files the header does not settle
# --------------------------------------------------------------------------

# No header, P,E,N,Z with decimal points: the user picks, N first.
lines = [u"{0},{1:.3f},{2:.3f},{3:.3f}".format(name, e, n, z)
         for name, (e, n, z) in POINTS]
path = write("penz.csv", u"\n".join(lines))
doc = FakeDocument()
recorder = run_script(doc, Recorder(path, picks=[3, 2, 4, 1]))
check("no header: the pickers ask northing, easting, elevation, name",
      [t.split(u"which column is ")[-1] for t in recorder.picker_titles]
      == [u"Northing (N/S)?", u"Easting (E/W)?", u"Elevation (Z)?",
          u"Point name?"], repr(recorder.picker_titles))
check("no header: the options show the first value",
      recorder.picker_options and any(
          u"first value" in option for option in recorder.picker_options[0]))
check("no header: all three placed where the file says",
      len(doc.instances) == 3 and all(
          same_place(landed(doc.instances[i]), POINTS[i][1])
          for i in range(3)), recorder.text())

# X and Y: asked, never guessed.
lines = [u"ID;X;Y;Z"] + [u"{0};{1};{2};{3}".format(
    name, comma(e), comma(n), comma(z)) for name, (e, n, z) in POINTS]
path = write("xy.csv", u"\n".join(lines))
doc = FakeDocument()
recorder = run_script(doc, Recorder(path, picks=[3, 2, 4, 1]))
check("X/Y header: the user is asked", len(recorder.picker_titles) == 4)
check("X/Y header: with the header in the options",
      bool(recorder.picker_options) and
      any(option.startswith(u"Column 2: X") for option in
          recorder.picker_options[0]), repr(recorder.picker_options[:1]))
check("X/Y header: placed right when picked right",
      len(doc.instances) == 3 and same_place(landed(doc.instances[0]), P1))

# "Choose columns" overrides a header that was taken at its word.
path = write("survey2.csv", icelandic_csv(), "cp1252")
doc = FakeDocument()
recorder = run_script(doc, Recorder(path, picks=[3, 2, 4, 1],
                                    confirms=["columns", "place"]))
check("choose columns: the pickers come up after the first confirmation",
      len(recorder.picker_titles) == 4)
check("choose columns: and the second confirmation is asked",
      len([a for a in recorder.alerts if u"Choose columns" not in a and
           u"marker(s) to place" in a]) == 2)
# North and east swapped on purpose: lands somewhere else, but the
# readback checks against the file as read, so it still agrees. What
# this pins is that the picks were used.
check("choose columns: the picks are what is used",
      len(doc.instances) == 3 and
      doc.instances[0].value("AVH_Northing") == comma(P1[0]),
      repr(doc.instances[0].value("AVH_Northing") if doc.instances
           else None))

# One column picked for north and east.
doc = FakeDocument()
recorder = run_script(doc, Recorder(write("penz2.csv", u"\n".join(
    [u"{0},{1:.3f},{2:.3f},{3:.3f}".format(name, e, n, z)
     for name, (e, n, z) in POINTS])), picks=[2, 2, 4, 1]))
check("clash: stopped, nothing placed, said why",
      not doc.instances and u"both northing and easting" in
      recorder.text(), recorder.text())
check("clash: no transaction", not FakeTransaction.log)

# No elevation column: asked once.
lines = [u"N;E"] + [u"{0};{1}".format(comma(n), comma(e))
                    for _name, (e, n, z) in POINTS]
doc = FakeDocument()
recorder = run_script(doc, Recorder(write("ne.csv", u"\n".join(lines)),
                                    strings=[u"6,0"]))
check("no elevation column: asked for one",
      recorder.prompts and u"no elevation column" in recorder.prompts[0],
      repr(recorder.prompts))
check("no elevation column: every point at it",
      len(doc.instances) == 3 and all(
          close(landed(i)[2], 6.0) for i in doc.instances))
check("no elevation column: the typed text goes into the parameter",
      doc.instances and doc.instances[0].value("AVH_Elevation") == u"6,0")
check("no elevation column, no names: the name parameter is left alone",
      doc.instances and doc.instances[0].value("AVH_Point_Name") is None)

doc = FakeDocument()
recorder = run_script(doc, Recorder(write("ne2.csv", u"\n".join(lines)),
                                    strings=[u"sex"]))
check("no elevation column, nonsense typed: refused",
      not doc.instances and u"Elevation" in recorder.text())


# --------------------------------------------------------------------------
# 3. Rows that cannot be read, and points already marked
# --------------------------------------------------------------------------

text = icelandic_csv() + u"SP-04;;1000;2\r\nSP-05;abc;1000;2\r\n"
doc = FakeDocument()
recorder = run_script(doc, Recorder(write("bad.csv", text, "cp1252")))
check("bad rows: the good ones are placed", len(doc.instances) == 3)
check("bad rows: listed by line in the output window",
      u"| 5 |" in recorder.text() and u"| 6 |" in recorder.text(),
      recorder.text())
check("bad rows: the confirmation says how many",
      u"2 row(s) could not be read" in recorder.alerts[0])
problems = table_problems(recorder.printed, u"| Line | Problem |", 2)
check("bad rows: their table goes out whole", not problems, problems)

path = write("again.csv", icelandic_csv(), "cp1252")
doc = FakeDocument()
run_script(doc, Recorder(path))
first = list(doc.instances)
recorder = run_script(doc, Recorder(path))
check("import twice: nothing new placed",
      doc.instances == first, str(len(doc.instances)))
check("import twice: said so",
      u"Nothing to place" in recorder.text() and
      u"3 already marked" in recorder.text(), recorder.text())
check("import twice: no transaction", not FakeTransaction.log)

grown = POINTS + [(u"SP-04", shared_for_internal(1.0, 1.0, 4.5))]
recorder = run_script(doc, Recorder(write("grown.csv", icelandic_csv(grown),
                                          "cp1252")))
check("a grown file: only the new point placed",
      len(doc.instances) == 4 and
      doc.instances[-1].value("AVH_Point_Name") == u"SP-04",
      str(len(doc.instances)))
check("a grown file: the others listed as already marked",
      u"Already marked, skipped" in recorder.text())

doc = FakeDocument()
doc.instances.append(FakeInstance(FakeXYZ(0, 0, 0), FakeSymbol(u"Other"),
                                  None, regenerated=True))
first_internal = FakeXYZ(10.0 * FEET, 20.0 * FEET, 6.0 * FEET)
doc.instances.append(FakeInstance(first_internal, FakeSymbol(u"Other"),
                                  None, regenerated=True))
recorder = run_script(doc, Recorder(write("other.csv", icelandic_csv(),
                                          "cp1252")))
check("another family's instance at a point does not count as a marker",
      len(doc.instances) == 5, str(len(doc.instances)))


# --------------------------------------------------------------------------
# 4. Nothing placed when it should not be
# --------------------------------------------------------------------------

doc = FakeDocument()
recorder = run_script(doc, Recorder(path, confirms=["cancel"]))
check("cancelled at the confirmation: nothing placed, no transaction",
      not doc.instances and not FakeTransaction.log)

doc = FakeDocument()
recorder = run_script(doc, Recorder(None))
check("no file picked: nothing at all",
      not doc.instances and not recorder.alerts)

doc = FakeDocument()
recorder = run_script(doc, Recorder(write("empty.csv", u"Nafn;N;E;Z\r\n")))
check("a header and no rows: said so", u"no rows" in recorder.text())

doc = FakeDocument(levels=[])
recorder = run_script(doc, Recorder(path))
check("no levels: refused before the file is asked for",
      not hasattr(recorder, "pick_kwargs") and
      u"no levels" in recorder.text().lower())

doc = FakeDocument(degenerate=True)
recorder = run_script(doc, Recorder(path))
check("no usable shared coordinates: refused",
      not doc.instances and u"shared coordinates" in recorder.text())


# --------------------------------------------------------------------------
# 5. The readback, all or nothing
# --------------------------------------------------------------------------

doc = FakeDocument(place_offset=(0.0, 0.0, -3.0 * FEET))
recorder = run_script(doc, Recorder(path))
check("snapped placements: moved back and kept",
      len(doc.instances) == 3 and all(
          same_place(landed(doc.instances[i]), POINTS[i][1])
          for i in range(3)), recorder.text())
check("snapped placements: regenerated again after the moves",
      doc.regenerations == 2, str(doc.regenerations))
check("snapped placements: reported",
      u"3 marker(s) off their points" in recorder.text())

doc = FakeDocument(place_offset=(0.5 * FEET, 0.0, 0.0), move_raises=True)
recorder = run_script(doc, Recorder(path))
check("wrong landing: the whole import rolled back",
      not doc.instances and "rollback" in FakeTransaction.log,
      str(FakeTransaction.log))
check("wrong landing: the line and the axis are named",
      u"Line 2" in recorder.text() and u"easting off by" in
      recorder.text(), recorder.text())
check("wrong landing: the numbers are in the output window",
      u"What the conversion did" in recorder.text())
check("wrong landing: no success table",
      u"Placed, as read back" not in recorder.text())

doc = FakeDocument(commit_status="RolledBack")
recorder = run_script(doc, Recorder(path))
check("a rejected commit is not reported as success",
      u"Placed, as read back" not in recorder.text() and
      u"rejected" in recorder.text())

doc = FakeDocument(symbols=[], load_succeeds=False)
recorder = run_script(doc, Recorder(path))
check("family missing: nothing placed, says where it goes",
      not doc.instances and u"AVH_Coordinate_Marker.rfa" in
      recorder.text() and "rollback" in FakeTransaction.log)

doc = FakeDocument(symbols=[], load_succeeds=True)
recorder = run_script(doc, Recorder(path))
check("family loadable: loaded once and placed",
      len(doc.load_calls) == 1 and len(doc.instances) == 3)

doc = FakeDocument(missing_params=("AVH_Point_Name",))
recorder = run_script(doc, Recorder(path))
check("a missing parameter: placed, and reported once with a count",
      len(doc.instances) == 3 and recorder.text().count(
          u"AVH_Point_Name is not a parameter") == 1 and
      u"(3 marker(s))" in recorder.text(), recorder.text())


# --------------------------------------------------------------------------

# --------------------------------------------------------------------------
# 6. A marker family already in the model is reloaded from the extension
# --------------------------------------------------------------------------

doc = FakeDocument()
recorder = run_script(doc, Recorder(path))
check("reload: a family already in the model is reloaded once per import",
      len(doc.reload_calls) == 1, str(doc.reload_calls))
check("reload: inside the transaction",
      doc.reload_in_transaction is True)
check("reload: the extension's type values win",
      doc.reload_overwrite is True)
check("reload: all three still placed", len(doc.instances) == 3)

doc = FakeDocument(symbols=[], load_succeeds=True)
run_script(doc, Recorder(path))
check("reload: a family just loaded is not reloaded as well",
      not doc.reload_calls and len(doc.load_calls) == 1)

doc = FakeDocument(reload_raises=True)
recorder = run_script(doc, Recorder(path))
check("reload refused: placed with the model's copy, and said so",
      len(doc.instances) == 3 and u"could not be updated" in
      recorder.text(), recorder.text())

doc = FakeDocument()
run_script(doc, Recorder(path, confirms=["cancel"]))
check("reload: nothing reloaded when the import is cancelled",
      not doc.reload_calls)


shutil.rmtree(TMP, ignore_errors=True)

failed = [entry for entry in results if not entry[1]]
for name, ok, detail in results:
    if not ok:
        print(u"FAIL  {0}{1}".format(
            name, u"  [{0}]".format(detail) if detail else u""))
print(u"{0} checks, {1} passed, {2} failed".format(
    len(results), len(results) - len(failed), len(failed)))
sys.exit(1 if failed else 0)
