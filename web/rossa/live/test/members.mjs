/* SPDX-License-Identifier: GPL-2.0-or-later */
// What a scene or a collection holds, when people add and remove things in it at once: the merge by members gives
// what the whole merge gives, byte for byte, and how long each takes for 160 to 10,000 objects. No Blender runs.
//   node members.mjs <release>/core
import { readFileSync } from "node:fs";
import path from "node:path";
import { pathToFileURL } from "node:url";

const folder = path.resolve(process.argv[2] ?? ".");
const blend = await import(pathToFileURL(path.join(folder, "blend.mjs")).href);
const { Format, addressOf, blocksOf, concat, merge, mergeMembers, orderChange, same } = blend;
const format = new Format(new Uint8Array(readFileSync(path.join(folder, "dna.bin"))));

let bad = 0;
const check = (what, ok, found = "") => {
  if (!ok) bad++;
  console.log(ok ? "ok  " : "FAIL", what, ok ? "" : JSON.stringify(found).slice(0, 400));
};

/** The merge as it was before members merged by themselves: block by block over the whole datablock. */
const mergeWhole = (...args) => merge(...args, false);

// ---- Datablocks as Blender writes them ----

const at = (type) => format.offsets(type);
const sizeOf = (type) => format.structs[format.byType.get(type)].size;
const code = (text) => [...text.padEnd(4, "\0")].reduce((sum, c, i) => sum + c.charCodeAt(0) * 2 ** (8 * i), 0);
/** Blocks in file order, each `{ type, label, words: { offset: number | label }, bytes: { offset: number } }`. */
const write = (key, blocks) => {
  const address = addressOf(key);
  const places = new Map(blocks.map((block, k) => [block.label, k === 0 ? address : (address + 16 * k - 8) >>> 0]));
  return {
    address,
    bytes: concat(
      blocks.flatMap((block, k) => {
        const size = sizeOf(block.type);
        const head = new Uint8Array(20);
        const view = new DataView(head.buffer);
        view.setUint32(0, k === 0 ? code(key.slice(0, 2)) : code("DATA"), true);
        view.setUint32(4, size, true);
        view.setUint32(8, places.get(block.label), true);
        view.setUint32(12, format.byType.get(block.type), true);
        view.setUint32(16, 1, true);
        const body = new Uint8Array(size);
        const own = new DataView(body.buffer);
        if (k === 0) body.set(new TextEncoder().encode(key), at("ID").name);
        for (const [offset, value] of Object.entries(block.words ?? {})) own.setUint32(Number(offset), typeof value === "string" ? places.get(value) : value, true);
        for (const [offset, value] of Object.entries(block.bytes ?? {})) body[Number(offset)] = value;
        for (const [offset, value] of Object.entries(block.text ?? {})) body.set(new TextEncoder().encode(value), Number(offset));
        return [head, body];
      }),
    ),
  };
};
/** The items of a list, linked both ways, and the head that holds them. */
const linked = (type, label, members, target, extra = () => ({})) => {
  const items = members.map((name, i) => ({
    type,
    label: `${label}${i}`,
    words: { 0: i + 1 < members.length ? `${label}${i + 1}` : 0, 4: i > 0 ? `${label}${i - 1}` : 0, 8: addressOf(name) },
    bytes: extra(name),
  }));
  return { items, head: (offset) => (members.length === 0 ? {} : { [offset]: `${label}0`, [offset + 4]: `${label}${members.length - 1}` }) };
};
const LIGHT = at("CollectionObject").light_linking;
/** A collection: its objects (OB…), its child collections (GR…), the link state of some objects, a colour tag. */
const collection = ({ objects = [], children = [], light = {}, color = 0 }) => {
  const gobject = linked("CollectionObject", "o", objects, null, (name) => (light[name] ? { [LIGHT]: light[name] } : {}));
  const child = linked("CollectionChild", "c", children);
  const { gobject: g, children: c, color_tag } = at("Collection");
  return write("GRShelf", [{ type: "Collection", label: "top", words: { ...gobject.head(g), ...child.head(c) }, bytes: { [color_tag]: color } }, ...gobject.items, ...child.items]);
};
/** A scene: its master collection's objects, a view layer with a base each (after an empty one), frames a second. */
const scene = ({ objects = [], bases = objects, fps = 24, empty = false }) => {
  const gobject = linked("CollectionObject", "o", objects);
  const base = linked("Base", "b", bases);
  const { view_layers, "*master_collection": master_collection } = at("Scene");
  const { name, object_bases } = at("ViewLayer");
  const fpsAt = format.leaves(format.byType.get("Scene")).find((leaf) => leaf.name === "frs_sec").at;
  const first = empty ? "empty" : "layer";
  return write("SCScene", [
    { type: "Scene", label: "top", words: { [view_layers]: first, [view_layers + 4]: "layer", [master_collection]: "master" }, bytes: { [fpsAt]: fps } },
    ...(empty ? [{ type: "ViewLayer", label: "empty", words: { 0: "layer" }, text: { [name]: "Empty" } }] : []),
    { type: "ViewLayer", label: "layer", words: { ...base.head(object_bases), 4: empty ? "empty" : 0 }, text: { [name]: "ViewLayer" } },
    ...base.items,
    { type: "Collection", label: "master", words: gobject.head(at("Collection").gobject) },
    ...gobject.items,
  ]);
};
// Two names can hash to one address (OBThing2924 and OBThing3788 do): Blender gives the second another, so here the
// second is left out.
const named = new Map();
for (let i = 0; i < 21000; i++) if (!named.has(addressOf(`OBThing${i}`))) named.set(addressOf(`OBThing${i}`), i);
const objects = (n, from = 0) => {
  const out = [];
  for (let i = from; out.length < n; i++) if (named.get(addressOf(`OBThing${i}`)) === i) out.push(`OBThing${i}`);
  return out;
};
/** Where the merge by members gave up and the whole merge ran, or the two disagree. */
let wholeRuns = 0;
const counted = (format, base, first, later, address, ids) => {
  if (mergeMembers(format, base, first, later, address, ids) === null) wholeRuns++;
  return merge(format, base, first, later, address, ids);
};
const idsOf = (...lists) => new Set(lists.flat().map(addressOf));
/** What a merged datablock holds, list by list: the names of the objects its items point at. */
const holds = (bytes, names) => {
  const byAddress = new Map(names.map((name) => [addressOf(name), name]));
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.length);
  const blocks = blocksOf(bytes);
  const index = new Map(blocks.map((block) => [block.address, block]));
  const walk = (block, offset) => {
    const out = [];
    for (let value = view.getUint32(block.at + 20 + offset, true); value !== 0 && out.length <= blocks.length; ) {
      const item = index.get(value);
      out.push(byAddress.get(view.getUint32(item.at + 28, true)) ?? "?");
      value = view.getUint32(item.at + 20, true);
    }
    return out;
  };
  const top = blocks[0];
  if (format.structs[top.struct].type === "Collection") return [walk(top, at("Collection").gobject), walk(top, at("Collection").children)];
  const layer = blocks.findLast((block) => format.structs[block.struct]?.type === "ViewLayer");
  const master = blocks.find((block, i) => i > 0 && format.structs[block.struct]?.type === "Collection");
  return [walk(master, at("Collection").gobject), walk(layer, at("ViewLayer").object_bases)];
};
const both = (what, make, b, f, l, ids, want) => {
  const [base, first, later] = [make(b), make(f), make(l)];
  const fast = counted(format, base.bytes, first.bytes, later.bytes, base.address, ids);
  const whole = mergeWhole(format, base.bytes, first.bytes, later.bytes, base.address, ids);
  const found = holds(fast.bytes, [...ids].length ? [...new Set([...(b.objects ?? []), ...(f.objects ?? []), ...(l.objects ?? []), ...(b.children ?? []), ...(f.children ?? []), ...(l.children ?? [])])] : []);
  check(`${what}: as the whole merge gives`, same(fast.bytes, whole.bytes) && fast.lost === whole.lost, [fast.lost, whole.lost]);
  if (want) check(`${what}: holds what both meant`, JSON.stringify(found) === JSON.stringify(want), found);
  return fast;
};

