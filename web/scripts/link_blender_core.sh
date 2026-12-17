#!/usr/bin/env bash
# Links Blender for Node from the objects of the browser build: the core of ROSSA's live 3D documents
# (rossa/live/README.md). Nothing is compiled; both programs come from one set of objects, so they write a
# file with the same bytes. It has no interface to draw, so it leaves wink out (EEVEE and Workbench with it;
# Cycles renders on the processor) and starts few threads.
#
# Runs after link_blender_release.sh. Fills $OUT (demo/public/core by default), which the release ships as core/.
set -euo pipefail
ROOT="${ROOT:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export PATH="$ROOT/emsdk/upstream/emscripten:$PATH"
BUILD="${BUILD:-$ROOT/build-blender-gl}"
OUT="${OUT:-$HERE/demo/public/core}"
SYSROOT="$ROOT/wasm-sysroot"
THREADS="${THREADS:-6}"
mkdir -p "$OUT"

raw=$(ninja -C "$BUILD" -t commands blender | grep -- "-o bin/blender.js" | tail -1)
cmd=${raw#*&& }
cmd=${cmd%% && cd *}
cmd=${cmd/-o bin\/blender.js/-o $OUT/blender_node.js}
cmd=${cmd//-sNODERAWFS=1/}
"$ROOT/emsdk/upstream/emscripten/em++" -O2 -pthread -c "$HERE/cmake/stubs/extra_stubs.cc" -o "$OUT/extra_stubs.o"

FLAGS="-pthread -sEXIT_RUNTIME=0 ${RELEASE_DEBUG:-} -O1 \
  -sALLOW_MEMORY_GROWTH=1 -sINITIAL_MEMORY=268435456 -sMAXIMUM_MEMORY=${MAX_MEMORY:-4294967296} \
  -sSTACK_SIZE=16777216 -sDEFAULT_PTHREAD_STACK_SIZE=4194304 \
  -sPTHREAD_POOL_SIZE=$THREADS -sPTHREAD_POOL_SIZE_STRICT=0 -sPROXY_TO_PTHREAD=1 \
  -sWASM_BIGINT=1 -sEXPORTED_FUNCTIONS=_main,_malloc,_free \
  --use-port=sqlite3 --use-port=bzip2 -Wl,--allow-multiple-definition \
  $SYSROOT/lib/libbrotlidec.a $SYSROOT/lib/libbrotlicommon.a $OUT/extra_stubs.o \
  -sWASMFS -sFORCE_FILESYSTEM=1 -std=c++17 -I$ROOT/emsdk/upstream/emscripten/system/lib/wasmfs \
  $HERE/demo/localdir_backend.cpp $HERE/demo/provider_backend.cpp \
  --js-library $HERE/demo/localdir_lib.js --js-library $HERE/demo/provider-fs.js \
  -sEXPORTED_RUNTIME_METHODS=FS,ENV,HEAPU8,PThread \
  -sENVIRONMENT=node -sMODULARIZE=1 -sEXPORT_NAME=createBlender -sASSERTIONS=1 -sERROR_ON_UNDEFINED_SYMBOLS=0 \
  $SYSROOT/lib/numpy_inittab.o $SYSROOT/lib/libnumpy.a"

echo ">> linking blender for Node → $OUT"
( cd "$BUILD" && eval "$cmd $FLAGS" )
rm -f "$OUT/extra_stubs.o"
mv "$OUT/blender_node.wasm" "$OUT/core_bg.wasm"

# The rest of the core is as it lies in rossa/live; stamp.mjs starts it once to learn how this build lays out a file.
cp "$HERE"/rossa/live/*.mjs "$HERE"/rossa/live/core.js "$HERE"/rossa/live/*.py "$OUT/"
if [ -f "$OUT/../assets.tar.zst" ]; then
  zstd -q -d -f "$OUT/../assets.tar.zst" -o "$OUT/../assets.tar"
  node "$OUT/stamp.mjs" "$OUT" "$(git -C "$HERE" rev-parse --short HEAD)"
  rm "$OUT/../assets.tar"
  zstd -q -f --ultra -21 -T0 --rm "$OUT/core_bg.wasm" -o "$OUT/core_bg.wasm.zst"
else
  echo "!! no assets.tar.zst beside it: run link_blender_release.sh first, then this again" >&2
fi
ls -la "$OUT"
