"""`command(op, params)`: every operation on a character, for an agent, the sidebar and a script alike.

It answers {'result', 'exports'}. A command that changes the character takes `preview: true`, which says what would
happen and changes nothing. A parameter no command knows is refused by name."""
import json
import os

from . import addons, dna as D

FABRICS = {'cotton': (.5, .85, (.62, .58, .52)), 'jersey': (.7, .8, (.30, .33, .40)), 'linen': (.6, .88, (.62, .55, .42)), 'silk_satin': (.3, .28, (.45, .06, .08)), 'wool': (1.6, .92, (.12, .13, .17)),
           'denim': (1.1, .82, (.07, .11, .22)), 'velvet': (1.4, .75, (.10, .02, .06)), 'leather': (1.3, .42, (.05, .03, .02)), 'chiffon': (.2, .6, (.66, .52, .50))}
FORMATS = ('glb', 'fbx', 'usd', 'blend')
PLANS = {}

ROWS = [  # id, label, parameters, what it does
    ('character.fromSpec', 'Make a character', {'spec': 'object: CharacterDNA or a part of it. What is left out takes its default', 'base': 'string?: the base GLB, when it is not beside the open file', 'groom': 'boolean?: grow the hair too, true by default', 'preview': 'boolean?'},
     'Brings in the base, solves the body in cm and the face in mm, paints the skin and eyes, and grows the hair. Reports the gap of every measurement.'),
    ('character.fromPhotos', 'Make a character from photos', {'fits': 'array: results of character_fit_from_media, one for each photo', 'spec': 'object?: what is known and goes over the fit', 'base': 'string?', 'preview': 'boolean?'},
     'Turns the proportions, tone and iris that the fit read into DNA. Several photos are averaged. No photo is opened here.'),
    ('character.fromArt', 'Make a character from a drawing', {'fit': 'object: the result of character_fit_from_media', 'spec': 'object?', 'base': 'string?', 'preview': 'boolean?'}, 'The same on the stylized base, with the proportions pushed as a drawing pushes them.'),
    ('character.mix', 'Mix characters', {'parts': 'array: [{character or dna, weight}], 2 or more', 'name': 'string?', 'base': 'string?', 'preview': 'boolean?'}, 'Numbers average by weight, styles come from the heaviest part, and the result is a new person with a seed of its own.'),
    ('character.inspect', 'Read a character', {'character': 'string?: its name, when the file has several'}, 'Measurements in cm with the gap to each target, the health of the rig, joints, shapes and materials, the performance in numbers, and the licences.'),
    ('character.setMeasurements', 'Set body measurements', {'character': 'string?', 'measurementsCm': 'object: heightCm, chestCm, waistCm, hipCm, shoulderWidthCm, inseamCm, headCircumferenceCm. null frees one', 'demographics': 'object?: ageYears, sexRatio, bodyFat, muscleTone', 'preview': 'boolean?'},
     'Solves the body until a tape reads the target, and reports the gap in mm for each.'),
    ('character.setAnthropometrics', 'Set the face', {'character': 'string?', 'anthropometricsMm': 'object: philtrumMm and intercanthalMm in mm; jawTaper, noseBridgeHeight, noseTipRoundness, bizygomaticWidth, eyeScale, browArch, lipFullness, chinProjection from -1 to 1', 'preview': 'boolean?'},
     'Solves the face on its landmarks. Named controls only: a raw face_id channel is refused.'),
    ('character.setSkin', 'Set the skin', {'character': 'string?', 'skin': 'object', 'fitzpatrickITA': 'number?: -60 to 70 degrees', 'preview': 'boolean?'}, 'Repaints pigment, blood, age, stubble and make-up. Freckles and moles stay this person\'s own.'),
    ('character.setEyes', 'Set the eyes', {'character': 'string?', 'eyes': 'object', 'preview': 'boolean?'}, 'Repaints the iris, the pupil in mm, the limbal ring and the wet edge.'),
    ('character.export', 'Export a character', {'character': 'string?', 'formats': 'array?: glb, fbx, usd, blend', 'name': 'string?', 'lods': 'boolean?: two lighter GLBs beside it, true by default', 'textureSize': 'number?: 256 to 2048, 1024 by default', 'animation': 'boolean?'},
     'Writes the files and checks them against 12 MB, 150,000 triangles and the hair\'s alpha mode.'),
    ('groom.fromRecipe', 'Grow hair', {'character': 'string?', 'groom': 'object: style, curlType, lengthCm, partLine, clumps, frizz, colour, brows, lashes, beard', 'preview': 'boolean?'}, 'Changes the recipe and grows it again.'),
    ('groom.bakeCards', 'Bake hair cards', {'character': 'string?'}, 'Writes the painted scalp, three layers of cards and the strand atlas, and proves that no material is MASK.'),
    ('wardrobe.fromGarmentCode', 'Sew a garment', {'character': 'string?', 'pattern': 'object or string: a GarmentCode pattern or its file', 'name': 'string?', 'fabric': 'string?: ' + ', '.join(FABRICS), 'color': 'array?: linear RGB', 'spacingCm': 'number?: 1 to 5', 'preview': 'boolean?'},
     'Cuts the panels, sews them round the body, lets the cloth hang, gives it thickness and the skin\'s weights, and measures how far it pokes through.'),
    ('wardrobe.fitAsset', 'Fit a garment', {'character': 'string?', 'asset': 'string: a GLB file or the name of an object in this file', 'name': 'string?', 'fabric': 'string?', 'color': 'array?', 'easeMm': 'number?: 0 to 60', 'preview': 'boolean?'},
     'Moves a finished garment\'s waist, shoulders and girths to this body, relaxes it, and pushes it out until nothing pokes through. It keeps its own materials.'),
    ('performance.direct', 'Direct a performance', {'character': 'string?', 'text': 'string?: the line to say', 'speech': 'object or string?: Audio2Face-3D curves', 'phonemes': 'array?: [{p, start, end, stress}]', 'motion': 'object or string?: a SOMA clip as BVH, glTF or joint places', 'duration': 'number?: 1 to 300 s', 'fps': 'number?',
                                                        'startSeconds': 'number?', 'emotion': 'string?: warm, happy, neutral, sad, angry, surprised', 'distanceM': 'number?: to the one who listens'},
     'Plans all eight layers and reports what they do, in numbers. No keyframe is written: performance.bake writes the plan.'),
    ('performance.bake', 'Bake the performance', {'character': 'string?', 'startFrame': 'number?', 'as performance.direct': 'the same parameters, to plan and bake at once'}, 'Writes the plan as plain keyframes on bones, shapes and shader values, then reads them back and measures them.'),
    ('addon.enable', 'Enable an add-on', {'path': 'string: a .py file or a folder in the workspace', 'allow': 'boolean: true, after someone read it'}, 'Runs an add-on of the workspace for this session. It never loads by itself.'),
    ('addon.list', 'List add-ons', {}, 'What is enabled, what changed on disk since, and the log of who was allowed.'),
    ('addon.disable', 'Disable an add-on', {'name': 'string'}, 'Unregisters it and forgets it.'),
    ('qc.run', 'Check a character', {'character': 'string?', 'gates': 'array?: G0 to G7', 'reference': 'object?: for G5, landmarks and colours of the person', 'cast': 'array?: other GLB files, for G7', 'textureSize': 'number?'}, 'Exports to a temporary file and runs the gates on it and on the keyframes. A gate that could not run says so.'),
]
COMMANDS = [{'id': i, 'label': l, 'params': p, 'description': d} for i, l, p, d in ROWS]
DIRECT = ('text', 'speech', 'phonemes', 'motion', 'duration', 'fps', 'startSeconds', 'emotion', 'distanceM')
EMOTIONS = ('warm', 'happy', 'neutral', 'sad', 'angry', 'surprised')


