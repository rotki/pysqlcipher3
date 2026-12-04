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
# Build into a temporary file and replace conan.lock only once every target
# resolved, so a failure leaves the committed lockfile untouched.
LOCK="$(mktemp "$ROOT/conan.lock.XXXXXX")"
trap 'rm -f "$LOCK"' EXIT
rm -f "$LOCK"

# Resolve with a freshly detected profile of our own, as setup.py does, not
# the Conan home's default: [options] in that profile would override the
# OpenSSL options in conanfile.py. The settings below override the rest.
PROFILE=rotki-pysqlcipher3
"$CONAN" profile detect --name "$PROFILE" --force >/dev/null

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
  else
    # Without --lockfile, Conan loads the committed conan.lock next to
    # conanfile.py, and its stale entries would carry over. Start empty.
    lock_args+=(--lockfile="")
  fi
  # OpenSSL options come from conanfile.py, as in setup.py.
  # shellcheck disable=SC2086
  "$CONAN" lock create . -pr:a "$PROFILE" $target -s:a build_type=Release "${lock_args[@]}"
done

mv "$LOCK" conan.lock
echo "Wrote conan.lock"
