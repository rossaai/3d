# SPDX-License-Identifier: GPL-2.0-or-later
"""ROSSA's characters in Blender: `command` runs character.*, groom.*, wardrobe.*, performance.* and qc.* for the live
document's core and for agents' Python, and the add-on shows the character in the 3D view's sidebar.

The work is in engine.py. Nothing else here knows what a command does, so a new engine replaces that one file.
"""

bl_info = {
    "name": "ROSSA Character",
    "author": "ROSSA",
    "version": (0, 1, 0),
    "blender": (5, 3, 0),
    "location": "3D View > Sidebar > Character",
    "description": "Bodies, hair, clothes and performances of characters",
    "support": 'OFFICIAL',
    "category": "Rigging",
}


def command(op, params):
    from . import engine
    return engine.command(op, params)


def register():
    from . import ui, ui_panel
    ui.register()
    ui_panel.register()


def unregister():
    from . import ui, ui_panel
    ui_panel.unregister()
    ui.unregister()
