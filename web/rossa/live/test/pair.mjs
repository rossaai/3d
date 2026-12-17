/* SPDX-License-Identifier: GPL-2.0-or-later */
// A core and a person's Blender work on one file at random and at once. Afterwards the host's document, the core's
// Blender and the person's must hold the same.
//   node pair.mjs <release>/core <file.blend> [rounds] [seed]
import path from "node:path";

import { agent, ana, blend, core, file, LiveCore, more, run, settled } from "./two.mjs";

const [rounds = "20", seed = "7"] = more;
const { blocksOf } = blend;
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
const log = [];
if (process.env.TRACE) {
  const r = ana.panel.replica;
  const change = r.change.bind(r);
  r.change = (entries, bases, removed) => {
    const same = (k) => k.startsWith("OBSame");
    if (entries.some((e) => same(e.key)) || removed.some(same)) log.push(`ana sends ${entries.map((e) => e.key).filter(same)} removed ${removed.filter(same)}`);
    return change(entries, bases, removed);
  };
  const take = ana.panel.side.take.bind(ana.panel.side);
  ana.panel.side.take = (plan, who) => {
    const keys = [...plan.names, ...plan.gone].filter((k) => k.startsWith("OBSame"));
    if (keys.length) log.push(`ana takes ${plan.names.filter((k) => k.startsWith("OBSame"))} gone ${plan.gone.filter((k) => k.startsWith("OBSame"))}`);
    return take(plan, who);
  };
  const ch = r.changed.bind(r);
  r.changed = (message) => {
    const h = message.head;
    if (h.renames && Object.keys(h.renames).length) log.push(`renames ${JSON.stringify(h.renames)}`);
    const ks = h.entries.map((e) => e.k).filter((k) => k.startsWith("OBSame")).concat(h.gone.filter((k) => k.startsWith("OBSame")).map((k) => "-" + k));
    if (ks.length) log.push(`host ${h.by === r.client ? "acks ana" : "orders core"}: ${ks}`);
    return ch(message);
  };
}
const latency = [];
let bad = 0;
for (let round = 0; round < Number(rounds); round++) {
  const n = round * 4 + 1;
  const both = [[], []];
  for (let j = 0; j < 2; j++) for (const list of both) list.push(edits[pick(edits.length)](n * 10 + j + (list === both[0] ? 0 : 5)));
  const began = performance.now();
  log.push(`round ${round}: core ${both[0].join("; ").replace(/\n/g, " ")} || person ${both[1].join("; ").replace(/\n/g, " ")}`);
  const results = await Promise.all([run(both[0].join("\n")), ana.run(both[1].join("\n"))]);
  await settled();
  if (process.env.TRACE) {
    const keys = (m) => [...m.keys()].filter((k) => k.startsWith("OBSame")).sort().join(",");
    log.push(`after ${round}: blender ${(await ana.run("','.join(sorted(o.name for o in bpy.data.objects if o.name.startswith('Same')))")).result} have ${keys(ana.panel.have)} doc ${keys(core.document)} segs ${keys(ana.panel.follower.segments)}`);
  }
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
    if (a !== b) {
      const at = [...a].findIndex((c, i) => c !== b[i]);
      console.log("round", round, "\n core  ", a.slice(0, 40), a.slice(Math.max(0, at - 60), at + 60), "\n person", b.slice(0, 40), b.slice(Math.max(0, at - 60), at + 60));
      bad++;
      const names = "sorted(o.name for o in bpy.data.objects)";
      const [x, y] = [(await run(names)).result, (await ana.run(names)).result];
      console.log("  only in the core:", x.filter((n) => !y.includes(n)), "only in the person's:", y.filter((n) => !x.includes(n)), "in the document:", x.filter((n) => !y.includes(n)).concat(y.filter((n) => !x.includes(n))).map((n) => [n, core.document.has(`OB${n}`)]), "log:", log.slice(-70).join("\n   "));
    }
    const odd = [...new Set([...core.follower.written.keys(), ...ana.panel.follower.written.keys()])];
    if (process.env.ODD && odd.length) console.log("round", round, "written otherwise:", odd.slice(0, 8).join(" "), odd.length, JSON.stringify(fieldsApart(odd)));
  }
}
latency.sort((a, b) => a - b);
console.log(`${rounds} rounds, ${Number(rounds) * 4} edits; checks that failed: ${bad}; a round p50 ${Math.round(latency[latency.length >> 1])} ms; objects`, (await run("len(bpy.data.objects)")).result, "told", Object.fromEntries(told));
const again = LiveCore.restore(core.state(), path.basename(file), "t");
console.log("restored the same:", again.digest() === core.digest(), "saved", core.save().length, "bytes");
process.exit(bad === 0 ? 0 : 1);