def command(op, params=None):
    if op not in OPS: raise ValueError('there is no "%s". The commands are %s' % (op, ', '.join(OPS)))
    params = dict(params or {})
    run, takes = OPS[op]
    unknown = sorted(set(params) - set(takes))
    if unknown: raise ValueError('%s takes %s, not %s' % (op, ', '.join(takes) or 'nothing', ', '.join(unknown)))
    result, files = run(**params)
    return {'result': json.loads(json.dumps(result, default=_plain)), 'exports': files}


def _plain(v):
    if hasattr(v, 'tolist'): return v.tolist()
    return str(v)


def _object(value, name):
    if not isinstance(value, dict): raise ValueError('%s is an object' % name)
    return value


def _document(value, name):
    """An object, or the JSON file that holds it."""
    if isinstance(value, str):
        path = value if os.path.isabs(value) else os.path.join('/work', value) if os.path.isfile(os.path.join('/work', value)) else value
        if not os.path.isfile(path): raise ValueError('%s: no file at "%s"' % (name, value))
        with open(path) as f: return json.load(f)
    return _object(value, name)


def _file(value):
    for p in (value, os.path.join('/work', value)):
        if os.path.isfile(p): return p
    return None


def _refresh(char, *parts):
    """Puts the DNA on the character again, and what hung on the old shape with it."""
    import bpy
    out, was = {}, char.rig.get('rossa_performance')
    if 'shape' in parts:
        char.unbake(); char.apply()
        worn = [o for o in char.parts('garment')]
        out['refit'] = [_refit(char, o) for o in worn]
    if 'paint' in parts: out['paint'] = char.paint()
    if 'groom' in parts: out['groom'] = char.groom()
    char.rig['rossa_dna'] = D.dumps(char.dna)
    if was and 'shape' in parts: out['note'] = 'the performance was made for the old shape and was removed. performance.bake makes it again'
    bpy.context.view_layer.update()
    return out


