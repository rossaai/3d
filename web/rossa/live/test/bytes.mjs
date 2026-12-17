/* SPDX-License-Identifier: GPL-2.0-or-later */
// The test panel's own edits, read back by a real Blender, and the host's calls without one.
//   node bytes.mjs <release>/core <file.blend>
import { readFileSync } from "node:fs";
import path from "node:path";
import { pathToFileURL } from "node:url";

const [folder, file] = process.argv.slice(2);
const load = (name) => import(pathToFileURL(path.join(path.resolve(folder), name)).href);
const { LiveCore, LivePanel, initSync } = await load("core.js");
initSync({ module: await WebAssembly.compile(readFileSync(path.join(folder, "core_bg.wasm"))) });
const core = await LiveCore.open(new Uint8Array(readFileSync(file)), path.basename(file), "t");
const people = ["Ana", "Ben"].map((name) => ({ name, seat: core.connect(), panel: new LivePanel(core.link("127.0.0.1:9"), name) }));
const pump = () => {
  for (let busy = true; busy;) {
    busy = false;
    for (const { seat, panel } of people) for (const frame of panel.take()) core.receive(seat, frame), (busy = true);
    const out = core.take();
    for (let i = 0; i < out.length; i += 2) people.find((each) => each.seq !== null && each.seat === out[i])?.panel.receive(out[i + 1]), (busy = true);
  }
};
pump();
const before = JSON.parse(people[0].panel.execute("document.inspect", "{}")).objects.length;
// Both add a thing of one name before either hears of the other's.
for (let i = 0; i < 5; i++) {
  for (const { panel } of people) panel.execute("object.add", JSON.stringify({ name: "Cube", location: [i, 2, 3] }));
  pump();
}
const now = JSON.parse(people[0].panel.execute("document.inspect", "{}")).objects;
const agent = core.agent("Agent");
const seen = JSON.parse(await core.request(agent, "python.run", JSON.stringify({ code: "[len(bpy.data.objects), sum(1 for o in bpy.context.scene.collection.objects if o.name.startswith('Cube')), sorted(o.name for o in bpy.data.objects if o.name.startswith('Cube'))]" })));
pump();
console.log("added 10:", now.length - before, "in Blender:", JSON.stringify(seen), "alike:", people.every(({ panel }) => panel.digest() === core.digest()), "notes:", people.map(({ panel }) => JSON.parse(panel.status()).notes.length).join());
process.exit(now.length - before === 10 && seen.result?.[1] === 10 ? 0 : 1);
