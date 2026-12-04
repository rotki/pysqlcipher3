# AGENTS.md

`rotki-pysqlcipher3` packages the `sqlcipher3` module: a DB-API 2.0 driver for SQLCipher, built
for CPython 3.14 and free-threaded 3.14t, with SQLCipher and OpenSSL statically linked into the
wheels. [rotki](https://github.com/rotki/rotki) depends on it through a pin in its
`pyproject.toml`, so every release here ends up in rotki.

Map:

- `src/`: the C extension, adapted from CPython's `_sqlite3` module. `src/clinic/` holds
  Argument Clinic output; regenerate it with CPython's `Tools/clinic/clinic.py` instead of
  editing it by hand.
- `sqlcipher3/`: the Python package (`dbapi2.py` re-exports the extension).
- `vendor/`: the SQLCipher amalgamation (`sqlite3.c`, `sqlite3.h`). `SQLCIPHER_VERSION` records
  its tag, commit and checksums.
- `conanfile.py`, `conan.lock`: OpenSSL, fetched and built through Conan by `setup.py`.
- `tests/`: the unittest suite (`python tests/`) and `wheel_smoke.py`, which cibuildwheel runs
  against every built wheel.
- `.github/requirements/`: pinned CI and build tools. `*.in` files are the inputs, `*.txt` the
  compiled output.
- `scripts/`: lockfile regeneration, the freshness check, bundled-version notes and the wheel
  size/export report.

## Commands and validation

Use `uv` and Python 3.14.

```bash
# Build in place against the system OpenSSL (needs libssl-dev); fastest loop.
uv venv -p 3.14 && uv pip install setuptools
.venv/bin/python setup.py build_ext -i
.venv/bin/python tests/

# Run against free-threaded Python as well when touching C code.
uv venv -p 3.14t .venv-ft && uv pip install -p .venv-ft setuptools
.venv-ft/bin/python setup.py build_ext -i && .venv-ft/bin/python tests/

# Build a release-style wheel (static OpenSSL via Conan).
uvx cibuildwheel==<version in build.yml> --platform linux --only cp314-manylinux_x86_64

# Wheel size and exports: the extension must export only PyInit__sqlite3.
# CI runs this on every wheel and fails otherwise.
python scripts/wheel_report.py --check wheelhouse/*.whl

# Lint workflow changes; CI runs the same.
uv pip install --require-hashes -r .github/requirements/lint.txt
actionlint && zizmor .github/

# Check whether SQLCipher or OpenSSL need updating.
python scripts/check_freshness.py
```

Before handoff, report the exact commands run and their results. A change to `src/`, `vendor/`
or `setup.py` needs the test suite on both 3.14 and 3.14t. A change to the build (setup.py,
Conan files, `build.yml`) needs at least one cibuildwheel build and `tests/wheel_smoke.py`
passing on it. If a platform could not be built locally, say which.

## Dependencies

- SQLCipher: update only through `vendor/update <tag> <commit-sha>`; never edit `sqlite3.c` or
  `sqlite3.h` by hand. Take the tag and commit from the SQLCipher GitHub release, read its
  release notes for format or behavior changes, and run the tests. Only 4.x releases are
  compatible with existing rotki databases; 5.x changes the on-disk format.
- OpenSSL: stay on a supported series, preferably the current LTS. After changing the version
  in `conanfile.py`, run `scripts/update_conan_lock.sh` and commit `conan.lock` with it.
  `conanfile.py` also lists the OpenSSL features left out of the build. Before disabling
  another, check that SQLCipher (`sqlcipher_openssl_*` in `vendor/sqlite3.c`) never calls it;
  never disable asm or threads.
- After either update, change the versions listed in README.md's Installation section;
  `python scripts/bundled_versions.py --check` (run in CI) fails until they match.
- Actions and Python tools: Dependabot updates them monthly. Pin actions by full commit SHA with
  the version in a trailing comment. Regenerate hashed requirement files with
  `uv pip compile --universal -p 3.14 --generate-hashes <file>.in -o <file>.txt`.
- Keep `build.txt` to top-level pins (conan, setuptools). cibuildwheel adds its own
  constraints, and pinning shared packages there conflicts with them.

## Workflows

- Every job sets `permissions` explicitly (top level is `permissions: {}`), a
  `timeout-minutes`, and `persist-credentials: false` on checkout. Explain each write permission
  in a trailing comment.
- Pass untrusted values (tag names, PR fields) to `run:` steps through `env:`, never inline
  `${{ }}`, and never through `CIBW_ENVIRONMENT`, which cibuildwheel evaluates as shell.
- Do not add caches to `build.yml`: it publishes releases and a restored cache could poison them.
- Keep builds reproducible: anything that embeds a timestamp or a random value must honor
  `SOURCE_DATE_EPOCH` (MSVC uses `/Brepro`). `reproducibility.yml` builds each platform twice and
  fails on any difference.

## Releases

Merging to `main` publishes a `YYYY.M.D.devN` build to TestPyPI. Pushing a `vYYYY.M.N` tag on a
commit that is on `main` builds, attests, publishes to PyPI and creates a GitHub release. Bump
the pin in rotki's `pyproject.toml` afterwards.

## Commits and PRs

- Follow [conventional commits](https://www.conventionalcommits.org/): `type(scope): subject`,
  imperative and lower case, title at most 50 characters. Add a body explaining what changed and
  why for anything non-trivial. Keep commits focused.
- When an AI agent creates or amends a commit, append exactly one of each trailer, separated
  from the body by a blank line. Use the model selected in the current session and the actual
  harness name and version from runtime metadata. If either cannot be verified, ask before
  committing.

  ```text
  LLM-Model: <provider>/<model-id>
  Harness: <harness-name> <version>
  ```

- Do not add AI `Co-Authored-By` trailers to commits or PRs.
