/* SPDX-License-Identifier: GPL-2.0-or-later */
// The Boolean modifier's Manifold solver, in the core's Blender, on faces that share a plane: the float solver leaves
// open edges there. Without Manifold in the build (web/scripts/build_manifold.sh) the modifier runs as float and no
// build step fails, so a release is checked here.
//   node boolean.mjs <release>/core
import { readFileSync } from "node:fs";
import path from "node:path";
import { pathToFileURL } from "node:url";

const folder = path.resolve(process.argv[2] ?? ".");
const { Engine } = await import(pathToFileURL(path.join(folder, "engine.mjs")).href);
const engine = new Engine(await WebAssembly.compile(readFileSync(path.join(folder, "core_bg.wasm"))));
await engine.ready;
const { answer } = await engine.side.ask({
  op: "run",
  code: `import bmesh
for o in list(bpy.data.objects): bpy.data.objects.remove(o)
def solid(operation, *parts):
    made = []
    for at, size in parts:
        bpy.ops.mesh.primitive_cube_add(size=1, location=at)
        o = bpy.context.object
        o.scale = size
        bpy.ops.object.transform_apply(location=False, rotation=False)
        made.append(o)
    for o in made[1:]:
        m = made[0].modifiers.new('B', 'BOOLEAN')
        m.object, m.operation, m.solver = o, operation, 'MANIFOLD'
    bm = bmesh.new()
    bm.from_mesh(made[0].evaluated_get(bpy.context.evaluated_depsgraph_get()).data)
    volume, open_edges = round(bm.calc_volume(), 3), sum(len(e.link_faces) != 2 for e in bm.edges)
    bm.free()
    for o in made: bpy.data.objects.remove(o)
    return [volume, open_edges]
got = {
    'claws': solid('UNION', ((0, 0, 0), (2, 2, 1)), ((1.2, 0, 0), (1, .4, 1)), ((-1.2, 0, 0), (1, .4, 1)), ((0, 1.2, 0), (.4, 1, 1)), ((0, -1.2, 0), (.4, 1, 1))),
    'hole': solid('DIFFERENCE', ((0, 0, 0), (2, 2, 1)), ((0, 0, 0), (1, 1, 1))),
    'sideBySide': solid('UNION', ((0, 0, 0), (1, 1, 1)), ((1, 0, 0), (1, 1, 1))),
}
got`,
});
if (answer.error) throw new Error(answer.error);
const got = answer.result;
console.log(JSON.stringify(got));
// Volume and open edges. Float gives 5.333, 2.667 and 2.167, all open.
const want = { claws: [5.12, 0], hole: [3, 0], sideBySide: [2, 0] };
const bad = Object.keys(want).filter((key) => JSON.stringify(got[key]) !== JSON.stringify(want[key]));
console.log(bad.length === 0 ? "all ok" : `FAIL ${bad.join(", ")}`);
process.exit(bad.length === 0 ? 0 : 1);
