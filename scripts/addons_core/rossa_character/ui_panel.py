"""The sidebar "ROSSA Character". Every button calls `command`, so a click and an agent do the same."""
import json

import bpy

from . import dna as D
from .commands import EMOTIONS, FABRICS, command

TITLES = {'measurementsCm': 'Body, cm', 'anthropometricsMm': 'Face', 'demographics': 'Age, sex and build', 'skin': 'Skin', 'eyes': 'Eyes', 'groom': 'Hair', 'performance': 'Manner'}
PRESETS = {'woman_30': ('Woman, 30', {}), 'man_35': ('Man, 35', {'demographics': {'sexRatio': 1, 'ageYears': 35, 'identitySeed': 12}, 'groom': {'style': 'crop', 'lengthCm': 5, 'beardStyle': 'stubble'}, 'skin': {'stubbleDensity': .5}}),
           'girl_8': ('Child, 8', {'demographics': {'ageYears': 8, 'identitySeed': 21}, 'measurementsCm': {'heightCm': 128}}), 'man_70': ('Man, 70', {'demographics': {'sexRatio': 1, 'ageYears': 70, 'identitySeed': 33}, 'groom': {'style': 'crop', 'lengthCm': 4, 'greyPct': 90}}),
           'disney': ('Stylized', {'styleTrack': 'stylized_disney', 'archetype': 'rossa-stylized-base', 'skin': {'sssProfile': 'stylized_soft'}})}


def words(key):
    out = ''.join(' ' + c.lower() if c.isupper() else c for c in key)
    for a, b in ((' cm', ''), (' mm', ' (mm)'), (' pct', ' (%)'), (' i t a', ' tone (ITA)')): out = out.replace(a, b)
    return out[:1].upper() + out[1:]


def settings():
    """One property for each leaf of the DNA, so that the sidebar can never fall behind it."""
    fields = {'preset': bpy.props.EnumProperty(name='Start from', items=[(k, v[0], '') for k, v in PRESETS.items()]), 'name': bpy.props.StringProperty(name='Name', default='Character'),
              'line': bpy.props.StringProperty(name='Says', default='Hello. I am so happy to be here.'), 'seconds': bpy.props.FloatProperty(name='Seconds', default=8, min=1, max=300), 'emotion': bpy.props.EnumProperty(name='Mood', items=[(e, words(e), '') for e in EMOTIONS]),
              'garment': bpy.props.StringProperty(name='Garment', subtype='FILE_PATH'), 'fabric': bpy.props.EnumProperty(name='Fabric', items=[(f, words(f.replace('_', ' ')), '') for f in FABRICS]), 'answer': bpy.props.StringProperty(name='Last result')}
    for group, leaves in D.SHAPE.items():
        if not isinstance(leaves, dict): continue
        for key, (kind, first, rule) in leaves.items():
            at = '%s_%s' % (group, key)
            if kind == D.NUM and key == 'identitySeed': fields[at] = bpy.props.IntProperty(name='Person', default=int(first), min=0, max=2 ** 31 - 1)
            elif kind == D.NUM: fields[at] = bpy.props.FloatProperty(name=words(key), default=first if first is not None else 0, min=min(0, rule[0]), max=rule[1], description='0 leaves it to the age, sex and build' if first is None else '')
            elif kind == D.WORD: fields[at] = bpy.props.EnumProperty(name=words(key), items=[(w, words(w.replace('_', ' ')), '') for w in rule], default=first)
            else: fields[at] = bpy.props.BoolProperty(name=words(key), default=first)
    return type('RossaCharacterSettings', (bpy.types.PropertyGroup,), {'__annotations__': fields})


def spec(s, *groups):
    out = {}
    for group in groups:
        out[group] = {key: None if rule[1] is None and getattr(s, '%s_%s' % (group, key)) == 0 else getattr(s, '%s_%s' % (group, key)) for key, rule in D.SHAPE[group].items()}
    return out


def show(s, dna):
    for group, leaves in D.SHAPE.items():
        if isinstance(leaves, dict):
            for key in leaves: setattr(s, '%s_%s' % (group, key), dna[group][key] if dna[group][key] is not None else 0)


