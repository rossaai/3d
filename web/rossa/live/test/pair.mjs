/* SPDX-License-Identifier: GPL-2.0-or-later */
// A core and a person's Blender, both real and both without a window, work on one file at random and at once.
// Afterwards the host's document, the core's Blender and the person's must hold the same.
//   node pair.mjs <release>/core <file.blend> [rounds] [seed]
import { readFileSync } from "node:fs";
import path from "node:path";
import { pathToFileURL } from "node:url";
import { gunzipSync, gzipSync } from "node:zlib";

const [folder, file, rounds = "20", seed = "7"] = process.argv.slice(2);
const load = (name) => import(pathToFileURL(path.join(path.resolve(folder), name)).href);
const { LiveCore, initSync, prewarm } = await load("core.js");
const { Engine } = await load("engine.mjs");
const { Panel } = await load("panel.mjs");
const { blocksOf, same } = await load("blend.mjs");
const { framesOf, Joiner } = await load("wire.mjs");
const { build } = JSON.parse(readFileSync(path.join(folder, "build.json"), "utf8"));
const module = await WebAssembly.compile(readFileSync(path.join(folder, "core_bg.wasm")));

const clock = performance.now();
const since = () => Math.round(performance.now() - clock);
initSync({ module });
await prewarm();
console.log("core ready", since(), "ms");
const core = await LiveCore.open(new Uint8Array(readFileSync(file)), path.basename(file), "t");
console.log("opened", since(), "ms;", core.document.size, "datablocks");

export const person = async (name) => {
  const seat = core.connect();
  const joiner = new Joiner();
  const notes = [];
  const opened = Promise.withResolvers();
  const panel = new Panel({
    token: "t",
    build,
    name,
    io: {
      send: (body) => {
        for (const frame of framesOf(new Uint8Array(gzipSync(body)), true)) core.receive(seat, frame);
      },
      open: (bytes) => opened.resolve(bytes),
      told: (note) => notes.push(note),
      refused: (reason) => opened.reject(new Error(reason)),
      conflict: () => {},
      peers: () => {},
      took: (keys, gone, ms) => process.env.TIMES && console.log(`  ${name} took ${keys.length + gone.length} in ${ms} ms`, keys.slice(0, 6).join(" ")),
    },
  });
  const me = { name, seat, panel, notes, joiner, engine: new Engine(module) };
  me.hear = (frame) => {
    const whole = joiner.add(frame);
    if (whole) panel.replica.receive(whole.gzipped ? new Uint8Array(gunzipSync(whole.body)) : whole.body);
  };
  people.push(me);
  panel.replica.connected();
  deliver();
  const bytes = await opened.promise;
  await me.engine.ready;
  me.engine.side.write("/tmp/rossa/live/open.blend", bytes);
  const { out } = await me.engine.side.ask({ op: "open", path: "/tmp/rossa/live/open.blend", name: "document.web.blend" });
  panel.ready(me.engine.side, out);
  // A script stands in for the person's hands; the page hears of an undo step instead.
  me.run = async (code) => {
    const reply = await me.engine.side.ask({ op: "run", code });
    if (reply.answer.error) throw new Error(reply.answer.error);
    panel.wrote(reply.out);
    deliver();
    return reply.answer;
  };
  return me;
};
const people = [];
const deliver = () => {
  const out = core.take();
  for (let i = 0; i < out.length; i += 2) people.find((each) => each.seat === out[i])?.hear(out[i + 1]);
};
const agent = core.agent("Agent");
const run = async (code) => {
  const answer = JSON.parse(await core.request(agent, "python.run", JSON.stringify({ code })));
  deliver();
  if (answer.error) throw new Error(answer.error);
  return answer;
};
const ana = await person("Ana");
console.log("person ready", since(), "ms");

