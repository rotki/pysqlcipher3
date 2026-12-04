# -*- coding: ISO-8859-1 -*-
# setup.py: the distutils script
#

# MANY THANKS to @laggykiller for implementing all of this so we can enjoy
# wheels (within wheels, within wheels).
import glob
import importlib.util
import json
import os
import platform
import subprocess
import sys
import sysconfig

from setuptools import setup, Extension
from setuptools.command.build_ext import build_ext


DISTRIBUTION_NAME = 'rotki-pysqlcipher3'
PACKAGE_NAME = 'sqlcipher3'
DEFAULT_VERSION = '0.6.2'


def get_version():
    """SQLCIPHER3_VERSION when set (CI), else the version an sdist was made with."""
    if version := os.getenv('SQLCIPHER3_VERSION', '').removeprefix('v'):
        return version

    # PKG-INFO exists only inside an sdist. Reading it keeps a wheel built
    # from the sdist at the sdist's version instead of DEFAULT_VERSION.
    if os.path.isfile('PKG-INFO'):
        with open('PKG-INFO', encoding='utf-8') as pkg_info:
            for line in pkg_info:
                if line.startswith('Version:'):
                    return line.split(':', 1)[1].strip()

    return DEFAULT_VERSION


VERSION = get_version()

# The Conan profile setup.py detects and builds with; see install_openssl().
CONAN_PROFILE = 'rotki-pysqlcipher3'

CONAN_ARCHS = {
    'x86_64': ['amd64', 'x86_64', 'x64'],
    'x86': ['i386', 'i686', 'x86'],
    'armv8': ['arm64', 'aarch64', 'aarch64_be', 'armv8b', 'armv8l'],
}

# define sqlite sources
sources = glob.glob('src/*.c') + ['vendor/sqlite3.c']

def get_native_arch():
    arch = platform.machine().lower()
    for k, v in CONAN_ARCHS.items():
        if arch in v:
            return k
    return arch

def get_arch():
    arch_env = os.getenv('SQLCIPHER3_COMPILE_TARGET')
    if isinstance(arch_env, str):
        return arch_env

    return get_native_arch()

def install_openssl(arch):
    settings: list[str] = []
    options: list[str] = []

    if platform.system() == 'Windows':
        settings.append('os=Windows')
    elif platform.system() == 'Darwin':
        settings.append('os=Macos')
        # Match the deployment target the wheel is tagged with (cibuildwheel
        # sets MACOSX_DEPLOYMENT_TARGET); these defaults match its defaults.
        default_target = '10.15' if arch == 'x86_64' else '11.0'
        target = os.getenv('MACOSX_DEPLOYMENT_TARGET', default_target)
        settings.append(f'os.version={target}')
        settings.append('compiler=apple-clang')
        settings.append('compiler.libcxx=libc++')
    elif platform.system() == 'Linux':
        settings.append('os=Linux')

    settings.append('arch=%s' % arch)
    # The OpenSSL features to leave out are in conanfile.py, shared with
    # scripts/update_conan_lock.sh; only platform-specific options go here.

    # Outside Linux the recipe sets OPENSSLDIR to its package folder, whose
    # name Conan randomizes per build, and OpenSSL embeds that path. Pin it so
    # rebuilds are byte-identical. That folder never exists on a user's
    # machine, so no openssl.cnf was ever loaded there; turning off config
    # autoloading keeps it that way now that the path is a real location.
    if platform.system() == 'Windows':
        options.append('openssl/*:openssldir=C:/Program Files/Common Files/SSL')
        options.append('openssl/*:no_autoload_config=True')
        # The nmake build passes some sources to cl by absolute path, so the
        # random build folder also ends up in the __FILE__ strings OpenSSL
        # keeps for error reports. Leave the file names out.
        options.append('openssl/*:no_filenames=True')
    elif platform.system() == 'Darwin':
        options.append('openssl/*:openssldir=/usr/local/ssl')
        options.append('openssl/*:no_autoload_config=True')
    else:
        # OPENSSLDIR is /etc/ssl here, so autoloading would read the distro's
        # openssl.cnf, written for the system OpenSSL. It can enable providers
        # (FIPS, crypto-policies) the bundled one cannot load and makes
        # behavior vary by distro. Ignore it, as on the other platforms.
        options.append('openssl/*:no_autoload_config=True')

    build = ['missing']

    # Need to compile openssl if musllinux.
    if os.path.isdir('/lib') and any(e.startswith('libc.musl') for e in os.listdir('/lib')):
        build.append('openssl*')

    # Use a Conan home of our own unless the caller chose one. A fresh home
    # gets Conan's default ConanCenter remote, and keeps the paths OpenSSL
    # embeds the same for a given checkout (see reproducible builds).
    env = os.environ.copy()
    env.setdefault('CONAN_HOME', os.path.abspath(os.path.join('build', 'conan-home')))
    # Run the Conan that ConanBuildExt found importable, not whichever
    # `conan` comes first on PATH.
    conan = [sys.executable, '-m', 'conans.conan']
    # Detect into a profile of our own and build with only that one, so a
    # caller's CONAN_HOME keeps its default profile, and [options] in it
    # cannot override the OpenSSL options in conanfile.py.
    subprocess.run(
        [*conan, 'profile', 'detect', '--name', CONAN_PROFILE, '--force'],
        check=True, env=env)

    conan_output = os.path.join('conan_output', arch)
    result = subprocess.run([
        *conan, 'install',
        '-pr:a', CONAN_PROFILE,
        *[x for s in settings for x in ('-s', s)],
        *[x for b in build for x in ('-b', b)],
        *[x for o in options for x in ('-o', o)],
        # conan.lock pins the exact recipe revisions; resolving anything
        # outside it is an error rather than a silent upgrade.
        '--lockfile=conan.lock',
        '-of', conan_output, '--deployer=direct_deploy', '--format=json', '.'
        ], stdout=subprocess.PIPE, check=True, env=env).stdout.decode()

    conan_info = json.loads(result)

    # Log what was actually linked so the build log records it.
    for dep in conan_info['graph']['nodes'].values():
        if dep.get('ref') and dep.get('context') == 'host':
            print(f"conan: linking {dep['ref']} package_id={dep.get('package_id')}")

    return conan_info


