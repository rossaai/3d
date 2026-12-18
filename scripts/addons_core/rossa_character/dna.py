"""CharacterDNA: one JSON document that says who a character is. No bpy here, so a server or a test reads it too."""
import copy
import json
import math

SCHEMA = 'rossa.character.dna.v1'
TRACKS = ('photoreal', 'stylized_disney', 'stylized_arcane')
ARCHETYPES = ('rossa-human-base', 'rossa-stylized-base')
CURLS = tuple('%d%s' % (n, c) for n in (1, 2, 3, 4) for c in 'ABC')
IRISES = ('blue', 'grey', 'green', 'hazel', 'light_brown', 'dark_brown')
HAIR = ('none', 'buzz', 'pixie', 'crop', 'bob', 'shoulder', 'long', 'bun', 'afro')
BEARDS = ('none', 'stubble', 'goatee', 'full')
SSS = ('photoreal', 'stylized_soft', 'stylized_painted')
MAKEUP = ('none', 'natural', 'evening')

# Each leaf: (kind, default, rule). A number's rule is (lowest, highest); a word's is the words it may be. None is a
# measurement nobody asked for: the character keeps the one its age, sex and build give it.
NUM, WORD, FLAG, TEXT, ROWS = 'number', 'word', 'flag', 'text', 'rows'
SHAPE = {
    'name': (TEXT, 'Character', None),
    'styleTrack': (WORD, 'photoreal', TRACKS),
    'archetype': (WORD, 'rossa-human-base', ARCHETYPES),
    'measurementsCm': {
        'heightCm': (NUM, None, (60, 220)), 'chestCm': (NUM, None, (45, 150)), 'waistCm': (NUM, None, (40, 150)), 'hipCm': (NUM, None, (45, 160)),
        'shoulderWidthCm': (NUM, None, (18, 55)), 'inseamCm': (NUM, None, (22, 105)), 'headCircumferenceCm': (NUM, None, (40, 66))},
    # In mm where the name says so. The others go from -1 to 1, and 0 is the face the identity seed gives.
    'anthropometricsMm': {
        'philtrumMm': (NUM, None, (6, 22)), 'intercanthalMm': (NUM, None, (20, 42)), 'jawTaper': (NUM, 0, (-1, 1)), 'noseBridgeHeight': (NUM, 0, (-1, 1)),
        'noseTipRoundness': (NUM, 0, (-1, 1)), 'bizygomaticWidth': (NUM, 0, (-1, 1)), 'eyeScale': (NUM, 0, (-1, 1)), 'browArch': (NUM, 0, (-1, 1)),
        'lipFullness': (NUM, 0, (-1, 1)), 'chinProjection': (NUM, 0, (-1, 1))},
    'demographics': {
        'ageYears': (NUM, 30, (1, 85)), 'sexRatio': (NUM, 0, (0, 1)), 'fitzpatrickITA': (NUM, 34, (-60, 70)), 'bodyFat': (NUM, .25, (.05, .5)),
        'muscleTone': (NUM, .5, (0, 1)), 'identitySeed': (NUM, 1, (0, 2 ** 31 - 1))},
    'skin': {
        'melanin': (NUM, None, (0, 1)), 'pheomelanin': (NUM, .1, (0, 1)), 'hemoglobin': (NUM, .5, (0, 1)), 'oilTZone': (NUM, .3, (0, 1)),
        'ageElastosis': (NUM, None, (0, 1)), 'wrinkleStrength': (NUM, .6, (0, 1)), 'stubbleDensity': (NUM, 0, (0, 1)), 'blush': (NUM, .15, (0, 1)),
        'makeup': (WORD, 'none', MAKEUP), 'sssProfile': (WORD, 'photoreal', SSS)},
    'eyes': {
        'irisPreset': (WORD, 'hazel', IRISES), 'pupilMm': (NUM, 3.6, (1.5, 8)), 'limbalDarkening': (NUM, .6, (0, 1)), 'wetMeniscus': (NUM, .7, (0, 1)),
        'caruncleWetness': (NUM, .6, (0, 1)), 'upperLidOcclusion': (NUM, .5, (0, 1))},
    'groom': {
        'style': (WORD, 'shoulder', HAIR), 'curlType': (WORD, '2A', CURLS), 'lengthCm': (NUM, 28, (.2, 90)), 'partLine': (NUM, .3, (-1, 1)),
        'clumpL1': (NUM, .6, (0, 1)), 'clumpL2': (NUM, .4, (0, 1)), 'frizz': (NUM, .15, (0, 1)), 'flyaways': (NUM, .1, (0, 1)), 'babyHairs': (NUM, .4, (0, 1)),
        'melanin': (NUM, .75, (0, 1)), 'pheomelanin': (NUM, .2, (0, 1)), 'greyPct': (NUM, 0, (0, 100)), 'browDensity': (NUM, .7, (0, 1)),
        'lashDensity': (NUM, .7, (0, 1)), 'beardStyle': (WORD, 'none', BEARDS)},
    'wardrobe': (ROWS, [], None),
    'performance': {
        'blinkRatePerMin': (NUM, 17, (2, 45)), 'gazeLeadMs': (NUM, 50, (0, 200)), 'breathingBpm': (NUM, 15, (8, 30)), 'gestureAmp': (NUM, .6, (0, 1.5)),
        'smileAU6Coupling': (FLAG, True, None), 'stickyLipsMoisture': (NUM, .5, (0, 1)), 'bilabialSeal': (FLAG, True, None)},
}
GARMENT = {'id', 'name', 'garmentCode', 'asset', 'fabric', 'color', 'thicknessMm', 'embroidery'}
# Individual Typology Angle of each Fitzpatrick type, the middle of its range (Chardon; Del Bino and Bernerd).
ITA = {'I': 60, 'II': 48, 'III': 34, 'IV': 19, 'V': -10, 'VI': -45}