def _report(char, solved):
    return {'character': char.rig.name if char else None, 'measurements': solved['report'], 'face': solved['face']}


def _make(dna, base, preview, groom=True, more=None):
    if preview:
        from . import solver
        out = {'preview': True, 'dna': dna}
        if dna['archetype'] == 'rossa-human-base':
            solved = solver.solve(dna, _human())
            out.update(measurements=solved['report'], face=solved['face'])
        return {**out, **(more or {})}, []
    from . import scene
    char = scene.load(dna, base)
    char.apply()
    painted = char.paint()
    out = {**_report(char, char.solve()[0]), 'skin': painted, 'dna': char.dna}
    if groom: out['groom'] = char.groom()
    return {**out, **(more or {})}, []


def _human():
    from . import scene
    return scene._human()


def from_spec(spec=None, base=None, groom=True, preview=False):
    spec = _object(spec or {}, 'spec')
    left = []
    if spec.get('schema') not in (None, D.SCHEMA) or 'basePack' in spec or 'body' in spec: dna, left = D.migrate(spec)
    else:
        if spec.get('styleTrack', 'photoreal') != 'photoreal' and 'archetype' not in spec: spec = {**spec, 'archetype': 'rossa-stylized-base'}
        dna = D.make(spec)
    return _make(dna, base, preview, groom, {'notCarriedOver': left} if left else None)


def from_photos(fits, spec=None, base=None, preview=False):
    if not isinstance(fits, list) or not fits: raise ValueError('fits is a list with the result of character_fit_from_media for each photo')
    dnas = [D.from_photo(_document(f, 'a fit')) for f in fits]
    dna = dnas[0] if len(dnas) == 1 else {**D.mix([(d, 1) for d in dnas])}
    return _make(D.make(_object(spec or {}, 'spec'), dna), base, preview, True, {'photos': len(dnas)})


def from_art(fit, spec=None, base=None, preview=False):
    return _make(D.make(_object(spec or {}, 'spec'), D.from_photo(_document(fit, 'fit'), art=True)), base, preview)