def add_deps(conan_info):
    library_dirs = []
    include_dirs = []
    for dep in conan_info['graph']['nodes'].values():
        package_folder = dep.get('package_folder')
        if package_folder is None:
            continue

        library_dirs.append(os.path.join(package_folder, 'lib'))
        include_dirs.append(os.path.join(package_folder, 'include'))

    return library_dirs, include_dirs

class ConanBuildExt(build_ext):
    """Fetch OpenSSL through Conan right before compiling.

    Doing this here instead of at import time means building an sdist, or
    any other command that compiles nothing, does not install OpenSSL.
    Without Conan installed, the build falls back to the system OpenSSL.
    """

    def run(self):
        if importlib.util.find_spec('conan') is not None:
            arch = get_arch()
            # universal2: https://docs.conan.io/2/reference/tools/cmake/cmaketoolchain.html#conan-tools-cmaketoolchain-universal-binaries
            conan_info = install_openssl('armv8|x86_64' if arch == 'universal2' else arch)
            library_dirs, include_dirs = add_deps(conan_info)
            for ext in self.extensions:
                ext.library_dirs[:0] = library_dirs
                ext.include_dirs[:0] = include_dirs

        super().run()


def quote_argument(arg: str) -> str:
    is_cibuildwheel = os.environ.get('CIBUILDWHEEL', '0') == '1'

    if sys.platform == 'win32' and (
        (is_cibuildwheel and sys.version_info < (3, 7))
        or (not is_cibuildwheel and sys.version_info < (3, 9))
    ):
        q = '\\"'
    else:
        q = '"'

    return q + arg + q

