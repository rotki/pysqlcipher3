"""Release gate run by cibuildwheel against every built wheel.

Each check names what it verifies, so a failure says exactly what is wrong
with the wheel. Run as: python tests/wheel_smoke.py
"""
import os
import sys
import sysconfig
import tempfile
from pathlib import Path

import sqlcipher3
from sqlcipher3 import dbapi2 as sqlite

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'scripts'))
from bundled_versions import read_versions  # noqa: E402

GIL_DISABLED_BUILD = bool(sysconfig.get_config_var('Py_GIL_DISABLED'))
KEY_PRAGMA = "PRAGMA key='smoke''test'"
MARKER = b'smoke-test-plaintext-marker'


def check_source():
    """Under cibuildwheel the checks must run against the installed wheel."""
    if os.environ.get('CIBUILDWHEEL') != '1':
        return 'not under cibuildwheel, module source not checked'
    module = Path(sqlcipher3.__file__).resolve()
    assert ROOT not in module.parents, f'imported {module} from the source tree, not the wheel'
    return f'testing the installed wheel ({module.parent})'


def check_versions():
    expected = read_versions()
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
    conn.execute(KEY_PRAGMA)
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
    conn.execute(KEY_PRAGMA)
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
    with tempfile.TemporaryDirectory() as directory:
        results = [check_source(), check_versions(), check_gil(), check_encryption(directory)]
    for result in results:
        print(f'ok: {result}')


if __name__ == '__main__':
    main()