def mix(parts, name=None, base=None, preview=False):
    rows = []
    for p in parts if isinstance(parts, list) else []:
        if 'dna' in p: rows.append((p['dna'], p.get('weight', 1)))
        else:
            from . import scene
            rows.append((scene.find(p.get('character')).dna, p.get('weight', 1)))
    dna = D.mix(rows)
    if name: dna = D.make({'name': name}, dna)
    return _make(dna, base, preview)


def inspect(character=None):
    from . import scene
    c = scene.find(character)
    solved, rig, s = c.solve()
    now = c.body_model().tape()
    asked = c.dna['measurementsCm']
    keys = c.face.data.shape_keys.key_blocks if c.face.data.shape_keys else []
    names = [k.name for k in keys]
    bones = {b.name for b in c.rig.data.bones}
    looks = {m.name: m for o in c.rig.children if o.type == 'MESH' for m in o.data.materials if m}
    out = {'character': c.rig.name, 'archetype': c.archetype, 'dna': c.dna,
           'measurementsCm': {k: {'measured': round(v, 2), 'target': asked[k], 'gapMm': None if asked[k] is None else round((v - asked[k]) * 10, 2)} for k, v in now.items()},
           'faceMm': solved['face'],
           'rig': {'joints': len(bones), 'tongueJoints': sum(n.startswith('tongue') for n in bones), 'eyeJoints': sum(n in bones for n in ('eye_l', 'eye_r')), 'jaw': {'joint': 'jaw' in bones, 'opensDeg': round(float(__import__('math').degrees(rig.angle)), 2), 'shapeThatRepeatsIt': 'jawOpen' in names}},
           'shapes': {'count': max(0, len(names) - 1), 'arkit': sum(n[0].islower() and '_' not in n and n != 'Basis' for n in names) + ('jawOpen_corrective' in names), 'corrective': sum(n.startswith(('combo', 'lipZip', 'jawOpen_c', 'pose_')) for n in names),
                      'browsFollow': all(o.data.shape_keys and 'browInnerUp' in o.data.shape_keys.key_blocks for o in c.parts('brows')), 'lashesFollow': all(o.data.shape_keys and 'eyeBlinkLeft' in o.data.shape_keys.key_blocks for o in c.parts('lashes'))},
           'materials': {n: m.surface_render_method for n, m in looks.items()}, 'triangles': sum(len(scene.triangles(o.data)) for o in c.rig.children if o.type == 'MESH'),
           'garments': {o['rossa_garment']: {'pokeThroughMm': c.poke(o)} for o in c.parts('garment')}, 'pythonDrivers': scene.python_drivers(), 'licences': scene.LICENSES[c.archetype]}
    if 'rossa_performance' in c.rig: out['performance'] = c.measure()
    return out, []


def _edit(character, spec, preview, *parts):
    """One change of the DNA. A preview answers from the solver and leaves the file as it was."""
    from . import scene
    c = scene.find(character)
    before = c.dna
    dna, wrong = D.check(spec, before)
    if wrong: raise ValueError('; '.join(wrong))
    c.dna = dna
    if preview:
        try: solved = c.solve()[0]
        finally: c.dna = before
        return {'preview': True, **_report(c, solved), 'changes': spec}, []
    done = _refresh(c, *parts)
    return {**_report(c, c.solve()[0]), **done}, []


def set_measurements(measurementsCm=None, demographics=None, character=None, preview=False):
    spec = {k: _object(v, k) for k, v in (('measurementsCm', measurementsCm), ('demographics', demographics)) if v is not None}
    if not spec: raise ValueError('say at least one measurement, such as {"measurementsCm": {"waistCm": 68}}')
    return _edit(character, spec, preview, 'shape', 'paint', 'groom')


def set_anthropometrics(anthropometricsMm, character=None, preview=False):
    return _edit(character, {'anthropometricsMm': _object(anthropometricsMm, 'anthropometricsMm')}, preview, 'shape', 'groom')


def set_skin(skin=None, fitzpatrickITA=None, character=None, preview=False):
    spec = {'skin': _object(skin or {}, 'skin')}
    if fitzpatrickITA is not None: spec['demographics'] = {'fitzpatrickITA': fitzpatrickITA}
    return _edit(character, spec, preview, 'paint')


