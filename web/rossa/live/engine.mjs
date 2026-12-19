/* SPDX-License-Identifier: GPL-2.0-or-later */
// Blender with no window in Node: the program ROSSA's host compiled (core_bg.wasm), started with its Python at
// core.py. The thread it is started from carries its files; Blender itself runs on its own threads.
import { closeSync, openSync, readFileSync, readSync } from "node:fs";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";

import { Side } from "./side.mjs";

const at = (path) => fileURLToPath(new URL(path, import.meta.url));

/** Blender's own scripts and data, read from the release's tar where they lie: only what it opens is read. */
const readAssets = (path) => {
  const file = openSync(path, "r");
  const files = new Map();
  const folders = new Map([["", new Set()]]);
  const add = (name, isFolder) => {
    const parts = name.split("/").filter((part) => part && part !== ".");
    let folder = "";
    parts.forEach((part, i) => {
      folders.get(folder).add(part);
      if (i === parts.length - 1 && !isFolder) return;
      folder = folder ? `${folder}/${part}` : part;
      if (!folders.has(folder)) folders.set(folder, new Set());
    });
    return parts.join("/");
  };
  const head = Buffer.alloc(512);
  const text = (from, length) => {
    const field = head.subarray(from, from + length);
    const end = field.indexOf(0);
    return field.toString("utf8", 0, end < 0 ? length : end);
  };
  const read = (place, size) => {
    const out = Buffer.alloc(size);
    readSync(file, out, 0, size, place);
    return out;
  };
  let long = null;
  for (let place = 0; readSync(file, head, 0, 512, place) === 512 && head[0] !== 0;) {
    const size = Number.parseInt(text(124, 12).trim() || "0", 8);
    const kind = String.fromCharCode(head[156]);
    if (kind === "L") long = read(place + 512, size).toString("utf8").replace(/\0+$/, "");
    else if (kind === "x") long = /\d+ path=([^\n]+)\n/.exec(read(place + 512, size).toString("utf8"))?.[1] ?? null;
    else {
      const prefix = text(345, 155);
      const name = add(long ?? (prefix ? `${prefix}/` : "") + text(0, 100), kind === "5");
      long = null;
      if (kind !== "5" && name) files.set(name, { place: place + 512, size });
    }
    place += 512 + Math.ceil(size / 512) * 512;
  }
  const clean = (name) => name.split("/").filter(Boolean).join("/");
  return {
    close: () => closeSync(file),
    stat: (name) => {
      const found = files.get(clean(name));
      if (found) return { size: found.size, isDir: false };
      return folders.has(clean(name)) ? { size: 0, isDir: true } : null;
    },
    readdir: (name) => [...(folders.get(clean(name)) ?? [])],
    readFile: (name) => {
      const found = files.get(clean(name));
      return read(found.place, found.size);
    },
  };
};

/** Each thread holds about 30 MB, and a script rarely uses more than one; renders are the installed Blender's. */
const THREADS = 4;

export class Engine {
  /** `python` holds modules the host adds, by name; agents' scripts can import them too. */
  constructor(module, python = {}) {
    this.stopped = null;
    this.side = null;
    this.printed = [];
    const { promise, resolve, reject } = Promise.withResolvers();
    this.ready = promise;
    // A start nobody waits for yet is told of at the first use.
    promise.catch(() => {});
    this.fail = (reason) => {
      if (this.stopped !== null) return;
      const tail = this.printed.slice(-3).join(" ").slice(0, 400);
      this.stopped = tail ? `${reason} (${tail})` : String(reason);
      const error = new WebAssembly.RuntimeError(this.stopped);
      reject(error);
      this.side?.fail(error);
    };
    const line = (text) => {
      if (this.side?.line(String(text))) return;
      this.printed.push(String(text));
      if (this.printed.length > 50) this.printed.shift();
      if (process.env.ROSSA_LIVE_LOG) process.stderr.write(`${text}\n`);
    };
    const assets = readAssets(at("../assets.tar"));
    const options = {
      arguments: ["-b", "-t", String(THREADS), "--factory-startup", "--disable-autoexec", "--python-exit-code", "3", "--python", "/rossa/core.py"],
      print: line,
      printErr: line,
      geckoProviders: { 0: assets },
      instantiateWasm: (imports, done) => {
        WebAssembly.instantiate(module, imports).then((instance) => done(instance, module), (error) => this.fail(error.message));
        return {};
      },
      preRun: [
        (running) => {
          Object.assign(running.ENV, {
            HOME: "/home/web_user",
            BLENDER_SYSTEM_RESOURCES: "/assets/5.3",
            BLENDER_SYSTEM_PYTHON: "/assets",
            PYTHONHOME: "/assets",
            BLENDER_WEB_ASSET_PROVIDER: "1",
          });
        },
      ],
      onRuntimeInitialized: () => {
        this.side = new Side(options);
        this.side.heard = (message) => {
          if (message.ready) resolve(message.version);
          // ROSSA's host shows it to the agent that waits.
          if (message.progress) globalThis.rossaProgress?.(message.progress);
        };
        options.FS.mkdirTree("/rossa");
        options.FS.mkdirTree("/tmp/rossa/live/in");
        for (const name of ["live", "rossa_addons", "core"]) options.FS.writeFile(`/rossa/${name}.py`, readFileSync(at(`${name}.py`)));
        for (const [name, source] of Object.entries(python)) options.FS.writeFile(`/rossa/${name}.py`, source);
      },
      onAbort: (what) => this.fail(`Blender stopped: ${what}`),
      onExit: (code) => this.fail(`Blender ended (${code})`),
    };
    this.stop = () => {
      this.fail("it was not needed for a while");
      options.PThread?.terminateAllThreads();
      assets.close();
    };
    const start = createRequire(import.meta.url)(at("blender_node.js"));
    start(options).catch((error) => this.fail(String(error?.message ?? error)));
  }
}