// ---- What must come out ----

const ten = objects(10);
const all = idsOf(ten, objects(4, 100), ["GRKid", "GRKid2"]);
const [A, B, C] = objects(3, 100);
const shelf = (list, more = {}) => ({ objects: list, ...more });
const without = (list, ...gone) => list.filter((name) => !gone.includes(name));
both("one adds, the other adds", collection, shelf(ten), shelf([...ten, A]), shelf([...ten, B]), all, [[...ten, A, B], []]);
both("both add the same", collection, shelf(ten), shelf([...ten, A]), shelf([...ten, A]), all, [[...ten, A], []]);
both("one removes, the other removes", collection, shelf(ten), shelf(without(ten, ten[2])), shelf(without(ten, ten[7])), all, [without(ten, ten[2], ten[7]), []]);
both("both remove the same", collection, shelf(ten), shelf(without(ten, ten[2])), shelf(without(ten, ten[2])), all, [without(ten, ten[2]), []]);
both("one removes what the other adds beside", collection, shelf(ten), shelf(without(ten, ten[4])), shelf([...ten.slice(0, 5), A, ...ten.slice(5)]), all, [[...without(ten.slice(0, 5), ten[4]), A, ...ten.slice(5)], []]);
both("one removes what the other changes", collection, shelf(ten), shelf(without(ten, ten[3])), shelf(ten, { light: { [ten[3]]: 2 } }), all, [without(ten, ten[3]), []]);
/** How an object of a merged collection is lit. */
const lightOf = (bytes, name) => {
  const item = blocksOf(bytes).find((block) => format.structs[block.struct]?.type === "CollectionObject" && new DataView(bytes.buffer, bytes.byteOffset).getUint32(block.at + 28, true) === addressOf(name));
  return bytes[item.at + 20 + LIGHT];
};
const lights = both("one changes how an object is lit, the other adds", collection, shelf(ten), shelf([...ten, C], { light: { [ten[1]]: 1 } }), shelf([...ten, B]), all, [[...ten, C, B], []]);
check("and that change is kept", lightOf(lights.bytes, ten[1]) === 1, lightOf(lights.bytes, ten[1]));
const lit = both("both change how one object is lit", collection, shelf(ten), shelf(ten, { light: { [ten[1]]: 1 } }), shelf([...ten, A], { light: { [ten[1]]: 2 } }), all, [[...ten, A], []]);
check("and the later one is told", lit.lost === "values", lit.lost);
both("added in the same place", collection, shelf(ten), shelf([...ten.slice(0, 3), A, ...ten.slice(3)]), shelf([...ten.slice(0, 3), B, ...ten.slice(3)]), all, [[...ten.slice(0, 3), A, B, ...ten.slice(3)], []]);
{
  // The earlier change also moved one: its order leads, and what it added in the same place stays first.
  const [a, b, c, d] = ten;
  both("one moves one and adds, the other adds in the same place", collection, shelf([a, b, c, d]), shelf([d, a, b, A, c]), shelf([a, b, B, c, d]), all, [[d, a, b, A, B, c], []]);
}
both("the first object into an empty one", collection, shelf([]), shelf([A]), shelf([B]), all, [[A, B], []]);
both("one empties it, the other adds", collection, shelf(ten), shelf([]), shelf([...ten, B]), all, [[B], []]);
both("a child collection each", collection, shelf(ten, { children: [] }), shelf(ten, { children: ["GRKid"] }), shelf(ten, { children: ["GRKid2"] }), all, [ten, ["GRKid", "GRKid2"]]);
both("one adds, the other changes its colour", collection, shelf(ten), shelf([...ten, A]), shelf(ten, { color: 3 }), all);
both("one changes its colour, the other adds", collection, shelf(ten), shelf(ten, { color: 3 }), shelf([...ten, A]), all);
both("an object that was deleted meanwhile", collection, shelf(ten), shelf([...ten, A]), shelf([...ten, B]), idsOf(ten, [A]), [[...ten, A, "?"], []]);
const sc = (list, more = {}) => ({ objects: list, ...more });
both("a scene: one adds, the other adds", scene, sc(ten), sc([...ten, A]), sc([...ten, B]), all, [[...ten, A, B], [...ten, A, B]]);
both("a scene: one removes, the other adds", scene, sc(ten), sc(without(ten, ten[0])), sc([...ten, B]), all, [[...without(ten, ten[0]), B], [...without(ten, ten[0]), B]]);
both("a scene: one adds, the other adds a view layer before the first", scene, sc(ten), sc([...ten, A]), sc([...ten, B], { empty: true }), all, [[...ten, A, B], [...ten, A, B]]);
both("a scene: one adds, the other changes its frames a second", scene, sc(ten), sc([...ten, A]), sc(ten, { fps: 30 }), all, [[...ten, A], [...ten, A]]);