def set_eyes(eyes, character=None, preview=False): return _edit(character, {'eyes': _object(eyes, 'eyes')}, preview, 'paint')


def from_recipe(groom, character=None, preview=False): return _edit(character, {'groom': _object(groom, 'groom')}, preview, 'groom')


def bake_cards(character=None):
    from . import groom as G, scene
    c = scene.find(character)
    out = c.groom()
    masks = [n for n, mode in out['alphaMode'].items() if mode == 'MASK']
    if masks: raise RuntimeError('these hair materials are MASK: ' + ', '.join(masks))
    hair = c.parts('hair') + c.parts('beard')
    image = scene.source_of(scene.principled(hair[0].data.materials[0]).inputs['Alpha']).image if hair else None
    out['atlas'] = {'image': image.name, 'size': list(image.size), 'columns': G.COLUMNS, 'rootAt': 'top', 'layers': {'base': [0, 1, 2], 'mid': [3, 4, 5], 'fly': [6, 7]}} if image else None
    out['triangles'] = sum(len(scene.triangles(o.data)) for o in c.parts('hair', 'cap', 'beard'))
    return out, []


def _fabric(fabric, color, thickness=None):
    if fabric not in FABRICS: raise ValueError('fabric is %s, not "%s"' % (', '.join(FABRICS), fabric))
    thick, rough, tone = FABRICS[fabric]
    if color is not None and (not isinstance(color, (list, tuple)) or len(color) != 3 or not all(isinstance(v, (int, float)) and 0 <= v <= 1 for v in color)): raise ValueError('color is three numbers from 0 to 1, red, green and blue in linear light')
    return {'thicknessMm': thickness or thick, 'roughness': rough, 'color': tuple(color or tone)}


def _worn(char, ob, row, extra):
    names = [w.get('name') for w in char.dna['wardrobe']]
    char.dna['wardrobe'] = [w for w in char.dna['wardrobe'] if w.get('name') != row['name']] + [row]
    char.rig['rossa_dna'] = D.dumps(char.dna)
    hidden = char.cover()
    poke = char.poke(ob)
    if poke > .05: raise RuntimeError('"%s" still pokes %.2f mm through the skin' % (row['name'], poke))
    return {'garment': row['name'], 'object': ob.name, 'replaced': row['name'] in names, 'vertices': len(ob.data.vertices), 'thicknessMm': row.get('thicknessMm'), 'pokeThroughMm': poke, 'skinVerticesHidden': hidden, **extra}, []


def sew(pattern, character=None, name='garment', fabric='cotton', color=None, spacingCm=2.0, preview=False):
    import numpy as np
    from mathutils import Vector
    from mathutils.geometry import delaunay_2d_cdt
    from . import garment as G, scene
    if not 1 <= spacingCm <= 5: raise ValueError('spacingCm is from 1 to 5')
    c, code = scene.find(character), _document(pattern, 'pattern')
    look = _fabric(fabric, color)
    body = c.body_model()
    at = np.linspace(.04, float(c.places()['neck_01'][2]) + .03, 90)
    ring = G.rings(body.V, body.torso, at)

    def triangles(P, outline):
        made = delaunay_2d_cdt([Vector(p) for p in P], [], [outline], 0, 1e-6)
        if len(made[0]) != len(P): raise ValueError('a panel has two corners in one place')
        return [f for f in made[2] if len(f) == 3]
    V, T, uv, edges, rest, panel, left = G.sew(code, lambda z: tuple(np.interp(z, at, ring[:, k]) for k in range(3)), float(c.places()['neck_01'][2]) + .01, spacingCm, triangles)
    if preview: return {'preview': True, 'panels': sorted(set(panel)), 'leftOut': left, 'vertices': len(V), 'triangles': len(T)}, []
    H = G.hang(V, edges, rest, c.collider())
    stretch = np.linalg.norm(H[edges[:, 0]] - H[edges[:, 1]], axis=1) / rest
    ob = c.wear(name, H, T, uv, look)
    return _worn(c, ob, {'name': name, 'garmentCode': code, 'fabric': fabric, 'color': list(look['color']), 'thicknessMm': look['thicknessMm'], 'cutForCm': {k: round(v, 2) for k, v in body.tape().items()}},
                 {'panels': sorted(set(panel)), 'leftOut': left, 'threadStretchMedian': round(float(np.median(stretch)), 3), 'threadStretchP95': round(float(np.percentile(stretch, 95)), 3)})


