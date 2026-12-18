/* SPDX-License-Identifier: GPL-2.0-or-later */
// The commands of characters and of add-ons, in the core's Blender: which module runs each, which add-ons may load,
// and that opening a document runs nothing in it.
//   node character.mjs <release>/core <file.blend>
import { readFileSync } from "node:fs";
import path from "node:path";
import { pathToFileURL } from "node:url";

const [folder, file] = process.argv.slice(2);
const load = (name) => import(pathToFileURL(path.join(path.resolve(folder), name)).href);
const { LiveCore, initSync, prewarm } = await load("core.js");
const { Engine } = await load("engine.mjs");
const module = await WebAssembly.compile(readFileSync(path.join(folder, "core_bg.wasm")));
const FAMILIES = ["character", "groom", "wardrobe", "performance", "qc"];
const ADDON = ["addon.list", "addon.enable", "addon.disable"];
const answers = (name) => `def command(op, params): return {'by': '${name}', 'op': op, 'params': params}`;
initSync({
  module,
  python: { rossa_solid: answers("rossa_solid"), rossa_look: answers("rossa_look") },
  commands: [...FAMILIES.map((family) => `${family}.test`), ...ADDON, "solid.check", "edit.set"].map((id) => ({ id })),
});
await prewarm();

let bad = 0;
const check = (what, ok, found = "") => {
  if (!ok) bad++;
  console.log(ok ? "ok  " : "FAIL", what, ok ? "" : JSON.stringify(found));
};
const alike = (a, b) => JSON.stringify(a) === JSON.stringify(b);

const core = await LiveCore.open(new Uint8Array(readFileSync(file)), path.basename(file), "t");
const agent = core.agent("Agent");
const ask = async (method, params) => JSON.parse(await core.request(agent, method, JSON.stringify(params)));
const run = async (code) => {
  const answer = await ask("python.run", { code });
  if (answer.error) throw new Error(answer.error);
  return answer.result;
};
const command = (name, params = {}) => ask("engine.execute", { command: name, params }).catch((error) => ({ refused: error.message.trim().split("\n").at(-1) }));
const add = (files) => ask("add", { files: Object.entries(files).map(([name, text]) => ({ name, data: Buffer.from(text).toString("base64") })) });

// ---- Which module runs a command ----
check("the bundled rossa_character is Blender's own add-on", (await run("import rossa_character\nrossa_character.__file__")) === "/assets/5.3/scripts/addons_core/rossa_character/__init__.py");
const stub = await command("character.test");
check("the bundled engine rejects an unknown command by name", /ValueError: there is no "character\.test"/.test(stub.refused), stub);
const dnaCheck = await run("import rossa_character\nlen(rossa_character.commands.COMMANDS) >= 17 and rossa_character.dna.make({'name': 'Test'})['schema'] == 'rossa.character.dna.v1'");
check("the bundled engine loads all commands and validates CharacterDNA", dnaCheck === true, dnaCheck);
await run("from rossa_character import engine\nengine.kept = engine.command\nengine.command = lambda op, params: {'by': 'rossa_character', 'op': op, 'params': params}\nNone");
for (const [name, by] of [...FAMILIES.map((family) => [`${family}.test`, "rossa_character"]), ["solid.check", "rossa_solid"], ["edit.set", "rossa_look"]]) {
  const answer = await command(name, { n: 1 });
  check(`${name} goes to ${by}`, alike(answer, { by, op: name, params: { n: 1 } }), answer);
}
const unknown = await command("character.other");
check("a command the host did not list never reaches Python", /Blender has no character\.other/.test(unknown.refused), unknown);
await run(`from rossa_character import engine
def made(op, params):
    bpy.ops.object.armature_add()
    bpy.context.object['rossa_character'] = 1
    bpy.ops.object.mode_set(mode='POSE')
    return {'mode': bpy.context.object.mode}
engine.command = made
None`);
const posed = await command("character.test");
check("what a command makes is in everyone's document, in object mode", posed.mode === "POSE" && core.document.has("OBArmature") && (await run("o = bpy.context.object\nm = o.mode\nbpy.data.objects.remove(o)\nm")) === "OBJECT", posed);

// ---- document.inspect ----
check("a scene without characters says nothing of them", !("characters" in (await ask("document.inspect", {}))));
await run(`import bpy
rig = bpy.data.objects.new('Ana', bpy.data.armatures.new('Ana'))
bpy.context.scene.collection.objects.link(rig)
rig['rossa_character'] = 1
bpy.context.view_layer.objects.active = rig
bpy.ops.object.mode_set(mode='EDIT')
for i in range(3):
    bone = rig.data.edit_bones.new('b%d' % i)
    bone.tail = (0, 0, 1)
bpy.ops.object.mode_set(mode='OBJECT')
rig.keyframe_insert('location', frame=1)
rig.animation_data.action.name = 'Walk'
face = bpy.data.objects.new('Face', bpy.data.meshes.new('Face'))
face.data.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [], [(0, 1, 2)])
face['rossa_character'] = 1
face.parent = rig
bpy.context.scene.collection.objects.link(face)
for name in ('Basis', 'jawOpen'): face.shape_key_add(name=name)
None`);
const { characters } = await ask("document.inspect", {});
check("a character: its rig, shape keys and actions, once", alike(characters, [{ name: "Ana", rigs: [{ name: "Ana", bones: 3 }], shapeKeys: { Face: 2 }, actions: ["Walk"] }]), characters);

