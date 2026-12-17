/* SPDX-License-Identifier: GPL-2.0-or-later */
// One participant's copy of a live document (README.md): the document as the host last ordered it, and this
// participant's own change that the host has not confirmed. One change is on its way at a time; what is made
// meanwhile goes in the next, so a change is only ever made on something the host has or is told.
import { digestOf, documentOf, readFile, same, shellOf, writeFile } from "./blend.mjs";
import { applyChange, pack, unpack, writeEntry } from "./wire.mjs";

const randomId = () => Array.from(crypto.getRandomValues(new Uint8Array(12)), (b) => b.toString(16).padStart(2, "0")).join("");

export class Replica {
  /**
   * `io.send(body)` takes a packed message. `io.changed(keys, gone)` hears what others changed, `io.welcome(file,
   * again)` a whole document, `io.told(text)` what a person should know, `io.refused(reason)` that this participant
   * cannot take part, `io.conflict(file)` a copy of work that could not be merged after it came back, and
   * `io.peers(list)` who else is here.
   */
  constructor({ token, build, name, io }) {
    this.io = io;
    this.token = token;
    this.build = build;
    this.name = name;
    this.client = randomId();
    this.secret = randomId();
    this.session = null;
    this.seq = -1;
    this.document = new Map();
    this.shell = null;
    this.welcomed = false;
    this.next = 1;
    /** Own changes by key: {entry, base}; `base` undefined for something new, `entry` null for something removed. */
    this.local = new Map();
    this.sent = null;
    /** Whether `local` was made in a document the host has replaced since. */
    this.away = false;
    this.peers = new Map();
  }

  connected() {
    this.welcomed = false;
    this.io.send(
      pack({ t: "hello", token: this.token, build: this.build, client: this.client, secret: this.secret, name: this.name, session: this.session, seq: this.seq }),
    );
  }

  get pending() {
    return (this.sent === null ? 0 : 1) + (this.local.size > 0 ? 1 : 0);
  }

  /** Whether this participant changed a datablock the host has not confirmed yet: others' versions of it wait. */
  owns(key) {
    return this.local.has(key) || this.sent?.changes.has(key) === true;
  }

  /** This participant's Blender now has `entries` in place of what it had (`bases`), and without `removed`. */
  change(entries, bases, removed) {
    for (const entry of entries) {
      const before = this.local.get(entry.key);
      const base = before ? before.base : bases.get(entry.key);
      if (base !== undefined && same(base.bytes, entry.bytes)) this.local.delete(entry.key);
      else this.local.set(entry.key, { entry, base });
    }
    for (const key of removed) {
      const before = this.local.get(key);
      const base = before ? before.base : bases.get(key);
      if (base === undefined) this.local.delete(key);
      else this.local.set(key, { entry: null, base });
    }
    this.flush();
  }

  flush() {
    if (!this.welcomed || this.sent !== null || this.local.size === 0) return;
    this.sent = { id: this.next++, changes: this.local, offline: this.away };
    this.away = false;
    this.local = new Map();
    this.sendChange(false);
  }

  sendChange(explicit) {
    const { id, changes, offline } = this.sent;
    const parts = [];
    const entries = [];
    const gone = [];
    for (const [key, { entry, base }] of changes) {
      if (entry === null) gone.push(key);
      else entries.push(writeEntry(entry, base, explicit || base?.seq === undefined, parts));
    }
    this.io.send(pack({ t: "change", id, seq: this.seq, offline, entries, gone }, parts));
  }

  /** Where this participant points and what it has selected. */
  presence(select, point) {
    if (this.welcomed) this.io.send(pack({ t: "presence", select, point }));
  }

  receive(body) {
    const message = unpack(body);
    const { head } = message;
    switch (head.t) {
      case "refused":
        this.io.refused(String(head.reason));
        return;
      case "welcome":
        this.welcome(head, message.parts[0]);
        return;
      case "changed":
        this.changed(message);
        return;
      case "again":
        if (this.sent?.id === head.id) this.sendChange(true);
        return;
      case "presence":
        this.peers.set(head.who, { who: head.who, name: head.name, agent: head.agent, select: head.select, point: head.point });
        this.io.peers([...this.peers.values()]);
        return;
      case "left":
        this.peers.delete(head.who);
        this.io.peers([...this.peers.values()]);
        return;
    }
  }

  welcome(head, file) {
    const another = this.session !== null && head.session !== this.session;
    const again = this.shell !== null;
    this.session = head.session;
    this.peers = new Map(head.peers.map((peer) => [peer.who, peer]));
    this.who = head.who;
    if (file !== undefined) {
      const read = readFile(file, this.shell?.format);
      this.shell = shellOf(read);
      this.document = documentOf(read);
      for (const entry of this.document.values()) entry.seq = head.seq;
    }
    this.seq = head.seq;
    this.welcomed = true;
    this.away ||= another && this.local.size > 0;
    if (this.sent !== null) {
      // Ordered before the connection went: the document above, or what the host sends next, holds it.
      if (file !== undefined && head.last >= this.sent.id) this.sent = null;
      else if (head.last < this.sent.id) {
        this.sent.offline = another;
        this.sendChange(another);
      }
    }
    if (file !== undefined) this.io.welcome(file, again);
    this.io.peers([...this.peers.values()]);
    this.flush();
  }

  changed(message) {
    const { head } = message;
    if (head.seq !== this.seq + 1) throw new Error(`change ${head.seq} came after ${this.seq}`);
    const own = head.by === this.client && this.sent?.id === head.id ? this.sent : null;
    if (own) {
      for (const each of head.entries) {
        if (each.mine !== true) continue;
        const { entry } = own.changes.get(each.k);
        entry.seq = head.seq;
        this.document.set(each.k, entry);
      }
    }
    const keys = applyChange(this.shell.format, this.document, message, head.seq);
    this.seq = head.seq;
    if (own) {
      this.sent = null;
      for (const note of head.notes ?? []) this.io.told(note);
      // What came back from a connection that was gone and did not fit is not only in a note: it is kept in a file.
      if (own.offline && head.lost?.length > 0) this.io.conflict(this.copyWith(own.changes));
      // Dropped because it was deleted meanwhile: the document has none, so this Blender's goes too.
      for (const key of own.changes.keys()) if (!keys.includes(key)) keys.push(key);
    }
    this.io.changed(keys, head.gone, own !== null);
    if (own) this.flush();
  }

  /** The document as this participant had it, for a copy beside the file. */
  copyWith(changes) {
    const document = new Map(this.document);
    for (const [key, { entry }] of changes) {
      if (entry === null) document.delete(key);
      else document.set(key, entry);
    }
    return writeFile(this.shell, document);
  }

  digest() {
    return digestOf(this.document);
  }
}
