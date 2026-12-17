/* SPDX-License-Identifier: GPL-2.0-or-later */
// The core of a live 3D document, with the calls ROSSA's host makes (docs/internals/18_live-editors.md in
// rossaai/rossa). The document is datablocks in this file's hands, not Blender's: people's changes are ordered,
// merged, journaled and saved here, and Blender is one more participant, the one agents' Python runs in. So a long
// script holds nobody up, and a Blender that stops takes only its script with it.
import { readFileSync } from "node:fs";
import { gunzipSync, gzipSync, zstdCompressSync, zstdDecompressSync, constants } from "node:zlib";

import { digestOf, forDesktop, documentOf, Follower, Format, orderChange, planTake, readFile, same, shellOf, writeFile } from "./blend.mjs";
import { testEdit, testPanel } from "./testpanel.mjs";
import { applyChange, framesOf, Joiner, pack, readEntry, unpack, worthPacking, writeChange, writeEntry } from "./wire.mjs";
import { Engine } from "./engine.mjs";

const here = (path) => new URL(path, import.meta.url);
const { build } = JSON.parse(readFileSync(here("./build.json"), "utf8"));
const format = new Format(new Uint8Array(readFileSync(here("./dna.bin"))));

/** Versions and changes kept for participants that are behind or come back; past this they get the document again. */
const KEPT_BYTES = 64 * 2 ** 20;
/**
 * Blocks of a file up to which it is live. Blender writes one for every weighted vertex, so a rigged character has
 * a million, and each change then costs a second (README.md).
 */
const MAX_BLOCKS = 150_000;
/** Blender leaves a document no agent worked in for this long: it holds far more memory than the document. */
const ENGINE_FOR = 3 * 60_000;
const COLORS = ["#e8590c", "#1c7ed6", "#2f9e44", "#ae3ec9", "#f08c00", "#0c8599", "#e03131", "#6741d9"];

let program = null;
let spare = null;
let modules = {};
let commands = [];
let hosted = false;
/** Takes the compiled program and starts a Blender at once, so the first document finds one running. */
export const initSync = ({ module, python = {}, commands: known = [] }) => {
  program = module;
  modules = python;
  commands = known;
};
const startEngine = () => {
  const engine = spare ?? new Engine(program, modules);
  spare = null;
  return engine;
};
/** ROSSA's host calls this in a worker it keeps ready. */
export const prewarm = () => {
  hosted = true;
  spare ??= new Engine(program, modules);
  return spare.ready;
};

const encode = (body) => (worthPacking(body) ? framesOf(gzipSync(body, { level: 1 }), true) : framesOf(body, false));
const decode = ({ body, gzipped }) => (gzipped ? new Uint8Array(gunzipSync(body, { maxOutputLength: 2 ** 30 })) : body);

const ZSTD = 0xfd2fb528;
const GZIP = 0x8b1f;
/** A .blend out of its compression: gzip of older Blenders, or a row of zstd frames with a table of their sizes. */
const inflate = (bytes) => {
  if (bytes.length < 12) throw new Error("the file is empty or cut short");
  const file = Buffer.from(bytes.buffer, bytes.byteOffset, bytes.length);
  if (file.readUInt16LE(0) === GZIP) return new Uint8Array(gunzipSync(file));
  if (file.readUInt32LE(0) !== ZSTD) return bytes;
  if (file.readUInt32LE(file.length - 4) !== 0x8f92eab1) return new Uint8Array(zstdDecompressSync(file));
  const count = file.readUInt32LE(file.length - 9);
  const table = file.length - 9 - 8 * count;
  const parts = [];
  for (let i = 0, at = 0; i < count; i++) {
    const size = file.readUInt32LE(table + 8 * i);
    parts.push(zstdDecompressSync(file.subarray(at, at + size)));
    at += size;
  }
  return new Uint8Array(Buffer.concat(parts));
};
const deflate = (bytes) => new Uint8Array(zstdCompressSync(bytes, { params: { [constants.ZSTD_c_compressionLevel]: 1, [constants.ZSTD_c_contentSizeFlag]: 1, [constants.ZSTD_c_checksumFlag]: 1 } }));