def _asset(asset):
    """A garment's triangles, corner UVs and materials, sewn where two pieces share a seam."""
    import bpy
    import numpy as np
    from . import scene
    path = _file(asset)
    if path:
        before = set(bpy.data.objects)
        bpy.ops.import_scene.gltf(filepath=path)
        new = [o for o in bpy.data.objects if o not in before]
    else:
        ob = bpy.data.objects.get(asset)
        if ob is None or ob.type != 'MESH': raise ValueError('no garment "%s": it is neither a file beside the open one nor an object in it' % asset)
        new = [ob]
    bpy.context.view_layer.update()
    V, T, uv, slots, looks, total = [], [], [], [], [], 0
    for o in new:
        if o.type != 'MESH' or not len(o.data.polygons) or (path and not o.data.materials): continue
        m = np.array(o.matrix_world)
        P, t = scene.points(o.data) @ m[:3, :3].T + m[:3, 3], scene.triangles(o.data)
        loops = scene.read(o.data.loop_triangles, 'loops', np.int32, 3)
        uv.append(scene.read(o.data.uv_layers[0].uv, 'vector', wide=2)[loops] if o.data.uv_layers else np.zeros((len(t), 3, 2)))
        where = scene.read(o.data.loop_triangles, 'material_index', np.int32)
        own = list(o.data.materials) or [None]
        for k in own:
            if k not in looks: looks.append(k)
        slots.append(np.array([looks.index(own[min(i, len(own) - 1)]) for i in where]))
        V.append(P); T.append(t + total); total += len(P)
    if path:
        for o in new: bpy.data.objects.remove(o)
    if not V: raise ValueError('"%s" has no mesh' % asset)
    V, T, uv, slots = np.concatenate(V), np.concatenate(T), np.concatenate(uv), np.concatenate(slots)
    _, first, same = np.unique(np.round(V / 2e-4).astype(np.int64), axis=0, return_index=True, return_inverse=True)
    T = same.ravel()[T]
    whole = (T[:, 0] != T[:, 1]) & (T[:, 1] != T[:, 2]) & (T[:, 2] != T[:, 0])
    return V[first], T[whole], uv[whole], slots[whole], [m for m in looks if m]


def fit_asset(asset, character=None, name=None, fabric='cotton', color=None, easeMm=12, preview=False):
    import numpy as np
    from . import garment as G, scene
    if not 0 <= easeMm <= 60: raise ValueError('easeMm is from 0 to 60')
    c = scene.find(character)
    look = _fabric(fabric, color)
    V, T, uv, slots, looks = _asset(asset)
    body, collide = c.body_model(), c.collider()
    # Cloth faces away from the body, whatever way its file wound it.
    out = G.normals(V, T)
    middle = np.array([0, np.median(V[:, 1]), 0])
    if (out[:, :2] * (V - middle)[:, :2]).sum() < 0: T, uv = T[:, ::-1], uv[:, ::-1]
    name = name or os.path.splitext(os.path.basename(asset))[0]
    made, how = G.fit(V, T, body, c.places(), collide, easeMm / 1000)
    if preview: return {'preview': True, 'garment': name, 'vertices': len(V), **how}, []
    if looks and color is None: look.update(materials=looks, slots=slots)
    ob = c.wear(name, made, T, uv, look)
    return _worn(c, ob, {'name': name, 'asset': asset, 'fabric': fabric, 'color': list(look['color']), 'thicknessMm': look['thicknessMm']}, how)


