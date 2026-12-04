"""Encryption tests, modelled on how rotki uses SQLCipher.

rotki keys every connection with PRAGMA key (doubling single quotes in the
password), runs in WAL mode, opens read-only pool connections through file: URIs,
changes passwords with PRAGMA rekey, and detects a wrong password through
PRAGMA schema_version. The rest of the suite runs on unencrypted in-memory
databases and would not notice if any of this broke.
"""
import re
import shutil
import tempfile
import threading
import unittest
from pathlib import Path

from sqlcipher3 import dbapi2 as sqlite

FIXTURES = Path(__file__).resolve().parent / 'fixtures'
PASSWORD = "p'ss w0rd"  # a quote, as rotki escapes them


def quote(password):
    return password.replace("'", "''")


def connect(path, password, **kwargs):
    conn = sqlite.connect(str(path), isolation_level=None, **kwargs)
    conn.executescript(f"PRAGMA key='{quote(password)}';")
    return conn


def create(path, password):
    conn = connect(path, password)
    conn.execute('CREATE TABLE secrets (id INTEGER PRIMARY KEY, value TEXT)')
    conn.executemany(
        'INSERT INTO secrets (value) VALUES (?)',
        [('plaintext-marker-alpha',), ('plaintext-marker-beta',)],
    )
    conn.close()


def make_tmp(test):
    """A temporary directory removed after the test."""
    tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    test.addCleanup(tmp.cleanup)
    return tmp.name


def read_values(conn):
    return [row[0] for row in conn.execute('SELECT value FROM secrets ORDER BY id')]


