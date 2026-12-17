"""Lets the glTF add-on load without ctypes, which Python for wasm does not have (link_blender_release.sh).

Since 5.3.1 it imports ctypes for KTX2 textures whenever it exports or imports, so every glTF failed. KTX2 needs a
library the browser build does not ship either way; everything else works again.

Usage: without_ctypes.py <stage dir>   (the folder holding 5.3/)
"""

import pathlib
import sys

addon = pathlib.Path(sys.argv[1]) / "5.3/scripts/addons_core/io_scene_gltf2"
for name in ("io/exp/ktx.py", "io/imp/gltf2_io_ktx.py"):
    path = addon / name
    text = path.read_text()
    if "\nimport ctypes\n" not in text:
        sys.exit(f"without_ctypes: {name} no longer imports ctypes")
    path.write_text(text.replace("\nimport ctypes\n", "\ntry:\n    import ctypes\nexcept ImportError:\n    ctypes = None\n", 1))
print("without_ctypes: glTF loads without it")
