# SPDX-License-Identifier: GPL-2.0-or-later
"""Blender add-ons in the host's Blender, on an explicit call only: `addon.list`, `addon.enable` and `addon.disable`.

Opening a document never runs an add-on of its project. `addon.enable` with a `path` does, and the host asks the person
first: an add-on is Python and can do what python.run can. What is checked here is which file runs, and that its name
takes no other module's place.
"""
import contextlib
import importlib.util
import os
import sys

import addon_utils
import bpy

WORK = '/work'
#: What ROSSA's commands run (core.py).
ENGINES = ('rossa_character', 'rossa_solid', 'rossa_look')
#: No other file may take these names, whether they are loaded yet or not.
PROTECTED = frozenset({*ENGINES, 'rossa_addons', 'live', 'core'})
#: The file of each project add-on enabled since this Blender started, by module name.
project = {}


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


def locate(path):
    """The module name and the file of the add-on at `path`, a .py file or a folder with an __init__.py."""
    if type(path) is not str or not path or '\0' in path:
        raise ValueError("path is the add-on's .py file, or its folder, in the project")
    work = os.path.realpath(WORK)
    # With every link followed: what a link points at is what would run.
    real = os.path.realpath(os.path.join(work, path))
    if os.path.basename(real) == '__init__.py':
        real = os.path.dirname(real)
    file = os.path.join(real, '__init__.py') if os.path.isdir(real) else real
    if not (real.startswith(work + os.sep) and os.path.realpath(file).startswith(work + os.sep)):
        raise ValueError(f'{path} is not inside the project ({WORK})')
    if not file.endswith('.py') or not os.path.isfile(file):
        raise ValueError(f'{path} is not an add-on: give a .py file, or a folder with an __init__.py')
    name = os.path.basename(real).removesuffix('.py')
    if not name.isidentifier():
        raise ValueError(f'{name!r} cannot be the name of a Python module: use letters, digits and _')
    return name, file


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


def forget(name):
    """Takes a project add-on out of this Blender, its own modules with it."""
    if enabled(name):
        addon_utils.disable(name)
    project.pop(name, None)
    for loaded in [each for each in sys.modules if each == name or each.startswith(name + '.')]:
        del sys.modules[loaded]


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


def start(name):
    errors = []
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
    name, file = locate(params['path'])
    if taken(name):
        raise ValueError(f'{name} is already the name of a module of the editor, so an add-on cannot have it: rename the file')
    forget(name)
    project[name] = file
    try:
        with from_source(), ours_first():
            start(name)
    except BaseException:
        forget(name)
        raise
    return {'module': name, 'enabled': True, 'source': 'project', 'path': file}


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
    rows += [{'module': name, 'name': addon_utils.module_bl_info(sys.modules[name])['name'], 'enabled': True, 'source': 'project', 'path': file}
             for name, file in project.items() if enabled(name)]
    return {'addons': sorted(rows, key=lambda row: row['module'])}


def command(op, params):
    known = {'addon.list': (), 'addon.enable': ('module', 'path'), 'addon.disable': ('module',)}
    if op not in known:
        raise ValueError(f'there is no {op}: use addon.list, addon.enable or addon.disable')
    if set(params) - set(known[op]):
        raise ValueError(f'{op} takes {" or ".join(known[op]) or "nothing"}, not ' + ', '.join(sorted(set(params) - set(known[op]))))
    if not all(type(value) is str for value in params.values()):
        raise ValueError(f'{op} takes text')
    if op == 'addon.list':
        return listed()
    return enable(params) if op == 'addon.enable' else disable(params)