/** The file's datablocks when this build wrote it; null for one only Blender can bring up to date. */
const readOwn = (bytes) => {
  let file;
  try {
    file = readFile(bytes);
  } catch (error) {
    // Another computer's or version's file starts otherwise. One of ours that is damaged does not go to Blender.
    if (bytes[7] === 95 && bytes[8] === 118) throw error;
    return null;
  }
  if (!same(file.format.padded(), format.padded())) return null;
  return { ...file, format };
};
const tooHeavy = (blocks) => {
  // ROSSA opens the file the usual way on this error.
  const error = new Error(`its rig or its contents have ${blocks.toLocaleString("en")} parts, more than the ${MAX_BLOCKS.toLocaleString("en")} a live 3D document keeps up with`);
  error.usual = true;
  return error;
};

const stopped = (reason) => new WebAssembly.RuntimeError(reason);
const exportsOf = (engine, answer) => {
  if (!Array.isArray(answer?.exports)) return answer;
  return {
    ...answer,
    exports: answer.exports.map((path) => ({ name: path.slice(path.lastIndexOf("/") + 1), path, dataBase64: Buffer.from(engine.side.read(path)).toString("base64") })),
  };
};

export class LiveCore {
  /** Opens a file this build wrote. Any other goes through `open`, which needs Blender. */
  constructor(bytes, name, token, source) {
    const file = bytes instanceof Uint8Array ? readOwn(inflate(bytes.length > 0 ? bytes : (source ?? bytes))) : bytes;
    if (file === null) throw new Error("another version of Blender wrote this file");
    if (file.blocks > MAX_BLOCKS) throw tooHeavy(file.blocks);
    this.name = name;
    this.token = token;
    this.session = crypto.randomUUID();
    this.order = 0;
    this.shell = shellOf(file);
    this.document = documentOf(file);
    for (const entry of this.document.values()) entry.seq = 0;
    /** Each client's last ordered change, by its id and secret: one sent again is not ordered twice. */
    this.clients = new Map();
    this.seats = new Map();
    this.nextSeat = 1;
    this.out = [];
    this.records = [];
    this.log = [];
    this.logged = 0;
    this.past = new Map();
    this.pastOrder = [];
    this.pastBytes = 0;
    this.engine = null;
    this.follower = new Follower();
    /** What the core's Blender holds, and which datablocks have moved on since. */
    this.have = null;
    this.behind = new Set();
    this.work = Promise.resolve();
    this.saved = null;
    this.idle = null;
    this.asked = 0;
    /** What viewers draw (view.mjs): the shapes they may need, by hash, and datablocks changed since the last look. */
    this.shapes = new Map();
    this.unseen = new Set();
    this.looking = null;
    this.lastView = null;
    if (hosted) this.rest();
  }

  rest() {
    clearTimeout(this.idle);
    this.idle = setTimeout(() => {
      // A viewer draws what this Blender works out, so it stays while anyone watches.
      if (this.viewers().length > 0) return this.rest();
      (this.engine ?? spare)?.stop();
      this.engine = spare = this.have = null;
      this.behind.clear();
      this.follower = new Follower();
    }, ENGINE_FOR);
  }

  /**
   * Opens any .blend. Blender reads one of another version and writes it as this build does; a file beside
   * (`bytes`, the copy the editor saves to) goes before the one it was made from.
   */
  static async open(bytes, name, token, source) {
    const given = inflate(bytes.length > 0 ? bytes : (source ?? bytes));
    const own = readOwn(given);
    if (own !== null) return new LiveCore(own, name, token);
    const engine = startEngine();
    await engine.ready;
    engine.side.write("/tmp/rossa/live/open.blend", given);
    let out;
    try {
      ({ out } = await engine.side.ask({ op: "open", path: "/tmp/rossa/live/open.blend", name: fileName(name) }));
    } catch (error) {
      if (engine.stopped !== null) throw error;
      throw new Error(`Blender could not read it: ${String(error.message).trim().split("\n").at(-1)}`);
    }
    const written = new Uint8Array(engine.side.readOnce(out.path));
    const file = readFile(written);
    const core = new LiveCore({ ...file, format }, name, token);
    core.engine = engine;
    core.have = new Map(core.document);
    core.follower.take(written, core.have);
    return core;
  }