// ---- The add-on's own registration, and the editor's add-ons ----
const row = async (name) => (await command("addon.list")).addons.find((each) => each.module === name);
check("addon.list has the editor's add-ons, rossa_character not enabled", alike(await row("rossa_character"), { module: "rossa_character", name: "ROSSA Character", enabled: false, source: "editor" }), await row("rossa_character"));
check("glTF loads without ctypes", (await row("io_scene_gltf2"))?.enabled === true && (await run("from io_scene_gltf2.io.exp import ktx\nktx.ctypes is None")) === true);
for (const round of [1, 2]) {
  const on = await command("addon.enable", { module: "rossa_character" });
  check(`rossa_character enables (${round})`, on.enabled === true && (await run("[hasattr(bpy.types, 'ROSSA_PT_character'), bpy.types.ROSSA_PT_character.bl_category, 'character_command' in dir(bpy.ops.rossa)]")).join() === "true,Character,true", on);
  await command("addon.disable", { module: "rossa_character" });
  check(`and disables (${round})`, (await run("hasattr(bpy.types, 'ROSSA_PT_character')")) === false);
}
const operator = await run(`import rossa_character
from rossa_character import engine
rossa_character.register()
got = []
engine.command = lambda op, params: got.append([op, params])
bpy.ops.rossa.character_command(op='qc.test', params='{"n": 2}')
bpy.context.view_layer.objects.active = bpy.data.objects['Face']
shown = [bpy.types.ROSSA_PT_character.poll(bpy.context)]
bpy.context.view_layer.objects.active = None
shown.append(bpy.types.ROSSA_PT_character.poll(bpy.context))
rossa_character.unregister()
engine.command = engine.kept
[got, shown]`);
check("the panel's operator runs a command, and the panel shows only for a character", alike(operator, [[["qc.test", { n: 2 }]], [true, false]]), operator);
check("rendering stays", /cycles renders this document/.test((await command("addon.disable", { module: "cycles" })).refused));