def default(track='photoreal'):
    made = _defaults(SHAPE)
    made['schema'] = SCHEMA
    made['styleTrack'] = track
    if track != 'photoreal':
        made['archetype'] = 'rossa-stylized-base'
        made['skin']['sssProfile'] = 'stylized_soft' if track == 'stylized_disney' else 'stylized_painted'
    return made


def _defaults(shape):
    return {k: _defaults(v) if isinstance(v, dict) else copy.deepcopy(v[1]) for k, v in shape.items()}


def _leaf(value, rule, path, wrong):
    kind, _, limit = rule
    if value is None:
        if rule[1] is None:
            return None
        wrong.append(path + ' may not be empty')
        return rule[1]
    if kind == NUM:
        if path == 'demographics.fitzpatrickITA' and isinstance(value, str):
            value = ITA.get(value.upper().replace('TYPE', '').strip(), value)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            wrong.append('%s is a number, not %r' % (path, value))
            return rule[1]
        if not limit[0] <= value <= limit[1]:
            wrong.append('%s is from %g to %g, not %g' % (path, *limit, value))
        return value
    if kind == WORD and value not in limit:
        wrong.append('%s is %s, not %r' % (path, ', '.join(limit), value))
    elif kind == FLAG and not isinstance(value, bool):
        wrong.append('%s is true or false' % path)
    elif kind == TEXT and not (isinstance(value, str) and value.strip()):
        wrong.append('%s is a name' % path)
    elif kind == ROWS:
        if not isinstance(value, list) or not all(isinstance(g, dict) for g in value):
            wrong.append(path + ' is a list of garments')
        else:
            for i, g in enumerate(value):
                extra = set(g) - GARMENT
                if extra:
                    wrong.append('%s[%d] takes %s, not %s' % (path, i, ', '.join(sorted(GARMENT)), ', '.join(sorted(extra))))
                if ('garmentCode' in g) == ('asset' in g):
                    wrong.append('%s[%d] has either garmentCode or asset' % (path, i))
    return copy.deepcopy(value)


def _merge(base, spec, shape, path, wrong):
    for key, value in spec.items():
        where = path + key
        if key not in shape:
            wrong.append('%s is not part of a character. Here it takes %s' % (where, ', '.join(shape)))
        elif isinstance(shape[key], dict):
            if isinstance(value, dict):
                _merge(base[key], value, shape[key], where + '.', wrong)
            else:
                wrong.append(where + ' is an object')
        else:
            base[key] = _leaf(value, shape[key], where, wrong)
    return base


