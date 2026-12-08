# -*- coding: utf-8 -*-
"""Reading a file of survey points for Import Coordinates.

No Revit here. A file of coordinates arrives in every shape AVH has seen:
semicolon separated with decimal commas out of an Icelandic Excel, comma
separated with decimal points out of a survey controller, tab separated,
space separated, with a header in Icelandic, in English, or none at all.
All of that is decided here, where it can be tested.

**Nothing here guesses which column is north.** A header that says so
plainly (N, Northing, Norður) is taken at its word. A header that says X
and Y is not, because surveyors and programmers disagree about which of
those is north, and a transposed coordinate lands somewhere plausible and
wrong. Those, and files with no header, are put to the user.
"""

import io
import re

from avh_schedules.compat import to_text
from avh_coords import model

ROLES = (u"northing", u"easting", u"elevation", u"name")

# Header names, after `normalise_header`, that settle a column's role.
# X and Y are deliberately absent: see the module docstring.
ALIASES = {
    u"northing": (u"n", u"north", u"northing", u"nordur", u"nordurhnit"),
    u"easting": (u"e", u"east", u"easting", u"austur", u"austurhnit"),
    u"elevation": (u"z", u"h", u"elev", u"elevation", u"height", u"haed",
                   u"koti", u"alt", u"altitude"),
    u"name": (u"name", u"nafn", u"id", u"pt", u"point", u"pointid",
              u"pointname", u"punktur", u"pnr", u"nr", u"no", u"number",
              u"numer", u"punktnumer", u"heiti", u"label"),
}

_FOLD = {
    u"á": u"a", u"ð": u"d", u"é": u"e", u"í": u"i", u"ó": u"o",
    u"ú": u"u", u"ý": u"y", u"þ": u"th", u"æ": u"ae", u"ö": u"o",
}

_BRACKETED = re.compile(u"[\\(\\[][^\\)\\]]*[\\)\\]]")
_DIGIT_SPACE_DIGIT = re.compile(u"\\d\\s+\\d")


class Point(object):
    """One row of the file, read.

    Coordinates are metres, (easting, northing, elevation) order like
    everything else in `avh_coords`. `texts` keeps what the file said for
    each role, which is what goes into the marker's own parameters.
    """

    def __init__(self, line, name, easting, northing, elevation, texts):
        self.line = line
        self.name = name
        self.easting = easting
        self.northing = northing
        self.elevation = elevation
        self.texts = texts

    def shared(self):
        return (self.easting, self.northing, self.elevation)


# --- the file ---------------------------------------------------------------

def decode_bytes(data):
    """The file's text. A byte order mark is believed; without one, UTF-8
    is tried and Windows-1252 is the fallback, which is what Excel writes
    for "CSV (semicolon delimited)" on an Icelandic Windows.

    UTF-16 is never tried blind. Any even length file decodes as UTF-16
    without an error, into nonsense, which is why this does not reuse
    `compat.read_text`.
    """
    if data[:3] == b"\xef\xbb\xbf":
        return data[3:].decode("utf-8", "replace")
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16", "replace")
    try:
        return data.decode("utf-8")
    except (UnicodeDecodeError, UnicodeError):
        pass
    try:
        return data.decode("cp1252", "replace")
    except LookupError:
        return data.decode("latin-1", "replace")


def read_file(path):
    handle = io.open(path, "rb")
    try:
        data = handle.read()
    finally:
        handle.close()
    return decode_bytes(data)


def split_line(line, delimiter):
    """One line's cells. `delimiter` None means runs of whitespace.

    Quotes are honoured, with a doubled quote inside them standing for
    one, so a point name with a delimiter in it stays one cell.
    """
    if delimiter is None:
        return [cell for cell in line.strip().split()]
    cells = []
    current = []
    quoted = False
    index = 0
    while index < len(line):
        char = line[index]
        if quoted:
            if char == u'"':
                if index + 1 < len(line) and line[index + 1] == u'"':
                    current.append(u'"')
                    index += 1
                else:
                    quoted = False
            else:
                current.append(char)
        elif char == u'"':
            quoted = True
        elif char == delimiter:
            cells.append(u"".join(current).strip())
            current = []
        else:
            current.append(char)
        index += 1
    cells.append(u"".join(current).strip())
    return cells


