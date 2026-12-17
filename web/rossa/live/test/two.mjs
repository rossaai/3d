/* SPDX-License-Identifier: GPL-2.0-or-later */
// Two real Blenders without a window in one live document: the core's, where the agent works, and a person's.
import { readFileSync } from "node:fs";
import path from "node:path";
import { pathToFileURL } from "node:url";
import { gunzipSync, gzipSync } from "node:zlib";

export const [folder, file, ...more] = process.argv.slice(2);
export const load = (name) => import(pathToFileURL(path.join(path.resolve(folder), name)).href);
export const { LiveCore, LivePanel, initSync, prewarm } = await load("core.js");
const { Engine } = await load("engine.mjs");
const { Panel } = await load("panel.mjs");
export const blend = await load("blend.mjs");
const { framesOf, Joiner } = await load("wire.mjs");
const { build } = JSON.parse(readFileSync(path.join(folder, "build.json"), "utf8"));
const module = await WebAssembly.compile(readFileSync(path.join(folder, "core_bg.wasm")));

const clock = performance.now();
const since = () => Math.round(performance.now() - clock);
initSync({ module });
await prewarm();
console.log("core ready", since(), "ms");
export const core = await LiveCore.open(new Uint8Array(readFileSync(file)), path.basename(file), "t");
console.log("opened", since(), "ms;", core.document.size, "datablocks");

const person = async (name) => {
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
  // As the page's Blender does, it writes nothing more until its last write was read.
  let turn = Promise.resolve();
  const inTurn = (work) => (turn = turn.then(work, work));
  const side = me.engine.side;
  const take = side.take.bind(side);
  side.take = (plan, who) =>
    inTurn(async () => {
      const answer = await take(plan, who);
      if (process.env.TRACE && answer.out) {
        const there = (await side.ask({ op: "run", code: "sorted(o.name for o in bpy.data.objects if o.name.startswith('Same'))" })).answer.result;
        const file = blend.readFile(new Uint8Array(side.read(answer.out.path)));
        const written = [...file.segments.keys()].filter((k) => k.startsWith("OBSame")).map((k) => k.slice(2)).sort();
        if (JSON.stringify(there) !== JSON.stringify(written)) console.log("TAKE WROTE", written, "BLENDER HAS", there, "PLAN", JSON.stringify({ ...plan, library: plan.library?.length }));
      }
      return answer;
    });
  panel.ready(side, out);
  // A script stands in for the person's hands; the page hears of an undo step instead.
  me.run = async (code) => {
    const reply = await inTurn(async () => {
      const answered = await side.ask({ op: "run", code });
      panel.wrote(answered.out);
      return answered;
    });
    if (reply.answer.error) throw new Error(reply.answer.error);
    deliver();
    return reply.answer;
  };
  return me;
};
const people = [];
export const deliver = () => {
  const out = core.take();
  for (let i = 0; i < out.length; i += 2) people.find((each) => each.seat === out[i])?.hear(out[i + 1]);
};
export const agent = core.agent("Agent");
export const run = async (code) => {
  const answer = JSON.parse(await core.request(agent, "python.run", JSON.stringify({ code })));
  deliver();
  if (answer.error) throw new Error(answer.error);
  return answer;
};
export const ana = await person("Ana");
console.log("person ready", since(), "ms");


/** Waits until everyone holds the same. */
export const settled = async () => {
  for (let i = 0; i < 6000; i++) {
    deliver();
    if (ana.panel.replica.pending === 0 && !ana.panel.waiting && !ana.panel.taking) return;
    await ana.panel.settle();
    await new Promise((resolve) => setTimeout(resolve, 10));
  }
  throw new Error(`never settled: ${JSON.stringify({ pending: ana.panel.replica.pending, behind: [...ana.panel.behind] })}`);
};
