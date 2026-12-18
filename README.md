# AVH Revit tools

A pyRevit extension holding AVH's in house Revit tools: schedule export
to AVH styled Excel, workset housekeeping, and a set of modelling and
checking tools.

No dependencies. Nothing to `pip install`: the Python is the standard
library plus the Revit API, on pyRevit's IronPython engine. The one
thing bundled is three.js, a JavaScript file the Clash Detector's viewer
draws with (see `THIRD_PARTY.md`).

**Version 2.64.0.** The authoritative number is `__version__` in
`lib/avh_schedules/__init__.py`; this line is a copy and can drift.

A dot after a button's name (as in pyRevit's own **Match ●**) means
it does something else when shift-clicked; the button descriptions
below say what.

## Install

pyRevit is required first, from the official installer.

**If you have just installed pyRevit, sign out of Windows and back in**,
or reboot, before going further. The installer adds `pyrevit` to your
PATH and an already open session does not see it. The symptom is
"The pyrevit command was not found" seconds after installing pyRevit,
and it is the most common thing to go wrong here.

Then either double click **`Install_AVH_Extensions.bat`**, which does the
whole thing and explains itself if pyRevit is missing, or open Command
Prompt and run:

```
pyrevit extend ui AVH "https://github.com/AVH-bjornt/AVH.extension.git" --branch=main
```

`--branch=main` is not optional. Without it the command fails with
`reference 'refs/remotes/origin/master' not found`.

Then start Revit, or click Reload on the pyRevit tab if it is already
open.

### Updates

The extension installs as a git clone, so it can update itself. Click
**Update AVH** on the AVH tab: it pulls the newest version from GitHub
and reloads pyRevit, for you only, and touches nothing else. pyRevit's
own Update tool works too, but updates pyRevit and every other
extension along with it. Nobody needs a new file after their first
install.

### It will not appear in the Extension Manager

That window lists a catalogue of extensions pyRevit knows about, not an
inventory of what you have installed. An extension cloned directly, as
this one is, gets no row in it. That is expected.
`pyrevit extensions` on the command line lists what is actually
installed.

## The commands

The AVH tab has six panels, left to right.

### Coordination

Set up once per project: links, worksets, scope boxes and the Forma view.

**Create Worksets from Links.** One workset per linked model, named
`Link_RVT_<name>` or `Link_IFC_<name>`, with both the link instance and
its link type assigned to it. Existing worksets are reused rather than
duplicated. The model has to be workshared.

**Datums to Workset.** Pick a workset and every grid and level moves
into it. `Shared Views, Levels, Grids` is offered first and marked as
the usual one, but the list is whatever the model has. Anything already
there is left alone, and anything checked out by somebody else is
skipped and named rather than attempted. Views are not included: Revit
does not allow a view's workset to be changed.

**Close Link Datums.** Tick the links you want and `Shared Views,
Levels, Grids` is closed in each, so their grids and levels stop showing
in this model. `Shared Levels and Grids` is recognised too. Each link is
reloaded with that one workset closed; every other workset in it stays
open or closed as it was. Links where it is already closed, links
without it, unloaded, nested and non workshared links are not offered,
and the output window says which and why. After each reload the link's
worksets are read back from Revit, so a reload that left the workset
open is reported as exactly that. Reloading takes as long as Manage
Links does, so large links take a while. If anything fails, the output
window says which link, which step and why.

**Sync Scope Boxes.** Pick a linked model and its scope boxes are
compared with the copies already in this model. The new and changed ones
are offered in a tick list, nothing ticked to start with, and only what
you tick is written: new boxes are copied in, changed ones replaced. A
changed box says how far it moved. Ticking a replacement asks once more
before anything is written; ticking only new boxes does not. Copies are
named after their link, for example `ELG_ARK - DA11`, and the tool only
ever touches boxes carrying that link's prefix, so scope boxes you made
yourself are never matched or replaced.

Revit cannot resize a scope box, so a changed one is **replaced**: the
new box is copied in, every view, grid, level and reference plane
assigned to the old one is moved across to it, then the old one is
deleted and the new one renamed. The replacement has a new element id.
Boxes that have disappeared from the link are reported and left in
place. Copies go on `Shared Views, Levels, Grids` when the model has it.

**Make Forma View.** Creates or refreshes a 3D view named after the
model file, with annotation and analytical categories, imported DWGs and
SATs, linked models, coordination models and lines switched off. The
view to export to Autodesk Forma from.

**Imports in Families is deliberately left on.** Sanitary ware,
ironmongery and most manufacturer content is built from geometry
imported into a family, and it draws on that category. Switching it off
takes those families out of the view and out of the Forma export with
nothing on screen to say so. Imported files are found through the
elements that place them instead, so a site DWG goes off and a toilet
does not.

### Views

Sheets on the left (Batch Sheets, Rename Views/Sheets and Batch Dependents, stacked), then the big **Align** button, visibility on the right. The two Align commands share the Align button's dropdown, and the two Hide commands share a pulldown.

**Batch Sheets.** Makes a number of sheets at once. A window asks for
the title block (the one most used in the model is offered first, or
none), how many sheets, and each sheet's number and name, built like
Rename Views/Sheets as a prefix, a field of each sheet's own and a suffix. The
number fields count up from a start value (1, 01, 101 or A), and the
start is offered where the model's own numbering leaves off: after A-105
it offers A- and 106. The name fields can be numbered the same way:
give the name a start value and they count up from it, or leave it
empty to type each name. Every field can still be edited per row. Each new
number and name is shown as you type, in red with the reason if Revit
would refuse it: a character Revit does not allow, a number another
sheet already has, or two new sheets landing on one number. The sheets
can also go into a sheet collection: one already in the model, or a new
one named in the window (Revit 2025 and later). If Revit refuses any
sheet, none are made, and a new collection is not made either.
Shift-click makes a sheet for each view instead: the views selected in
the Project Browser, or, with none selected, ticked in a list. Each
view is placed in the middle of its sheet's title block, to be moved
into place by hand, and each sheet is named after its view to begin
with. Views already on a sheet are left out and named; schedules,
legends and templates are not offered. "Place views" can instead
align the new views to a view already on another sheet, picked after
Create sheets: each crop region's top left goes where that view's is,
as Align Views does it. A view whose crop region is off stays in the
middle and is noted.