def check(spec, base=None):
    """(dna, wrong): the whole document with `spec` laid over it, and every fault in plain words."""
    wrong = []
    if not isinstance(spec, dict):
        return default(), ['a character is an object']
    spec = {k: v for k, v in spec.items() if k != 'schema'}
    made = copy.deepcopy(base) if base else default(spec.get('styleTrack') if spec.get('styleTrack') in TRACKS else 'photoreal')
    _merge(made, spec, SHAPE, '', wrong)
    made['demographics']['identitySeed'] = int(made['demographics']['identitySeed'])
    return made, wrong


def make(spec=None, base=None):
    made, wrong = check(spec or {}, base)
    if wrong:
        raise ValueError('; '.join(wrong))
    return made


def migrate(old):
    """A `.humanoit` or older `.character` file as CharacterDNA, and the fields it could not carry over."""
    if old.get('schema') == SCHEMA:
        return make(old), []
    if isinstance(old.get('dna'), dict):
        return migrate(old['dna'])
    spec, left = {}, []

    def put(group, key, value, scale=1.0):
        rule = SHAPE[group][key]
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            spec.setdefault(group, {})[key] = min(max(value * scale, rule[2][0]), rule[2][1])
    if isinstance(old.get('name'), str) and old['name'].strip():
        spec['name'] = old['name']
    if 'stylized' in str(old.get('basePack') or old.get('base') or old.get('kind') or ''):
        spec.update(styleTrack='stylized_disney')
    body = old.get('body') or {}
    tapes = body.get('measurements') or body.get('tapes') or body.get('targets') or {}
    names = {'height': 'heightCm', 'chest': 'chestCm', 'bust': 'chestCm', 'waist': 'waistCm', 'hip': 'hipCm', 'hips': 'hipCm', 'inseam': 'inseamCm',
             'shoulderWidth': 'shoulderWidthCm', 'head': 'headCircumferenceCm'}
    for key, value in tapes.items():
        value = value.get('target', value.get('value')) if isinstance(value, dict) else value
        if key in names:
            put('measurementsCm', names[key], value)
        elif key == 'masculineFeminine':
            put('demographics', 'sexRatio', value)
        elif key == 'muscularity':
            put('demographics', 'muscleTone', value)
        else:
            left.append('body.' + key)
    eyes = old.get('eyes') or {}
    if eyes.get('iris') in IRISES:
        spec.setdefault('eyes', {})['irisPreset'] = eyes['iris']
    put('eyes', 'pupilMm', eyes.get('pupilMm'))
    skin = old.get('skin') or {}
    put('skin', 'melanin', skin.get('melanin'))
    if isinstance(skin.get('preset'), str) and 'fitzpatrick_' in skin['preset']:
        kind = skin['preset'].split('fitzpatrick_')[1][:1]
        if kind in '123456':
            spec.setdefault('demographics', {})['fitzpatrickITA'] = list(ITA.values())[int(kind) - 1]
    hair = old.get('hair') or {}
    put('groom', 'lengthCm', hair.get('lengthMm'), .1)
    if hair.get('style') in HAIR:
        spec.setdefault('groom', {})['style'] = hair['style']
    known = {'schema', 'schemaVersion', 'version', 'name', 'basePack', 'base', 'kind', 'body', 'eyes', 'skin', 'hair'}
    return make(spec), sorted(left + [k for k in old if k not in known])


def mix(rows):
    """Blends characters by weight. Numbers average, words come from the heaviest, and the seed is a new person's."""
    if len(rows) < 2:
        raise ValueError('character.mix takes 2 characters or more')
    dnas, weights = [make(d) for d, _ in rows], [float(w) for _, w in rows]
    if min(weights) < 0 or sum(weights) <= 0:
        raise ValueError('weights are 0 or more, and one is above 0')
    weights = [w / sum(weights) for w in weights]
    first = dnas[max(range(len(dnas)), key=lambda i: weights[i])]

    def blend(shape, parts, lead):
        out = {}
        for key, rule in shape.items():
            values = [p[key] for p in parts]
            if isinstance(rule, dict):
                out[key] = blend(rule, values, lead[key])
            elif rule[0] == NUM and key != 'identitySeed':
                told = [(v, w) for v, w in zip(values, weights) if v is not None]
                out[key] = sum(v * w for v, w in told) / sum(w for _, w in told) if told and sum(w for _, w in told) else None
            else:
                out[key] = copy.deepcopy(lead[key])
        return out
    made = blend(SHAPE, dnas, first)
    seed = 2166136261
    for d, w in zip(dnas, weights):
        for n in (d['demographics']['identitySeed'], round(w * 1000)):
            seed = ((seed ^ n) * 16777619) & 0x7fffffff
    made['demographics']['identitySeed'] = seed
    return make(made)


