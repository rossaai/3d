/* SPDX-License-Identifier: GPL-2.0-or-later */
// A live document in the editor's page (README.md). ROSSA's page carries the frames and starts Blender with what
// `join` hands it; everything else about the document is here.
import { Panel } from "./panel.mjs";
import { Side } from "./side.mjs";
import { framesOf, Joiner, worthPacking } from "./wire.mjs";

const here = (name) => new URL(name, import.meta.url);
const through = async (bytes, stream) => new Uint8Array(await new Response(new Blob([bytes]).stream().pipeThrough(stream)).arrayBuffer());
/** Keys that end what was typed in a field. */
const DONE = new Set(["Enter", "Escape", "Tab"]);
const TYPING = 1500;
const MOUSE = 100;

/**
 * Joins the document `link` invites to. `send(message)` posts to ROSSA's panel: `live-connect`, `live-send` with
 * a frame's bytes, `live-close`. `place(event)` gives an event's place in Blender's pixels.
 */
export const join = ({ link, name, canvas, place, send, failed, conflict }) => {
  const token = link.slice(link.lastIndexOf("/") + 1);
  const opened = Promise.withResolvers();
  const texts = Promise.all(["live.py", "panel.py"].map((file) => fetch(here(file), { credentials: "omit" }).then((answer) => answer.text())));
  let connected = false;
  let joiner = new Joiner();
  let side = null;
  let panel = null;
  // What goes out and what comes in each keep their order, whatever packing a message takes.
  let sending = Promise.resolve();
  let hearing = Promise.resolve();
  let connection = 0;
  let outgoing = 0;

  const io = {
    send: (body) => {
      const of = connection;
      outgoing++;
      sending = sending
        .then(async () => {
          const gzipped = worthPacking(body);
          const packed = gzipped ? await through(body, new CompressionStream("gzip")) : body;
          if (of === connection && connected) for (const frame of framesOf(packed, gzipped)) send({ type: "live-send", bytes: frame });
        })
        .catch((error) => failed(String(error?.message ?? error)))
        .finally(() => {
          outgoing--;
        });
    },
    open: opened.resolve,
    told: (text) => side?.tell({ op: "told", text }),
    refused: (reason) => {
      opened.reject(new Error(reason));
      failed(reason);
    },
    conflict,
    peers: (peers) => side?.tell({ op: "peers", peers }),
  };
  fetch(here("build.json"), { credentials: "omit" })
    .then((answer) => answer.json())
    .then(({ build }) => {
      panel = new Panel({ token, build, name, io });
      send({ type: "live-connect" });
    })
    .catch((error) => opened.reject(error));

  const hear = (frame) => {
    const whole = joiner.add(frame);
    if (whole === null) return;
    const of = connection;
    hearing = hearing
      .then(async () => {
        const body = whole.gzipped ? await through(whole.body, new DecompressionStream("gzip")) : whole.body;
        if (of === connection) panel.replica.receive(body);
      })
      .catch((error) => {
        // This copy does not follow on from the host's: a fresh connection brings the document again.
        console.warn("The live document is read again.", error);
        if (of !== connection) return;
        panel.replica.seq = -1;
        reconnect();
      });
  };
  const closed = () => {
    connected = false;
    connection++;
    joiner = new Joiner();
  };
  const reconnect = () => {
    closed();
    send({ type: "live-close" });
    send({ type: "live-connect" });
  };

  // ---- The person's hands, which Blender's Python cannot see ---------------------------------------------------
  let pressed = 0;
  let typing = 0;
  let full = false;
  let mouse = null;
  let mouseSent = 0;
  const hands = () => {
    const now = pressed > 0 || typing > performance.now();
    if (now === full || side === null) return;
    full = now;
    side.tell({ op: "hands", full });
  };
  const listen = () => {
    const touch = () => panel.touch();
    canvas.addEventListener("pointerdown", () => {
      pressed++;
      hands();
    }, true);
    canvas.addEventListener("pointerdown", touch, true);
    canvas.addEventListener("pointermove", touch, true);
    canvas.addEventListener("wheel", touch, { capture: true, passive: true });
    addEventListener("keydown", touch, true);
    const released = () => {
      pressed = 0;
      setTimeout(hands, 30);
    };
    addEventListener("pointerup", released, true);
    addEventListener("pointercancel", released, true);
    addEventListener("blur", () => {
      typing = 0;
      released();
    });
    addEventListener("keydown", (event) => {
      typing = DONE.has(event.key) || event.ctrlKey || event.metaKey || event.key.length > 1 ? 0 : performance.now() + TYPING;
      hands();
      setTimeout(hands, TYPING + 20);
    }, true);
    const point = (at) => {
      mouse = at;
      const wait = mouseSent + MOUSE - performance.now();
      if (wait > 0) return;
      mouseSent = performance.now();
      setTimeout(() => side.tell({ op: "mouse", at: mouse }), MOUSE);
    };
    canvas.addEventListener("pointermove", (event) => point(place(event)), true);
    canvas.addEventListener("pointerleave", () => point(null), true);
  };

  const heard = (message) => {
    if (message.wrote) {
      try {
        panel.wrote(message.wrote);
      } finally {
        side.tell({ op: "read" });
      }
    } else if (message.held) panel.holds(message.held);
    else if (message.presence) panel.replica.presence(message.presence.select, message.presence.point);
  };

  return {
    /** The whole document as a file, for Blender to open. */
    file: opened.promise,
    /** Python for Blender's start, after ROSSA's own; `work` is the variable that names the open file. */
    python: texts.then(([live, own]) => [
      "os.makedirs('/tmp/rossa/live/in', exist_ok=True)",
      "os.makedirs('/tmp/rossa/lib', exist_ok=True)",
      `open('/tmp/rossa/lib/live.py', 'w').write(${JSON.stringify(live)})`,
      `open('/tmp/rossa/lib/panel.py', 'w').write(${JSON.stringify(own)})`,
      "if '/tmp/rossa/lib' not in sys.path: sys.path.append('/tmp/rossa/lib')",
      "import panel",
      "panel.start(WORK)",
    ]),
    /** Blender runs and answers. */
    async start(module) {
      side = new Side(module);
      side.heard = heard;
      const { out } = await side.ask({ op: "write" });
      listen();
      const done = () => side.tell({ op: "read" });
      panel.ready({ read: (path) => side.read(path), take: (plan, who) => side.take(plan, who), done }, out);
      done();
      io.peers([...panel.replica.peers.values()]);
    },
    line: (text) => side !== null && side.line(text),
    message(message) {
      if (message.type === "live-open") {
        connected = true;
        panel.replica.connected();
      } else if (message.type === "live-frames") for (const data of message.frames) hear(data);
      else if (message.type === "live-closed") {
        if (!connected) return;
        closed();
        // The panel joins again by itself, and this asks for a seat in it.
        setTimeout(() => send({ type: "live-connect" }), 100);
      }
    },
    /** Settles once everything the person did is on its way to the host. */
    async kept() {
      const until = performance.now() + 5000;
      await new Promise((resolve) => setTimeout(resolve, 60));
      while (performance.now() < until && (full || outgoing > 0 || panel.replica.local.size > 0)) await new Promise((resolve) => setTimeout(resolve, 20));
    },
    /** For tests: whether nothing waits on either side, and a hash of the document. */
    state: () => ({ seq: panel.replica.seq, pending: panel.replica.pending, behind: panel.behind.size, digest: panel.replica.digest(), peers: panel.replica.peers.size, waiting: [...panel.behind], held: [...panel.held], busy: panel.busy, taking: panel.taking, resting: panel.resting }),
  };
};
