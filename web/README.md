# Blender in the browser

This folder builds Blender (the repository around it) for WebAssembly: the
emscripten toolchain, every dependency, Blender itself, and the static page
that runs it. It is the build harness of
[HeyPuter/blender-wasm](https://github.com/HeyPuter/blender-wasm) by Puter
Technologies, brought here with its history; the wasm changes to Blender are
HeyPuter's commits on [HeyPuter/blender](https://github.com/HeyPuter/blender),
carried onto Blender's stable release (v5.3.1). Both are GPL-2.0-or-later, as is
Blender.

The release build draws with Blender's OpenGL backend on wink (Mesa on WebGPU).
HeyPuter's experimental WebGPU backend is carried too, but its EEVEE shader
workarounds were written for the 5.3 alpha and are not part of this base.

## Building

```bash
source scripts/host_env.sh   # macOS hosts only: GNU tools and a local cmake/ninja/meson
make toolchain blender-assets
WEBGPU_DEPS=0 make deps      # the OpenGL (wink) build skips Tint/SPIRV/shaderc
make dep-python dep-numpy dep-epoxy dep-wink
make blender-release-gl      # demo/public/{blender.js,blender.wasm.zst,assets.tar.zst,...}
cd demo && npm ci && npm run build
```

The build outputs (`emsdk/`, `deps/`, `wasm-sysroot/`, `build-blender-gl/`,
`demo/dist/`) stay in this folder and are ignored by git.

`rossa/rebrand.py` runs while the assets are staged and leaves out Blender's
Help menu, splash screen and About box; `ROSSA_REBRAND=0` keeps them.