{
  // Objects are at multiples of 16 and a datablock's own blocks 8 past one, so no object's address is ever one of
  // them. Before, OBThing4477 was at the 2,190th block of a collection of 5,000: a merge that moved its blocks made
  // the collection hold that block where the object was.
  const list = objects(5000);
  const shelfAt = addressOf("GRShelf");
  const clash = list.find((name) => ((addressOf(name) - shelfAt) >>> 0) / 16 <= list.length);
  check("OBThing4477 is where a collection of 5,000 numbered one of its own blocks before", clash === "OBThing4477", clash);
  const ownAddresses = new Set(blocksOf(collection({ objects: list }).bytes).slice(1).map((block) => block.address));
  check("and none of its own blocks is at an object's address now", list.every((name) => !ownAddresses.has(addressOf(name))));
  const [A, B] = objects(2, 20000);
  const before = wholeRuns;
  // One puts one in front, so every block of the result is numbered one further on than in the later change.
  both("that collection: one puts one in front, the other adds at the end", collection, { objects: list }, { objects: [A, ...list] }, { objects: [...list, B] }, idsOf(list, [A, B]), [[A, ...list, B], []]);
  both("that collection as a scene's", scene, { objects: list }, { objects: [A, ...list] }, { objects: [...list, B] }, idsOf(list, [A, B]), [[A, ...list, B], [A, ...list, B]]);
  check("both merged by members", wholeRuns === before, wholeRuns - before);
}
{
  // 10,000 objects: about a third of such collections had an object at one of their own blocks' addresses.
  const list = objects(10000);
  const [x, y] = objects(2, 20000);
  const before = wholeRuns;
  both("10,000 objects: one puts one in front, the other adds at the end", collection, { objects: list }, { objects: [x, ...list] }, { objects: [...list, y] }, idsOf(list, [x, y]), [[x, ...list, y], []]);
  both("10,000 objects: one removes the middle one, the other adds", scene, { objects: list }, { objects: without(list, list[5000]) }, { objects: [...list, y] }, idsOf(list, [x, y]), [[...without(list, list[5000]), y], [...without(list, list[5000]), y]]);
  check("10,000 objects: both merged by members", wholeRuns === before, wholeRuns - before);
}

