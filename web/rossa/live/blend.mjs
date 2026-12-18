/* SPDX-License-Identifier: GPL-2.0-or-later */
// A .blend as datablocks outside Blender: read, compared, merged and written by the host (Node) and by the
// editor's page with this one file (README.md).
//
// Since 5.0 Blender writes every address as an id that hangs on its datablock's name, so one content is the same
// bytes in any instance of one build. Everything here rests on that, and on both sides running the same build.

const HEAD = 20;
const encoder = new TextEncoder();
const decoder = new TextDecoder();
const fourcc = (code) => [...code.padEnd(4, "\0")].reduce((sum, c, i) => sum + c.charCodeAt(0) * 2 ** (8 * i), 0);
const DATA = fourcc("DATA");
const codeOf = (n) => String.fromCharCode(n & 255, (n >> 8) & 255, (n >> 16) & 255, n >>> 24).replace(/\0+$/, "");
const viewOf = (bytes) => new DataView(bytes.buffer, bytes.byteOffset, bytes.length);
const textAt = (bytes, at, max) => {
  let end = at;
  while (end < at + max && bytes[end]) end++;
  return decoder.decode(bytes.subarray(at, end));
};

export const concat = (parts) => {
  let size = 0;
  for (const part of parts) size += part.length;
  const out = new Uint8Array(size);
  let at = 0;
  for (const part of parts) {
    out.set(part, at);
    at += part.length;
  }
  return out;
};

const wordsOf = (bytes) => {
  const own = bytes.byteOffset % 4 === 0 ? bytes : bytes.slice();
  return new Uint32Array(own.buffer, own.byteOffset, own.length >> 2);
};
const native = typeof Buffer === "undefined" ? null : Buffer.compare;
export const same = (a, b) => {
  if (a === b) return true;
  if (a.length !== b.length) return false;
  if (native) return native(a, b) === 0;
  const x = wordsOf(a);
  const y = wordsOf(b);
  for (let i = 0; i < x.length; i++) if (x[i] !== y[i]) return false;
  for (let i = x.length * 4; i < a.length; i++) if (a[i] !== b[i]) return false;
  return true;
};

// ---- Addresses -------------------------------------------------------------------------------------------------

// XXH3 (64 bits, no seed), from which Blender makes a datablock's address: get_stable_pointer_hint_for_id in
// writefile.cc. A name is at most 257 bytes; past 240 the hash changes shape, and those get an address of our own.
// prettier-ignore
const SECRET = new Uint8Array([
  0xb8, 0xfe, 0x6c, 0x39, 0x23, 0xa4, 0x4b, 0xbe, 0x7c, 0x01, 0x81, 0x2c, 0xf7, 0x21, 0xad, 0x1c,
  0xde, 0xd4, 0x6d, 0xe9, 0x83, 0x90, 0x97, 0xdb, 0x72, 0x40, 0xa4, 0xa4, 0xb7, 0xb3, 0x67, 0x1f,
  0xcb, 0x79, 0xe6, 0x4e, 0xcc, 0xc0, 0xe5, 0x78, 0x82, 0x5a, 0xd0, 0x7d, 0xcc, 0xff, 0x72, 0x21,
  0xb8, 0x08, 0x46, 0x74, 0xf7, 0x43, 0x24, 0x8e, 0xe0, 0x35, 0x90, 0xe6, 0x81, 0x3a, 0x26, 0x4c,
  0x3c, 0x28, 0x52, 0xbb, 0x91, 0xc3, 0x00, 0xcb, 0x88, 0xd0, 0x65, 0x8b, 0x1b, 0x53, 0x2e, 0xa3,
  0x71, 0x64, 0x48, 0x97, 0xa2, 0x0d, 0xf9, 0x4e, 0x38, 0x19, 0xef, 0x46, 0xa9, 0xde, 0xac, 0xd8,
  0xa8, 0xfa, 0x76, 0x3f, 0xe3, 0x9c, 0x34, 0x3f, 0xf9, 0xdc, 0xbb, 0xc7, 0xc7, 0x0b, 0x4f, 0x1d,
  0x8a, 0x51, 0xe0, 0x4b, 0xcd, 0xb4, 0x59, 0x31, 0xc8, 0x9f, 0x7e, 0xc9, 0xd9, 0x78, 0x73, 0x64,
]);
const M64 = (1n << 64n) - 1n;
const [P1, P2, P3] = [0x9e3779b185ebca87n, 0xc2b2ae3d27d4eb4fn, 0x165667b19e3779f9n];
const [MX1, MX2] = [0x165667919e3779f9n, 0x9fb21c651e98df25n];
const rotl = (x, n) => ((x << n) | (x >> (64n - n))) & M64;
const fold = (a, b) => ((a * b) & M64) ^ ((a * b) >> 64n);
const avalanche = (h) => {
  h = ((h ^ (h >> 37n)) * MX1) & M64;
  return h ^ (h >> 32n);
};
const swap64 = (x) => {
  let out = 0n;
  for (let i = 0n; i < 8n; i++) out |= ((x >> (8n * i)) & 255n) << (56n - 8n * i);
  return out;
};
const xxh3 = (bytes) => {
  const input = viewOf(bytes);
  const secret = viewOf(SECRET);
  const n = bytes.length;
  const read = (view, at) => view.getBigUint64(at, true);
  const mix = (at, key) => fold(read(input, at) ^ read(secret, key), read(input, at + 8) ^ read(secret, key + 8));
  if (n <= 3) {
    const combined = (bytes[0] << 16) | (bytes[n >> 1] << 24) | bytes[n - 1] | (n << 8);
    let h = BigInt((combined ^ secret.getUint32(0, true) ^ secret.getUint32(4, true)) >>> 0);
    h = ((h ^ (h >> 33n)) * P2) & M64;
    h = ((h ^ (h >> 29n)) * P3) & M64;
    return h ^ (h >> 32n);
  }
  if (n <= 8) {
    const joined = BigInt(input.getUint32(n - 4, true)) + (BigInt(input.getUint32(0, true)) << 32n);
    let h = joined ^ read(secret, 8) ^ read(secret, 16);
    h ^= rotl(h, 49n) ^ rotl(h, 24n);
    h = (h * MX2) & M64;
    h = ((h ^ ((h >> 35n) + BigInt(n))) * MX2) & M64;
    return h ^ (h >> 28n);
  }
  if (n <= 16) {
    const low = read(input, 0) ^ read(secret, 24) ^ read(secret, 32);
    const high = read(input, n - 8) ^ read(secret, 40) ^ read(secret, 48);
    return avalanche((BigInt(n) + swap64(low) + high + fold(low, high)) & M64);
  }
  let sum = (BigInt(n) * P1) & M64;
  if (n <= 128) {
    for (let i = (n - 1) >> 5; i >= 0; i--) sum += mix(16 * i, 32 * i) + mix(n - 16 * (i + 1), 32 * i + 16);
    return avalanche(sum & M64);
  }
  for (let i = 0; i < 8; i++) sum += mix(16 * i, 16 * i);
  let end = mix(n - 16, 136 - 17);
  for (let i = 8; i < n >> 4; i++) end += mix(16 * i, 16 * (i - 8) + 3);
  return avalanche((avalanche(sum & M64) + end) & M64);
};
/** The address this 32-bit build gives a local datablock, by its name with its code ("OBCube"). */
export const addressOf = (key) => Number((xxh3(encoder.encode(key).slice(0, 240)) << 4n) & 0xffffffffn) || 16;

// ---- The file's own description of its structs (DNA) -----------------------------------------------------------

// Parts of a scene that one participant owns: windows, screens, workspaces, and what is linked from outside.
const OWN = new Set(["WM", "SN", "WS"]);
const NOT_ID = new Set(["DATA", "REND", "TEST", "GLOB", "DNA1", "USER", "ENDB"]);

export class Format {
  constructor(dna) {
    this.dna = dna;
    const view = viewOf(dna);
    let at = 8;
    const strings = () => {
      const out = [];
      const count = view.getInt32(at, true);
      at += 4;
      while (out.length < count) {
        const end = dna.indexOf(0, at);
        if (end < 0) throw new Error("the file's description ends early");
        out.push(decoder.decode(dna.subarray(at, end)));
        at = end + 1;
      }
      return out;
    };
    const aligned = () => {
      at = (at + 3) & ~3;
    };
    const names = strings();
    this.namesEnd = at;
    aligned();
    this.typesStart = at;
    at += 4;
    const types = strings();
    aligned();
    at += 4;
    const sizes = types.map((_, i) => view.getUint16(at + 2 * i, true));
    at += 2 * types.length;
    aligned();
    at += 4;
    const count = view.getInt32(at, true);
    at += 4;
    this.typesEnd = at;
    this.structs = [];
    this.byType = new Map();
    for (let i = 0; i < count; i++) {
      const type = view.getUint16(at, true);
      const total = view.getUint16(at + 2, true);
      at += 4;
      const members = [];
      for (let j = 0; j < total; j++, at += 4) members.push([view.getUint16(at, true), view.getUint16(at + 2, true)]);
      this.byType.set(types[type], i);
      this.structs.push({ type: types[type], typeIndex: type, size: sizes[type], members });
    }
    this.end = at;
    this.names = names;
    this.types = types;
    this.sizes = sizes;
    this.alignments = new Map();
    this.leafCache = new Map();
    this.pointerCache = new Map();
    const id = this.offsets("ID");
    this.at = {
      id,
      base: this.offsets("Base"),
      layer: this.offsets("ViewLayer"),
      object: this.offsets("Object"),
      scene: this.offsets("Scene"),
      masks: this.offsets("CustomData_MeshMasks"),
      listed: this.offsets("CollectionObject"),
      modifier: this.offsets("ModifierData"),
      constraint: this.offsets("bConstraint"),
      library: this.offsets("Library"),
    };
    this.idSize = this.structs[this.byType.get("ID")].size;
    this.nameSize = 258;
  }

  isPointer(name) {
    return name[0] === "*" || name[0] === "(";
  }

  alignment(type) {
    const known = this.alignments.get(type);
    if (known) return known;
    const index = this.byType.get(this.types[type]);
    const found =
      index === undefined
        ? Math.min(Math.max(this.sizes[type], 1), 8)
        : this.structs[index].members.reduce(
            (most, [member, name]) => Math.max(most, this.isPointer(this.names[name]) ? 4 : this.alignment(member)),
            1,
          );
    this.alignments.set(type, found);
    return found;
  }

