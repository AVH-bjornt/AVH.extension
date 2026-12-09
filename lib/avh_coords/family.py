# -*- coding: utf-8 -*-
"""Keeping the model's AVH_Coordinate_Marker in step with the extension.

Both coordinate buttons load the marker from `assets/` when a model does
not have it. A model that already had it kept whatever version it got
first, so a changed family in the extension (the annotation symbol added
in 2.62.0, say) never reached it. Now the family is reloaded from the
extension on every run that finds it already loaded.

**Every run, not only when newer.** Nothing in a loaded family says which
file it came from or when, and reading it back out with `EditFamily`
costs more than the reload. Reloading an unchanged family is cheap, and
Revit decides whether anything changed.

The extension's copy wins: type parameter values are overwritten from
the file. The marker's own values (easting, northing, elevation, name)
are instance parameters and are not touched by a reload.

`DB` is passed in rather than imported, so this runs against the
harnesses' fake Revit like the rest of `avh_coords`.
"""

import os

from avh_schedules.compat import to_text

_OPTIONS = {}


def load_options(DB):
    """An IFamilyLoadOptions that always takes the file's version.

    Out parameters reach an IronPython implementation as references whose
    `.Value` is set, the pattern pyRevit itself uses.
    """
    key = id(DB)
    if key not in _OPTIONS:
        class MarkerLoadOptions(DB.IFamilyLoadOptions):
            def OnFamilyFound(self, familyInUse, overwriteParameterValues):
                overwriteParameterValues.Value = True
                return True

            def OnSharedFamilyFound(self, sharedFamily, familyInUse, source,
                                    overwriteParameterValues):
                source.Value = DB.FamilySource.Family
                overwriteParameterValues.Value = True
                return True

        _OPTIONS[key] = MarkerLoadOptions()
    return _OPTIONS[key]


def reload_family(doc, DB, path):
    """Reload the marker from `path` over the model's copy.

    Call inside an open transaction, so a run that rolls back takes the
    reload with it. Returns a note for the report, empty when the reload
    went through. A refusal is never fatal: the model's copy still
    places a correct marker, so the run carries on with it and says so.
    In a workshared model the usual refusal is another user owning the
    family.
    """
    if not os.path.isfile(path):
        return (u"The marker family was not found in the extension, so the "
                u"model's own copy was used.")
    # What LoadFamily returns is not looked at. IronPython hands back the
    # out parameter too, as (loaded, family), and a False there is not
    # known to mean failure: it may only mean the file holds the family
    # already loaded. Only an exception is a refusal.
    try:
        doc.LoadFamily(path, load_options(DB))
    except BaseException as exc:
        return (u"The marker family could not be updated from the extension "
                u"({0}), so the model's own copy was used.".format(
                    to_text(exc)))
    return u""
