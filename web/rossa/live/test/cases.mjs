/* SPDX-License-Identifier: GPL-2.0-or-later */
// What must come out when an agent and a person do these things at the same moment.
//   node cases.mjs <release>/core <file.blend>
import path from "node:path";

import { ana, core, file, LiveCore, LivePanel, run, settled } from "./two.mjs";

let bad = 0;
const check = (what, ok, found = "") => {
  if (!ok) bad++;
  console.log(ok ? "ok  " : "FAIL", what, ok ? "" : JSON.stringify(found));
};
const MESH = "o=sorted((o for o in bpy.data.objects if o.type=='MESH' and len(o.data.vertices)>7),key=lambda o:o.name)[0]\n";
const TREE = "t=next(m for m in sorted(bpy.data.materials,key=lambda m:m.name) if m.node_tree).node_tree\n";
const none = "\nNone";
const both = [
  ["a modifier each", `${MESH}o.modifiers.new('A','BEVEL')`, `${MESH}o.modifiers.new('B','SUBSURF')`, `${MESH}sorted(m.name for m in o.modifiers if m.name in 'AB')`, ["A", "B"]],
  ["a material each on one mesh", `${MESH}o.data.materials.append(bpy.data.materials.new('MatA'))`, `${MESH}o.data.materials.append(bpy.data.materials.new('MatB'))`, `${MESH}[[m.name for m in o.data.materials if m and m.name.startswith('Mat')][::-1 if o.data.materials[-1].name=='MatA' else 1], len(o.material_slots)==len(o.data.materials)]`, [["MatA", "MatB"], true]],
  ["a node each in one material", `${TREE}n=t.nodes.new('ShaderNodeMix')\nn.name='NodeA'`, `${TREE}n=t.nodes.new('ShaderNodeValue')\nn.name='NodeB'`, `${TREE}sorted(n.name for n in t.nodes if n.name in ('NodeA','NodeB'))`, ["NodeA", "NodeB"]],
  [
    "a link each in one material",
    `${TREE}t.links.new(t.nodes['NodeB'].outputs[0], t.nodes['NodeA'].inputs[0])`,
    `${TREE}n=t.nodes.new('ShaderNodeMath')\nn.name='NodeC'\nt.links.new(t.nodes['NodeB'].outputs[0], n.inputs[0])`,
    `${TREE}sorted(l.to_node.name for l in t.links if l.from_node.name=='NodeB')`,
    ["NodeA", "NodeC"],
  ],
  ["a constraint each", `${MESH}o.constraints.new('COPY_LOCATION').name='ConA'`, `${MESH}o.constraints.new('COPY_ROTATION').name='ConB'`, `${MESH}sorted(c.name for c in o.constraints if c.name.startswith('Con'))`, ["ConA", "ConB"]],
  ["a vertex group each", `${MESH}o.vertex_groups.new(name='GroupA')`, `${MESH}o.vertex_groups.new(name='GroupB')`, `${MESH}sorted(g.name for g in o.vertex_groups if g.name.startswith('Group'))`, ["GroupA", "GroupB"]],
  ["a modifier and a move", `${MESH}o.modifiers.new('C','SOLIDIFY')`, `${MESH}o.location.x=41`, `${MESH}['C' in o.modifiers, o.location.x]`, [true, 41]],
  ["one axis each", `${MESH}o.location.y=5`, `${MESH}o.location.z=6`, `${MESH}list(o.location)[1:]`, [5, 6]],
  ["a custom property each", `${MESH}o['pa']=1`, `${MESH}o['pb']=2`, `${MESH}[o.get('pa'),o.get('pb')]`, [1, 2]],
  ["an object of one name each", "o=bpy.data.objects.new('Twin',None)\nbpy.context.scene.collection.objects.link(o)", "o=bpy.data.objects.new('Twin',None)\no.location.x=3\nbpy.context.scene.collection.objects.link(o)", "sorted(o.name for o in bpy.context.scene.objects if o.name.startswith('Twin'))", ["Twin", "Twin.001"]],
  ["a collection each with an object", "c=bpy.data.collections.new('ColA')\nbpy.context.scene.collection.children.link(c)\nc.objects.link(bpy.data.objects.new('InA',None))", "c=bpy.data.collections.new('ColB')\nbpy.context.scene.collection.children.link(c)\nc.objects.link(bpy.data.objects.new('InB',None))", "sorted(c.name+':'+c.objects[0].name for c in bpy.context.scene.collection.children if c.name in ('ColA','ColB'))", ["ColA:InA", "ColB:InB"]],
  ["one deletes what the other moves", "bpy.data.objects.remove(bpy.data.objects['Twin'])", "bpy.data.objects['Twin'].location.x=9", "'Twin' in bpy.data.objects", false],
  ["a modifier removed and one added", `${MESH}o.modifiers.remove(o.modifiers['A'])`, `${MESH}o.modifiers.new('D','ARRAY')`, `${MESH}['A' in o.modifiers,'B' in o.modifiers,'D' in o.modifiers]`, [false, true, true]],
  ["a shape key each side of a new one", `${MESH}o.shape_key_add(name='Basis')\no.shape_key_add(name='KeyA').value=.5`, "bpy.context.scene.render.fps=31", `${MESH}[[k.name for k in o.data.shape_keys.key_blocks], bpy.context.scene.render.fps]`, [["Basis", "KeyA"], 31]],
  ["a key frame each on two channels", `${MESH}o.keyframe_insert('location',frame=1)\no.location.x=50\no.keyframe_insert('location',frame=20)`, "w=bpy.data.worlds[0] if bpy.data.worlds else bpy.data.worlds.new('W')\nw.color=(1,0,0)", `${MESH}[len(o.animation_data.action.layers), list(bpy.data.worlds[0].color)]`, [1, [1, 0, 0]]],
  ["painted pixels", "i=bpy.data.images.new('Paint',32,32)\ni.use_fake_user=True\ni.pixels.foreach_set([1,.5,0,1]*1024)\ni.update()", "bpy.context.scene.render.fps=24", "[round(v,1) for v in bpy.data.images['Paint'].pixels[4:8]]", [1, 0.5, 0, 1]],
];
for (const [what, theirs, mine, see, want] of both) {
  await Promise.all([run(theirs + none), ana.run(mine + none)]);
  await settled();
  const found = [(await run(see)).result, (await ana.run(see)).result];
  check(what, found.every((each) => JSON.stringify(each) === JSON.stringify(want)), found);
}