def _mode(values):
    counts = {}
    for value in values:
        counts[value] = counts.get(value, 0) + 1
    best = max(counts.items(), key=lambda pair: (pair[1], pair[0]))
    return best[0], best[1]


def detect_delimiter(lines):
    """`;`, tab, `,`, or None for whitespace.

    Tried in that order, and the first that splits most lines into the
    same two or more columns wins. Semicolon comes first because it is
    what a decimal comma locale uses precisely so that commas can be
    decimals. A comma is refused when its cells have digits either side
    of a space, which is a space separated file with decimal commas
    ("1 412345,678 512345,678") being cut at its decimals.
    """
    lines = [line for line in lines if line.strip()]
    if not lines:
        return None
    for delimiter in (u";", u"\t", u","):
        splits = [split_line(line, delimiter) for line in lines]
        width, count = _mode([len(cells) for cells in splits])
        if width < 2 or count * 2 < len(lines):
            continue
        if delimiter == u",":
            spaced = [cells for cells in splits
                      if any(_DIGIT_SPACE_DIGIT.search(cell)
                             for cell in cells)]
            if len(spaced) * 2 >= len(lines):
                continue
        return delimiter
    return None


def is_number(text):
    try:
        model.parse_number(text)
    except model.ParseError:
        return False
    return True


def looks_like_header(cells):
    """A data row has at least two numbers in it, north and east. A
    header row has fewer."""
    return sum(1 for cell in cells if is_number(cell)) < 2


def read_table(text):
    """(header or None, [(line number, cells)], delimiter).

    Blank lines are dropped. Line numbers count from 1 as an editor shows
    them, so a problem can be found in the file.
    """
    numbered = [(index + 1, line) for index, line in
                enumerate(text.splitlines()) if line.strip()]
    delimiter = detect_delimiter([line for _number, line in numbered])
    rows = [(number, split_line(line, delimiter))
            for number, line in numbered]
    header = None
    if rows and looks_like_header(rows[0][1]):
        header = rows[0][1]
        rows = rows[1:]
    return header, rows, delimiter


def describe_delimiter(delimiter):
    return {u";": u"semicolons", u"\t": u"tabs",
            u",": u"commas"}.get(delimiter, u"spaces")


# --- which column is which --------------------------------------------------

def normalise_header(text):
    """A header cell reduced to what identifies it: lower case, units in
    brackets dropped, Icelandic letters folded, nothing but letters and
    digits. "Norður (m)" and "NORDUR" both come out "nordur"."""
    text = _BRACKETED.sub(u"", to_text(text).lower())
    folded = []
    for char in text:
        folded.append(_FOLD.get(char, char))
    return u"".join(char for char in u"".join(folded)
                    if (u"a" <= char <= u"z") or (u"0" <= char <= u"9"))


def role_of(header_cell):
    key = normalise_header(header_cell)
    for role in ROLES:
        if key in ALIASES[role]:
            return role
    return None


def guess_columns(header):
    """{role: column index} for each role exactly one header cell names.

    A role two cells claim is left out rather than picked, and so is any
    role nobody names. The caller decides what a partial answer means.
    """
    if not header:
        return {}
    found = {}
    for index, cell in enumerate(header):
        role = role_of(cell)
        if role is not None:
            found.setdefault(role, []).append(index)
    return dict((role, indexes[0]) for role, indexes in found.items()
                if len(indexes) == 1)


def usable_guess(columns):
    """True when a header settled both north and east."""
    return u"northing" in columns and u"easting" in columns


def column_label(index, header, rows):
    """How a column is shown in a picker: its number, its header if there
    is one, and what the first data row has in it."""
    title = u""
    if header and index < len(header) and header[index].strip():
        title = header[index].strip()
    sample = u""
    for _line, cells in rows:
        if index < len(cells) and cells[index].strip():
            sample = cells[index].strip()
            break
    text = u"Column {0}".format(index + 1)
    if title:
        text += u": " + title
    if sample:
        text += u"  (first value {0})".format(sample)
    return text


