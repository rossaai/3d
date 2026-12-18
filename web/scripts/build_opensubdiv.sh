#!/usr/bin/env bash
# OpenSubdiv 3.7.0 → wasm-sysroot. Subdivision Surface, Multires and Cycles'
# subdivision evaluate with it (WITH_OPENSUBDIV); without it all three do nothing.
#
# It needs no OpenGL here: Blender brings its own GPU buffers and evaluator, and
# takes from osdGPU only the GLSL text of the patch basis. So osdGPU is built as
# that one source file, without OpenSubdiv's GL loader (which opens libGL with
# dlopen). TBB and OpenMP only serve evaluators Blender does not use.
set -euo pipefail
source "$(dirname "$0")/dep_common.sh"
src=$(fetch_extract \
  "https://github.com/PixarAnimationStudios/OpenSubdiv/archive/v3_7_0.tar.gz" \
  "opensubdiv-v3_7_0.tar.gz" "OpenSubdiv-3_7_0")
em_cmake "$src" opensubdiv \
  -DOSD_PATCH_SHADER_SOURCE_GLSL=ON \
  -DNO_OPENGL=ON \
  -DNO_METAL=ON \
  -DNO_DX=ON \
  -DNO_CUDA=ON \
  -DNO_OPENCL=ON \
  -DNO_CLEW=ON \
  -DNO_TBB=ON \
  -DNO_OMP=ON \
  -DNO_PTEX=ON \
  -DNO_GLEW=ON \
  -DNO_GLFW=ON \
  -DNO_DOC=ON \
  -DNO_EXAMPLES=ON \
  -DNO_TUTORIALS=ON \
  -DNO_REGRESSION=ON \
  -DNO_TESTS=ON \
  -DNO_GLTESTS=ON

# intern/opensubdiv includes these two for their types only, and OpenSubdiv
# installs them only with its GL code.
cp -f "$src/opensubdiv/osd/glPatchTable.h" "$src/opensubdiv/osd/glVertexBuffer.h" \
  "$SYSROOT/include/opensubdiv/osd/"
log "done"