def _refit(char, ob):
    """The garment again, on the body's new shape."""
    import bpy
    row = next((w for w in char.dna['wardrobe'] if w.get('name') == ob['rossa_garment']), None)
    if row is None: return None
    bpy.data.objects.remove(ob)
    try:
        if 'garmentCode' in row: return sew(_recut(row, char.body_model().tape()), char.rig.name, row['name'], row.get('fabric', 'cotton'), row.get('color'))[0]
        return fit_asset(row['asset'], char.rig.name, row['name'], row.get('fabric', 'cotton'))[0]
    except RuntimeError as e: return {'garment': row['name'], 'doesNotFit': str(e)}


def _recut(row, now):
    """The pattern for a body that changed: its panels as much wider as the girth that grew most, and as much longer as the height."""
    code, was = json.loads(json.dumps(row['garmentCode'])), row.get('cutForCm')
    if not was: return code
    wide, tall = max(now[k] / was[k] for k in ('chestCm', 'waistCm', 'hipCm')), now['heightCm'] / was['heightCm']
    for p in code.get('pattern', code)['panels'].values():
        p['vertices'] = [[x * wide, y * tall] for x, y in p['vertices']]
        if 'translation' in p: p['translation'] = [p['translation'][0] * wide, p['translation'][1] * tall, *p['translation'][2:]]
    return code


def _plan(c, text=None, speech=None, phonemes=None, motion=None, duration=10.0, fps=30, startSeconds=1.6, emotion='warm', distanceM=1.4):
    from . import kinematics
    if emotion not in EMOTIONS: raise ValueError('emotion is %s, not "%s"' % (', '.join(EMOTIONS), emotion))
    if speech is not None: speech = _document(speech, 'speech')
    if isinstance(motion, str):
        path = _file(motion)
        if path:
            with open(path, encoding='utf-8', errors='replace') as f: motion = f.read()
    if motion is not None: motion = kinematics.read_motion(motion)
    return c.clip(text=text, speech=speech, phonemes=phonemes, motion=motion, duration=duration, fps=fps, start=startSeconds, emotion=emotion, distance=distanceM)


def direct(character=None, **how):
    from . import performance, scene
    c = scene.find(character)
    clip = _plan(c, **how)
    PLANS[c.rig.name] = D.dumps(c.dna), clip
    _, rig, s = c.solve()
    return {'character': c.rig.name, 'baked': False, 'events': clip.events, 'measured': performance.measure(clip, rig, s), 'next': 'performance.bake writes these keyframes'}, []


