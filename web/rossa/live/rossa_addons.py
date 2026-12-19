# SPDX-License-Identifier: GPL-2.0-or-later
"""Blender add-ons in the host's Blender, on an explicit call only: `addon.list`, `addon.enable`,
`addon.disable`, and `addon.mount_assets`.

Opening a document never runs an add-on of its project. `addon.enable` with a `path` does, and the host asks the person
first: an add-on is Python and can do what python.run can. What is checked here is which file runs, that it contains no
compiled native binaries/wheels, and that its name takes no other module's place.
"""
import contextlib
import importlib.util
import json
import os
import re
import sys
import tomllib

import addon_utils
import bpy

WORK = '/work'
#: What ROSSA's commands run (core.py).
ENGINES = ('rossa_character', 'rossa_solid', 'rossa_look')
#: No other file may take these names, whether they are loaded yet or not.
PROTECTED = frozenset({*ENGINES, 'rossa_addons', 'live', 'core'})
#: Native binary extensions that cannot execute inside the WebAssembly 3D editor.
NATIVE_EXTS = ('.so', '.pyd', '.dylib', '.dll')
#: The file of each project add-on enabled since this Blender started, by module name.
project = {}
#: Parsed blender_manifest.toml metadata per project add-on module name, when present.
manifests = {}


class Finder:
    """Finds the enabled project add-ons by name, after every other finder: their folders never join sys.path."""

    @staticmethod
    def find_spec(name, path=None, target=None):
        file = project.get(name)
        if file is None:
            return None
        inside = [os.path.dirname(file)] if os.path.basename(file) == '__init__.py' else None
        return importlib.util.spec_from_file_location(name, file, submodule_search_locations=inside)


sys.meta_path.append(Finder)


def sanitize_identifier(raw):
    """Derives a valid Python module identifier from a folder name or extension id (e.g. `bool-tool` -> `bool_tool`)."""
    cleaned = re.sub(r'[^0-9A-Za-z_]+', '_', raw).strip('_')
    if not cleaned:
        raise ValueError(f'{raw!r} cannot be converted into a Python module identifier')
    if cleaned[0].isdigit():
        cleaned = '_' + cleaned
    return cleaned


def read_manifest(folder):
    """Reads `blender_manifest.toml` from an extension folder if present."""
    manifest_path = os.path.join(folder, 'blender_manifest.toml')
    if not os.path.isfile(manifest_path):
        return None
    with open(manifest_path, 'rb') as fh:
        return tomllib.load(fh)


def check_native_binaries(root_dir, manifest, label):
    """Refuses add-ons that require compiled native binaries or platform-specific wheels, naming the exact files."""
    offenders = []
    if manifest:
        for wheel in manifest.get('wheels') or ():
            wheel_name = os.path.basename(str(wheel))
            if wheel_name.lower().endswith('.whl') and not wheel_name.lower().endswith('-none-any.whl'):
                offenders.append(wheel_name)
    if os.path.isdir(root_dir):
        for dirpath, _dirnames, filenames in os.walk(root_dir):
            for fname in filenames:
                low = fname.lower()
                if low.endswith(NATIVE_EXTS):
                    rel = os.path.relpath(os.path.join(dirpath, fname), root_dir)
                    offenders.append(rel)
                elif low.endswith('.whl') and not low.endswith('-none-any.whl'):
                    if fname not in offenders:
                        offenders.append(fname)
    if offenders:
        unique = sorted(set(offenders))
        preview = ', '.join(unique[:5])
        more = f' (+{len(unique) - 5} more)' if len(unique) > 5 else ''
        raise ValueError(
            f'{label} cannot load in the web 3D editor because it requires compiled native binary/wheel(s): {preview}{more}'
        )


def locate(path):
    """The module name, entry file, and optional manifest of the add-on at `path` (.py file or folder with __init__.py)."""
    if type(path) is not str or not path or '\0' in path:
        raise ValueError("path is the add-on's .py file, or its folder, in the project")
    work = os.path.realpath(WORK)
    # With every link followed: what a link points at is what would run.
    real = os.path.realpath(os.path.join(work, path))
    if os.path.basename(real) in ('__init__.py', 'blender_manifest.toml'):
        real = os.path.dirname(real)
    # Support extensions unpacked with a `source/` subfolder containing blender_manifest.toml + __init__.py.
    if os.path.isdir(real) and not os.path.isfile(os.path.join(real, '__init__.py')):
        sub = os.path.join(real, 'source')
        if os.path.isfile(os.path.join(sub, '__init__.py')):
            real = sub
    file = os.path.join(real, '__init__.py') if os.path.isdir(real) else real
    if not (real.startswith(work + os.sep) and os.path.realpath(file).startswith(work + os.sep)):
        raise ValueError(f'{path} is not inside the project ({WORK})')
    if not file.endswith('.py') or not os.path.isfile(file):
        raise ValueError(f'{path} is not an add-on: give a .py file, or a folder with an __init__.py')
    manifest = read_manifest(real) if os.path.isdir(real) else None
    raw_name = (manifest.get('id') if manifest and isinstance(manifest.get('id'), str) else None) or os.path.basename(real).removesuffix('.py')
    name = sanitize_identifier(raw_name)
    if os.path.isdir(real):
        check_native_binaries(real, manifest, (manifest.get('name') if manifest else None) or name)
    return name, file, manifest