def from_photo(fit, base=None, art=False):
    """The result of `character_fit_from_media` as CharacterDNA. `art` pushes the proportions away from the average."""
    data = fit.get('result', fit)
    person = data.get('face') or (data.get('faces') or [None])[0] or data
    shape, body = person.get('shapeParams') or {}, (data.get('body') or {}).get('annyParams') or data.get('annyParams') or {}
    if not shape and not body:
        raise ValueError('this fit has no shapeParams and no annyParams. Run character_fit_from_media on the picture first and pass its result')
    push = 1.8 if art else 1.0
    spec = {'anthropometricsMm': {}, 'demographics': {}, 'skin': {}, 'eyes': {}}
    # Each ratio against the average of the base head, over the span that -1 to 1 covers.
    for ratio, name, mean, span in (('jawWidthRatio', 'jawTaper', .76, -.12), ('faceWidthHeightRatio', 'bizygomaticWidth', .78, .12),
                                    ('lipFullnessRatio', 'lipFullness', .36, .2), ('noseWidthRatio', 'noseTipRoundness', .27, .08)):
        if ratio in shape:
            spec['anthropometricsMm'][name] = round(max(-1, min(1, (shape[ratio] - mean) / span * push)), 3)
    if 'eyeSpacingRatio' in shape:
        spec['anthropometricsMm']['intercanthalMm'] = round(max(20, min(42, 31 * (1 + (shape['eyeSpacingRatio'] - 1) * .5 * push))), 2)
    for key, name, turn in (('gender', 'sexRatio', lambda v: 1 - v), ('muscle', 'muscleTone', lambda v: v), ('weight', 'bodyFat', lambda v: .1 + .3 * v)):
        if key in body:
            spec['demographics'][name] = round(max(0.05 if name == 'bodyFat' else 0, min(1, turn(body[key]))), 3)
    if 'age' in body:  # Anny's age slider: 0 newborn, 1/3 child, 2/3 young adult, 1 old
        a = body['age']
        spec['demographics']['ageYears'] = round(max(1, min(85, a * 24 if a < 1 / 3 else 8 + (a - 1 / 3) * 51 if a < 2 / 3 else 25 + (a - 2 / 3) * 180)), 1)
    tone, iris = person.get('skinTone') or {}, person.get('irisColor') or {}
    if 'hex' in tone:
        r, g, b = (_linear(int(tone['hex'][i:i + 2], 16) / 255) for i in (1, 3, 5))
        spec['demographics']['fitzpatrickITA'] = round(max(-60, min(70, ita(r, g, b))), 1)
    for word in IRISES:
        if word == iris.get('label') or word.split('_')[-1] == iris.get('label'):
            spec['eyes']['irisPreset'] = word
    if art and 'styleTrack' not in (base or {}):
        spec['styleTrack'] = 'stylized_disney'
        spec['archetype'] = 'rossa-stylized-base'
    return make({k: v for k, v in spec.items() if v != {}}, base)


def _linear(v):
    return v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4


def ita(r, g, b):
    """Individual Typology Angle in degrees of a linear sRGB colour (CIELAB, D65)."""
    x, y, z = .4124 * r + .3576 * g + .1805 * b, .2126 * r + .7152 * g + .0722 * b, .0193 * r + .1192 * g + .9505 * b
    f = lambda t: t ** (1 / 3) if t > 216 / 24389 else (24389 / 27 * t + 16) / 116
    light, yellow = 116 * f(y) - 16, 200 * (f(y) - f(z / 1.089))
    return math.degrees(math.atan2(light - 50, yellow))


def dumps(dna):
    return json.dumps(dna, indent=1, ensure_ascii=False)
