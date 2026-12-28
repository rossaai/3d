#!/usr/bin/env bash
# Manifold 3.5.2 → wasm-sysroot: the Boolean solver that always gives a closed solid
# (WITH_MANIFOLD). Without it every solver runs as float, which breaks where faces of
# both objects lie in one plane. Same options as Blender's own build
# (build_files/build_environment/cmake/manifold.cmake). Needs TBB.
set -euo pipefail
source "$(dirname "$0")/dep_common.sh"
src=$(fetch_extract \
  "https://github.com/elalish/manifold/archive/refs/tags/v3.5.2.tar.gz" \
  "manifold-v3.5.2.tar.gz" "manifold-3.5.2")
em_cmake "$src" manifold \
  -DMANIFOLD_JSBIND=OFF \
  -DMANIFOLD_CBIND=OFF \
  -DMANIFOLD_PYBIND=OFF \
  -DMANIFOLD_PAR=ON \
  -DMANIFOLD_CROSS_SECTION=OFF \
  -DMANIFOLD_DEBUG=OFF \
  -DMANIFOLD_TEST=OFF \
  -DMANIFOLD_DOWNLOADS=OFF \
  -DTRACY_ENABLE=OFF
log "done"
