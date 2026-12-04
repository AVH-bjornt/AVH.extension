# -*- coding: utf-8 -*-
"""
What Rooms to Phase decides, with no Revit in it.

A room's phase is read only in Revit and in the API, so a room cannot be
moved to another phase: it is replaced. The script makes a new room in
the target phase at the old room's spot, carries every editable value
across and deletes the old one. This module holds the parts of that
which need no Revit: which rooms can go, how they are labelled and
ordered, and how areas are shown.

Pure Python, runs on IronPython 2.7 and CPython 3.
"""

import re

from avh_schedules.compat import to_text

SQFT_TO_M2 = 0.09290304

# Two areas closer than this in m2 are the same area. Revit rounds what
# it shows to two decimals, so a smaller difference is not one a person
# could see in a schedule.
AREA_TOLERANCE_M2 = 0.005


class Room(object):
    """A room as the script read it. Plain data, so this module and its
    tests need no Revit."""

    def __init__(self, ident, number=u"", name=u"", level=u"",
                 phase_id=None, phase=u"", placed=True, area=0.0,
                 grouped=False, in_option=False, owned_by_other=False):
        self.ident = ident
        self.number = to_text(number)
        self.name = to_text(name)
        self.level = to_text(level)
        self.phase_id = phase_id
        self.phase = to_text(phase)
        self.placed = placed
        self.area = area
        self.grouped = grouped
        self.in_option = in_option
        self.owned_by_other = owned_by_other


def _natural(text):
    """'1.02' before '1.10', '2' before '10'."""
    parts = re.split(r"(\d+)", to_text(text).lower())
    return [(0, int(part), u"") if part.isdigit() else (1, 0, part)
            for part in parts if part != u""]


def sort_key(room):
    return (_natural(room.level), _natural(room.number), _natural(room.name),
            room.ident)


def ordered(rooms):
    return sorted(rooms, key=sort_key)


def label(room):
    """How a room reads in the picker and the report."""
    head = u" ".join(part for part in (room.number, room.name) if part)
    head = head or u"(no number or name)"
    where = u", ".join(part for part in (room.level, room.phase) if part)
    if where:
        return u"{0}  ({1})".format(head, where)
    return head


def reason_left_out(room, target_phase_id, target_phase=u""):
    """Why a room cannot be moved, or u"" if it can."""
    if room.phase_id == target_phase_id:
        return u"already in {0}".format(to_text(target_phase) or
                                        u"that phase")
    if not room.placed:
        return (u"not placed, so there is no spot to put it on in the "
                u"other phase")
    if room.grouped:
        return (u"inside a group; deleting it would change the group "
                u"definition")
    if room.in_option:
        return (u"in a design option; a new room would land in the main "
                u"model instead")
    if room.owned_by_other:
        return u"checked out by another user"
    return u""


def split(rooms, target_phase_id, target_phase=u""):
    """(movable, left_out): left_out is [(room, reason)], both ordered."""
    movable, left_out = [], []
    for room in ordered(rooms):
        reason = reason_left_out(room, target_phase_id, target_phase)
        if reason:
            left_out.append((room, reason))
        else:
            movable.append(room)
    return movable, left_out


def area_m2(square_feet):
    try:
        return float(square_feet) * SQFT_TO_M2
    except (TypeError, ValueError):
        return 0.0


def area_text(square_feet):
    """Area in m2 with a decimal comma, as AVH's schedules show it."""
    text = u"{0:.2f}".format(area_m2(square_feet)).replace(u".", u",")
    return text + u" m²"


def area_changed(before_sqft, after_sqft):
    return abs(area_m2(before_sqft) - area_m2(after_sqft)) >= \
        AREA_TOLERANCE_M2


def values_match(storage, wanted, got):
    """A value read back is the value written. Doubles within a
    millionth of a foot, ids by their number, the rest exactly."""
    if storage == u"Double":
        try:
            return abs(float(wanted) - float(got)) < 1e-6
        except (TypeError, ValueError):
            return False
    if storage == u"String":
        return to_text(wanted) == to_text(got)
    return wanted == got