// A change put twice, as a participant that comes back sends what was not confirmed: the second changes nothing.
{
  const [base, first, later] = [collection(shelf(ten)), collection(shelf([...ten, A])), collection(shelf([...ten, B]))];
  const document = new Map([["GRShelf", { key: "GRShelf", code: "GR", address: base.address, bytes: first.bytes }]]);
  for (const name of [...ten, A, B]) document.set(name, { key: name, code: "OB", address: addressOf(name), bytes: new Uint8Array(0) });
  const change = { changed: [{ entry: { key: "GRShelf", code: "GR", address: base.address, bytes: later.bytes }, base: base.bytes }], removed: [] };
  const once = orderChange(format, document, change);
  document.set("GRShelf", once.puts.get("GRShelf"));
  const twice = orderChange(format, document, change);
  check("a change put twice changes nothing the second time", once.puts.size === 1 && twice.puts.size === 0, [once.puts.size, twice.puts.size]);
}

// ---- At random: whatever two people do to one list, both merges agree ----

let seed = 7;
const random = (n) => {
  seed = (seed * 1103515245 + 12345) % 2 ** 31;
  return Math.floor((seed / 2 ** 31) * n);
};
const edit = (list, pool) => {
  const out = [...list];
  for (let times = random(4); times > 0; times--) {
    if (out.length > 0 && random(2) === 0) out.splice(random(out.length), 1);
    else {
      const name = pool[random(pool.length)];
      if (!out.includes(name)) out.splice(random(out.length + 1), 0, name);
    }
  }
  return out;
};
const pool = objects(40);
const kids = Array.from({ length: 8 }, (_, i) => `GRKid${i}`);
let agree = 0;
const tries = 400;
for (let i = 0; i < tries; i++) {
  const start = pool.slice(0, random(30));
  const make = i % 2 === 0 ? collection : scene;
  const [b, f, l] = [{ objects: start }, { objects: edit(start, pool) }, { objects: edit(start, pool) }];
  // A collection's child collections, and a view layer's bases, change on their own too.
  const [other, more] = make === collection ? ["children", kids] : ["bases", pool];
  const begin = make === collection ? kids.slice(0, random(5)) : start;
  [b[other], f[other], l[other]] = [begin, random(2) === 0 ? edit(begin, more) : begin, random(2) === 0 ? edit(begin, more) : begin];
  if (random(3) === 0) f.light = { [pool[random(40)]]: 1 + random(3) };
  if (random(3) === 0) l.light = { [pool[random(40)]]: 1 + random(3) };
  if (random(4) === 0) Object.assign(l, make === collection ? { color: 1 + random(5) } : { fps: 25 + random(5) });
  if (random(8) === 0) Object.assign(f, make === collection ? { color: 1 + random(5) } : { fps: 25 + random(5) });
  const ids = random(5) === 0 ? idsOf(pool.slice(0, 35), kids.slice(0, 6)) : idsOf(pool, kids);
  const [base, first, later] = [make(b), make(f), make(l)];
  const fast = merge(format, base.bytes, first.bytes, later.bytes, base.address, ids);
  const whole = mergeWhole(format, base.bytes, first.bytes, later.bytes, base.address, ids);
  if (same(fast.bytes, whole.bytes) && fast.lost === whole.lost) agree++;
}
check(`${tries} random pairs of edits: both merges give the same bytes`, agree === tries, `${agree} of ${tries}`);

