/* SPDX-License-Identifier: GPL-2.0-or-later */
// Run when a release is put together: writes what the core needs to know of its own Blender. `dna.bin` is how this
// build describes its structs, and `build.json` names the build, which a panel and the host must share.
//   node stamp.mjs <release>/core <commit>
import { createHash } from "node:crypto";
import { readdirSync, readFileSync, writeFileSync } from "node:fs";
import path from "node:path";
import { pathToFileURL } from "node:url";

const [folder, commit] = process.argv.slice(2);
const at = (name) => path.join(path.resolve(folder), name);
const { Engine } = await import(pathToFileURL(at("engine.mjs")).href);
const { readFile } = await import(pathToFileURL(at("blend.mjs")).href);
const engine = new Engine(await WebAssembly.compile(readFileSync(at("core_bg.wasm"))));
const version = await engine.ready;
const { out } = await engine.side.ask({ op: "write" });
const { dna } = readFile(new Uint8Array(engine.side.read(out.path))).format;
writeFileSync(at("dna.bin"), dna);
const hash = createHash("sha256").update(dna);
for (const name of readdirSync(at(".")).sort()) if (/\.(mjs|js|py)$/.test(name) && name !== "blender_node.js") hash.update(readFileSync(at(name)));
const build = `${version} ${commit} ${hash.digest("hex").slice(0, 12)}`;
writeFileSync(at("build.json"), `${JSON.stringify({ build })}\n`);
console.log(build);
process.exit(0);
