"""Compile the Python modules Blender imports when it opens a file.

The browser serves the assets from memory with no stable dates, so Python would
compile these modules on every open. Their bytecode ships beside the sources,
checked by nothing (unchecked-hash), under the paths Blender sees (/assets/...).

Usage: precompile.py <stage> <list>, run with a CPython of the same minor
version as the wasm build. A module missing from the list still works; Python
compiles it when imported.
"""
import importlib.util
import os
import py_compile
import sys

stage, listing = sys.argv[1:3]
done = 0
for rel in open(listing).read().split():
    local = os.path.join(stage, rel)
    if not os.path.exists(local):
        continue
    py_compile.compile(
        local,
        cfile=importlib.util.cache_from_source(local),
        dfile="/assets/" + rel,
        invalidation_mode=py_compile.PycInvalidationMode.UNCHECKED_HASH,
        doraise=True,
    )
    done += 1
print(f"precompiled {done} modules")