  link(address) {
    return `rossa-live://${address}/${this.token}`;
  }

  seq() {
    return this.order;
  }

  take() {
    // The host's worker gives each buffer away, and one frame goes to many and stays in the log.
    return this.out.splice(0).map((each) => (typeof each === "number" ? each : each.slice()));
  }

  send(seat, body) {
    for (const frame of encode(body)) this.out.push(seat, frame);
  }

  // ---- Participants --------------------------------------------------------------------------------------------

  connect() {
    const seat = this.nextSeat++;
    this.seats.set(seat, { seat, who: `s${seat}`, joiner: new Joiner(), client: null, agent: false, select: [], point: null });
    return seat;
  }

  leave(seat) {
    const held = this.seats.get(seat);
    if (held === undefined) return;
    this.seats.delete(seat);
    if (held.view) return;
    this.tellOthers(seat, pack({ t: "left", who: held.who }));
  }

  agent(name) {
    const seat = this.nextSeat++;
    const held = { seat, who: `s${seat}`, agent: true, name, color: COLORS[seat % COLORS.length], client: `agent-${this.session}-${seat}`, select: [], point: null };
    this.seats.set(seat, held);
    this.tellPresence(held);
    return seat;
  }

  tellOthers(seat, body) {
    const frames = encode(body);
    for (const other of this.seats.values()) {
      if (other.seat === seat || other.agent || other.view || other.client === null) continue;
      for (const frame of frames) this.out.push(other.seat, frame);
    }
  }

  presenceOf({ who, name, agent, color, select, point }) {
    return { who, name, agent, color, select, point };
  }

  tellPresence(held) {
    this.tellOthers(held.seat, pack({ t: "presence", ...this.presenceOf(held) }));
  }

  receive(seat, bytes) {
    const held = this.seats.get(seat);
    if (held === undefined || held.agent) throw new Error("that connection left");
    const whole = held.joiner.add(bytes);
    if (whole === null || held.refused) return;
    const message = unpack(decode(whole));
    const { head } = message;
    if (held.client === null && head.t !== "hello") throw new Error("a connection starts with its hello");
    if (held.view) return;
    switch (head.t) {
      case "hello":
        this.hello(held, head);
        return;
      case "presence":
        held.select = Array.isArray(head.select) ? head.select.filter((each) => typeof each === "string").slice(0, 64) : [];
        held.point = Array.isArray(head.point) && head.point.length === 3 && head.point.every(Number.isFinite) ? head.point : null;
        this.tellPresence(held);
        return;
      case "change":
        this.change(held, message);
        return;
    }
    throw new Error(`a message of an unknown kind (${head.t})`);
  }

  hello(held, head) {
    const refuse = (reason) => {
      held.refused = true;
      this.send(held.seat, pack({ t: "refused", reason }));
    };
    if (head.token !== this.token) return refuse("This panel has no invitation to the live document.");
    if (head.view === true) return this.watch(held);
    if (head.build !== build) {
      return refuse("This 3D editor is another version than the one that holds the file. Close the file and open it again to get the new one.");
    }
    if (typeof head.client !== "string" || typeof head.secret !== "string") throw new Error("a hello names no client");
    const known = this.clients.get(head.client);
    if (known !== undefined && known.secret !== null && known.secret !== head.secret) return refuse("Another panel has this name in the live document.");
    for (const other of this.seats.values()) if (other.client === head.client) this.leave(other.seat);
    const client = known ?? { secret: head.secret, last: 0, n: this.clients.size + 1 };
    client.secret = head.secret;
    this.clients.set(head.client, client);
    held.client = head.client;
    held.name = typeof head.name === "string" && head.name ? head.name.slice(0, 64) : `Person ${client.n}`;
    held.color = COLORS[(client.n - 1) % COLORS.length];
    const peers = [...this.seats.values()].filter((other) => other !== held && !other.view && other.client !== null).map((other) => this.presenceOf(other));
    const welcome = { t: "welcome", session: this.session, last: client.last, who: held.who, peers };
    const first = this.log[0]?.seq ?? this.order + 1;
    if (head.session === this.session && head.seq >= first - 1 && head.seq <= this.order) {
      // It was here a moment ago: only what it missed.
      this.send(held.seat, pack({ ...welcome, seq: head.seq }));
      for (const each of this.log) if (each.seq > head.seq) for (const frame of each.frames) this.out.push(held.seat, frame);
    } else {
      this.send(held.seat, pack({ ...welcome, seq: this.order }, [writeFile(this.shell, this.document)]));
    }
    this.tellPresence(held);
  }

