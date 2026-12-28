/* SPDX-License-Identifier: GPL-2.0-or-later */
// Quick Fur, Quick Hair Motion and Quick Cloth, in the core's Blender. They load Blender's node tools
// (datafiles/assets/nodes), which a release can lack without any build step failing.
//   node quick-physics.mjs <release>/core
import { readFileSync } from "node:fs";
import path from "node:path";
import { pathToFileURL } from "node:url";

const folder = path.resolve(process.argv[2] ?? ".");
const { Engine } = await import(pathToFileURL(path.join(folder, "engine.mjs")).href);
const engine = new Engine(await WebAssembly.compile(readFileSync(path.join(folder, "core_bg.wasm"))));
await engine.ready;
const { answer } = await engine.side.ask({
  op: "run",
  code: `import numpy as np
for o in list(bpy.data.objects): bpy.data.objects.remove(o)
scene = bpy.context.scene
def points(o):
    geometry = o.evaluated_get(bpy.context.evaluated_depsgraph_get()).evaluated_geometry()
    data = (geometry.curves or geometry.mesh).attributes['position'].data
    at = np.empty(len(data) * 3, np.float32)
    data.foreach_get('vector', at)
    return at.reshape(-1, 3)
def play(o, frames):
    scene.frame_set(1)
    before = points(o)
    for frame in range(2, frames + 1): scene.frame_set(frame)
    return before, points(o)
def select(*objects):
    bpy.ops.object.select_all(action='DESELECT')
    for o in objects: o.select_set(True)
    bpy.context.view_layer.objects.active = objects[0]
got = {}
bpy.ops.mesh.primitive_uv_sphere_add(radius=.5)
body = bpy.context.object
bpy.ops.object.quick_fur(density='LOW', length=.3)
hair = next(o for o in bpy.data.objects if o.type == 'CURVES')
before, after = play(hair, 12)
got['stillFur'] = round(float(np.abs(after - before).max()), 4)
select(body)
bpy.ops.object.quick_hair_motion()
order = [m.node_group.name for m in hair.modifiers]
got['guidesFirst'] = order.index('Hair Dynamics') < order.index('Interpolate Hair Curves')
before, after = play(hair, 12)
got['furFalls'] = round(float((after - before)[:, 2].mean()), 3)
for o in (body, hair): bpy.data.objects.remove(o)
bpy.ops.mesh.primitive_uv_sphere_add(radius=.3, location=(0, 0, -.35))
ball = bpy.context.object
bpy.ops.mesh.primitive_grid_add(x_subdivisions=30, y_subdivisions=30, size=1)
sheet = bpy.context.object
select(sheet, ball)
bpy.ops.object.quick_cloth()
bpy.ops.object.quick_cloth()
got['once'] = [len(sheet.modifiers), len(ball.modifiers)]
_, after = play(sheet, 40)
got['clothLow'] = round(float(after[:, 2].min()), 2)
got['clothToBall'] = round(float(np.linalg.norm(after - np.array([0, 0, -.35]), axis=1).min()), 2)
got`,
});
if (answer.error) throw new Error(answer.error);
const got = answer.result;
console.log(JSON.stringify(got));
const bad = [];
if (got.stillFur !== 0) bad.push("stillFur");
if (!got.guidesFirst) bad.push("guidesFirst");
if (!(got.furFalls < -0.03)) bad.push("furFalls");
if (JSON.stringify(got.once) !== "[1,1]") bad.push("once");
// The sheet hangs down around the ball of 0.3 m and does not pass through it.
if (!(got.clothLow < -0.4)) bad.push("clothLow");
if (!(got.clothToBall >= 0.29)) bad.push("clothToBall");
console.log(bad.length === 0 ? "all ok" : `FAIL ${bad.join(", ")}`);
process.exit(bad.length === 0 ? 0 : 1);