let state = Number(seed);
const pick = (n) => (state = (state * 1103515245 + 12345) & 0x7fffffff) % n;
const mesh = () => `o=sorted((o for o in bpy.data.objects if o.type=='MESH'),key=lambda o:o.name)[${pick(6)}]`;
const edits = [
  (n) => `${mesh()}\no.location[${pick(3)}]=${n}`,
  (n) => `${mesh()}\no.rotation_euler[${pick(3)}]=${n}/10`,
  (n) => `${mesh()}\no.modifiers.new('M${n}','BEVEL')`,
  () => `${mesh()}\nif o.modifiers: o.modifiers.remove(o.modifiers[0])`,
  () => `${mesh()}\no.data.vertices[${pick(8)}].co.x+=.01\no.data.update()`,
  (n) => `m=bpy.data.materials.new('N${n}')\n${mesh()}\no.data.materials.append(m)`,
  (n) => `m=sorted((m for m in bpy.data.materials),key=lambda m:m.name)[${pick(4)}]\nm.diffuse_color[${pick(3)}]=${n % 10}/10`,
  (n) => `m=next(m for m in sorted(bpy.data.materials,key=lambda m:m.name) if m.node_tree)\nx=m.node_tree.nodes.new('ShaderNodeMix')\nx.location=(${n},${n})`,
  () => `o=bpy.data.objects.new('Same',None)\nbpy.context.scene.collection.objects.link(o)`,
  (n) => `c=bpy.data.collections.new('C${n}')\nbpy.context.scene.collection.children.link(c)\no=bpy.data.objects.new('In${n}',None)\nc.objects.link(o)`,
  () => `e=[o for o in bpy.data.objects if o.name.startswith('Same')]\nif e: bpy.data.objects.remove(e[0])`,
  (n) => `bpy.context.scene.render.resolution_x=${1000 + n}`,
  (n) => `${mesh()}\no.vertex_groups.new(name='G${n}')`,
];
const settled = async () => {
  for (let i = 0; i < 6000; i++) {
    deliver();
    if (ana.panel.replica.pending === 0 && !ana.panel.waiting && !ana.panel.taking) return;
    await ana.panel.settle();
    await new Promise((resolve) => setTimeout(resolve, 10));
  }
  throw new Error(`never settled: ${JSON.stringify({ pending: ana.panel.replica.pending, behind: [...ana.panel.behind] })}`);
};
/** What a Blender writes of the document, told apart from the host's in words. */
const unlike = (mine) => [...core.document.keys()].filter((key) => !mine.has(key)).concat([...mine].filter(([key, entry]) => !core.document.has(key) || !same(core.document.get(key).bytes, entry.bytes)).map(([key]) => key));
/** Where a Blender's bytes are not the document's, by field. */
const fieldsApart = (keys) => {
  const out = {};
  for (const key of keys) {
    const mine = core.follower.written.get(key) ?? ana.panel.follower.written.get(key);
    const there = core.document.get(key);
    if (!there) continue;
    const [a, b] = [blocksOf(mine), blocksOf(there.bytes)];
    const { format } = core.shell;
    const type = (block) => (block.struct ? format.structs[block.struct].type : "raw");
    if (a.length !== b.length) {
      out[`${key.slice(0, 2)} blocks`] = [a.length, b.length];
      continue;
    }
    a.forEach((block, i) => {
      if (block.length !== b[i].length || block.struct !== b[i].struct) return (out[`${type(block)} against ${type(b[i])}`] = key);
      for (let at = 20; at < block.length; at++) {
        if (mine[block.at + at] === there.bytes[b[i].at + at]) continue;
        const inside = block.struct ? (at - 20) % format.structs[block.struct].size : 0;
        const leaf = block.struct ? format.leaves(block.struct).findLast((each) => each.at <= inside) : { name: "" };
        out[`${type(block)}.${leaf.nested ?? ""}.${leaf.name}`] = key;
      }
    });
  }
  return out;
};
const told = new Map();
const latency = [];
let bad = 0;
for (let round = 0; round < Number(rounds); round++) {
  const n = round * 4 + 1;
  const both = [[], []];
  for (let j = 0; j < 2; j++) for (const list of both) list.push(edits[pick(edits.length)](n * 10 + j + (list === both[0] ? 0 : 5)));
  const began = performance.now();
  const results = await Promise.all([run(both[0].join("\n")), ana.run(both[1].join("\n"))]);
  await settled();
  latency.push(performance.now() - began);
  for (const note of [...(results[0].note ? [results[0].note] : []), ...ana.notes.splice(0)]) {
    const kind = note.replace(/^.*? (was|had|changed)/, "$1").replace(/so this one is .*/, "so this one got another name");
    told.set(kind, (told.get(kind) ?? 0) + 1);
  }
  if (round % 5 === 4 || round === Number(rounds) - 1) {
    await core.request(agent, "document.inspect", "{}");
    if (core.digest() !== ana.panel.replica.digest()) console.log("round", round, "the replica differs from the host"), bad++;
    const counts = "[len(bpy.data.objects),len(bpy.data.materials),len(bpy.data.collections),sum(len(o.modifiers) for o in bpy.data.objects),sum(len(m.node_tree.nodes) for m in bpy.data.materials if m.node_tree),sum(len(m.materials) for m in bpy.data.meshes),sum(len(o.vertex_groups) for o in bpy.data.objects),[round(v,3) for o in sorted(bpy.data.objects,key=lambda o:o.name) for v in (*o.location,*o.rotation_euler)]]";
    const [a, b] = [JSON.stringify((await run(counts)).result), JSON.stringify((await ana.run(counts)).result)];
    if (a !== b) console.log("round", round, "\n core  ", a.slice(0, 200), "\n person", b.slice(0, 200)), bad++;
    const odd = [...new Set([...core.follower.written.keys(), ...ana.panel.follower.written.keys()])];
    if (process.env.ODD && odd.length) console.log("round", round, "written otherwise:", odd.slice(0, 8).join(" "), odd.length, JSON.stringify(fieldsApart(odd)));
  }
}
latency.sort((a, b) => a - b);
console.log(`${rounds} rounds, ${Number(rounds) * 4} edits; checks that failed: ${bad}; a round p50 ${Math.round(latency[latency.length >> 1])} ms; objects`, (await run("len(bpy.data.objects)")).result, "told", Object.fromEntries(told));
const again = LiveCore.restore(core.state(), path.basename(file), "t");
console.log("restored the same:", again.digest() === core.digest(), "saved", core.save().length, "bytes");
process.exit(bad === 0 ? 0 : 1);