  /** A version of a datablock a participant made its change on; null when it is not kept any more. */
  version(key, seq) {
    const now = this.document.get(key);
    if (now?.seq === seq) return now;
    return this.past.get(key)?.find((entry) => entry.seq === seq) ?? null;
  }

  change(held, message) {
    const { head } = message;
    const client = this.clients.get(held.client);
    if (!Number.isInteger(head.id) || !Array.isArray(head.entries) || !Array.isArray(head.gone) || !head.gone.every((key) => typeof key === "string")) {
      throw new Error("a change is not readable");
    }
    // Ordered before its connection went; the log or the welcome told it so.
    if (head.id <= client.last) return;
    const parts = [...message.parts];
    const changed = [];
    for (const each of head.entries) {
      const read = readEntry(format, each, parts, (key, seq) => this.version(key, seq));
      if (read === null) return this.send(held.seat, pack({ t: "again", id: head.id }));
      changed.push(read);
    }
    const result = orderChange(format, this.document, { changed, removed: head.gone });
    client.last = head.id;
    this.commit(held, head.id, result, new Map(changed.map(({ entry }) => [entry.key, entry])));
  }

  // ---- The order ------------------------------------------------------------------------------------------------

  /** Puts an ordered change in the document, the journal and everyone's hands. `sent` is what its maker has. */
  commit(held, id, { puts, gone, notes, lost, renames }, sent) {
    const before = this.document;
    const by = held.client;
    const seq = ++this.order;
    const everyone = writeChange({ t: "changed", seq, by, id }, before, puts, gone);
    const frames = encode(everyone);
    this.records.push(everyone);
    this.log.push({ seq, frames });
    this.logged += everyone.length;
    while (this.logged > KEPT_BYTES && this.log.length > 1) this.logged -= this.log.shift().frames.reduce((sum, frame) => sum + frame.length, 0);
    for (const other of this.seats.values()) {
      if (other === held || other.agent || other.view || other.client === null) continue;
      for (const frame of frames) this.out.push(other.seat, frame);
    }
    if (!held.agent) {
      // Its maker has most of it: only what came out otherwise goes back.
      const parts = [];
      const entries = [...puts.values()].map((entry) => {
        const mine = sent.get(entry.key);
        return mine && same(mine.bytes, entry.bytes) ? { k: entry.key, mine: true } : writeEntry(entry, before.get(entry.key), false, parts);
      });
      this.send(held.seat, pack({ t: "changed", seq, by, id, entries, gone, notes, lost, renames: Object.fromEntries(renames) }, parts));
    }
    for (const key of [...puts.keys(), ...gone]) this.keepVersion(before.get(key));
    for (const [key, entry] of puts) this.document.set(key, { ...entry, seq });
    for (const key of gone) this.document.delete(key);
    if (this.have !== null) for (const key of [...puts.keys(), ...gone, ...sent.keys()]) this.behind.add(key);
    for (const key of [...puts.keys(), ...gone]) this.unseen.add(key);
    this.look();
  }

  // ---- Viewers ---------------------------------------------------------------------------------------------------

  viewers() {
    return [...this.seats.values()].filter((held) => held.view && held.client !== null);
  }

  /** A seat that only watches: it gets shapes and matrices, never datablocks, and changes nothing. */
  watch(held) {
    held.view = true;
    held.client = `view-${this.session}-${held.seat}`;
    held.has = new Set();
    held.nodes = new Map();
    this.send(held.seat, pack({ t: "welcome", view: true, session: this.session, seq: this.order }));
    this.look();
  }

