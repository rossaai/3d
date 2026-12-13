"""ROSSA's rebrand of the staged assets (scripts/link_blender_release.sh, ROSSA_REBRAND=1).

The browser build leaves out what leads to Blender's or Puter's sites: the Help menu (manual,
support, communities, release notes, developer docs, Report a Bug), the splash screen and About
Blender (Donate, Credits, Store, website). The sources stay Blender's own; only the staged copy
in demo/.stage changes, so Blender's tests run unchanged.

Usage: rebrand.py <stage dir>   (the folder holding 5.3/)
"""

import pathlib
import sys

stage = pathlib.Path(sys.argv[1])
topbar = stage / "5.3/scripts/startup/bl_ui/space_topbar.py"


def replace(path, old, new):
    text = path.read_text()
    if old not in text:
        sys.exit(f"rebrand: {path.name} no longer has {old!r}")
    path.write_text(text.replace(old, new, 1))


# The top bar's Help menu: every entry but System Info leads to a Blender site.
replace(topbar, '        layout.menu("TOPBAR_MT_help")\n', "")
# The Blender menu: the splash screen and About carry Donate, Credits, Store and website links.
replace(
    topbar,
    '        layout.operator("wm.splash")\n        layout.operator("wm.splash_about")\n\n        layout.separator()\n\n',
    "",
)
print("rebrand: Help menu, splash screen and About left out")
