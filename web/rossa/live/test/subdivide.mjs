/* SPDX-License-Identifier: GPL-2.0-or-later */
// Subdivision Surface, Multires and Cycles' adaptive subdivision, in the core's Blender. Without OpenSubdiv in the
// build (web/scripts/build_opensubdiv.sh) they do nothing and no build step fails, so a release is checked here.
//   node subdivide.mjs <release>/core
import { readFileSync } from "node:fs";
import path from "node:path";
import { pathToFileURL } from "node:url";

const folder = path.resolve(process.argv[2] ?? ".");
const { Engine } = await import(pathToFileURL(path.join(folder, "engine.mjs")).href);
const engine = new Engine(await WebAssembly.compile(readFileSync(path.join(folder, "core_bg.wasm"))));
await engine.ready;
const { answer } = await engine.side.ask({
  op: "run",
  code: `import time, numpy as np
bpy.ops.wm.read_homefile(use_empty=True, use_factory_startup=True)
sc = bpy.context.scene
def evaluated(o):
    bpy.context.view_layer.update()
    ev = o.evaluated_get(bpy.context.evaluated_depsgraph_get())
    me = ev.to_mesh()
    at = np.empty(len(me.vertices) * 3, np.float32)
    me.vertices.foreach_get('co', at)
    ev.to_mesh_clear()
    return at.reshape(-1, 3)
got = {'version': '.'.join(map(str, bpy.app.opensubdiv.version or ()))}
bpy.ops.mesh.primitive_cube_add(size=2)
cube = bpy.context.object
m = cube.modifiers.new('S', 'SUBSURF')
m.levels = 2
at = evaluated(cube)
# The corner of a cube of 2 m goes to (0.5, 0.5, 0.5) on the Catmull-Clark limit surface.
got['subsurf'] = [len(at), round(float(np.abs(np.abs(at) - 0.5).max(axis=1).min()), 4)]
m.subdivision_type = 'SIMPLE'
got['simple'] = round(float(np.abs(evaluated(cube)).max(axis=1).min()), 4)
cube.modifiers.clear()
m = cube.modifiers.new('M', 'MULTIRES')
for _ in range(2): bpy.ops.object.multires_subdivide(modifier='M', mode='CATMULL_CLARK')
got['multires'] = [m.total_levels, len(evaluated(cube))]
cube.modifiers.clear()
m = cube.modifiers.new('S', 'SUBSURF')
m.levels, m.use_adaptive_subdivision = 0, True
sc.camera = bpy.data.objects.new('C', bpy.data.cameras.new('C'))
sc.collection.objects.link(sc.camera)
sc.camera.location = (0, 0, 8)
sc.render.engine, sc.cycles.samples = 'CYCLES', 1
sc.render.resolution_x = sc.render.resolution_y = 64
sc.render.film_transparent = True
def covered():
    sc.render.filepath = '/tmp/rossa/rendered/s.png'
    bpy.ops.render.render(write_still=True)
    image = bpy.data.images.load(sc.render.filepath, check_existing=False)
    return float(np.array(image.pixels[:]).reshape(-1, 4)[:, 3].mean())
round_one = covered()
cube.modifiers.clear()
got['adaptive'] = round(round_one / covered(), 2)
bpy.ops.mesh.primitive_grid_add(x_subdivisions=100, y_subdivisions=100)
grid = bpy.context.object
grid.modifiers.new('S', 'SUBSURF').levels = 2
began = time.perf_counter()
got['grid'] = len(evaluated(grid))
got['gridMs'] = round((time.perf_counter() - began) * 1000)
got`,
});
if (answer.error) throw new Error(answer.error);
const got = answer.result;
console.log(JSON.stringify(got));
const want = { subsurf: [98, 0], simple: 1, multires: [2, 98], grid: 401 * 401 };
const bad = Object.keys(want).filter((key) => JSON.stringify(got[key]) !== JSON.stringify(want[key]));
// A sphere-like shape covers less of the picture than the cube it came from.
if (!(got.adaptive > 0.3 && got.adaptive < 0.8)) bad.push("adaptive");
console.log(bad.length === 0 ? "all ok" : `FAIL ${bad.join(", ")}`);
process.exit(bad.length === 0 ? 0 : 1);
