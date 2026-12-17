/* SPDX-License-Identifier: GPL-2.0-or-later */
// What travels between a live document's host and its participants (README.md): a message is a head in JSON and
// the bytes it names, cut into frames so that a large document never holds up the connection that carries it.
import { checkSegment, concat, decodeDelta, encodeDelta, same } from "./blend.mjs";

const FRAME = 512 * 1024;
// Below this, starting a compressor costs more time than the bytes it saves.
const WORTH_PACKING = 32 * 1024;
const encoder = new TextEncoder();
const decoder = new TextDecoder();

/** A message as bytes: how long its head is, the head, and its parts. */
export const pack = (head, parts = []) => {
  const json = encoder.encode(JSON.stringify(parts.length > 0 ? { ...head, parts: parts.map((part) => part.length) } : head));
  const size = new Uint8Array(4);
  new DataView(size.buffer).setUint32(0, json.length, true);
  return concat([size, json, ...parts]);
};

export const unpack = (bytes) => {
  if (bytes.length < 4) throw new Error("a message is cut short");
  const length = new DataView(bytes.buffer, bytes.byteOffset, 4).getUint32(0, true);
  if (length > bytes.length - 4) throw new Error("a message is cut short");
  const head = JSON.parse(decoder.decode(bytes.subarray(4, 4 + length)));
  if (head === null || typeof head !== "object" || typeof head.t !== "string") throw new Error("a message has no kind");
  const parts = [];
  let at = 4 + length;
  for (const size of Array.isArray(head.parts) ? head.parts : []) {
    if (!Number.isInteger(size) || size < 0 || at + size > bytes.length) throw new Error("a message is cut short");
    parts.push(bytes.subarray(at, at + size));
    at += size;
  }
  return { head, parts };
};

/** A packed message as frames. Each starts with two flags: whether more of it follows, and whether it is gzip. */
export const framesOf = (body, gzipped) => {
  const out = [];
  for (let at = 0; at === 0 || at < body.length; at += FRAME) {
    const part = body.subarray(at, at + FRAME);
    const frame = new Uint8Array(part.length + 1);
    frame[0] = (at + FRAME < body.length ? 1 : 0) | (gzipped ? 2 : 0);
    frame.set(part, 1);
    out.push(frame);
  }
  return out;
};
export const worthPacking = (body) => body.length > WORTH_PACKING;

/** Puts frames together again. `add` gives a whole body with its last frame. */
export class Joiner {
  constructor(most = 2 ** 30) {
    this.parts = [];
    this.size = 0;
    this.most = most;
  }
  add(frame) {
    if (frame.length === 0 || frame[0] > 3) throw new Error("a frame is not one of this editor's");
    this.parts.push(frame.subarray(1));
    this.size += frame.length - 1;
    if (this.size > this.most) throw new Error("a message is too large");
    if (frame[0] & 1) return null;
    const body = this.parts.length === 1 ? this.parts[0] : concat(this.parts);
    this.parts = [];
    this.size = 0;
    return { body, gzipped: (frame[0] & 2) !== 0 };
  }
}

/**
 * One changed datablock on the wire. `base` is what it was made on: the version of `baseSeq` when the other side
 * has that one (`explicit` false), else its whole bytes go along.
 */
export const writeEntry = (entry, base, explicit, parts) => {
  const head = { k: entry.key, c: entry.code, a: entry.address };
  if (base === undefined) {
    parts.push(entry.bytes);
    return head;
  }
  const { ops, data } = encodeDelta(base.bytes, entry.bytes);
  parts.push(data);
  if (!explicit) return { ...head, b: base.seq, o: ops };
  parts.push(base.bytes);
  return { ...head, b: -1, o: ops };
};

/**
 * Reads what `writeEntry` wrote. `find(key, seq)` gives a version; null when it is not here any more, and then the
 * whole message is asked for again with its bases.
 */
export const readEntry = (format, head, parts, find) => {
  const { k: key, c: code, a: address, b, o: ops } = head;
  if (typeof key !== "string" || typeof code !== "string" || !Number.isInteger(address)) throw new Error("a change names no datablock");
  const data = parts.shift();
  if (data === undefined) throw new Error("a change is cut short");
  let base;
  let bytes;
  if (b === undefined) bytes = data.slice();
  else {
    if (!Array.isArray(ops) || !ops.every((op) => Array.isArray(op) && op.length <= 2 && op.every((n) => Number.isInteger(n) && n >= 0))) throw new Error("a change is not readable");
    if (b === -1) {
      const own = parts.shift();
      if (own === undefined) throw new Error("a change is cut short");
      base = own.slice();
      checkSegment(format, key, code, base);
    } else base = find(key, b)?.bytes ?? null;
    if (base === null) return null;
    bytes = decodeDelta(base, { ops, data });
  }
  checkSegment(format, key, code, bytes);
  return { entry: { key, code, address, bytes }, base };
};

/** Writes a change of the document as everyone else hears it: each datablock on the version before. */
export const writeChange = (head, before, puts, gone) => {
  const parts = [];
  const entries = [...puts.values()].map((entry) => writeEntry(entry, before.get(entry.key), false, parts));
  return pack({ ...head, entries, gone }, parts);
};

/** Puts such a change into a document in place. Returns the keys that changed. */
export const applyChange = (format, document, { head, parts }, seq) => {
  const left = [...parts];
  const puts = [];
  for (const each of head.entries) {
    // Its maker's own bytes stood as they were: they are not sent back.
    if (each.mine === true) continue;
    const read = readEntry(format, each, left, (key) => document.get(key));
    if (read === null) throw new Error(`a change of ${each.k} does not follow on`);
    puts.push(read.entry);
  }
  for (const entry of puts) document.set(entry.key, { ...entry, seq });
  for (const key of head.gone) document.delete(key);
  return puts.map((entry) => entry.key);
};

export { same };