def taken(name):
    """Whether `name` is a module of the editor or of Python, loaded or not."""
    if name.casefold() in PROTECTED or name in sys.stdlib_module_names:
        return True
    spec = None if name in project else importlib.util.find_spec(name)
    # A script may have put the project on sys.path, and then it finds the add-on itself.
    return spec is not None and not os.path.realpath(spec.origin or '').startswith(os.path.realpath(WORK) + os.sep)


def bundled():
    """The add-ons that ship with the editor."""
    core = addon_utils.paths()[0] + os.sep
    return {mod.__name__: mod for mod in addon_utils.modules() if mod.__file__.startswith(core)}


def enabled(name):
    return bool(getattr(sys.modules.get(name), '__addon_enabled__', False))


def _sync_scene_addons():
    """Records enabled project add-ons on the active scene so joined panels and inspections see them."""
    scene = getattr(bpy.context, 'scene', None)
    if scene is None:
        return
    work = os.path.realpath(WORK)
    entries = []
    for mod_name, file in sorted(project.items()):
        if not enabled(mod_name):
            continue
        rel = os.path.relpath(os.path.dirname(file) if os.path.basename(file) == '__init__.py' else file, work)
        entries.append({'module': mod_name, 'path': rel})
    scene['rossa_addons'] = json.dumps(entries)


def forget(name):
    """Takes a project add-on out of this Blender, its own modules with it."""
    if enabled(name):
        addon_utils.disable(name)
    project.pop(name, None)
    manifests.pop(name, None)
    for loaded in [each for each in sys.modules if each == name or each.startswith(name + '.')]:
        del sys.modules[loaded]
    _sync_scene_addons()


@contextlib.contextmanager
def from_source():
    """Python reads and leaves no bytecode beside a project's files: what runs is the source the person can read."""
    kept = sys.pycache_prefix, sys.dont_write_bytecode
    sys.pycache_prefix, sys.dont_write_bytecode = '/tmp/rossa/no-bytecode', True
    try:
        yield
    finally:
        sys.pycache_prefix, sys.dont_write_bytecode = kept


@contextlib.contextmanager
def ours_first():
    """Keeps the names in PROTECTED the editor's own, whatever the add-on did to sys.modules and sys.path."""
    for each in ENGINES:
        if importlib.util.find_spec(each) is not None:
            importlib.import_module(each)
    path, kept = list(sys.path), {each: sys.modules.get(each) for each in PROTECTED}
    try:
        yield
    finally:
        sys.path[:] = path + [folder for folder in sys.path if folder not in path]
        replaced = sorted(each for each in PROTECTED if sys.modules.get(each) is not kept[each])
        for each in replaced:
            sys.modules.pop(each, None)
            if kept[each] is not None:
                sys.modules[each] = kept[each]
    if replaced:
        raise ValueError('an add-on cannot replace ' + ', '.join(replaced))


def _ensure_bl_info(name, manifest):
    """Synthesizes `bl_info` for Blender 4.2+/5.3 `blender_manifest.toml` extensions that omit legacy `bl_info`."""
    mod = sys.modules.get(name)
    if mod is None or hasattr(mod, 'bl_info') or not manifest:
        return
    mod.bl_info = {
        'name': manifest.get('name', name),
        'description': manifest.get('tagline', ''),
        'author': manifest.get('maintainer', ''),
        'version': tuple(int(p) for p in str(manifest.get('version', '1.0.0')).split('.')[:3] if p.isdigit()) or (1, 0, 0),
        'blender': (5, 0, 0),
    }


