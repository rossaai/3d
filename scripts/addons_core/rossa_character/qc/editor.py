"""Drives ROSSA's 3D editor from a terminal, in a session of its own that it closes again."""
import base64
import json
import os
import shutil
import subprocess
import time
import zipfile

KIT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def find_root():
    """The folder that holds _loop/tools/editor, above the kit or named by ROSSA_TEN."""
    at = os.environ.get('ROSSA_TEN') or KIT
    while at != os.path.dirname(at):
        if os.path.isfile(os.path.join(at, '_loop', 'tools', 'editor')): return at
        at = os.path.dirname(at)
    return None


def walk(x):
    """Every object inside an answer."""
    if isinstance(x, dict):
        yield x
        for v in x.values(): yield from walk(v)
    elif isinstance(x, list):
        for v in x: yield from walk(v)


def written(out, folder):
    """{name: where it is on this computer} of every file an answer brings. A small file comes inside the answer itself."""
    files = {}
    for d in walk(out):
        if 'name' not in d: continue
        if 'dataPath' in d: files[d['name']] = d['dataPath']
        elif 'dataBase64' in d:
            files[d['name']] = os.path.join(folder, d['name'])
            with open(files[d['name']], 'wb') as f: f.write(base64.b64decode(d['dataBase64']))
    return files


class Editor:
    def __init__(self, files):
        self.root = find_root()
        if self.root is None: raise RuntimeError('_loop/tools/editor was not found above the kit. Set ROSSA_TEN to the folder that holds _loop')
        self.tool = os.path.join(self.root, '_loop', 'tools', 'editor')
        self.env = {**os.environ, 'EDITOR_SESSION': 'rchar-qc-%d' % os.getpid()}
        self.desk = os.path.join(KIT, '_desk_%d' % os.getpid())
        self.files = files

    def __enter__(self):
        os.makedirs(self.desk)
        with open(os.path.join(self.desk, 'desk.obj'), 'w') as f: f.write('v 0 0 0\nv 0.01 0 0\nv 0 0.01 0\nf 1 2 3\n')
        with zipfile.ZipFile(os.path.join(self.desk, 'kit.zip'), 'w', zipfile.ZIP_DEFLATED) as z:
            for package in ('rossa_character', 'qc'):
                for name in sorted(os.listdir(os.path.join(KIT, package))):
                    if name.endswith('.py'): z.write(os.path.join(KIT, package, name), package + '/' + name)
        rel = lambda p: os.path.relpath(os.path.realpath(p), os.path.realpath(self.root))
        try: self.call({'open': rel(os.path.join(self.desk, 'desk.obj')), 'add': [rel(os.path.join(self.desk, 'kit.zip')), rel(os.path.join(KIT, 'rossa_character', 'data', 'human_model.npz'))] + [rel(f) for f in self.files]}, '-w')
        except BaseException: self.__exit__(); raise
        return self

    def __exit__(self, *_):
        subprocess.run([self.tool, 'close'], cwd=self.root, env=self.env, capture_output=True, timeout=60)
        shutil.rmtree(self.desk, ignore_errors=True)
        # The bridge keeps a copy of every file a session made. They are this session's, and nobody needs them twice.
        own = os.path.join(self.root, '_loop', 'tools', 'editor-bridge', 'run', self.env['EDITOR_SESSION'])
        if os.path.isdir(own): shutil.rmtree(own, ignore_errors=True)

    def call(self, request, *flags):
        done = subprocess.run([self.tool, *flags, '-'], input=json.dumps(request), cwd=self.root, env=self.env, capture_output=True, text=True, timeout=600 if flags else 180)  # -w stands in line for a free editor for up to 540 seconds
        try: out = json.loads(done.stdout)
        except ValueError: raise RuntimeError('the editor said: ' + (done.stdout + done.stderr)[-600:])
        if out.get('outputPath'):
            with open(out['outputPath']) as f: out = json.load(f)
        if out.get('error'): raise RuntimeError(str(out['error'].get('message', out['error']) if isinstance(out['error'], dict) else out['error'])[-1500:])
        return out

    def python(self, code, minutes=6):
        """Runs code that ends by writing its answer to /work/answer.json, and gives (answer, files by name)."""
        before = """import json, shutil, sys
if '/tmp/kit' not in sys.path: shutil.unpack_archive('/work/kit.zip', '/tmp/kit'); sys.path.insert(0, '/tmp/kit')
def answer(v): json.dump(v, open('/work/answer.json', 'w'), default=lambda x: x.tolist() if hasattr(x, 'tolist') else str(x))
"""
        out = self.call({'method': 'python.run', 'params': {'code': before + code}})
        files, start, job = written(out, self.desk), time.time(), next((d['job'] for d in walk(out) if isinstance(d.get('job'), int)), None)
        while job is not None and 'answer.json' not in files:
            # A call past 30 seconds goes on as a job, and its files come with the list that says it finished.
            if time.time() - start > minutes * 60: raise RuntimeError('the editor did not finish in %d minutes' % minutes)
            time.sleep(1.5)
            out = self.call({'commands': [{'command': 'jobs.list'}]})
            files.update(written(out, self.desk))
            row = next((d for d in walk(out) if d.get('id') == job and 'finished' in d), None)
            if row is None: raise RuntimeError('the editor lost the job')
            if row['finished']:
                if row.get('error') or (isinstance(row.get('result'), dict) and row['result'].get('error')): raise RuntimeError(str(row.get('error') or row['result']['error'])[-1500:])
                break
        wrong = next((d['error'] for d in walk(out) if d.get('error')), None)
        if wrong: raise RuntimeError(str(wrong)[-1500:])
        if 'answer.json' not in files: raise RuntimeError('the editor gave no answer: ' + json.dumps(out)[-800:])
        with open(files['answer.json']) as f: return json.load(f), files
