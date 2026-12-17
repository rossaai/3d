/* SPDX-License-Identifier: GPL-2.0-or-later */
// A participant without Blender, for ROSSA's stress and chaos harnesses: it edits the datablocks themselves, so many
// of them cost little and what is measured is the host.
import { gunzipSync, gzipSync } from "node:zlib";

import { addressOf, objectsOf, withLinked, withName } from "./blend.mjs";
import { Replica } from "./replica.mjs";
import { framesOf, Joiner, worthPacking } from "./wire.mjs";

/**
 * The test participants' edits, on datablocks: `entry(key)` is what this participant has, `change(entries)` makes
 * them its own.
 */
export const testEdit = (format, entry, document, command, params, change) => {
  if (command === "object.add") {
    const scene = [...document.values()].find((each) => each.code === "SC");
    const like = [...document.values()].find((each) => each.code === "OB");
    let key = `OB${params.name}`;
    for (let n = 1; entry(key) !== undefined; n++) key = `OB${params.name}.${String(n).padStart(3, "0")}`;
    const made = { key, code: "OB", address: addressOf(key), bytes: withName(format, like.bytes, key, params.location, true) };
    change([made, { ...entry(scene.key), bytes: withLinked(format, entry(scene.key), made.address), seq: undefined }]);
    return { name: key.slice(2) };
  }
  if (command === "object.move") {
    const key = `OB${params.name}`;
    const was = entry(key);
    if (was === undefined) throw new Error(`there is no ${params.name}`);
    change([{ ...was, bytes: withName(format, was.bytes, key, params.location, false), seq: undefined }]);
    return { name: params.name };
  }
  if (command === "document.inspect") return { objects: objectsOf(format, document) };
  if (command === "object.get") return objectsOf(format, document).find((each) => each.name === params.name) ?? null;
  throw new Error(`the test panel has no ${command}`);
};

export const testPanel = (build) =>
  class LivePanel {
    constructor(link, name) {
      this.out = [];
      this.joiner = new Joiner();
      this.reason = null;
      this.notes = [];
      this.here = [];
      this.copies = 0;
      this.replica = new Replica({
        token: link.slice(link.lastIndexOf("/") + 1),
        build,
        name,
        io: {
          send: (body) => {
            const gzipped = worthPacking(body);
            this.out.push(...framesOf(gzipped ? new Uint8Array(gzipSync(body, { level: 1 })) : body, gzipped));
          },
          changed: () => {},
          welcome: () => {},
          told: (note) => this.notes.push(note),
          refused: (reason) => {
            this.reason = reason;
          },
          conflict: () => {
            this.copies++;
          },
          peers: (peers) => {
            this.here = peers;
          },
        },
      });
      this.replica.connected();
    }

    receive(frame) {
      const whole = this.joiner.add(frame);
      if (whole) this.replica.receive(whole.gzipped ? new Uint8Array(gunzipSync(whole.body)) : whole.body);
    }

    take() {
      return this.out.splice(0);
    }

    reconnect() {
      this.joiner = new Joiner();
      this.out = [];
      this.replica.connected();
    }

    /** This participant's view: the host's document with its own unconfirmed changes. */
    entry(key) {
      const { replica } = this;
      const own = replica.local.get(key) ?? replica.sent?.changes.get(key);
      return own === undefined ? replica.document.get(key) : (own.entry ?? undefined);
    }

    execute(command, text) {
      if (this.freed) throw new Error("this panel closed");
      const { replica } = this;
      const answer = testEdit(replica.shell.format, (key) => this.entry(key), replica.document, command, JSON.parse(text), (entries) => {
        const bases = new Map();
        for (const entry of entries) {
          const base = this.entry(entry.key);
          if (base !== undefined) bases.set(entry.key, base);
        }
        replica.change(entries, bases, []);
      });
      return JSON.stringify(answer);
    }

    free() {
      this.freed = true;
    }

    cursor(x, y) {
      this.replica.presence([], [x, y, 0]);
    }
    pending() {
      return this.replica.pending;
    }
    seq() {
      return this.replica.seq;
    }
    joined() {
      return this.replica.welcomed;
    }
    peers() {
      return JSON.stringify(this.here);
    }
    digest() {
      return this.replica.digest();
    }
    status() {
      return JSON.stringify({ refused: this.reason, notes: this.notes, copies: this.copies });
    }
  };