def _mount_library_dir(real_dir, name=None):
    """Registers a directory containing `.blend` asset libraries in Blender's preferences."""
    libs = bpy.context.preferences.filepaths.asset_libraries
    label = name or os.path.basename(real_dir) or 'Project Assets'
    for existing in libs:
        if os.path.realpath(existing.path) == real_dir:
            return {'name': existing.name, 'path': existing.path, 'mounted': True}
    created = libs.new(name=label, directory=real_dir)
    return {'name': created.name, 'path': created.path, 'mounted': True}


def mount_assets(params):
    path = params.get('path')
    if type(path) is not str or not path or '\0' in path:
        raise ValueError('addon.mount_assets requires a workspace folder or .blend path')
    work = os.path.realpath(WORK)
    real = os.path.realpath(os.path.join(work, path))
    if not real.startswith(work + os.sep):
        raise ValueError(f'{path} is not inside the project ({WORK})')
    target_dir = os.path.dirname(real) if os.path.isfile(real) else real
    if not os.path.isdir(target_dir):
        raise ValueError(f'{path} does not exist in the project')
    return _mount_library_dir(target_dir, params.get('name'))


def start(name, manifest=None):
    errors = []
    if manifest is not None:
        # Pre-import so we can attach synthesized bl_info before addon_utils inspects it.
        mod = importlib.import_module(name)
        _ensure_bl_info(name, manifest)
        if not hasattr(mod, 'register'):
            raise ValueError(f'{name} has no register() function')
    if addon_utils.enable(name, handle_error=errors.append) is None:
        why = errors[-1] if errors else 'it did not load'
        raise ValueError(f'{name} was not enabled: {type(why).__name__}: {why}' if errors else f'{name} was not enabled: {why}')


def enable(params):
    if ('path' in params) == ('module' in params):
        raise ValueError("addon.enable takes a module of the editor's own add-ons (addon.list), or the path of one in the project")
    if 'module' in params:
        name = params['module']
        if name not in bundled():
            raise ValueError(f"{name!r} is not one of the editor's add-ons. addon.list names them; for one in the project, give its path")
        if not enabled(name):
            start(name)
        return {'module': name, 'enabled': True, 'source': 'editor'}
    name, file, manifest = locate(params['path'])
    if taken(name):
        raise ValueError(f'{name} is already the name of a module of the editor, so an add-on cannot have it: rename the file')
    forget(name)
    project[name] = file
    if manifest:
        manifests[name] = manifest
    # Add pure-Python wheels from blender_manifest.toml to Finder search path if any.
    addon_dir = os.path.dirname(file)
    try:
        with from_source(), ours_first():
            start(name, manifest)
    except BaseException:
        forget(name)
        raise
    _sync_scene_addons()
    result = {'module': name, 'enabled': True, 'source': 'project', 'path': file}
    if manifest and manifest.get('name'):
        result['name'] = manifest['name']
    # Auto-mount companion assets.blend if present in the extension folder.
    if os.path.isfile(os.path.join(addon_dir, 'assets.blend')):
        result['assetLibrary'] = _mount_library_dir(addon_dir, (manifest or {}).get('name') or name)
    return result


def disable(params):
    name = params.get('module')
    if name in project:
        forget(name)
    elif name == 'cycles':
        raise ValueError('cycles renders this document, so it stays enabled')
    elif name in bundled():
        if enabled(name):
            addon_utils.disable(name)
    else:
        raise ValueError(f'{name!r} is not an add-on here: addon.list names them')
    return {'module': name, 'enabled': False}


def listed():
    rows = [{'module': name, 'name': addon_utils.module_bl_info(mod)['name'], 'enabled': enabled(name), 'source': 'editor'}
            for name, mod in bundled().items()]
    rows += [{'module': name, 'name': (manifests.get(name, {}).get('name') or addon_utils.module_bl_info(sys.modules[name])['name']),
              'enabled': True, 'source': 'project', 'path': file}
             for name, file in project.items() if enabled(name)]
    return {'addons': sorted(rows, key=lambda row: row['module'])}


def command(op, params):
    known = {
        'addon.list': (),
        'addon.enable': ('module', 'path'),
        'addon.disable': ('module',),
        'addon.mount_assets': ('path', 'name'),
    }
    if op not in known:
        raise ValueError(f'there is no {op}: use addon.list, addon.enable, addon.disable or addon.mount_assets')
    if set(params) - set(known[op]):
        raise ValueError(f'{op} takes {" or ".join(known[op]) or "nothing"}, not ' + ', '.join(sorted(set(params) - set(known[op]))))
    if not all(type(value) is str for value in params.values()):
        raise ValueError(f'{op} takes text')
    if op == 'addon.list':
        return listed()
    if op == 'addon.mount_assets':
        return mount_assets(params)
    return enable(params) if op == 'addon.enable' else disable(params)
