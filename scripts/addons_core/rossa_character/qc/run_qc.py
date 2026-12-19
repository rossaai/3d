#!/usr/bin/env python3
"""Runs G0 to G7 on a GLB and writes the result as JSON.

    python qc/run_qc.py character.glb --out result.json
    python qc/run_qc.py character.glb --cast cast.json --pictures sheets/
    python qc/run_qc.py --character spec.json --pictures sheets/      # makes the character first, and films it

It needs numpy and Pillow. --no-live leaves the editor alone, and then the gates that need it say they did not run.
Exit code: 0 every gate passed, 1 a gate failed, 2 nothing failed and something was not proven."""
import argparse
import json
import os
import shutil
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from qc import gates, gltf  # noqa: E402

ALL = ['G0', 'G1', 'G2', 'G3', 'G4', 'G5', 'G6', 'G7']


def plain(x): return x.tolist() if hasattr(x, 'tolist') else str(x)


def cast_of(path, g, head):
    """The people to compare: [{name, file, morphs}]. `file` may be left out for the GLB under test."""
    if path is None: return []
    with open(path) as f: rows = json.load(f)
    here, out, seen = os.path.dirname(os.path.abspath(path)), [], {}
    for r in rows['characters'] if isinstance(rows, dict) else rows:
        if r.get('file'):
            p = os.path.join(here, r['file'])
            if p not in seen: seen[p] = gltf.read(p); seen[p].head = gates.Head(seen[p])
            it, h = seen[p], seen[p].head
        else: it, h = g, head
        out.append(gates.person(r['name'], it, h, r.get('morphs')))
    return out


def ffmpeg(frames, path, fps):
    """Makes an MP4 of numbered pictures."""
    tool = shutil.which('ffmpeg')
    if not tool: return None
    folder = os.path.dirname(path)
    for k, f in enumerate(frames): shutil.copy(f, os.path.join(folder, '_f%04d.png' % k))
    done = subprocess.run([tool, '-y', '-loglevel', 'error', '-framerate', str(fps), '-i', os.path.join(folder, '_f%04d.png'), '-pix_fmt', 'yuv420p', '-crf', '20', path], capture_output=True, text=True)
    for k in range(len(frames)): os.unlink(os.path.join(folder, '_f%04d.png' % k))
    if done.returncode: raise RuntimeError('ffmpeg: ' + done.stderr[-400:])
    return path


def sheet(rows, path, across=False):
    """Pictures joined into one, under each other or side by side."""
    from PIL import Image
    made = [Image.open(r).convert('RGB') for r in rows]
    size = (sum(m.width for m in made), made[0].height) if across else (made[0].width, sum(m.height for m in made))
    out, at = Image.new('RGB', size), 0
    for m in made: out.paste(m, (at, 0) if across else (0, at)); at += m.width if across else m.height
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    out.save(path, optimize=True)
    return path


def stills(editor, who, name, pictures, size, samples):
    """G2, one light a call: the editor answers nobody while it renders, and gives a call up after two minutes."""
    from qc.live import judge
    seen, rows = [], []
    for light in gates.LIGHTS:
        r, files = editor.python('from qc import live\nfrom rossa_character import scene\nr, f = live.shots(%s, "/work/", %r, %r, %d, %d)\nanswer(r)' % (who, name, light, size, samples))
        seen.append(r); rows.append(next(at for n, at in files.items() if n.endswith('_row_%s.png' % light)))
    return judge(seen), [sheet(rows, os.path.join(pictures, name + '_G2_sheet.png'))] if pictures else []


def check_file(path, wanted=ALL, reference=None, cast=None, pictures=None, live=True, size=256, samples=16):
    """The whole result for one GLB."""
    g = gltf.read(path)
    out, files, fps = {}, [], None
    try: head, fault = gates.Head(g), None
    except gltf.Fault as e: head, fault = None, str(e)
    seen = None
    if live and head and {'G1', 'G2'} & set(wanted):
        from qc.editor import Editor
        with Editor([path]) as editor:
            seen, _ = editor.python("""from qc import live
live.GUEST = live.Guest(%r)
answer({'fps': live.speed(live.GUEST)})""" % ('/work/' + os.path.basename(path)))
            fps = seen['fps']
            if 'G2' in wanted: seen['G2'], files = stills(editor, 'live.GUEST', os.path.splitext(os.path.basename(path))[0], pictures, size, samples)
    if 'G0' in wanted: out['G0'] = gates.g0(g)
    if 'G1' in wanted: out['G1'] = gates.g1(g, None, fps)
    if 'G2' in wanted: out['G2'] = seen['G2'] if seen and 'G2' in seen else gates.not_run('Stills', fault or 'no editor was used')
    if {'G3', 'G4'} & set(wanted):
        moved, spoke = gates.motion(gates.read_motion(g, head) if head else None, cloth=(g.extras.get('performance') or {}).get('clothMm'))
        if 'G3' in wanted: out['G3'] = moved
        if 'G4' in wanted: out['G4'] = spoke
    if 'G5' in wanted: out['G5'] = gates.g5(g, head, reference) if head else gates.not_run('Likeness', fault)
    if 'G6' in wanted: out['G6'] = gates.g6(g, head) if head else gates.not_run('Stylized appeal', fault)
    if 'G7' in wanted: out['G7'] = gates.g7(cast_of(cast, g, head)) if head else gates.not_run('Anti-clone', fault)
    from qc.live import summary
    return {**summary(path, g, out), 'limits': gates.LIMITS, 'pictures': files}