def bake(character=None, startFrame=1, **how):
    from . import scene
    c = scene.find(character)
    plan = PLANS.pop(c.rig.name, None)
    if how or plan is None or plan[0] != D.dumps(c.dna): clip = _plan(c, **how)
    else: clip = plan[1]
    out = c.bake(clip, int(startFrame))
    out['garmentsWidenedMm'] = {o['rossa_garment']: c.ease(o, range(int(startFrame), int(startFrame) + clip.frames, max(1, clip.frames // 6))) for o in c.parts('garment')}
    measured = c.measure()
    closed = [round(t * clip.fps) + int(startFrame) for t in clip.events['bilabials'][:8]]
    through = _poke_over(c, clip.frames, int(startFrame))
    if through: c.rig['rossa_performance'] = json.dumps({**json.loads(c.rig['rossa_performance']), 'clothMm': through})
    return {'character': c.rig.name, 'baked': True, **out, 'measured': measured, 'lipGapOnTheMeshMm': c.look_at_lips(closed), 'pythonDrivers': scene.python_drivers(),
            'garmentsPokeThroughMm': through}, []


def _poke_over(c, frames, start):
    import bpy
    out, was = {}, bpy.context.scene.frame_current
    for o in c.parts('garment'):
        worst = 0.0
        for f in range(start, start + frames, max(1, frames // 5)):
            bpy.context.scene.frame_set(f)
            worst = max(worst, c.poke(o, posed=True))
        out[o['rossa_garment']] = worst
    bpy.context.scene.frame_set(was)
    return out


def export(character=None, formats=('glb',), name=None, lods=True, textureSize=1024, animation=True):
    from . import export as X, scene
    wrong = [f for f in formats if f not in FORMATS]
    if wrong or not formats: raise ValueError('formats are %s, not %s' % (', '.join(FORMATS), ', '.join(map(str, wrong)) or 'none'))
    if textureSize not in (256, 512, 1024, 2048): raise ValueError('textureSize is 256, 512, 1024 or 2048')
    c = scene.find(character)
    files = X.write(c, list(formats), name, lods, textureSize, animation)
    out = {'character': c.rig.name, 'files': {os.path.basename(f): {'bytes': os.path.getsize(f)} for f in files}}
    glb = next((f for f in files if f.endswith('.glb')), None)
    if glb:
        Q = _qc()
        g = Q.gltf.read(glb)
        budget = Q.gates.g1(g, files, None)
        out['budget'] = budget
        masks = [m for m in g.hair_materials() if m.get('alphaMode') == 'MASK']
        out['hairAlphaMask'] = [m.get('name') for m in masks]
    return out, files


def _qc():
    """The harness: beside the package on a computer, inside it in the single file the editor ships."""
    import importlib
    import sys
    from types import SimpleNamespace
    inner = (__package__ or 'rossa_character') + '.qc'
    try: package = importlib.import_module(inner)
    except ModuleNotFoundError as e:
        if e.name != inner: raise
        beside = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        if beside not in sys.path: sys.path.append(beside)
        inner, package = 'qc', importlib.import_module('qc')
        if not hasattr(package, 'ROSSA_QC'): raise ValueError('another module named qc is loaded, so the gates cannot be')
    return SimpleNamespace(gltf=importlib.import_module(inner + '.gltf'), gates=importlib.import_module(inner + '.gates'), live=importlib.import_module(inner + '.live'))


def qc(character=None, gates=None, reference=None, cast=None, textureSize=1024):
    from . import scene
    return _qc().live.run(scene.find(character), gates, reference, cast, textureSize)


def enable(path, allow=False): return addons.enable(path, allow), []


def disable(name): return addons.disable(name), []


def listed(): return addons.listed(), []


_SET = ('character', 'preview')
OPS = {
    'character.fromSpec': (from_spec, ('spec', 'base', 'groom', 'preview')), 'character.fromPhotos': (from_photos, ('fits', 'spec', 'base', 'preview')), 'character.fromArt': (from_art, ('fit', 'spec', 'base', 'preview')),
    'character.mix': (mix, ('parts', 'name', 'base', 'preview')), 'character.inspect': (inspect, ('character',)), 'character.setMeasurements': (set_measurements, ('measurementsCm', 'demographics', *_SET)),
    'character.setAnthropometrics': (set_anthropometrics, ('anthropometricsMm', *_SET)), 'character.setSkin': (set_skin, ('skin', 'fitzpatrickITA', *_SET)), 'character.setEyes': (set_eyes, ('eyes', *_SET)),
    'character.export': (export, ('character', 'formats', 'name', 'lods', 'textureSize', 'animation')), 'groom.fromRecipe': (from_recipe, ('groom', *_SET)), 'groom.bakeCards': (bake_cards, ('character',)),
    'wardrobe.fromGarmentCode': (sew, ('pattern', 'name', 'fabric', 'color', 'spacingCm', *_SET)), 'wardrobe.fitAsset': (fit_asset, ('asset', 'name', 'fabric', 'color', 'easeMm', *_SET)),
    'performance.direct': (direct, ('character', *DIRECT)), 'performance.bake': (bake, ('character', 'startFrame', *DIRECT)),
    'addon.enable': (enable, ('path', 'allow')), 'addon.list': (listed, ()), 'addon.disable': (disable, ('name',)), 'qc.run': (qc, ('character', 'gates', 'reference', 'cast', 'textureSize'))}