// Two people who changed how many points one mesh has: the later shape is kept whole, and its maker is told.
ana.notes.length = 0;
const cut = (n) => `import bmesh\n${MESH}b=bmesh.new()\nb.from_mesh(o.data)\nfor i in range(${n}): b.verts.new((i,i,i))\nb.to_mesh(o.data)\nb.free()\nlen(o.data.vertices)`;
const answers = await Promise.all([run(cut(3)), ana.run(cut(5))]);
await settled();
const points = [(await run(`${MESH}[len(o.data.vertices), o.data.validate()]`)).result, (await ana.run(`${MESH}[len(o.data.vertices), o.data.validate()]`)).result];
check("two new shapes of one mesh: one is kept whole", JSON.stringify(points[0]) === JSON.stringify(points[1]) && points[0][1] === false, points);
check("and the maker of one is told", [...ana.notes, answers[0].note ?? ""].some((note) => /changed shape/.test(note)), ana.notes);

// Work made while away, on a thing that the document no longer has, is kept in a copy.
const seat = core.connect();
const away = new LivePanel(core.link("x"), "Away");
const hear = (from) => {
  const out = from.take();
  for (let i = 0; i < out.length; i += 2) if (out[i] === (from === core ? seat : 1)) away.receive(out[i + 1]);
};
for (const frame of away.take()) core.receive(seat, frame);
hear(core);
const name = JSON.parse(away.execute("document.inspect", "{}")).objects.at(-1).name;
away.execute("object.add", JSON.stringify({ name: "Only here", location: [1, 1, 1] }));
away.take();
away.execute("object.move", JSON.stringify({ name, location: [7, 7, 7] }));
// The file was replaced by one without it.
const without = new LiveCore(core.save(), path.basename(file), "t");
without.document.delete(`OB${name}`);
// Written and read again, as a file changed on disk is: what named it names nothing now.
const other = new LiveCore(without.save(), path.basename(file), "t");
other.connect();
away.reconnect();
for (let i = 0; i < 6; i++) {
  for (const frame of away.take()) other.receive(1, frame);
  hear(other);
}
const status = JSON.parse(away.status());
check("what does not fit after a return is kept in a copy", status.copies === 1 && away.pending() === 0 && away.digest() === other.digest(), [status, away.pending(), away.seq(), other.seq()]);
check("and what fits is in the document", other.document.has("OBOnly here"));

// A frame that is not one of ours never reaches the document.
const before = core.digest();
const stranger = core.connect();
let refused = 0;
for (const frame of [new Uint8Array(0), new Uint8Array([0, 1, 2, 3]), new Uint8Array(200).fill(255)]) {
  try {
    core.receive(stranger, frame);
  } catch (error) {
    if (!(error instanceof WebAssembly.RuntimeError)) refused++;
  }
}
check("garbage is refused, and the document stays", refused === 3 && core.digest() === before, refused);
check("a restored core holds the same", LiveCore.restore(core.state(), "a.web.blend", "t").digest() === core.digest());
console.log(bad === 0 ? "all as they should be" : `${bad} failed`);
process.exit(bad === 0 ? 0 : 1);