ALL = ('measurementsCm', 'anthropometricsMm', 'demographics', 'skin', 'eyes', 'groom', 'performance')
CALLS = {
    'make': ('Make character', lambda s: ('character.fromSpec', {'spec': {**PRESETS[s.preset][1], **{k: {**spec(s, k)[k], **PRESETS[s.preset][1].get(k, {})} for k in ALL}, 'name': s.name}})),
    'body': ('Apply body', lambda s: ('character.setMeasurements', spec(s, 'measurementsCm', 'demographics'))),
    'face': ('Apply face', lambda s: ('character.setAnthropometrics', spec(s, 'anthropometricsMm'))),
    'skin': ('Apply skin', lambda s: ('character.setSkin', {**spec(s, 'skin'), 'fitzpatrickITA': s.demographics_fitzpatrickITA})),
    'eyes': ('Apply eyes', lambda s: ('character.setEyes', spec(s, 'eyes'))),
    'hair': ('Grow hair', lambda s: ('groom.fromRecipe', spec(s, 'groom'))),
    'wear': ('Put on', lambda s: ('wardrobe.fromGarmentCode', {'pattern': bpy.path.abspath(s.garment), 'fabric': s.fabric}) if s.garment.endswith('.json') else ('wardrobe.fitAsset', {'asset': bpy.path.abspath(s.garment), 'fabric': s.fabric})),
    'direct': ('Preview in numbers', lambda s: ('performance.direct', {'text': s.line, 'duration': s.seconds, 'emotion': s.emotion})),
    'bake': ('Bake', lambda s: ('performance.bake', {'text': s.line, 'duration': s.seconds, 'emotion': s.emotion})),
    'inspect': ('Read', lambda s: ('character.inspect', {})), 'export': ('Export GLB', lambda s: ('character.export', {})), 'qc': ('Run checks', lambda s: ('qc.run', {}))}


class ROSSA_OT_character(bpy.types.Operator):
    bl_idname, bl_label, bl_options = 'rossa.character', 'ROSSA Character', {'REGISTER', 'UNDO'}
    call: bpy.props.StringProperty()

    def execute(self, context):
        s = context.scene.rossa_character
        try:
            op, params = CALLS[self.call][1](s)
            out = command(op, params)
        except (ValueError, RuntimeError) as e:
            self.report({'ERROR'}, str(e)); s.answer = str(e)
            return {'CANCELLED'}
        if self.call in ('make', 'inspect'): show(s, out['result']['dna'])
        text = bpy.data.texts.get('ROSSA Character result') or bpy.data.texts.new('ROSSA Character result')
        text.clear(); text.write(json.dumps(out['result'], indent=1))
        s.answer = '%s: done%s' % (op, '. ' + ', '.join(f.split('/')[-1] for f in out['exports']) if out['exports'] else '')
        self.report({'INFO'}, s.answer)
        return {'FINISHED'}


def panel(key, title, calls, groups=(), fields=(), parent=None):
    def draw(self, context):
        s, col = context.scene.rossa_character, self.layout.column()
        col.use_property_split = True
        for f in fields: col.prop(s, f)
        for g in groups:
            for k in D.SHAPE[g]: col.prop(s, '%s_%s' % (g, k))
        row = col.row(align=True)
        for c in calls: row.operator('rossa.character', text=CALLS[c][0]).call = c
        if key == 'out' and s.answer: col.label(text=s.answer)
    return type('ROSSA_PT_character_' + key, (bpy.types.Panel,), {'bl_idname': 'ROSSA_PT_character_' + key, 'bl_label': title, 'bl_space_type': 'VIEW_3D', 'bl_region_type': 'UI', 'bl_category': 'Character', 'draw': draw, 'bl_options': set() if key in ('dna', 'out') else {'DEFAULT_CLOSED'}})


CLASSES = []


def register():
    if CLASSES: return
    kind = settings()
    CLASSES.extend([kind, ROSSA_OT_character, panel('dna', 'Character', ('make',), fields=('preset', 'name')), panel('body', 'Body, cm', ('body',), ('measurementsCm',)), panel('face', 'Face', ('face',), ('anthropometricsMm',)),
                    panel('age', 'Age, sex and build', ('body',), ('demographics',)), panel('skin', 'Skin', ('skin',), ('skin',)), panel('eyes', 'Eyes', ('eyes',), ('eyes',)), panel('hair', 'Hair', ('hair',), ('groom',)), panel('wear', 'Wardrobe', ('wear',), fields=('garment', 'fabric')),
                    panel('act', 'Performance', ('direct', 'bake'), ('performance',), ('line', 'seconds', 'emotion')), panel('out', 'Export and checks', ('inspect', 'qc', 'export'))])
    for c in CLASSES: bpy.utils.register_class(c)
    bpy.types.Scene.rossa_character = bpy.props.PointerProperty(type=kind)


def unregister():
    if hasattr(bpy.types.Scene, 'rossa_character'): del bpy.types.Scene.rossa_character
    while CLASSES: bpy.utils.unregister_class(CLASSES.pop())