**Batch Dependents.** Makes a number of dependent
views under each chosen view at once. Select the parent views in the
Project Browser (or tick them in a list if nothing is selected); only
views that Revit can duplicate as dependent are used, so sheets,
schedules and views that are already dependents are left out. A window asks how many
dependents each parent gets and builds their names like Rename
Views/Sheets as a prefix, a field of each one's own and a suffix. The
prefix starts as `{parent} - `, where `{parent}` stands for each parent
view's own name, so one setting gives "Grunnmynd - 1", "Grunnmynd - 2"
under every parent. The fields count up per parent from a start value
(1, 01, 101 or A) and can be edited one by one. Each new name is shown
as you type, in red with the reason if Revit would refuse it: a
character Revit does not allow, two new views landing on one name, or a
name another view of the same type already has. If Revit refuses any
view, none are made.

**Rename Views/Sheets.** Renames views and sheets together. Select them in the
Project Browser (or tick them in a list if nothing is selected). A window
shows each name split into a prefix and a suffix shared by all of them,
and a field of each one's own between. The prefix and suffix start as
whatever the chosen names already have in common, so changing the prefix
changes every name while each keeps its own field; the fields can be
edited one by one, or numbered from 1, 01, 101 or A. Each new name is
shown as you type, in red with the reason if Revit would refuse it: a
character Revit does not allow, two chosen views landing on one name, or
a name another view of the same type already has. Sheets are renamed by
name; their numbers are left alone. Names can be swapped among the
chosen. If Revit refuses any rename, nothing is renamed.

**Renumber Details.** Changes the Detail Number of many placed views at
once, in the same kind of window as Rename Views. Choose the views
first: select viewports on a sheet, or views or sheets in the Project
Browser (a sheet means every view placed on it), or run with nothing
selected and tick placed views in a list (with the sheet collection
dropdown when the model has collections). The window shows each view
with its sheet, its current number and a field to edit, under a prefix
and suffix shared by all of them. Number the fields from 1, 01, 101 or A
with **Start again on each sheet** ticked to give every sheet its own
1, 2, 3. Each new number shows as you type, in red if it is empty or
another view on the same sheet has or would get it. Numbers can trade
places on a sheet (1 and 2 become 2 and 1). If Revit refuses any
number, nothing is changed. Viewports with a read only number, or
checked out by someone else, are left out and listed.

**Align Views** (under **Align**). Lines up views on different sheets. Select a
viewport on a sheet (or pick a placed view from a list if nothing is
selected), then tick the views to line up with it. Each ticked viewport
is moved on its sheet so that the top left corner of its view's crop
region lands exactly where the chosen view's does. The crop region is
used rather than the viewport box, because tags and dimensions reaching
past the crop make the box bigger. Views split into several crop regions
use the top left of all of them together. Pinned viewports and views
with the crop region off are skipped and listed. After moving, every
corner is worked out again and compared; if any is more than 0.1 mm out,
nothing is moved. Needs Revit 2023 or newer.

**Align Titles** (under **Align**). Lines up view titles on different
sheets, the way Align Views lines up the drawings. Select a viewport (or
pick one from the list), choose **Position and line length** or
**Position only**, then tick the views whose titles should follow. Each
ticked title is moved so that its bottom left lands at the same point on
its sheet as the chosen title's, and with the first choice its line is
given the same length. Switch on **Match viewport type** in the same
dialog to give the ticked viewports the chosen one's viewport type first,
so the title family, extension line and Show Title setting match too; a
title hidden by its old type is then shown and aligned. The title's real place is read from Revit rather
than copying the chosen title's offset, because that offset is measured
from the viewport box, which grid heads and tags make bigger. Pinned
viewports and viewport types with the title switched off are skipped and
listed. Every title is read back after the change; if any is more than
0.1 mm out, nothing is changed.

In both Align buttons, when the model has sheet collections (Revit 2025),
the view lists get a **Sheet collection** dropdown at the top. It opens
on **[All sheets]**; pick a collection to see only its sheets, or
**[Not in a collection]** for the rest. A view ticked under one
collection stays ticked when you switch to another, and every ticked view
is aligned, not only those in the collection on screen.

**Hide Across Views** (under **Hide**). Hides or unhides the selected
elements in views you pick. Shift click to work on their categories instead.

**Hide in Template** (under **Hide**). Hides or unhides the categories of
the selected elements in view templates you pick. Every view using a
template follows it.

**Flip Grid Ends.** Toggles which end bubbles show on the selected
grids. Both visible becomes one, one visible swaps ends, none visible
becomes both. Works on the current selection, or prompts you to pick.

**Zoom to Selection.** Zooms the active view to whatever is
selected, as one box with a margin. Stays in the view you are in and
changes nothing in the model.

### Model

Site and levels. These change the model in bulk.

**Place at Coordinate.** Type a northing, an easting and an elevation in
shared survey coordinates and it puts an `AVH_Coordinate_Marker` there,
hosted on the level below the point, with what you typed written into the
marker's own parameters. Both decimal separators are accepted. After
placing, it reads the marker's real shared coordinates back and compares
them with what you asked for: a disagreement over a millimetre rolls the
whole thing back rather than leaving a marker in the wrong place.

The marker ships with the extension as `assets/AVH_Coordinate_Marker.rfa`
and is loaded into the model on first use. It is a Generic Model, not
hosted and not workplane based, origin at the intersection of the two
reference planes, with text parameters `AVH_Easting`, `AVH_Northing`,
`AVH_Elevation` and `AVH_Point_Name`. A parameter the family does not
have is reported rather than fatal, so a renamed one shows up in the
output instead of stopping the run.

A model that already has the marker gets it reloaded from the extension
on every run, so a changed family in `assets/` reaches models that got an
older one. The extension's type values win; the marker's own values are
instance parameters and stay as they are. If the reload is refused, as
when another user owns the family in a workshared model, the run carries
on with the model's copy and says so.

**Import Coordinates.** The same marker at every point in a file. Pick
a `.csv` or `.txt` of survey points in shared coordinates: semicolon,
tab, comma or space separated, decimal comma or point, Windows-1252 or
UTF-8, so a CSV saved from Excel on an Icelandic Windows reads as it is.
A header that names its columns (`Nafn`, `Norður`, `Austur`, `Hæð`, or
`Name`, `N`/`Northing`, `E`/`Easting`, `Z`/`H`/`Elevation`) is used as
it stands. A header of X and Y, or no header, asks which column is which,
north first, since that is the pair that gets transposed. A file with no
elevation column asks for one elevation for every point.