  /** Each member with its place. One struct of this build lacks its padding in the description, so places are aligned. */
  *membersOf(index) {
    let at = 0;
    for (const [type, name] of this.structs[index].members) {
      const full = this.names[name];
      const count = (full.match(/\[\d+\]/g) ?? []).reduce((product, size) => product * Number(size.slice(1, -1)), 1);
      const pointer = this.isPointer(full);
      const unit = pointer ? 4 : this.alignment(type);
      const size = pointer ? 4 : this.sizes[type];
      at = Math.ceil(at / unit) * unit;
      yield { at, size, count, pointer, type: this.types[type], name: full.replace(/\[.*/, ""), full };
      at += size * count;
    }
  }

  offsets(type) {
    const out = {};
    const index = this.byType.get(type);
    if (index !== undefined) for (const member of this.membersOf(index)) out[member.name] = member.at;
    return out;
  }

  /** Every value of a struct, nested structs opened: {at, size, name, pointer, list}. */
  leaves(index) {
    const known = this.leafCache.get(index);
    if (known) return known;
    const out = [];
    this.leafCache.set(index, out);
    for (const member of this.membersOf(index)) {
      const inner = member.pointer ? undefined : this.byType.get(member.type);
      for (let i = 0; i < member.count; i++) {
        const at = member.at + i * member.size;
        if (member.pointer) out.push({ at, size: 4, name: member.name, pointer: true });
        else if (member.type.startsWith("ListBase")) out.push({ at, size: 8, name: member.name, list: true });
        else if (inner !== undefined) {
          for (const leaf of this.leaves(inner)) out.push({ ...leaf, at: at + leaf.at, nested: member.name });
        } else if (member.type === "char" && member.count > 1) {
          out.push({ at, size: member.count, name: member.name, chars: true });
          break;
        } else out.push({ at, size: member.size, name: member.name, float: member.type === "float" });
      }
    }
    return out;
  }

  /** What tells an item of this struct from its neighbours: its name fields, its pointers, its array index. */
  keyLeaves(index) {
    let known = this.keyCache?.get(index);
    if (known === undefined) {
      const leaves = this.leaves(index);
      known = {
        names: ["identifier", "name", "idname"].flatMap((want) => leaves.filter((each) => each.name === want && (each.chars || want === "identifier")).slice(0, 1)),
        pointers: leaves.slice(2).filter((leaf) => leaf.pointer),
        index: leaves.find((each) => each.name === "array_index"),
      };
      (this.keyCache ??= new Map()).set(index, known);
    }
    return known;
  }

  pointers(index) {
    let known = this.pointerCache.get(index);
    if (known === undefined) {
      known = Int32Array.from(this.leaves(index).flatMap((l) => (l.list ? [l.at, l.at + 4] : l.pointer ? [l.at] : [])));
      this.pointerCache.set(index, known);
    }
    return known;
  }

  /**
   * The description with the missing padding named, without which desktop Blender refuses the file
   * ("Invalid struct size in SDNA file"). The scene is not touched.
   */
  padded() {
    if (this.paddedDna) return this.paddedDna;
    const added = [];
    const table = [];
    const char = this.types.indexOf("char");
    for (let index = 0; index < this.structs.length; index++) {
      const { typeIndex, size, members } = this.structs[index];
      const out = [];
      let end = 0;
      let i = 0;
      const pad = (length) => {
        if (length <= 0) return;
        out.push(char, this.names.length + added.length);
        added.push(`_pad_web${added.length}[${length}]\0`);
      };
      for (const member of this.membersOf(index)) {
        pad(member.at - end);
        out.push(...members[i++]);
        end = member.at + member.size * member.count;
      }
      pad(size - end);
      table.push(typeIndex, out.length / 2, ...out);
    }
    if (added.length === 0) return (this.paddedDna = this.dna);
    const count = new Uint8Array(4);
    viewOf(count).setInt32(0, this.names.length + added.length, true);
    const names = concat([this.dna.subarray(12, this.namesEnd), encoder.encode(added.join(""))]);
    this.paddedDna = concat([
      this.dna.subarray(0, 8),
      count,
      names,
      new Uint8Array(-names.length & 3),
      this.dna.subarray(this.typesStart, this.typesEnd),
      new Uint8Array(new Uint16Array(table).buffer),
      this.dna.subarray(this.end),
    ]);
    return this.paddedDna;
  }
}

// ---- Reading ---------------------------------------------------------------------------------------------------

/**
 * A file's datablocks, as they lie in it. Throws with the reason when it is not a whole, uncompressed file of this
 * 32-bit build.
 */
export const readFile = (bytes, known) => {
  if (bytes.length < 12 || decoder.decode(bytes.subarray(0, 9)) !== "BLENDER_v") {
    throw new Error("it is not an uncompressed .blend of this editor");
  }
  const view = viewOf(bytes);
  const raw = [];
  let dna = null;
  let dnaAt = 0;
  let glob = null;
  const preview = [];
  let ended = false;
  let blocks = 0;
  let segment = null;
  for (let at = 12; at + HEAD <= bytes.length;) {
    const tag = view.getUint32(at, true);
    const length = view.getUint32(at + 4, true);
    const end = at + HEAD + length;
    if (end > bytes.length) break;
    blocks++;
    if (tag === DATA) {
      if (segment) {
        segment.end = end;
        segment.blocks++;
      }
    } else {
      segment = null;
      const code = codeOf(tag);
      if (code === "ENDB") {
        ended = true;
        break;
      }
      if (code === "DNA1") {
        dna = bytes.subarray(at + HEAD, end);
        dnaAt = at;
      }
      else if (code === "GLOB") glob = bytes.subarray(at, end);
      else if (code === "REND" || code === "TEST") preview.push(bytes.subarray(at, end));
      else if (!NOT_ID.has(code)) {
        segment = { code, at, end, blocks: 1 };
        raw.push(segment);
      }
    }
    at = end;
  }
  if (!ended || dna === null || glob === null) throw new Error("the file ends early");
  const format = known && same(known.dna, dna) ? known : new Format(dna.slice());
  const { id } = format.at;
  const segments = new Map();
  for (const { code, at, end, blocks: count } of raw) {
    const top = at + HEAD;
    if (end - top < format.idSize && code !== "ID") throw new Error(`a ${code} datablock is cut short`);
    const name = textAt(bytes, top + id.name, format.nameSize);
    if (name.slice(0, 2) !== code && code !== "ID" && !OWN.has(code)) throw new Error(`a ${code} datablock has no name`);
    const library = view.getUint32(top + id["*lib"], true);
    const key = library ? `${name}@${library}` : name;
    segments.set(key, { key, code, library, address: view.getUint32(at + 8, true), bytes: bytes.subarray(at, end), blocks: count });
  }
  return { head: bytes.subarray(0, 12), glob, preview, format, segments, blocks, dnaAt };
};

const addressesOf = (segments) => {
  const out = new Set();
  for (const each of segments.values()) out.add(each.address);
  return out;
};

/** A datablock's blocks: {at, length (with its head), address, struct, count}. */
export const blocksOf = (bytes) => {
  const view = viewOf(bytes);
  const out = [];
  for (let at = 0; at < bytes.length;) {
    const length = view.getUint32(at + 4, true) + HEAD;
    out.push({ at, length, address: view.getUint32(at + 8, true), struct: view.getUint32(at + 12, true), count: view.getUint32(at + 16, true) });
    at += length;
  }
  return out;
};

/**
 * A datablock as every participant writes it: what belongs to one person cleared (what is selected and active, the
 * mode), and its own addresses numbered from the datablock's in the order they appear, since meshes number some of
 * theirs one apart from save to save. A datablock's address is a multiple of 16, as Blender gives each, and its own
 * blocks are 8 past one (`address + 16 * i - 8`), so an address in it never reads as both a datablock and one of
 * its own blocks.
 */
export const canonical = (format, segment, ids) => {
  const { at } = format;
  const bytes = segment.bytes.slice();
  const view = viewOf(bytes);
  let blocks = blocksOf(bytes);
  const top = HEAD;
  const type = (block) => format.structs[block.struct]?.type;
  const name = top + at.id.name;
  bytes.fill(0, name + encoder.encode(segment.key.split("@")[0]).length, name + format.nameSize);
  // Which library a datablock was appended from: taking a change in writes one.
  const weak = at.id["*library_weak_reference"];
  if (weak !== undefined) view.setUint32(top + weak, 0, true);
  const kept = blocks.filter((block) => block.struct === 0 || type(block) !== "LibraryWeakReference");
  if (segment.code === "OB") {
    view.setUint32(top + at.object.mode, 0, true);
    view.setUint16(top + at.object.base_flag, view.getUint16(top + at.object.base_flag, true) & ~1, true);
    // Taking a datablock in marks these as local, which means something only on a library override.
    if (!view.getUint32(top + at.id["*override_library"], true)) {
      for (const block of kept) {
        if (block.struct === 0) continue;
        const body = block.at + HEAD;
        const first = format.structs[block.struct].members[0];
        if (first && format.types[first[0]] === "ModifierData") {
          view.setUint32(body + at.modifier.flag, view.getUint32(body + at.modifier.flag, true) & ~1, true);
        } else if (type(block) === "bConstraint") {
          view.setUint16(body + at.constraint.flag, view.getUint16(body + at.constraint.flag, true) & ~(1 << 11), true);
        }
      }
    }
  }
  if (segment.code === "SC" || segment.code === "GR") {
    if (segment.code === "SC") {
      const masks = format.structs[format.byType.get("CustomData_MeshMasks")].size;
      bytes.fill(0, top + at.scene.customdata_mask, top + at.scene.customdata_mask + masks);
    }
    for (const block of kept) {
      const body = block.at + HEAD;
      if (type(block) === "Base") view.setUint16(body + at.base.flag, view.getUint16(body + at.base.flag, true) & ~1, true);
      else if (type(block) === "ViewLayer") {
        view.setUint32(body + at.layer["*basact"], 0, true);
        view.setUint32(body + at.layer["*active_collection"], 0, true);
      } else if (type(block) === "CollectionObject") {
        // The outliner's order, worked out by whoever draws it.
        for (const field of ["sort_index", "parented_sort_index"]) {
          if (at.listed[field] !== undefined) view.setInt32(body + at.listed[field], -1, true);
        }
      }
    }
  }
  renumber(format, bytes, kept, segment.address, ids);
  return kept.length === blocks.length
    ? bytes
    : concat(kept.map((block) => bytes.subarray(block.at, block.at + block.length)));
};

/** Calls `visit(at)` at every address a block holds: the pointers of its structs, or a whole list of pointers. */
const visitPointers = (format, view, block, known, visit) => {
  const body = block.at + HEAD;
  const end = block.at + block.length;
  if (block.struct > 0) {
    const pointers = format.pointers(block.struct);
    if (pointers.length === 0) return;
    const { size } = format.structs[block.struct];
    for (let at = body; at + size <= end; at += size) for (const p of pointers) visit(at + p);
    return;
  }
  const length = end - body;
  if (length % 4 !== 0) return;
  let any = false;
  for (let at = body; at < end; at += 4) {
    const value = view.getUint32(at, true);
    if (value === 0) continue;
    if (!known(value)) return;
    any = true;
  }
  if (any) for (let at = body; at < end; at += 4) visit(at);
};

const renumber = (format, bytes, blocks, address, ids, keep = false) => {
  const view = viewOf(bytes);
  const map = new Map();
  let next = (address - 8) >>> 0;
  for (const block of blocks) {
    if (block.at === 0 || map.has(block.address)) continue;
    next = (next + 16) >>> 0;
    map.set(block.address, next);
  }
  const known = keep ? (value) => map.has(value) || value !== 0 : (value) => map.has(value) || ids.has(value);
  const visit = (at) => {
    const value = view.getUint32(at, true);
    if (value === 0) return;
    const to = map.get(value);
    if (to !== undefined) view.setUint32(at, to, true);
    else if (!keep && !ids.has(value)) view.setUint32(at, 0, true);
  };
  for (const block of blocks) visitPointers(format, view, block, known, visit);
  for (const block of blocks) if (block.at > 0) view.setUint32(block.at + 8, map.get(block.address), true);
};

/** The shared document of a file: its datablocks in their canonical form, by key ("OBCube"). */
export const documentOf = (file) => {
  const ids = addressesOf(file.segments);
  const out = new Map();
  for (const [key, segment] of file.segments) {
    if (OWN.has(segment.code)) continue;
    out.set(key, { key, code: segment.code, address: segment.address, bytes: canonical(file.format, segment, ids) });
  }
  return out;
};

/** What a file adds around the document to be a file again: its windows, its settings and its description. */
export const shellOf = (file) => ({
  head: file.head.slice(),
  // The scenes' render info and the thumbnail file browsers show. Only Blender with a window draws them, so a saved
  // file carries the ones it was opened with.
  preview: file.preview.map((block) => block.slice()),
  glob: file.glob.slice(),
  format: file.format,
  own: [...file.segments.values()].filter((s) => OWN.has(s.code)).map((s) => s.bytes.slice()),
});

/**
 * Follows one Blender's writes of its file. `take` gives what changed since the last one, in canonical form; a
 * datablock whose bytes are as they were costs one comparison.
 */
export class Follower {
  constructor() {
    this.segments = new Map();
    /** Canonical bytes by key, kept only where a participant's Blender writes other bytes than the document's. */
    this.written = new Map();
    this.format = undefined;
  }

