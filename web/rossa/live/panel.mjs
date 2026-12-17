/* SPDX-License-Identifier: GPL-2.0-or-later */
// Keeps one participant's Blender and the live document the same (README.md): what the person did goes out after
// each undo step, and what others did comes in when it cannot disturb them.
import { Follower, planTake } from "./blend.mjs";
import { Replica } from "./replica.mjs";

/** Others' changes come in at most this share of the time, so the editor keeps answering in a busy document. */
const SHARE = 0.4;
/** That share holds while the person used the editor this recently: someone only watching sees each change at once. */
const WORKING = 1000;

export class Panel {
  /**
   * `side` asks this participant's Blender. `open(file)` starts it with the whole document, once. The rest of `io` is
   * the replica's.
   */
  constructor({ token, build, name, io }) {
    this.io = io;
    this.side = null;
    this.follower = new Follower();
    /** What this Blender holds: the host's versions, or the person's own newer ones. */
    this.have = new Map();
    this.behind = new Set();
    this.held = new Set();
    this.busy = false;
    this.taking = false;
    this.resting = false;
    this.touched = -Infinity;
    this.replica = new Replica({
      token,
      build,
      name,
      io: {
        ...io,
        changed: (keys, gone) => {
          for (const key of keys) this.behind.add(key);
          for (const key of gone) this.behind.add(key);
          void this.settle();
        },
        welcome: (file, again) => {
          if (!again) {
            this.have = new Map(this.replica.document);
            io.open(file);
            return;
          }
          // Another whole document: this Blender moves to it by what differs.
          for (const key of new Set([...this.have.keys(), ...this.replica.document.keys()])) {
            if (this.have.get(key) !== this.replica.document.get(key)) this.behind.add(key);
          }
          void this.settle();
        },
      },
    });
  }

  /** This participant's Blender opened the document and wrote it once. */
  ready(side, out) {
    this.side = side;
    this.follower.take(this.read(out), this.have);
    void this.settle();
  }

  read(out) {
    const bytes = this.side.read(out.path);
    return bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes);
  }

  /** This Blender wrote its state after the person did something. */
  wrote(out) {
    const { changed, removed } = this.follower.take(this.read(out), this.have);
    const known = removed.filter((key) => this.have.has(key));
    if (changed.size + known.length > 0) {
      const bases = new Map(this.have);
      for (const entry of changed.values()) this.have.set(entry.key, entry);
      for (const key of known) this.have.delete(key);
      this.follower.adopt(changed.keys());
      this.replica.change([...changed.values()], bases, known);
    }
    // After the caller says the write was read: until then Blender takes nothing in.
    queueMicrotask(() => void this.settle());
  }

  /** The person let go of what they were editing, or took something up: `held` is live.py's `busy`. */
  holds(held) {
    this.busy = held === "*";
    this.held = new Set(held === "*" ? [] : held);
    void this.settle();
  }

  /** The person moved the pointer, pressed a key or turned the wheel in the editor. */
  touch() {
    this.touched = performance.now();
  }

  /** Whether others' changes still wait, for a tool to end or for the host to confirm the person's own. */
  get waiting() {
    return this.behind.size > 0;
  }

  async settle() {
    if (this.side === null || this.taking || this.resting || this.busy) return;
    this.taking = true;
    const began = performance.now();
    let took = false;
    try {
      while (!this.busy) {
        const document = new Map(this.replica.document);
        const keys = [];
        const gone = [];
        for (const key of this.behind) {
          const now = document.get(key);
          const mine = this.have.get(key);
          if (now === mine) this.behind.delete(key);
          else if (this.held.has(key) || this.replica.owns(key)) continue;
          else if (now === undefined) gone.push(key);
          else if (mine !== undefined && now.bytes === mine.bytes) {
            this.have.set(key, now);
            this.behind.delete(key);
          } else keys.push(key);
        }
        if (keys.length + gone.length === 0) break;
        const shell = this.replica.shell;
        const answer = await this.side.take(planTake(shell, this.have, document, keys, gone), "Change by someone else");
        if (answer.busy) {
          this.busy = true;
          break;
        }
        if (answer.held) {
          this.held = new Set(answer.held);
          continue;
        }
        // The person did something first, or the last write is still being read: a moment later.
        if (answer.dirty) {
          setTimeout(() => void this.settle(), 50);
          break;
        }
        for (const key of keys) {
          this.have.set(key, document.get(key));
          if (this.replica.document.get(key) === document.get(key)) this.behind.delete(key);
        }
        for (const key of gone) {
          this.have.delete(key);
          if (!this.replica.document.has(key)) this.behind.delete(key);
        }
        this.follower.take(this.read(answer.out), this.have);
        this.side.done?.();
        took = true;
        this.io.took?.(keys, gone, answer.ms);
        if (this.behind.size > 0) break;
      }
    } finally {
      this.taking = false;
    }
    if (!took || performance.now() - this.touched > WORKING) return;
    this.resting = true;
    setTimeout(
      () => {
        this.resting = false;
        void this.settle();
      },
      ((performance.now() - began) * (1 - SHARE)) / SHARE,
    );
  }
}