  /** Works out what viewers see once the changes before it are in the core's Blender, then tells each what it lacks. */
  look() {
    if (this.looking !== null || this.viewers().length === 0) return;
    this.looking = this.work
      .then(async () => {
        while (this.unseen.size > 0 || this.viewers().some((held) => held.seq === undefined)) {
          const seq = this.order;
          // Someone joining while nothing changed sees what the others see.
          if (this.unseen.size === 0 && this.lastView?.seq === seq && this.engine === this.lastView.engine) {
            this.showing(this.engine, this.lastView.answer, seq, 0);
            continue;
          }
          const changed = this.unseen.size > 0 && this.have !== null ? [...this.unseen] : null;
          this.unseen.clear();
          const engine = await this.caughtUp();
          const began = performance.now();
          const { answer } = await engine.side.ask({ op: "view", changed });
          this.lastView = { seq, engine, answer };
          this.showing(engine, answer, seq, performance.now() - began);
        }
      })
      .catch((error) => {
        for (const held of this.viewers()) this.send(held.seat, pack({ t: "told", text: `The view could not be worked out: ${String(error?.message ?? error).trim().split("\n").at(-1)}` }));
      })
      .finally(() => {
        this.looking = null;
        globalThis.rossaWake?.();
      });
    this.work = this.looking;
  }

  showing(engine, { nodes, meshes, back, camera }, seq, ms) {
    const known = new Map(meshes.map((mesh) => [mesh.g, mesh]));
    for (const mesh of meshes) {
      const path = `/tmp/rossa/view/${mesh.g}`;
      // A shape worked out again with the same hash is written again; the copy here is the same bytes.
      if (!this.shapes.has(mesh.g)) this.shapes.set(mesh.g, { ...mesh, bytes: new Uint8Array(engine.side.readOnce(path)) });
      else
        try {
          engine.side.module.FS.unlink(path);
        } catch {}
    }
    for (const g of this.shapes.keys()) if (!known.has(g)) this.shapes.delete(g);
    for (const held of this.viewers()) {
      const first = held.seq === undefined;
      const now = new Map(nodes.map((node) => [node.n, node]));
      const put = nodes.filter((node) => {
        const was = held.nodes.get(node.n);
        return was === undefined || was.g !== node.g || !sameList(was.m, node.m) || JSON.stringify(was.c) !== JSON.stringify(node.c);
      });
      const gone = [...held.nodes.keys()].filter((name) => !now.has(name));
      const shapes = [...new Set(put.map((node) => node.g))].filter((g) => !held.has.has(g)).map((g) => this.shapes.get(g));
      held.nodes = now;
      held.seq = seq;
      for (const shape of shapes) held.has.add(shape.g);
      for (const g of held.has) if (!known.has(g)) held.has.delete(g);
      if (!first && put.length + gone.length === 0) continue;
      const head = { t: "view", seq, first, back, camera, put, gone, shapes: shapes.map(({ bytes, ...rest }) => rest), ms: Math.round(ms) };
      this.send(held.seat, pack(head, shapes.map((shape) => shape.bytes)));
    }
  }

  keepVersion(entry) {
    if (entry === undefined) return;
    this.past.set(entry.key, [...(this.past.get(entry.key) ?? []), entry]);
    this.pastOrder.push(entry);
    this.pastBytes += entry.bytes.length;
    while (this.pastBytes > KEPT_BYTES && this.pastOrder.length > 0) {
      const old = this.pastOrder.shift();
      this.pastBytes -= old.bytes.length;
      const rest = this.past.get(old.key).filter((each) => each !== old);
      if (rest.length > 0) this.past.set(old.key, rest);
      else this.past.delete(old.key);
    }
  }

  digest() {
    return digestOf(this.document);
  }

  // ---- Staying -------------------------------------------------------------------------------------------------

  save() {
    if (this.saved?.seq !== this.order) this.saved = { seq: this.order, bytes: deflate(writeFile(this.shell, this.document)) };
    // The host's worker gives the bytes away.
    return this.saved.bytes.slice();
  }

  state() {
    const clients = [...this.clients].map(([id, { secret, last, n }]) => [id, secret, last, n]);
    return pack({ t: "state", build, session: this.session, seq: this.order, clients }, [this.save()]);
  }

  journal() {
    const records = this.records.splice(0);
    return records.length === 0 ? new Uint8Array(0) : pack({ t: "journal" }, records);
  }

