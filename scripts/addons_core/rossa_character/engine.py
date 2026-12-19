# SPDX-License-Identifier: GPL-2.0-or-later
"""Entry point for ROSSA's bundled Blender 5.3 character engine (`rossa_character`).

Delegates `character.*`, `groom.*`, `wardrobe.*`, `performance.*`, and `qc.*` commands to `commands.command`.
Heavy base-model packs (`human_model.npz`, base meshes, textures) are loaded lazily from the
pinned `rossa-human-base` / `rossa-stylized-base` foundations so the editor WASM stays slim.
"""


def command(op, params):
    from . import commands
    return commands.command(op, params or {})