def check_character(spec, pictures, wanted=ALL, reference=None, base=None, wear=None, size=256, samples=16):
    """Makes a character from a spec in the editor, directs it, exports it, and runs every gate on it there."""
    from qc.editor import KIT, Editor
    from rossa_character import dna
    made = dna.make(spec.get('spec', spec))
    file = base or {'rossa-human-base': os.path.join(KIT, '..', 'human', 'pack-v1', 'rossa_human.glb'), 'rossa-stylized-base': os.path.join(KIT, '..', 'rossa-character', 'pack', 'rossa_stylized.glb')}[made['archetype']]
    wear = wear or []
    with Editor([file] + wear) as editor:
        code = 'from rossa_character import command\nimport os\ncommand("character.fromSpec", {"spec": json.loads(%r)})\n' % json.dumps(spec.get('spec', spec))
        for w in wear: code += 'command(%r, {%r: %r, "name": "garment"})\n' % (('wardrobe.fromGarmentCode', 'pattern') + (os.path.basename(w),) if w.endswith('.json') else ('wardrobe.fitAsset', 'asset', os.path.basename(w)))
        editor.python(code + 'answer("made")')
        editor.python('from rossa_character import command\nanswer(command("performance.bake", json.loads(%r)))' % json.dumps(spec.get('performance', {'duration': 6})))
        seen, files = editor.python('''from rossa_character import scene, commands
r, f = commands._qc().live.run(scene.find(), %r, %r, None, 1024, False)
for p in f: shutil.copy(p, '/work/' + p.split('/')[-1])
answer(r)''' % ([w for w in wanted if w != 'G2'], reference))
        os.makedirs(pictures, exist_ok=True)
        kept = [shutil.copy(at, os.path.join(pictures, name)) for name, at in sorted(files.items()) if name.endswith('.glb')]
        if 'G2' in wanted:
            seen['gates']['G2'], made_ = stills(editor, 'live.Own(scene.find())', made['name'], pictures, size, samples)
            kept += made_
        if {'G3', 'G4'} & set(wanted):
            frames, _ = editor.python('from qc import live\nfrom rossa_character import scene\nanswer(live.filmed(scene.find()))')
            shots = {}
            for k in range(0, len(frames), 10): shots.update(editor.python('from qc import live\nfrom rossa_character import scene\nlive.film(scene.find(), "/work/", %r, %r, %d, 12)\nanswer(1)' % (made['name'], frames[k:k + 10], size))[1])
            rows = [at for name, at in sorted(shots.items()) if '_film_' in name]
            kept.append(sheet(rows[::max(1, len(rows) // 8)][:8], os.path.join(pictures, made['name'] + '_G3G4_strip.png'), True))
            kept.append(ffmpeg(rows, os.path.join(pictures, made['name'] + '_G3G4.mp4'), 10))
    from qc.live import summary
    seen = {**seen, **summary(seen['file'], gltf.read(next(k for k in kept if k.endswith(seen['file']))), dict(sorted(seen['gates'].items())))}
    return {**seen, 'limits': gates.LIMITS, 'pictures': [k for k in kept if k]}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('glb', nargs='?')
    p.add_argument('--character', help='a JSON file with a CharacterDNA spec: the character is made, filmed and checked')
    p.add_argument('--wear', action='append', help='a garment for --character: a GLB or a GarmentCode JSON')
    p.add_argument('--gates', default=','.join(ALL))
    p.add_argument('--reference', help='JSON for G5: {landmarks, skinHex, silhouette}')
    p.add_argument('--cast', help='JSON for G7: [{name, file, morphs}]')
    p.add_argument('--pictures', help='a folder for the contact sheet, the strip and the film')
    p.add_argument('--out', help='where the JSON goes. It is printed either way')
    p.add_argument('--no-live', action='store_true')
    p.add_argument('--size', type=int, default=256)
    p.add_argument('--samples', type=int, default=16)
    a = p.parse_args(argv)
    wanted = [w.strip().upper() for w in a.gates.split(',') if w.strip()]
    if set(wanted) - set(ALL): p.error('gates are ' + ', '.join(ALL))
    if bool(a.glb) == bool(a.character): p.error('give one GLB, or --character')
    reference = None
    if a.reference:
        with open(a.reference) as f: reference = json.load(f)
    if a.character:
        with open(a.character) as f: spec = json.load(f)
        result = check_character(spec, a.pictures or '.', wanted, reference, None, a.wear, a.size, a.samples)
    else: result = check_file(a.glb, wanted, reference, a.cast, a.pictures, not a.no_live, a.size, a.samples)
    text = json.dumps(result, indent=1, default=plain)
    if a.out:
        with open(a.out, 'w') as f: f.write(text + '\n')
    print(text)
    return {'pass': 0, 'fail': 1, 'incomplete': 2}[result['verdict']]


if __name__ == '__main__':
    import signal
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))  # so that a stopped run still closes its editor
    sys.exit(main())
