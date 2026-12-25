#!/bin/sh
# Writes backend/requirements.lock, backend/requirements-gpu.lock and
# backend/requirements-dev.lock: the exact version and the hashes of every
# Python package that the server, the Modal images, the tests and the
# workflows install. What we need is said in backend/requirements.txt, for
# the GPU in backend/requirements-gpu.txt, and for the tests and the font
# tools in backend/requirements-dev.txt and
# scripts/requirements-caption-fonts.txt.
#
#   scripts/lock-packages.sh                 after a change in those files;
#                                            what is locked keeps its version
#   scripts/lock-packages.sh brotli pillow   raise these packages
#   scripts/lock-packages.sh --all           raise everything, to releases
#                                            that have been out for a week (a
#                                            bad one is mostly found by then)
#
# Prints which versions changed; none if requirements.txt itself holds the
# version (==): then change it there.
#
# Then run the tests with the new versions (backend/requirements-dev.txt says
# how) and commit the locks. Needs uv (https://docs.astral.sh/uv/), which
# resolves for the server's Python and platform, whatever this runs on.
set -eu
cd "$(dirname "$0")/.."

if [ "${1-}" = --all ]; then
  # … or since the last change of the lock: else a version that was taken
  # by name less than a week ago would go down again.
  age=$(( $(date +%s) - $(git log -1 --format=%ct -- backend/requirements.lock) ))
  [ "$age" -lt 604800 ] || age=604800
  set -- --upgrade --exclude-newer "$age seconds"
else
  for name do
    shift
    set -- "$@" --upgrade-package "$name"
  done
fi

# The Python of backend/Dockerfile and backend/modal_render.py; 2_28: every
# Debian the two run on has a newer glibc.
lock() {
  uv pip compile --quiet --generate-hashes \
    --python-version 3.13 --python-platform x86_64-manylinux_2_28 \
    --custom-compile-command scripts/lock-packages.sh "$@"
}

lock "$@" backend/requirements.txt -o backend/requirements.lock
# A GPU's own libraries (backend/modal_ears.py), 2 GB: nobody else has them.
lock "$@" backend/requirements-gpu.txt -o backend/requirements-gpu.lock
# The tests' packages and the font tools'; what the server has too in the
# server's version.
lock "$@" backend/requirements-dev.txt scripts/requirements-caption-fonts.txt \
  -c backend/requirements.lock -o backend/requirements-dev.lock

git diff -U0 -- backend/requirements.lock backend/requirements-gpu.lock \
    backend/requirements-dev.lock |
  sed -n 's/^\([-+][a-z0-9].*==[^ ]*\).*/\1/p'