class SQLCipherTests(unittest.TestCase):
    def setUp(self):
        self.tmp = make_tmp(self)
        self.path = Path(self.tmp) / 'test.db'

    def test_version_is_sqlcipher_4(self):
        conn = sqlite.connect(':memory:')
        version = conn.execute('PRAGMA cipher_version').fetchone()[0]
        conn.close()
        # rotki reads the major version at startup and expects 4; a 3 would
        # switch it to legacy settings, and 5 changes the file format.
        match = re.match(r'(\d+)\.(\d+)\.(\d+)', version)
        self.assertIsNotNone(match, version)
        self.assertEqual(match.group(1), '4', version)

    def test_provider_is_openssl(self):
        conn = sqlite.connect(':memory:')
        conn.execute("PRAGMA key='x'")
        provider = conn.execute('PRAGMA cipher_provider').fetchone()[0]
        provider_version = conn.execute('PRAGMA cipher_provider_version').fetchone()[0]
        conn.close()
        self.assertEqual(provider, 'openssl')
        # The exact version is checked against conan.lock by wheel_smoke.py;
        # dev builds may link the system OpenSSL.
        self.assertTrue(provider_version.startswith('OpenSSL '), provider_version)

    def test_file_is_encrypted(self):
        create(self.path, PASSWORD)
        data = self.path.read_bytes()
        self.assertFalse(data.startswith(b'SQLite format 3'))
        self.assertNotIn(b'plaintext-marker', data)
        self.assertNotIn(b'CREATE TABLE', data)

    def test_reopen_with_correct_key(self):
        create(self.path, PASSWORD)
        conn = connect(self.path, PASSWORD)
        conn.execute('PRAGMA schema_version')
        self.assertEqual(read_values(conn), ['plaintext-marker-alpha', 'plaintext-marker-beta'])
        self.assertEqual(conn.execute('PRAGMA cipher_integrity_check').fetchall(), [])
        conn.close()

    def test_wrong_key_is_rejected(self):
        create(self.path, PASSWORD)
        conn = connect(self.path, 'wrong')
        with self.assertRaises(sqlite.DatabaseError):
            conn.execute('PRAGMA schema_version')
        conn.close()

    def test_missing_key_is_rejected(self):
        create(self.path, PASSWORD)
        conn = sqlite.connect(str(self.path))
        with self.assertRaises(sqlite.DatabaseError):
            conn.execute('SELECT * FROM secrets')
        conn.close()

    def test_rekey(self):
        create(self.path, PASSWORD)
        conn = connect(self.path, PASSWORD)
        conn.execute("PRAGMA rekey='new''password'")
        conn.close()

        old = connect(self.path, PASSWORD)
        with self.assertRaises(sqlite.DatabaseError):
            old.execute('PRAGMA schema_version')
        old.close()

        new = connect(self.path, "new'password")
        self.assertEqual(len(read_values(new)), 2)
        new.close()

    def roundtrip(self, name, settings):
        """Create a database with the given cipher settings and reopen it."""
        path = Path(self.tmp) / f'{name}.db'
        for _ in range(2):
            conn = connect(path, PASSWORD)
            for pragma in settings:
                conn.execute(pragma)
            if not path.stat().st_size:
                conn.execute('CREATE TABLE secrets (id INTEGER PRIMARY KEY, value TEXT)')
                conn.execute("INSERT INTO secrets (value) VALUES ('plaintext-marker-mode')")
            self.assertEqual(read_values(conn), ['plaintext-marker-mode'])
            conn.close()
        self.assertNotIn(b'plaintext-marker', path.read_bytes())

    # OpenSSL is built with only what SQLCipher needs (see conanfile.py).
    # These cover every algorithm SQLCipher can be asked to use, so dropping
    # one that a database still depends on fails here.
    def test_compatibility_modes(self):
        # 1 to 3 are how SQLCipher 1.x to 3.x databases are opened (SHA-1
        # based), 4 is the current default.
        for version in (1, 2, 3, 4):
            with self.subTest(cipher_compatibility=version):
                self.roundtrip(f'compat{version}', [f'PRAGMA cipher_compatibility={version}'])

    def test_kdf_and_hmac_algorithms(self):
        for algorithm in ('SHA1', 'SHA256', 'SHA512'):
            with self.subTest(algorithm=algorithm):
                self.roundtrip(f'alg-{algorithm}', [
                    f'PRAGMA cipher_kdf_algorithm=PBKDF2_HMAC_{algorithm}',
                    f'PRAGMA cipher_hmac_algorithm=HMAC_{algorithm}',
                ])

    def test_plaintext_header(self):
        # Used to let iOS recognize WAL databases; needs an explicit salt.
        self.roundtrip('plaintext-header', [
            'PRAGMA cipher_plaintext_header_size=32',
            "PRAGMA cipher_salt=\"x'00112233445566778899aabbccddeeff'\"",
        ])

    def test_wal_mode_stays_encrypted(self):
        conn = connect(self.path, PASSWORD)
        self.assertEqual(conn.execute('PRAGMA journal_mode=WAL').fetchone()[0], 'wal')
        conn.execute('CREATE TABLE secrets (id INTEGER PRIMARY KEY, value TEXT)')
        conn.execute("INSERT INTO secrets (value) VALUES ('plaintext-marker-wal')")

        wal = Path(str(self.path) + '-wal')
        self.assertTrue(wal.exists())
        self.assertNotIn(b'plaintext-marker', wal.read_bytes())

        conn.execute('PRAGMA wal_checkpoint(TRUNCATE)')
        conn.close()
        self.assertNotIn(b'plaintext-marker', self.path.read_bytes())

        conn = connect(self.path, PASSWORD)
        self.assertEqual(read_values(conn), ['plaintext-marker-wal'])
        conn.close()

    def test_read_only_uri(self):
        create(self.path, PASSWORD)
        conn = sqlite.connect(self.path.absolute().as_uri() + '?mode=ro', uri=True)
        conn.execute(f"PRAGMA key='{quote(PASSWORD)}'")
        self.assertEqual(len(read_values(conn)), 2)
        with self.assertRaises(sqlite.OperationalError):
            conn.execute("INSERT INTO secrets (value) VALUES ('x')")
        conn.close()

    def test_concurrent_readers_with_writer(self):
        conn = connect(self.path, PASSWORD, check_same_thread=False)
        conn.execute('PRAGMA journal_mode=WAL')
        conn.execute('CREATE TABLE secrets (id INTEGER PRIMARY KEY, value TEXT)')
        errors = []
        stop = threading.Event()
        ready = [threading.Event() for _ in range(4)]

        def reader(ready):
            try:
                reader_conn = connect(self.path, PASSWORD)
                try:
                    while not stop.is_set():
                        reader_conn.execute('SELECT count(*) FROM secrets').fetchone()
                        ready.set()
                finally:
                    reader_conn.close()
            except Exception as e:  # collected and asserted below
                errors.append(e)

        # Daemon threads, and bounded waits, so a failure here can never
        # leave readers running and keep the test process from exiting.
        threads = [threading.Thread(target=reader, args=(r,), daemon=True) for r in ready]
        for thread in threads:
            thread.start()
        try:
            # Start writing only once every reader has run a query, so the
            # writes really overlap with reads.
            for event in ready:
                self.assertTrue(event.wait(timeout=30), 'a reader never ran a query')
            for i in range(200):
                conn.execute('INSERT INTO secrets (value) VALUES (?)', (f'row-{i}',))
        finally:
            stop.set()
            for thread in threads:
                thread.join(timeout=30)
            conn.close()

        self.assertFalse([t for t in threads if t.is_alive()], 'reader threads did not stop')
        self.assertEqual(errors, [])
        conn = connect(self.path, PASSWORD)
        self.assertEqual(conn.execute('SELECT count(*) FROM secrets').fetchone()[0], 200)
        conn.close()


class FixtureCompatibilityTests(unittest.TestCase):
    """Databases committed to the repository must keep opening.

    They were created with SQLCipher 4 defaults, as rotki uses them. An
    update that changes the file format (as SQLCipher 5 does by default) would
    lock rotki users out of their data, and fails here first.
    """

    def setUp(self):
        self.tmp = make_tmp(self)

    def open_fixture(self, name):
        # Work on a copy so the committed file is never modified.
        path = Path(self.tmp) / name
        shutil.copy(FIXTURES / name, path)
        return connect(path, PASSWORD)

    def test_sqlcipher4_default(self):
        conn = self.open_fixture('sqlcipher4_default.db')
        self.assertEqual(read_values(conn), ['plaintext-marker-alpha', 'plaintext-marker-beta'])
        conn.close()


def create_fixtures():
    """Regenerate tests/fixtures. Only needed if the fixtures are lost."""
    FIXTURES.mkdir(exist_ok=True)
    path = FIXTURES / 'sqlcipher4_default.db'
    path.unlink(missing_ok=True)
    create(path, PASSWORD)


def suite():
    loader = unittest.defaultTestLoader
    return unittest.TestSuite((
        loader.loadTestsFromTestCase(SQLCipherTests),
        loader.loadTestsFromTestCase(FixtureCompatibilityTests),
    ))


if __name__ == '__main__':
    create_fixtures()
