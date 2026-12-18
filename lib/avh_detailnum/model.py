# -*- coding: utf-8 -*-
"""Renumbering viewport Detail Numbers as prefix + field + suffix.
No Revit here.

The window and the prefix / field / suffix split are Rename Views'
(`avh_rename`); what differs is the rule for a clash. Revit refuses two
viewports on one sheet with the same Detail Number, and does not care
about two sheets each having a 1. So each row's group is its sheet, and
a new number clashes only with another chosen viewport on that sheet,
or with a viewport there that was not chosen.

Detail Numbers are compared as Revit shows them, case and all. Whether
Revit itself treats "a" and "A" as the same number is not known; if it
does, its refusal is caught and the run rolls back.
"""

import re

from avh_schedules.compat import to_text
from avh_rename.model import Row


def problem(number):
    """Why a Detail Number cannot be used, or u"" if it can."""
    if not to_text(number).strip():
        return u"a detail number cannot be empty"
    return u""


def plan(items, prefix, suffix, fields, taken=()):
    """The rows for the chosen viewports.

    items   (current number, sheet key) pairs, in order
    fields  one field per item
    taken   (sheet key, number) pairs of viewports that are not chosen
    """
    taken = set(taken)
    rows = []
    for (old, sheet), field in zip(items, fields):
        new = to_text(prefix) + to_text(field) + to_text(suffix)
        rows.append(Row(to_text(old), new, sheet, problem(new)))
    seen = {}
    for row in rows:
        seen.setdefault((row.group, row.new), []).append(row)
    for row in rows:
        if row.problem:
            continue
        if len(seen[(row.group, row.new)]) > 1:
            row.problem = u"two chosen views on this sheet would get it"
        elif row.changes and (row.group, row.new) in taken:
            row.problem = u"another view on this sheet already has it"
    return rows


def blocking(rows):
    return [r for r in rows if r.problem]


def temporary_number(index, token):
    """A Detail Number no real viewport has, held for a moment so two
    viewports can trade numbers (1 and 2 become 2 and 1)."""
    return u"AVH{0}-{1}".format(token, index)


_PIECES = re.compile(u"(\\d+)")


def natural_key(text):
    """Sort key that puts 2 before 10 and A2 before A10."""
    key = []
    for piece in _PIECES.split(to_text(text).lower()):
        if not piece:
            continue
        if piece.isdigit():
            key.append((0, int(piece), u""))
        else:
            key.append((1, 0, piece))
    return key


def label(sheet_number, sheet_name, view_name):
    """How a placed view is shown in the picker and the window."""
    return u"{0}  {1}  /  {2}".format(to_text(sheet_number),
                                      to_text(sheet_name),
                                      to_text(view_name))


def table_cell(text):
    """Text that cannot break a markdown table, never empty."""
    text = to_text(text).replace(u"|", u"/")
    text = text.replace(u"\r", u" ").replace(u"\n", u" ").strip()
    return text or u"-"