Every point is listed in the output window, with rows that could not be
read named by line, and a dialog shows the column mapping and the first
point before anything is placed, with **Choose columns** to change the
mapping. Each marker gets the file's own text in its parameters and is
read back afterwards: one marker more than a millimetre out rolls back
the whole import. A point that already has a marker within a millimetre
is skipped, so the same file can be imported again after it grows.

**Pipe Openings.** Select walls, floors or roofs and click. A window
asks for the shape, rectangular or circular, and how much larger than
the pipe the hole should be: millimetres clear on every side, or a
percentage of the pipe. The size is rounded up to a step you choose
(10 mm by default), and pipes and conduits in linked models can be
included. The last settings are remembered.

Every pipe and conduit whose centre line passes through a selected
element is found, sized from its outer diameter with insulation, and
listed in the output window before anything is cut. A pipe crossing at
an angle gets a larger hole, worked out so it still fits, including
through a sloped roof, where the roof's own slope is taken into account. One more than
75 degrees off square is listed and skipped. A pipe that already has an
opening runs through the hole and is not counted again, so running it
twice does not cut twice.

Each opening is its own step, so one Revit refuses is reported and the
rest still go in, and the whole run is one undo. Afterwards every pipe
is put through its host again, and an opening that does not clear its
pipe is flagged rather than reported as made.

Walls and slabs use Revit's own openings. **Round wall openings need a
family**, because Revit has none: a wall hosted Generic Model named
`AVH_Round_Opening` with a void cylinder through the wall and a length
instance parameter `AVH_Diameter`, loaded in the model or saved as
`assets/AVH_Round_Opening.rfa`. It is not in the repository yet; until
it is, round openings in walls are listed as skipped and floors and
roofs are still cut. Curved walls and curtain walls are refused.

A floor or roof opening is cut vertically from an outline Revit wants
drawn on a particular plane, which it does not document. The tool tries
the host's level and offset first, then its level, its middle and the
project's zero, each in a step of its own, and keeps the first Revit
accepts. The hole is the same whichever, and the report names the
plane when it was not the first.

If Revit refuses every one, as it did for a sloped roof in Revit 2025,
the opening is made as a shaft instead, with its base and top offsets
set so it spans only the host's own thickness under the opening. A
shaft cuts every floor, roof and ceiling in its height range, which is
why the range is kept that tight, and the report says when a shaft was
used.

Every opening Pipe Openings makes is tagged with the pipe it was cut
for, its host, the settings used and its size, in data Revit keeps on
the element out of sight. Update Openings reads that.

**Update Openings.** Checks the openings Pipe Openings made against
their pipes, in the selection (openings, or walls, floors and roofs)
or, with nothing selected, the whole model. Each is sorted into:

- **unchanged**: left alone;
- **changed**: the pipe moved, changed size or gained insulation. The
  old opening is deleted and a new one cut where the pipe is now, with
  the shape and clearance it was made with;
- **orphaned**: the pipe has been deleted or no longer passes through
  the host. You are asked separately whether to delete these; no
  leaves them;
- **cannot check**: the pipe's link is not loaded, or the opening is
  checked out by someone else. Left alone.

The list is shown before anything changes, a new opening Revit refuses
leaves the old one where it was, and the whole run is one undo.
Openings made before 2.48.0, or by hand, carry no tag: they are
counted in the report and not touched. A pipe in a linked model is only
seen in its new place once the link has been reloaded.

**Split Wall Layers.** Select walls and each is split into one wall per
layer of its structure: 12.5 mm gypsum / 95 mm timber / 12.5 mm gypsum
becomes three walls, side by side exactly where the layers were. Each
new wall gets a one layer type named after its material and thickness
("Gipsplata 12.5 mm"), reused if the model already has one with the
same thickness, material and function, made by duplicating the wall's
type if not. The original wall becomes its core layer (the thickest
layer in the core), so its doors and windows stay in it with their
tags, marks and schedule rows. The other layers are copies of the
original, keeping its levels, constraints, height, phase and workset,
and are joined to the core: its doors and windows then cut through
every layer, and keep doing so if they are moved or resized later.
Wall openings made with the Opening tool do not cut through a join, so
each is copied into every other layer; a copy does not follow the
original if that is moved later. After the run every layer is checked,
from its faces, for each door, window and opening cutting it, and any
that does not is reported.

Curtain and stacked walls, curved walls, walls with a wall opening that
is not a rectangle or an embedded wall in them, walls in groups, pinned
walls and walls with layers that change up their height are listed with
the reason and left alone. Membrane layers are not made into walls.
Dimensions to a face that moves as the wall narrows may be removed by
Revit; they are counted before the question and any removed are listed
after. A door too wide for the core makes Revit refuse that wall, which
is left whole. The list is shown before anything changes, and the whole
run is one undo.

Shift-click splits each wall into three instead: every layer outside
the core as one wall, the core as one, every layer inside it as one.
A side of several layers gets a type of those layers in order, named
after the wall's type ("Exterior - Brick on Mtl. Stud - exterior"),
with its membranes kept in it; a side of one layer gets the same one
layer type as a normal click. The original wall becomes the core part,
and doors, windows, openings and the check after the run work as
above. A wall with no core, or nothing thick outside it, is refused.

**Point Cloud to Toposolid.** Pick a linked point cloud, a point
spacing in metres, a toposolid type and a level. The cloud is read in
tiles, every sample is averaged into a square grid at that spacing, and
one point per occupied cell goes into a new toposolid, outlined by the
rectangle through the outermost points. The count, extent and height
range are shown before anything is built. Revit 2024 or newer.

Each run asks what is in the scan. **Average all points** is for a cloud
already cleaned down to ground. **Ground filter** is for one that still
has people, vehicles or plants: each square keeps its third lowest point
instead of the average, and anything standing more than 0.5 m above the
ground around it is dropped and filled in by Revit. You give the size of
the largest object to remove, and the prompt carries a guide (2 m people
and shrubs, 4 m cars, 10 m trucks and containers).

