# -*- coding: utf-8 -*-
"""Check that every AVH button still loads and compiles in this Revit.

Click after a pyRevit or Revit update, or on a machine where a button
misbehaves. Never clicks a button and never changes the model.

The checks and the report are in lib/avh_selfcheck. This file is wiring:
asking pyRevit which buttons it loaded, the Revit API modules, the
output window and the report file.

## Unverified

Not yet run in Revit: `GenericUIComponent.make_unique_name` and
`sessionmgr.find_pyrevitcmd` as the loaded test (both read from
pyrevitlib 7.1 on this machine), and IronPython's `compile` on bytes
carrying a coding line.
"""

__title__ = "Check\nAVH"
__author__ = "AVH"
__doc__ = "Check that every AVH button loaded in pyRevit, still compiles, and only uses Revit API names this Revit has. Run after updating pyRevit or Revit. Changes nothing."

import io
import os
import sys
import time
import traceback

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

from pyrevit import script                        # noqa: E402
import avh_selfcheck as check                     # noqa: E402
from avh_schedules.compat import to_text          # noqa: E402

output = script.get_output()


def api_modules():
    """The Revit API modules, or None for one that will not import, so
    its names count as unknown rather than missing."""
    api = {}
    try:
        from Autodesk.Revit import DB
        api["DB"] = DB
    except Exception:
        api["DB"] = None
    try:
        from Autodesk.Revit import UI
        api["UI"] = UI
    except Exception:
        api["UI"] = None
    return api


def loaded_test():
    """A function telling whether pyRevit made a command of a button
    folder, using pyRevit's own naming, or None if that cannot be asked."""
    try:
        from pyrevit.extensions.genericcomps import GenericUIComponent
        from pyrevit.loader import sessionmgr
    except Exception:
        return None

    def is_loaded(path):
        unique = GenericUIComponent.make_unique_name(path)
        return sessionmgr.find_pyrevitcmd(unique) is not None
    return is_loaded


def environment():
    env = []
    try:
        app = __revit__.Application                   # noqa: F821
        env.append(("Revit", u"{0} ({1})".format(
            to_text(app.VersionName), to_text(app.VersionBuild))))
    except Exception:
        env.append(("Revit", "unknown"))
    try:
        from pyrevit.versionmgr import get_pyrevit_version
        env.append(("pyRevit", to_text(
            get_pyrevit_version().get_formatted())))
    except Exception:
        env.append(("pyRevit", "unknown"))
    env.append(("Python", to_text(sys.version).split("\n")[0]))
    try:
        env.append(("AVH", to_text(__import__("avh_schedules").__version__)))
    except Exception:
        env.append(("AVH", "unknown"))
    env.append(("Extension", to_text(_EXT_DIR)))
    return env


def write_report(text):
    """Write the plain text report where the user can find it. Returns
    the path, or None if nowhere would take it."""
    name = u"AVH Check {0}.txt".format(time.strftime("%Y-%m-%d %H%M"))
    for folder in (os.path.join(os.path.expanduser("~"), "Documents"),
                   os.environ.get("TEMP", "")):
        if not folder or not os.path.isdir(folder):
            continue
        path = os.path.join(folder, name)
        try:
            with io.open(path, "w", encoding="utf-8") as handle:
                handle.write(text)
            return path
        except Exception:
            continue
    return None


def main():
    api = api_modules()
    is_loaded = loaded_test()
    if is_loaded is None:
        def is_loaded(path):
            raise RuntimeError("pyRevit session not available")

    buttons = check.find_buttons(_EXT_DIR)
    results = check.evaluate(buttons, is_loaded, api)
    problems = check.lib_problems(check.find_lib_files(_LIB_DIR), api,
                                  import_fn=__import__)
    env = environment()
    for name in ("DB", "UI"):
        if api.get(name) is None:
            env.append(("Warning", u"Autodesk.Revit.{0} would not import; "
                        u"its names were not checked".format(name)))

    output.print_md(u"### Check AVH")
    output.print_md(u"  \n".join(check.environment_lines(env)))
    output.print_md(u"**{0}**".format(check.summary(results, problems)))
    output.print_md(check.button_table(results))
    if problems:
        output.print_md(u"#### Lib modules")
        output.print_md(check.lib_table(problems))

    path = write_report(check.report_text(env, results, problems))
    if path:
        output.print_md(u"Report saved: `{0}`".format(path))


try:
    main()
except BaseException:
    print("Check AVH failed:")
    print(traceback.format_exc())