  take(bytes, document) {
    const file = readFile(bytes, this.format);
    this.format = file.format;
    let ids = null;
    const changed = new Map();
    const removed = [];
    for (const [key, segment] of file.segments) {
      if (OWN.has(segment.code)) continue;
      const before = this.segments.get(key);
      if (before && same(before.bytes, segment.bytes)) continue;
      ids ??= addressesOf(file.segments);
      const now = canonical(file.format, segment, ids);
      const was = this.written.get(key) ?? document.get(key)?.bytes;
      if (before && was && same(was, now)) continue;
      changed.set(key, { key, code: segment.code, address: segment.address, bytes: now });
    }
    for (const key of this.segments.keys()) if (!file.segments.has(key)) removed.push(key);
    this.segments = file.segments;
    for (const [key, entry] of changed) {
      const there = document.get(key);
      if (there && same(there.bytes, entry.bytes)) this.written.delete(key);
      else this.written.set(key, entry.bytes);
    }
    for (const key of removed) this.written.delete(key);
    return { file, changed, removed };
  }

  /** These bytes of its own are what the document is compared with from now on. */
  adopt(keys) {
    for (const key of keys) this.written.delete(key);
  }
}

// ---- Differences -----------------------------------------------------------------------------------------------

const GRAIN = 64;
/** Runs of changed 64-byte pieces of two ranges of one length. */
const changedRuns = (a, b, push) => {
  const x = wordsOf(a);
  const y = wordsOf(b);
  const step = GRAIN / 4;
  let run = -1;
  for (let at = 0; at < x.length; at += step) {
    const end = Math.min(at + step, x.length);
    let differs = false;
    for (let i = at; i < end; i++) if (x[i] !== y[i]) differs = true;
    if (differs && run < 0) run = at * 4;
    else if (!differs && run >= 0) {
      push(run, at * 4);
      run = -1;
    }
  }
  let tail = false;
  for (let i = x.length * 4; i < a.length; i++) if (a[i] !== b[i]) tail = true;
  if (tail || run >= 0) push(run >= 0 ? run : x.length * 4, a.length);
};

/** `bytes` as pieces of `base` and new ones. */
export const encodeDelta = (base, bytes) => {
  const before = blocksOf(base);
  const byAddress = new Map(before.map((block) => [block.address, block]));
  // A datablock that gained a block has its later ones renumbered: a large array is found again by what it holds.
  const bySize = new Map();
  for (const block of before) if (block.length > 1024) bySize.set(block.length, [...(bySize.get(block.length) ?? []), block]);
  const ops = [];
  const parts = [];
  const add = (part) => {
    if (part.length === 0) return;
    const last = ops.at(-1);
    if (last && last.length === 1) last[0] += part.length;
    else ops.push([part.length]);
    parts.push(part);
  };
  const copy = (at, length) => {
    if (length === 0) return;
    const last = ops.at(-1);
    if (last && last.length === 2 && last[0] + last[1] === at) last[1] += length;
    else ops.push([at, length]);
  };
  const body = (from, block) => from.subarray(block.at + HEAD, block.at + block.length);
  for (const block of blocksOf(bytes)) {
    const mine = bytes.subarray(block.at, block.at + block.length);
    let from = byAddress.get(block.address);
    if (block.length > 1024 && (from?.length !== block.length || !same(body(base, from), body(bytes, block)))) {
      const alike = bySize.get(block.length) ?? [];
      from = alike.find((each) => same(body(base, each), body(bytes, block))) ?? (from?.length === block.length ? from : alike[0]);
    }
    if (from?.length !== block.length) {
      add(mine);
      continue;
    }
    let done = 0;
    changedRuns(base.subarray(from.at, from.at + from.length), mine, (start, end) => {
      copy(from.at + done, start - done);
      add(mine.subarray(start, end));
      done = end;
    });
    copy(from.at + done, block.length - done);
  }
  return { ops, data: concat(parts) };
};

export const decodeDelta = (base, { ops, data }) => {
  const parts = [];
  let at = 0;
  for (const op of ops) {
    if (op.length === 1) {
      parts.push(data.subarray(at, at + op[0]));
      at += op[0];
    } else {
      if (op[0] + op[1] > base.length) throw new Error("a change does not fit what it was made on");
      parts.push(base.subarray(op[0], op[0] + op[1]));
    }
  }
  return concat(parts);
};

/** Checks that bytes are one datablock of this code before they join the document. */
export const checkSegment = (format, key, code, bytes) => {
  const fail = () => {
    throw new Error(`${key} is not a whole datablock`);
  };
  if (bytes.length < HEAD + format.idSize) fail();
  const view = viewOf(bytes);
  if (codeOf(view.getUint32(0, true)) !== code || OWN.has(code) || NOT_ID.has(code)) fail();
  let at = 0;
  for (; at + HEAD <= bytes.length; at += HEAD + view.getUint32(at + 4, true)) {
    if (at > 0 && view.getUint32(at, true) !== DATA) fail();
    if (view.getUint32(at + 12, true) >= format.structs.length) fail();
  }
  if (at !== bytes.length) fail();
  if (textAt(bytes, HEAD + format.at.id.name, format.nameSize) !== key.split("@")[0]) fail();
};

// ---- Merging ---------------------------------------------------------------------------------------------------

/** A datablock as a graph: which block each address leads to. */
class Graph {
  constructor(format, bytes) {
    this.format = format;
    this.bytes = bytes;
    this.view = viewOf(bytes);
    this.blocks = blocksOf(bytes);
    this.index = new Map(this.blocks.map((block, i) => [block.address, i]));
  }
  word(at) {
    return this.view.getUint32(at, true);
  }
  /** The block an address leads to, -1 for none of this datablock's. */
  to(value) {
    return value === 0 ? -1 : (this.index.get(value) ?? -1);
  }
  body(i) {
    const block = this.blocks[i];
    return this.bytes.subarray(block.at + HEAD, block.at + block.length);
  }
  /** The blocks of a linked list: every item of one starts with its next and its previous. */
  list(at) {
    const out = [];
    const seen = new Set();
    for (let i = this.to(this.word(at)); i >= 0 && !seen.has(i); i = this.to(this.word(this.blocks[i].at + HEAD))) {
      seen.add(i);
      out.push(i);
    }
    return out;
  }
  /** What tells an item from its neighbours: its name, or else the named things it points at. */
  keyOf(i, deep = true) {
    const { struct, at } = this.blocks[i];
    if (struct === 0) return null;
    const { names, pointers, index } = this.format.keyLeaves(struct);
    for (const leaf of names) {
      const value = leaf.chars ? textAt(this.bytes, at + HEAD + leaf.at, leaf.size) : String(this.view.getInt32(at + HEAD + leaf.at, true));
      if (value !== "") return `${struct}:${value}`;
    }
    if (!deep) return null;
    const parts = [];
    for (const leaf of pointers) {
      const value = this.word(at + HEAD + leaf.at);
      const inner = this.to(value);
      if (value === 0) continue;
      if (inner < 0) parts.push(value);
      else if (this.blocks[inner].struct > 0) parts.push(this.keyOf(inner, false) ?? "");
      else if (leaf.name === "*rna_path") parts.push(textAt(this.bytes, this.blocks[inner].at + HEAD, 4096));
    }
    if (index) parts.push(this.view.getInt32(at + HEAD + index.at, true));
    return `${struct}:${parts.join("|")}`;
  }
  keys(items) {
    const seen = new Map();
    return items.map((i) => {
      const key = i < 0 ? "null" : (this.keyOf(i) ?? `raw`);
      const times = seen.get(key) ?? 0;
      seen.set(key, times + 1);
      return `${key}#${times}`;
    });
  }
}

/** Which block of `to` is each block of `from`, -1 for one that is gone; followed from the datablock down. */
const matchBlocks = (from, to) => {
  const there = new Int32Array(from.blocks.length).fill(-1);
  const back = new Int32Array(to.blocks.length).fill(-1);
  const queue = [];
  const pair = (i, j) => {
    if (i < 0 || j < 0 || there[i] >= 0 || back[j] >= 0 || from.blocks[i].struct !== to.blocks[j].struct) return;
    there[i] = j;
    back[j] = i;
    queue.push(i);
  };
  const pairAll = (a, b) => {
    const places = new Map(to.keys(b).map((key, k) => [key, b[k]]));
    from.keys(a).forEach((key, k) => pair(a[k], places.get(key) ?? -1));
  };
  pair(0, 0);
  for (let next = 0; next < queue.length; next++) {
    const i = queue[next];
    const a = from.blocks[i];
    const b = to.blocks[there[i]];
    if (a.struct === 0) continue;
    const { size } = from.format.structs[a.struct];
    const leaves = from.format.leaves(a.struct);
    // An item's neighbours are found through its list, by what it is, never by where it stands.
    const linked = isListed(leaves);
    for (let e = 0; (e + 1) * size <= Math.min(a.length, b.length) - HEAD; e++) {
      const x = a.at + HEAD + e * size;
      const y = b.at + HEAD + e * size;
      for (const [n, leaf] of leaves.entries()) {
        if (leaf.list) pairAll(from.list(x + leaf.at), to.list(y + leaf.at));
        else if (leaf.pointer && !(linked && n < 2)) {
          const p = from.to(from.word(x + leaf.at));
          const q = to.to(to.word(y + leaf.at));
          pair(p, q);
          if (p >= 0 && q >= 0 && leaf.name.startsWith("**")) pairAll(pointersIn(from, p), pointersIn(to, q));
        }
      }
    }
  }
  return { there, back };
};
/** The blocks a list of pointers leads to; what leads out of the datablock is left out. */
const pointersIn = (graph, i) => valuesIn(graph, i).map((value) => graph.to(value)).filter((each) => each >= 0);
const valuesIn = (graph, i) => {
  const { at, length } = graph.blocks[i];
  const out = [];
  for (let p = at + HEAD; p + 4 <= at + length; p += 4) out.push(graph.word(p));
  return out;
};

/**
 * One order of two edited lists: `later`'s, with what `first` added after its neighbour and without what it removed.
 * The order is linked both ways, so each addition goes in after its neighbour in a step, however long the list.
 */
const mergeOrder = (base, first, later) => {
  const inBase = new Set(base);
  const inFirst = new Set(first);
  const inLater = new Set(later);
  const stays = (key) => (inBase.has(key) ? inFirst.has(key) && inLater.has(key) : true);
  const common = base.filter((key) => inFirst.has(key) && inLater.has(key));
  const keeps = (list) => {
    let n = 0;
    for (const key of list) if (inBase.has(key) && stays(key) && common[n++] !== key) return false;
    return n === common.length;
  };
  // Only the earlier one moved things around: its order is the one to add to.
  const firstLeads = !keeps(first) && keeps(later);
  const [lead, other] = firstLeads ? [first, later] : [later, first];
  const start = {};
  const next = new Map();
  const prev = new Map();
  let last = start;
  for (const key of lead) {
    if (!stays(key)) continue;
    next.set(last, key);
    prev.set(key, last);
    last = key;
  }
  other.forEach((key, i) => {
    if (inBase.has(key) || prev.has(key)) return;
    let after = start;
    for (let before = i - 1; before >= 0; before--) {
      if (!prev.has(other[before])) continue;
      after = other[before];
      break;
    }
    // Two things added at the same place: the earlier change's stays first, since others already saw it there.
    if (!firstLeads) while (after !== start && !inBase.has(after) && !inFirst.has(after)) after = prev.get(after);
    else for (let then = next.get(after); then !== undefined && !inBase.has(then) && !inLater.has(then); then = next.get(after)) after = then;
    const then = next.get(after);
    next.set(after, key);
    prev.set(key, after);
    if (then !== undefined) {
      next.set(key, then);
      prev.set(then, key);
    }
  });
  const out = [];
  for (let key = next.get(start); key !== undefined; key = next.get(key)) out.push(key);
  return out;
};

const [LATER, FIRST, BOTH] = [0, 1, 2];
/** Who one value of a struct comes from: the later change's, the earlier's, or the later's though both changed it. */
const valueOf = (leaf, B, p, F, q, L, r) => {
  let byFirst = false;
  let byLater = false;
  let alike = true;
  for (let i = 0; i < leaf.size; i++) {
    const was = B.bytes[p + leaf.at + i];
    const now = F.bytes[q + leaf.at + i];
    const then = L.bytes[r + leaf.at + i];
    if (was !== now) byFirst = true;
    if (was !== then) byLater = true;
    if (now !== then) alike = false;
  }
  if (!byFirst || alike) return LATER;
  if (byLater && leaf.float) {
    // Dragging in a view also writes the axes it did not move along, off by the rounding of its arithmetic.
    const [was, now, then] = [B.view.getFloat32(p + leaf.at, true), F.view.getFloat32(q + leaf.at, true), L.view.getFloat32(r + leaf.at, true)];
    if (Math.abs(then - was) <= 1e-5 * Math.max(1, Math.abs(was))) byLater = false;
    else if (Math.abs(now - was) <= 1e-5 * Math.max(1, Math.abs(was))) return LATER;
  }
  return byLater ? BOTH : FIRST;
};

const COUNT = /^tot|num$/;
// How many points, edges and faces a shape has. Its arrays go by these, so two people's arrays mix only while they
// agree on them.
const SHAPE = /^(tot(vert|edge|poly|loop|face|point|curve|elem)|(verts|edges|faces|corners|points?|curves?)_num|pnts[uvw])$/;
const SHAPES = new Set(["ME", "CU", "CV", "PT", "LT", "KE", "GP", "MB"]);

/**
 * Two changes of one datablock made on the same `base`, in their order. Each value takes whoever changed it; one
 * that both changed takes the later. Lists (modifiers, constraints, nodes, links, vertex groups, what a collection
 * holds) and material slots merge item by item. `lost` counts what of the earlier change did not survive:
 * "values", or "shape" when both changed how many points a shape has and the later one is kept.
 */
export const merge = (format, base, first, later, address, ids, byMembers = true) => {
  if (same(base, first) || same(first, later)) return { bytes: later, lost: null };
  if (same(base, later)) return { bytes: first, lost: null };
  return (byMembers && mergeMembers(format, base, first, later, address, ids)) || mergeWhole(format, base, first, later, address, ids);
};

/** `merge` block by block over the whole datablock, whatever changed in it. */
const mergeWhole = (format, base, first, later, address, ids) => {
  const B = new Graph(format, base);
  const F = new Graph(format, first);
  const L = new Graph(format, later);
  const toF = matchBlocks(B, F);
  const toL = matchBlocks(B, L);
  let values = 0;
  let shape = false;

  // The result starts as the later change's blocks; each has a body of its own once something is written in it.
  const out = L.blocks.map((block, i) => ({ address: block.address, struct: block.struct, count: block.count, head: L.bytes.subarray(block.at, block.at + HEAD), body: L.body(i), own: false }));
  const fresh = new Map();
  let spare = (address - 8) >>> 0;
  const used = new Set(L.index.keys());
  const newAddress = () => {
    do spare = (spare + 16) >>> 0;
    while (used.has(spare) || spare === 0);
    used.add(spare);
    return spare;
  };
  const bodyOf = (i) => {
    if (!out[i].own) {
      out[i].body = out[i].body.slice();
      out[i].own = true;
    }
    return out[i].body;
  };
  const setBody = (i, body) => {
    out[i].body = body;
    out[i].own = true;
  };
  /** Where an address of the earlier change's leads in the result; its new blocks come along. */
  const translate = (value) => {
    const i = F.to(value);
    if (i < 0) return ids.has(value) ? value : 0;
    const b = toF.back[i];
    if (b >= 0) return toL.there[b] >= 0 ? out[toL.there[b]].address : 0;
    return out[bring(i)].address;
  };
  const bring = (i) => {
    const known = fresh.get(i);
    if (known !== undefined) return known;
    const block = F.blocks[i];
    const at = out.length;
    fresh.set(i, at);
    out.push({ address: newAddress(), struct: block.struct, count: block.count, head: F.bytes.subarray(block.at, block.at + HEAD), body: F.body(i).slice(), own: true });
    pending.push([at, i]);
    return at;
  };
  const pending = [];
  const isAddress = (graph) => (value) => graph.index.has(value) || ids.has(value);
  /** Gives the blocks that came along the result's addresses. */
  const settle = () => {
    for (let next = pending.pop(); next; next = pending.pop()) {
      const [at, i] = next;
      const { body } = out[at];
      const view = viewOf(body);
      const block = F.blocks[i];
      visitPointers(format, F.view, block, isAddress(F), (p) => {
        view.setUint32(p - block.at - HEAD, translate(F.word(p)), true);
      });
    }
  };

  // Where the two disagree on how many points a shape has, only its lists merge.
  const code = codeOf(B.word(0));
  let frozen = false;
  if (SHAPES.has(code)) {
    const counts = format.leaves(B.blocks[0].struct).filter((leaf) => SHAPE.test(leaf.name));
    const resized = (X) => counts.some((leaf) => X.word(HEAD + leaf.at) !== B.word(HEAD + leaf.at)) || (code === "CU" || code === "GP" ? X.blocks.length !== B.blocks.length : false);
    const touched = (X, map) =>
      B.blocks.some((block, i) => {
        if (i === 0 || (block.struct > 0 && format.pointers(block.struct).length > 0)) return false;
        const j = map.there[i];
        return j >= 0 && X.blocks[j].length * block.length > 0 && !same(B.body(i), X.body(j)) && !isPointerList(B, i, ids);
      });
    frozen = (resized(F) && (resized(L) || touched(L, toL))) || (resized(L) && touched(F, toF));
    shape = frozen;
  }

  const counts = []; // [block of the result, offset, value]: how long a merged array is
  const skip = new Set(); // Blocks of the base whose counts stay the later change's
  const groups = []; // [block of the earlier, of the later]: custom properties where there were none
  const pairs = [];
  for (let i = 0; i < B.blocks.length; i++) if (toF.there[i] >= 0 && toL.there[i] >= 0) pairs.push([i, toF.there[i], toL.there[i]]);

  // Arrays first: a struct whose array both resized keeps the later change's values, so its counts stay true.
  const arrays = new Map();
  for (const [b, f, l] of pairs) {
    const block = B.blocks[b];
    if (block.struct === 0) continue;
    const { size } = format.structs[block.struct];
    const { leaves } = { leaves: format.leaves(block.struct) };
    const times = Math.min(block.length, F.blocks[f].length, L.blocks[l].length) - HEAD;
    for (let e = 0; (e + 1) * size <= times; e++) {
      for (const leaf of leaves) {
        if (!leaf.pointer) continue;
        const target = (X, i) => X.to(X.word(X.blocks[i].at + HEAD + e * size + leaf.at));
        const [tb, tf, tl] = [target(B, b), target(F, f), target(L, l)];
        if (tf < 0 || tl < 0) continue;
        const many = leaf.name.startsWith("**");
        if (tb >= 0 ? toF.there[tb] !== tf || toL.there[tb] !== tl : !(many && F.blocks[tf].struct === 0 && L.blocks[tl].struct === 0)) continue;
        arrays.set(tl, { b, f, l, e, size, leaf, tb, tf, tl, many, leaves });
      }
    }
  }
  const done = new Set();
  for (const { b, f, l, e, size, leaf, tb, tf, tl, many, leaves } of arrays.values()) {
    const before = tb < 0 ? new Uint8Array(0) : B.body(tb);
    const [x, y] = [F.body(tf), L.body(tl)];
    if (before.length === x.length && before.length === y.length) continue;
    done.add(tb);
    // Both came to the same: each Blender gives an object as many slots as its mesh has materials.
    if (same(x, y)) continue;
    const at = (X, i) => X.blocks[i].at + HEAD + e * size;
    if (many) {
      // A list of pointers: material slots, the items of a node group's interface.
      const keysOf = (X, i) => {
        if (i < 0) return [];
        const seen = new Map();
        return valuesIn(X, i).map((value) => {
          const inner = X.to(value);
          const key = inner >= 0 ? X.keyOf(inner) : String(value);
          const n = seen.get(key) ?? 0;
          seen.set(key, n + 1);
          return `${key}#${n}`;
        });
      };
      const [kb, kf, kl] = [keysOf(B, tb), keysOf(F, tf), keysOf(L, tl)];
      const own = (keys, tag) => keys.map((key, i) => (kb[i] === key || kb.includes(key) ? key : `${tag}${key}`));
      const [nf, nl] = [own(kf, "f"), own(kl, "l")];
      const order = mergeOrder(kb, nf, nl);
      const from = new Map([...nf.map((key, i) => [key, translate(valuesIn(F, tf)[i])]), ...nl.map((key, i) => [key, valuesIn(L, tl)[i]])]);
      const list = new Uint8Array(order.length * 4);
      order.forEach((key, i) => viewOf(list).setUint32(4 * i, from.get(key), true));
      setBody(tl, list);
      const [cb, cf, cl] = [before.length / 4, x.length / 4, y.length / 4];
      const read = (X, i, each) => (each.size === 4 ? X.view.getInt32(at(X, i) + each.at, true) : each.size === 2 ? X.view.getInt16(at(X, i) + each.at, true) : NaN);
      for (const each of leaves) {
        if (each.pointer || each.list || !COUNT.test(each.name)) continue;
        if (read(B, b, each) === cb && read(F, f, each) === cf && read(L, l, each) === cl) counts.push([l, e * size + each.at, each.size, order.length]);
      }
      // One byte a slot beside the list (which side of a slot its material is on) goes the same way.
      for (const each of arrays.values()) {
        if (each.b !== b || each.e !== e || each.tl === tl || each.many) continue;
        const [p, q] = [F.body(each.tf), L.body(each.tl)];
        if (F.blocks[each.tf].struct !== 0 || p.length < cf || q.length < cl || p.length > cf + 3 || q.length > cl + 3) continue;
        const bytes = new Uint8Array(order.length);
        order.forEach((key, i) => {
          const j = nl.indexOf(key);
          bytes[i] = j >= 0 ? q[j] : p[nf.indexOf(key)];
        });
        setBody(each.tl, bytes);
        done.add(each.tb);
      }
    } else if (!frozen) {
      const block = B.blocks[tb];
      const mine = block.struct > 0 && format.pointers(block.struct).length > 0;
      if (before.length === y.length && (mine ? equalButAddresses(B, tb, L, tl, toL) : same(before, y))) {
        // Only the earlier change touched this array: it is taken whole.
        const at2 = fresh.get(tf) ?? null;
        if (at2 === null) {
          const body = x.slice();
          const view = viewOf(body);
          const from = F.blocks[tf];
          visitPointers(format, F.view, from, isAddress(F), (p) => view.setUint32(p - from.at - HEAD, translate(F.word(p)), true));
          setBody(tl, body);
          out[tl].count = from.count;
        }
      } else if (before.length !== x.length) {
        // Both changed it and one changed its length: the later one stays, with the struct that counts it.
        shape = true;
        skip.add(b);
      } else if (!same(before, x)) {
        shape = true;
      }
    }
  }
  settle();

  for (const [b, f, l] of pairs) {
    const block = B.blocks[b];
    if (done.has(b)) continue;
    const [x, y, z] = [B.blocks[b], F.blocks[f], L.blocks[l]];
    if (x.length !== y.length || x.length !== z.length) continue;
    if (block.struct === 0 && !isPointerList(B, b, ids)) {
      if (frozen || same(B.body(b), F.body(f))) continue;
      const [p, q, r] = [wordsOf(B.body(b)), wordsOf(F.body(f)), wordsOf(L.body(l))];
      let target = null;
      for (let i = 0; i < p.length; i++) {
        if (p[i] === q[i]) continue;
        if (r[i] !== p[i]) {
          if (r[i] !== q[i]) values++;
          continue;
        }
        target ??= viewOf(bodyOf(l));
        target.setUint32(4 * i, q[i], true);
      }
      for (let i = p.length * 4; i < x.length - HEAD; i++) {
        const [was, now, then] = [B.body(b)[i], F.body(f)[i], L.body(l)[i]];
        if (was !== now && then === was) bodyOf(l)[i] = now;
      }
      continue;
    }
    if (block.struct === 0) {
      // A list of pointers of one length in all three: slot by slot.
      const [p, q, r] = [valuesIn(B, b), valuesIn(F, f), valuesIn(L, l)];
      for (let i = 0; i < p.length; i++) {
        if (leadsWhere(B, p[i], toF) === leadsTo(F, q[i])) continue;
        if (leadsWhere(B, p[i], toL) !== leadsTo(L, r[i])) {
          if (translate(q[i]) !== r[i]) values++;
          continue;
        }
        viewOf(bodyOf(l)).setUint32(4 * i, translate(q[i]), true);
      }
      settle();
      continue;
    }
    const { size } = format.structs[block.struct];
    const leaves = format.leaves(block.struct);
    const keeps = (frozen && b !== 0 && !leaves.some((leaf) => leaf.list));
    const linked = isListed(leaves);
    for (let e = 0; (e + 1) * size <= x.length - HEAD; e++) {
      const [p, q, r] = [x.at + HEAD + e * size, y.at + HEAD + e * size, z.at + HEAD + e * size];
      leaves.forEach((leaf, n) => {
        if (leaf.list) return;
        if (keeps || (frozen && b === 0)) return;
        if (skip.has(b) && COUNT.test(leaf.name)) return;
        // An item's next and previous come from its list.
        if (linked && n < 2) return;
        const write = e * size + leaf.at;
        if (leaf.pointer) {
          const was = B.word(p + leaf.at);
          const now = F.word(q + leaf.at);
          if (leadsWhere(B, was, toF) === leadsTo(F, now)) return;
          const then = L.word(r + leaf.at);
          // New arrays both made were joined above.
          if (arrays.get(L.to(then))?.tf === F.to(now) && F.to(now) >= 0) return;
          // Both gave it its first custom property: one group with both.
          const [made, kept] = [F.to(now), L.to(then)];
          if (was === 0 && made >= 0 && kept >= 0 && isGroup(F, made) && isGroup(L, kept)) {
            groups.push([made, kept]);
            return;
          }
          if (leadsWhere(B, was, toL) !== leadsTo(L, then)) {
            if (translate(now) !== then) values++;
            return;
          }
          viewOf(bodyOf(l)).setUint32(write, translate(now), true);
          return;
        }
        const taken = valueOf(leaf, B, p, F, q, L, r);
        if (taken === BOTH) values++;
        else if (taken === FIRST) bodyOf(l).set(F.bytes.subarray(q + leaf.at, q + leaf.at + leaf.size), write);
      });
    }
  }
  settle();

  // Lists last, once every item that came along is there.
  const place = new Map();
  const listsOf = [];
  for (const [b, f, l] of pairs) {
    const block = B.blocks[b];
    if (block.struct === 0) continue;
    const { size } = format.structs[block.struct];
    const lists = format.leaves(block.struct).filter((leaf) => leaf.list);
    const times = Math.min(block.length, F.blocks[f].length, L.blocks[l].length) - HEAD;
    for (let e = 0; lists.length > 0 && (e + 1) * size <= times; e++) {
      for (const leaf of lists) {
        const items = (X, i) => X.list(X.blocks[i].at + HEAD + e * size + leaf.at);
        const [ib, jf, kl] = [items(B, b), items(F, f), items(L, l)];
        if (jf.length === 0 && kl.length === 0) continue;
        const keysF = jf.map((i) => (toF.back[i] >= 0 ? `b${toF.back[i]}` : `f${i}`));
        const keysL = kl.map((i) => (toL.back[i] >= 0 ? `b${toL.back[i]}` : `l${i}`));
        const keysB = ib.map((i) => `b${i}`);
        if (keysF.join() === keysB.join()) continue;
        // What both added under one name, as a datablock both put in one collection, is one thing.
        const twins = new Map();
        if (isReference(format, F, jf)) {
          const ofL = new Map(L.keys(kl).map((key, i) => [key, keysL[i]]));
          F.keys(jf).forEach((key, i) => {
            if (keysF[i][0] === "f" && ofL.get(key)?.[0] === "l") twins.set(keysF[i], ofL.get(key));
          });
        }
        const order = mergeOrder(keysB, keysF.map((key) => twins.get(key) ?? key), keysL);
        listsOf.push([l, e * size + leaf.at, order]);
      }
    }
  }
  const itemOf = (key) => {
    if (place.has(key)) return place.get(key);
    const i = Number(key.slice(1));
    const at = key[0] === "b" ? toL.there[i] : key[0] === "l" ? i : bring(i);
    place.set(key, at);
    return at;
  };
  for (const [f, l] of groups) {
    const at = format.leaves(F.blocks[f].struct).find((leaf) => leaf.list).at;
    const [jf, kl] = [F.list(F.blocks[f].at + HEAD + at), L.list(L.blocks[l].at + HEAD + at)];
    const there = new Set(L.keys(kl));
    const keys = F.keys(jf);
    listsOf.push([l, at, [...jf.filter((_, i) => !there.has(keys[i])).map((i) => `f${i}`), ...kl.map((i) => `l${i}`)]]);
  }
  for (const [l, at, order] of listsOf) {
    const items = order.map(itemOf);
    settle();
    // A group of custom properties also counts them.
    const length = isProperty(L, l) ? format.leaves(L.blocks[l].struct).find((leaf) => leaf.name === "len") : undefined;
    if (length) counts.push([l, length.at, 4, order.length]);
    const address = (i) => (i === undefined ? 0 : out[i].address);
    const view = viewOf(bodyOf(l));
    view.setUint32(at, address(items[0]), true);
    view.setUint32(at + 4, address(items.at(-1)), true);
    items.forEach((item, i) => {
      const own = viewOf(bodyOf(item));
      own.setUint32(0, address(items[i + 1]), true);
      own.setUint32(4, address(items[i - 1]), true);
    });
  }
  for (const [l, at, size, value] of counts) {
    const view = viewOf(bodyOf(l));
    if (size === 2) view.setInt16(at, value, true);
    else view.setInt32(at, value, true);
  }
  return { bytes: assemble(format, out, address, ids), lost: shape ? "shape" : values > 0 ? "values" : null };
};

// ---- What a collection or a view layer holds -------------------------------------------------------------------

// Items that only name other datablocks. A scene or a collection of thousands of objects holds one per object, and
// people add and remove them at once all the time.
const MEMBERS = /^(CollectionObject|CollectionChild|Base)$/;
const isMember = (format, struct) => {
  const cache = (format.memberCache ??= new Map());
  let known = cache.get(struct);
  if (known === undefined) {
    const { names, index } = format.keyLeaves(struct);
    known = MEMBERS.test(format.structs[struct].type) && isListed(format.leaves(struct)) && names.length === 0 && index === undefined;
    cache.set(struct, known);
  }
  return known;
};

/**
 * A datablock as what it holds and the rest: each list of members by the place of its head (`<n>:<offset>`, the
 * n-th block that is not a member), each member keyed as `Graph.keys` would key it, and the rest as canonical bytes
 * without those lists. Null when the members are not only in their lists, or the rest points at one.
 */
const splitMembers = (format, bytes, address, ids) => {
  const view = viewOf(bytes);
  let total = 0;
  for (let at = 0; at < bytes.length; at += view.getUint32(at + 4, true) + HEAD) total++;
  const places = new Int32Array(total);
  const lengths = new Int32Array(total);
  const addresses = new Uint32Array(total);
  const structs = new Int32Array(total);
  for (let i = 0, at = 0; i < total; i++) {
    places[i] = at;
    lengths[i] = view.getUint32(at + 4, true) + HEAD;
    addresses[i] = view.getUint32(at + 8, true);
    structs[i] = view.getUint32(at + 12, true);
    at += lengths[i];
  }
  // A canonical datablock numbers its blocks 16 apart, 8 past its own address: no other address is one of them.
  let canon = true;
  for (let i = 1; i < total && canon; i++) canon = addresses[i] === ((addresses[0] + 16 * i - 8) >>> 0);
  let index = null;
  const blockAt = (value) => {
    if (value === 0) return -1;
    if (value === addresses[0]) return 0;
    const k = ((value - addresses[0] + 8) >>> 0) / 16;
    if (k > 0 && k < total && addresses[k] === value) return k;
    if (canon) return -1;
    if (index === null) {
      index = new Map();
      for (let i = total - 1; i >= 0; i--) index.set(addresses[i], i);
    }
    return index.get(value) ?? -1;
  };
  const member = new Uint8Array(total);
  let members = 0;
  for (let i = 1; i < total; i++) {
    const struct = structs[i];
    if (struct > 0 && lengths[i] === HEAD + format.structs[struct].size && isMember(format, struct)) {
      member[i] = 1;
      members++;
    }
  }
  const isIn = (value) => {
    const i = blockAt(value);
    return i >= 0 && member[i] === 1;
  };
  const rest = [];
  const lists = new Map();
  const listed = new Uint8Array(total);
  let reached = 0;
  for (let i = 0; i < total; i++) {
    if (member[i]) continue;
    const body = places[i] + HEAD;
    const n = rest.length;
    rest.push(i);
    if (members === 0) continue;
    if (structs[i] === 0) {
      for (let p = body; p + 4 <= places[i] + lengths[i]; p += 4) if (isIn(view.getUint32(p, true))) return null;
      continue;
    }
    const { size } = format.structs[structs[i]];
    const leaves = format.leaves(structs[i]);
    for (let e = 0; (e + 1) * size <= lengths[i] - HEAD; e++) {
      for (const leaf of leaves) {
        if (!leaf.pointer && !leaf.list) continue;
        const at = body + e * size + leaf.at;
        if (leaf.pointer || !isIn(view.getUint32(at, true))) {
          if (isIn(view.getUint32(at, true)) || (leaf.list && isIn(view.getUint32(at + 4, true)))) return null;
          continue;
        }
        const items = [];
        const struct = structs[blockAt(view.getUint32(at, true))];
        for (let value = view.getUint32(at, true); value !== 0; ) {
          const j = blockAt(value);
          if (j < 0 || member[j] !== 1 || listed[j] === 1 || structs[j] !== struct) return null;
          listed[j] = 1;
          items.push(j);
          value = view.getUint32(places[j] + HEAD, true);
        }
        reached += items.length;
        lists.set(`${n}:${e * size + leaf.at}`, { owner: i, at: e * size + leaf.at, items, keys: null });
      }
    }
  }
  if (reached !== members) return null;
  for (const list of lists.values()) {
    const offsets = format.keyLeaves(structs[list.items[0]]).pointers.map((leaf) => HEAD + leaf.at);
    const seen = new Map();
    const keys = new Array(list.items.length);
    for (let k = 0; k < keys.length; k++) {
      const at = places[list.items[k]];
      let one = 0;
      let parts = null;
      for (const offset of offsets) {
        const value = view.getUint32(at + offset, true);
        if (value === 0) continue;
        if (blockAt(value) >= 0) return null;
        if (one === 0 && parts === null) one = value;
        else (parts ??= [one]).push(value);
      }
      const key = parts === null ? one : parts.join("|");
      const times = seen.get(key) ?? 0;
      seen.set(key, times + 1);
      // A key that names one thing once is that thing's address, as Graph.keyOf's "struct:address#0".
      keys[k] = times === 0 && parts === null && one !== 0 ? key : `${one === 0 ? "" : key}#${times}`;
    }
    list.keys = keys;
  }
  const without = concat(rest.map((i) => bytes.subarray(places[i], places[i] + lengths[i])));
  const starts = [];
  for (let k = 0, at = 0; k < rest.length; at += lengths[rest[k]], k++) starts.push(at);
  const cut = viewOf(without);
  for (const { owner, at } of lists.values()) {
    const head = starts[rest.indexOf(owner)] + HEAD + at;
    cut.setUint32(head, 0, true);
    cut.setUint32(head + 4, 0, true);
  }
  renumber(format, without, blocksOf(without), address, ids);
  return { bytes, view, places, lengths, addresses, structs, total, rest, lists, without, blockAt };
};

const EMPTY = { items: [], keys: [] };

/**
 * `merge` of a scene or a collection where the earlier change only changed what it holds: the later change's
 * datablock with the earlier's members added and removed. Each list is merged by its members' keys, without matching
 * the datablock block by block, so the cost goes with what was added and removed, not with how much it holds. The
 * result is what `mergeWhole` gives. Null where that is not the case.
 */
export const mergeMembers = (format, base, first, later, address, ids) => {
  const code = codeOf(viewOf(base).getUint32(0, true));
  if (code !== "GR" && code !== "SC") return null;
  const B = splitMembers(format, base, address, ids);
  const F = B && splitMembers(format, first, address, ids);
  if (!F || !same(B.without, F.without)) return null;
  const L = splitMembers(format, later, address, ids);
  if (!L) return null;
  // Where each list of the base is in each change, found as `mergeWhole` finds it: from the datablock down.
  const graph = new Graph(format, B.without);
  const toF = matchBlocks(graph, new Graph(format, F.without));
  const toL = same(B.without, L.without) ? toF : matchBlocks(graph, new Graph(format, L.without));
  const heads = [...new Set([...B.lists.keys(), ...[...F.lists.keys()].map((key) => key.replace(/^\d+/, (n) => toF.back[n]))])]
    .map((key) => key.split(":").map(Number))
    .filter(([n]) => n >= 0 && toF.there[n] >= 0 && toL.there[n] >= 0)
    .sort((a, b) => a[0] - b[0] || a[1] - b[1]);

  let values = 0;
  const dropped = new Uint8Array(L.total);
  const patches = []; // [block of the later change, offset in its body, bytes]
  const fresh = []; // Blocks of the earlier change the result takes, in order
  const relink = []; // [block of the later change, offset of the list, the merged run between what stayed]
  const body = (X, j) => X.places[j] + HEAD;
  for (const [n, at] of heads) {
    const m = toL.there[n];
    const listB = B.lists.get(`${n}:${at}`) ?? EMPTY;
    const listF = F.lists.get(`${toF.there[n]}:${at}`) ?? EMPTY;
    const listL = L.lists.get(`${m}:${at}`) ?? EMPTY;
    if (listF.items.length === 0 && listL.items.length === 0) continue;
    const [kb, kf, kl] = [listB.keys, listF.keys, listL.keys];
    // What all three hold alike at the start and at the end is the base's as it was: only what lies between merges.
    let start = 0;
    while (start < kb.length && start < kf.length && start < kl.length && kb[start] === kf[start] && kb[start] === kl[start]) start++;
    let end = 0;
    const most = Math.min(kb.length, kf.length, kl.length) - start;
    while (end < most && kb[kb.length - 1 - end] === kf[kf.length - 1 - end] && kb[kb.length - 1 - end] === kl[kl.length - 1 - end]) end++;
    const middle = (list) => [start, list.keys.length - end];
    const [[b0, b1], [f0, f1], [l0, l1]] = [middle(listB), middle(listF), middle(listL)];
    const ofF = new Map();
    for (let k = f0; k < f1; k++) ofF.set(kf[k], listF.items[k]);
    const ofL = new Map();
    for (let k = l0; k < l1; k++) ofL.set(kl[k], listL.items[k]);

    // A member all three hold, whose values the earlier change changed: value by value, as `mergeWhole` does.
    const struct = listB.items.length > 0 ? B.structs[listB.items[0]] : 0;
    const size = struct > 0 ? format.structs[struct].size : 0;
    const both = (b, f, l) => {
      const [p, q] = [body(B, b), body(F, f)];
      let i = 8;
      while (i < size && B.bytes[p + i] === F.bytes[q + i]) i++;
      if (i === size) return;
      const r = body(L, l);
      for (const leaf of format.leaves(struct).slice(2)) {
        if (leaf.pointer) {
          const [was, now, then] = [B.view.getUint32(p + leaf.at, true), F.view.getUint32(q + leaf.at, true), L.view.getUint32(r + leaf.at, true)];
          if (was === now) continue;
          const moved = ids.has(now) ? now : 0;
          if (was !== then) {
            if (moved !== then) values++;
            continue;
          }
          const bytes = new Uint8Array(4);
          viewOf(bytes).setUint32(0, moved, true);
          patches.push([l, leaf.at, bytes]);
          continue;
        }
        const taken = valueOf(leaf, B, p, F, q, L, r);
        if (taken === BOTH) values++;
        else if (taken === FIRST) patches.push([l, leaf.at, F.bytes.subarray(q + leaf.at, q + leaf.at + leaf.size)]);
      }
    };
    for (let k = 0; k < start; k++) both(listB.items[k], listF.items[k], listL.items[k]);
    for (let k = 1; k <= end; k++) both(listB.items.at(-k), listF.items.at(-k), listL.items.at(-k));
    for (let k = b0; k < b1; k++) {
      const [f, l] = [ofF.get(kb[k]), ofL.get(kb[k])];
      if (f !== undefined && l !== undefined) both(listB.items[k], f, l);
    }
    let untouched = f1 - f0 === b1 - b0;
    for (let k = f0; k < f1 && untouched; k++) untouched = kf[k] === kb[k];
    if (untouched) continue;

    // Members of the later change stand as themselves, the earlier change's new ones as ~block.
    const chain = mergeOrder(kb.slice(b0, b1), kf.slice(f0, f1), kl.slice(l0, l1)).map((key) => {
      const l = ofL.get(key);
      if (l !== undefined) return l;
      fresh.push(ofF.get(key));
      return ~ofF.get(key);
    });
    const kept = new Set(chain);
    for (let k = l0; k < l1; k++) if (!kept.has(listL.items[k])) dropped[listL.items[k]] = 1;
    relink.push([L.rest[m], at, [start > 0 ? listL.items[start - 1] : undefined, ...chain, end > 0 ? listL.items.at(-end) : undefined]]);
  }

  // The later change's blocks without the members it lost, then the earlier change's new ones, as `mergeWhole` puts them.
  const parts = [];
  const placeOfL = new Int32Array(L.total).fill(-1);
  const placeOfF = new Map();
  let length = 0;
  let run = -1; // Where the blocks kept since the last one dropped start: they go as one part
  for (let i = 0; i <= L.total; i++) {
    if (i < L.total && !dropped[i]) {
      if (run < 0) run = L.places[i];
      placeOfL[i] = length;
      length += L.lengths[i];
    } else if (run >= 0) {
      parts.push(L.bytes.subarray(run, i < L.total ? L.places[i] : L.bytes.length));
      run = -1;
    }
  }
  for (const f of fresh) {
    placeOfF.set(f, length);
    parts.push(F.bytes.subarray(F.places[f], F.places[f] + F.lengths[f]));
    length += F.lengths[f];
  }
  const bytes = concat(parts);
  const view = viewOf(bytes);
  let spare = (address - 8) >>> 0;
  for (const at of placeOfF.values()) {
    do spare = (spare + 16) >>> 0;
    while (L.blockAt(spare) >= 0);
    view.setUint32(at + 8, spare, true);
  }
  for (const [l, at, value] of patches) bytes.set(value, placeOfL[l] + HEAD + at);
  const placeOf = (item) => (item >= 0 ? placeOfL[item] : placeOfF.get(~item));
  const addressOfItem = (item) => (item === undefined ? 0 : view.getUint32(placeOf(item) + 8, true));
  // Only around what changed: the rest of each list stays linked as the later change had it.
  for (const [owner, at, run] of relink) {
    const head = placeOfL[owner] + HEAD + at;
    for (let i = 0; i + 1 < run.length; i++) {
      const [one, then] = [run[i], run[i + 1]];
      if (one === undefined) view.setUint32(head, addressOfItem(then), true);
      else view.setUint32(placeOf(one) + HEAD, addressOfItem(then), true);
      if (then === undefined) view.setUint32(head + 4, addressOfItem(one), true);
      else view.setUint32(placeOf(then) + HEAD + 4, addressOfItem(one), true);
    }
  }
  renumber(format, bytes, blocksOf(bytes), address, ids);
  return { bytes, lost: values > 0 ? "values" : null };
};

/** Writes a merged datablock: the blocks its first one still leads to, numbered as a participant would. */
const assemble = (format, out, address, ids) => {
  const byAddress = new Map(out.map((block, i) => [block.address, i]));
  const known = (value) => byAddress.has(value) || ids.has(value);
  const reached = new Set([0]);
  const queue = [0];
  for (let i = queue.pop(); i !== undefined; i = queue.pop()) {
    const { struct, body } = out[i];
    visitPointers(format, viewOf(body), { at: -HEAD, length: body.length + HEAD, struct }, known, (at) => {
      const to = byAddress.get(viewOf(body).getUint32(at, true));
      if (to === undefined || reached.has(to)) return;
      reached.add(to);
      queue.push(to);
    });
  }
  const kept = out.filter((_, i) => reached.has(i));
  const bytes = concat(
    kept.flatMap(({ head, body, address: own, struct, count }) => {
      const mine = head.slice();
      const view = viewOf(mine);
      view.setUint32(4, body.length, true);
      view.setUint32(8, own, true);
      view.setUint32(16, struct > 0 ? body.length / format.structs[struct].size : count, true);
      return [mine, body];
    }),
  );
  renumber(format, bytes, blocksOf(bytes), address, ids);
  return bytes;
};

const isProperty = (graph, i) => graph.blocks[i].struct > 0 && graph.format.structs[graph.blocks[i].struct].type === "IDProperty";
/** A custom property that holds others, as each datablock's first one does (IDP_GROUP). */
const isGroup = (graph, i) => isProperty(graph, i) && graph.bytes[graph.blocks[i].at + HEAD + graph.format.offsets("IDProperty").type] === 6;

/** An item of a linked list starts with its next and its previous. */
const isListed = (leaves) => leaves[0]?.pointer === true && leaves[1]?.pointer === true && /next/.test(leaves[0].name) && /prev/.test(leaves[1].name);
/** A list whose items only name datablocks: what a collection or a view layer holds. */
const isReference = (format, graph, items) =>
  items.length > 0 && /^(CollectionObject|CollectionChild|Base|LayerCollection)$/.test(format.structs[graph.blocks[items[0]].struct]?.type);
const isPointerList = (graph, i, ids) => {
  if (graph.blocks[i].struct !== 0 || (graph.blocks[i].length - HEAD) % 4 !== 0) return false;
  let any = false;
  for (const value of valuesIn(graph, i)) {
    if (value === 0) continue;
    if (!graph.index.has(value) && !ids.has(value)) return false;
    any = true;
  }
  return any;
};
// Where an address leads, as something two versions can compare: a block of the changed one, or an address outside.
const leadsTo = (graph, value) => {
  const i = graph.to(value);
  return i >= 0 ? `#${i}` : value;
};
const leadsWhere = (graph, value, map) => {
  const i = graph.to(value);
  return i >= 0 ? `#${map.there[i]}` : value;
};
const equalButAddresses = (B, b, X, x, map) => {
  const [p, q] = [B.blocks[b], X.blocks[x]];
  if (p.length !== q.length) return false;
  const pointers = new Set();
  const { size } = B.format.structs[p.struct];
  for (const at of B.format.pointers(p.struct)) pointers.add(at);
  for (let at = 0; at + 4 <= p.length - HEAD; at += 4) {
    const [v, w] = [B.word(p.at + HEAD + at), X.word(q.at + HEAD + at)];
    if (v !== w && !(pointers.has(at % size) && leadsWhere(B, v, map) === leadsTo(X, w))) return false;
  }
  return true;
};

// ---- Ordering --------------------------------------------------------------------------------------------------

const named = (entry) => entry.key.slice(2);
/** Blender's own way to a free name: Cube, Cube.001, Cube.002. */
const freeName = (key, taken) => {
  const stem = key.replace(/\.\d{3,}$/, "");
  for (let n = 1; ; n++) {
    const next = `${stem}.${String(n).padStart(3, "0")}`;
    if (!taken(next)) return next;
  }
};

/** The same datablock, or one that names others, after some were given other names: `moved` maps old addresses to new. */
const readdress = (format, entry, moved, rename, ids) => {
  const bytes = entry.bytes.slice();
  const view = viewOf(bytes);
  const blocks = blocksOf(bytes);
  const local = new Set(blocks.map((block) => block.address));
  let touched = rename !== undefined;
  for (const block of blocks) {
    visitPointers(format, view, block, (value) => local.has(value) || ids.has(value) || moved.has(value), (at) => {
      const to = moved.get(view.getUint32(at, true));
      if (to === undefined) return;
      view.setUint32(at, to, true);
      touched = true;
    });
  }
  if (!touched) return entry;
  const key = rename ?? entry.key;
  const address = rename === undefined ? entry.address : moved.get(entry.address);
  if (rename !== undefined) {
    const at = HEAD + format.at.id.name;
    bytes.fill(0, at, at + format.nameSize);
    bytes.set(encoder.encode(rename).subarray(0, format.nameSize - 1), at);
    view.setUint32(8, address, true);
  }
  // What it names that someone deleted meanwhile is cleared where the change is merged, not here.
  renumber(format, bytes, blocks, address, ids, true);
  return { ...entry, key, address, bytes };
};

/**
 * Puts one participant's change after everything ordered since it was made. `document` is what stands now; each
 * changed datablock brings the bytes it was made on (`base`, undefined for a new one). Returns what changed in the
 * document and what could not be kept, in words.
 */
export const orderChange = (format, document, { changed, removed }) => {
  const ids = new Set();
  for (const each of document.values()) ids.add(each.address);
  for (const { entry } of changed) ids.add(entry.address);
  const notes = [];
  const lost = [];
  let entries = changed;

  // Both made something under one name: the later one's gets the next free name, everywhere its change says it.
  const taken = new Set([...document.keys(), ...changed.map(({ entry }) => entry.key)]);
  const renames = new Map();
  const moved = new Map();
  for (const { entry, base } of changed) {
    if (base !== undefined || !document.has(entry.key) || entry.key.includes("@") || /^(LI|ID)/.test(entry.key)) continue;
    const name = freeName(entry.key, (key) => taken.has(key));
    taken.add(name);
    renames.set(entry.key, name);
    moved.set(entry.address, addressOf(name));
    notes.push(`${named(entry)} was made by someone else meanwhile, so this one is ${name.slice(2)}`);
  }
  if (renames.size > 0) {
    for (const each of moved.values()) ids.add(each);
    entries = changed.map((each) => ({ ...each, entry: readdress(format, each.entry, moved, renames.get(each.entry.key), ids) }));
  }

  for (const key of removed) ids.delete(document.get(key)?.address);
  const puts = new Map();
  for (const { entry, base } of entries) {
    const now = document.get(entry.key);
    if (base !== undefined && now === undefined) {
      notes.push(`${named(entry)} was deleted by someone else, so this change to it was dropped`);
      lost.push(entry.key);
      continue;
    }
    if (base === undefined || now === undefined || same(now.bytes, base)) {
      if (now === undefined || !same(now.bytes, entry.bytes)) puts.set(entry.key, entry);
      continue;
    }
    const merged = merge(format, base, now.bytes, entry.bytes, entry.address, ids);
    if (merged.lost === "shape") {
      notes.push(`${named(entry)} changed shape in two places at once; the later change was kept`);
      lost.push(entry.key);
    } else if (merged.lost === "values") {
      notes.push(`${named(entry)} had the same value changed twice at once; the later one was kept`);
    }
    if (!same(now.bytes, merged.bytes)) puts.set(entry.key, { ...entry, bytes: merged.bytes });
  }
  const gone = removed.filter((key) => document.has(key));
  return { puts, gone, notes, lost, renames };
};

// ---- Writing ---------------------------------------------------------------------------------------------------

const headOf = (code, length, address, struct, count = 1) => {
  const out = new Uint8Array(HEAD);
  const view = viewOf(out);
  view.setUint32(0, fourcc(code), true);
  view.setUint32(4, length, true);
  view.setUint32(8, address, true);
  view.setUint32(12, struct, true);
  view.setUint32(16, count, true);
  return out;
};

/** The document as a file Blender opens, here and on the desktop. No Blender is needed to write it. */
export const writeFile = (shell, document) => {
  const rank = (entry) => (entry.code === "LI" ? 0 : entry.code === "ID" ? 1 : 2);
  const dna = shell.format.padded();
  return concat([
    shell.head,
    ...shell.preview,
    shell.glob,
    ...shell.own,
    ...[...document.values()].sort((a, b) => rank(a) - rank(b)).map((entry) => entry.bytes),
    headOf("DNA1", dna.length, 0, 0),
    dna,
    headOf("ENDB", 0, 0, 0, 0),
  ]);
};

/** A file as this build wrote it, with its description as the desktop needs it. */
export const forDesktop = (bytes) => {
  const { format, dnaAt: at } = readFile(bytes);
  const dna = format.padded();
  return concat([bytes.subarray(0, at), headOf("DNA1", dna.length, 0, 0), dna, headOf("ENDB", 0, 0, 0, 0)]);
};

/** The library stand-ins name, which does not exist. live.py knows it by this name. */
const STAND_IN = "rossa-live";
/**
 * A small file with only the datablocks in `keys`, for Blender to read in. Whatever they point at that did not
 * change is in it as a link to a library that does not exist: Blender makes an empty stand-in of that name, and
 * live.py points it back at the real one.
 */
export const writeLibrary = (shell, document, keys) => {
  const { format } = shell;
  const { at } = format;
  const inside = new Set(keys);
  const byAddress = new Map();
  for (const entry of document.values()) byAddress.set(entry.address, entry);
  const outside = new Map();
  const parts = [shell.head, shell.glob];
  for (const key of keys) {
    const { bytes } = document.get(key);
    parts.push(bytes);
    const view = viewOf(bytes);
    const local = new Set(blocksOf(bytes).map((block) => block.address));
    for (const block of blocksOf(bytes)) {
      visitPointers(format, view, block, (value) => local.has(value) || byAddress.has(value), (place) => {
        const found = byAddress.get(view.getUint32(place, true));
        if (found && !local.has(found.address) && !inside.has(found.key)) outside.set(found.key, found);
      });
    }
  }
  if (outside.size > 0) {
    const index = format.byType.get("Library");
    const library = new Uint8Array(format.structs[index].size);
    const address = 0xfffffff0;
    library.set(encoder.encode(`LI${STAND_IN}`), at.id.name);
    library.set(encoder.encode(`//${STAND_IN}.blend`), at.library.name);
    parts.push(headOf("LI", library.length, address, index), library);
    for (const entry of outside.values()) {
      const stand = new Uint8Array(format.idSize);
      viewOf(stand).setUint32(at.id["*lib"], address, true);
      stand.set(entry.bytes.subarray(HEAD + at.id.name, HEAD + at.id.name + format.nameSize), at.id.name);
      parts.push(headOf("ID", stand.length, entry.address, format.byType.get("ID")), stand);
    }
  }
  parts.push(headOf("DNA1", format.dna.length, 0, 0), format.dna, headOf("ENDB", 0, 0, 0, 0));
  return concat(parts);
};

// ---- What taking a change in needs to know ---------------------------------------------------------------------

/** The shape keys of each mesh, curve or lattice: {"MECube": "Key"}. They travel with their owner. */
const keysOf = (format, document, wanted) => {
  const names = new Map();
  for (const entry of document.values()) if (entry.code === "KE") names.set(entry.address, named(entry));
  const out = {};
  if (names.size === 0) return out;
  const places = { ME: "Mesh", CU: "Curve", LT: "Lattice" };
  for (const entry of wanted) {
    const type = places[entry.code];
    if (type === undefined) continue;
    const name = names.get(viewOf(entry.bytes).getUint32(HEAD + format.offsets(type)["*key"], true));
    if (name !== undefined) out[entry.key] = name;
  }
  return out;
};

/** The objects a scene hides, by view layer: Blender forgets them when it reads a scene from a library. */
const hiddenIn = (format, entry, byAddress) => {
  const { at } = format;
  const view = viewOf(entry.bytes);
  const out = {};
  let layer = null;
  for (const block of blocksOf(entry.bytes)) {
    const type = format.structs[block.struct].type;
    const body = block.at + HEAD;
    if (type === "ViewLayer") layer = out[textAt(entry.bytes, body + at.layer.name, 64)] = [];
    else if (type === "Base" && view.getUint16(body + at.base.flag, true) & 256) {
      const object = byAddress.get(view.getUint32(body + at.base["*object"], true));
      if (object && layer) layer.push(named(object));
    }
  }
  return out;
};

const LISTS = /^(CollectionObject|CollectionChild|Base|LayerCollection)$/;
/** What a scene's or a collection's own lists hold: {objects, children} by key. */
const heldBy = (format, entry, byAddress) => {
  const view = viewOf(entry.bytes);
  const out = { objects: [], children: [] };
  for (const block of blocksOf(entry.bytes)) {
    const type = block.struct > 0 ? format.structs[block.struct].type : "";
    if (type !== "CollectionObject" && type !== "CollectionChild") continue;
    const field = type === "CollectionObject" ? format.at.listed["*ob"] : format.offsets(type)["*collection"];
    const found = byAddress.get(view.getUint32(block.at + HEAD + field, true));
    if (found) out[type === "CollectionObject" ? "objects" : "children"].push(named(found));
  }
  return out;
};
/** Whether two versions of a scene or collection differ only in what they hold. */
const onlyHolds = (format, a, b) => {
  const [X, Y] = [new Graph(format, a), new Graph(format, b)];
  const kept = (graph) => graph.blocks.flatMap((block, i) => (block.struct > 0 && LISTS.test(format.structs[block.struct].type) ? [] : [i]));
  const [p, q] = [kept(X), kept(Y)];
  if (p.length !== q.length) return false;
  const [px, qx] = [new Map(p.map((i, n) => [i, n])), new Map(q.map((i, n) => [i, n]))];
  for (let n = 0; n < p.length; n++) {
    const [s, t] = [X.blocks[p[n]], Y.blocks[q[n]]];
    if (s.struct !== t.struct || s.length !== t.length) return false;
    const pointers = new Set(s.struct > 0 ? format.pointers(s.struct) : []);
    const size = s.struct > 0 ? format.structs[s.struct].size : 1;
    for (let at = 0; at + 4 <= s.length - HEAD; at += 4) {
      const [v, w] = [X.word(s.at + HEAD + at), Y.word(t.at + HEAD + at)];
      if (v === w) continue;
      if (!pointers.has(at % size)) return false;
      const [i, j] = [X.to(v), Y.to(w)];
      // An address of one of the lists may lead anywhere.
      if ((i >= 0 || v === 0) && (j >= 0 || w === 0) && (!px.has(i) || !qx.has(j) ? !px.has(i) && !qx.has(j) : px.get(i) === qx.get(j))) continue;
      return false;
    }
  }
  return true;
};

/**
 * What a Blender has to do to hold `document` in place of `have`, for the datablocks in `keys` and `gone`: the
 * library it reads, and what live.py's `take` is told. A scene or collection that only holds other things is told
 * what to link, not replaced: that keeps the person's windows, mode and selection, and is far quicker.
 */
export const planTake = (shell, have, document, keys, gone) => {
  const { format } = shell;
  const byAddress = new Map();
  const byAddressBefore = new Map();
  for (const entry of have.values()) byAddressBefore.set(entry.address, entry);
  for (const entry of document.values()) byAddress.set(entry.address, entry);
  const holds = {};
  const whole = new Set();
  for (const key of keys) {
    const entry = document.get(key);
    const before = have.get(key);
    if (/^(LI|ID)/.test(key)) continue;
    if ((entry.code === "SC" || entry.code === "GR") && before && onlyHolds(format, before.bytes, entry.bytes)) {
      const [was, now] = [heldBy(format, before, byAddressBefore), heldBy(format, entry, byAddress)];
      const apart = (a, b) => a.filter((name) => !b.includes(name));
      holds[key] = {
        link: apart(now.objects, was.objects),
        unlink: apart(was.objects, now.objects),
        add: apart(now.children, was.children),
        drop: apart(was.children, now.children),
      };
      continue;
    }
    whole.add(key);
  }
  // Shape keys come with the mesh that has them, and a mesh with its shape keys.
  const owners = keysOf(format, document, [...document.values()].filter((e) => e.code === "ME" || e.code === "CU" || e.code === "LT"));
  for (const [owner, name] of Object.entries(owners)) {
    if (!whole.has(owner) && !whole.has(`KE${name}`)) continue;
    whole.add(owner);
    whole.add(`KE${name}`);
  }
  const hidden = {};
  const shapes = {};
  for (const key of whole) {
    if (key.startsWith("SC")) hidden[key.slice(2)] = hiddenIn(format, document.get(key), byAddress);
    if (owners[key]) shapes[key] = owners[key];
  }
  const names = [...whole].filter((key) => !key.startsWith("KE"));
  return {
    library: whole.size > 0 ? writeLibrary(shell, document, [...whole]) : null,
    names,
    gone: gone.filter((key) => !/^(KE|LI|ID)/.test(key) && !key.includes("@")),
    hidden,
    shapes,
    holds,
  };
};

// ---- Looking inside, for tests and for telling people --------------------------------------------------------

/** The document's objects, read from the bytes alone. */
export const objectsOf = (format, document) => {
  const { loc } = format.at.object;
  const out = [];
  for (const entry of document.values()) {
    if (entry.code !== "OB") continue;
    const view = viewOf(entry.bytes);
    out.push({ name: named(entry), location: [0, 4, 8].map((i) => Math.round(view.getFloat32(HEAD + loc + i, true) * 1e4) / 1e4) });
  }
  return out;
};

/** An object's bytes under another name and at another place; `bare` leaves out its data and all it points at. */
export const withName = (format, bytes, key, location, bare) => {
  const out = bare ? bytes.slice(0, blocksOf(bytes)[0].length) : bytes.slice();
  const view = viewOf(out);
  if (bare) {
    for (const at of format.pointers(view.getUint32(12, true))) view.setUint32(HEAD + at, 0, true);
    view.setInt16(HEAD + format.at.object.type, 0, true);
    for (const count of ["totcol", "actcol"]) view.setInt32(HEAD + format.at.object[count], 0, true);
    const at = HEAD + format.at.id.name;
    out.fill(0, at, at + format.nameSize);
    out.set(encoder.encode(key), at);
    view.setUint32(8, addressOf(key), true);
  }
  location.forEach((value, i) => view.setFloat32(HEAD + format.at.object.loc + 4 * i, value, true));
  return out;
};

/** A scene with one more object in its own collection. */
export const withLinked = (format, scene, object) => {
  const graph = new Graph(format, scene.bytes);
  const collection = graph.blocks.findIndex((block) => block.struct > 0 && format.structs[block.struct].type === "Collection");
  const list = graph.blocks[collection].at + HEAD + format.offsets("Collection").gobject;
  const items = graph.list(list);
  const struct = format.byType.get("CollectionObject");
  const { size } = format.structs[struct];
  const address = 1;
  const item = new Uint8Array(HEAD + size);
  item.set(headOf("DATA", size, address, struct));
  const own = viewOf(item);
  const last = items.at(-1);
  own.setUint32(HEAD + 4, last === undefined ? 0 : graph.blocks[last].address, true);
  own.setUint32(HEAD + format.at.listed["*ob"], object, true);
  for (const field of ["sort_index", "parented_sort_index"]) if (format.at.listed[field] !== undefined) own.setInt32(HEAD + format.at.listed[field], -1, true);
  const bytes = concat([scene.bytes, item]);
  const view = viewOf(bytes);
  if (last === undefined) view.setUint32(list, address, true);
  else view.setUint32(graph.blocks[last].at + HEAD, address, true);
  view.setUint32(list + 4, address, true);
  const ids = new Set([object]);
  // Every address that leads out of the scene stays as it is.
  for (const block of graph.blocks) if (block.struct > 0) for (let at = block.at + HEAD; at < block.at + block.length; at += format.structs[block.struct].size) for (const p of format.pointers(block.struct)) if (graph.to(graph.word(at + p)) < 0) ids.add(graph.word(at + p));
  renumber(format, bytes, blocksOf(bytes), scene.address, ids);
  return bytes;
};

/** A short hash of the document that does not depend on the order its datablocks arrived in. */
export const digestOf = (document) => {
  let [a, b] = [0, 0];
  for (const entry of document.values()) {
    let [h, g] = [0x811c9dc5, 0x9e3779b9];
    for (const word of wordsOf(entry.bytes)) {
      h = Math.imul(h ^ word, 0x01000193);
      g = (Math.imul(g, 33) + word) | 0;
    }
    for (const c of entry.key) h = Math.imul(h ^ c.charCodeAt(0), 0x01000193);
    a = (a + h) | 0;
    b = (b + Math.imul(h ^ g, 0x85ebca6b)) | 0;
  }
  return `${(a >>> 0).toString(16).padStart(8, "0")}${(b >>> 0).toString(16).padStart(8, "0")}-${document.size}`;
};
