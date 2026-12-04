#!/bin/bash
# Regenerate conan.lock for every platform the wheels are built on.
#
# The lockfile pins the exact recipe revision of OpenSSL and of the build
# tools it pulls in (for example nasm and strawberryperl on Windows), so a
# wheel build resolves the same sources every time. Run it after changing
# conanfile.py and commit the result.

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

CONAN="${CONAN:-conan}"
LOCK=conan.lock
rm -f "$LOCK"

# os, arch, compiler settings for each wheel target in build.yml
TARGETS=(
  "-s:a os=Linux -s:a arch=x86_64 -s:a compiler=gcc -s:a compiler.version=14 -s:a compiler.libcxx=libstdc++11"
  "-s:a os=Linux -s:a arch=armv8 -s:a compiler=gcc -s:a compiler.version=14 -s:a compiler.libcxx=libstdc++11"
  "-s:a os=Windows -s:a arch=x86_64 -s:a compiler=msvc -s:a compiler.version=194 -s:a compiler.runtime=dynamic -s:a compiler.cppstd=14"
  "-s:a os=Macos -s:a os.version=10.15 -s:a arch=x86_64 -s:a compiler=apple-clang -s:a compiler.version=17 -s:a compiler.libcxx=libc++"
  "-s:a os=Macos -s:a os.version=11.0 -s:a arch=armv8 -s:a compiler=apple-clang -s:a compiler.version=17 -s:a compiler.libcxx=libc++"
)

for target in "${TARGETS[@]}"; do
  lock_args=(--lockfile-out="$LOCK")
  if [[ -f "$LOCK" ]]; then
    lock_args+=(--lockfile="$LOCK" --lockfile-partial)
  fi
  # shellcheck disable=SC2086
  "$CONAN" lock create . $target -s:a build_type=Release \
    -o 'openssl/*:no_zlib=True' "${lock_args[@]}"
done

echo "Wrote $LOCK"
