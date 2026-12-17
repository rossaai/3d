/* SPDX-License-Identifier: GPL-2.0-or-later */
// A viewer (view.mjs) watching while an agent moves, recolours and reshapes: how many bytes and how long each takes
// to reach it. `node --preserve-symlinks test/view.mjs <release>/core file.blend [rounds]`
import { readFileSync } from "node:fs";
import path from "node:path";
import { pathToFileURL } from "node:url";
import { gunzipSync } from "node:zlib";

const [folder, file, rounds = "10"] = process.argv.slice(2);
const load = (name) => import(pathToFileURL(path.join(path.resolve(folder), name)).href);
const { LiveCore, initSync, prewarm } = await load("core.js");
const { framesOf, Joiner, pack, unpack } = await load("wire.mjs");

const clock = performance.now();
const since = () => Math.round(performance.now() - clock);
initSync({ module: await WebAssembly.compile(readFileSync(path.join(folder, "core_bg.wasm"))) });
await prewarm();
console.log("core ready", since(), "ms");
const core = await LiveCore.open(new Uint8Array(readFileSync(file)), path.basename(file), "t");
console.log("opened", since(), "ms;", core.document.size, "datablocks");

// What the host does: hand each seat its frames whenever the core has some.
const seats = new Map();
const pump = () => {
  const out = core.take();
  for (let i = 0; i < out.length; i += 2) seats.get(out[i])?.(out[i + 1]);
};
globalThis.rossaWake = () => setTimeout(pump, 0);

const viewer = (name) => {
  const seat = core.connect();
  const joiner = new Joiner();
  const me = { name, seat, bytes: 0, views: [], waits: [] };
  seats.set(seat, (frame) => {
    me.bytes += frame.length;
    const whole = joiner.add(frame);
    if (whole === null) return;
    const { head, parts } = unpack(whole.gzipped ? new Uint8Array(gunzipSync(whole.body)) : whole.body);
    if (head.t !== "view") return;
    const view = { at: performance.now(), head, bytes: me.bytes, shapeBytes: parts.reduce((sum, part) => sum + part.length, 0) };
    me.views.push(view);
    me.bytes = 0;
    me.waits.splice(0).forEach((resolve) => resolve(view));
  });
  for (const frame of framesOf(pack({ t: "hello", token: "t", view: true }), false)) core.receive(seat, frame);
  pump();
  me.next = () => new Promise((resolve) => me.waits.push(resolve));
  return me;
};

const agent = core.agent("Agent");
const run = async (code) => {
  const answer = JSON.parse(await core.request(agent, "python.run", JSON.stringify({ code })));
  pump();
  if (answer?.error) throw new Error(answer.error);
  return answer;
};

const began = performance.now();
const watcher = viewer("Watcher");
const first = await watcher.next();
console.log(
  `first view: ${Math.round(first.at - began)} ms (Blender worked it out in ${first.head.ms} ms), ${first.head.put.length} objects, ` +
    `${first.head.shapes.length} shapes, ${(first.bytes / 1024).toFixed(0)} KB on the wire (${(first.shapeBytes / 1024).toFixed(0)} KB of shapes)`,
);

const target = (await run(
  "import bpy\nobs=[o for o in bpy.context.scene.objects if o.type=='MESH']\nobs.sort(key=lambda o: len(o.data.vertices))\nobs[len(obs)//2].name",
)).result;
console.log("moving", target);
const times = { move: [], colour: [], shape: [] };
const bytes = { move: [], colour: [], shape: [] };
const edits = {
  move: (i) => `bpy.data.objects[${JSON.stringify(target)}].location.x += ${i % 2 ? 0.1 : -0.1}`,
  colour: (i) => `o=bpy.data.objects[${JSON.stringify(target)}]\nm=o.active_material or bpy.data.materials.new('v')\nif not o.material_slots: o.data.materials.append(m)\nm.diffuse_color=(${(i % 10) / 10},0.3,0.2,1)\nn=m.node_tree.nodes.get('Principled BSDF') if m.use_nodes else None\nif n: n.inputs['Base Color'].default_value=(${(i % 10) / 10},0.3,0.2,1)`,
  shape: (i) => `me=bpy.data.objects[${JSON.stringify(target)}].data\nme.vertices[${i}].co.z += 0.05`,
};
for (let i = 0; i < Number(rounds); i++) {
  for (const kind of Object.keys(edits)) {
    const seen = watcher.next();
    const start = performance.now();
    await run(`import bpy\n${edits[kind](i)}`);
    const view = await seen;
    times[kind].push(view.at - start);
    bytes[kind].push(view.bytes);
  }
}
const p = (list, q) => Math.round([...list].sort((a, b) => a - b)[Math.min(list.length - 1, Math.floor(q * list.length))]);
for (const kind of Object.keys(times)) {
  console.log(`${kind}: script to viewer p50 ${p(times[kind], 0.5)} ms, p99 ${p(times[kind], 0.99)} ms; bytes p50 ${p(bytes[kind], 0.5)}`);
}

// A person's moves reach the core's Blender as datablocks, and the viewer from there.
const { LivePanel } = await load("core.js");
const person = new LivePanel(core.link("x"), "Person");
const personSeat = core.connect();
seats.set(personSeat, (frame) => person.receive(frame));
const flush = () => {
  for (const frame of person.take()) core.receive(personSeat, frame);
  pump();
};
flush();
for (let tries = 0; !person.joined(); tries++) {
  if (tries === 200) throw new Error(`the person did not join: ${person.status()}`);
  await new Promise((resolve) => setTimeout(resolve, 5));
  flush();
}
const moved = [];
const movedBytes = [];
for (let i = 0; i < Number(rounds); i++) {
  const seen = watcher.next();
  const start = performance.now();
  person.execute("object.move", JSON.stringify({ name: target, location: [i * 0.01, 0, 0] }));
  // The replica sends on its own turn.
  const carrying = setInterval(flush, 1);
  const view = await seen;
  clearInterval(carrying);
  const node = view.head.put.find((each) => each.n === target);
  // It may hang from a parent, so its place in the world is not its location: it moved, and only it.
  if (!node || view.head.put.length !== 1) throw new Error(`the viewer was sent ${view.head.put.map((each) => each.n)} for a move of ${target}`);
  moved.push(view.at - start);
  movedBytes.push(view.bytes);
  while (person.pending() > 0) {
    await new Promise((resolve) => setTimeout(resolve, 2));
    flush();
  }
}
console.log(`person's move: to viewer p50 ${p(moved, 0.5)} ms, p99 ${p(moved, 0.99)} ms; bytes p50 ${p(movedBytes, 0.5)}`);

const late = performance.now();
const second = viewer("Second");
const joined = await second.next();
console.log(`a second viewer: ${Math.round(joined.at - late)} ms, ${(joined.bytes / 1024).toFixed(0)} KB`);
process.exit(0);