def column_count(header, rows):
    widths = [len(cells) for _line, cells in rows]
    if header:
        widths.append(len(header))
    return max(widths) if widths else 0


def describe_columns(columns, header):
    """The mapping in one line per role, for the confirmation dialog."""
    names = ((u"northing", u"N"), (u"easting", u"E"),
             (u"elevation", u"Z"), (u"name", u"Name"))
    lines = []
    for role, short in names:
        index = columns.get(role)
        if index is None:
            what = u"none"
        else:
            what = u"column {0}".format(index + 1)
            if header and index < len(header) and header[index].strip():
                what += u" “{0}”".format(header[index].strip())
        lines.append(u"{0}: {1}".format(short, what))
    return lines


def clashing_columns(columns):
    """Roles that were given the same column. A column cannot be both
    north and east, and picking it twice is a slip worth stopping on."""
    seen = {}
    clashes = []
    for role in ROLES:
        index = columns.get(role)
        if index is None:
            continue
        if index in seen:
            clashes.append((seen[index], role))
        else:
            seen[index] = role
    return clashes


# --- the points -------------------------------------------------------------

def parse_points(rows, columns, fixed_elevation=None):
    """([Point], [(line, problem)]).

    `columns` maps role to column index; elevation may be missing when
    `fixed_elevation` is given as (metres, text). A row that cannot be
    read is a problem, named by line, and never a point: half a
    coordinate is not a coordinate.
    """
    points = []
    problems = []
    labels = {u"northing": u"Northing", u"easting": u"Easting",
              u"elevation": u"Elevation"}
    for line, cells in rows:
        if not any(cell.strip() for cell in cells):
            continue
        values = {}
        texts = {}
        problem = u""
        for role in (u"northing", u"easting", u"elevation"):
            index = columns.get(role)
            if index is None:
                if role == u"elevation" and fixed_elevation is not None:
                    values[role], texts[role] = fixed_elevation
                    continue
                problem = u"no column for {0}".format(labels[role].lower())
                break
            if index >= len(cells) or not cells[index].strip():
                problem = u"{0} is empty".format(labels[role])
                break
            try:
                values[role] = model.parse_number(cells[index],
                                                  labels[role])
            except model.ParseError as exc:
                problem = to_text(exc)
                break
            texts[role] = cells[index].strip()
        if problem:
            problems.append((line, problem))
            continue
        name = u""
        index = columns.get(u"name")
        if index is not None and index < len(cells):
            name = cells[index].strip()
        texts[u"name"] = name
        points.append(Point(line, name, values[u"easting"],
                            values[u"northing"], values[u"elevation"],
                            texts))
    return points, problems


def split_existing(points, existing, tolerance_mm=model.TOLERANCE_MM):
    """(to place, already marked).

    `existing` is the shared (E, N, Z) metres of every marker already in
    the model. A point with a marker within the tolerance on every axis
    is already marked, so importing the same file twice, or a file that
    grew by three points, places only what is new.
    """
    tolerance = tolerance_mm / 1000.0
    # Bucketed by whole metre in plan, so a file of hundreds against a
    # model of hundreds is not a full cross product. A point near a
    # bucket edge is looked for in the neighbouring buckets too.
    buckets = {}
    for position in existing:
        key = (int(position[0] // 1), int(position[1] // 1))
        buckets.setdefault(key, []).append(position)
    fresh = []
    already = []
    for point in points:
        found = False
        base = (int(point.easting // 1), int(point.northing // 1))
        for d_east in (-1, 0, 1):
            for d_north in (-1, 0, 1):
                for position in buckets.get(
                        (base[0] + d_east, base[1] + d_north), ()):
                    if (abs(position[0] - point.easting) <= tolerance and
                            abs(position[1] - point.northing) <= tolerance
                            and abs(position[2] - point.elevation)
                            <= tolerance):
                        found = True
                        break
                if found:
                    break
            if found:
                break
        (already if found else fresh).append(point)
    return fresh, already