if __name__ == '__main__':
    define_macros = [
        ('MODULE_NAME', quote_argument('sqlcipher3.dbapi2')),
        ('SQLITE_ENABLE_FTS3', '1'),
        ('SQLITE_ENABLE_FTS3_PARENTHESIS', '1'),
        ('SQLITE_ENABLE_FTS4', '1'),
        ('SQLITE_ENABLE_FTS5', '1'),
        ('SQLITE_ENABLE_LOAD_EXTENSION', '1'),
        ('SQLITE_ENABLE_RTREE', '1'),
        ('SQLITE_ENABLE_STAT4', '1'),
        ('SQLITE_ENABLE_UPDATE_DELETE_LIMIT', '1'),
        ('SQLITE_SOUNDEX', '1'),
        ('SQLITE_USE_URI', '1'),
        # Required for SQLCipher.
        ('SQLITE_HAS_CODEC', '1'),
        ('SQLITE_TEMP_STORE', '2'),
        ('SQLITE_THREADSAFE', '1'),
        ('SQLITE_EXTRA_INIT', 'sqlcipher_extra_init'),
        # Also run SQLCipher's setup inside sqlite3_initialize()'s mutex, so
        # no connection can reach the codec before it is ready (recommended
        # by SQLCipher since 4.21.0; it needs SQLITE_EXTRA_INIT as well).
        ('SQLITE_EXTRA_INIT_MUTEXED', 'sqlcipher_extra_init'),
        ('SQLITE_EXTRA_SHUTDOWN', 'sqlcipher_extra_shutdown'),
        ('HAVE_STDINT_H', '1'),
        # Increase the maximum number of "host parameters".
        ('SQLITE_MAX_VARIABLE_NUMBER', '250000'),
        # Additional nice-to-have.
        ('SQLITE_DEFAULT_PAGE_SIZE', '4096'),
        ('SQLITE_DEFAULT_CACHE_SIZE', '-8000'),
        ('inline', '__inline'),
    ]

    include_dirs = []
    python_include = sysconfig.get_path('include')
    include_dirs.extend(['./src', './vendor'])
    if python_include:
        include_dirs.append(os.path.join(python_include, 'internal'))

    extra_compile_args = ['-Qunused-arguments'] if sys.platform == 'darwin' else []

    # Configure the linker
    extra_link_args = []
    if sys.platform == 'win32':
        # https://github.com/openssl/openssl/blob/master/NOTES-WINDOWS.md#linking-native-applications
        extra_link_args.append('WS2_32.LIB')
        extra_link_args.append('GDI32.LIB')
        extra_link_args.append('ADVAPI32.LIB')
        extra_link_args.append('CRYPT32.LIB')
        extra_link_args.append('USER32.LIB')
        extra_link_args.append('libcrypto.lib')
        # MSVC stamps object files and the DLL with the build time; /Brepro
        # replaces that with a content hash so rebuilds are byte-identical.
        extra_compile_args.append('/Brepro')
        extra_link_args.append('/Brepro')
    else:
        # Include math library, required for fts5, and crypto.
        extra_link_args.extend(['-lm', '-lcrypto'])

    # Export only the Python init function (PyMODINIT_FUNC marks it visible).
    # Keeping SQLite's and OpenSSL's symbols private means our calls can never
    # bind to a plain SQLite or another libcrypto already loaded in the
    # process, which could silently bypass encryption. It also lets the
    # linker drop unused code and shrinks the module.
    # scripts/wheel_report.py --check enforces this for every built wheel.
    if sys.platform == 'darwin':
        extra_compile_args.append('-fvisibility=hidden')
        extra_link_args.extend([
            '-Wl,-exported_symbol,_PyInit__sqlite3',
            '-Wl,-dead_strip',
            '-Wl,-x',
            # Drop the debug map, which would record the absolute paths and
            # modification times of the object files, the same way
            # --strip-debug does on Linux.
            '-Wl,-S',
        ])
    elif sys.platform.startswith('linux'):
        extra_compile_args.extend([
            '-fvisibility=hidden',
            '-ffunction-sections',
            '-fdata-sections',
        ])
        extra_link_args.extend([
            '-Wl,--gc-sections',
            '-Wl,--exclude-libs,ALL',
            '-Wl,--strip-debug',
        ])

    module = Extension(
        name='sqlcipher3._sqlite3',
        sources=sources,
        define_macros=define_macros,
        include_dirs=include_dirs,
        extra_compile_args=extra_compile_args,
        extra_link_args=extra_link_args,
        language='c')

    setup(
        name=DISTRIBUTION_NAME,
        version=VERSION,
        package_dir={PACKAGE_NAME: PACKAGE_NAME},
        packages=[PACKAGE_NAME],
        ext_modules=[module],
        cmdclass={'build_ext': ConanBuildExt})
