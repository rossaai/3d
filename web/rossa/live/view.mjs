/* SPDX-License-Identifier: GPL-2.0-or-later */
// Watching a live document without Blender (README.md, "Viewers"). The core works the scene out and sends each shape
// once by its hash, then only what moved; this draws it with WebGL 2. A few kilobytes instead of Blender's download,
// so it runs on a phone. It changes nothing in the document.
import { framesOf, Joiner, pack, unpack } from "./wire.mjs";

const through = async (bytes, stream) => new Uint8Array(await new Response(new Blob([bytes]).stream().pipeThrough(stream)).arrayBuffer());

const VERTEX = `#version 300 es
layout(location = 0) in vec3 position;
layout(location = 1) in vec3 normal;
uniform mat4 model, view, projection;
uniform mat3 turn;
out vec3 vNormal;
out vec3 vPlace;
void main() {
  vec4 world = model * vec4(position, 1.0);
  vPlace = world.xyz;
  vNormal = turn * normal;
  gl_Position = projection * view * world;
}`;
const FRAGMENT = `#version 300 es
precision highp float;
in vec3 vNormal;
in vec3 vPlace;
uniform vec4 colour;
uniform vec3 eye;
out vec4 outColour;
void main() {
  vec3 n = normalize(vNormal);
  vec3 toEye = normalize(eye - vPlace);
  if (dot(n, toEye) < 0.0) n = -n;
  vec3 key = normalize(vec3(0.4, -0.6, 0.8));
  float diffuse = max(dot(n, key), 0.0);
  float sky = 0.5 + 0.5 * n.z;
  float rim = pow(1.0 - max(dot(n, toEye), 0.0), 3.0) * 0.15;
  vec3 lit = colour.rgb * (0.25 + 0.35 * sky + 0.65 * diffuse) + rim;
  outColour = vec4(pow(lit, vec3(1.0 / 2.2)), colour.a);
}`;

