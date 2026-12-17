# -*- coding: utf-8 -*-
"""
What Remove Paint by Material decides, with no Revit in it.

The script reads every painted face in the model as (element, material)
pairs and hands them here as `PaintedElement` records. This module turns
them into the material list the person picks from, says which elements
can be cleaned and which are left out, and labels the report.

Pure Python, runs on IronPython 2.7 and CPython 3.
"""

import re

from avh_schedules.compat import to_text


class PaintedElement(object):
    """An element with painted faces, as the script read it.

    `faces` is {material id: number of painted faces}. A split face
    counts each painted region as a face of its own, since each region
    carries its own paint.
    """

    def __init__(self, ident, category=u"", name=u"", faces=None,
                 grouped=False, owned_by_other=False):
        self.ident = ident
        self.category = to_text(category)
        self.name = to_text(name)
        self.faces = dict(faces or {})
        self.grouped = grouped
        self.owned_by_other = owned_by_other


class MaterialRow(object):
    """One line of the picker: a material and how much of it is painted."""

    def __init__(self, ident, name, faces, elements):
        self.ident = ident
        self.name = to_text(name)
        self.faces = faces
        self.elements = elements


def natural(text):
    """'Steinn 2' before 'Steinn 10'."""
    parts = re.split(r"(\d+)", to_text(text).lower())
    return [(0, int(part), u"") if part.isdigit() else (1, 0, part)
            for part in parts if part != u""]


def material_name(names, ident):
    name = to_text(names.get(ident, u""))
    return name or u"<material {0}>".format(ident)


def tally(elements, names):
    """One MaterialRow per painted material, ordered by name."""
    faces = {}
    owners = {}
    for element in elements:
        for ident, count in element.faces.items():
            if count <= 0:
                continue
            faces[ident] = faces.get(ident, 0) + count
            owners[ident] = owners.get(ident, 0) + 1
    rows = [MaterialRow(ident, material_name(names, ident), faces[ident],
                        owners[ident]) for ident in faces]
    rows.sort(key=lambda row: (natural(row.name), row.ident))
    return rows


def plural(count, one, many):
    return u"{0} {1}".format(count, one if count == 1 else many)


def material_label(row):
    return u"{0}  ({1} on {2})".format(
        row.name, plural(row.faces, u"face", u"faces"),
        plural(row.elements, u"element", u"elements"))


def wanted_faces(element, wanted):
    """How many of the element's faces carry one of the wanted materials."""
    return sum(count for ident, count in element.faces.items()
               if ident in wanted)


def why_left_out(element):
    if element.owned_by_other:
        return u"checked out by another user"
    if element.grouped:
        return (u"in a group: remove its paint in Edit Group, with "
                u"Modify > Remove Paint")
    return u""


def split(elements, wanted):
    """(elements to clean, [(element, reason)] left out), each ordered.

    Only elements painted with at least one wanted material appear.
    """
    removable = []
    left_out = []
    for element in elements:
        if not wanted_faces(element, wanted):
            continue
        reason = why_left_out(element)
        if reason:
            left_out.append((element, reason))
        else:
            removable.append(element)
    removable.sort(key=sort_key)
    left_out.sort(key=lambda pair: sort_key(pair[0]))
    return removable, left_out


def sort_key(element):
    return (natural(element.category), natural(element.name), element.ident)


def element_label(element):
    parts = [part for part in (element.category, element.name) if part]
    return u": ".join(parts) or u"element {0}".format(element.ident)


def materials_text(element, wanted, names):
    """The wanted materials on this element, by name, in order."""
    found = [material_name(names, ident) for ident, count in
             element.faces.items() if ident in wanted and count > 0]
    found.sort(key=natural)
    return u", ".join(found)
