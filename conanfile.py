from conan import ConanFile


# SQLCipher uses only a small part of libcrypto: AES-256-CBC, SHA-1/256/512,
# HMAC, PBKDF2 and the default random generator. The default provider still
# registers every algorithm it was built with, so anything left enabled ends
# up in the extension. Leave out what SQLCipher never calls. libssl is built
# but never linked, so TLS options only shorten the build.
#
# Never disable: asm (AES and SHA speed), threads (free-threaded Python),
# stdio, sse2, or anything SQLCipher calls above.
TRIMMED = [
    # Ciphers and digests SQLCipher does not use.
    'aria', 'bf', 'blake2', 'camellia', 'cast', 'chacha', 'des', 'gost',
    'idea', 'md4', 'mdc2', 'rc2', 'rc4', 'rc5', 'rmd160', 'seed', 'sm2',
    'sm3', 'sm4', 'whirlpool',
    # Public-key algorithms: SQLCipher signs and exchanges nothing.
    'dh', 'dsa', 'ec', 'ecdh', 'ecdsa',
    # Formats, protocols and plumbing it never touches.
    'cms', 'comp', 'ct', 'ocsp', 'rfc3779', 'srp', 'srtp', 'ts',
    'dgram', 'sock', 'ssl3', 'tls1',
    'async', 'engine', 'legacy', 'module', 'dso',
    # The FIPS provider is a loadable module, which 'module' rules out.
    'fips',
    'deprecated',
    # The openssl command-line tool.
    'apps',
]


class OpensslRecipe(ConanFile):
    default_options = {
        'openssl/*:no_zlib': True,
        **{f'openssl/*:no_{name}': True for name in TRIMMED},
    }

    def requirements(self):
        # OpenSSL 3.5 is the current LTS series. The exact recipe revision is
        # pinned in conan.lock; regenerate it with scripts/update_conan_lock.sh.
        self.requires('openssl/3.5.10')