The filter cannot tell an object from real ground of the same size. A
lava ridge, boulder or crest narrower than the size you give is
flattened along with the trucks, and anything wider, such as a building,
stays in. Use the smallest size that covers the objects. Steps and
steady slopes are kept. A proper classifier (CloudCompare's CSF plugin,
or the surveyor's software) does this better when it is available.

Revit does not expose the ground and vegetation classes a survey
carries, which is why the tool has to work this out from heights alone.
Where the outline's corners have no ground under them, Revit fills in
the height.

Two things the Revit API documentation leaves open are measured on every
run instead of assumed: which coordinate system the points come back in,
and whether Revit reads a toposolid point's height as absolute or
relative to the level. If either is off by more than half a metre,
nothing is kept. Afterwards the output window compares Revit's own
vertices with the cloud points: how many it kept, and the worst and
average height difference.

**Pick a level low enough.** A toposolid has a flat bottom at its level
less the type's thickness, and Revit refuses one whose ground goes below
that as "too thin for its given type". The confirmation warns when that
will happen and names the highest level that works; if Revit refuses
anyway, the tool says so in plain words instead of Revit's error dialog.

**Remove Level (BETA).** Moves everything off one or more levels onto a
target level, keeping absolute elevations, then offers to delete the
levels it emptied. Nothing is written until a dry run has been printed
and confirmed, listing what will move and by how much, what would
physically shift, and what cannot be moved at all.

**Rooms to Phase.** Moves rooms to another phase. Revit cannot change a
room's phase, so each room is replaced: a new room is made in the target
phase at the same spot, its number, name, limits and every other editable
value are carried across, and the old room is deleted. Select the rooms,
or run with nothing selected and tick them from one phase's list, then
pick the target phase. A dry run is printed first, with each room's area
now and in the target phase. A room stays where it is if the target phase
has no walls round its spot, or already has a room there. The rooms get
new Element IDs (an Element ID stamp is updated to match), and their room
tags are deleted with the old rooms: tag again in a view of the target
phase.

**Remove Paint by Material.** Removes paint from faces by material,
across the whole model. It reads every painted face (each region of a
split face counts as a face), lists the painted materials with how many
faces and elements carry each, and removes the paint of the ones you
tick from every face; the faces go back to the element's own material.
A dry run is printed first, element by element, and it asks before
writing. Each element is read back afterwards, so one Revit would not
clean is reported, not counted. Elements in a group, or checked out by
someone else, keep their paint and are listed: remove it in Edit Group,
or once the element is yours. A big model takes a moment to read; the
progress bar can cancel it.

### Check

Reports and checks. Isolate Warnings and Door Room Check change only views.

**Clash Detector.** Finds elements that occupy the same space and shows
them in a 3D viewer in a window beside Revit.

Pick **model A** and **model B**: this model, any loaded link, all links
together, this model and all its links, or what is selected in Revit
(**Use Revit selection as A**). Below them is one list of every category
either model has, under discipline headings (Architecture, Interior,
Structure, MEP Mechanical, Plumbing and Electrical, Site). Each row has
an **A** and a **B** button: A puts that category from model A in the
first set, B puts it from model B in the second. A button is dashed out
where its model has none of that category; with two different models
the count reads A / B. The A and B buttons on a heading switch that
whole discipline, the ones at the top switch every row shown, and Find
category narrows the list.

**Presets** set the buttons in one click: Structure × MEP, Architecture
× MEP, MEP × MEP, Everything × everything, or Clear both. **Options**
holds where to look (the whole model, or what the active view shows and
its section box) and the geometry detail. **Tolerance** beside Run leaves
out clashes shallower than that, and can be changed afterwards in the
list. **Refresh from Revit** reads the links and the selection again.

**Clearance zone** marks **soft clashes**: anything that comes within a
set distance of a pipe without touching it, shown in violet. Set the
distance (50 mm to start) and which categories carry a zone: pipes,
pipe fittings, accessories, flex pipes and pipe insulation by default,
and any other MEP category in the two models can be added. The gap is
measured between the two surfaces, so a soft clash says how close, and
the viewer draws the zone round the pipe and the gap as a line between
the nearest points. A pipe is never a clash, hard or soft, with the
fittings it is connected to or with its own insulation. The list can show
all clashes, only hard or only soft, and Worst first puts every hard
clash above the soft ones.

Revit intersects the two solids of every pair close enough to matter,
so a clash comes with its volume and depth, and the shared volume is
drawn in red. Geometry that is not solid, as in many IFC links, is
tested on its triangles and marked approximate, with no volume.

In the viewer: the list groups by category pair, level or element,
sorts by depth or volume, searches, and can ignore clashes shallower
than a tolerance. Click a clash, a marker or an element to fly to it.
Pull apart moves the two elements away from each other, Cut slices
through them, Tour steps through the list by itself, Orbit turns round
the clash. Up and Down move through the list, R marks one reviewed, F
frames it, A shows everything, Space starts the tour.

**Select in Revit** selects the pair and zooms the active view to it.
**Section box in Revit** puts the active 3D view's section box round the
clash, which is the only thing the tool writes to the model; Undo puts
it back. Reviewed marks last until the window closes.

Shift click opens the window modal, for a machine where the ordinary
window does not respond. Revit cannot be used while that one is open.

**Diagnose Invisibility.** Select one or more elements, pick a view, and
it prints why each one is not visible there: workset, phase filter,
design option, category or subcategory hidden, explicitly hidden, a view
filter, the crop region, a 3D section box, the view range, a view
template, an element belonging to another view, or the view's
discipline. Reports only, changes nothing.

It also reports a **visible** element whose geometry draws on a hidden
category, which is how a toilet can be visible, selectable and not on
screen. That check is AVH's addition.

This one started as pyRevit's tool rather than AVH's, and AVH maintains
its copy from here on rather than tracking theirs. See `THIRD_PARTY.md`.

**Isolate Warnings.** Isolates every element Revit has a warning about
in the active view. Click again and the isolate clears. Shift click to
pick which kind of warning to isolate, since most models are mostly
"joined but do not intersect".

**Gönguhlutfall stiga.** Checks the rise and going of every stair in
the model and nothing else: riser (uppstig), going (framstig), 2h + b,
slope, nosing, and the same steps in every flight and on every floor of
a stairwell. The rules depend on the stair's use, held in the text
parameter `AVH_Stair_Use`:

| Code | Checked against |
| --- | --- |
| `almennur` | Byggingarreglugerð 6.4.9, 1st paragraph: stairs for general use indoors |
| `annar` | 6.4.9, 2nd paragraph: other indoor stairs, by slope band a to e |
| `uti` | 6.4.10: outdoor steps |
| `To_Machinery` | ÍST EN ISO 14122:2016. The pitch decides the kind of access (part 1, clause 3): a stair (part 3, clause 5) from 20° to 45°, a step ladder (part 3, clause 6) up to 75°, a fixed ladder (part 4, 5.2.2.2) above that; 20° or less is a ramp |

The codes from Stair Check 2.33 still work: `ibud`, `fjolbyli_lyfta`,
`fjolbyli`, `fyrirtaeki` and `almenningur` read as `almennur`, and
`uti_adal` and `uti_svalir` as `uti`. If the model has no such parameter
the tool offers to add it, and stairs without a value can be set from a
list before the check runs.

The report is one summary table, a row per stair with link, level, use,
riser, going, pitch, result and the rules that need attention, failing
stairs first; then only the stairs with problems, one line per problem
with its source. Results are **pass**, **FAIL**, **check** where the
text recommends rather than requires, and **not checked** where a value
could not be read or no use is set. Changes nothing except the use
parameter.

The ISO 14122 standards are licensed to AVH for one workstation and are
not part of this extension; the code cites clause numbers and figures
only.

**Door Room Check.** Makes a plan of one level with an arrow at
every door pointing into the room its CCI ID comes from, room numbers on
both sides, and the problem doors in red. Rerun to refresh it.

### Data

Schedules out to Excel and back, and the commands that write parameters for schedules to show.

**Export Schedule.** Tick the schedules you want and get one AVH styled
`.xlsx` per schedule, written to a `Schedules` folder beside the model,
which opens when it finishes. Calibri, `#195784` headers, the AVH logo,
grouping taken from each schedule's own Revit sort and group settings,
quantities as real numbers with the unit in the header, and subtotals as
live `SUM` formulas. One schedule failing never stops the others; its
error is shown in the pyRevit output window.

Since 2.40.0 every workbook also carries a hidden column with the Revit
element id of each row and a hidden `AVH_Roundtrip` sheet holding every
cell as exported. That is what lets **Import Schedule** work out what you
changed. Do not delete the sheet or the column. A schedule that is not
itemized, or that offers no Element Id field, still exports, and the
report says it cannot be imported again.

**Import Schedule.** Edit the exported workbook in Excel, save it, click
the button and pick the file. Only the cells you changed are compared
with the snapshot, so three edited cells touch three parameters and
nothing else. Every change is printed to the pyRevit output window, with
what will be skipped and why, and nothing is written until you confirm.
One transaction does the writing.

Never written: type parameters (one cell would change every element of
the type), calculated, count and room columns, elements inside a group,
elements another user has checked out, a text or whole number value that
has changed in Revit since the export, and a number cell you cleared.
Rows you delete or sort are harmless: rows are matched to elements by
the hidden id, and nothing is ever deleted from the model.

**Run it on a copy of the model first.** It has been tested only against
a mock Revit.

**Stamp Element IDs.** Revit 2025 has no Element Id field for schedules,
so an export has to learn which element each row is some other way. This
button copies every element's own id into an **Element ID** parameter,
the way the Dynamo script does for doors. Pick the categories, read the
report, confirm. Only elements that do not already hold their own id are
written, so a second run changes nothing. It never creates the parameter:
it must already exist (text is best) and be bound to the category. Run it
again after copying or adding elements.

Export Schedule then reads that parameter without any column being added
to your schedule (it uses a temporary duplicate). Every id is checked: it
must belong to an element the schedule shows and appear on one row only,
because a copied element keeps the id of what it was copied from. A row
without a usable id is matched by its values instead, and a row that still
fits more than one element gets no id and is not importable. The Export
dialog says how many rows can be imported again.

**Room Data Sync (BETA).** Copies each room's `CCIMultiLevelLocationID`
onto the furniture, casework, doors, windows and equipment inside it.
Pick the levels to cover, or cancel that picker for the whole model.
Nothing is written until a dry run has been confirmed, and blanks being
filled are listed separately from values being changed.

**Flip Status.** Records whether each family instance is
mirrored, hand flipped or facing flipped into three Area parameters, so
all three can be scheduled and filtered. Reports anything the parameters
cannot take, and offers to switch on Vary Across Group Instances where
that is what is blocking it.

**Renumber.** Numbers one instance parameter across many elements as
prefix + running number + suffix: `D-01`, `D-02`, `D-03`. Select the
elements first, or click it with nothing selected and pick them one at a
time in the order they should be numbered, then press Esc. Choose the
parameter (any text or whole number instance parameter they all have and
can edit, such as Mark, Comments or a shared parameter), then set the
prefix, start (1, 01, 101 or a letter), step and suffix, and the order:
as picked, left to right, top to bottom, by the value they hold now, or
by element id. If the elements already hold values like `#QQC014`, the
window starts from that format (prefix `#QQC`, start `001`). A start
with a leading zero keeps its width: `001` runs to `999` and refuses to
go further rather than write `#QQC1000`. Tick **Only elements with no
value** to keep every value already there and number only the empty
ones: the numbers already in use among the chosen elements are skipped,
so starting at `001` fills the gaps and then carries on after the
highest. Every new value is shown before anything is written.
Values that already match are left alone, and if Revit refuses any one
value nothing is written. Revit's warnings, such as two elements sharing
a Mark, are listed in the output window instead of popping up. Grouped
elements are left out unless the parameter varies across group
instances. Tried in Revit 2025.

**Rename Types.** Renames family types from their own parameter
values. Select elements or types (in the model, a schedule or the
Project Browser) and their types are renamed; with nothing selected,
tick families in a list and all their types are. Type the name as a
pattern with parameter names in braces, such as
`{Width}x{Height} {Material}` or `D-{Type Mark}`: the list beside it
holds every type parameter with an example value, and double-clicking
one inserts it. Values come in as Revit shows them (project units,
decimal comma), a material or other element gives its name, and
characters Revit does not allow in a name become `-`. Every new name is
shown before anything is written; names another type in the family
already has, or that two types would share, are shown red and block the
run. Two types can swap names. If Revit refuses any one name nothing is
renamed. Types of in-place families and types checked out by someone
else are left out and listed. Tested against a fake Revit only.

### Update

**Update AVH.** Gets the newest AVH tools from GitHub and reloads
pyRevit. Only this extension, only on the computer it is clicked on.
If you already have the newest version it says so and does nothing.
If a button that moved to another panel does not show afterwards, or
shows twice, restart Revit. If it says the copy was not installed from
GitHub, run `Install_AVH_Extensions.bat` once.

**Check AVH.** Checks that every AVH button still works in this Revit
and pyRevit: that pyRevit loaded it onto the ribbon, that its code still
compiles, and that every Revit API name it uses exists in this Revit.
Click it after updating pyRevit or Revit, or when a button is missing or
misbehaves. Never clicks another button and never changes the model.
FAIL means a button is broken here; CHECK means it uses an API name this
Revit lacks, which may be a deliberate fallback for older versions and
is worth a look. A report is saved to Documents as
`AVH Check <date>.txt`, ready to send to whoever maintains the extension.

## Version history

| Version | Change | Outcome |
| --- | --- | --- |
| 1.0.0 | CPython + `pyrevit.forms` | `PyRevitCPythonNotSupported`: IronPython only module |
| 1.0.1 | CPython + WinForms | `Invalid BinaryFormatter stream` |
| 1.0.2 | CPython + TaskDialog only | `NullReferenceException` |
| 1.0.3 | CPython, every line wrapped | Revit error, **and no crash log at all** |
| 1.0.4 | Two probes, identical apart from line one | The answer |
| 2.0.0 | IronPython + own xlsx writer | `SyntaxError`: no PEP 263 declaration |
| 2.0.1 | Encoding declarations + a static guard suite | `__revit__` not found |
| 2.0.2 | pyrevit API for host access, picker restored | Worked |
| 2.1.0 | Button icons | Worked |
| 2.2.0 | Calibri instead of Times New Roman | Worked |
| 2.3.0 | Border index fix, white section rule, unit column widths | Worked |
| 2.4.0 | Zebra striping and dashed row rules | Subtotals blank in Excel |
| 2.4.1 | `calcPr fullCalcOnLoad` so Excel computes them | Worked |
| 2.4.2 | Ungrouped schedules get a total row | Worked |
| 2.5.0 | Header and section background `#195784` | Worked |
| 2.5.1 | Icons cut from 128px to 96px | Worked |
| 2.6.0 | Worksets panel added | Worked |
| 2.6.1 | Extension Manager catalogue via `extensions.json` | Never appeared |
| 2.6.2 | Catalogue removed, installer renamed | Worked |
| 2.7.0 | Tools panel: Flip Grid Ends added | Worked |
| 2.8.0 | Remove Level, rewritten from pyApex with the offset maths fixed | Ran, classified nothing |
| 2.8.1 | Level parameters found by scanning; view infrastructure no longer counted as a blocker | Moved a room's upper limit below its base |
| 2.8.2 | Read only constraints block; every constraint needs its own paired offset; top constraint pairs added | Ran clean, geometry confirmed |
| 2.9.0 | Rehost work plane elements; offer to delete a level that still has content | Force delete worked; rehost offered 5 and failed 5 |
| 2.9.1 | Rehost feasibility measured in a throwaway transaction instead of inferred | Worked |
| 2.10.0 | Rooms moved by unplace and re-place, keeping their number | Reported a room moved that Revit had rolled back |
| 2.10.1 | Commit status checked everywhere; room height predicted; Revit's errors captured | Worked |
| 2.11.0 | Data panel: Room Data Sync | Worked |
| 2.11.1 | Door fallback keyed on the value rather than the room | Worked |
| 2.12.0 | Forma panel: Make Forma View | Worked, first time |
| 2.12.1 | Imported categories switched off too | Shipped, imports untested in Revit |
| 2.13.0 | Tools panel: Isolate Warnings | Shipped, untested in Revit |
| 2.14.0 | Data panel: Flip Status | Ran into the ungroup dialog on a live project |
| 2.14.1 | Grouped elements handled instead of walked into | Shipped |
| 2.15.0 | Data panel: Door Room Check | pyRevit refused three scripts at startup |
| 2.15.1 | Pushbutton scripts made ASCII; the dead guard actually removed | Worked |
| 2.15.2 | Door Room Check: the phase is asked for, not assumed | Worked |
| 2.16.0 | Flip Status and Door Room Check moved into a Doors pulldown | Worked |
| 2.17.0 | Zoom to Selection, on its own panel | Panel was the wrong home |
| 2.17.1 | Moved into a Selection pulldown on Tools | Shipped |
| 2.18.0 | Worksets panel: Datums to Workset | Views refused, as suspected |
| 2.18.1 | Views dropped: grids and levels only | Worked |
| 2.18.2 | README cut back to install, commands and versions | Worked |
| 2.19.0 | Zoom to Selection moved out of the pulldown onto Tools | Worked |
| 2.20.0 | Tools panel: Hide in Template | Shipped, untested in Revit |
| 2.21.0 | Tools panel: Hide Across Views | Every view came back blocked on shift click |
| 2.21.1 | A guard that cannot run no longer refuses everything; real Category.Id carried through | Awaiting a rerun |
| 2.21.2 | An unreachable category now names the route that works instead of a dead end | Worked |
| 2.22.0 | Shift click on a section, elevation or callout switches off its marker category | Swap did not fire, silently |
| 2.22.1 | Every way the marker swap can fail now names itself in the dialog | Named it: no ViewType |
| 2.22.2 | A section marker is a Viewer, not a ViewSection; followed to its view | VIEWER_VIEW_NAME does not exist |
| 2.22.3 | The marker's own parameters are read instead of a parameter name being guessed | Ran, resolved to the wrong view |
| 2.22.4 | View templates excluded, disagreeing parameters refuse, the resolved view is named | Worked, Sections confirmed |
| 2.22.5 | A near miss beside a successful resolution goes to the output window, not the dialog | Shipped |
| 2.23.0 | Diagnose Invisibility copied in from pyRevit; extension licensed GPL v3 | AttributeError on first click |
| 2.23.1 | A locale helper that exists only on pyRevit's develop branch is stood in for | Worked |
| 2.24.0 | Imports in Families no longer hidden; imported files found through their elements | Worked |
| 2.25.0 | Diagnose Invisibility reports a visible element drawing on a hidden category | Worked |
| 2.25.1 | The copied tool is AVH's to maintain; no re-sync with pyRevit is promised | Worked |
| 2.26.0 | Tools panel: Place at Coordinate | Landed 3 m out in Z and 58 km out in plan |
| 2.26.1 | A snapped placement is moved back, and a mismatch prints the numbers | Doubled the position instead |
| 2.26.2 | The document is regenerated before a new element's position is read | Worked |
| 2.27.0 | Asked and reported northing first, to match Revit; the model's own origin is shown | Confirmed: lands on the survey point |
| 2.28.0 | Tools panel: Sync Scope Boxes | One yes or no for everything; all or nothing |
| 2.29.0 | Sync Scope Boxes: tick which boxes to copy or replace | Not yet run in Revit |
| 2.30.0 | Tools panel: Point Cloud to Toposolid | Revit refused 1 000 000 points per read |
| 2.30.1 | Point cloud read asks for 999 999 points at most | Read worked; too thin on the first level, 65 mm under the top on a lower one |
| 2.31.0 | Toposolid kept within 0.5 m and compared vertex by vertex; too thin warned and caught | Not yet run in Revit |
| 2.32.0 | Ground filter option for clouds with people, vehicles and plants | Not yet run in Revit |
| 2.33.0 | Tools panel: Stair Check against Byggingarreglugerð 112/2012 | Found no stairs: every stair read as being edited |
| 2.33.1 | Stair Check reads IsInEditMode as the method it is, and says what there is when it finds no stairs | Worked; report hard to read |
| 2.33.2 | Stair Check report: summary table, then only the problems; separately drawn railings found | Not yet run in Revit |
| 2.34.0 | Stair Check becomes Gönguhlutfall stiga: rise and going only; To_Machinery checked against ÍST EN ISO 14122 | Not yet run in Revit |
| 2.35.0 | Tools panel: Align Views, by the top left of the crop region | Worked |
| 2.36.0 | Worksets panel: Close Link Datums | Not yet run in Revit |
| 2.37.0 | Tools panel: Rename Views, a shared prefix and suffix and a field of each one's own | Worked (one crash after committing, not reproduced) |
| 2.38.0 | No files written on users' machines: Export Diagnostics removed, no trace or crash logs, temp files cleaned up | Not yet run in Revit |
| 2.39.0 | Tools panel: Batch Sheets, numbered and named like Rename Views | Not yet run in Revit |
| 2.39.1 | Rename Views button labelled Rename Views/Sheets | Worked |
| 2.39.2 | Button tooltips shown in full: each `__doc__` one string, checked by test_button_tooltips.py | Worked |
| 2.40.0 | Schedules panel: Import Schedule, and Export Schedule now embeds element ids and a snapshot | Not yet run in Revit |
| 2.41.0 | Revit 2025 has no Element Id schedule field: Stamp Element IDs button, stamped ids verified on export, rows matched by value as the fallback | Not yet run in Revit |
| 2.42.0 | Tab regrouped: Coordination, Views, Model, Check and Data panels, with stacks and a Hide pulldown; Tools, Worksets, Schedules and Forma panels gone | Stamp stack skipped on a reload: the old button's name was still on the ribbon; a restart clears it |
| 2.42.1 | Icons for Import Schedule and Stamp Element IDs | Not yet run in Revit |
| 2.43.0 | Update panel: Update AVH pulls the newest version from GitHub and reloads pyRevit | Not yet run in Revit |
| 2.43.1 | Icon for Update AVH | Not yet run in Revit |
| 2.44.0 | Check panel: Clash Detector, a three.js viewer in a WebView2 window | Window opened in Revit; the set lists stayed empty and Run said "Set A is empty" |
| 2.44.1 | Clash Detector: quick setups, Refresh from Revit, Run off until the models are listed, errors shown and logged, an empty set says why | Named the cause: IronPython's `json.dumps` raised on an "ö" in a category name |
| 2.44.2 | Clash Detector: messages to the viewer written by AVH's own JSON encoder, plain ASCII whatever the names hold | Never reached Revit: the persistent engine kept running the 2.44.0 window module |
| 2.44.3 | Clash Detector: each new window reloads its modules from disk | Not yet run in Revit |
| 2.45.0 | Clash Detector setup: model A and model B, one category list with A and B buttons under discipline headings, presets, tolerance beside Run | Not yet run in Revit |
| 2.46.0 | Clash Detector: clearance zones round pipes, soft clashes in violet; a pipe never clashes with its own fittings or insulation | Not yet run in Revit |
| 2.47.0 | Model panel: Pipe Openings, rectangular or circular openings round pipes and conduits through selected walls, floors and roofs | Ran in Revit: a wall opening made; the report table's columns out of line |
| 2.47.1 | Pipe Openings: sloped roofs and floors sized from their real face slope; report table printed whole so its columns line up | Ran in Revit 2025: the table lined up; a roof opening refused with "Can't change plane of Opening Cut Sketch" |
| 2.47.2 | Pipe Openings: a floor or roof opening's sketch tried at the host's level and offset, its level, its middle and zero, and kept where Revit accepts it; a refusal names every height tried | Ran in Revit 2025: the roof refused at every height tried (its level, its middle, zero), so the plane is not the cause |
| 2.47.3 | Report tables printed whole in one go so their columns line up: Close Link Datums, Datums to Workset, ImportSchedule, Flip Status, Place at Coordinate, Point Cloud to Toposolid | Not yet run in Revit |
| 2.47.4 | Pipe Openings: a floor or roof that refuses a vertical cut at every sketch height gets a shaft opening kept to its own thickness; every report column left aligned, in Pipe Openings and in Stair Ratio, Close Link Datums, Datums to Workset, ImportSchedule, Flip Status, Place at Coordinate, Point Cloud to Toposolid, Align Views, Batch Sheets and Rename Views | Ran in Revit 2025: the sloped roof's opening was made |
| 2.48.0 | Pipe Openings tags every opening with its pipe, host and settings; Model panel: Update Openings re-cuts openings whose pipe moved or changed size and lists those whose pipe is gone | Ran in Revit 2025: tags read back and two moved pipes found (1077 and 631 mm); the report crashed after the re-cut, asking a deleted opening for its Id |
| 2.48.1 | Update Openings: each opening's Id kept from before it is deleted, so the report after a re-cut no longer crashes | Worked in Revit 2025 |
| 2.49.0 | Model panel: Split Wall Layers, one wall per layer of each selected wall's structure, each with a one layer type | Ran in Revit: a plain wall refused as "its layers change up its height", under an empty table |
| 2.49.1 | Split Wall Layers: layers that change up a wall found with `IsVerticallyHomogeneous()`, not `IsVerticallyCompound`; the refusal names what Revit said; no empty table when every wall is refused | Worked in Revit |
| 2.50.0 | Split Wall Layers splits walls with doors, windows and wall openings: the original becomes the core layer and keeps them, the other layers are joined to it so doors and windows cut them, wall openings are copied into each layer, and every layer is checked for its cuts after the run. Shift-click splits into three walls: exterior layers, core, interior layers | Measured first with a probe button in Revit 2025; not yet run as a release |
| 2.51.0 | Batch Sheets: the sheet names can be numbered from a start value like the sheet numbers, and the sheets can go into an existing or a new sheet collection | Ran in Revit 2025 |
| 2.52.0 | Align Titles: view titles on other sheets lined up with one chosen title, at the same point on the sheet and optionally with the same line length and viewport type. Align Views and Align Titles share an **Align** pulldown in the Sheets stack | Ran in Revit 2025, with and without the viewport type switch |
| 2.53.0 | Views panel: Batch Dependents, a number of dependent views under each chosen view, named as prefix + field + suffix with `{parent}` for the parent's name. The Sheets stack is now Batch Sheets, Rename Views/Sheets and Batch Dependents; **Align** moved out of it to a big dropdown button of its own | Tested in Revit 2025 |
| 2.54.0 | Align Views and Align Titles: a sheet collection dropdown in their view lists; ticks are kept across collections | Ran in Revit 2025 |
| 2.55.0 | Data panel: Renumber, one text or whole number instance parameter numbered across selected or picked elements as prefix + running number + suffix, in the order picked or by position; a leading zero start keeps its width (#QQC001 to #QQC999); optionally only elements with no value, skipping numbers in use | Tried in Revit 2025 |
| 2.56.0 | Data panel: Rename Types, family types renamed from their own parameter values with a pattern such as `{Width}x{Height} {Material}`, for the selected elements' types or every type of ticked families; clashes within a family shown before writing, swaps allowed | Not yet run in Revit |
| 2.57.0 | Batch Sheets shift-click: a sheet for each selected (or ticked) view, the view placed in the middle of the title block | Ran in Revit 2025 |
| 2.58.0 | Batch Sheets shift-click: the new views can be aligned to a view on another sheet by the top left of the crop region, as Align Views does; that crop corner code now lives in `lib/avh_viewports/corners.py`, shared by both | Ran in Revit 2025 |
| 2.59.0 | Shift-click buttons show pyRevit's dot: Isolate Warnings, Clash Detector, Split Wall Layers, Batch Sheets and Hide Across Views each get the same `config.py`, which runs the button's `script.py`; `test_shift_click_dots.py` keeps the dots and the shift handling in step | Seen in Revit 2025 after a restart (a Reload does not redraw stacked buttons' names) |
| 2.60.0 | Model panel: Rooms to Phase, selected rooms (or rooms ticked from one phase) replaced by new rooms in another phase at the same spot, with number, name and every editable value carried across; dry run first, a room with no walls round it in the target phase or a room already there stays as it was | Not yet run in Revit |
| 2.61.0 | Model panel: Import Coordinates, an `AVH_Coordinate_Marker` at every point in a .csv or .txt of survey coordinates, hosted on the level below each; Icelandic or English headers read, X/Y and headerless files ask which column is which; every marker read back and the whole import rolled back on a millimetre's disagreement; points already marked skipped | Not yet run in Revit |
| 2.61.1 | Diagnose Invisibility: an element in a later phase than the view, or demolished in an earlier one, is reported as such instead of raising "status is invalid for presentation query" and falling through to no specific cause | Not yet run in Revit |
| 2.62.0 | Place at Coordinate and Import Coordinates reload `AVH_Coordinate_Marker` from the extension when the model already has it, so a changed marker family reaches models that got an older one; a refused reload (family owned by another user) is reported and the model's copy used | Not yet run in Revit |
| 2.63.0 | Update panel: Check AVH, every button checked in the running Revit for being loaded by pyRevit, compiling under its IronPython, and using only Revit API names this Revit has; lib modules compiled and imported; report saved to Documents. Tests no longer fail on a machine without the cloud upload folder: the real exports are found in `AVH_FIXTURES` or Documents or the test is skipped, and the compatibility test no longer reads old worktrees under `.claude/` | Not yet run in Revit |
| 2.64.0 | Model panel: Remove Paint by Material, every painted face in the model read (split face regions included), painted materials listed with face and element counts, and the paint of the ticked ones removed from every face; dry run first, each element read back, elements in a group or checked out by someone else left out and listed | Not yet run in Revit |
| 2.65.0 | Views panel: Renumber Details, the Detail Number of chosen viewports, views or sheets changed in a Rename Views style window, each sheet optionally numbered from 1 on its own, clashes on a sheet shown before writing, numbers swapped through temporary values; the Rename Views window takes a title, headings and a restart-per-group tick box for it | Not yet run in Revit; current |

## Licence

GPL v3, in `LICENSE`. The extension carries that licence because parts
of it come from pyRevit and pyApex, which are both GPL v3.
`THIRD_PARTY.md` says which parts and where from. This places no limit
on AVH using the tools, internally or on paid work.

## Notes for whoever maintains this

`NOTES.md` holds the reasoning: why the extension runs on IronPython,
the unicode rules every file has to follow, what each test suite
protects, and the failures that produced those rules. None of it is
needed to use the tools.

Run the test suites from inside the extension folder, outside Revit,
with a desktop Python 3. `test_ironpython_compat.py` is the one to run
before shipping anything.
