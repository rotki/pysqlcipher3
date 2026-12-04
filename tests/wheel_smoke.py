"""Release gate run by cibuildwheel against every built wheel.

Each check names what it verifies, so a failure says exactly what is wrong
with the wheel. Run as: python tests/wheel_smoke.py
"""
import json
import re
import sys
import sysconfig
import tempfile
from pathlib import Path

GIL_DISABLED_BUILD = bool(sysconfig.get_config_var('Py_GIL_DISABLED'))

from sqlcipher3 import dbapi2 as sqlite  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
PASSWORD = "smoke'test"
MARKER = b'smoke-test-plaintext-marker'


def expected_versions():
    sqlcipher = dict(
        line.split('=', 1)
        for line in (ROOT / 'vendor' / 'SQLCIPHER_VERSION').read_text().splitlines()
        if '=' in line
    )
    header = (ROOT / 'vendor' / 'sqlite3.h').read_text()
    sqlite_version = re.search(r'#define SQLITE_VERSION\s+"([^"]+)"', header).group(1)
    lock = json.loads((ROOT / 'conan.lock').read_text())
    openssl = next(r for r in lock['requires'] if r.startswith('openssl/'))
    return {
        'sqlcipher': sqlcipher['tag'].removeprefix('v'),
        'sqlite': sqlite_version,
        'openssl': openssl.removeprefix('openssl/').split('#', 1)[0],
    }


def check_versions():
    expected = expected_versions()
    conn = sqlite.connect(':memory:')
    conn.execute("PRAGMA key='x'")
    cipher_version = conn.execute('PRAGMA cipher_version').fetchone()[0]
    sqlite_version = conn.execute('SELECT sqlite_version()').fetchone()[0]
    provider = conn.execute('PRAGMA cipher_provider').fetchone()[0]
    provider_version = conn.execute('PRAGMA cipher_provider_version').fetchone()[0]
    conn.close()

    assert cipher_version.split()[0] == expected['sqlcipher'], (
        f'bundled SQLCipher {cipher_version!r}, expected {expected["sqlcipher"]}'
    )
    assert sqlite_version == expected['sqlite'], (
        f'bundled SQLite {sqlite_version}, expected {expected["sqlite"]}'
    )
    assert provider == 'openssl', f'crypto provider is {provider!r}, expected openssl'
    assert provider_version.startswith(f'OpenSSL {expected["openssl"]} '), (
        f'linked {provider_version!r}, expected OpenSSL {expected["openssl"]} from conan.lock'
    )
    return f'SQLCipher {cipher_version}, SQLite {sqlite_version}, {provider_version}'


def check_encryption(directory):
    path = Path(directory) / 'smoke.db'
    conn = sqlite.connect(str(path))
    conn.execute(f"PRAGMA key='{PASSWORD.replace(chr(39), chr(39) * 2)}'")
    conn.execute('PRAGMA journal_mode=WAL')
    conn.execute('CREATE TABLE t (value BLOB)')
    conn.execute('INSERT INTO t VALUES (?)', (MARKER,))
    conn.commit()
    conn.execute('PRAGMA wal_checkpoint(TRUNCATE)')
    conn.close()

    data = path.read_bytes()
    assert not data.startswith(b'SQLite format 3'), 'database file has a plaintext header'
    assert MARKER not in data, 'plaintext found in the database file'

    conn = sqlite.connect(str(path))
    conn.execute(f"PRAGMA key='{PASSWORD.replace(chr(39), chr(39) * 2)}'")
    rows = conn.execute('SELECT value FROM t').fetchall()
    conn.close()
    assert rows == [(MARKER,)], f'reopened database returned {rows!r}'

    conn = sqlite.connect(str(path))
    conn.execute("PRAGMA key='wrong'")
    try:
        conn.execute('PRAGMA schema_version')
    except sqlite.DatabaseError:
        pass
    else:
        raise AssertionError('a wrong key was accepted')
    finally:
        conn.close()
    return 'encrypt, reopen and wrong-key rejection work'


def check_gil():
    if not GIL_DISABLED_BUILD:
        return 'regular build, GIL check not applicable'
    assert not sys._is_gil_enabled(), 'importing sqlcipher3 re-enabled the GIL'
    return 'GIL stays disabled after import'


def main():
    checks = [check_versions, check_gil]
    with tempfile.TemporaryDirectory() as directory:
        results = [check() for check in checks] + [check_encryption(directory)]
    for result in results:
        print(f'ok: {result}')


if __name__ == '__main__':
    main()
