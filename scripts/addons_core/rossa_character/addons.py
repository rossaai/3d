"""Add-ons from the workspace, for this session alone.

Nothing here runs when a file opens: there is no handler, no preference is saved, and a script runs only after someone says
`allow: true` for that file as it stands. The reading of the source before it runs finds plain mistakes and plain tricks. It is
not a sandbox: an add-on that was allowed can do what Blender can do."""
import ast
import hashlib
import importlib.util
import os
import sys
import time

RESERVED = {'rossa_character', 'rossa_solid', 'rossa_look', 'rossa', 'bpy', 'bmesh', 'mathutils', 'numpy', 'gpu', 'bl_ui', 'bl_operators', 'addon_utils'}
# What would make a script run again by itself, in a later file or a later session.
AUTOMATIC = {'load_post', 'load_pre', 'load_factory_startup_post', 'load_factory_preferences_post', 'load_post_fail', 'use_scripts_auto_execute', 'use_module', 'save_userpref', 'persistent', 'addon_install', 'script_directories'}
ON, LOG = {}, []


def workspace():
    """The folders an add-on may come from."""
    found = [os.environ.get('ROSSA_WORKSPACE'), '/work' if os.path.isdir('/work') else None]
    try:
        import bpy
        if bpy.data.filepath: found.append(os.path.dirname(bpy.data.filepath))
    except ImportError: pass
    return [os.path.realpath(p) for p in found if p]


def _say(act, name, **more):
    row = {'at': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), 'act': act, 'name': name, **more}
    LOG.append(row)
    print('rossa_character.addon %s %s %s' % (act, name, ' '.join('%s=%s' % p for p in more.items())))
    return row


def _sources(path):
    if os.path.isfile(path): return [path]
    out = []
    for folder, dirs, files in os.walk(path):
        dirs[:] = [d for d in dirs if d != '__pycache__']
        out += [os.path.join(folder, f) for f in sorted(files)]
    return sorted(out)


def inspect(path):
    """(name, entry file, sha256, why it may not run)."""
    wrong = []
    real = os.path.realpath(path)
    roots = workspace()
    if not roots: raise ValueError('no workspace is open, so no add-on can be read from it')
    if not any(real == r or real.startswith(r + os.sep) for r in roots): raise ValueError('"%s" is outside the workspace %s' % (path, ', '.join(roots)))
    entry = os.path.join(real, '__init__.py') if os.path.isdir(real) else real
    if not entry.endswith('.py') or not os.path.isfile(entry): raise ValueError('an add-on is a .py file or a folder with __init__.py, and "%s" is neither' % path)
    name = os.path.splitext(os.path.basename(real))[0]
    if not name.isidentifier(): wrong.append('its name "%s" is not a Python name' % name)
    digest = hashlib.sha256()
    for f in _sources(real):
        inner = os.path.realpath(f)
        if not any(inner.startswith(r + os.sep) for r in roots): wrong.append('%s is a link out of the workspace' % os.path.basename(f)); continue
        with open(inner, 'rb') as h: data = h.read()
        digest.update(os.path.relpath(f, real).encode() + b'\0' + data)
        base = os.path.splitext(os.path.basename(f))[0]
        if base in RESERVED: wrong.append('%s would stand in for ROSSA\'s or Blender\'s own "%s"' % (os.path.basename(f), base))
        if not f.endswith('.py'): continue
        try: tree = ast.parse(data, f)
        except SyntaxError as e: wrong.append('%s line %s does not parse' % (os.path.basename(f), e.lineno)); continue
        for node in ast.walk(tree):
            word = node.attr if isinstance(node, ast.Attribute) else node.id if isinstance(node, ast.Name) else node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None
            if word in AUTOMATIC: wrong.append('%s line %d uses %s, which makes a script run by itself' % (os.path.basename(f), node.lineno, word))
            if isinstance(node, ast.Subscript) and ast.unparse(node.value) == 'sys.modules' and not isinstance(node.ctx, ast.Load): wrong.append('%s line %d writes sys.modules' % (os.path.basename(f), node.lineno))
    if name in RESERVED or name in sys.stdlib_module_names or (name in sys.modules and name not in ON): wrong.append('"%s" is the name of a module that is already here' % name)
    return name, entry, digest.hexdigest(), sorted(set(wrong))


def enable(path, allow=False):
    name, entry, sha, wrong = inspect(path)
    if wrong:
        _say('refused', name, sha256=sha[:12])
        raise ValueError('the add-on "%s" was not enabled: %s' % (name, '; '.join(wrong)))
    if allow is not True: raise ValueError('"%s" will run Python with Blender\'s rights. Read %s and pass allow: true to enable it for this session' % (name, entry))
    if name in ON: disable(name)
    inner = 'rossa_addon_' + name
    spec = importlib.util.spec_from_file_location(inner, entry, submodule_search_locations=[os.path.dirname(entry)] if entry.endswith('__init__.py') else None)
    module = importlib.util.module_from_spec(spec)
    sys.modules[inner] = module
    try:
        spec.loader.exec_module(module)
        if hasattr(module, 'register'): module.register()
    except BaseException as e:
        for k in [k for k in sys.modules if k == inner or k.startswith(inner + '.')]: del sys.modules[k]
        _say('failed', name, sha256=sha[:12])
        raise ValueError('the add-on "%s" stopped with %s: %s' % (name, type(e).__name__, e)) from e
    ON[name] = {'path': path, 'module': module, 'sha256': sha, 'inner': inner, 'info': {k: v for k, v in getattr(module, 'bl_info', {}).items() if k in ('name', 'version', 'author', 'description')}}
    return _say('enabled', name, sha256=sha, optIn='allow: true', scope='this session')


def disable(name):
    if name not in ON: raise ValueError('"%s" is not enabled. Enabled now: %s' % (name, ', '.join(ON) or 'none'))
    row = ON.pop(name)
    try:
        if hasattr(row['module'], 'unregister'): row['module'].unregister()
    finally:
        for k in [k for k in sys.modules if k == row['inner'] or k.startswith(row['inner'] + '.')]: del sys.modules[k]
    return _say('disabled', name)


def listed():
    out = []
    for name, row in ON.items():
        try: now = inspect(row['path'])[2]
        except (ValueError, OSError): now = None
        out.append({'name': name, 'path': row['path'], 'sha256': row['sha256'], 'changedOnDisk': now != row['sha256'], 'info': row['info']})
    return {'enabled': out, 'log': LOG[-50:], 'workspace': workspace(), 'loadsWhenAFileOpens': False}
