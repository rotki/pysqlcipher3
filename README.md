sqlcipher3
==========

This repository is based on
[coleifer/sqlcipher3](https://github.com/coleifer/sqlcipher3) and is maintained
by rotki. Its SQLite extension wrapper has been updated from CPython 3.14 and
adjusted to work with both regular CPython 3.14 and free-threaded CPython
3.14t without enabling the global interpreter lock during import.

This library takes [pysqlite3](https://github.com/coleifer/pysqlite3) and makes
some small modifications so it is suitable for use with
[sqlcipher](https://github.com/sqlcipher/sqlcipher) (sqlite with encryption).

Additional features:

* User-defined window functions (requires SQLite >= 3.25)
* Flags and VFS can be specified when opening connection
* Incremental BLOB I/O, [bpo-24905](https://github.com/python/cpython/pull/271)
* Improved error messages, [bpo-16379](https://github.com/python/cpython/pull/1108)
* Simplified detection of DML statements via `sqlite3_stmt_readonly`.
* Sqlite native backup API (also present in standard library 3.7 and newer).

Installation
------------

```
$ pip install rotki-pysqlcipher3
```

The distribution is named `rotki-pysqlcipher3`; the module is `sqlcipher3`:

```python
from sqlcipher3 import dbapi2 as sqlcipher

conn = sqlcipher.connect('encrypted.db')
conn.execute("PRAGMA key = 'passphrase'")
print(conn.execute('PRAGMA cipher_version').fetchone())
```

Wheels are self-contained: SQLCipher and OpenSSL are statically linked, so
nothing needs to be installed on the system. Current versions:

* SQLCipher 4.21.0 (SQLite 3.54.1), see `vendor/SQLCIPHER_VERSION`
* OpenSSL 3.5.10 (LTS), see `conanfile.py` and `conan.lock`

OpenSSL is built with only the parts SQLCipher uses (AES-256-CBC, SHA-1/256/512,
HMAC, PBKDF2 and the random generator); `conanfile.py` lists what is left out.

Python compatibility
--------------------

This fork supports CPython 3.14 only. Wheels are built for the regular
`cp314` ABI and the free-threaded `cp314t` ABI on:

* Linux x86_64 and aarch64 (manylinux_2_28)
* Windows x86_64
* macOS x86_64 and arm64

Every release also ships a source distribution; see below for building it.

Building locally
----------------

Building from the sdist or a checkout works the same way: `setup.py` uses Conan
to fetch OpenSSL (version and recipe revision pinned in `conan.lock`), builds
it from source if no prebuilt binary matches, and links it statically together
with the vendored SQLCipher amalgamation. You need a C compiler and Perl (for
the OpenSSL build); Conan is installed into the isolated build environment
automatically. The build keeps its own Conan home in `build/conan-home`, so
your default Conan profile and remotes are left alone; set `CONAN_HOME` to use
another one. Delete `build/` before running cibuildwheel locally after a native
build, or the Linux containers may pick up binaries built for your host.

```
# From PyPI's source distribution
$ pip install --no-binary rotki-pysqlcipher3 rotki-pysqlcipher3

# From a checkout: a wheel for the running interpreter
$ python -m build --wheel

# From a checkout: the same manylinux/macOS/Windows wheels CI builds
$ pipx run cibuildwheel --only cp314-manylinux_x86_64
```

For development you can skip Conan and link the system OpenSSL instead
(needs the OpenSSL headers, e.g. `libssl-dev`). Repeat with a 3.14t
interpreter when changing C code:

```
$ pip install setuptools
$ python setup.py build_ext -i
$ python tests/
```

`python tests/` also runs the suite against an installed wheel, which takes
precedence over the source tree. CI does this for every wheel it builds.

Because SQLCipher 4.7.0 and newer no longer provide a system libsqlcipher,
there is no way to link against a system SQLCipher. To use a different
SQLCipher version than the bundled one, replace the vendored amalgamation (see
[Updating SQLCipher](#updating-sqlcipher)) and build as above.

Maintenance
-----------

What is bundled, and where it is pinned:

| Component | Pinned in | Update with |
|---|---|---|
| SQLCipher amalgamation | `vendor/SQLCIPHER_VERSION` (tag, commit, sha256) | `vendor/update <tag> <commit-sha>` |
| OpenSSL (static, via Conan) | `conanfile.py` and `conan.lock` (recipe revisions) | edit `conanfile.py`, then `scripts/update_conan_lock.sh` |
| Build tools (Conan, setuptools) | `.github/requirements/build.txt` | Dependabot |
| CI tools (build, twine, zizmor, actionlint) | `.github/requirements/*.txt` (hashed) | Dependabot, or `uv pip compile --universal -p 3.14 --generate-hashes <file>.in -o <file>.txt` |
| GitHub Actions | SHA pins in `.github/workflows/` | Dependabot |

Keep OpenSSL on a supported series, preferably the current LTS.

### Updating SQLCipher

1. Pick a 4.x release from <https://github.com/sqlcipher/sqlcipher/releases>
   and read its notes. 5.x changes the database format and is not a drop-in
   update.
2. Get the commit the tag points to:
   `git ls-remote https://github.com/sqlcipher/sqlcipher 'refs/tags/<tag>^{}'`
3. Run `vendor/update <tag> <commit-sha>`. It needs `git`, `make` and a C
   compiler, refuses a tag that resolves to another commit, regenerates
   `vendor/sqlite3.c` and `vendor/sqlite3.h`, and records the tag, commit and
   checksums in `vendor/SQLCIPHER_VERSION`.
4. Update the versions under [Installation](#installation); CI fails while
   they differ (`python scripts/bundled_versions.py --check`).
5. Build and run the tests on 3.14 and 3.14t, then commit.

### Updating OpenSSL

1. Change the version in `conanfile.py`.
2. Run `scripts/update_conan_lock.sh` (needs `conan` on `PATH`). It resolves
   the recipe revisions for every wheel platform and rewrites `conan.lock`.
3. Update the version under [Installation](#installation); CI checks it
   matches `conan.lock`.
4. Build at least one wheel with cibuildwheel, check the build log line
   `conan: linking openssl/<version>#<revision>`, and commit.

### Keeping dependencies current

* Dependabot opens monthly grouped updates for actions and Python tools.
* `freshness.yml` runs monthly and opens or updates an issue when SQLCipher has
  a newer release or the pinned OpenSSL series has a newer patch or is gone
  from ConanCenter. Run it locally with `python scripts/check_freshness.py`.
* `build.yml` also runs on a monthly schedule, so a broken toolchain shows up
  before a release does.
* `lint.yml` runs actionlint and zizmor on every workflow change.

### Releasing

1. Merge the changes to `main`. Every merge builds and uploads a
   `YYYY.M.D.devN` version to TestPyPI, which checks the trusted publisher
   and the upload before a real release.
2. Push a tag `vYYYY.M.N` on a commit that is on `main`. The workflow checks
   the tag is a valid version and that its commit is on `main`, runs the
   tests, builds the sdist and wheels, attests their build provenance,
   publishes to PyPI through trusted publishing and creates a GitHub release
   with the files attached. The release notes list the bundled SQLCipher,
   SQLite and OpenSSL versions, read from the pinned files.
3. Verify a downloaded file with
   `gh attestation verify <file> --repo rotki/pysqlcipher3`.
   Builds are reproducible: with `SOURCE_DATE_EPOCH` set to the tagged
   commit's time (`git log -1 --format=%ct`), rebuilding the tag with the
   same cibuildwheel setup gives byte-identical wheels.
   `reproducibility.yml` checks this on every platform.
4. Bump the `rotki-pysqlcipher3` pin in rotki's `pyproject.toml`.