  static restore(state, name, token) {
    const { head, parts } = unpack(state);
    if (head.t !== "state") throw new Error("it is not a live document's state");
    const core = new LiveCore(parts[0], name, token);
    core.session = head.session;
    core.order = head.seq;
    for (const entry of core.document.values()) entry.seq = head.seq;
    for (const [id, secret, last, n] of head.clients) core.clients.set(id, { secret, last, n });
    return core;
  }

  replay(journal) {
    for (const record of unpack(journal).parts) {
      const message = unpack(record);
      const { seq, by, id } = message.head;
      if (seq <= this.order) continue;
      if (seq !== this.order + 1) throw new Error("the journal does not lead on from the state");
      applyChange(format, this.document, message, seq);
      this.order = seq;
      // A client that joined after the state was taken is known by its changes; its next hello says its secret.
      if (!by.startsWith("agent-")) {
        const client = this.clients.get(by) ?? { secret: null, last: 0, n: this.clients.size + 1 };
        client.last = id;
        this.clients.set(by, client);
      }
    }
  }

  // ---- Agents --------------------------------------------------------------------------------------------------

  /** An agent's request. One at a time reaches Blender; everything else goes on meanwhile. */
  request(seat, method, text) {
    const held = this.seats.get(seat);
    if (held?.agent !== true) throw new Error("that agent left");
    const params = JSON.parse(text);
    if (method === "ui.inspect") throw new Error("This document has no window to inspect. document.inspect lists its objects, and python.run reads anything else.");
    // A core that only reads a file, as the harnesses' do, starts no Blender for it.
    if (!hosted && method !== "python.run" && method !== "ui.screenshot") return JSON.stringify(this.testRequest(held, method, params));
    if (method === "engine.commands") return JSON.stringify(commands);
    // Renders are one answer here, so there is never a job to follow or stop.
    if (method === "engine.execute" && (params.command === "jobs.list" || params.command === "jobs.cancel")) return JSON.stringify(params.command === "jobs.list" ? [] : null);
    if (method === "engine.execute" && typeof params.copyFrom === "number") return JSON.stringify(this.copyPart(held, params.copyFrom));
    clearTimeout(this.idle);
    this.asked++;
    const turn = this.work
      .then(() => this.ask(held, method, params))
      .finally(() => {
        if (--this.asked === 0) this.rest();
      });
    this.work = turn.catch(() => {});
    return turn.then((answer) => JSON.stringify(answer ?? null));
  }

  async ask(held, method, params) {
    const engine = await this.caughtUp();
    if (method === "document.inspect") return (await engine.side.ask({ op: "inspect" })).answer;
    if (method === "add") {
      const added = [];
      for (const { name, data } of params.files ?? []) {
        const path = `/work/${String(name).split("/").filter((part) => part && part !== "." && part !== "..").join("/")}`;
        engine.side.module.FS.mkdirTree(path.slice(0, path.lastIndexOf("/")));
        engine.side.write(path, new Uint8Array(Buffer.from(data, "base64")));
        added.push(path);
      }
      return { added };
    }
    if (method === "engine.execute" || method === "ui.screenshot") return this.command(held, engine, method, params);
    if (method !== "python.run") throw new Error(`Blender has no ${method}. ${ANSWERS}`);
    const reply = await engine.side.ask({ op: "run", code: String(params.code ?? ""), who: held.name });
    const notes = this.takeOwn(held, reply.out);
    held.select = reply.selected;
    this.tellPresence(held);
    const answer = exportsOf(engine, reply.answer);
    return notes.length > 0 ? { ...answer, note: `${notes.join(". ")}.` } : answer;
  }

  /** The harnesses' own commands, on the datablocks: a core that only reads a file starts no Blender. */
  testRequest(held, method, params) {
    const { command, params: own } = method === "engine.execute" ? params : { command: method, params };
    if (method === "rossa.executeAll") return { results: params.commands.map((step) => this.testRequest(held, "engine.execute", step)) };
    return testEdit(format, (key) => this.document.get(key), this.document, command, own ?? {}, (entries) => {
      const changed = entries.map((entry) => ({ entry, base: this.document.get(entry.key)?.bytes }));
      this.commit(held, 0, orderChange(format, this.document, { changed, removed: [] }), new Map());
    });
  }