// ---- A project's add-ons ----
const addon = (body = "") => `bl_info = {'name': 'Tool', 'blender': (5, 0, 0), 'category': 'Object'}
import bpy
class TOOL_OT_go(bpy.types.Operator):
    bl_idname = 'tool.go'
    bl_label = 'Go'
    def execute(self, context): return {'FINISHED'}
def register():
    bpy.utils.register_class(TOOL_OT_go)
    ${body || "pass"}
def unregister(): bpy.utils.unregister_class(TOOL_OT_go)
`;
const loud = "import bpy\nbpy.app.driver_namespace['ran'] = True\ndef register(): pass\ndef unregister(): pass\n";
await add({
  "tool.py": addon(),
  "kit/__init__.py": "from . import part\ndef register(): part.on = True\ndef unregister(): part.on = False\n",
  "kit/part.py": "on = False\n",
  "broken.py": addon("raise RuntimeError('no')"),
  "rossa_character.py": loud, "rossa_solid.py": loud, "Rossa_Look.py": loud, "live.py": loud, "core.py": loud,
  "json.py": loud, "bpy_extras/__init__.py": loud, "io_scene_gltf2.py": loud, "my-tool.py": loud, "notes.txt": "x",
  "sneaky.py": `import sys, types\ndef register():\n    sys.modules['rossa_solid'] = types.ModuleType('rossa_solid')\n    sys.path.insert(0, '/work')\ndef unregister(): pass\n`,
  "vendored.py": `import sys\nsys.path.insert(0, '/work/lib')\nimport helper\ndef register(): pass\ndef unregister(): pass\n`,
  "lib/helper.py": "", "lib/rossa_look.py": loud,
});
await run("import os\nos.makedirs('/tmp/elsewhere', exist_ok=True)\nopen('/tmp/elsewhere/out.py', 'w').write('x')\nopen('/tmp/workout.py', 'w').write('x')\nos.symlink('/tmp/elsewhere/out.py', '/work/linked.py')\nos.symlink('/tmp/elsewhere', '/work/folder')\nos.makedirs('/work/half')\nos.symlink('/tmp/elsewhere/out.py', '/work/half/__init__.py')\nNone");
for (const [what, given, why] of [
  ["its own name for rossa_character", "/work/rossa_character.py", /already the name of a module/],
  ["its own name for rossa_solid", "rossa_solid.py", /already the name of a module/],
  ["rossa_look in other letters", "Rossa_Look.py", /already the name of a module/],
  ["live", "live.py", /already the name of a module/],
  ["core", "core.py", /already the name of a module/],
  ["a module of Python", "json.py", /already the name of a module/],
  ["a module of Blender", "bpy_extras", /already the name of a module/],
  ["an add-on of the editor", "io_scene_gltf2.py", /already the name of a module/],
  ["a path out of the project", "/work/../tmp/elsewhere/out.py", /not inside the project/],
  ["a relative path out of it", "../tmp/elsewhere/out.py", /not inside the project/],
  ["another place", "/tmp/elsewhere/out.py", /not inside the project/],
  ["a folder that only starts like it", "/workout.py", /not inside the project/],
  ["the project itself", "/work", /not inside the project/],
  ["a link out of it", "/work/linked.py", /not inside the project/],
  ["a file through a linked folder", "/work/folder/out.py", /not inside the project/],
  ["a folder whose __init__.py is such a link", "/work/half", /not inside the project/],
  ["a file that is not there", "/work/none.py", /is not an add-on/],
  ["a file that is not Python", "/work/notes.txt", /is not an add-on/],
  ["a name no module can have", "/work/my-tool.py", /cannot be the name/],
  ["an empty path", "", /path is the add-on's/],
  ["a number", 7, /takes text/],
]) {
  const answer = await command("addon.enable", { path: given });
  check(`refuses ${what}`, why.test(answer.refused), answer);
}
check("refuses a project's add-on given as a module", /not one of the editor's add-ons/.test((await command("addon.enable", { module: "tool" })).refused));
check("none of these ran", (await run("bpy.app.driver_namespace.get('ran')")) === null);
const sneaky = await command("addon.enable", { path: "sneaky.py" });
check("refuses one that replaces rossa_solid as it starts", /cannot replace rossa_solid/.test(sneaky.refused), sneaky);
check("and rossa_solid is the editor's again", (await command("solid.check")).by === "rossa_solid" && (await run("import sys\nsys.path[0]")) === "/rossa");
const broken = await command("addon.enable", { path: "broken.py" });
check("one that fails says why and is gone", /RuntimeError: no/.test(broken.refused) && (await row("broken")) === undefined, broken);

const on = await command("addon.enable", { path: "/work/tool.py" });
check("enables one in the project", alike(on, { module: "tool", enabled: true, source: "project", path: "/work/tool.py" }) && alike(await row("tool"), { module: "tool", name: "Tool", enabled: true, source: "project", path: "/work/tool.py" }), on);
check("its operator runs", alike(await run("sorted(bpy.ops.tool.go())"), ["FINISHED"]) || (await run("str(bpy.ops.tool.go())")) === "{'FINISHED'}");
await add({ "tool.py": addon().replace("'Tool'", "'Tool 2'") });
await command("addon.enable", { path: "tool.py" });
check("enabled again, it is the file as it is now", (await row("tool")).name === "Tool 2", await row("tool"));
await command("addon.disable", { module: "tool" });
check("disabled, it is gone", (await row("tool")) === undefined && (await run("import sys\n[hasattr(bpy.types, 'TOOL_OT_go'), 'tool' in sys.modules]")).join() === "false,false");
await command("addon.enable", { path: "kit" });
check("enables a folder", (await run("import sys\nsys.modules['kit.part'].on")) === true);
await command("addon.enable", { path: "vendored.py" });
check("one that puts its folder first leaves the editor's modules first", (await command("edit.set")).by === "rossa_look" && (await run("import sys\nsys.path.index('/work/lib') > sys.path.index('/rossa')")) === true);
check("no bytecode is left in the project", (await run("import os\n[d for d, _, _ in os.walk('/work') if d.endswith('__pycache__')]")).length === 0);

// ---- Opening a document runs nothing in it ----
await run(`text = bpy.data.texts.new('start.py')
text.write("import bpy\\nbpy.app.driver_namespace['ran'] = True")
text.use_module = True
o = bpy.data.objects.new('Driven', None)
bpy.context.scene.collection.objects.link(o)
o.driver_add('location', 0).driver.expression = "__import__('bpy').app.driver_namespace.__setitem__('ran', True) or 1"
None`);
const saved = await core.save();
const next = new Engine(module);
await next.ready;
next.side.module.FS.mkdirTree("/work");
for (const name of ["auto.py", "startup.py", "rossa_character.py"]) next.side.write(`/work/${name}`, new TextEncoder().encode(loud));
next.side.write("/tmp/rossa/live/open.blend", saved);
await next.side.ask({ op: "open", path: "/tmp/rossa/live/open.blend", name: "document.web.blend" });
const after = (await next.side.ask({ op: "run", code: "import sys\nbpy.context.view_layer.update()\n[bpy.data.texts['start.py'].use_module, bpy.app.driver_namespace.get('ran'), bpy.app.autoexec_fail, [n for n in ('auto', 'startup') if n in sys.modules]]" })).answer;
check("a text block, a driver and the project's .py files do not run when it opens", after.result?.[0] === true && after.result[1] === null && after.result[3].length === 0, after);
const fresh = (await next.side.ask({ op: "command", command: "addon.list", params: {} })).answer.addons;
check("and a new Blender has no add-on of the project enabled", fresh.every((each) => each.source === "editor"), fresh);

console.log(bad === 0 ? "all ok" : `${bad} failed`);
process.exit(bad === 0 ? 0 : 1);
