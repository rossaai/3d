# Source before `make` on a macOS host: the build scripts use GNU flags
# (sed -i, stat -c, install -D, xargs --no-run-if-empty), so Homebrew's GNU
# coreutils, sed and findutils come first, and cmake (3.x), ninja, meson and
# mako come from a venv in .host/.
#   brew install coreutils gnu-sed findutils
_web="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")/.." && pwd)"
if [ "$(uname)" = Darwin ]; then
  if [ ! -x "$_web/.host/venv/bin/ninja" ]; then
    python3 -m venv "$_web/.host/venv"
    "$_web/.host/venv/bin/pip" install -q "cmake<4" ninja meson mako pyyaml packaging
  fi
  _b=/opt/homebrew/opt
  export PATH="$_b/coreutils/libexec/gnubin:$_b/gnu-sed/libexec/gnubin:$_b/findutils/libexec/gnubin:$_web/.host/venv/bin:$PATH"
fi
unset _web _b
