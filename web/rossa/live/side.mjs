/* SPDX-License-Identifier: GPL-2.0-or-later */
// Asks one Blender's Python (live.py) over files in its memory disk; its answers are printed lines. The same in the
// host's core and in the editor's page.
const IN = "/tmp/rossa/live/in/";

export class Side {
  constructor(module) {
    this.module = module;
    this.count = 0;
    this.waits = new Map();
    /** What Blender says without being asked. */
    this.heard = () => {};
  }

  write(path, bytes) {
    const { FS } = this.module;
    // WasmFS's writeFile appends to a file that exists; its unlink answers an error code for one that does not.
    try {
      FS.unlink(path);
    } catch {}
    FS.writeFile(path, bytes);
  }

  read(path) {
    return this.module.FS.readFile(path);
  }

  /** A write of Blender's state, which is read once: a large file twice in its memory is worth avoiding. */
  readOnce(path) {
    const bytes = this.module.FS.readFile(path);
    this.module.FS.unlink(path);
    return bytes;
  }

  /** Takes a printed line; false when it is not one of live.py's. */
  line(line) {
    if (!line.startsWith("ROSSA_LIVE ")) return false;
    const message = JSON.parse(line.slice(11));
    const wait = this.waits.get(message.id);
    if (wait === undefined) this.heard(message);
    else {
      this.waits.delete(message.id);
      if (message.failed === undefined) wait.resolve(message);
      else wait.reject(new Error(message.failed));
    }
    return true;
  }

  tell(request) {
    const place = IN + String(++this.count).padStart(9, "0");
    this.write(`${place}.part`, new TextEncoder().encode(JSON.stringify(request)));
    this.module.FS.rename(`${place}.part`, `${place}.json`);
  }

  ask(request) {
    const id = this.count + 1;
    return new Promise((resolve, reject) => {
      this.waits.set(id, { resolve, reject });
      this.tell({ ...request, id });
    });
  }

  fail(error) {
    for (const wait of this.waits.values()) wait.reject(error);
    this.waits.clear();
  }

  /** Asks Blender to take in what `planTake` found. */
  take(plan, who) {
    const { library, ...rest } = plan;
    const path = "/tmp/rossa/live/in.blend";
    if (library !== null) this.write(path, library);
    return this.ask({ op: "take", ...rest, library: library === null ? null : path, who });
  }
}