// ---- Small matrix helpers (column-major, as WebGL takes them) ------------------------------------------------------
const multiply = (a, b) => {
  const out = new Float32Array(16);
  for (let c = 0; c < 4; c++) for (let r = 0; r < 4; r++) out[c * 4 + r] = a[r] * b[c * 4] + a[4 + r] * b[c * 4 + 1] + a[8 + r] * b[c * 4 + 2] + a[12 + r] * b[c * 4 + 3];
  return out;
};
const perspective = (fov, aspect, near, far) => {
  const f = 1 / Math.tan(fov / 2);
  return new Float32Array([f / aspect, 0, 0, 0, 0, f, 0, 0, 0, 0, (far + near) / (near - far), -1, 0, 0, (2 * far * near) / (near - far), 0]);
};
const lookAt = (eye, target) => {
  const z = normalize(sub(eye, target));
  let x = cross([0, 0, 1], z);
  if (Math.hypot(...x) < 1e-6) x = [1, 0, 0];
  x = normalize(x);
  const y = cross(z, x);
  return new Float32Array([x[0], y[0], z[0], 0, x[1], y[1], z[1], 0, x[2], y[2], z[2], 0, -dot(x, eye), -dot(y, eye), -dot(z, eye), 1]);
};
const sub = (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
const normalize = (a) => {
  const l = Math.hypot(...a) || 1;
  return [a[0] / l, a[1] / l, a[2] / l];
};
/** The normal matrix of a model matrix: its upper 3x3, inverted and transposed. */
const normalMatrix = (m) => {
  const [a, b, c, d, e, f, g, h, i] = [m[0], m[1], m[2], m[4], m[5], m[6], m[8], m[9], m[10]];
  const A = e * i - f * h, B = -(d * i - f * g), C = d * h - e * g;
  const det = a * A + b * B + c * C || 1;
  return new Float32Array([A / det, B / det, C / det, -(b * i - c * h) / det, (a * i - c * g) / det, -(a * h - b * g) / det, (b * f - c * e) / det, -(a * f - c * d) / det, (a * e - b * d) / det]);
};

/**
 * Watches the document `link` invites to, drawing on `canvas`. `send(message)` posts to ROSSA's panel as the editor's
 * page does (`live-connect`, `live-send`, `live-close`); `failed(text)` says why it cannot.
 */
export const watch = ({ link, canvas, send, failed, told = () => {}, shown = () => {} }) => {
  const token = link.slice(link.lastIndexOf("/") + 1);
  const gl = canvas.getContext("webgl2", { antialias: true, alpha: false });
  if (gl === null) {
    failed("This browser cannot draw 3D (no WebGL 2).");
    return { message() {}, state: () => ({}) };
  }
  const compile = (kind, text) => {
    const shader = gl.createShader(kind);
    gl.shaderSource(shader, text);
    gl.compileShader(shader);
    if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(shader));
    return shader;
  };
  const program = gl.createProgram();
  gl.attachShader(program, compile(gl.VERTEX_SHADER, VERTEX));
  gl.attachShader(program, compile(gl.FRAGMENT_SHADER, FRAGMENT));
  gl.linkProgram(program);
  const at = Object.fromEntries(["model", "view", "projection", "turn", "colour", "eye"].map((name) => [name, gl.getUniformLocation(program, name)]));
  gl.enable(gl.DEPTH_TEST);

  /** Shapes by hash: their buffers on the graphics card. Nodes by name: which shape, where, in what colours. */
  const shapes = new Map();
  const nodes = new Map();
  let back = [0.05, 0.05, 0.05];
  let seq = -1;
  let bytesIn = 0;
  let firstAt = null;
  const opened = performance.now();

  const upload = (shape, bytes) => {
    if (shapes.has(shape.g)) return;
    const points = shape.v * 12;
    const normals = shape.v * 4;
    const wide = shape.v >= 65536;
    const vao = gl.createVertexArray();
    gl.bindVertexArray(vao);
    const vertices = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, vertices);
    gl.bufferData(gl.ARRAY_BUFFER, bytes.subarray(0, points + normals), gl.STATIC_DRAW);
    gl.enableVertexAttribArray(0);
    gl.vertexAttribPointer(0, 3, gl.FLOAT, false, 0, 0);
    gl.enableVertexAttribArray(1);
    gl.vertexAttribPointer(1, 3, gl.BYTE, true, 4, points);
    const indices = gl.createBuffer();
    gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, indices);
    gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, bytes.subarray(points + normals), gl.STATIC_DRAW);
    gl.bindVertexArray(null);
    shapes.set(shape.g, { ...shape, vao, buffers: [vertices, indices], type: wide ? gl.UNSIGNED_INT : gl.UNSIGNED_SHORT, size: wide ? 4 : 2 });
  };
  const forget = () => {
    const used = new Set([...nodes.values()].map((node) => node.g));
    for (const [g, shape] of shapes) {
      if (used.has(g)) continue;
      gl.deleteVertexArray(shape.vao);
      for (const buffer of shape.buffers) gl.deleteBuffer(buffer);
      shapes.delete(g);
    }
  };

  // ---- The camera: drag turns, two fingers or the wheel go nearer, shift or a right drag moves ------------------
  const camera = { target: [0, 0, 0], distance: 10, yaw: -0.8, pitch: 0.45, fov: 0.7, framed: false };
  const frame = () => {
    const lo = [Infinity, Infinity, Infinity];
    const hi = [-Infinity, -Infinity, -Infinity];
    for (const node of nodes.values()) {
      const shape = shapes.get(node.g);
      if (!shape) continue;
      for (const corner of [0, 1, 2, 3, 4, 5, 6, 7]) {
        const p = [shape.box[corner & 1 ? 3 : 0], shape.box[corner & 2 ? 4 : 1], shape.box[corner & 4 ? 5 : 2]];
        const m = node.m;
        const w = [0, 1, 2].map((r) => m[r] * p[0] + m[4 + r] * p[1] + m[8 + r] * p[2] + m[12 + r]);
        for (let i = 0; i < 3; i++) {
          lo[i] = Math.min(lo[i], w[i]);
          hi[i] = Math.max(hi[i], w[i]);
        }
      }
    }
    if (!Number.isFinite(lo[0])) return;
    camera.target = [0, 1, 2].map((i) => (lo[i] + hi[i]) / 2);
    camera.distance = Math.max(0.01, Math.hypot(hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2]) * 1.1);
    camera.framed = true;
  };
  /** Starts where the scene's camera looks from, turning about the point of the scene in front of it. */
  const fromCamera = ({ m, fov }) => {
    frame();
    const eye = [m[12], m[13], m[14]];
    const forward = normalize([-m[8], -m[9], -m[10]]);
    const ahead = Math.max(0.01, dot(sub(camera.target, eye), forward));
    camera.target = eye.map((v, i) => v + forward[i] * ahead);
    camera.distance = ahead;
    camera.pitch = Math.asin(Math.max(-1, Math.min(1, -forward[2])));
    camera.yaw = Math.atan2(-forward[1], -forward[0]);
    camera.fov = fov;
  };
  const pointers = new Map();
  let pinch = null;
  canvas.style.touchAction = "none";
  canvas.addEventListener("pointerdown", (event) => {
    canvas.setPointerCapture(event.pointerId);
    pointers.set(event.pointerId, { x: event.clientX, y: event.clientY, pan: event.button === 2 || event.shiftKey });
  });
  canvas.addEventListener("pointermove", (event) => {
    const was = pointers.get(event.pointerId);
    if (!was) return;
    const dx = event.clientX - was.x;
    const dy = event.clientY - was.y;
    was.x = event.clientX;
    was.y = event.clientY;
    if (pointers.size === 2) {
      const [a, b] = [...pointers.values()];
      const apart = Math.hypot(a.x - b.x, a.y - b.y);
      if (pinch !== null && apart > 0) camera.distance *= pinch / apart;
      pinch = apart;
    } else if (was.pan) {
      const scale = camera.distance / canvas.clientHeight;
      const right = [-Math.sin(camera.yaw), Math.cos(camera.yaw), 0];
      const up = cross(normalize(eyeOffset()), right);
      camera.target = camera.target.map((v, i) => v - right[i] * dx * scale + up[i] * dy * scale);
    } else {
      camera.yaw -= dx * 0.008;
      camera.pitch = Math.max(-1.55, Math.min(1.55, camera.pitch + dy * 0.008));
    }
    draw();
  });
  const up = (event) => {
    pointers.delete(event.pointerId);
    pinch = null;
  };
  canvas.addEventListener("pointerup", up);
  canvas.addEventListener("pointercancel", up);
  canvas.addEventListener("contextmenu", (event) => event.preventDefault());
  canvas.addEventListener("dblclick", () => {
    camera.fov = 0.7;
    frame();
    draw();
  });
  canvas.addEventListener("wheel", (event) => {
    event.preventDefault();
    camera.distance *= Math.exp(event.deltaY * 0.001);
    draw();
  }, { passive: false });
  const eyeOffset = () => [Math.cos(camera.pitch) * Math.cos(camera.yaw), Math.cos(camera.pitch) * Math.sin(camera.yaw), Math.sin(camera.pitch)].map((v) => v * camera.distance);

  // ---- Drawing, only when something changed ------------------------------------------------------------------
  let asked = false;
  const draw = () => {
    if (asked) return;
    asked = true;
    requestAnimationFrame(paint);
  };
  const paint = () => {
    asked = false;
    const ratio = Math.min(devicePixelRatio || 1, 2);
    const width = Math.max(1, Math.round(canvas.clientWidth * ratio));
    const height = Math.max(1, Math.round(canvas.clientHeight * ratio));
    if (canvas.width !== width || canvas.height !== height) {
      canvas.width = width;
      canvas.height = height;
    }
    gl.viewport(0, 0, width, height);
    gl.clearColor(...back.map((v) => Math.pow(v, 1 / 2.2)), 1);
    gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
    gl.useProgram(program);
    const eye = camera.target.map((v, i) => v + eyeOffset()[i]);
    gl.uniformMatrix4fv(at.view, false, lookAt(eye, camera.target));
    gl.uniformMatrix4fv(at.projection, false, perspective(camera.fov, width / height, camera.distance / 1000, camera.distance * 100));
    gl.uniform3fv(at.eye, eye);
    for (const node of nodes.values()) {
      const shape = shapes.get(node.g);
      if (!shape) continue;
      gl.uniformMatrix4fv(at.model, false, node.matrix);
      gl.uniformMatrix3fv(at.turn, false, node.turn);
      gl.bindVertexArray(shape.vao);
      for (const [slot, start, count] of shape.groups) {
        gl.uniform4fv(at.colour, node.c[Math.min(slot, node.c.length - 1)] ?? [0.8, 0.8, 0.8, 1]);
        gl.drawElements(gl.TRIANGLES, count, shape.type, start * shape.size);
      }
    }
    gl.bindVertexArray(null);
    if (firstAt === null && seq >= 0) {
      firstAt = performance.now() - opened;
      shown({ ms: Math.round(firstAt), bytes: bytesIn });
    }
  };
  new ResizeObserver(draw).observe(canvas);

  // ---- The connection --------------------------------------------------------------------------------------
  let joiner = new Joiner();
  let hearing = Promise.resolve();
  const take = ({ head, parts }) => {
    if (head.t === "refused") return failed(head.reason);
    if (head.t === "told") return told(head.text);
    if (head.t !== "view") return;
    seq = head.seq;
    back = head.back ?? back;
    // A first view after joining again brings everything; what was drawn before goes.
    if (head.first) nodes.clear();
    head.shapes.forEach((shape, i) => upload(shape, parts[i]));
    for (const name of head.gone) nodes.delete(name);
    for (const node of head.put) nodes.set(node.n, { ...node, matrix: new Float32Array(node.m), turn: normalMatrix(node.m) });
    forget();
    if (!camera.framed) {
      if (head.camera) fromCamera(head.camera);
      else frame();
    }
    draw();
  };
  const hear = (frame) => {
    bytesIn += frame.length;
    const whole = joiner.add(frame);
    if (whole === null) return;
    hearing = hearing
      .then(async () => take(unpack(whole.gzipped ? await through(whole.body, new DecompressionStream("gzip")) : whole.body)))
      .catch((error) => failed(String(error?.message ?? error)));
  };
  send({ type: "live-connect" });
  return {
    message(message) {
      if (message.type === "live-open") {
        joiner = new Joiner();
        for (const frame of framesOf(pack({ t: "hello", token, view: true }), false)) send({ type: "live-send", bytes: frame });
      } else if (message.type === "live-frames") for (const frame of message.frames) hear(frame);
      else if (message.type === "live-closed") setTimeout(() => send({ type: "live-connect" }), 100);
    },
    /** For tests and the panel: how far it is. */
    state: () => ({ seq, nodes: nodes.size, shapes: shapes.size, bytes: bytesIn, firstMs: firstAt === null ? null : Math.round(firstAt) }),
  };
};