  async command(held, engine, method, params) {
    const name = method === "engine.execute" ? params.command : method;
    if (method === "engine.execute" && !commands.some((each) => each.id === name)) throw new Error(`Blender has no ${name}. ${ANSWERS}`);
    const reply = await engine.side.ask({ op: "command", command: name, params: params.params, copy: params.copy, scene: params.scene });
    const notes = this.takeOwn(held, reply.out);
    const { answer } = reply;
    if (typeof answer?.png === "string") return { image_base64: Buffer.from(engine.side.read(answer.png)).toString("base64") };
    if (typeof answer?.copy === "string") {
      const { copy, ...rest } = answer;
      held.copy = deflate(forDesktop(new Uint8Array(engine.side.read(copy))));
      return { ...rest, copyBytes: held.copy.length };
    }
    const result = exportsOf(engine, answer);
    for (const each of answer?.exports ?? []) engine.side.module.FS.unlink(each);
    return notes.length > 0 ? { ...result, note: `${notes.join(". ")}.` } : result;
  }

  /** The scene for the Blender installed on this computer, part by part, as the editor's page hands it over. */
  copyPart(held, from) {
    const part = held.copy?.subarray(from, from + 4 * 2 ** 20) ?? new Uint8Array(0);
    if (held.copy !== undefined && from + part.length >= held.copy.length) held.copy = undefined;
    return { partBase64: Buffer.from(part).toString("base64") };
  }

  /** The core's Blender, holding the document as it stands now. */
  async caughtUp() {
    this.engine ??= startEngine();
    const { engine } = this;
    await engine.ready;
    if (engine.stopped !== null) throw stopped(engine.stopped);
    if (this.have === null) {
      const document = new Map(this.document);
      engine.side.write("/tmp/rossa/live/open.blend", writeFile(this.shell, document));
      this.have = document;
      this.behind.clear();
      const { out } = await engine.side.ask({ op: "open", path: "/tmp/rossa/live/open.blend", name: fileName(this.name) });
      this.follower.take(new Uint8Array(engine.side.readOnce(out.path)), document);
    }
    while (this.behind.size > 0) {
      const document = new Map(this.document);
      const keys = [...this.behind].filter((key) => document.has(key) && document.get(key) !== this.have.get(key));
      const gone = [...this.behind].filter((key) => !document.has(key) && this.have.has(key));
      this.behind.clear();
      if (keys.length + gone.length === 0) break;
      const { out } = await engine.side.take(planTake(this.shell, this.have, document, keys, gone), "Changes by others");
      for (const key of keys) this.have.set(key, document.get(key));
      for (const key of gone) this.have.delete(key);
      this.follower.take(new Uint8Array(engine.side.readOnce(out.path)), this.have);
    }
    return engine;
  }

  /** Orders what a script changed in the core's Blender. Returns what its agent should know. */
  takeOwn(held, out) {
    const { changed, removed } = this.follower.take(new Uint8Array(this.engine.side.readOnce(out.path)), this.have);
    if (changed.size + removed.length === 0) return [];
    const made = [...changed.values()].map((entry) => ({ entry, base: this.have.get(entry.key)?.bytes }));
    for (const entry of changed.values()) this.have.set(entry.key, entry);
    for (const key of removed) this.have.delete(key);
    this.follower.adopt(changed.keys());
    const result = orderChange(format, this.document, { changed: made, removed });
    if (result.puts.size + result.gone.length > 0) {
      this.commit(held, 0, result, changed);
      // Blender's own bytes are the document's now, so it is not behind on them.
      for (const entry of changed.values()) {
        const now = this.document.get(entry.key);
        if (now && same(now.bytes, entry.bytes)) {
          this.have.set(entry.key, now);
          this.behind.delete(entry.key);
        }
      }
    } else for (const key of changed.keys()) this.behind.add(key);
    return result.notes;
  }
}

const sameList = (a, b) => a.length === b.length && a.every((value, i) => value === b[i]);
const ANSWERS = "Blender answers python.run {code}, document.inspect, ui.screenshot, engine.commands, add and save, and the commands engine.commands lists.";
const fileName = (name) => name.replace(/[^A-Za-z0-9._-]/g, "_");
export const LivePanel = testPanel(build);
