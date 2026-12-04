#!/usr/bin/env python3
"""Report the SQLCipher, SQLite and OpenSSL versions bundled in the wheels.

The versions are read from the files that pin them, not typed by hand:
vendor/SQLCIPHER_VERSION and vendor/sqlite3.h for SQLCipher and SQLite,
conan.lock for OpenSSL.

  bundled_versions.py          print release notes (Markdown)
  bundled_versions.py --check  fail if README.md lists other versions, or if
                               conanfile.py and conan.lock disagree
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def read_sqlcipher_info() -> dict[str, str]:
    """The key=value pairs vendor/update writes to vendor/SQLCIPHER_VERSION."""
    return dict(
        line.split('=', 1)
        for line in (ROOT / 'vendor' / 'SQLCIPHER_VERSION').read_text().splitlines()
        if '=' in line
    )


def requested_openssl() -> str | None:
    """The OpenSSL version conanfile.py requires, or None if none is found."""
    match = re.search(r"openssl/([0-9][0-9a-z.]*)", (ROOT / 'conanfile.py').read_text())
    return match.group(1) if match else None


def read_versions() -> dict[str, str]:
    sqlcipher = read_sqlcipher_info()
    header = (ROOT / 'vendor' / 'sqlite3.h').read_text()
    sqlite = re.search(r'#define SQLITE_VERSION\s+"([^"]+)"', header)
    if sqlite is None:
        raise SystemExit('SQLITE_VERSION not found in vendor/sqlite3.h')

    lock = json.loads((ROOT / 'conan.lock').read_text())
    openssl = next((r for r in lock['requires'] if r.startswith('openssl/')), None)
    if openssl is None:
        raise SystemExit('openssl not found in conan.lock')
    openssl_version, _, rest = openssl.removeprefix('openssl/').partition('#')
    openssl_revision = rest.split('%', 1)[0]

    return {
        'sqlcipher': sqlcipher['tag'].removeprefix('v'),
        'sqlcipher_commit': sqlcipher['commit'],
        'sqlite': sqlite.group(1),
        'openssl': openssl_version,
        'openssl_revision': openssl_revision,
    }


def release_notes(v: dict[str, str]) -> str:
    return (
        '## Bundled libraries\n\n'
        '| Library | Version | Source |\n'
        '|---|---|---|\n'
        f'| SQLCipher | {v["sqlcipher"]} | '
        f'[`{v["sqlcipher_commit"][:12]}`](https://github.com/sqlcipher/sqlcipher/commit/{v["sqlcipher_commit"]}) |\n'
        f'| SQLite (in SQLCipher) | {v["sqlite"]} | |\n'
        f'| OpenSSL (static) | {v["openssl"]} | ConanCenter recipe revision `{v["openssl_revision"]}` |\n'
    )


def check(v: dict[str, str]) -> list[str]:
    problems = []
    readme = (ROOT / 'README.md').read_text()
    for text in (
        f'SQLCipher {v["sqlcipher"]} (SQLite {v["sqlite"]})',
        f'OpenSSL {v["openssl"]}',
    ):
        # A plain substring test would accept "OpenSSL 3.5.1" inside "OpenSSL 3.5.10".
        if not re.search(re.escape(text) + r'(?![\d.])', readme):
            problems.append(f'README.md does not mention "{text}"; update the bundled versions list.')

    requested = requested_openssl()
    if requested != v['openssl']:
        problems.append(
            f'conanfile.py requests openssl/{requested or "?"} but '
            f'conan.lock pins {v["openssl"]}; run scripts/update_conan_lock.sh.'
        )
    return problems


def main() -> int:
    versions = read_versions()
    if '--check' in sys.argv[1:]:
        problems = check(versions)
        for problem in problems:
            print(problem)
        return 1 if problems else 0

    print(release_notes(versions))
    return 0


if __name__ == '__main__':
    sys.exit(main())