// ---- How long ----

const time = (run, reps) => {
  run();
  const times = [];
  for (let i = 0; i < reps; i++) {
    const start = performance.now();
    run();
    times.push(performance.now() - start);
  }
  return times.sort((a, b) => a - b)[times.length >> 1];
};
console.log("objects  added and removed  whole merge  by members");
const timings = new Map();
for (const n of [160, 2000, 5000, 10000]) {
  const list = objects(n);
  const ids = idsOf(list, objects(4, n));
  const [x, y] = objects(2, n);
  const cases = [
    ["one each at the end", [...list, x], [...list, y]],
    ["one removed, one added", without(list, list[n >> 1]), [...list, y]],
    ["a hundred each", [...list, ...objects(100, n + 10)], without(list, ...list.slice(0, 100))],
  ];
  for (const [what, f, l] of cases) {
    const [base, first, later] = [collection({ objects: list }), collection({ objects: f }), collection({ objects: l })];
    const reps = n > 3000 ? 5 : 15;
    const whole = time(() => mergeWhole(format, base.bytes, first.bytes, later.bytes, base.address, ids), reps);
    const fast = time(() => merge(format, base.bytes, first.bytes, later.bytes, base.address, ids), reps);
    timings.set(`${n} ${what}`, [whole, fast]);
    console.log(`${String(n).padStart(7)}  ${what.padEnd(23)}  ${whole.toFixed(2).padStart(8)} ms  ${fast.toFixed(2).padStart(7)} ms`);
  }
}
const [slow, quick] = timings.get("5000 one each at the end");
check("5,000 objects: the merge by members is at least five times as fast", slow / quick >= 5, [slow, quick]);
console.log(bad === 0 ? "all as they should be" : `${bad} failed`);
process.exit(bad === 0 ? 0 : 1);
